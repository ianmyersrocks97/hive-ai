import json, os, shutil, subprocess, sys, time
import pytest
from hive import resource_leases as RL
from hive.storage import Store

CAMP = {"limits": {"processed_input_tokens": 100000, "output_tokens": 20000}, "operating_window": {"end": "2999-01-01T00:00:00Z"}}
SRC = os.path.join(os.path.dirname(__file__), "..", "src")


# ---------------------------------------------------------------- fixture mode (explicit isolated stub allocation on the caller's own store)
@pytest.fixture
def root(tmp_path):
    return tmp_path / "st"


def test_fixture_amendment_is_a_flagged_calibration_on_the_callers_store(root):
    st = RL.status(root)
    assert st["mode"] == "fixture" and st["ceilings"] == {"in": 1000000, "out": 1000000, "active_s": 900} and st["ceiling_source"]["in"] == "fixture"
    s = Store(root)
    assert s.get("resources/amendment")["fixture"] is True and s.get("resources/amendment")["version"] == 2     # a flagged fixture record: never mistaken for live accounting
    s.close()


def test_reserve_settle_idempotent_and_single_lease(root):
    a = RL.reserve(root, "op1", 4000, 2000, 120)
    assert a["rid"].startswith("rf-") and RL.reserve(root, "op1", 4000, 2000, 120)["rid"] == a["rid"]   # same operation key: one charge
    assert RL.status(root)["reserved"]["in"] == 4000
    with pytest.raises(RL.Refused, match="another lease is live"):
        RL.reserve(root, "op2", 10, 10, 10)
    RL.settle(root, a["rid"], 3000, 500, 40.5, "ok")
    RL.settle(root, a["rid"], 9, 9, 9, "ok")                                          # second settle changes nothing
    st = RL.status(root)
    assert st["settled"]["in"] == 3000 and st["settled"]["out"] == 500 and st["reserved"]["in"] == 0 and st["settled"]["active_s"] == 40.5
    assert st["throughput"]["tokens_per_active_s"] == round(3500 / 40.5, 2)
    RL.reserve(root, "op2", 10, 10, 10)


def test_exhaustion_expiry_paid_role_cap_and_grant(root):
    with pytest.raises(RL.Refused, match="active_s remaining"):
        RL.reserve(root, "big", 10, 10, 1000)
    with pytest.raises(RL.Refused, match="paid"):
        RL.reserve(root, "p", 1, 1, 1, category="paid_teacher")
    with pytest.raises(RL.Refused, match="role cap"):
        RL.reserve(root, "huge", 4097, 10, 10)                                           # one complete packet is <= 4096 in / 2048 out
    with pytest.raises(RL.Refused, match="role cap"):
        RL.reserve(root, "huge2", 10, 2049, 10)
    assert RL.eligible(root, 10, 10, 60)[0] and not RL.eligible(root, 10, 10, 60, category="hosted_inference")[0]
    now = time.time()
    a = RL.reserve(root, "e", 100, 100, 100, now=now)
    assert RL.reconcile(root, now + 1801) == [a["rid"]]                               # expired -> UNKNOWN, still charged in full
    assert RL.status(root, now + 1801)["reserved"]["active_s"] == 100
    RL.settle(root, a["rid"], 50, 20, 7, "timeout")
    assert RL.status(root)["reserved"]["active_s"] == 0
    with pytest.raises(ValueError):
        RL.grant(root, active_s=100)                                                  # a grant needs an authority
    assert RL.grant(root, active_s=100, authority="test")["ceilings"]["active_s"] == 1000


def test_dead_owner_is_decided_by_pid_start_token_not_pid_alone(root):
    a = RL.reserve(root, "pidreuse", 10, 10, 10)
    assert RL.reconcile(root) == []                                                   # this very process, matching start token: alive
    s = Store(root); l = s.get("resources/lease/" + a["rid"]); l["token"] = "1"; s.set("resources/lease/" + a["rid"], l); s.close()   # a REUSED pid has another start time
    assert RL.reconcile(root) == [a["rid"]] and RL.status(root)["unknown_leases"] == [a["rid"]]
    RL.reserve(root, "next", 10, 10, 10)                                              # an owner-dead lease no longer blocks, but stays charged until settled
    assert RL.status(root)["reserved"]["in"] == 20


# ---------------------------------------------------------------- canonical accounting: one store for every caller, no replenishment
@pytest.fixture
def canon(tmp_path, monkeypatch):
    monkeypatch.delenv("HIVE_RESOURCE_FIXTURE", raising=False)
    c = tmp_path / "canon"; Store(c).close()
    camp = tmp_path / "camp.json"; camp.write_text(json.dumps(CAMP))
    cfg = json.loads(RL.AMEND_FILE.read_text(encoding="utf-8")); cfg["accounting"]["canonical_store"] = str(c).replace("\\", "/")
    cf = tmp_path / "cfg.json"; cf.write_text(json.dumps(cfg))
    monkeypatch.setattr(RL, "AMEND_FILE", cf)
    rep = RL.migrate(campaign_file=camp)
    assert rep["amendment"] == "created"
    return c, cf


def test_every_caller_store_books_in_the_one_canonical_store(canon, tmp_path):
    c, _ = canon
    a, b = tmp_path / "A", tmp_path / "B"
    lease = RL.reserve(a, "x", 1000, 500, 60)
    assert lease["rid"].startswith("rl-") and RL.status(b)["reserved"]["in"] == 1000 and RL.status(b)["accounting_store"].lower().endswith("canon")
    with pytest.raises(RL.Refused, match="another lease is live"):
        RL.reserve(b, "y", 10, 10, 10)                                                # a second caller store cannot run concurrently with the first
    RL.settle(b, lease["rid"], 800, 200, 5, "ok")                                     # any store can settle: routed by reservation id
    assert RL.status(a)["settled"]["in"] == 800
    for p in (a, b):                                                                  # no second DB / no accounting keys in the callers' stores
        assert not (p / "hive.sqlite3").exists() or Store(p).get("resources/usage") is None
    assert RL.eligible(None, 10, 10, 10)[0]                                           # None = the canonical store itself


@pytest.mark.parametrize("authorized_campaign", [False, True])
def test_readiness_and_reservation_agree_while_a_heavy_slot_is_occupied(canon, authorized_campaign):
    c, _ = canon
    if authorized_campaign:
        RL.authorize_campaign(c, "readiness", "explicit isolated test")
    lease = RL.reserve(None, "running", 100, 50, 10)
    before = RL.status(None)
    assert before["live_leases"] == [lease["rid"]] and before["gpu_concurrency"] == 1
    for category in RL.LOCAL:
        ok, reason = RL.eligible(None, 10, 10, 10, category=category)
        assert not ok and "another lease is live" in reason and lease["rid"] in reason
    assert RL.status(None)["reserved"] == before["reserved"]
    assert RL.status(None)["settled"] == before["settled"]
    with pytest.raises(RL.Refused, match="another lease is live"):
        RL.reserve(None, "new", 10, 10, 10)
    assert RL.reserve(None, "running", 100, 50, 10)["reused"] is True
    RL.settle(None, lease["rid"], 80, 20, 1, "ok")
    assert RL.eligible(None, 10, 10, 10)[0]
    next_lease = RL.reserve(None, "new", 10, 10, 10)
    assert next_lease["rid"] != lease["rid"]


def test_explicit_window_preserves_history_and_cannot_renew_itself(canon):
    c, _ = canon
    lease = RL.reserve(c, "old", 100, 50, 10)
    RL.settle(c, lease["rid"], 80, 20, 2, "ok")
    before = RL.status(c)["settled"]
    now = int(time.time())
    record = RL.open_validation_window(c, "new-build", 1800, 200, "explicit test authority", now=now)
    assert record["baseline"] == before
    assert RL.status(c)["settled"] == before
    assert RL.status(c)["remaining"]["tokens_window"] == 200
    lease = RL.reserve(c, "new", 90, 90, 10)
    RL.settle(c, lease["rid"], 90, 90, 2, "ok")
    with pytest.raises(RL.Refused, match="validation tokens"):
        RL.reserve(c, "over", 15, 15, 10)
    assert RL.open_validation_window(c, "new-build", 1800, 200, "explicit test authority", now=now + 1900) == record
    assert not RL.eligible(c, now=now + 1900)[0]
    assert not RL.eligible(c, 1, 1, 120, now=now + 1750)[0]
    with pytest.raises(ValueError, match="different limits"):
        RL.open_validation_window(c, "new-build", 1800, 201, "explicit test authority")


def test_validation_window_refuses_unknown_charges_and_overlap(canon):
    c, _ = canon
    lease = RL.reserve(c, "inflight", 10, 10, 10)
    with pytest.raises(RL.Refused, match="outstanding"):
        RL.open_validation_window(c, "blocked", 1800, 24000, "test")
    RL.settle(c, lease["rid"], 1, 1, 1, "ok")
    RL.open_validation_window(c, "first", 1800, 24000, "test")
    with pytest.raises(RL.Refused, match="already active"):
        RL.open_validation_window(c, "second", 1800, 24000, "test")


def test_background_window_uses_same_owner_and_stricter_share(canon):
    c, _ = canon
    RL.open_validation_window(c, "background", 1800, 24000, "test")
    with RL.background_work():
        with pytest.raises(RL.Refused, match="10 percent"):
            RL.reserve(c, "too-big", 2000, 500, 10)
        lease = RL.reserve(c, "background-small", 1000, 500, 10)
        assert lease["category"] == "maintenance"
        RL.settle(c, lease["rid"], 1000, 500, 1, "ok")
    assert RL.status(c)["background_tokens_remaining"] == 900
    assert RL.eligible(c, 2000, 500, 10, category="local_inference")[0]


def test_close_window_preserves_usage_and_original_grant(canon):
    c, _ = canon
    now = int(time.time())
    grant = RL.open_validation_window(c, "close-test", 1800, 200, "test", now=now)
    lease = RL.reserve(c, "closed-work", 30, 20, 10)
    RL.settle(c, lease["rid"], 20, 10, 1, "ok")
    before = RL.status(c)["settled"]
    closed = RL.close_validation_window(c, "close-test", "complete", now=now + 2)
    assert closed["unused_tokens"] == 170
    assert RL.status(c)["settled"] == before
    assert not RL.eligible(c, 1, 1, 1, now=now + 3)[0]
    s = Store(c)
    amendment = s.get(RL.AMEND)
    assert amendment["validation_windows"][-1] == grant
    assert amendment["history"][-1]["event"] == "validation-window-closed"
    s.close()
    assert RL.close_validation_window(c, "close-test", "retry", now=now + 5) == closed
    assert RL.open_validation_window(c, "close-test", 1800, 200, "test", now=now + 6) == grant
    assert not RL.eligible(c, 1, 1, 1, now=now + 7)[0]
    later = RL.open_validation_window(c, "separate-authorization", 100, 50, "new test authority", now=now + 8)
    assert later["baseline"] == before


def test_close_window_refuses_wrong_owner_and_unsettled_work(canon):
    c, _ = canon
    RL.open_validation_window(c, "owned", 1800, 200, "test")
    with pytest.raises(RL.Refused, match="authorization"):
        RL.close_validation_window(c, "other", "wrong")
    lease = RL.reserve(c, "pending", 10, 10, 10)
    with pytest.raises(RL.Refused, match="outstanding"):
        RL.close_validation_window(c, "owned", "not finished")
    RL.reconcile(c, now=time.time() + 1801)
    with pytest.raises(RL.Refused, match="outstanding"):
        RL.close_validation_window(c, "owned", "unknown is still charged")
    RL.settle(c, lease["rid"], 10, 10, 10, "verified termination")
    assert RL.close_validation_window(c, "owned", "settled")["unused_tokens"] == 180


def test_no_dispatch_reconciliation_keeps_original_charge_and_idempotency(root):
    lease = RL.reserve(root, "refused", 100, 100, 120)
    RL.settle(root, lease["rid"], 100, 100, 5, "unknown")
    record = RL.confirm_not_dispatched(root, lease["rid"], "operator", "transport gate was never reached", 5)
    assert record["reconciliations"][0]["before"]["in"] == 100
    assert RL.status(root)["settled"]["in"] == 0
    assert RL.reserve(root, "refused", 100, 100, 120)["reused"]
    assert RL.confirm_not_dispatched(root, lease["rid"], "operator", "same proof", 5) == record


def test_source_predispatch_refusal_does_not_charge_model_tokens(root, monkeypatch):
    from hive import m2_model as M
    class Refusing:
        hosted = False
        def __init__(self, *a, **kw): pass
        def list_models(self): pass
        def call(self, *a, **kw): raise M.Refused("attempt gate before dispatch")
    monkeypatch.setattr(M, "Model", Refusing)
    with pytest.raises(M.Refused, match="attempt gate"):
        M.source_call(root, root / "model", [{"role":"user","content":"test"}], "predispatch", 1, stub_endpoint="http://127.0.0.1:9/v1")
    assert RL.status(root)["settled"]["in"] == 0
    assert RL.status(root)["settled"]["out"] == 0


def test_exhaustion_copies_and_restart_never_replenish(canon, tmp_path):
    c, cf = canon
    n = 0
    while True:
        try: l = RL.reserve(tmp_path / f"caller{n}", f"op{n}", 4000, 2000, 30)
        except RL.Refused as e: why = str(e); break
        RL.settle(None, l["rid"], 4000, 2000, 30, "ok"); n += 1
    assert "calibration token allocation" in why and 1 <= n <= 6                       # 32768 combined tokens, not the carried 100000/20000
    before = RL.status(None)["settled"]
    cp = tmp_path / "canon-copy"; shutil.copytree(c, cp)                              # a copied store is just another caller: it books nothing of its own
    with pytest.raises(RL.Refused):
        RL.reserve(cp, "again", 4000, 2000, 30)
    assert RL.status(None)["settled"] == before
    code = ("import sys;sys.path.insert(0,r'%s');from hive import resource_leases as RL;RL.AMEND_FILE=r'%s'\n"
            "try: RL.reserve(r'%s','restart',4000,2000,30);print('GRANTED')\nexcept RL.Refused as e: print('REFUSED')" % (SRC, cf, tmp_path / "fresh"))
    env = dict(os.environ); env.pop("HIVE_RESOURCE_FIXTURE", None); env.pop("PYTEST_CURRENT_TEST", None)
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env).stdout.strip() == "REFUSED"   # a fresh process: same envelope
    with pytest.raises(ValueError, match="carried token headroom"):
        RL.grant(None, in_tokens=10 ** 6, authority="t")                              # a grant cannot exceed the campaign's carried token headroom


def test_two_processes_with_different_caller_stores_cannot_hold_leases_together(canon, tmp_path):
    c, cf = canon
    code = ("import sys,time;sys.path.insert(0,r'%s');from hive import resource_leases as RL;RL.AMEND_FILE=r'%s'\n"
            "try:\n l=RL.reserve(sys.argv[1],'proc-'+sys.argv[2],1000,500,60);print('OK',flush=True);time.sleep(4);RL.settle(sys.argv[1],l['rid'],1,1,1,'ok')\n"
            "except RL.Refused: print('REFUSED',flush=True)" % (SRC, cf))
    env = dict(os.environ); env.pop("HIVE_RESOURCE_FIXTURE", None); env.pop("PYTEST_CURRENT_TEST", None)
    ps = [subprocess.Popen([sys.executable, "-c", code, str(tmp_path / f"s{i}"), str(i)], stdout=subprocess.PIPE, text=True, env=env) for i in (1, 2)]
    outs = sorted(p.communicate(timeout=60)[0].strip() for p in ps)
    assert outs == ["OK", "REFUSED"]


def test_unmigrated_or_invalid_canonical_store_is_a_closed_gate(tmp_path, monkeypatch):
    monkeypatch.delenv("HIVE_RESOURCE_FIXTURE", raising=False)
    c = tmp_path / "canon"; Store(c).close()
    cfg = json.loads(RL.AMEND_FILE.read_text(encoding="utf-8")); cfg["accounting"]["canonical_store"] = str(c).replace("\\", "/")
    cf = tmp_path / "cfg.json"; cf.write_text(json.dumps(cfg)); monkeypatch.setattr(RL, "AMEND_FILE", cf)
    with pytest.raises(RL.Refused, match="resources-migrate"):
        RL.reserve(tmp_path / "x", "k", 1, 1, 1)
    assert not RL.eligible(tmp_path / "x", 1, 1, 1)[0] and RL.gate_state() == "legacy"   # no current amendment: legacy policy stays for other sessions
    cfg["accounting"]["canonical_store"] = str(tmp_path / "missing").replace("\\", "/"); cf.write_text(json.dumps(cfg))
    with pytest.raises(RL.Refused, match="does not exist"):
        RL.reserve(tmp_path / "x", "k", 1, 1, 1)                                      # a missing canonical store is never replaced by a fresh one
    cf.write_text(json.dumps(dict(cfg, schema="old")))
    with pytest.raises(RL.Refused, match="config invalid"):
        RL.reserve(tmp_path / "x", "k", 1, 1, 1)


def test_tests_cannot_reach_the_real_canonical_store(monkeypatch, tmp_path):
    monkeypatch.delenv("HIVE_RESOURCE_FIXTURE", raising=False)
    with pytest.raises(RL.Refused, match="real canonical"):
        RL.reserve(tmp_path / "x", "k", 1, 1, 1)
    assert RL.gate_state() == "legacy"


def test_migration_imports_actual_local_calls_once_and_keeps_stub_apart(tmp_path, monkeypatch):
    monkeypatch.delenv("HIVE_RESOURCE_FIXTURE", raising=False)
    c = tmp_path / "canon"; Store(c).close()
    camp = tmp_path / "camp.json"; camp.write_text(json.dumps(CAMP))
    cfg = json.loads(RL.AMEND_FILE.read_text(encoding="utf-8")); cfg["accounting"]["canonical_store"] = str(c).replace("\\", "/")
    cf = tmp_path / "cfg.json"; cf.write_text(json.dumps(cfg)); monkeypatch.setattr(RL, "AMEND_FILE", cf)
    s = Store(c); s.set("operator/discovery/d-x", {"ledger": {"in_tokens": 1000, "out_tokens": 100, "wall_s": 5, "calls": 2}}); s.close()
    RL.migrate(campaign_file=camp)
    s = Store(c); a = s.get("resources/amendment"); u = s.get("resources/usage")      # make it look like the pre-canonical v1 record that is live in c5d
    a["version"] = 1; a.pop("canonical"); a.pop("calibration"); s.set("resources/amendment", a); u.pop("imported"); u.pop("stub")
    l = {"rid": "rl-pre", "op_key": "already:booked", "state": "SETTLED", "category": "local_inference", "in": 10, "out": 10, "timeout_s": 10, "pid": 1, "settled_usage": {"in": 7, "out": 3, "active_s": 2.0}, "outcome": "ok", "active_s": 2.0}
    u["settled"]["in"] += 7; u["settled"]["out"] += 3; u["settled"]["active_s"] += 2.0; u["settled"]["calls"] += 1
    s.set("resources/lease/rl-pre", l); s.set("resources/ops/already:booked", "rl-pre"); s.set("resources/index", ["rl-pre"]); s.set("resources/usage", u); s.close()
    # scratch store with one real-endpoint job call, one loopback-stub job call, one improvement (local generator), one training lease, and a duplicate of an op the canonical store already booked
    src = tmp_path / "scratch"; ss = Store(src); jobs = tmp_path / "jobs"
    def job(jid, endpoint):
        ref = ss.put_artifact({"schema": "x", "workdir_root": str(jobs)}); ss.set("source/job/" + jid, {"contract_ref": ref})
        (jobs / jid / "model").mkdir(parents=True); (jobs / jid / "model" / "model_calls.jsonl").write_text(json.dumps({"endpoint": endpoint}) + "\n")
    job("sj-real", "http://localhost:1234/v1"); job("sj-stub", "http://127.0.0.1:50999/v1")
    ss.set("skill/imp/imp-1", {"delta": {"generator": "openai/gpt-oss-20b"}})
    def lease(rid, op, cat, i, o, a):
        ss.set("resources/lease/" + rid, {"rid": rid, "op_key": op, "state": "SETTLED", "category": cat, "in": 100, "out": 100, "timeout_s": 10, "settled_usage": {"in": i, "out": o, "active_s": a}, "outcome": "ok", "active_s": a})
    lease("rl-1", "sj-real:propose#1:1", "local_inference", 227, 63, 6.7); lease("rl-2", "sj-stub:propose#1:1", "local_inference", 700, 90, 0.03)
    lease("rl-3", "skill-improve:imp-1", "local_inference", 538, 72, 0.7); lease("rl-4", "skill-ranker-train:v", "local_training", 0, 0, 0.35); lease("rl-5", "already:booked", "local_inference", 50, 50, 5.0)
    ss.close()
    rep = RL.migrate(imports=[src])
    assert rep["amendment"] == "upgraded v1 -> v2 in place" and rep["reconciled_ok"], rep
    im = rep["imports"][0]
    assert im["actual"] == {"in": 765, "out": 135, "active_s": 7.75, "calls": 3} and im["stub"] == {"in": 700, "out": 90, "active_s": 0.03, "calls": 1}
    assert [x["op_key"] for x in im["skipped"]] == ["already:booked"]                  # never double-charged
    st = RL.status(None)
    assert st["settled"]["in"] == 1000 + 7 + 765 and st["settled"]["out"] == 100 + 3 + 135 and st["imported_actual"]["calls"] == 3
    assert st["stub_counters"]["calls"] == 1 and st["settled"]["calls"] == 1 + 3         # stub is counted apart, never charged to the envelope
    assert RL.migrate(imports=[src])["imports"][0]["state"] == "already imported"       # idempotent
    assert RL.status(None)["settled"] == st["settled"] and st["amendment"]["version"] == 2 and st["retired_caps_history"]["usage"]["in"] == 1000   # history kept
    assert st["calibration"]["applies"] and st["remaining"]["tokens_calibration"] < 32768


def test_grant_is_bounded_by_the_operating_window_and_campaign_limits(canon, tmp_path):
    c, cf = canon
    s = Store(c); a = s.get("resources/amendment"); a["window_end"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 100)); s.set("resources/amendment", a); s.close()
    with pytest.raises(ValueError, match="wall-clock"):
        RL.grant(None, active_s=5000, authority="t")                                  # cannot create more compute time than the window has left
    g = RL.grant(None, in_tokens=100, out_tokens=100, authority="overseer: test", basis="measured")
    assert g["grants"][0]["operator_asserted"] and g["calibration"]["granted_tokens"] == 200


def test_ticket_is_one_validated_reservation_of_this_process(canon, tmp_path):
    l = RL.reserve(None, "tk", 1000, 500, 60)
    assert RL.validate_ticket({"rid": l["rid"], "in": 1000, "out": 500, "timeout_s": 60}) == (True, None)
    assert not RL.validate_ticket({"rid": l["rid"], "in": 999, "out": 500, "timeout_s": 60})[0]       # figures must equal the lease
    RL.settle(None, l["rid"], 1, 1, 1, "ok")
    assert not RL.validate_ticket({"rid": l["rid"], "in": 1000, "out": 500, "timeout_s": 60})[0]      # a settled lease is no ticket
    assert RL.operation(None, "tk")["state"] == "SETTLED" and RL.operation(None, "none") is None


def test_stub_fixture_accounting_refuses_a_store_holding_live_accounting(canon):
    c, _ = canon
    with pytest.raises(RL.Refused, match="holds live accounting"):
        RL.reserve(c, "stub-in-live-store", 10, 10, 10, fixture=True)                 # a stub run can never pollute c5d or a copy of it
    assert RL.status(None)["settled"]["calls"] == 0 and RL.status(None)["reserved"]["in"] == 0
