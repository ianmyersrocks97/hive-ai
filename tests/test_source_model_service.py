"""Base-only CPU source path: the guarded binding, the supervisor-owned service context, source_call's joined lease wiring, receipts and the job boundary.
No model, torch, server process, GPU or canonical accounting write: the model/server/lease edges are fakes, every record lives under tmp_path."""
import json
import os
import time
import types
import uuid
from pathlib import Path

import pytest

from hive import adapter_runtime as AR, m2_model as M, m2_workflow as W, model_registry as MR, resource_leases as RL, selection_pipeline as SP
from hive import source_model_service as SMS, source_workflow as SW, supervisor as SV
from hive.checkpoint_manager import Checkpoints
from hive.storage import Store, _start_token
from test_source_resident_context import prepared

BACKEND = "hive/qwen3-0.6b-base-only"
REQ = {"id": "p09-useful-base-baseline", "revision": "1"}
RUNTIME = "a" * 64
CPU0 = {"device": "cpu", "ram_mib": 0, "cpu_threads": 0}
SAMPLE = {"obs_running": False, "ram_available_mib": 40000, "cpu_logical": 16, "cpu_busy": 0.1}
ENGINE = {"adapter_state_before": "base", "adapter_state_during": "base", "adapter_state_after": "base", "lock_wait_s": 0.0, "wall_s": 0.1}


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.delenv("HIVE_RESOURCE_FIXTURE", raising=False)
    snap = tmp_path / "snapshots" / "rev1"; snap.mkdir(parents=True)
    for name, value in {"model.safetensors": "weights", "tokenizer.json": "{}", "tokenizer_config.json": '{"chat_template":"{{ messages }}"}',
                        "generation_config.json": '{"eos_token_id":1}', "config.json": "{}"}.items():
        (snap / name).write_text(value)
    base = MR.base_identity(snap, "fixture-base")
    s = Store(tmp_path / "window" / "slot-store")
    slot = {"store": str(s.root), "base_ref": s.put_artifact(base), "runtime_sha256": RUNTIME, "requirement": REQ}
    cfg = json.loads(Path(M.DISPATCH_CFG).read_text(encoding="utf-8-sig"))
    cfg["backends"]["list"].append({"id": BACKEND, "endpoint": "http://127.0.0.1:27121/v1", "file": str(snap / "model.safetensors"), "bytes": 1503300328, "sha256": base["base_sha256"],
                                    "context": 4096, "adapter_slot": slot, "adapter_scope": M.BASE_ONLY_SCOPE, "system_prefix": "", "approval_path": "unused.json", "approval_sha256": None})
    cfg.setdefault("pricing", {})[BACKEND] = {"fresh_input": 0.0, "cached_read": 0.0, "cache_write": 0.0, "output": 0.0}
    path = tmp_path / "dispatch.json"; path.write_text(json.dumps(cfg)); monkeypatch.setattr(M, "DISPATCH_CFG", path)
    monkeypatch.setattr(M, "approval_problems", lambda *a, **k: [])
    yield types.SimpleNamespace(s=s, slot=slot, base=base, snap=snap, pin=AR.make_binding(base, None, RUNTIME), tmp=tmp_path)
    s.close()


def listener_ok(monkeypatch, ok=True):
    monkeypatch.setattr(AR, "owned_listener", lambda port, pid, tok, ready_pid=None: {"ok": ok, "port": port, "listeners": [{"pid": pid}], "at": 1.0, **({} if ok else {"reason": "impostor"})})


def live(world, monkeypatch, **over):
    """A ServiceContext in the state job_service leaves it after a successful launch (fake operation, no process)."""
    listener_ok(monkeypatch)
    ctx = SMS.ServiceContext("job1", BACKEND)
    ctx.pin, ctx.base_id, ctx.parent_rid, ctx.port, ctx.server_pid, ctx.server_token, ctx.ready_pid = world.pin, world.pin["base_id"], "rid-parent", 27121, 6, "7", 6
    ctx.op = types.SimpleNamespace(closed=False, job=types.SimpleNamespace(closed=False))
    ctx.ready, ctx.deadline = {"identity": {"x": 1}}, time.monotonic() + 600
    for k, v in over.items(): setattr(ctx, k, v)
    return ctx


def fence(**over):
    return {"jid": "job1", "owner": "sw-1", "pid": os.getpid(), "token": _start_token(os.getpid()), "generation": 2, "requirement_revision": 3, **over}


JOB = {"lease": {"owner": "sw-1", "generation": 2}, "requirement_revision": 3}


# -- the guarded binding ---------------------------------------------------------------------------------------------------------------
def client(world, stub=True, **model):
    pol = W.load_policy()
    pol["model"] = {"id": "fixture-base", "endpoint": "http://127.0.0.1:1/v1", "context": 4096, "sha256": world.base["base_sha256"], "adapter_slot": world.slot, "adapter_scope": M.BASE_ONLY_SCOPE, **model}
    m = M.Model(world.tmp / ("client-" + uuid.uuid4().hex[:8]), stub=True, pol=pol)
    m.stub = stub
    return m


def test_base_only_binding_is_the_exact_base_with_no_adapter(world):
    assert client(world, stub=False)._adapter_binding() == world.pin
    assert world.pin["adapter_id"] is None and world.pin["adapter_sha256"] is None


def test_base_only_binding_refuses_stub_raw_binding_missing_slot_and_evaluation(world):
    with pytest.raises(M.Refused, match="live request"):
        client(world, stub=True)._adapter_binding()
    m = client(world, stub=False); m.pol["model"]["adapter_binding"] = world.pin
    with pytest.raises(M.Refused, match="no raw binding"): m._adapter_binding()
    m = client(world, stub=False); m.pol["model"].pop("adapter_slot")
    with pytest.raises(M.Refused, match="live request"): m._adapter_binding()
    m = client(world, stub=False); m.evaluation_candidate = {"comparison": "c" * 64, "candidate": "d" * 64}
    with pytest.raises(M.Refused): m._adapter_binding()


def test_base_only_binding_refuses_fixture_label_current_and_active_checkpoint(world, monkeypatch):
    m = client(world, stub=False)
    cp = Checkpoints(world.s)
    world.s.set("current_checkpoint", cp.save({"weights": "foreign"}, {}, approved=True))
    with pytest.raises(M.Refused, match="current checkpoint"): m._adapter_binding()
    world.s.set("current_checkpoint", None)
    with monkeypatch.context() as mp:
        mp.setattr(SP, "active", lambda store: {"kind": "typed"})
        with pytest.raises(M.Refused, match="active or current"): m._adapter_binding()
    cp.mark_fixture("unit-only")
    with pytest.raises(M.Refused, match="fixture-labelled"): client(world, stub=False)._adapter_binding()


def test_base_only_binding_refuses_a_slot_with_another_base_or_runtime_still_ordinary(world):
    m = client(world, stub=False, sha256="f" * 64)
    with pytest.raises(M.Refused, match="differ"): m._adapter_binding()
    plain = client(world, stub=True, adapter_scope="plumbing_fixture")   # every other scope keeps its exact prior behaviour
    assert plain._adapter_binding() == world.pin


# -- service context: ownership, liveness, identity -------------------------------------------------------------------------------------
def test_bind_requires_the_exact_job_backend_owner_generation_revision_and_pins_the_first_fence(world, monkeypatch):
    ctx = live(world, monkeypatch)
    ctx.bind("job1", BACKEND, fence(), JOB)
    ctx.bind("job1", BACKEND, fence(), JOB)
    for why, args in {"job": ("job2", BACKEND, fence(jid="job2"), JOB), "backend": ("job1", "other", fence(), JOB), "no fence": ("job1", BACKEND, None, JOB),
                      "other process": ("job1", BACKEND, fence(pid=os.getpid() + 1), JOB),
                      "job lease moved": ("job1", BACKEND, fence(), {**JOB, "lease": {"owner": "sw-9", "generation": 2}}),
                      "revision moved": ("job1", BACKEND, fence(), {**JOB, "requirement_revision": 4}),
                      "new generation": ("job1", BACKEND, fence(generation=3), {**JOB, "lease": {"owner": "sw-1", "generation": 3}})}.items():
        with pytest.raises(M.ServiceRequired): ctx.bind(*args)


def test_service_for_is_none_for_ordinary_paths_and_refuses_a_mismatched_context(world, monkeypatch):
    assert SMS.service_for("job1", BACKEND, fence(), JOB) is None   # no context at all
    ctx = live(world, monkeypatch)
    tok = SMS.CURRENT.set(ctx)
    try:
        assert SMS.service_for("job1", "openai/gpt-oss-20b", fence(), JOB) is None   # ordinary backend: exact old call, no service forwarded
        assert SMS.service_for("job1", None, fence(), JOB) is None
        assert SMS.service_for("job1", BACKEND, fence(), JOB) is ctx
        with pytest.raises(M.ServiceRequired): SMS.service_for("job2", BACKEND, fence(jid="job2"), JOB)
    finally: SMS.CURRENT.reset(tok)


@pytest.mark.parametrize("mutate,err", [(lambda c: setattr(c, "unavailable", "obs"), M.ServiceRequired), (lambda c: setattr(c, "closed", True), M.ServiceRequired),
                                         (lambda c: setattr(c, "poisoned", "x"), M.ServiceError), (lambda c: setattr(c, "deadline", time.monotonic() - 1), M.ServiceRequired),
                                         (lambda c: setattr(c.op, "closed", True), M.ServiceRequired), (lambda c: setattr(c.op.job, "closed", True), M.ServiceRequired),
                                         (lambda c: setattr(c, "monitor", types.SimpleNamespace(triggered={"reason": "obs_running"})), M.ServiceRequired),
                                         (lambda c: setattr(c, "token", "another"), M.ServiceRequired)])
def test_before_call_refuses_every_unproven_state(world, monkeypatch, mutate, err):
    ctx = live(world, monkeypatch)
    ctx.before_call(BACKEND)
    mutate(ctx)
    with pytest.raises(err): ctx.before_call(BACKEND)
    with pytest.raises(M.ServiceRequired): live(world, monkeypatch).before_call("another-backend")


def test_listener_not_owned_poisons_the_service_before_and_after(world, monkeypatch):
    ctx = live(world, monkeypatch)
    listener_ok(monkeypatch, ok=False)
    with pytest.raises(M.ServiceError, match="impostor"): ctx.before_call(BACKEND)
    listener_ok(monkeypatch)
    with pytest.raises(M.ServiceError, match="poisoned"): ctx.before_call(BACKEND)   # never reused once a foreign listener was seen


def row(world, pin=None, echo=None, engine=ENGINE, model=BACKEND, resp_model=BACKEND, status="ok"):
    pin = world.pin if pin is None else pin
    last = {"request_body": json.dumps({"model": model, "hive_binding": pin}), "response_text": json.dumps({"model": resp_model, "hive_binding": pin if echo is None else echo}),
            "request_sha256": "r" * 64, "response_sha256": "s" * 64}
    res = {"status": status, "adapter_binding_verified": True, "hive_engine": engine, "hive_cache": {"reuse": False}, "usage": {"prompt_tokens": 3, "completion_tokens": 1}}
    return last, res


def test_finish_call_binds_verified_request_response_and_service_identity(world, monkeypatch):
    ctx = live(world, monkeypatch)
    ctx.bind("job1", BACKEND, fence(), JOB); ctx.before_call(BACKEND)
    rec = ctx.finish_call(None, *row(world), "call-1")
    assert rec["binding_verified"] and rec["request_binding"] == rec["response_binding"] == world.pin and rec["adapter"] is None
    assert rec["parent_lease"] == "rid-parent" and rec["call_lease"] == "call-1" and rec["fence"]["generation"] == 2
    assert rec["listener"]["before"]["ok"] and rec["listener"]["after"]["ok"] and rec["server"] == {"pid": 6, "token": "7", "port": 27121, "ready_pid": 6}
    assert rec["limits"] == {"in": 2048, "out": 512} and rec["request_sha256"] == "r" * 64 and rec["engine"]["adapter_state_after"] == "base"
    assert ctx.calls == [rec]


@pytest.mark.parametrize("kw", [dict(echo={"base_id": "x"}), dict(engine={**ENGINE, "adapter_state_after": "aabbcc"}), dict(engine=None), dict(resp_model="gpt-oss"), dict(model="gpt-oss")])
def test_finish_call_discards_a_reply_whose_identity_is_not_proven(world, monkeypatch, kw):
    ctx = live(world, monkeypatch)
    with pytest.raises(M.ServiceError): ctx.finish_call(None, *row(world, **kw), "call-1")


def test_finish_call_refuses_an_adapter_or_foreign_pin_and_a_failed_after_listener(world, monkeypatch):
    ctx = live(world, monkeypatch)
    for pin in (dict(world.pin, adapter_id="a" * 64, adapter_sha256="b" * 64), dict(world.pin, runtime_sha256="9" * 64)):
        with pytest.raises(M.ServiceError): ctx.finish_call(None, *row(world, pin=pin), "call-1")
    listener_ok(monkeypatch, ok=False)
    with pytest.raises(M.ServiceError, match="after"): ctx.finish_call(None, *row(world), "c")


def test_finish_call_on_a_failed_transport_reports_without_claiming_a_verified_binding(world, monkeypatch):
    ctx = live(world, monkeypatch)
    last, res = row(world, status="transport_failure"); last.pop("response_text")
    rec = ctx.finish_call(None, last, {"status": "transport_failure"}, "call-1")
    assert rec["binding_verified"] is False and rec["status"] == "transport_failure" and rec["listener"]["after"]["ok"]


# -- source_call wiring -----------------------------------------------------------------------------------------------------------------
class FakeModel:
    instances, fail = [], None

    def __init__(self, out, **kw):
        self.kw, self.out, self.pol, self.hosted, self.weights_path = kw, Path(out), kw["pol"], False, None
        self.out.mkdir(parents=True, exist_ok=True); type(self).instances.append(self); self.rows = []

    def list_models(self): return [BACKEND]
    def _adapter_binding(self, physical=False): return self.pin
    def ledger(self): return self.rows
    def _log(self, name, rec):
        with open(self.out / name, "a", encoding="utf-8") as f: f.write(json.dumps(rec, sort_keys=True) + "\n")

    def call(self, kind, messages, seed):
        M._TICKET.get()["used"] = True; self._source_dispatch_started = True
        if type(self).fail: raise type(self).fail
        req = {"model": BACKEND, "messages": messages, "hive_binding": self.pin}
        resp = {"id": "r1", "model": BACKEND, "hive_binding": self.pin, "choices": [{"message": {"content": '{"edits":[]}'}, "finish_reason": "stop"}], "hive_engine": ENGINE}
        self.rows.append({"status": "ok", "http_status": 200, "request_body": json.dumps(req), "response_text": json.dumps(resp), "request_sha256": "r" * 64, "response_sha256": "s" * 64})
        return {"status": "ok", "content": '{"edits":[]}', "usage": {"prompt_tokens": 40, "completion_tokens": 7}, "adapter_binding_verified": True, "hive_engine": ENGINE,
                "hive_cache": {"reuse": False}, "provider_request_id": "r1", "response_model": BACKEND}


@pytest.fixture
def gate(world, monkeypatch):
    calls = types.SimpleNamespace(reserve=[], settle=[])
    FakeModel.instances, FakeModel.fail = [], None
    monkeypatch.setattr(M, "Model", lambda out, **kw: setattr(FakeModel, "pin", world.pin) or FakeModel(out, **kw))
    def reserve(store, op_key, i, o, timeout, **kw):
        calls.reserve.append((store, op_key, i, o, timeout, kw))
        return {"rid": "call-lease-1", "in": i, "out": o, "timeout_s": timeout, **{k: kw[k] for k in ("occupancy_parent", "physical_demand") if k in kw}, "occupancy_model": kw.get("hold_model")}
    monkeypatch.setattr(RL, "reserve", reserve)
    monkeypatch.setattr(RL, "settle", lambda store, rid, i, o, active, outcome: calls.settle.append((rid, i, o, outcome)))
    calls.ctx = live(world, monkeypatch)
    return calls


MSG = [{"role": "user", "content": "x"}]


def call(world, gate, **kw):
    args = dict(backend=BACKEND, service=gate.ctx, in_limit=2048, out_limit=512)
    return M.source_call(world.tmp, world.tmp / "model", MSG, "op-1", 1, **{**args, **kw})


def test_joined_call_books_one_cpu_lease_and_returns_the_verified_receipt(world, gate):
    r = call(world, gate)
    store, op_key, i, o, timeout, kw = gate.reserve[0]
    assert len(gate.reserve) == 1 and store is None and op_key == "op-1" and (o, kw["category"], kw["fixture"]) == (512, "local_inference", False)
    assert kw["hold_model"] == "peft:" + world.pin["base_id"] and kw["physical_demand"] == CPU0 and kw["occupancy_parent"] == "rid-parent"
    assert FakeModel.instances[0].kw["occupancy_parent"] == "rid-parent" and FakeModel.instances[0].pol["model"]["id"] == BACKEND
    assert gate.settle == [("call-lease-1", 40, 7, "ok")] and r["outcome"] == "ok" and r["lease"] == "call-lease-1"
    svc = r["service"]
    assert svc["binding_verified"] and svc["request_binding"] == svc["response_binding"] == world.pin and svc["call_lease"] == "call-lease-1" and svc["parent_lease"] == "rid-parent"
    events = [json.loads(x) for x in (world.tmp / "model" / "service_calls.jsonl").read_text().splitlines()]
    assert [e["event"] for e in events] == ["before", "after"] and events[1]["request_sha256"] == "r" * 64 and events[0]["lease"] == "call-lease-1"


def test_nothing_is_reserved_or_sent_for_any_unsafe_combination(world, gate, monkeypatch):
    monkeypatch.setattr(RL, "reserve", lambda *a, **k: pytest.fail("a refused call must not reserve"))
    monkeypatch.setattr(M, "Model", lambda *a, **k: pytest.fail("a refused call must not build the model"))
    cases = [(dict(service=None), M.ServiceRequired), (dict(backend=None), M.ServiceRequired), (dict(stub_endpoint="http://127.0.0.1:1/v1"), M.Refused), (dict(category="maintenance"), M.Refused),
             (dict(resident_context=True), M.Refused), (dict(collect_stats=True), M.Refused), (dict(resident_trial_id="t1"), M.Refused), (dict(in_limit=2049), ValueError), (dict(out_limit=513), ValueError), (dict(in_limit=True), ValueError)]
    for kw, err in cases:
        with pytest.raises(err): call(world, gate, **kw)
    tok = RL._BACKGROUND.set(True)
    try:
        with pytest.raises(M.Refused, match="foreground"): call(world, gate)
    finally: RL._BACKGROUND.reset(tok)
    monkeypatch.setenv("HIVE_RESOURCE_FIXTURE", "1")
    with pytest.raises(M.Refused, match="foreground"): call(world, gate)
    monkeypatch.delenv("HIVE_RESOURCE_FIXTURE")
    gate.ctx.closed = True
    with pytest.raises(M.ServiceRequired, match="closed"): call(world, gate)
    gate.ctx.closed = False; gate.ctx.deadline = time.monotonic() - 1
    with pytest.raises(M.ServiceRequired, match="deadline"): call(world, gate)


def test_a_wrong_service_for_the_backend_is_refused_and_the_default_path_never_accepts_a_service(world, gate, monkeypatch):
    monkeypatch.setattr(RL, "reserve", lambda *a, **k: pytest.fail("a refused call must not reserve"))
    with pytest.raises(M.ServiceRequired, match="only for a base-only"): call(world, gate, backend="openai/gpt-oss-20b")
    other = live(world, monkeypatch, backend="another")
    with pytest.raises(M.ServiceRequired, match="serves"): call(world, gate, service=other)


def test_listener_failure_before_the_request_reserves_and_sends_nothing(world, gate, monkeypatch):
    monkeypatch.setattr(RL, "reserve", lambda *a, **k: pytest.fail("no lease before the listener is proven"))
    listener_ok(monkeypatch, ok=False)
    with pytest.raises(M.ServiceError): call(world, gate)
    assert not FakeModel.instances


def test_a_pin_that_differs_from_the_live_service_is_refused_before_send_and_settled_error(world, gate):
    gate.ctx.pin = dict(world.pin, runtime_sha256="9" * 64)
    with pytest.raises(M.Refused, match="differs from the live service") as e: call(world, gate)
    assert gate.settle == [("call-lease-1", 0, 0, "error")] and e.value.lease_sent is False


def test_a_sent_request_without_a_positive_answer_stays_unknown_and_held(world, gate):
    FakeModel.fail = TimeoutError("slow")
    with pytest.raises(TimeoutError) as e: call(world, gate)
    assert gate.settle[0][3] == "unknown" and e.value.lease_sent is True and e.value.lease_rid == "call-lease-1"


def test_a_reply_whose_listener_cannot_be_proven_afterwards_is_discarded_after_settlement(world, gate, monkeypatch):
    seen = []
    def flaky(port, pid, tok, ready_pid=None):
        seen.append(1)
        return {"ok": len(seen) == 1, "port": port, "listeners": [{"pid": pid}], "at": 1.0, "reason": "gone"}
    monkeypatch.setattr(AR, "owned_listener", flaky)
    with pytest.raises(M.ServiceError, match="after"): call(world, gate)
    assert gate.settle == [("call-lease-1", 40, 7, "ok")] and gate.ctx.poisoned
    with pytest.raises(M.ServiceError, match="poisoned"): call(world, gate)


def test_the_default_source_call_signature_and_path_are_unchanged(monkeypatch):
    import inspect
    assert list(inspect.signature(M.source_call).parameters)[:-1] == ["store_root", "out_dir", "messages", "op_key", "seed", "in_limit", "out_limit", "timeout_s", "stub_endpoint", "backend", "category",
                                                                      "response_schema", "collect_stats", "resident_trial_id", "hold_until_completion", "resident_context", "sdk_root", "capture_dir", "dispatch_deadline"]
    assert M._base_only_backend(None) is False and M._base_only_backend("openai/gpt-oss-20b") is False


# -- source workflow forwarding / receipts ----------------------------------------------------------------------------------------------
def test_ordinary_source_calls_forward_no_service_keyword(tmp_path, monkeypatch):
    s, j, c, jd, pk = prepared(tmp_path)
    seen = []
    monkeypatch.setattr(M, "source_call", lambda *a, **k: seen.append(k) or {"content": '{"edits":[]}', "usage": {}, "est_in": 1, "active_s": 0.1, "status": "ok", "finish": "stop", "lease": "t"})
    try: SW._propose(s, j["job_id"], c, jd, 1, "op", pk, None)
    finally: s.close()
    assert "service" not in seen[0]


def test_a_bound_context_is_forwarded_and_its_verified_identity_reaches_the_reply(world, tmp_path, monkeypatch):
    s, j, c, jd, pk = prepared(tmp_path)
    c = dict(c, backend=BACKEND)
    s.set(SW.JOB + j["job_id"], dict(s.get(SW.JOB + j["job_id"]), lease={"owner": "sw-1", "generation": 2}, requirement_revision=3))
    ctx, seen = live(world, monkeypatch, job_id=j["job_id"]), []
    receipt = {"binding_verified": True, "parent_lease": "rid-parent", "call_lease": "call-lease-1"}
    monkeypatch.setattr(M, "source_call", lambda *a, **k: seen.append(k) or {"content": '{"edits":[]}', "usage": {"prompt_tokens": 1}, "est_in": 1, "active_s": 0.1, "status": "ok", "finish": "stop",
                                                                             "lease": "call-lease-1", "service": receipt})
    tok, ftok = SMS.CURRENT.set(ctx), SW._FENCE.set(fence(jid=j["job_id"]))
    try: rc = SW._propose(s, j["job_id"], c, jd, 1, "op", pk, None)
    finally:
        SW._FENCE.reset(ftok); SMS.CURRENT.reset(tok)
    try: assert s.read_artifact(rc["reply_ref"])["service"] == receipt
    finally: s.close()
    assert seen[0]["service"] is ctx and rc["service"] == receipt and ctx.fence["generation"] == 2


def test_a_base_only_contract_without_its_service_parks_specifically_and_reserves_nothing(world, tmp_path, monkeypatch):
    s, j, c, jd, pk = prepared(tmp_path)
    monkeypatch.setattr(RL, "reserve", lambda *a, **k: pytest.fail("no GPU/default reservation for a base-only backend"))
    try:
        with pytest.raises(SW.Blocked, match="base-only CPU service refused") as e: SW._propose(s, j["job_id"], dict(c, backend=BACKEND), jd, 1, "op", pk, None)
    finally: s.close()
    assert "no GPU or gpt-oss fallback" in e.value.next_action and not (jd / "model").exists()


def call_row(pk, s, world, request_sha="r" * 64):
    pkt = s.read_artifact(pk["packet_ref"])
    req = {"model": BACKEND, "messages": [dict(m) for m in pkt["messages"]], "hive_binding": world.pin}
    data = {"id": "r1", "model": BACKEND, "hive_binding": world.pin, "choices": [{"message": {"content": '{"edits":[]}'}, "finish_reason": "stop"}], "hive_engine": ENGINE, "hive_cache": {"reuse": False}}
    return {"status": "ok", "seed": 2026112901, "request_body": json.dumps(req), "response_text": json.dumps(data), "usage": {}, "latency_s": 1, "request_sha256": request_sha, "response_sha256": "s" * 64}


def after_event(world, **over):
    return {"event": "after", "request_sha256": "r" * 64, "response_sha256": "s" * 64, "binding_verified": True, "request_binding": world.pin, "call_lease": "l1", **over}


def recover(world, tmp_path, row_edit=None, events=(), unbound=False):
    """Recover from a durable call log holding ONE ok row plus the given service events; returns (receipt|None, its reply artifact|None)."""
    s, j, c, jd, pk = prepared(tmp_path)
    try:
        row = call_row(pk, s, world)
        if row_edit: row_edit(row)
        if unbound:
            body = json.loads(row["request_body"]); body.pop("hive_binding"); row["request_body"] = json.dumps(body)
        (jd / "model").mkdir()
        (jd / "model" / "model_calls.jsonl").write_text(json.dumps(row) + "\n")
        (jd / "model" / "service_calls.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
        before = sorted(p.name for p in (jd / "work").rglob("*") if p.is_file())
        r = SW._recover_reply(s, jd, pk, None, 2026112901)
        assert before == sorted(p.name for p in (jd / "work").rglob("*") if p.is_file())   # recovery itself applies nothing
        return r, s.read_artifact(r["reply_ref"]) if r else None
    finally: s.close()


def echo_mismatch(world):
    def edit(row):
        data = json.loads(row["response_text"]); data["hive_binding"] = dict(world.pin, runtime_sha256="9" * 64); row["response_text"] = json.dumps(data)
    return edit


def test_a_recovered_bound_reply_needs_its_verified_live_proof_and_keeps_the_pinned_identity(world, tmp_path):
    r, art = recover(world, tmp_path, events=[{"event": "before", "lease": "l1"}, after_event(world)])
    svc = r["service"]
    assert svc["recovered"] and svc["binding_verified"] and svc["live_service_proof"] is True and svc["request_binding"] == svc["response_binding"] == world.pin and svc["adapter"] is None
    assert svc["service_event"]["event"] == "after" and art["service"] == svc and r["edits"] is not None


@pytest.mark.parametrize("name,events,edit", [
    ("no service log at all", [], None),
    ("before event only", [{"event": "before", "lease": "l1"}], None),
    ("echo mismatch, no after proof (B1 probe)", [{"event": "before", "lease": "l1"}], "echo"),
    ("echo mismatch even with an after event claiming verified", "claims_verified", "echo"),
    ("after proof of an unrelated request", "unrelated_request", None),
    ("after proof of another reply to the same request", "other_reply", None),
    ("after proof under a different pin", "wrong_pin", None),
    ("after proof that never verified the binding", "unverified", None),
    ("after proof without the verified flag", "no_flag", None),
])
def test_a_recovered_bound_reply_without_exact_verified_proof_never_returns_or_applies_edits(world, tmp_path, name, events, edit):
    named = {"claims_verified": after_event(world), "unrelated_request": after_event(world, request_sha256="x" * 64), "other_reply": after_event(world, response_sha256="y" * 64),
             "wrong_pin": after_event(world, request_binding=dict(world.pin, runtime_sha256="9" * 64)), "unverified": after_event(world, binding_verified=False),
             "no_flag": {k: v for k, v in after_event(world).items() if k != "binding_verified"}}
    if isinstance(events, str): events = [named[events]]
    r, _ = recover(world, tmp_path, row_edit=echo_mismatch(world) if edit == "echo" else None, events=events)
    assert r is None, name


def test_recover_reconciliation_redispatches_a_refused_bound_reply_but_still_recovers_a_proved_one(world, tmp_path, monkeypatch):
    s, j, c, jd, pk = prepared(tmp_path)
    try:
        (jd / "model").mkdir()
        (jd / "model" / "model_calls.jsonl").write_text(json.dumps(call_row(pk, s, world)) + "\n")
        st = {"op_key": "job:propose#1:1", "invocations": [{}]}
        monkeypatch.setattr(RL, "operation", lambda *a, **k: {"state": "SETTLED", "rid": "l1"})   # the failed call's lease is already SETTLED (finish_call raised after settlement)
        assert SW._recon_propose(s, jd, pk, st, None) is None   # no recovered reply: the step runs again under a new op key
        (jd / "model" / "service_calls.jsonl").write_text(json.dumps(after_event(world)) + "\n")
        monkeypatch.setattr(RL, "operation", lambda *a, **k: pytest.fail("a proved reply is recovered before any lease lookup"))
        assert SW._recon_propose(s, jd, pk, st, None)["service"]["live_service_proof"] is True
    finally: s.close()


def test_unbound_recovery_is_unchanged(world, tmp_path):
    r, art = recover(world, tmp_path, unbound=True)
    assert r is not None and "service" not in r and "service" not in art and r["recovered_from_call_log"] is True


def test_recovered_receipt_unit_matches_only_the_exact_after_event(world):
    row = {"request_sha256": "r" * 64, "response_sha256": "s" * 64}
    body, data = {"model": BACKEND, "hive_binding": world.pin}, {"model": BACKEND, "hive_binding": world.pin}
    d = world.tmp / "unit"; d.mkdir()
    (d / "service_calls.jsonl").write_text(json.dumps(after_event(world)) + "\n")
    assert SMS.recovered(d, row, body, data)["live_service_proof"] is True
    assert SMS.recovered(d, row, body, dict(data, hive_binding=dict(world.pin, runtime_sha256="9" * 64)))["binding_verified"] is False


# -- launch front half (real code, fake process edges) ------------------------------------------------------------------------------------
READY_PORT = 27121


class FakeJob:
    def __init__(self): self.closed, self.started, self.recs = False, [], []

    def start(self, argv, env, log=None, role="child"):
        self.started.append((argv, env, role))
        Path(argv[-1]).parent.joinpath("ready.json").write_text(json.dumps(FakeJob.ready))   # what the server itself writes once loaded
        self.recs.append({"role": role, "pid": 111, "start_token": "222"})
        return types.SimpleNamespace(pid=111, poll=lambda: None), open(log, "ab")

    def records(self): return [dict(r) for r in self.recs]
    def kill(self): self.closed = True


class FakeOp:
    instances = []

    def __init__(self, op_key, demands, timeout_s, store_root=None, category="local_training", hold_model=None, physical_demand=None, evidence_path=None):
        self.args = dict(op_key=op_key, demands=demands, timeout_s=timeout_s, store_root=store_root, category=category, hold_model=hold_model, physical_demand=physical_demand, evidence_path=evidence_path)
        self.job, self.lease, self.closed, self.t0, self.outcome = FakeJob(), None, False, time.monotonic(), None
        type(self).instances.append(self)

    def __enter__(self):
        self.lease = {"rid": "parent-1", "expires_at": time.time() + 1800}; return self

    def close(self, outcome, finalize=None):
        self.closed, self.outcome = True, outcome
        if finalize: finalize({"exited": True, "active_s": 1.0, "outcome": outcome, "joined_children": [], "joined_error": None})


class FakeMonitor:
    def __init__(self, flag, floor, interval, sampler=None, on_yield=None, deadline=None): self.triggered, self.args = None, (flag, floor, interval, deadline)
    def start(self): return self
    def halt(self): pass
    def stop(self): return {"monitor": "fake"}


class FakeStore:
    def __init__(self, contract, job=None): self.contract, self.evidence = contract, []; self.job = {"contract_ref": "c", "lease": {"owner": None, "generation": 0}, "requirement_revision": 1, **(job or {})}
    def get(self, key, default=None): return self.job if key == SW.JOB + "job1" else default
    def read_artifact(self, ref): return self.contract
    def record_evidence(self, jid, kind, data): self.evidence.append((jid, kind, data))


@pytest.fixture
def launch(world, monkeypatch):
    FakeOp.instances = []
    FakeJob.ready = {"port": READY_PORT, "pid": 111, "identity": {**{k: world.pin[k] for k in SMS.BIND_KEYS}, "adapters": {}, "labels": {"qwen3-0.6b": None}, "dispatch_label": BACKEND, "loaded_template_matches": True}}
    for name, fake in (("Operation", FakeOp), ("YieldMonitor", FakeMonitor)): monkeypatch.setattr(AR, name, fake)
    monkeypatch.setattr(AR, "_netstat_listeners", lambda port: [])
    listener_ok(monkeypatch)
    return world


def test_resolve_takes_everything_from_the_approved_backend_and_slot(world):
    pol, pin, port, snapshot, size = SMS._resolve(BACKEND)
    assert pin == world.pin and port == READY_PORT and snapshot == world.snap and size == 1503300328 and pol["model"]["adapter_scope"] == M.BASE_ONLY_SCOPE


def test_resolve_refuses_a_missing_approval_and_an_active_checkpoint(world, monkeypatch):
    monkeypatch.setattr(M, "approval_problems", lambda *a, **k: ["status is not active"])
    with pytest.raises(M.Refused, match="approval gate"): SMS._resolve(BACKEND)
    monkeypatch.setattr(M, "approval_problems", lambda *a, **k: [])
    world.s.set("current_checkpoint", Checkpoints(world.s).save({"weights": "foreign"}, {}, approved=True))
    with pytest.raises(M.Refused, match="current checkpoint"): SMS._resolve(BACKEND)
    with pytest.raises(M.Refused, match="not a qualified backend"): SMS._resolve("not-a-backend")


def test_launch_reserves_the_cpu_parent_and_starts_a_cpu_only_adapterless_server_in_the_operation_job(launch):
    ctx = SMS.ServiceContext("job1", BACKEND)
    SMS._launch(ctx, {"work_lease": None}, 30, 5.0, SAMPLE, None)
    op = FakeOp.instances[0]
    assert op.args["hold_model"] == "peft:" + launch.pin["base_id"] and op.args["store_root"] is None and op.args["timeout_s"] == SW.LEASE_S
    assert op.args["physical_demand"] == {"device": "cpu", "ram_mib": 5017, "cpu_threads": 4} and ctx.parent_rid == "parent-1"
    argv, env, role = op.job.started[0]
    assert role == "serve" and argv[0] == AR.SOUP_PYTHON and argv[-3:-1] == ["serve", "--spec"] and "train" not in argv and env["CUDA_VISIBLE_DEVICES"] == "-1" and env["HF_HUB_OFFLINE"] == "1"
    spec = json.loads(Path(argv[-1]).read_text())
    assert spec["adapters"] == [] and spec["allow_faults"] is False and spec["expect"] == {"id": launch.pin["base_id"]} and spec["dispatch_label"] == BACKEND and spec["port"] == READY_PORT
    assert spec["revision"] == "rev1" and spec["template_kwargs"] == AR.TEMPLATE_KWARGS and Path(argv[-1]).parent.parent.parent == launch.tmp / "window"
    assert (ctx.port, ctx.server_pid, ctx.server_token, ctx.ready_pid) == (READY_PORT, 111, "222", 111) and ctx.checks[0]["label"] == "ready" and ctx.deadline > time.monotonic() + 1000


@pytest.mark.parametrize("sample,why", [(dict(SAMPLE, obs_running=True), "OBS"), (dict(SAMPLE, ram_available_mib=100), "RAM"), (dict(SAMPLE, cpu_busy=0.99), "idle CPU")])
def test_launch_refuses_before_any_admission_when_the_host_cannot_serve(launch, sample, why):
    ctx = SMS.ServiceContext("job1", BACKEND)
    with pytest.raises(AR.Refused): SMS._launch(ctx, {}, 30, 5.0, sample, None)
    assert not FakeOp.instances and ctx.op is None


def test_launch_refuses_a_port_with_a_listener_and_a_server_whose_identity_differs(launch, monkeypatch):
    monkeypatch.setattr(AR, "_netstat_listeners", lambda port: [("127.0.0.1:27121", 9)])
    with pytest.raises(M.Refused, match="already has a listener"): SMS._launch(SMS.ServiceContext("job1", BACKEND), {}, 30, 5.0, SAMPLE, None)
    assert not FakeOp.instances
    monkeypatch.setattr(AR, "_netstat_listeners", lambda port: [])
    FakeJob.ready["identity"]["base_sha256"] = "0" * 64
    ctx = SMS.ServiceContext("job1", BACKEND)
    with pytest.raises(RuntimeError, match="identity differs"): SMS._launch(ctx, {}, 30, 5.0, SAMPLE, None)
    assert ctx.op is FakeOp.instances[0] and ctx.ready is None   # the operation exists, so job_service closes it
    FakeJob.ready["identity"].update(base_sha256=launch.pin["base_sha256"], adapters={"a" * 64: "b" * 64})
    with pytest.raises(RuntimeError, match="identity differs"): SMS._launch(SMS.ServiceContext("job1", BACKEND), {}, 30, 5.0, SAMPLE, None)


@pytest.mark.parametrize("wl", [{"expires_at": -1}, {"expires_at": 0}, {"started_at": 1, "expires_at": time.time() - 5}, {}, None])
def test_launch_gives_an_expired_or_absent_work_lease_the_renewal_length_not_one_second(launch, wl):
    ctx = SMS.ServiceContext("job1", BACKEND)
    SMS._launch(ctx, {"work_lease": wl}, 30, 5.0, SAMPLE, None)   # a resumed/paused/lease-expired job is renewed to LEASE_S by _run_claimed after the service starts
    assert FakeOp.instances[0].args["timeout_s"] == SW.LEASE_S and ctx.unavailable is None and ctx.deadline > time.monotonic() + SW.LEASE_S - 100


def test_launch_bounds_the_service_by_the_remaining_source_work_lease(launch):
    ctx = SMS.ServiceContext("job1", BACKEND)
    SMS._launch(ctx, {"work_lease": {"expires_at": time.time() + 400}}, 30, 5.0, SAMPLE, None)
    assert FakeOp.instances[0].args["timeout_s"] <= 400 and ctx.deadline < time.monotonic() + 400


# -- job boundary -----------------------------------------------------------------------------------------------------------------------------
def test_job_service_is_a_no_op_for_ordinary_backends_harness_routes_and_missing_jobs(world):
    for contract in ({"backend": None}, {"backend": "openai/gpt-oss-20b"}, {"backend": BACKEND, "harness": {"route": "t3-claude"}}):
        with SMS.job_service(FakeStore(contract), "job1") as svc: assert svc is None and SMS.CURRENT.get() is None


def test_job_service_owns_one_finite_service_closes_it_ok_and_writes_the_report_before_release(launch):
    st = FakeStore({"backend": BACKEND})
    with SMS.job_service(st, "job1", sample=SAMPLE) as ctx:
        assert SMS.CURRENT.get() is ctx and not ctx.unavailable and ctx.parent_rid == "parent-1"
        ctx.before_call(BACKEND)
        op = FakeOp.instances[0]
        assert not op.closed
    assert SMS.CURRENT.get() is None and ctx.closed and op.closed and op.outcome == "ok" and len(FakeOp.instances) == 1
    rep = json.loads((ctx.out / "report.json").read_text())
    assert rep["finalized_before_release"] and rep["closing"]["outcome"] == "ok" and rep["parent_lease"] == "parent-1" and rep["unavailable"] is None
    with pytest.raises(M.ServiceRequired, match="closed"): ctx.before_call(BACKEND)


def test_job_service_closes_with_error_when_the_job_raises_and_still_reraises(launch):
    with pytest.raises(KeyError):
        with SMS.job_service(FakeStore({"backend": BACKEND}), "job1", sample=SAMPLE) as ctx: raise KeyError("job failed")
    assert FakeOp.instances[0].closed and FakeOp.instances[0].outcome == "error" and SMS.CURRENT.get() is None


def test_a_refused_start_never_falls_back_and_parks_with_its_reason(launch):
    st = FakeStore({"backend": BACKEND})
    with SMS.job_service(st, "job1", sample=dict(SAMPLE, obs_running=True)) as ctx:
        assert "OBS" in ctx.unavailable
        with pytest.raises(M.ServiceRequired, match="OBS"): SMS.service_for("job1", BACKEND, fence(), JOB)
    assert not FakeOp.instances and ctx.closed and SMS.CURRENT.get() is None


def test_a_failed_launch_after_admission_closes_the_operation_with_error_and_keeps_the_log_tail(launch):
    FakeJob.ready["identity"]["base_sha256"] = "0" * 64
    with SMS.job_service(FakeStore({"backend": BACKEND}), "job1", sample=SAMPLE) as ctx:
        assert "identity differs" in ctx.unavailable
    op = FakeOp.instances[0]
    assert op.closed and op.outcome == "error" and "serve_log_tail" in json.loads((ctx.out / "report.json").read_text())


def test_a_poisoned_service_closes_with_error_and_a_failing_close_is_recorded_not_raised(launch, monkeypatch):
    st = FakeStore({"backend": BACKEND})
    with SMS.job_service(st, "job1", sample=SAMPLE) as ctx: ctx.poisoned = "listener"
    assert FakeOp.instances[0].outcome == "error"
    def refuse(self, outcome, finalize=None): raise RuntimeError("settle refused")
    monkeypatch.setattr(FakeOp, "close", refuse)
    with SMS.job_service(st, "job1", sample=SAMPLE): pass
    assert st.evidence and st.evidence[0][1] == "source.cpu_service_close_error" and "settle refused" in st.evidence[0][2]["error"]


# -- supervisor wrapper ----------------------------------------------------------------------------------------------------------------------
def make_supervisor(monkeypatch, order, raises=None):
    sv = SV.Supervisor.__new__(SV.Supervisor); sv.s = "store"
    monkeypatch.setattr(SV, "_rl", lambda: types.SimpleNamespace(ensure_amendment=lambda s: None, Refused=RL.Refused))
    def run_job(s, jid):
        order.append("run")
        if raises: raise raises
    monkeypatch.setattr(SV, "_source", lambda: types.SimpleNamespace(next_runnable=lambda s: "job1", run_job=run_job))
    import contextlib
    @contextlib.contextmanager
    def service(s, jid):
        order.append(("open", s, jid))
        try: yield None
        finally: order.append("close")
    monkeypatch.setattr(SMS, "job_service", service)
    return sv


def test_run_source_job_wraps_exactly_the_selected_run_in_the_service_boundary(monkeypatch):
    order = []
    assert make_supervisor(monkeypatch, order).run_source_job() is True
    assert order == [("open", "store", "job1"), "run", "close"]


def test_run_source_job_closes_the_service_when_the_run_raises(monkeypatch):
    order = []
    with pytest.raises(RuntimeError): make_supervisor(monkeypatch, order, RuntimeError("boom")).run_source_job()
    assert order == [("open", "store", "job1"), "run", "close"]
