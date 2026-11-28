"""WO-03: an improvement gated by a sealed qualification set (plus public extra dev cases), recomputed by the admission authority.
Same rig as test_p_improve: stub proposer, real ssh-keygen, in-process containers and evaluator over a copy of the committed C3 store (inventory-diff v1).
The 'qualification set' is a second generated set whose per-case outcome the fake container controls: the admitted v1 fails cases {0,1,2} of it (and the
extra dev case), a candidate's marker decides which it fixes or breaks. The gate itself (oracle hashes, receipts, evaluator, admission) is all real code."""
import json
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import hive_admission as H  # noqa: E402
import m2_stub_server as STUB  # noqa: E402
import test_capability_admission as TA  # noqa: E402  (module import only: its tests are not collected here)
from hive import acquire as A  # noqa: E402
from hive import capability_registry as CR  # noqa: E402
from hive import discovery as D  # noqa: E402
from hive import experiment_compare as EC  # noqa: E402
from hive import maintenance as MT  # noqa: E402
from hive.operator_runtime import Refused  # noqa: E402
from hive.storage import Store  # noqa: E402

pytestmark = pytest.mark.skipif(not TA.SRC.exists() or not CR.keygen(), reason="C3 store or ssh-keygen unavailable")
CAP = "inventory-diff"
FC = {"kind": "failure_class", "value": "wrong_output"}
QN = 14
OLD_BAD = {0, 1, 2}  # cases of the qualification set the admitted v1 gets wrong
FIXED = "rejected by the withheld qualification gate"


def reply(body): return "```python\n" + body + "```"


def pin(tmp_path, *shas):
    (tmp_path / "pins.json").write_text(json.dumps({"schema": "hive-qualification-pins-v1", "pins": {CAP: list(shas)}}), encoding="utf-8")


@pytest.fixture
def qset(tmp_path, monkeypatch):
    from hive import capcontract as CC
    c = CC.get(CAP)
    gp = D._load("gen_private", c)
    cases = gp.generate(777, QN)
    sha = gp.set_sha(cases)
    d = tmp_path / "qpriv" / sha
    d.mkdir(parents=True)
    (d / "cases.json").write_text(json.dumps(cases, sort_keys=True, separators=(",", ":")), encoding="utf-8", newline="\n")
    cases = json.loads((d / "cases.json").read_text(encoding="utf-8"))
    monkeypatch.setattr(D, "QUAL_PINS", tmp_path / "pins.json")  # the repo's pin file is a trust root; scratch one for the generated set
    pin(tmp_path, sha)
    return SimpleNamespace(dir=str(tmp_path / "qpriv"), sha=sha, cases=cases, text=json.dumps([k["env"] for k in cases]))


@pytest.fixture
def extra(qset):
    from hive import capcontract as CC
    c = CC.get(CAP)
    env = D._load("gen_private", c).generate(999, 11)[10]["env"]
    assert env not in [k["env"] for k in qset.cases]
    return [{"name": "repro-extra", "env": env, "expected": D._load("oracle", c).expected(env)}]


@pytest.fixture
def engine(monkeypatch, tmp_path, qset, extra):
    """In-process containers + evaluator. Candidates carry a marker: `# v2 gain` fixes qualification case 0; `regress` fixes 0 but breaks 5; `nogain` changes nothing;
    `nodev` still fails the extra dev case. The admitted v1 (no marker) fails OLD_BAD and the extra dev case; everything else is right, hidden holdout included."""
    def run(src, text, checks=None, timeout=None, max_out=None, *, backend="container", operator_class="generated", **kw):
        ns = {}
        exec(compile(src, "<genome>", "exec"), ns)
        out = ns["apply"](text, checks)
        envs = json.loads(text) if text[:1] == "[" else None
        res = json.loads(out) if envs is not None else None
        if not isinstance(res, list) or len(res) != len(envs):
            return out
        new = "# v2" in src
        if text == qset.text:
            if not new and getattr(run, "prev_error", False):
                raise RuntimeError("the previous version crashes on the sealed set")
            bad = set(OLD_BAD)
            if "# v2 gain" in src: bad -= {0}
            elif "# v2 regress" in src: bad = (bad - {0}) | {5}
            for i in bad:
                res[i] = "{}"
        elif len(envs) != 24:  # public dev run
            for i, e in enumerate(envs):
                if e == extra[0]["env"] and (not new or "nodev" in src):
                    res[i] = "{}"
        return json.dumps(res)
    monkeypatch.setattr(EC, "run_isolated", run)

    def launch(args, evaluator=None):
        from hive import capcontract as CC
        c = next(x for x in CC.contracts() if x["verification"]["evaluator"]["path"] == evaluator)
        with CC.scope(c):
            CC.load_module("evaluate", c).main(args, run_container=lambda src, text: run(src, text))
        return SimpleNamespace(returncode=0, stdout="", stderr="")
    monkeypatch.setattr(D, "_launch", launch)
    monkeypatch.setattr(D, "PRIVATE", tmp_path / "priv")
    return run


@pytest.fixture
def auth(tmp_path, monkeypatch):
    info = H.init(str(tmp_path / "keys"), str(tmp_path / "signers"))
    monkeypatch.setattr(CR, "SIGNERS", Path(info["signers"]))
    return Path(info["key"])


@pytest.fixture
def store(tmp_path, auth, engine):
    root = tmp_path / "store"
    shutil.copytree(TA.SRC, root)
    H.admit(root, TA.EXP, auth, rerun=TA.rerun_fake(root))  # v1
    return root


def v1_body(store):
    s = Store(store)
    try:
        return CR.resolve_discovered(s, CAP)["statement"]["body"]
    finally:
        s.close()


def admitter(auth, **fixed):
    return lambda root, exp, **kw: H.admit(root, exp, auth, rerun=TA.rerun_fake(root), **dict(fixed, **kw))


def improve(store, auth, tmp_path, qset, extra, markers, use_extra=True, **kw):
    replies = [reply(v1_body(store) + f"\n# v2 {m}\n") for m in markers]
    srv, url = STUB.serve_thread({"R": replies}, log=str(tmp_path / "req.jsonl"))
    try:
        return A.improve(store, CAP, FC, admit=admitter(auth) if auth else None, stub_endpoint=url, private_dir=tmp_path / "priv",
                         qualification={"private_dir": qset.dir, "set_sha": qset.sha}, extra_dev=extra if use_extra else None, **kw)
    finally:
        srv.shutdown()


def active(store):
    s = Store(store)
    try:
        return CR.resolve_discovered(s, CAP)
    finally:
        s.close()


def exp_of(store, out):
    s = Store(store)
    try:
        return s.get(D.KEY + out["exp_id"])
    finally:
        s.close()


def chain_types(store):
    s = Store(store)
    try:
        return [e["type"] for e in CR.history(s, CAP)]
    finally:
        s.close()


# ---------------------------------------------------------------- the pure gate
def _r(hashes, n=None, err=None, passed=None):
    return {"case_result_sha256": hashes, "n": n if n is not None else len(hashes), "run_error": err, "pass_count": passed}


def test_gate_function_cases():
    want = ["a", "b", "c", "d"]

    def r(ok, **kw):
        h = [w if o else "x" for w, o in zip(want, ok)]
        return _r(h, passed=sum(ok), **kw)
    g = D.qualification_gate(want, r([1, 1, 0, 0]), r([1, 1, 1, 0]))
    assert g == {"met": True, "n": 4, "previous_pass": 2, "candidate_pass": 3, "gained": 1, "regressed": 0}
    assert D.qualification_gate(want, r([1, 1, 0, 0]), r([1, 0, 1, 1]))["met"] is False  # a regression, even with gains
    assert D.qualification_gate(want, r([1, 1, 0, 0]), r([1, 1, 0, 0]))["met"] is False  # no gain
    assert D.qualification_gate(want, r([1, 1, 1, 1]), r([1, 1, 1, 1]))["met"] is False  # nothing left to gain
    err = {"case_result_sha256": [None] * 4, "n": 4, "run_error": "boom", "pass_count": 0}
    with pytest.raises(Refused, match="no baseline"):  # a previous version that errored is no baseline: refused, not "passed nothing"
        D.qualification_gate(want, err, r([1, 0, 0, 0]))
    assert D.qualification_gate(want, r([1, 1, 0, 0]), dict(err))["met"] is False  # a crashing candidate still just passes nothing
    with pytest.raises(Refused):  # a receipt whose pass_count the oracle hashes do not support is never trusted
        D.qualification_gate(want, r([1, 1, 0, 0]), dict(r([1, 1, 1, 0]), pass_count=4))


# ---------------------------------------------------------------- the gate in the loop
def test_gain_without_regression_is_admitted_and_signed_with_the_qualification_block(store, auth, tmp_path, qset, extra):
    out = improve(store, auth, tmp_path, qset, extra, ["gain"])
    assert out["state"] == "ADMITTED" and out["version"] == 2
    s = Store(store)
    try:
        st = CR.resolve_discovered(s, CAP)["statement"]
        q = st["improvement"]["qualification"]
        assert q == {"set_sha": qset.sha, "n": QN, "previous_pass": QN - 3, "candidate_pass": QN - 2, "gained": 1, "regressed": 0}
        assert st["improvement"]["assistance"] == "LOCAL_HIVE" and st["improvement"]["objective_result"]["met"] is True
        assert "repro-extra" in st["improvement"]["regression"]["fixtures"]  # the disclosed reproduction is a dev case the candidate had to pass
        exp = s.get(D.KEY + out["exp_id"])
        assert exp["frozen"]["improve"]["qualification"] == {"set_sha": qset.sha, "n": QN} and exp["frozen"]["improve"]["extra_dev_sha"]
        assert exp["frozen"]["improve"]["hypothesis"] and exp["frozen"]["improve"]["success_criterion"]
        assert str(tmp_path) not in json.dumps(exp["frozen"])  # no path is frozen
        r = s.read_artifact(out["comparison"]["ref"])
        assert r["qualification"]["last"]["gained"] == 1 and r["verdict"] == "ADMITTED"
    finally:
        s.close()


def test_regression_is_rejected_with_the_fixed_sentence_and_a_later_gain_still_admits(store, auth, tmp_path, qset, extra):
    out = improve(store, auth, tmp_path, qset, extra, ["regress", "gain"])
    assert out["state"] == "ADMITTED"
    exp = exp_of(store, out)
    first = exp["proposals"][0]
    assert first["acceptance"]["verdict"] == "PASS" and first["objective"]["met"] is False and first["feedback"] == FIXED
    asked = [json.loads(l) for l in (tmp_path / "req.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    assert FIXED in json.dumps(asked[1])  # the proposer is told this and nothing more
    att = exp["qualification_eval"]["attempts"]
    assert [(a["met"], a["gained"], a["regressed"]) for a in att] == [(False, 1, 1), (True, 1, 0)]


def test_no_gain_is_rejected_and_v1_stays(store, auth, tmp_path, qset, extra):
    out = improve(store, auth, tmp_path, qset, extra, ["nogain", "nogain2"])
    assert out["state"] == "REJECTED" and out["active_version"] == 1 and chain_types(store) == ["admit", "rejected"]
    exp = exp_of(store, out)
    assert all(p["feedback"] == FIXED and p["objective"]["met"] is False for p in exp["proposals"])


def test_candidate_failing_the_extra_dev_case_never_reaches_the_gate(store, auth, tmp_path, qset, extra):
    out = improve(store, auth, tmp_path, qset, extra, ["gain nodev", "gain"])
    assert out["state"] == "ADMITTED"
    exp = exp_of(store, out)
    p0 = exp["proposals"][0]
    assert p0["dev"]["pass_count"] == p0["dev"]["n"] - 1 and p0["acceptance"] is None and "repro-extra" in p0["feedback"]  # public feedback may name it
    assert len(exp["qualification_eval"]["attempts"]) == 1


def test_proposer_never_sees_qualification_content_counts_or_hash(store, auth, tmp_path, qset, extra):
    out = improve(store, auth, tmp_path, qset, extra, ["regress", "gain"])
    asked = (tmp_path / "req.jsonl").read_text(encoding="utf-8")
    assert qset.sha not in asked
    assert "qualif" not in asked.replace(FIXED, "").lower()  # the one fixed sentence is all a proposer hears about it
    assert "repro-extra" in asked  # the extra dev case IS public
    exp = exp_of(store, out)
    secret = [k for k in qset.cases[10:]]  # the random cases: unique to the sealed set
    assert secret
    hidden_text = json.dumps([exp["feedback"], exp.get("best_feedback"), [p["feedback"] for p in exp["proposals"]], exp["calls"]])
    for k in secret:
        assert k["expected"][:80] not in asked and k["expected"][:80] not in hidden_text
        assert json.dumps(k["env"])[:80] not in asked
    for p in exp["proposals"]:  # no counts in anything a proposer-facing view is built from
        assert set(p["objective"]) == {"met", "why"} and not any(w in json.dumps(p) for w in ("previous_pass", "candidate_pass", "gained", "regressed", qset.sha))
    d = tmp_path / "store" / "discovery" / out["exp_id"]
    assert not list(d.glob("*qualification*"))  # the sealed-set receipts live outside discovery/
    assert list((tmp_path / "store" / "qualification" / out["exp_id"]).glob("receipt-qualification_*.json"))


def test_a_run_without_the_private_dir_is_interrupted_then_resumes(store, auth, tmp_path, qset, extra):
    s = Store(store)
    try:
        rec = D.open_improvement(s, CAP, FC, private_dir=tmp_path / "priv", qualification={"private_dir": qset.dir, "set_sha": qset.sha}, extra_dev=extra)
    finally:
        s.close()
    done = D.run_experiment(store, rec["exp_id"], private_dir=tmp_path / "priv")
    assert done["state"] == "INTERRUPTED" and "qualification" in done["reason"] and done["ledger"]["calls"] == 0


def test_open_improvement_refuses_a_set_that_does_not_hash_and_bad_extra_dev(store, tmp_path, qset, extra):
    bad = tmp_path / "bad" / qset.sha
    bad.mkdir(parents=True)
    (bad / "cases.json").write_text(json.dumps(qset.cases[:3]), encoding="utf-8")
    s = Store(store)
    try:
        with pytest.raises(Refused):
            D.open_improvement(s, CAP, FC, qualification={"private_dir": str(tmp_path / "bad"), "set_sha": qset.sha})
        with pytest.raises(Refused):
            D.open_improvement(s, CAP, FC, extra_dev=[{"name": "x", "env": {}, "expected": "e", "extra": 1}])
        with pytest.raises(Refused):
            D.open_improvement(s, CAP, FC, extra_dev=extra + extra)  # the same name twice
        assert len(D.experiments(s)) == 1  # nothing was opened
    finally:
        s.close()


def test_without_qualification_the_frozen_improvement_is_unchanged(store, tmp_path):
    s = Store(store)
    try:
        rec = D.open_improvement(s, CAP, FC, private_dir=tmp_path / "priv")
        assert set(rec["frozen"]["improve"]) == {"cap_id", "base_version", "base_statement_sha", "base_impl_sha256", "base_body", "objective", "explicit_request", "bypass"}
    finally:
        s.close()


# ---------------------------------------------------------------- admission recomputes the gate
def passed_unadmitted(store, tmp_path, qset, extra, markers=("gain",)):
    out = improve(store, None, tmp_path, qset, extra, list(markers))
    assert out["state"] == "AWAITING_ADMISSION"
    return out["exp_id"]


def test_admission_refuses_tampered_records_and_admits_the_untouched_one(store, auth, tmp_path, qset, extra):
    exp = passed_unadmitted(store, tmp_path, qset, extra)
    qd = tmp_path / "store" / "qualification" / exp
    cand = next(qd.glob("receipt-qualification_candidate-*.json"))
    prev = next(qd.glob("receipt-qualification_previous-*.json"))
    original = {p: p.read_bytes() for p in (cand, prev)}

    def admit(**kw):
        return H.admit(store, exp, auth, rerun=TA.rerun_fake(store), qualification_dir=qset.dir, **kw)

    def tamper(path, **change):
        r = json.loads(path.read_text(encoding="utf-8"))
        r.update(change)
        if "receipt_sha256" not in change:
            r["receipt_sha256"] = D._sha(json.dumps({k: v for k, v in r.items() if k != "receipt_sha256"}, sort_keys=True, separators=(",", ":")))
        path.write_text(json.dumps(r, sort_keys=True, indent=1), encoding="utf-8", newline="\n")
    r = json.loads(cand.read_text(encoding="utf-8"))
    for path, change in ((cand, {"pass_count": r["n"]}),  # claims more than the oracle supports (the receipt is re-sealed, so only the recompute can catch it)
                         (cand, {"case_result_sha256": ["0" * 64] * r["n"]}),  # per-case hashes that the evaluator does not reproduce
                         (prev, {"case_result_sha256": r["case_result_sha256"], "pass_count": r["pass_count"]})):  # a previous receipt made to look as good as the candidate's
        tamper(path, **change)
        with pytest.raises(Refused):
            admit()
        for p, b in original.items():
            p.write_bytes(b)
    cand.unlink()
    with pytest.raises(Refused):  # a missing saved receipt
        admit()
    cand.write_bytes(original[cand])
    with pytest.raises(Refused, match="registry"):  # no qualification_dir and nothing registered
        H.admit(store, exp, auth, rerun=TA.rerun_fake(store))
    assert active(store)["version"] == 1
    with pytest.raises(Refused):
        admit(assistance="NONSENSE")
    out = admit(assistance="EXTERNAL_DEVELOPER")
    assert out["version"] == 2
    st = active(store)["statement"]["improvement"]
    assert st["assistance"] == "EXTERNAL_DEVELOPER" and (st["qualification"]["gained"], st["qualification"]["regressed"]) == (1, 0)


def test_admission_recomputes_the_gate_so_a_flipped_regressing_record_is_refused(store, auth, tmp_path, qset, extra):
    out = improve(store, None, tmp_path, qset, extra, ["regress", "regress2"])
    assert out["state"] == "REJECTED"
    exp = exp_of(store, out)
    p = exp["proposals"][0]
    exp.update(state="CANDIDATE_PASSED", candidate_sha256=p["sha256"], receipt={"path": f"receipt-candidate-{p['sha256'][:12]}.json", "receipt_sha256": p["acceptance"]["receipt_sha256"]})
    s = Store(store)
    s.set(D.KEY + exp["exp_id"], exp)
    s.close()
    # the candidate's sealed-set receipt exists (it was evaluated), so only the recomputed gate stands in the way
    with pytest.raises(Refused):
        H.admit(store, exp["exp_id"], auth, rerun=TA.rerun_fake(store), qualification_dir=qset.dir)
    assert active(store)["version"] == 1


def test_registry_supplies_the_sealed_set_to_the_authority(store, auth, tmp_path, qset, extra):
    exp = passed_unadmitted(store, tmp_path, qset, extra)
    MT.register_qualification(store, CAP, qset.dir, qset.sha)
    out = H.admit(store, exp, auth, rerun=TA.rerun_fake(store))  # no qualification_dir: read from the operator's registry
    assert out["version"] == 2


def test_registry_for_another_set_is_refused(store, auth, tmp_path, qset, extra):
    from hive import capcontract as CC
    exp = passed_unadmitted(store, tmp_path, qset, extra)
    gp = D._load("gen_private", CC.get(CAP))
    other = gp.generate(778, QN)
    osha = gp.set_sha(other)
    (tmp_path / "other" / osha).mkdir(parents=True)
    (tmp_path / "other" / osha / "cases.json").write_text(json.dumps(other, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    pin(tmp_path, qset.sha, osha)
    MT.register_qualification(store, CAP, str(tmp_path / "other"), osha)
    with pytest.raises(Refused, match="registry"):
        H.admit(store, exp, auth, rerun=TA.rerun_fake(store))


# ---------------------------------------------------------------- R-01 review fixes
def _open(store, tmp_path, qset, extra, **kw):
    s = Store(store)
    try:
        return D.open_improvement(s, CAP, FC, private_dir=tmp_path / "priv", qualification={"private_dir": qset.dir, "set_sha": qset.sha}, extra_dev=extra, **kw)
    finally:
        s.close()


def test_an_unpinned_set_is_refused_when_opening_an_improvement(store, tmp_path, qset, extra):
    pin(tmp_path, "0" * 64)  # the repo pins some other set for this capability
    s = Store(store)
    try:
        with pytest.raises(Refused, match="pinned"):
            D.open_improvement(s, CAP, FC, qualification={"private_dir": qset.dir, "set_sha": qset.sha}, extra_dev=extra)
        assert len(D.experiments(s)) == 1  # nothing was opened
    finally:
        s.close()


def test_the_authority_refuses_a_set_that_is_no_longer_pinned(store, auth, tmp_path, qset, extra):
    exp = passed_unadmitted(store, tmp_path, qset, extra)
    pin(tmp_path, "0" * 64)  # a store record cannot decide which sealed set counts; the pin file does
    with pytest.raises(Refused):
        H.admit(store, exp, auth, rerun=TA.rerun_fake(store), qualification_dir=qset.dir)
    assert active(store)["version"] == 1
    pin(tmp_path, qset.sha)
    assert H.admit(store, exp, auth, rerun=TA.rerun_fake(store), qualification_dir=qset.dir)["version"] == 2


def test_a_previous_version_that_errors_on_the_sealed_set_ends_the_experiment_without_admission(store, auth, tmp_path, qset, extra, engine):
    engine.prev_error = True
    out = improve(store, auth, tmp_path, qset, extra, ["gain"])
    assert out["state"] == "REJECTED" and "baseline" in out["reason"] and chain_types(store) == ["admit", "rejected"] and active(store)["version"] == 1
    assert exp_of(store, out)["state"] == "NO_QUALIFYING_CANDIDATE" and exp_of(store, out)["ledger"]["calls"] == 0


def test_a_wrong_extra_dev_expected_is_refused_when_opening(store, tmp_path, qset, extra):
    bad = [dict(extra[0], expected='{"wrong": 1}')]
    s = Store(store)
    try:
        with pytest.raises(Refused, match="oracle"):
            D.open_improvement(s, CAP, FC, qualification={"private_dir": qset.dir, "set_sha": qset.sha}, extra_dev=bad)
        assert len(D.experiments(s)) == 1
    finally:
        s.close()


def test_the_authority_recomputes_extra_dev_expected_from_the_oracle(store, auth, tmp_path, qset, extra, monkeypatch):
    exp = passed_unadmitted(store, tmp_path, qset, extra)
    monkeypatch.setattr(D, "extra_dev_of", lambda s, imp: [dict(extra[0], expected='{"wrong": 1}')])
    with pytest.raises(Refused, match="oracle"):
        H.admit(store, exp, auth, rerun=TA.rerun_fake(store), qualification_dir=qset.dir)


def test_the_authority_refuses_a_rerun_that_did_not_evaluate_the_verified_body(store, auth, tmp_path, qset, extra):
    exp = passed_unadmitted(store, tmp_path, qset, extra)
    other = "0" * 64
    fake = TA.rerun_fake(store)
    with pytest.raises(Refused, match="verified body"):  # the admission re-run
        H.admit(store, exp, auth, rerun=lambda rec, out, bp: (dict(fake(rec, out, bp)[0], candidate_sha256=other), None), qualification_dir=qset.dir)

    def qr(rec, out, bp, label, qual):
        r, p = D._evaluate(rec, out, bp, label, None, qual=qual)
        return (dict(r, candidate_sha256=other) if label == "qualification_candidate" else r), p
    with pytest.raises(Refused, match="verified body"):  # the qualification re-run
        H.admit(store, exp, auth, rerun=fake, qualification_dir=qset.dir, qual_rerun=qr)
    assert active(store)["version"] == 1
    assert H.admit(store, exp, auth, rerun=fake, qualification_dir=qset.dir)["version"] == 2


def test_with_under_120s_of_wall_left_the_previous_qualification_run_is_not_started(store, tmp_path, qset, extra):
    rec = _open(store, tmp_path, qset, extra, budget={"wall_s": 100})
    done = D.run_experiment(store, rec["exp_id"], private_dir=tmp_path / "priv", qualification_dir=qset.dir)
    assert done["state"] == "INTERRUPTED" and "120 s" in done["reason"] and done["ledger"]["container_runs"] == 1 and "previous" not in done["baselines"]  # only the scripted baseline ran
