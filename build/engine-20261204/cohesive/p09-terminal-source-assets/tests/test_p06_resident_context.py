"""P06 resident-context admission: additive reserve_context + source_call(resident_context=True).

Isolated canonical stores in tmp_path, injected resident snapshot and transport seams. No real LM Studio, SDK, model call, canonical store or evaluator."""
import json, os, time, urllib.request
import pytest
from hive import discovery as D, m2_model as M, model_dispatch as MD, resource_leases as RL
from hive.storage import Store

MODEL = D.pol()["model"]["id"]
REAL_MODEL = M.Model
CTX = 32768
OUT = 4000
CAMP = {"limits": {"processed_input_tokens": 10_000_000, "output_tokens": 10_000_000}, "operating_window": {"end": "2999-01-01T00:00:00Z"}}


def snapshot(**over):
    snap = {"modelKey": MODEL, "context_length": CTX, "parallel": 4, "status": "idle", "config": {"contextLength": CTX, "maxParallelPredictions": 4},
            "identity": {"identifier": MODEL, "modelKey": MODEL, "contextLength": CTX, "instanceReference": "inst-1"},
            "identity_proof": {"scope": RL.HARNESS_PROOF_SCOPE, "physical_binding": {"status": "unverified"}},
            "identity_sha256": "identity-fixture", "config_sha256": "config-fixture"}
    snap.update(over)
    return snap


def make_env(tmp_path, monkeypatch, authorize):
    monkeypatch.delenv("HIVE_RESOURCE_FIXTURE", raising=False)
    root = tmp_path / "canon"
    Store(root).close()
    cfg = json.loads(RL.AMEND_FILE.read_text(encoding="utf-8"))
    cfg["accounting"]["canonical_store"] = str(root).replace("\\", "/")
    path = tmp_path / "cfg.json"
    path.write_text(json.dumps(cfg))
    monkeypatch.setattr(RL, "AMEND_FILE", path)
    camp = tmp_path / "camp.json"
    camp.write_text(json.dumps(CAMP))
    RL.migrate(campaign_file=camp)
    if authorize:
        RL.authorize_campaign(root, "p06", "explicit isolated test")
    seen = []
    def fake(model_id, fixture=False, **kw):
        seen.append((model_id, fixture, kw))
        return snapshot()
    monkeypatch.setattr(RL, "_harness_snapshot", fake)
    return root, seen


@pytest.fixture
def env(tmp_path, monkeypatch):
    return make_env(tmp_path, monkeypatch, True)


@pytest.fixture
def bare(tmp_path, monkeypatch):   # amendment migrated but no campaign authorization
    return make_env(tmp_path, monkeypatch, False)


def messages(chars=60000):
    return [{"role": "user", "content": "x" * chars}]


def request(msgs, model=MODEL, max_tokens=OUT, schema=None):
    body = {"model": model, "messages": msgs, "max_tokens": max_tokens}
    if schema is not None:
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": "hive_reply", "strict": True, "schema": schema}}
    return urllib.request.Request("http://127.0.0.1:1/v1/chat/completions", data=json.dumps(body).encode())


def big(op="big", out=OUT, **kw):
    est = M.prompt_bound(messages())
    return RL.reserve_context(None, op, est, out, 60, model_id=MODEL, invocation_id=op, capture_dir="D:/unused-by-injected-seam", **kw), est


def edit(root, rid, **fields):
    s = Store(root)
    try:
        l = s.get(RL.LEASE + rid); l.update(fields); s.set(RL.LEASE + rid, l)
    finally: s.close()


def gate(lease, req, timeout=60, mutate=None):
    model = REAL_MODEL.__new__(REAL_MODEL)
    with M.ticket(lease) as tk:
        if mutate: mutate(tk)
        return model._gated_fetch(req, timeout)


@pytest.fixture
def wire(monkeypatch):
    sent = []
    reply = {"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 20100, "completion_tokens": 300}, "model": MODEL, "id": "r1"}
    monkeypatch.setattr(M, "_local_response", lambda req, timeout: sent.append(req) or json.dumps(reply).encode())
    return sent


# ---------------------------------------------------------------- legacy caps stay
def test_legacy_role_caps_are_unchanged_for_ordinary_callers(env, wire, tmp_path):
    with pytest.raises(RL.Refused, match="runtime role cap"):
        RL.reserve(None, "plain-over", 5000, 100, 60)
    with pytest.raises(RL.Refused, match="runtime role cap"):
        RL.reserve(None, "plain-over-out", 100, 3000, 60)
    with pytest.raises(ValueError, match="role caps"):
        M.source_call(tmp_path, tmp_path / "o", messages(), "legacy-limits", 1, in_limit=30000, out_limit=OUT)
    plain = RL.reserve(None, "plain", 1000, 500, 60)
    assert "resident_context" not in plain and plain["category"] == "local_inference"
    with pytest.raises(M.Refused, match="runtime role cap"):   # gateway: oversized body with an ordinary ticket
        gate(plain, request(messages()))
    assert wire == [] and RL.operation(None, "plain-over") is None


def test_context_admission_does_not_loosen_other_categories(env):
    est = M.prompt_bound(messages())
    for category in ("maintenance",):
        with pytest.raises(RL.Refused, match="runtime role cap|resident context"):
            RL.reserve(None, "m", est, OUT, 60, category=category, _context=lambda *a, **k: {}, hold_model=MODEL)
    with pytest.raises(RL.Refused, match="plain local inference"):
        RL.reserve(None, "x", est, OUT, 60, hold_model=MODEL, resident_trial_id="t", model_id=MODEL, _context=lambda *a, **k: {})


# ---------------------------------------------------------------- full-context success and refusal
def test_full_context_admission_binds_exact_resident_snapshot(env):
    root, seen = env
    lease, est = big()
    assert est > RL.ROLE_IN and OUT > RL.ROLE_OUT and lease["category"] == "local_inference" and lease["rid"].startswith("rl-")
    assert (lease["resident_context"], lease["model_id"], lease["context_length"], lease["parallel"]) == (True, MODEL, CTX, 4)
    assert (lease["resident_config_sha256"], lease["resident_identity_sha256"], lease["invocation_id"]) == ("config-fixture", "identity-fixture", "big")
    assert lease["occupancy"] == "until_completion" and lease["occupancy_model"] == MODEL and not lease.get("resident_trial_id")
    assert lease["campaign_authorization_id"] == "p06"
    # truthful scope: logical API identity + config, physical file explicitly unverified
    assert lease["resident_physical_binding"] == "unverified" and "NOT a GPU byte attestation" in lease["resident_proof_scope"]
    assert seen == [(MODEL, False, {"capture_dir": "D:/unused-by-injected-seam"})]
    s = Store(root)
    try: assert s.read_artifact(lease["resident_capture_ref"])["snapshot"] == snapshot()
    finally: s.close()
    again = RL.reserve_context(None, "big", est, OUT, 60, model_id=MODEL, invocation_id="big")
    assert again["rid"] == lease["rid"] and again["reused"] and len(seen) == 1   # repeat: no second capture, no second charge
    RL.settle(None, lease["rid"], est, 300, 2.0, "ok")
    assert RL.status(None)["physical_holds"] == [] and RL.status(None)["settled"]["in"] == est


def test_gateway_lets_only_a_validated_context_ticket_exceed_the_legacy_caps(env, wire):
    lease, est = big()
    msgs = messages()
    assert RL.validate_ticket(ticket_of(lease)) == (True, None)
    assert gate(lease, request(msgs)) and len(wire) == 1
    RL.settle(None, lease["rid"], 20100, 300, 1.0, "ok")


@pytest.mark.parametrize("asked,out", [(CTX, 1), (CTX - OUT + 1, OUT)])
def test_over_actual_context_is_refused_before_any_lease(env, asked, out):
    with pytest.raises(RL.Refused, match="effective context"):
        RL.reserve_context(None, "over", asked, out, 60, model_id=MODEL, invocation_id="over")
    assert RL.operation(None, "over") is None and RL.status(None)["reserved"]["in"] == 0


def test_wrong_resident_or_incomplete_capture_is_refused(env, monkeypatch):
    for bad in (snapshot(modelKey="other"), snapshot(context_length=0), snapshot(config_sha256=""), snapshot(identity_sha256=None)):
        monkeypatch.setattr(RL, "_harness_snapshot", lambda *a, _bad=bad, **k: _bad)
        with pytest.raises(RL.Refused, match="identity differs or is incomplete"):
            RL.reserve_context(None, "bad", 1000, 100, 60, model_id=MODEL, invocation_id="bad")
    assert RL.operation(None, "bad") is None


@pytest.mark.parametrize("failure", [OSError("settings"), ValueError("json"), RL.subprocess.TimeoutExpired("node", 15)])
def test_capture_failure_is_a_refusal_with_no_lease(env, monkeypatch, failure):
    def boom(*a, **k): raise failure
    monkeypatch.setattr(RL, "_harness_snapshot", boom)
    with pytest.raises(RL.Refused, match="nothing was reserved or sent"):
        RL.reserve_context(None, "cap-fail", 1000, 100, 60, model_id=MODEL, invocation_id="i")
    assert RL.operation(None, "cap-fail") is None


def test_stale_capture_expires_before_admission(env, monkeypatch):
    real, shift, reconcile, calls = time.monotonic, [0], RL._reconcile, [0]
    def later(*a, **k):   # 1st call: operation() lookup before the capture; 2nd: reserve(), after the capture was stamped and before its transaction
        calls[0] += 1
        shift[0] = 31 if calls[0] >= 2 else 0
        return reconcile(*a, **k)
    monkeypatch.setattr(RL, "_reconcile", later)
    monkeypatch.setattr(RL.time, "monotonic", lambda: real() + shift[0])
    with pytest.raises(RL.Refused, match="capture expired"):
        RL.reserve_context(None, "stale", 1000, 100, 60, model_id=MODEL, invocation_id="i")
    assert RL.operation(None, "stale") is None


def test_requires_active_nonfixture_foreground_authorization(bare):
    with pytest.raises(RL.Refused, match="active non-fixture local campaign"):
        RL.reserve_context(None, "no-campaign", 1000, 100, 60, model_id=MODEL, invocation_id="i")
    assert RL.operation(None, "no-campaign") is None
    with pytest.raises(RL.Refused, match="runtime role cap"):
        RL.reserve(None, "still-capped", 20000, 100, 60)


def test_background_and_fixture_modes_are_refused(env, monkeypatch):
    with RL.background_work():
        with pytest.raises(RL.Refused, match="foreground"):
            RL.reserve_context(None, "bg", 1000, 100, 60, model_id=MODEL, invocation_id="i")
    monkeypatch.setenv("HIVE_RESOURCE_FIXTURE", "1")
    with pytest.raises(RL.Refused, match="foreground"):
        RL.reserve_context(None, "fx", 1000, 100, 60, model_id=MODEL, invocation_id="i")
    monkeypatch.delenv("HIVE_RESOURCE_FIXTURE")
    assert RL.operation(None, "bg") is None and RL.operation(None, "fx") is None


def test_campaign_revoked_before_the_transaction_refuses(env):
    root, _ = env
    RL.close_campaign_authorization(root, "p06", "revoked before admission")
    with pytest.raises(RL.Refused, match="active non-fixture local campaign"):
        RL.reserve_context(None, "revoked", 1000, 100, 60, model_id=MODEL, invocation_id="i")
    assert RL.operation(None, "revoked") is None


# ---------------------------------------------------------------- ticket integrity (forged / foreign / stale / reused / wrong actual request)
def ticket_of(lease):
    with M.ticket(lease) as tk: return dict(tk)


def test_ticket_copies_every_field_validate_ticket_compares(env):
    lease, _ = big()
    tk = ticket_of(lease)
    for key in RL.TICKET_BINDING:   # ticket copies every binding key the lease carries (an ordinary lease has no trial id)
        assert (key in tk) == (key in lease) and tk.get(key) == lease.get(key), key
    assert tk["resident_context"] is True and tk["resident_capture_ref"] and tk["resident_identity_sha256"] and tk["invocation_id"] == "big"
    assert RL.validate_ticket(tk) == (True, None)


@pytest.mark.parametrize("field,value", [("resident_context", False), ("resident_context", 1), ("model_id", "other"), ("context_length", CTX + 1),
                                          ("resident_config_sha256", "forged"), ("resident_identity_sha256", "forged"), ("invocation_id", "forged"),
                                          ("resident_capture_ref", "forged"), ("in", 1), ("out", 1), ("timeout_s", 1)])
def test_forged_ticket_fields_are_refused_with_no_request(env, wire, field, value):
    lease, _ = big()
    with pytest.raises(M.Refused, match="resource ticket invalid|runtime role cap"):
        gate(lease, request(messages()), mutate=lambda tk: tk.update({field: value}))
    assert wire == []


def test_missing_discriminator_or_ordinary_lease_cannot_borrow_the_exemption(env, wire):
    lease, _ = big()
    with pytest.raises(M.Refused, match="resource ticket invalid|role cap"):
        gate(lease, request(messages()), mutate=lambda tk: tk.pop("resident_context"))
    RL.settle(None, lease["rid"], 0, 0, 0, "error")
    plain = RL.reserve(None, "plain", 1000, 500, 60)
    with pytest.raises(M.Refused, match="resource ticket invalid"):
        gate(plain, request(messages()), mutate=lambda tk: tk.update(resident_context=True))
    assert wire == []


def test_foreign_stale_and_reused_tickets_are_refused(env, wire):
    root, _ = env
    lease, _ = big()
    tk = ticket_of(lease)
    edit(root, lease["rid"], pid=os.getpid() + 1)                       # foreign owner
    assert RL.validate_ticket(tk) == (False, "lease belongs to another process")
    edit(root, lease["rid"], pid=os.getpid())
    assert RL.validate_ticket(tk, now=lease["expires_at"] + 1) == (False, "lease expired")
    assert gate(lease, request(messages())) and len(wire) == 1
    with M.ticket(lease):
        model = REAL_MODEL.__new__(REAL_MODEL)
        with pytest.raises(M.Refused, match="dispatch already claimed"):
            model._gated_fetch(request(messages()), 60)                 # recreated tickets cannot reuse canonical dispatch
    RL.settle(None, lease["rid"], 1, 1, 1, "ok")
    assert not RL.validate_ticket(tk)[0] and len(wire) == 1


@pytest.mark.parametrize("kind", ["model", "schema", "output", "timeout", "bigger_prompt"])
def test_wrong_actual_request_is_refused_before_send(env, wire, kind):
    lease, est = big()
    req = {"model": request(messages(), model="someone/else"), "schema": request(messages(), schema={"type": "object", "description": "y" * 9000}),
           "output": request(messages(), max_tokens=OUT + 1), "timeout": request(messages()), "bigger_prompt": request(messages(65000))}[kind]
    with pytest.raises(M.Refused, match="resident ticket|exceeds the ticket|timeout exceeds"):
        gate(lease, req, timeout=61 if kind == "timeout" else 60)
    assert wire == []


def test_context_ticket_cannot_exceed_actual_context_even_with_inflated_lease(env, wire):
    root, _ = env
    lease, _ = big()
    edit(root, lease["rid"], context_length=1000)                       # a tampered lease no longer matches the (snapshot-derived) ticket or fits
    with pytest.raises(M.Refused, match="resource ticket invalid"):
        gate(lease, request(messages()))
    assert wire == []


def test_revocation_after_reservation_stops_dispatch(env, wire):
    root, _ = env
    lease, _ = big()
    s = Store(root)
    try:
        a = s.get(RL.AMEND); a["campaign_authorization"]["closed_at"] = "2026-12-05T00:00:00Z"; s.set(RL.AMEND, a)
    finally: s.close()
    with pytest.raises(M.Refused, match="campaign authorization closed"):
        gate(lease, request(messages()))
    assert wire == []


# ---------------------------------------------------------------- source_call
class Fake:
    """Production Model identity contract; the real gateway runs inside call()."""
    hosted = False
    endpoint = "http://127.0.0.1:1/v1"
    mode = "ok"
    last = None
    def __init__(self, out, **kw): self.pol = {"model": {"id": MODEL}}; self._source_dispatch_started = False; Fake.last = self
    def list_models(self):
        if Fake.mode == "presend": raise M.Invalidated("not loaded")
    def ledger(self): return self._ledger
    def call(self, kind, msgs, seed):
        schema = None
        if Fake.mode == "timeout":
            M._TICKET.get()["used"] = True; self._source_dispatch_started = True; self._ledger = [{"status": "timeout"}]
            raise TimeoutError("late")
        gateway = REAL_MODEL.__new__(REAL_MODEL)
        gateway._source_dispatch_deadline = getattr(self, "_source_dispatch_deadline", None)
        raw = gateway._gated_fetch(request(msgs), getattr(self, "timeout", 60))
        self._source_dispatch_started = True
        data = json.loads(raw)
        self._ledger = [{"status": "ok", "response_text": raw.decode()}]
        return {"content": data["choices"][0]["message"]["content"], "usage": data["usage"], "status": "ok"}


@pytest.fixture
def src(env, wire, monkeypatch):
    monkeypatch.setattr(M, "Model", Fake)
    monkeypatch.setattr(M, "_weights_cached", lambda *a: None)
    monkeypatch.setattr(MD, "loaded", lambda *a: True)
    Fake.mode = "ok"
    return env


def call(tmp_path, op="sc", **kw):
    args = dict(in_limit=M.prompt_bound(messages()), out_limit=OUT, timeout_s=60, resident_context=True)
    args.update(kw)
    return M.source_call(tmp_path, tmp_path / "out", messages(), op, 1, **args)


def test_source_call_full_context_success_uses_capture_inside_output(src, wire, tmp_path):
    root, seen = src
    r = call(tmp_path, sdk_root="C:/hive-tools")
    assert r["status"] == "ok" and r["outcome"] == "ok" and len(wire) == 1
    model_id, fixture, kw = seen[0]
    assert (model_id, fixture, kw["sdk_root"]) == (MODEL, False, "C:/hive-tools")
    assert Path_in(tmp_path / "out", kw["capture_dir"]) and (tmp_path / "out" / "resident-capture").is_dir()
    lease = RL.operation(None, "sc")
    assert lease["state"] == "SETTLED" and lease["resident_context"] and lease["settled_usage"]["in"] == 20100


def Path_in(parent, child):
    from pathlib import Path
    return Path(child).resolve().is_relative_to(Path(parent).resolve())


def test_source_call_exact_capture_dir_and_containment(src, tmp_path):
    out = tmp_path / "out"
    exact = out / "deep" / "resident-capture"
    call(tmp_path, "exact", capture_dir=str(exact))
    assert exact.is_dir() and src[1][0][2]["capture_dir"] == str(exact)
    elsewhere = tmp_path / "elsewhere"
    with pytest.raises(M.Refused, match="inside the call's output directory"):
        call(tmp_path, "escape", capture_dir=str(elsewhere))
    with pytest.raises(M.Refused, match="inside the call's output directory"):
        call(tmp_path, "dots", capture_dir=str(out / ".." / "elsewhere"))
    assert not elsewhere.exists() and RL.operation(None, "escape") is None and RL.operation(None, "dots") is None


@pytest.mark.parametrize("kw,exc", [({"stub_endpoint": "http://127.0.0.1:1/v1"}, M.Refused), ({"resident_trial_id": "t"}, M.Refused),
                                    ({"category": "maintenance"}, M.Refused), ({"in_limit": 100}, M.PromptTooLarge), ({"resident_context": "yes"}, ValueError)])
def test_source_call_opt_in_guards_run_before_directory_or_lease(src, tmp_path, kw, exc):
    with pytest.raises(exc):
        call(tmp_path, "guard", **kw)
    assert not (tmp_path / "out").exists() and RL.operation(None, "guard") is None


def test_source_call_refuses_background_fixture_and_unauthorized(src, tmp_path, monkeypatch):
    with RL.background_work():
        with pytest.raises(M.Refused): call(tmp_path, "bg")
    monkeypatch.setenv("HIVE_RESOURCE_FIXTURE", "1")
    with pytest.raises(M.Refused): call(tmp_path, "fx")
    monkeypatch.delenv("HIVE_RESOURCE_FIXTURE")
    RL.close_campaign_authorization(src[0], "p06", "stop")
    with pytest.raises(RL.Refused, match="active non-fixture"): call(tmp_path, "closed")
    assert not any(RL.operation(None, op) for op in ("bg", "fx", "closed"))


def test_presend_failure_settles_zero_and_frees_the_slot(src, tmp_path):
    Fake.mode = "presend"
    with pytest.raises(M.Invalidated) as e:
        call(tmp_path, "pre")
    assert e.value.lease_sent is False
    lease = RL.operation(None, "pre")
    assert lease["state"] == "SETTLED" and lease["outcome"] == "error" and (lease["settled_usage"]["in"], lease["settled_usage"]["out"]) == (0, 0)
    st = RL.status(None)
    assert st["physical_holds"] == [] and st["reserved"]["in"] == 0 and st["settled"]["in"] == 0
    assert RL.reserve(None, "next", 10, 10, 10)["state"] == "RESERVED"


def test_uncertain_send_keeps_its_slot_across_expiry_death_and_idle_inventory(src, tmp_path):
    root, _ = src
    Fake.mode = "timeout"
    with pytest.raises(TimeoutError) as e:
        call(tmp_path, "unk")
    rid = e.value.lease_rid
    assert e.value.lease_sent is True
    for label, change in (("fresh", {}), ("expired", {"expires_at": 0}), ("dead-owner", {"pid": 2 ** 22 + 11, "token": "gone"})):
        edit(root, rid, **change)
        lease = RL.operation(None, "unk")
        assert lease["state"] == "UNKNOWN" and lease["completion_observed"] is False, label
        assert RL.status(None)["physical_holds"] == [rid], label
        assert not RL.eligible(None, 10, 10, 10)[0]
        with pytest.raises(RL.Refused, match="another lease is live"): RL.reserve(None, "new-" + label, 10, 10, 10)
        with pytest.raises(RL.Refused, match="remains held"): RL.reconcile_occupancy(None, rid, authority="idle inventory is not proof")
        if label == "dead-owner":
            with pytest.raises(RL.Refused, match="only its owner"): RL.settle(None, rid, 1, 1, 1, "ok")
    edit(root, rid, pid=os.getpid(), token=RL._start_token(os.getpid()))
    RL.settle(None, rid, 20100, 300, 3.0, "ok")                           # only the original owner's positive response releases it
    assert RL.status(None)["physical_holds"] == [] and RL.reserve(None, "after", 10, 10, 10)["state"] == "RESERVED"


def test_reserved_context_lease_stays_held_after_expiry_or_owner_death(env):
    root, _ = env
    lease, _ = big()
    edit(root, lease["rid"], expires_at=0)
    assert RL.status(None)["physical_holds"] == [lease["rid"]]
    edit(root, lease["rid"], pid=2 ** 22 + 13, token="gone")
    with pytest.raises(RL.Refused, match="another lease is live"): RL.reserve(None, "n", 10, 10, 10)
    assert RL.operation(None, "big")["state"] == "UNKNOWN"


def test_canonical_dispatch_claim_is_atomic_across_ticket_copies(env):
    from concurrent.futures import ThreadPoolExecutor
    lease, _ = big()
    def consume(_):
        try:
            RL.claim_ticket(ticket_of(lease))
            return True
        except RL.Refused:
            return False
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(consume, range(2))) == [False, True]
    current = RL.operation(None, "big")
    assert current["dispatch_claim"]["invocation_id"] == "big"
    assert current["state"] == "RESERVED" and current["occupancy"] == "until_completion"


def test_capture_deadline_refuses_before_reservation(src, tmp_path, monkeypatch, wire):
    clock = [100.0]
    monkeypatch.setattr(M.time, "monotonic", lambda: clock[0])
    def slow_capture(*args, **kwargs):
        assert kwargs["deadline"] == 105.0
        clock[0] = 106.0
        return snapshot()
    monkeypatch.setattr(RL, "_harness_snapshot", slow_capture)
    with pytest.raises(RL.Refused, match="deadline exhausted"):
        call(tmp_path, "capture-expired", dispatch_deadline=105.0)
    assert RL.operation(None, "capture-expired") is None and wire == []


def test_setup_deadline_settles_zero_without_dispatch(src, tmp_path, monkeypatch, wire):
    clock = [100.0]
    monkeypatch.setattr(M.time, "monotonic", lambda: clock[0])
    def slow_setup(self): clock[0] = 106.0
    monkeypatch.setattr(Fake, "list_models", slow_setup)
    with pytest.raises(M.Refused, match="deadline exhausted") as exc:
        call(tmp_path, "setup-expired", dispatch_deadline=105.0)
    assert exc.value.lease_sent is False and wire == []
    lease = RL.operation(None, "setup-expired")
    assert lease["state"] == "SETTLED" and lease["settled_usage"]["in"] == lease["settled_usage"]["out"] == 0
    assert not lease.get("dispatch_claim") and RL.status(None)["physical_holds"] == []


def test_transport_timeout_uses_time_left_after_setup(src, tmp_path, monkeypatch):
    clock, sent = [100.0], []
    monkeypatch.setattr(M.time, "monotonic", lambda: clock[0])
    def slow_setup(self): clock[0] = 103.0
    monkeypatch.setattr(Fake, "list_models", slow_setup)
    transport = M._local_response
    def wire(req, timeout):
        sent.append(timeout)
        return transport(req, timeout)
    monkeypatch.setattr(M, "_local_response", wire)
    assert call(tmp_path, "remaining", dispatch_deadline=105.0)["status"] == "ok"
    assert sent == [2.0]


def test_resident_capture_subprocess_timeout_tracks_remaining(monkeypatch):
    monkeypatch.setattr(RL.time, "monotonic", lambda: 100.0)
    assert RL._capture_timeout(102.5) == 2.5
    assert RL._capture_timeout(200.0) == 15
    with pytest.raises(RL.Refused, match="deadline exhausted"):
        RL._capture_timeout(100.0)
