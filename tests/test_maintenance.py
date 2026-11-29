"""WO-03 sleep cycle (hive.maintenance): ranking, allowance, registration, yielding, record, cleanup, CLI. No model call, no container: A.improve is replaced by a recorder."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from hive import capcontract as CC
from hive import cli
from hive import discovery as D
from hive import maintenance as MT
from hive.memory_store import MemoryStore
from hive.operator_runtime import Refused, _now
from hive.storage import Store

ROOT = Path(__file__).resolve().parents[1]
CAP = "site.ref-extract"
REPRO = ROOT / "build" / "campaign-5d" / "a4" / "repro_env.json"


@pytest.fixture(autouse=True)
def pins(tmp_path, monkeypatch):
    """The repo's pin file is a trust root: these tests pin the sets they generate in a scratch file (gen() adds each one)."""
    monkeypatch.setattr(D, "QUAL_PINS", tmp_path / "pins.json")
    monkeypatch.setattr(MT, "_day_start", lambda day: time.time() - 3600 + day * 86400)


def pin(tmp_path, sha, cap=CAP):
    f = tmp_path / "pins.json"
    d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"schema": "hive-qualification-pins-v1", "pins": {}}
    d["pins"].setdefault(cap, []).append(sha)
    f.write_text(json.dumps(d), encoding="utf-8")


def gen(tmp_path, n=3, seed=5, pinned=True):
    """A small sealed set from the real site.ref-extract suite, written the way gen_private writes it."""
    gp = D._load("gen_private", CC.get(CAP))
    cases = gp.generate(seed, n)
    sha = gp.set_sha(cases)
    d = tmp_path / "q" / sha
    d.mkdir(parents=True)
    (d / "cases.json").write_text(json.dumps(cases, sort_keys=True, separators=(",", ":")), encoding="utf-8", newline="\n")
    if pinned:
        pin(tmp_path, sha)
    return str(tmp_path / "q"), sha


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "s")
    yield s
    s.close()


def episodes(store, spec):
    """spec = [(job_id, signature, capability)] failed episodes, with their verified failure-history entries."""
    mem, out = MemoryStore(store), []
    for jid, sig, cap in spec:
        mem.store_verified(key="episode:" + jid, value={"job_id": jid, "failed_step": {"capability": cap, "signature": sig}}, source="t", verified=False)
        out.append({"job_id": jid, "outcome": "FAILED", "family": "f", "signature": sig, "at": 0})
    return out


def fake_experiment(store, n, cap, base_version, **extra):
    store.set(D.KEY + f"d-{n}", dict({"exp_id": f"d-{n}", "opened_at": _now(), "gap_key": "g", "frozen": {"improve": {"cap_id": cap, "base_version": base_version}}}, **extra))


@pytest.fixture
def ready(tmp_path, store, monkeypatch):
    """Everything a target needs: an active version, a registered sealed set and dev cases, enough campaign attempts. A.improve records its call."""
    qdir, qsha = gen(tmp_path)
    store.close()
    MT.register_qualification(tmp_path / "s", CAP, qdir, qsha)
    MT.register_devcases(tmp_path / "s", CAP, REPRO)
    calls = []
    monkeypatch.setattr(MT.CR, "resolve_discovered", lambda s, cap: {"version": 1})
    monkeypatch.setattr(MT.M2, "campaign_attempts", lambda: {"today": 0, "remaining": 100, "per_day": [{"remaining": 50}]})
    monkeypatch.setattr(MT, "_admit", lambda: "ADMIT")
    monkeypatch.setattr(MT, "_record", lambda root, res, row: {"improvement_id": "imp-" + res["exp_id"]})

    def fake(root, cap, obj, **kw):
        calls.append(dict(kw, cap=cap, obj=obj))
        return {"state": "REJECTED", "exp_id": f"d-{len(calls)}", "version": None, "active_version": 1}
    monkeypatch.setattr(MT.A, "improve", fake)
    s = Store(tmp_path / "s")
    eps = episodes(s, [("j1", "WRONG:site.ref-extract:x", CAP), ("j2", "WRONG:site.ref-extract:x", CAP)])
    s.close()
    return SimpleCtx(tmp_path / "s", eps, calls, qsha)


class SimpleCtx:
    def __init__(self, root, eps, calls, qsha):
        self.root, self.eps, self.calls, self.qsha, self.waiting = root, eps, calls, qsha, False

    def ctx(self, **kw):
        return dict({"episodes": self.eps, "queue_waiting": lambda: self.waiting, "now": time.time()}, **kw)

    def cycle(self):
        return MT.run_cycle(self.root, self.ctx())


# ---------------------------------------------------------------- ranking
def test_ranking_formula_and_order(store):
    for n in (1, 2):
        fake_experiment(store, n, "capX", 1)  # two earlier improvement experiments on capX: repair cost 3
    eps = episodes(store, [(f"a{i}", "sigA", "capX") for i in range(4)] + [(f"b{i}", "sigB", "capY") for i in range(3)] + [("c0", "sigC", None)])
    eps.append({"job_id": "ok", "outcome": "COMPLETE", "family": "f", "signature": None, "at": 0})
    r = MT.rank(store, eps)
    by = {x["signature"]: x for x in r}
    assert [x["signature"] for x in r] == ["sigB", "sigA", "sigC"]  # 3*3/1 = 9  >  4*4/3 = 5.33  >  1*1/1 = 1
    assert by["sigA"]["frequency"] == 4 and by["sigA"]["impact"] == 4 and by["sigA"]["repair_cost"] == 3
    assert by["sigA"]["priority"] == pytest.approx(16 / 3) and by["sigB"]["priority"] == pytest.approx(9.0)
    assert by["sigA"]["samples"] == ["a0", "a1", "a2"] and by["sigA"]["capability"] == "capX" and by["sigC"]["capability"] is None
    assert by["sigA"]["episode_ids"][0] == "episode:a0" and len(by["sigA"]["episode_ids"]) == 4


# ---------------------------------------------------------------- registration (operator CLI only)
def test_register_qualification_verifies_the_hash(tmp_path, store):
    qdir, qsha = gen(tmp_path)
    store.close()
    with pytest.raises(Refused):
        MT.register_qualification(tmp_path / "s", CAP, qdir, "0" * 64)
    assert MT.register_qualification(tmp_path / "s", CAP, qdir, qsha) == {"cap_id": CAP, "set_sha": qsha, "n": 3}
    s = Store(tmp_path / "s")
    try:
        reg = s.get(MT.QUAL + CAP)
        assert set(reg) == {"private_dir", "set_sha", "n", "registered_at", "source"} and "cases" not in json.dumps(reg)
    finally:
        s.close()


def test_register_devcases_computes_expected_with_the_oracle_and_builds_the_env_like_gen_public(tmp_path, store):
    store.close()
    d = json.loads(REPRO.read_text(encoding="utf-8"))
    out = MT.register_devcases(tmp_path / "s", CAP, REPRO)
    assert out["n"] == 1
    s = Store(tmp_path / "s")
    try:
        cases = MT._devcases(s, CAP)
        k = cases[0]
        assert set(k) == {"name", "env", "expected"} and k["env"]["files"][0]["format"] == "base64"
        assert json.loads(k["expected"]) == d["oracle_output"]  # the contract's oracle, not the file's claim
        assert D._load("oracle", CC.get(CAP)).expected(k["env"]) == k["expected"]
    finally:
        s.close()


def test_register_devcases_refuses_a_repeated_public_name(tmp_path, store):
    store.close()
    f = tmp_path / "d.json"
    f.write_text(json.dumps([{"name": "worked-tiny", "env": json.loads(REPRO.read_text(encoding="utf-8"))["env"]}]), encoding="utf-8")
    with pytest.raises(Refused):
        MT.register_devcases(tmp_path / "s", CAP, f)


# ---------------------------------------------------------------- the cycle
def test_no_justified_change_without_registration_and_no_inference(tmp_path, store, monkeypatch):
    called = []
    monkeypatch.setattr(MT.A, "improve", lambda *a, **k: called.append(1))
    monkeypatch.setattr(MT.CR, "resolve_discovered", lambda s, cap: {"version": 1})
    monkeypatch.setattr(MT.M2, "campaign_attempts", lambda: {"today": 0, "remaining": 100, "per_day": [{"remaining": 50}]})
    eps = episodes(store, [("j1", "sig", CAP)])
    store.close()
    out = MT.run_cycle(tmp_path / "s", {"episodes": eps, "queue_waiting": lambda: False})
    assert out["decision"] == "no justified change" and "no registered" in out["why"] and not called
    assert out["ranking"][0]["capability"] == CAP and out["storage_bytes"] > 0


def test_no_justified_change_without_failures(tmp_path, store):
    store.close()
    out = MT.run_cycle(tmp_path / "s", {"episodes": [], "queue_waiting": lambda: False})
    assert out["decision"] == "no justified change" and out["ranking"] == []


def test_a_queued_job_yields_before_any_work(ready):
    ready.waiting = True
    out = ready.cycle()
    assert out["yielded"] and out["at_step"] == "rank" and out["status"] == "ACTIVE" and out["next_action"] and not ready.calls


def test_a_job_queued_during_ranking_yields_before_the_experiment(ready):
    seq = iter([False, True])
    out = MT.run_cycle(ready.root, ready.ctx(queue_waiting=lambda: next(seq)))
    assert out == {"yielded": True, "at_step": "improve"} and not ready.calls


def test_a_target_runs_one_gated_improvement_and_counts_the_day(ready, monkeypatch):
    out = ready.cycle()
    assert out["decision"] == "improvement attempted" and out["target"] == {"capability": CAP, "base_version": 1, "signature": "WRONG:site.ref-extract:x"}
    (c,) = ready.calls
    assert c["cap"] == CAP and c["obj"] == {"kind": "failure_class", "value": "wrong_output"} and c["requested_model"] == "openai/gpt-oss-20b" and c["admit"] == "ADMIT"
    assert c["qualification"] == {"private_dir": c["qualification"]["private_dir"], "set_sha": ready.qsha}
    assert [k["name"] for k in c["extra_dev"]] == ["repro"] and out["improvement"]["state"] == "REJECTED" and out["improvement_record"]["improvement_id"] == "imp-d-1"
    s = Store(ready.root)
    try:
        assert s.get(MT.LAST)["decision"] == "improvement attempted"
    finally:
        s.close()


def test_lease_envelope_replaces_the_retired_day_and_incumbent_caps(ready, monkeypatch):
    assert ready.cycle()["decision"] == "improvement attempted" and len(ready.calls) == 1
    s = Store(ready.root)
    for n in range(1, 6):
        fake_experiment(s, 50 + n, "other", 9)  # five improvement experiments today: the retired 4/day cap no longer decides anything
    s.close()
    out = ready.cycle()
    assert out["decision"] == "improvement attempted" and len(ready.calls) == 2  # eligibility is the lease envelope; the counters stay as history
    monkeypatch.setattr(MT.RL, "eligible", lambda *a, **k: (False, "in remaining 10 is below the 24000 this work reserves (ceiling 8000000, carried); a larger ceiling needs an explicit grant"))
    out = ready.cycle()
    assert out["decision"] == "no justified change" and out["status"] == "LOCAL_RESOURCE_LIMIT" and "below the 24000" in out["why"] and len(ready.calls) == 2
    monkeypatch.setattr(MT.RL, "eligible", lambda *a, **k: (False, "paid dispatch blocked: no reconciled paid accounting (protected verification/recovery reserve preserved)"))
    assert ready.cycle()["status"] == "PAID_RESERVE_PROTECTED"


def test_amendment_is_persisted_before_the_caps_stop_gating_and_keeps_history(ready):
    s = Store(ready.root)
    fake_experiment(s, 71, CAP, 1)
    s.close()
    assert ready.cycle()["decision"] == "improvement attempted"
    s = Store(ready.root)
    try:
        a = s.get(MT.AMEND_B6)
        assert a["retired_caps"]["model_using_improvement_experiments_per_day"] == 4 and a["retired_caps"]["improvement_experiments_per_incumbent"] == 2
        assert a["historical_counters"]["improvements_per_incumbent"] == {f"{CAP}@1": 1} and a["no_self_renew"] is True
        assert s.get(MT.RL.FX.AMEND)["amendment_id"] == "A1-resource-leases"
    finally:
        s.close()


def test_an_incumbent_is_retried_only_with_new_failure_evidence_not_a_count(ready):
    s = Store(ready.root)
    for n in (1, 2, 3):
        fake_experiment(s, n, CAP, 1)
        s.set(MT.IMPR + f"d-{n}", {"motivating_episode_ids": ["episode:j1", "episode:j2"]})
    s.close()
    out = ready.cycle()
    assert out["decision"] == "no justified change" and "NO_NEW_EVIDENCE" in out["why"] and not ready.calls
    s = Store(ready.root)
    ready.eps.append({"job_id": "j3", "outcome": "FAILED", "signature": "WRONG:site.ref-extract:x"})
    MT.MemoryStore(s).store_verified(key="episode:j3", value={"failed_step": {"capability": CAP}}, source="t", verified=False)
    s.close()
    assert ready.cycle()["decision"] == "improvement attempted" and len(ready.calls) == 1


def test_an_unadmitted_capability_is_not_a_target(ready, monkeypatch):
    def none(s, cap):
        raise Refused("nothing admitted")
    monkeypatch.setattr(MT.CR, "resolve_discovered", none)
    assert "no admitted active version" in ready.cycle()["why"] and not ready.calls


def test_a_refused_improvement_is_a_no_change_not_a_crash(ready, monkeypatch):
    def boom(*a, **k):
        raise Refused("the qualification set is unreadable")
    monkeypatch.setattr(MT.A, "improve", boom)
    out = ready.cycle()
    assert out["decision"] == "no justified change" and "unreadable" in out["why"]


# ---------------------------------------------------------------- the improvement record
def test_improvement_record_fields(tmp_path, store):
    qs = "ab" * 32
    rec = {"exp_id": "d-1", "candidate_sha256": "cc", "ledger": {"calls": 2, "in_tokens": 10, "out_tokens": 20, "wall_s": 1.5, "container_runs": 9, "proposals": 2},
           "frozen": {"proposer": {"model": "openai/gpt-oss-20b"}, "improve": {"base_version": 3, "hypothesis": "h", "extra_dev_sha": "ee", "qualification": {"set_sha": qs, "n": 62}}},
           "proposals": [{"n": 1, "sha256": "cc", "dev": {"n": 9, "pass_count": 9}, "acceptance": {"verdict": "PASS"}, "feedback": "x"}],
           "improve_eval": {"regression": {"fixtures": ["a"], "new_passes_all": True}},
           "qualification_eval": {"attempts": [{"met": True, "previous_pass": 47, "candidate_pass": 48, "gained": 1, "regressed": 0}]}}
    store.set(D.KEY + "d-1", rec)
    store.close()
    out = MT._record(tmp_path / "s", {"exp_id": "d-1", "state": "ADMITTED", "version": 4, "comparison": {"ref": "r", "receipt_sha256": "s"}}, {"episode_ids": ["episode:j1"]})
    s = Store(tmp_path / "s")
    try:
        r = s.get(MT.IMPR + "d-1")
        assert out["improvement_id"] == r["improvement_id"] == "imp-d-1" and s.read_artifact(r["artifact_ref"])["improvement_id"] == "imp-d-1"
        assert r["producer_model"] == "openai/gpt-oss-20b" and r["assistance_level"] == "LOCAL_HIVE" and r["parent_version"] == 3 and r["rollback_target"] == 3
        assert r["motivating_episode_ids"] == ["episode:j1"] and r["hypothesis"] == "h" and r["change_type"] == "implementation repair" and r["candidate_hash"] == "cc"
        assert r["qualification_evidence"] == {"set_sha": qs, "n": 62, "met": True, "previous_pass": 47, "candidate_pass": 48, "gained": 1, "regressed": 0}
        assert r["retention_evidence"] is None and r["resource_delta"] == {"calls": 2, "in_tokens": 10, "out_tokens": 20, "wall_s": 1.5, "container_runs": 9}
        assert r["admission_receipt"]["version"] == 4 and r["development_evidence"]["proposals"] == [{"n": 1, "sha256": "cc", "dev": {"n": 9, "pass_count": 9}}]
    finally:
        s.close()


# ---------------------------------------------------------------- cleanup
def test_cleanup_deletes_only_old_files_under_store_tmp(tmp_path):
    root = tmp_path / "s"
    (root / "tmp" / "sub").mkdir(parents=True)
    old, new, outside = root / "tmp" / "sub" / "old.bin", root / "tmp" / "new.bin", root / "keep.bin"
    for f in (old, new, outside):
        f.write_bytes(b"x" * 100)
    past = time.time() - 7200
    os.utime(old, (past, past))
    os.utime(outside, (past, past))
    os.utime(root / "tmp" / "sub", (past, past))
    out = MT.cleanup(root)
    assert out["tmp_files_deleted"] == 1 and out["store_bytes"] == 300
    assert not old.exists() and not (root / "tmp" / "sub").exists() and new.exists() and outside.exists()
    assert MT.cleanup(tmp_path / "nostore")["tmp_files_deleted"] == 0  # no tmp dir: just the report


# ---------------------------------------------------------------- CLI
def test_cli_register_status_and_run_once(tmp_path, capsys, monkeypatch):
    qdir, qsha = gen(tmp_path)
    base = ["--store", str(tmp_path / "s")]
    assert cli.main(base + ["maintenance", "register-qualification", CAP, "--private-dir", qdir, "--set", qsha]) == 0
    assert json.loads(capsys.readouterr().out)["set_sha"] == qsha
    assert cli.main(base + ["maintenance", "register-devcases", CAP, str(REPRO)]) == 0
    assert json.loads(capsys.readouterr().out)["names"] == ["repro"]
    assert cli.main(base + ["maintenance", "register-qualification", CAP, "--private-dir", qdir, "--set", "f" * 64]) == 2
    capsys.readouterr()
    monkeypatch.setattr(MT.M2, "campaign_attempts", lambda: {"today": 0, "remaining": 100, "per_day": [{"remaining": 50}]})
    assert cli.main(base + ["maintenance", "status"]) == 0
    st = json.loads(capsys.readouterr().out)
    assert st["qualification_registered"] == {CAP: {"set_sha": qsha, "n": 3}} and st["devcases_registered"] == {CAP: 1} and st["attempts_left_today"] == 50
    assert cli.main(base + ["maintenance", "run-once", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["decision"] == "no justified change" and out["ranking"] == []
    assert cli.main(base + ["maintenance", "run-once"]) == 0 and capsys.readouterr().out.startswith("maintenance: no justified change")


# ---------------------------------------------------------------- R-01 review fixes
def test_the_committed_pin_file_pins_the_site_ref_extract_set():
    d = json.loads((ROOT / "configs" / "qualification_pins.json").read_text(encoding="utf-8"))
    assert d == {"schema": "hive-qualification-pins-v1", "pins": {CAP: ["ecc1b0fd9c1bc026a2802d097c3f2fd995471e470ca188a68934ce49e133ad09"]}}


def test_register_qualification_refuses_a_set_that_is_not_pinned(tmp_path, store):
    qdir, qsha = gen(tmp_path, pinned=False)  # a real, hashing set the repo does not pin
    store.close()
    with pytest.raises(Refused, match="pinned"):
        MT.register_qualification(tmp_path / "s", CAP, qdir, qsha)
    s = Store(tmp_path / "s")
    try:
        assert s.get(MT.QUAL + CAP) is None
    finally:
        s.close()


def test_register_devcases_validates_the_capability_before_writing_anything(tmp_path, store):
    store.close()
    with pytest.raises(Refused):
        MT.register_devcases(tmp_path / "s", "no.such-cap", REPRO)
    s = Store(tmp_path / "s")
    try:
        assert s.get(MT.DEVC + "no.such-cap") is None and not list((tmp_path / "s").rglob("*.json"))  # no kv row, no artifact
    finally:
        s.close()


def test_register_devcases_refuses_an_expected_that_is_not_the_oracles(tmp_path, store, monkeypatch):
    store.close()
    real = MT.devcases_from_file
    monkeypatch.setattr(MT, "devcases_from_file", lambda cap, path: [dict(k, expected='{"wrong":1}') for k in real(cap, path)])
    with pytest.raises(Refused, match="oracle"):
        MT.register_devcases(tmp_path / "s", CAP, REPRO)


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are Windows-only")
def test_cleanup_never_deletes_outside_the_store_through_a_tmp_junction(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    victim = outside / "keep.txt"
    victim.write_text("x")
    old = time.time() - 7200
    os.utime(victim, (old, old))
    store = tmp_path / "store"
    store.mkdir()
    subprocess.run(["cmd", "/c", "mklink", "/J", str(store / "tmp"), str(outside)], check=True, capture_output=True)
    MT.cleanup(store)
    assert victim.exists(), "cleanup deleted a file outside the store"


def test_a_target_with_an_unfinished_experiment_resumes_it_even_when_the_day_is_full(ready, monkeypatch):
    s = Store(ready.root)
    fake_experiment(s, 1, CAP, 1, state="INTERRUPTED")
    rec = s.get(D.KEY + "d-1")
    rec["frozen"]["improve"]["qualification"] = {"set_sha": ready.qsha, "n": 3}
    rec["frozen"]["contract"] = {"capability_id": CAP, "sha256": MT.CC.sha(MT.CC.get(CAP))}  # a resume needs the contract the experiment was frozen on to be the current one
    s.set(D.KEY + "d-1", rec)
    for n in range(2, 6):
        fake_experiment(s, n, "other", 9)  # the day's four slots are gone
    s.close()
    ran = []
    monkeypatch.setattr(MT.D, "run_experiment", lambda root, exp, **kw: ran.append((exp, kw)) or dict(rec, state="INTERRUPTED", reason="r", ledger={}))
    out = ready.cycle()
    assert out["decision"] == "improvement attempted" and not ready.calls  # nothing new opened, no A.improve
    assert ran[0][0] == "d-1" and ran[0][1]["qualification_dir"] and out["improvement"]["state"] == "INTERRUPTED"


def test_run_once_asks_the_queue_live_not_from_a_snapshot(tmp_path, store, monkeypatch):
    from hive import supervisor as SV
    store.close()
    state = {"q": False}
    monkeypatch.setattr(SV, "job_ids", lambda s: ["j"])
    monkeypatch.setattr(SV, "get_job", lambda s, j: {"state": "QUEUED" if state["q"] else "DONE"})
    ctx = MT.default_ctx(tmp_path / "s")
    assert ctx["queue_waiting"]() is False
    state["q"] = True
    assert ctx["queue_waiting"]() is True  # a job queued after the ctx was built is seen


# ---------------------------------------------------------------- c5d WO-09: promotion of a passed gap-discovery experiment
def test_promotion_takes_only_passed_unadmitted_gap_discovery_experiments(store):
    def exp(n, state="CANDIDATE_PASSED", **fz):
        store.set(D.KEY + f"d-{n}", {"exp_id": f"d-{n}", "opened_at": _now(), "gap_key": "g", "state": state, "frozen": dict({"contract": {"capability_id": CAP}}, **fz)})
    exp(1)
    exp(2, improve={"cap_id": CAP, "base_version": 1})
    exp(3, authored={"author": "a"})
    exp(4, sealed_final={"proposer_model": "m"})
    exp(5, state="OPEN")
    exp(6)
    exp(7)
    store.set(MT.IMPR + "d-6", {"improvement_id": "imp-d-6"})  # already put to the authority once (admitted or refused)
    MT.CR.append(store, CAP, "rejected", exp_id="d-7", reason="r")  # an operator's own admission attempt left its event
    assert [x["exp_id"] for x in MT._unadmitted_gap_passes(store)] == ["d-1"]


# ---------------------------------------------------------------- c5d WO-09b: promotion review fixes
C3_RECORD = Path("C:/hive-work/cmp/build/c-series/c3-run/experiment-record.json")


def promo_world(store, monkeypatch, n=1, input_types=("a", "b"), **fz):
    """n passed gap-discovery experiments d-1.. on gap g, with a supervisor job (episode) recorded on g, promotion enabled before they opened."""
    from hive import supervisor as SV
    store.set(MT.PROMO_ON, "2000-01-01T00:00:00+00:00")
    store.set("g", {"goal_ids": ["goal-1"], "input_types": list(input_types), "desired_behavior": "do it"})
    monkeypatch.setattr(SV, "job_ids", lambda s: ["j"])
    monkeypatch.setattr(SV, "get_job", lambda s, j: {"goal_id": "goal-1", "episode_id": "ep-1", "state": "DONE"})
    for i in range(1, n + 1):
        store.set(D.KEY + f"d-{i}", {"exp_id": f"d-{i}", "opened_at": _now(), "gap_key": "g", "state": "CANDIDATE_PASSED", "candidate_sha256": "c" * 64,
                                     "frozen": dict({"contract": {"capability_id": CAP}, "proposer": {"model": "openai/gpt-oss-20b"}}, **fz),
                                     "proposals": [], "ledger": {}})
    monkeypatch.setattr(MT, "_preflight", lambda: None)


def admit_log(root, calls, event=True, then=None):
    def admit(store_root, exp, **kw):
        calls.append(exp)
        if event:
            s = Store(root)
            try:
                MT.CR.append(s, CAP, "admit", exp_id=exp, version=1)
            finally:
                s.close()
        if then:
            time.sleep(then)
        return {"version": 1}
    return admit


def test_an_old_format_experiment_record_never_aborts_the_cycle(store, monkeypatch):
    rec = json.loads(C3_RECORD.read_text(encoding="utf-8"))
    assert "contract" not in rec["frozen"]
    store.set(D.KEY + rec["exp_id"], rec)
    store.set(D.KEY + "d-bad", {"exp_id": "d-bad", "opened_at": _now(), "gap_key": "g", "state": "CANDIDATE_PASSED", "frozen": {}})
    MT._unadmitted_gap_passes(store)  # was KeyError: 'contract'
    store.close()
    assert MT.promote(store.root, lambda: False) == []


def test_a_crash_after_admit_is_settled_from_the_chain_and_never_readmitted(store, monkeypatch, tmp_path):
    promo_world(store, monkeypatch)
    store.close()
    calls = []

    class Crash(BaseException):
        pass

    def crash(root, exp, **kw):
        admit_log(store.root, calls)(root, exp)
        raise Crash()
    monkeypatch.setattr(MT, "_admit", lambda: crash)
    with pytest.raises(Crash):
        MT.promote(store.root, lambda: False)
    s = Store(store.root)
    ph = s.get(MT.IMPR + "d-1")
    assert ph["state"] == "ATTEMPTING"  # the placeholder was written before admit
    s.set(MT.IMPR + "d-1", dict(ph, pid=99999999))  # as if written by the process that died
    s.close()
    monkeypatch.setattr(MT, "_alive", lambda pid: False)  # the crashed process is gone
    monkeypatch.setattr(MT, "_admit", lambda: (_ for _ in ()).throw(AssertionError("re-admitted")))
    out = MT.promote(store.root, lambda: False)
    assert [(x["exp_id"], x["state"]) for x in out] == [("d-1", "ADMITTED")] and calls == ["d-1"]
    s = Store(store.root)
    assert s.get(MT.IMPR + "d-1")["improvement_id"] == "imp-d-1"
    s.close()


def test_a_leftover_attempt_with_no_admit_event_is_marked_unknown_for_the_operator(store, monkeypatch):
    promo_world(store, monkeypatch)
    store.set(MT.IMPR + "d-1", {"state": "ATTEMPTING", "exp_id": "d-1", "pid": 99999999, "at": _now()})
    store.close()
    monkeypatch.setattr(MT, "_alive", lambda pid: False)
    monkeypatch.setattr(MT, "_admit", lambda: (_ for _ in ()).throw(AssertionError("re-admitted")))
    assert [x["state"] for x in MT.promote(store.root, lambda: False)] == ["ADMISSION_UNKNOWN"]


def test_two_concurrent_cycles_admit_an_experiment_at_most_once(store, monkeypatch):
    import threading
    promo_world(store, monkeypatch, n=2)
    store.close()
    calls = []
    monkeypatch.setattr(MT, "_admit", lambda: admit_log(store.root, calls, then=0.3))
    res = []
    ts = [threading.Thread(target=lambda: res.append(MT.promote(store.root, lambda: False))) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(calls) == ["d-1", "d-2"], calls  # each once, never twice
    assert sorted(x["exp_id"] for r in res for x in r) == ["d-1", "d-2"]


def test_promote_takes_only_non_acquisition_experiments_with_a_supervisor_job_opened_after_enabling(store, monkeypatch):
    promo_world(store, monkeypatch, n=1)
    assert [x["exp_id"] for x in MT._promotable(store)] == ["d-1"]
    rec = store.get(D.KEY + "d-1")
    store.set(D.KEY + "d-1", dict(rec, frozen=dict(rec["frozen"], acq_run="run-1")))  # the acquisition driver waits for the key holder on purpose
    assert MT._promotable(store) == []
    store.set(D.KEY + "d-1", rec)
    store.set("g", dict(store.get("g"), goal_ids=["other-goal"]))  # no supervisor job recorded on the gap
    assert MT._promotable(store) == []
    store.set("g", dict(store.get("g"), goal_ids=["goal-1"]))
    store.set(MT.PROMO_ON, "2999-01-01T00:00:00+00:00")  # opened before promotion was enabled
    assert MT._promotable(store) == []


def test_the_enable_time_is_stored_once_at_the_first_cycle(store, monkeypatch):
    promo_world(store, monkeypatch)
    store.db.execute("DELETE FROM kv WHERE key=?", (MT.PROMO_ON,))
    store.db.commit()
    assert MT._promotable(store) == []  # d-1 was opened before this first look: not taken
    first = store.get(MT.PROMO_ON)
    assert first
    store.set(D.KEY + "d-new", dict(store.get(D.KEY + "d-1"), exp_id="d-new", opened_at="2999-01-01T00:00:00+00:00"))
    assert [x["exp_id"] for x in MT._promotable(store)] == ["d-new"] and store.get(MT.PROMO_ON) == first


def test_a_failed_preflight_spends_no_attempt_and_is_retried_next_cycle(store, monkeypatch):
    promo_world(store, monkeypatch)
    store.close()
    calls = []
    monkeypatch.setattr(MT, "_admit", lambda: admit_log(store.root, calls))
    monkeypatch.setattr(MT, "_preflight", lambda: "admission key missing")
    out = MT.promote(store.root, lambda: False)
    assert [x["state"] for x in out] == ["PREFLIGHT_FAILED"] and calls == []
    s = Store(store.root)
    assert s.get(MT.IMPR + "d-1") is None
    s.close()
    monkeypatch.setattr(MT, "_preflight", lambda: None)
    assert [x["state"] for x in MT.promote(store.root, lambda: False)] == ["ADMITTED"] and calls == ["d-1"]


def test_change_type_comes_from_the_gap(store, monkeypatch):
    promo_world(store, monkeypatch, n=1, input_types=("a", "b"))
    store.set("g", dict(store.get("g"), input_types=["a", "a"]))
    store.close()
    monkeypatch.setattr(MT, "_admit", lambda: admit_log(store.root, []))
    MT.promote(store.root, lambda: False)
    s = Store(store.root)
    assert s.get(MT.IMPR + "d-1")["change_type"] == "new capability"
    s.close()


def test_a_yield_after_promotion_keeps_the_promotion_list(ready, monkeypatch):
    def promote(root, waiting, done=None):
        done.append({"exp_id": "d-9", "state": "ADMITTED"})
        ready.waiting = True  # a job is queued by the time the improvement would start
        return done
    monkeypatch.setattr(MT, "promote", promote)
    out = ready.cycle()
    assert out["promoted"] == [{"exp_id": "d-9", "state": "ADMITTED"}] and not ready.calls  # the promotion was this cycle's one unit: nothing else started
