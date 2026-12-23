"""hive.gpu_swap and the on-demand backend. Everything here is STUBBED: HexGenieOS big_model is a fake, model replies come from a local stub server.
No model is loaded and no GPU is touched."""
import copy
import hashlib
import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from hive import discovery as D, gpu_swap as GS, m2_model as M, model_choice as MC, model_dispatch as MD, roster as R
from hive.storage import Store
from test_discovery import env, fake_runs  # noqa: F401 - fixtures
import test_model_route_default as TR

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
BIG, GPT = "qwen4-35b-a3b-nvfp4", "openai/gpt-oss-20b"
ORNITH, QUICK, EYES, EMBED = "ornith-1.0-9b", "qwen35-9b-antidoom", "qwen/qwen3.8-27b", "text-embedding-nomic-embed-text-v1.5"


class FakeBig:
    """Stands in for `python -m scaffold.gateway.big_model`: `everyday` says whether gpt-oss is loaded."""

    def __init__(self, fail_start=False, fail_stop=False):
        self.calls, self.up, self.everyday, self.fail_start, self.fail_stop = [], False, True, fail_start, fail_stop
        self.owner = None  # who started the running instance: None = by hand

    def hand_start(self):
        self.up, self.everyday, self.owner = True, False, None

    def __call__(self, verb, cfg, timeout, owner=None, target=None, module=None):
        self.calls.append(verb)
        if verb == "status":
            return 0, json.dumps({"started": self.up, "port_open": self.up, "healthy": True if self.up else None, "problems": [], "pids": [1] if self.up else [],
                                  "owner": self.owner if self.up else None})
        if verb == "start":
            self.everyday, self.owner = False, owner
            if self.fail_start:
                self.up = True  # half started: the state HexGenieOS keeps until `stop`
                return 1, "boom"
            self.up = True
            return 0, "ready"
        if self.fail_stop:
            return 1, "stuck"
        self.up, self.everyday = False, True
        return 0, "stopped"

    def n(self, verb):
        return self.calls.count(verb)


def join(c, tmp, model_id, check=True, **pins):
    """Make a member ready in this config copy: stub weights as its pins, an ACTIVE test approval bound by sha256, a load-check receipt. STUBBED."""
    weights = tmp / (model_id.replace("/", "_") + ".bin")
    weights.write_bytes(b"stub weights")
    pins = dict({"file": str(weights), "bytes": 12, "sha256": hashlib.sha256(b"stub weights").hexdigest()}, **pins)
    r = c["roster"]["models"][model_id]
    base = next((e for e in c["backends"]["list"] if e["id"] == model_id), r)
    base.update(pins)
    r.pop("extra_files", None)
    r.pop("blocked", None)
    a = json.loads((ROOT / "build" / "prototype" / "approvals" / f"{BIG}.approval.DRAFT.json").read_text(encoding="utf-8"))
    a.update(status="active", approver="TEST", approved_at="TEST", model_id=model_id, model_file_sha256=pins["sha256"], endpoint=base["endpoint"])
    ap = tmp / (weights.stem + ".approval.json")
    ap.write_text(json.dumps(a), encoding="utf-8")
    bound = {"approval_path": str(ap), "approval_sha256": hashlib.sha256(ap.read_bytes()).hexdigest()}
    base.update(bound)
    r.update(bound)
    if check:
        path = R.receipt_path(model_id, c)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"ok": True, "sha256": pins["sha256"], "approval_sha256": bound["approval_sha256"]}), encoding="utf-8")
    return c


def config(**on_demand):
    c = copy.deepcopy(MD.load(None))
    # tests start from an unapproved team and join() what they need, whatever the shipped config has switched on
    for e in [*c["roster"]["models"].values(), *(b for b in c["backends"]["list"] if b["id"] in c["roster"]["models"] and b["id"] != EYES)]:
        if "approval_sha256" in e:
            e["approval_sha256"] = None
    c["on_demand"].update({"idle_s": 0, "queue_wait_s": 2, "resident_wait_s": 2, "guest_wait_s": 2}, **on_demand)
    return c


@pytest.fixture
def team(tmp_path):
    """config() with the named members ready."""
    def make(*ids, **on_demand):
        c = config(**on_demand)
        for i in ids or (BIG,):
            join(c, tmp_path, i)
        return c
    return make


@pytest.fixture
def big(monkeypatch):
    f = FakeBig()
    monkeypatch.setattr(GS, "_big", f)
    monkeypatch.setattr(GS, "POLL_S", 0.05)
    return f


def test_failed_start_restores_the_everyday_model_and_says_why(big, team):
    big.fail_start = True
    with pytest.raises(GS.SwapError) as e:
        with GS.session(BIG, team()):
            raise AssertionError("must not run")
    assert e.value.code == "swap_start_failed" and big.everyday and not big.up and not GS.holding()
    assert MC.classify("MODEL_UNAVAILABLE", f"fallback P0: {e.value}") == ("retryable", "swap_start_failed")


def test_restore_that_cannot_be_proven_is_loud_and_kept_for_recovery(big, team):
    big.fail_stop = True
    cfg = team()
    with pytest.raises(GS.SwapError, match="swap_restore_failed"):
        with GS.session(BIG, cfg):
            pass
    assert (GS.state_dir(cfg) / "swap.json").is_file() and not GS.holding()
    with pytest.raises(GS.SwapError):
        with GS.resident(cfg, wait_s=0):
            raise AssertionError("must not run")
    big.fail_stop = False
    GS.restore(cfg)
    assert big.everyday and not (GS.state_dir(cfg) / "swap.json").exists()
    assert MC.classify("MODEL_UNAVAILABLE", "swap_restore_failed: x")[0] == "stop"


def test_two_jobs_share_one_load(big, team):
    cfg = team()
    with GS.group():
        for _ in range(2):
            with GS.session(BIG, cfg):
                assert big.up
        assert big.up and big.n("start") == 1 and big.n("stop") == 0
    assert big.n("stop") == 1 and big.everyday


def test_cancel_and_failure_stop_at_once(big, team):
    cfg = team(idle_s=3600)
    with pytest.raises(KeyboardInterrupt):
        with GS.session(BIG, cfg):
            raise KeyboardInterrupt
    assert big.everyday and not GS.holding()
    with GS.group():
        with GS.session(BIG, cfg) as s:
            s.failed()
        assert big.everyday


HOLDER = """
import os, sys, time
from pathlib import Path
from hive import gpu_swap as GS
d = Path(os.environ["HIVE_SWAP_DIR"]); d.mkdir(parents=True, exist_ok=True)
assert GS._try_lock(d / "owner.lock") is not None
print("held", flush=True)
sys.stdin.read()
"""


def test_two_processes_cannot_both_swap(big, team):
    cfg = team()
    p = subprocess.Popen([sys.executable, "-c", HOLDER], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, cwd=ROOT / "src")
    try:
        assert p.stdout.readline().strip() == "held"
        with pytest.raises(GS.SwapError, match="swap_queue_timeout"):
            with GS.session(BIG, cfg):
                raise AssertionError("must not run")
        assert big.calls == []
        with pytest.raises(GS.SwapError, match="swap_in_progress"):
            GS.restore(cfg)
    finally:
        p.communicate("", timeout=30)
    with GS.session(BIG, cfg):  # the holder died: the OS freed the lock
        assert big.up


def test_never_starts_while_a_job_uses_the_everyday_model(big, team):
    cfg = team()
    with GS.resident(cfg):
        with pytest.raises(GS.SwapError, match="swap_queue_timeout"):
            with GS.session(BIG, cfg):
                raise AssertionError("must not run")
    assert big.n("start") == 0


def test_desktop_request_during_a_load_is_told_at_once_and_never_swaps(big, team):
    cfg = team()
    loading, release = threading.Event(), threading.Event()

    def slow(verb, c, timeout, **kw):
        if verb == "start":
            loading.set()
            assert release.wait(20)
        return big(verb, c, timeout, **kw)

    GS._big = slow  # monkeypatch (the fixture) restores it

    def job():
        with GS.session(BIG, cfg):
            pass
    t = threading.Thread(target=job)
    t.start()
    try:
        assert loading.wait(10)
        for state in ("off", "loading"):
            with GS.interactive(state, cfg) as c:
                assert c["model"] is None and c["reason"] == "swap_in_progress"
        with pytest.raises(GS.SwapError, match="swap_in_progress"):
            with GS.resident(cfg, wait_s=0):
                raise AssertionError("must not run")
    finally:
        release.set()
        t.join(20)
    assert big.n("start") == 1 and big.everyday


def test_desktop_uses_what_is_running_and_never_swaps(big, team):
    cfg = team()
    with GS.interactive("off", cfg) as c:
        assert (c["model"], c["role"], c["reason"]) == (GPT, "medium", "preferred_is_running") and c["endpoint"] == "http://localhost:1234/v1"
    with GS.interactive("off", cfg, {"task_type": "planning"}) as c:  # a large job that is urgent stays on what is running
        assert (c["model"], c["job_role"], c["preferred"], c["reason"]) == (GPT, "large", BIG, "running_model_used_no_swap_for_interactive")
    with GS.interactive("ready", cfg) as c:  # the big model is up and approved: use it
        assert (c["model"], c["role"]) == (BIG, "large")
    with GS.interactive("ready", config()) as c:  # up but not approved: not used
        assert c["model"] is None and c["reason"] == "gpu_held_by_unapproved_model"
    assert big.calls == []


def test_desktop_uses_a_member_loaded_by_hand(big, team, monkeypatch):
    monkeypatch.setattr(GS, "_loaded", lambda endpoint, model: model == ORNITH)
    with GS.interactive("off", team(ORNITH)) as c:
        assert c["model"] == ORNITH
    with GS.interactive("off", config()) as c:  # nobody joined: never asked, the everyday model
        assert c["model"] == GPT
    assert big.calls == []


# ---------------------------------------------------------------- the roster
ALL = (BIG, ORNITH, QUICK, EMBED)


@pytest.mark.parametrize("job,role,model", [
    ({}, "medium", GPT), ({"task_type": "site.ref-extract"}, "medium", GPT), ({"task_type": "long-document"}, "large", BIG), ({"input_tokens": 9000}, "large", BIG),
    ({"task_type": "small-code"}, "code", ORNITH), ({"task_type": "classify"}, "quick", QUICK), ({"needs_embeddings": True}, "embed", EMBED),
    ({"needs_vision": True}, "vision", None), ({"role": "large", "task_type": "classify"}, "large", BIG)])
def test_each_role_reaches_its_model(team, job, role, model):
    got = R.chain(job, team(*ALL))
    assert (got["role"], got["chain"][:1]) == (role, [model] if model else []) and got["why"]


def test_a_missing_member_falls_back_and_says_what_is_missing(team):
    cfg = team()  # only the big model and the incumbent are ready
    got = R.chain({"task_type": "small-code"}, cfg)
    assert got["chain"] == [GPT] and got["skipped"] == [{"backend": i, "missing": R.problems(i, cfg)} for i in (ORNITH, "flint-v1.1")]
    assert R.chain({"task_type": "planning"}, config())["chain"] == [GPT]
    assert R.chain({"task_type": "planning", "input_tokens": 40000}, config())["chain"] == []  # does not fit the everyday context: no pretend fallback
    mc = MC.choose("small-code", evidence={"schema": "hive-model-choice-evidence-v1", "rows": []}, cfg=team(ORNITH))
    assert (mc["backend"], mc["role"], mc["reason"]) == (ORNITH, "code", "role_primary") and [r["backend"] for r in mc["rank"]][1] == GPT


def test_an_unapproved_or_unchecked_member_is_never_used(big, team, tmp_path):
    shipped = config()
    cls = next(iter(shipped["classes"]))
    assert R.ready_ids(shipped) == [GPT] and [e["id"] for e in MC.eligible(shipped) if not e["hosted"]] == [GPT]
    for i in (BIG, ORNITH, QUICK, EYES, EMBED):
        assert MD.plan(tmp_path, cls, i, shipped)["executed_model"] != i
    with pytest.raises(M.Refused, match="not an approved team member"):
        with GS.session(BIG, shipped):
            raise AssertionError("must not run")
    unchecked = join(config(), tmp_path, ORNITH, check=False)
    assert R.problems(ORNITH, unchecked) == ["load check not passed"] and ORNITH not in R.chain({"task_type": "small-code"}, unchecked)["chain"]
    edited = team(ORNITH)
    Path(R.entry(ORNITH, edited)["approval_path"]).write_text("{}", encoding="utf-8")
    assert not R.ready(ORNITH, edited) and big.calls == []
    assert all(e.get("measured") is not True for i, e in shipped["qualified"].items() if i in (BIG, ORNITH, QUICK, EYES))


def test_a_ready_member_runs_without_any_measured_score(tmp_path, team):
    cfg = team(ORNITH)
    assert cfg["qualified"][ORNITH]["measured"] is False and MD.plan(tmp_path, next(iter(cfg["classes"])), ORNITH, cfg)["executed_model"] == ORNITH
    assert ORNITH in GS.on_demand_ids(cfg) and ORNITH not in GS.on_demand_ids(config())  # until approved it behaves as before


def test_an_lm_studio_member_is_a_tenant_like_the_big_one(big, team):
    cfg = team(ORNITH)
    with GS.session(ORNITH, cfg):
        assert big.up and GS.running(cfg) == ORNITH
        assert [r for r in R.status(cfg) if r["state"] == "running"][0]["id"] == ORNITH
    assert big.everyday and big.n("start") == 1 and big.n("stop") == 1 and GS.running(cfg) is None


def test_a_lane_holding_another_member_is_never_adopted(big, team, monkeypatch):
    big.hand_start()
    monkeypatch.setattr(GS, "_status", lambda cfg, target=None, module=None: {"started": True, "loaded": False, "healthy": True, "owner": None, "problems": []})
    cfg = team(QUICK)
    with pytest.raises(GS.SwapError, match="swap_start_failed"):
        with GS.session(QUICK, cfg):
            raise AssertionError("must not run")
    assert big.up and big.calls == [] and not (GS.state_dir(cfg) / "swap.json").exists() and not GS.holding()


def test_jobs_for_the_loaded_member_go_before_a_different_one(big, team):
    cfg = team(BIG, ORNITH, queue_wait_s=20)
    order, inside = [], threading.Event()

    def job(backend):
        with GS.session(backend, cfg):
            order.append(backend)
    with GS.group():
        with GS.session(BIG, cfg):
            other = threading.Thread(target=job, args=(ORNITH,))
            other.start()
            same = threading.Thread(target=job, args=(BIG,))
            same.start()
            deadline = time.monotonic() + 10
            while not (GS._live(GS.state_dir(cfg), GS._want(BIG)) and GS._live(GS.state_dir(cfg), GS._want(ORNITH))) and time.monotonic() < deadline:
                time.sleep(0.02)
    same.join(20)
    other.join(20)
    assert order == [BIG, ORNITH] and big.n("start") == 2 and big.everyday


def test_a_small_member_sits_beside_and_is_dropped_only_if_we_caused_the_load(big, team, monkeypatch):
    cfg = team(EMBED, ORNITH)
    seen, loaded = [], {"now": False}

    def adapter(verb, c, timeout, **kw):
        seen.append(verb)
        return 0, json.dumps({"loaded": loaded["now"]})
    monkeypatch.setattr(GS, "_big", adapter)
    with GS.beside(EMBED, cfg):
        pass
    assert seen == ["status", "drop"]
    loaded["now"] = True
    seen.clear()
    with GS.beside(EMBED, cfg):
        pass
    assert seen == ["status"]
    with pytest.raises(M.Refused, match="does not fit beside"):
        with GS.beside(ORNITH, cfg):
            raise AssertionError("must not run")


def test_the_load_check_writes_the_receipt_only_after_a_healthy_load(big, tmp_path):
    cfg = join(config(), tmp_path, ORNITH, check=False)
    big.fail_start = True
    with pytest.raises(GS.SwapError, match="swap_start_failed"):
        R.check(ORNITH, cfg)
    assert not R.ready(ORNITH, cfg) and big.everyday
    big.fail_start = False
    assert "answered" in R.check(ORNITH, cfg) and R.ready(ORNITH, cfg) and big.everyday
    with pytest.raises(M.Refused, match="approval not activated"):
        R.check(QUICK, cfg)
    big.hand_start()
    with pytest.raises(M.Refused, match="loaded by someone else"):
        R.check(ORNITH, cfg)
    assert big.up


def test_adding_a_non_chat_entry_needs_no_router_change(tmp_path):
    cfg = config()
    video = "some-video-model"
    cfg["roster"]["models"][video] = {"role": "video", "description": "stub", "jobs": "video", "engine": "wan2gp", "placement": "swap",
                                      "adapter": "scaffold.gateway.wan_lane", "endpoint": "http://127.0.0.1:7862/", "context": 1, "approval_path": "", "approval_sha256": None}
    cfg["roster"]["roles"]["video"] = [video]
    cfg["roster"]["rules"].append({"role": "video", "when": "a clip", "task_types": ["video"]})
    join(cfg, tmp_path, video)
    assert R.chain({"task_type": "video"}, cfg)["chain"] == [video] and video in GS.on_demand_ids(cfg)
    assert GS.adapter(video, cfg) == "scaffold.gateway.wan_lane" and video not in M.list_backends(cfg)


# ---------------------------------------------------------------- the whole discovery path, with a stub server standing in for the big model's endpoint
@pytest.fixture
def stub_big(tmp_path, monkeypatch, big):
    import m2_stub_server as STUB
    srv = STUB.make_server({"R": ["no code here"] * 4}, 0, str(tmp_path / "req.jsonl"), model_id=BIG)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    cfg = config()
    next(x for x in cfg["backends"]["list"] if x["id"] == BIG)["endpoint"] = f"http://127.0.0.1:{srv.server_port}/v1"
    join(cfg, tmp_path, BIG)
    monkeypatch.setattr(M, "_gate_state", lambda: "off")  # the fixture ledger refuses live calls; this "live" endpoint is the stub
    yield SimpleNamespace(cfg=cfg, big=big)
    srv.shutdown()


def run(env, cfg):  # noqa: F811
    store = env[0]
    gap = TR.Q.G.run_goal(store, TR.Q.G.make_contract(TR.GOAL, TR.INS, allow_discovery=False), TR.INS)["gap_ref"]
    s = Store(store)
    try:
        exp = D.open_experiment(s, gap, budget={"calls": 1, "proposals": 1}, proposer_model=BIG)["exp_id"]
    finally:
        s.close()
    return D.run_experiment(store, exp, requested_model=BIG, dispatch_cfg=cfg)


def test_discovery_loads_runs_and_restores_stubbed(env, fake_runs, stub_big):  # noqa: F811
    d = run(env, stub_big.cfg)
    assert d["ledger"]["calls"] == 1, d.get("reason")
    assert stub_big.big.n("start") == 1 and stub_big.big.n("stop") == 1 and stub_big.big.everyday and not d.get("swap_restore_failed")


def test_discovery_failed_start_is_a_clear_result_with_no_call_stubbed(env, fake_runs, stub_big):  # noqa: F811
    stub_big.big.fail_start = True
    d = run(env, stub_big.cfg)
    assert d["state"] == "MODEL_UNAVAILABLE" and "swap_start_failed" in d["reason"] and d["ledger"]["calls"] == 0 and stub_big.big.everyday


# ---------------------------------------------------------------- ownership and stop states
def test_restore_never_stops_a_model_started_by_hand(big, team):
    cfg = team()
    big.hand_start()
    with pytest.raises(GS.SwapError, match="swap_not_ours.*big_model stop"):
        GS.restore(cfg)
    assert big.up and big.n("stop") == 0 and MC.classify("MODEL_UNAVAILABLE", "swap_not_ours: x") == ("stop", "swap_not_ours")


def swap_file(cfg, **state):
    d = GS.state_dir(cfg)
    d.mkdir(parents=True, exist_ok=True)
    (d / "swap.json").write_text(json.dumps(dict({"backend": BIG, "phase": "ready", "jobs": 1}, **state)), encoding="utf-8")
    return d / "swap.json"


@pytest.mark.parametrize("state", [{"token": "mine"}, {}])
def test_leftover_state_does_not_license_stopping_another_instance(big, state, team):
    cfg = team()
    f = swap_file(cfg, **state)
    big.hand_start()
    for _ in range(2):  # a later job, then the operator: reported each time, left running
        with pytest.raises(GS.SwapError, match="swap_not_ours"):
            with GS.resident(cfg):
                raise AssertionError("must not run")
    assert big.up and big.n("stop") == 0 and f.is_file()
    with GS.interactive("off", cfg) as c:
        assert c["model"] is None and c["reason"] == "gpu_held_outside_hive"
    big.up, big.everyday = False, True  # the operator stopped it
    GS.restore(cfg)
    assert not f.exists()


def test_crash_between_start_and_record_is_recovered_by_the_owner_token(big, team):
    cfg = team()
    f = swap_file(cfg, phase="loading", token="mine")  # HIVE died after `start` was launched
    big.up, big.everyday, big.owner = True, False, "mine"
    GS.restore(cfg)
    assert big.everyday and big.n("stop") == 1 and not f.exists()


def test_replaced_during_a_job_is_left_running_and_reported(big, team):
    cfg = team()
    with pytest.raises(GS.SwapError, match="swap_not_ours"):
        with GS.session(BIG, cfg):
            big.hand_start()
    assert big.up and big.n("stop") == 0 and not GS.holding()


def test_never_starts_with_a_helper_that_cannot_record_ownership(big, monkeypatch, team):
    def old(verb, cfg, timeout, **kw):
        rc, text = big(verb, cfg, timeout, **kw)
        return rc, json.dumps({k: v for k, v in json.loads(text).items() if k != "owner"}) if verb == "status" else text
    monkeypatch.setattr(GS, "_big", old)
    with pytest.raises(GS.SwapError, match="swap_start_failed"):
        with GS.session(BIG, team()):
            raise AssertionError("must not run")
    assert big.n("start") == 0


# ---------------------------------------------------------------- an unproven restore is a stop state
def finished_as(env, monkeypatch, cfg, state):  # noqa: F811
    """run_experiment around a loop that used the big model and finished as `state`."""
    def loop(*a):
        gpu, swap = a[-2], a[-1]
        swap.append(gpu.enter_context(GS.session(BIG, cfg)))
        raise D._End(state, "the finished result")
    monkeypatch.setattr(D, "_loop", loop)
    store = env[0]
    gap = TR.Q.G.run_goal(store, TR.Q.G.make_contract(TR.GOAL, TR.INS, allow_discovery=False), TR.INS)["gap_ref"]
    s = Store(store)
    try:
        exp = D.open_experiment(s, gap, budget={"calls": 1, "proposals": 1}, proposer_model=BIG)["exp_id"]
    finally:
        s.close()
    return D.run_experiment(store, exp, requested_model=BIG, dispatch_cfg=cfg)


def test_a_pass_restores_before_it_is_reported_even_inside_a_group(env, big, monkeypatch, team):  # noqa: F811
    with GS.group():
        d = finished_as(env, monkeypatch, team(), "CANDIDATE_PASSED")
        assert d["state"] == "CANDIDATE_PASSED" and big.n("stop") == 1 and big.everyday


def test_unproven_restore_stops_the_experiment_and_keeps_the_result(env, big, monkeypatch, team):  # noqa: F811
    big.fail_stop = True
    with GS.group():
        d = finished_as(env, monkeypatch, team(), "CANDIDATE_PASSED")
    assert d["state"] == "MODEL_UNAVAILABLE" and d["swap_restore_failed"] and "swap_restore_failed" in d["reason"]
    assert d["result_before_restore_failure"] == {"state": "CANDIDATE_PASSED", "reason": "the finished result"}
    import g3_qualify as Q
    assert Q._fallback({"backend": BIG, "rank": []}, d) is None


def test_sealed_campaign_dispatches_nothing_after_an_unproven_restore(tmp_path, monkeypatch):
    import g3_qualify as Q
    ran = []
    ledger = dict.fromkeys(("calls", "proposals", "container_runs", "in_tokens", "out_tokens", "wall_s"), 0)

    def run(store, exp, **kw):
        ran.append(exp)
        return {"exp_id": exp, "state": "MODEL_UNAVAILABLE", "reason": "swap_restore_failed: x", "swap_restore_failed": True, "ledger": ledger, "proposals": [],
                "frozen_sha": "f", "frozen": {"proposer": {"model": BIG}}}
    monkeypatch.setattr(Q.D, "experiments", lambda s, g: [])
    monkeypatch.setattr(Q.D, "open_experiment", lambda *a, **k: {"exp_id": f"e{len(ran)}"})
    monkeypatch.setattr(Q.D, "run_experiment", run)
    Store(tmp_path / "s").close()
    a = SimpleNamespace(model=BIG, stub_endpoint=None, manifest=None)
    out = Q._sealed_campaign(a, tmp_path / "s", {"label": "x", "capability": "site.ref-extract"}, "gap", None)
    assert ran == ["e0"] and out["swap_restore_failed"]
