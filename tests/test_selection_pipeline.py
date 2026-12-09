"""P08 typed selection adapter: frozen comparisons, bound evidence, arbitration, fixture-only activation/revert. All fixtures are
labelled controlled data in tmp stores; nothing here is natural-task performance evidence."""
import hashlib
import json

import pytest

from hive import checkpoint_manager as CM
from hive import lineage as L
from hive import selection_pipeline as SP
from hive.checkpoint_manager import Checkpoints
from hive.review_gate import evaluate as gate
from hive.run_state import RunStates
from hive.storage import Store

REQ = {"id": "fixture-seekable-review", "revision": "r1"}
EVAL = "evaluator-x"
CASES = [{"case_id": "e1", "group": "g1", "split": "evaluation", "refs": ["in:e1"]},
         {"case_id": "e2", "group": "g2", "split": "evaluation", "refs": ["in:e2"]},
         {"case_id": "r1", "group": "g3", "split": "retention", "refs": ["in:r1"]}]


SHARED = hashlib.sha256(b"shared public clip").hexdigest()  # a source digest every output carries; it identifies no output


def out_of(s, name, case): return s.put_artifact({"out": name, "case": case, "source_clip_sha256": SHARED,
                                                  "stage_zip_sha256": hashlib.sha256((name + case).encode()).hexdigest()})
def name_of(s, c): return s.read_artifact(L.metadata_of(s, c)["candidate_ref"])["method"]
def dig(ref): return ref[len("artifacts/"):-len(".json")]


def receipt(s, ev, out, c, case, verdict="PASS"):  # stands in for the independent evaluator's structured public receipt
    rec = {"kind": "external_checker_receipt", "evaluator_sha256": ev["sha256"], "candidate": c, "case_id": case,
           "output_sha256": dig(out), "verdict": verdict, "evaluator_manifest_sha256": ev.get("manifest_sha256")}
    return s.put_artifact({k: v for k, v in rec.items() if v is not None})


def cand(s, name, author, kind="procedure", source=("src:" + "x",), req=REQ, predecessor=None):
    return SP.register_candidate(s, kind=kind, requirement=req, candidate_ref=s.put_artifact({"method": name}),
                                 output_refs=[out_of(s, name, k) for k in ("e1", "e2", "r1")], method_lineage=["method:" + name],
                                 source_refs=list(source), applicability={"preconditions": [name + " precondition"]},
                                 predictions=[{"claim": name + " distinguishes on seek"}], author=author, predecessor=predecessor)


def world(tmp_path, output_type="code", incumbent=None, evidence_class="natural", cases=CASES, deps=False, **kw):
    s = Store(tmp_path / "store")
    a, b = cand(s, "range-http", "worker-a"), cand(s, "blob-fetch", "worker-b")
    evf = tmp_path / "evaluator.py"; evf.write_text("def check(x): return x\n")
    ev = {"identity": EVAL, "version": "1", "sha256": hashlib.sha256(evf.read_bytes()).hexdigest(), "path": str(evf)}
    if deps:  # stand-in imported module + case file (fixture bytes; only hashed by the pipeline)
        (tmp_path / "checker_lib.py").write_text("THRESH = 1\n"); (tmp_path / "cases.json").write_text('{"cases": "pinned"}')
        ev["dependencies"] = [{"path": str(tmp_path / f), "role": r, "sha256": hashlib.sha256((tmp_path / f).read_bytes()).hexdigest()}
                              for f, r in (("checker_lib.py", "code"), ("cases.json", "case"))]
    inc = {"a": a, "b": b, None: None}[incumbent]
    cid = SP.freeze(s, requirement=REQ, candidates=[a, b], incumbent=inc, evaluator=ev, cases=cases,
                    operating_conditions={"machine": "fixture"}, retention={"holder": EVAL, "case_ids": ["r1"]},
                    output_type=output_type, author="coordinator", evidence_class=evidence_class, **kw)
    if SP.frozen(s, cid)[0]["evaluator"].get("manifest_sha256"): ev["manifest_sha256"] = SP.frozen(s, cid)[0]["evaluator"]["manifest_sha256"]
    return s, a, b, cid, ev, evf


def report(s, cid, c, case, ev, checks=(("PASS", EVAL, "k-eval", "whole_result"),), attempt=1, status="COMPLETED", otype="code",
           unit=None, out=None, receipts=True):
    out = out or out_of(s, name_of(s, c), case)
    refs = [SP.make_check(s, comparison=cid, candidate=c, case_id=case, output_ref=out, evaluator_sha256=ev["sha256"], checker=who,
                          independence_key=key, scope=scope, output_type=otype, receipt_refs=[receipt(s, ev, out, c, case, None if otype == "scalar" else v)] if receipts else [],
                          verdict=None if otype == "scalar" else v, value=v if otype == "scalar" else None, unit=unit)
            for v, who, key, scope in checks] if status == "COMPLETED" else []
    return {"comparison": cid, "frozen_ref": SP.frozen(s, cid)[1], "candidate": c, "case_id": case, "attempt": attempt,
            "evaluator": {k: ev[k] for k in ("identity", "version", "sha256")}, "status": status,
            "output_ref": out if status == "COMPLETED" else None, "check_refs": refs, "effort": {"calls": 1, "wall_s": 0.5}}


def fill(s, cid, ev, plan, **kw):
    for (c, case), checks in plan.items():
        SP.ingest(s, cid, report(s, cid, c, case, ev, checks, **kw))


P, F = ("PASS", EVAL, "k-eval", "whole_result"), ("FAIL", EVAL, "k-eval", "whole_result")


def test_selects_supported_candidate_and_retains_losers(tmp_path):
    s, a, b, cid, ev, _ = world(tmp_path)
    fill(s, cid, ev, {(a, "e1"): [P], (a, "e2"): [P], (a, "r1"): [P], (b, "e1"): [F], (b, "e2"): [P], (b, "r1"): [P]})
    d = SP.decide(s, cid)
    assert d["decision"] == "SELECTED" and d["winner"] == a and d["effort"] == {"attempts": 6, "calls": 6, "wall_s": 3.0, "unknown_effort_attempts": 0}
    rs = RunStates(s)
    assert rs.resume(a)["state"] == "ACCEPTED" and rs.resume(b)["state"] == "REJECTED" and rs.resume(cid)["state"] == "ACCEPTED"
    assert len(s.get("selection/outcomes/" + cid)) == 6 and SP.decide(s, cid)["decision_ref"] == d["decision_ref"]  # idempotent
    with pytest.raises(SP.SelectionError, match="closed"):
        SP.ingest(s, cid, report(s, cid, b, "e1", ev, [P], attempt=2))


def test_controlled_wrong_majority_follows_independent_checks(tmp_path):
    s, a, b, cid, ev, _ = world(tmp_path, evidence_class="controlled_fixture")
    self_claims = [("PASS", "worker-a", "self", "whole_result")] * 3  # repeated author claims: majority by count would pick A
    plan = {(a, c): self_claims + [F] for c in ("e1", "e2")}
    plan.update({(b, c): [P] for c in ("e1", "e2")}); plan[(a, "r1")] = [P]; plan[(b, "r1")] = [P]
    fill(s, cid, ev, plan)
    d = SP.evaluate(s, cid)
    assert d["decision"] == "SELECTED" and d["winner"] == b and d["evidence_class"] == "controlled_fixture"
    assert sum(len(s.read_artifact(r)["check_refs"]) for r in s.get("selection/outcomes/" + cid)) == 12  # all claims retained


def test_correlated_repeats_do_not_outvote_an_independent_key(tmp_path):
    s, a, b, cid, ev, _ = world(tmp_path, independent_checkers=["pixel-checker"])
    plan = {(c, k): [P] for c in (a, b) for k in ("e1", "e2", "r1")}
    plan[(a, "e1")] = [P, P, P, ("FAIL", "pixel-checker", "k-pixels", "whole_result")]  # 3 correlated PASS vs 1 independent FAIL
    fill(s, cid, ev, plan)
    d = SP.evaluate(s, cid)
    assert d["decision"] == "INCONCLUSIVE" and any("contested" in u["why"] for u in d["unknown"])


def test_partial_checks_do_not_certify_code_or_media(tmp_path):
    s, a, b, cid, ev, _ = world(tmp_path)
    plan = {(c, k): [P] for c in (a, b) for k in ("e1", "e2", "r1")}
    plan[(a, "e1")] = [("PASS", EVAL, "k-eval", "partial")]
    fill(s, cid, ev, plan)
    assert SP.evaluate(s, cid)["decision"] == "INCONCLUSIVE"


def test_unknown_and_unfinished_retained_inconclusive_no_promotion(tmp_path):
    s, a, b, cid, ev, _ = world(tmp_path, incumbent="b")
    fill(s, cid, ev, {(a, "e1"): [P], (a, "e2"): [P], (a, "r1"): [P], (b, "e1"): [F], (b, "r1"): [P]})
    SP.ingest(s, cid, report(s, cid, b, "e2", ev, status="UNFINISHED"))
    d = SP.decide(s, cid)
    assert d["decision"] == "INCONCLUSIVE" and {"candidate": b, "case_id": "e2", "why": "unfinished"} in d["unknown"]
    assert RunStates(s).resume(a)["state"] == "ADMITTED" and len(s.get("selection/outcomes/" + cid)) == 6
    with pytest.raises(SP.SelectionError, match="SELECTED"):
        SP.activate(s, cid, fixture=True)


def test_tie_is_inconclusive(tmp_path):
    s, a, b, cid, ev, _ = world(tmp_path)
    fill(s, cid, ev, {(c, k): [P] for c in (a, b) for k in ("e1", "e2", "r1")})
    d = SP.decide(s, cid)
    assert d["decision"] == "INCONCLUSIVE" and d["winner"] is None and RunStates(s).resume(b)["state"] == "ADMITTED"


def test_keep_incumbent_rejects_challenger_without_activation(tmp_path):
    s, a, b, cid, ev, _ = world(tmp_path, incumbent="b")
    fill(s, cid, ev, {(a, "e1"): [F], (a, "e2"): [P], (a, "r1"): [P], (b, "e1"): [P], (b, "e2"): [P], (b, "r1"): [P]})
    d = SP.decide(s, cid)
    assert d["decision"] == "KEEP_INCUMBENT" and RunStates(s).resume(a)["state"] == "REJECTED" and RunStates(s).resume(b)["state"] == "ADMITTED"


def test_rejects_stale_tamper_wrong_candidate_swap_and_missing_attempt(tmp_path):
    s, a, b, cid, ev, evf = world(tmp_path)
    good = report(s, cid, a, "e1", ev)
    for mutate, msg in [(lambda r: r.update(frozen_ref="artifacts/" + "0" * 64 + ".json"), "stale"),
                        (lambda r: r.update(candidate=b), "frozen output identities"),
                        (lambda r: r.update(candidate=b, output_ref=out_of(s, "blob-fetch", "e1")), "another comparison/candidate"),
                        (lambda r: r.update(evaluator={**r["evaluator"], "sha256": "f" * 64}), "evaluator swap"),
                        (lambda r: r.update(evaluator={**r["evaluator"], "identity": "worker-a"}), "evaluator swap"),
                        (lambda r: r.update(attempt=2), "missing attempt"),
                        (lambda r: r.update(case_id="holdout-x"), "outside the frozen assignment"),
                        (lambda r: r.update(check_refs=[]), "status flag alone"),
                        (lambda r: r.update(candidate="c" * 64), "outside the frozen comparison")]:
        bad = json.loads(json.dumps(good)); mutate(bad)
        with pytest.raises(SP.SelectionError, match=msg):
            SP.ingest(s, cid, bad)
    SP.ingest(s, cid, good)
    changed = dict(good, effort={"calls": 9, "wall_s": 1.0})
    with pytest.raises(SP.SelectionError, match="different content"):
        SP.ingest(s, cid, changed)
    ck = s.root / good["check_refs"][0]; ck.write_bytes(ck.read_bytes() + b" ")  # tamper an immutable check
    with pytest.raises(SP.SelectionError, match="immutable"):
        SP.ingest(s, cid, report(s, cid, a, "e2", ev, out=None) | {"check_refs": good["check_refs"]})
    evf.write_text("def check(x): return True\n")  # tamper evaluator code after freeze
    with pytest.raises(SP.SelectionError, match="tampered"):
        SP.ingest(s, cid, report(s, cid, b, "e1", ev))


def test_scalar_units_and_artifact_blending(tmp_path):
    s, a, b, cid, ev, _ = world(tmp_path, output_type="scalar", unit="ms", direction="lower")
    with pytest.raises(SP.SelectionError, match="incompatible units"):
        SP.ingest(s, cid, report(s, cid, a, "e1", ev, [(120.0, EVAL, "k", "scalar")], otype="scalar", unit="s"))
    with pytest.raises(SP.SelectionError, match="blending"):
        SP.ingest(s, cid, report(s, cid, a, "e1", ev, [P], otype="media"))
    vals = {(a, "e1"): 100.0, (a, "e2"): 110.0, (a, "r1"): 90.0, (b, "e1"): 300.0, (b, "e2"): 280.0, (b, "r1"): 95.0}
    for (c, k), v in vals.items():
        SP.ingest(s, cid, report(s, cid, c, k, ev, [(v, EVAL, "k", "scalar")], otype="scalar", unit="ms"))
    assert SP.evaluate(s, cid)["winner"] == a
    s2 = Store(tmp_path / "s2")
    x, y = cand(s2, "m1", "w1"), cand(s2, "m2", "w2", kind="artifact_method")
    with pytest.raises(SP.SelectionError, match="different kinds"):
        SP.freeze(s2, requirement=REQ, candidates=[x, y], incumbent=None, evaluator={"identity": EVAL, "version": "1", "sha256": "a" * 64},
                  cases=CASES, operating_conditions={}, retention={"holder": EVAL, "case_ids": ["r1"]}, output_type="code", author="c")


def test_label_and_research_need_qualification(tmp_path):
    with pytest.raises(SP.SelectionError, match="calibrated"):
        world(tmp_path / "l", output_type="label")
    s, a, b, cid, ev, _ = world(tmp_path / "r", output_type="research")
    src = s.put_artifact({"source": "doc"})
    for c, ok in ((a, True), (b, False)):
        for k in ("e1", "e2", "r1"):
            out = out_of(s, name_of(s, c), k)
            ck = SP.make_check(s, comparison=cid, candidate=c, case_id=k, output_ref=out, evaluator_sha256=ev["sha256"], checker=EVAL,
                               independence_key="k", scope="source_reconciliation", output_type="research", verdict="PASS",
                               receipt_refs=[receipt(s, ev, out, c, k)],
                               reconciled_sources=[src] if ok else [])
            SP.ingest(s, cid, {**report(s, cid, c, k, ev, status="UNKNOWN"), "status": "COMPLETED", "output_ref": out, "check_refs": [ck]})
    d = SP.evaluate(s, cid)
    assert d["decision"] == "INCONCLUSIVE" and all(u["candidate"] == b for u in d["unknown"])  # unreconciled claims prove nothing


def test_transitive_lineage_split_leakage(tmp_path):
    leaky = [{"case_id": "e1", "group": "g1", "split": "evaluation", "refs": ["x"]},
             {"case_id": "e2", "group": "g2", "split": "evaluation", "refs": ["x", "y"]},
             {"case_id": "r1", "group": "g3", "split": "retention", "refs": ["y"]}]
    with pytest.raises(SP.SelectionError, match="spans splits"):
        world(tmp_path / "a", cases=leaky)
    s = Store(tmp_path / "b")
    p0 = L.register(s, "identity", [], {}, "e" * 64, {"root": "P0"})
    base = L.register(s, "base", [p0], {"class": "data_rule"}, "e" * 64, {})
    v1 = L.register(s, "variant-1", [base], {"class": "data_rule"}, "e" * 64, {})
    v2 = L.register(s, "variant-2", [base], {"class": "data_rule"}, "e" * 64, {})
    a, b = cand(s, "m1", "w1", source=[v1]), cand(s, "m2", "w2")
    cases = [dict(CASES[0], refs=[v2]), CASES[1], CASES[2]]  # sibling parameter variant of a's source shares ancestry
    with pytest.raises(SP.SelectionError, match="leakage"):
        SP.freeze(s, requirement=REQ, candidates=[a, b], incumbent=None, evaluator={"identity": EVAL, "version": "1", "sha256": "a" * 64},
                  cases=cases, operating_conditions={}, retention={"holder": EVAL, "case_ids": ["r1"]}, output_type="code", author="c")


def test_independent_retention_contract(tmp_path):
    s = Store(tmp_path / "s"); a, b = cand(s, "m1", "w1"), cand(s, "m2", "w2")
    base = dict(requirement=REQ, candidates=[a, b], incumbent=None, cases=CASES, operating_conditions={}, output_type="code", author="c")
    ev = {"identity": EVAL, "version": "1", "sha256": "a" * 64}
    for kw, msg in [(dict(evaluator=ev, retention={"holder": "w1", "case_ids": ["r1"]}), "held by the independent evaluator"),
                    (dict(evaluator={**ev, "identity": "w2"}, retention={"holder": "w2", "case_ids": ["r1"]}), "independent of candidate"),
                    (dict(evaluator=ev, retention={"holder": EVAL, "case_ids": []}), "exactly the retention"),
                    (dict(evaluator={**ev, "path": str(tmp_path / "missing.py")}, retention={"holder": EVAL, "case_ids": ["r1"]}), "moved")]:
        with pytest.raises(SP.SelectionError, match=msg):
            SP.freeze(s, **base, **kw)
    s2, x, y, cid, ev2, _ = world(tmp_path / "w", incumbent="b")
    fill(s2, cid, ev2, {(x, "e1"): [P], (x, "e2"): [P], (x, "r1"): [F], (y, "e1"): [F], (y, "e2"): [F], (y, "r1"): [P]})
    d = SP.evaluate(s2, cid)
    assert d["decision"] == "INCONCLUSIVE" and "retention" in d["reasons"][0]


def test_metadata_candidate_is_not_executable(tmp_path):
    s = Store(tmp_path); a = cand(s, "m1", "w1")
    g = L.get(s, a)
    assert g["operator"] == {"class": "candidate_metadata", "executable": False} and g["backend"] == "none"
    with pytest.raises(KeyError):
        s.read_artifact(g["body_ref"])["text"]  # interpreters that compile genome text fail closed
    with pytest.raises(ValueError, match="FR-8"):
        L.register(s, "print(1)", [L.get(s, a)["parent_hashes"][0]], {"class": "candidate_metadata"}, "e" * 64, {})
    with pytest.raises(ValueError, match="not a typed candidate"):
        L.metadata_of(s, g["parent_hashes"][0])
    assert L.verify_lineage(s, a) == []


def _selected(tmp_path, evidence_class="natural"):
    s, a, b, cid, ev, _ = world(tmp_path, incumbent="b", evidence_class=evidence_class)
    fill(s, cid, ev, {(a, "e1"): [P], (a, "e2"): [P], (a, "r1"): [P], (b, "e1"): [F], (b, "e2"): [F], (b, "r1"): [P]})
    assert SP.decide(s, cid)["decision"] == "SELECTED"
    return s, a, b, cid


def test_activation_and_compatible_revert_survive_restart_in_labelled_fixture(tmp_path):
    s, a, b, cid = _selected(tmp_path, "controlled_fixture")
    with pytest.raises(SP.SelectionError, match="labelled isolated fixture"):
        SP.activate(s, cid, fixture=True)
    Checkpoints(s).mark_fixture("p08 controlled activation fixture")
    out = SP.activate(s, cid, fixture=True)
    root = s.root; s.close()
    s = Store(root)
    assert SP.active(s)["active"] == a and SP.active(s)["predecessor"] == b and SP.active(s)["controlled_fixture"] is True
    cp = Checkpoints(s)
    with pytest.raises(ValueError, match="stale revert"):
        SP.revert(s, out["incumbent_checkpoint"], expected_current=out["incumbent_checkpoint"])
    other = cp.save({**SP.active(s), "requirement_sha256": "9" * 64, "active": b}, {}, approved=True)
    with pytest.raises(ValueError, match="incompatible revert"):
        SP.revert(s, other, expected_current=out["checkpoint"])
    with pytest.raises(ValueError, match="stale activation"):
        cp.promote_fixture(cp.save({**SP.active(s), "predecessor": "z" * 64}, {}, approved=True))
    assert SP.revert(s, out["incumbent_checkpoint"], expected_current=out["checkpoint"])["active"] == b
    s.close(); s = Store(root)
    assert SP.active(s)["active"] == b and s.get("last_rollback")["restored"] == out["incumbent_checkpoint"]
    with pytest.raises(ValueError, match="incompatible revert"):  # cannot revert past the incumbent: it has no predecessor
        SP.revert(s, out["checkpoint"], expected_current=out["incumbent_checkpoint"])


def test_production_gate_unchanged_and_fixture_fenced(tmp_path, monkeypatch):
    s, a, b, cid = _selected(tmp_path / "nat")
    with pytest.raises(SP.SelectionError, match="fixture-only"):
        SP.activate(s, cid, gate_input={})  # no incumbent checkpoint and not a fixture
    cp = Checkpoints(s)
    ref = cp.save({"kind": CM.SELECTION_KIND, "active": a, "predecessor": None, "requirement_sha256": "r", "candidate_kind": "procedure",
                   "controlled_fixture": False}, {}, approved=True)
    with pytest.raises(ValueError, match="review_gate"):
        cp.promote(ref)
    with pytest.raises(ValueError, match="not a labelled isolated fixture"):
        cp.promote_fixture(ref)
    assert cp.record_review(ref, {})["decision"] == "QUARANTINE" and s.get("current_checkpoint") is None
    s3, x, y, cid3, ev3, _ = world(tmp_path / "noinc")
    fill(s3, cid3, ev3, {(x, "e1"): [P], (x, "e2"): [P], (x, "r1"): [P], (y, "e1"): [F], (y, "e2"): [F], (y, "r1"): [P]})
    SP.decide(s3, cid3)
    got = SP.activate(s3, cid3, gate_input={})
    assert got["promoted"] is False and got["review"]["decision"] == "QUARANTINE" and s3.get("current_checkpoint") is None
    weak = {k: True for k in ("provenance_valid", "critical_passed", "reviewer_independent", "holdout_locked", "holdout_unused_for_learning",
                              "no_regression", "within_budget", "fresh_process_reproduced", "ablation_passed")}
    weak.update(author_id="a", reviewer_id="r", paired_summary={"n": 23, "delta": 1, "variance": 0, "ci_low": 1, "ci_high": 1})
    assert gate(weak)["decision"] == "QUARANTINE"  # 24 matched-task threshold untouched
    sf, *_rest, cidf = _selected(tmp_path / "fix", "controlled_fixture")
    with pytest.raises(SP.SelectionError, match="controlled-fixture evidence"):
        SP.activate(sf, cidf, gate_input=weak)
    monkeypatch.setattr(CM, "CANONICAL_STORES", (str((tmp_path / "fix" / "store").resolve()).replace("\\", "/").casefold(),))
    with pytest.raises(ValueError, match="canonical"):
        Checkpoints(sf).mark_fixture("x")


def test_cli_status_is_read_only_and_outcome_module_optional(tmp_path, monkeypatch, capsys):
    from hive import cli
    s, a, b, cid = _selected(tmp_path)
    root = s.root; s.close()
    snap = lambda: sorted(p.name for p in (root / "artifacts").iterdir())
    before = snap()
    assert cli.main(["--store", str(root), "selection", "status", "--comparison", cid]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["state"] == "ACCEPTED" and out["evaluation"]["winner"] == a and snap() == before
    assert cli.main(["--store", str(root), "selection", "status"]) == 0 and cid in json.loads(capsys.readouterr().out)["comparisons"]
    assert cli.main(["--store", str(tmp_path / "absent"), "selection", "status"]) == 2 and not (tmp_path / "absent").exists()
    capsys.readouterr()
    monkeypatch.setattr(SP, "_outcome_module", lambda: (None, "ModuleNotFoundError: absent"))
    assert cli.main(["--store", str(root), "selection", "readiness"]) == 0
    assert json.loads(capsys.readouterr().out) == {"available": False, "reason": "ModuleNotFoundError: absent"}
    calls = []
    fake = type("M", (), {"collect": staticmethod(lambda r, t, annotations=None: calls.append((r, t)) or {"schema": "x"})})
    monkeypatch.setattr(SP, "_outcome_module", lambda: (fake, None))
    assert cli.main(["--store", str(root), "selection", "outcomes", "--task", "t1", "--task", "t2"]) == 0
    assert calls == [(str(root), ["t1", "t2"])]


def test_natural_checks_need_bound_external_receipts_and_frozen_outputs(tmp_path):
    s, a, b, cid, ev, _ = world(tmp_path)
    with pytest.raises(SP.SelectionError, match="no immutable external receipt"):
        SP.ingest(s, cid, report(s, cid, a, "e1", ev, receipts=False))
    out = out_of(s, "range-http", "e1")
    for rec, msg in [({"evaluator_sha256": ev["sha256"], "zip_sha256": "1" * 64}, "evaluated output"),
                     ({"evaluator_sha256": "2" * 64, "output": out}, "evaluator sha256")]:
        ck = SP.make_check(s, comparison=cid, candidate=a, case_id="e1", output_ref=out, evaluator_sha256=ev["sha256"], checker=EVAL,
                           independence_key="k", scope="whole_result", output_type="code", verdict="PASS", receipt_refs=[s.put_artifact(rec)])
        with pytest.raises(SP.SelectionError, match=msg):
            SP.ingest(s, cid, {**report(s, cid, a, "e1", ev), "check_refs": [ck]})
    stray = s.put_artifact({"out": "range-http", "case": "e1", "stage_zip_sha256": "3" * 64})
    with pytest.raises(SP.SelectionError, match="frozen output identities"):
        SP.ingest(s, cid, report(s, cid, a, "e1", ev, out=stray))
    sf, x, _y, cidf, evf, _ = world(tmp_path / "fx", evidence_class="controlled_fixture")
    SP.ingest(sf, cidf, report(sf, cidf, x, "e1", evf, receipts=False))  # controlled fixture: labelled, receipts optional


SAME = [{"case_id": "e1", "group": "clip", "split": "evaluation", "refs": ["clip:sha"]},
        {"case_id": "e2", "group": "clip", "split": "evaluation", "refs": ["clip:sha"]},
        {"case_id": "r1", "group": "clip", "split": "retention", "refs": ["clip:sha"]}]


def test_same_source_mechanism_retention_is_explicit_and_never_production(tmp_path):
    with pytest.raises(SP.SelectionError, match="spans splits"):
        world(tmp_path / "strict", cases=SAME)
    s, a, b, cid, ev, _ = world(tmp_path / "mech", cases=SAME, retention_mode="same_source_mechanism", incumbent="b")
    spec, _ = SP.frozen(s, cid)
    assert spec["independent_dataset_holdout"] is False and spec["same_source_conflicts"]
    fill(s, cid, ev, {(a, "e1"): [P], (a, "e2"): [P], (a, "r1"): [P], (b, "e1"): [F], (b, "e2"): [F], (b, "r1"): [P]})
    d = SP.decide(s, cid)
    assert d["decision"] == "SELECTED" and d["winner"] == a and d["independent_dataset_holdout"] is False
    assert d["retention_mode"] == "same_source_mechanism"
    with pytest.raises(SP.SelectionError, match="mechanism retention is not dataset-holdout"):
        SP.activate(s, cid, gate_input={})
    with pytest.raises(SP.SelectionError, match="retention_mode"):
        world(tmp_path / "bad", retention_mode="loose")


def test_incumbent_route_is_the_real_executor_decision():
    seen = []
    class Ex:
        def _decision(self, task, route, policy): seen.append((task, route, policy)); return {"selected": "tool"}
    got = SP.incumbent_route_decision(Ex(), {"id": "t"}, None, "pol")
    assert got["decision"] == {"selected": "tool"} and seen == [({"id": "t"}, None, "pol")] and got["selection_overhead_s"] >= 0
    assert not hasattr(SP, "incumbent_route")


def _variants(s):
    p0 = L.register(s, "identity", [], {}, "e" * 64, {"root": "P0"})
    base = L.register(s, "base", [p0], {"class": "data_rule"}, "e" * 64, {})
    return (L.register(s, "variant-1", [base], {"class": "data_rule"}, "e" * 64, {}),
            L.register(s, "variant-2", [base], {"class": "data_rule"}, "e" * 64, {}))


def test_s1_exposed_task_inputs_are_an_explicit_pinned_fixture_partition(tmp_path):
    s = Store(tmp_path / "s")
    clip = s.put_artifact({"public_clip_sha256": SHARED, "role": "exposed task input"})
    recipe = s.put_artifact({"public_recipe": "cues-v1"})
    oracle = s.put_artifact({"expected": "hidden answer lineage stand-in"})
    v1, v2 = _variants(s)
    a, b = cand(s, "range-http", "worker-a", source=[clip]), cand(s, "blob-fetch", "worker-b", source=[clip])
    cases = [{"case_id": k, "group": "clip-" + k, "split": sp, "refs": [clip], "hidden_refs": [oracle, v2]}
             for k, sp in (("e1", "evaluation"), ("e2", "evaluation"), ("r1", "retention"))]
    ev = {"identity": EVAL, "version": "1", "sha256": "a" * 64}

    def fz(cands=(a, b), cs=cases, **kw):
        opts = dict(evidence_class="controlled_fixture", retention_mode="same_source_mechanism", exposed_inputs=[clip]); opts.update(kw)
        return SP.freeze(s, requirement=REQ, candidates=list(cands), incumbent=None, evaluator=ev, cases=cs, operating_conditions={},
                         retention={"holder": EVAL, "case_ids": ["r1"]}, output_type="media", author="coordinator", **opts)
    cid = fz()
    spec = SP.frozen(s, cid)[0]
    assert spec["exposed_task_inputs"] == [clip] and spec["independent_dataset_holdout"] is False
    assert len({c["component"] for c in spec["cases"]}) == 1 and spec["cases"][0]["hidden_refs"] == sorted([oracle, v2])
    assert all(clip in c["refs"] for c in spec["cases"])  # ancestry kept, not omitted
    for kw, msg in [(dict(exposed_inputs=[]), "leakage"),  # honest ancestry without explicit declaration still refuses
                    (dict(evidence_class="natural", exposed_inputs=[]), "leakage"),  # natural reuse refuses
                    (dict(evidence_class="natural"), "exposed task inputs are allowed only"),
                    (dict(retention_mode="independent"), "exposed task inputs are allowed only"),
                    (dict(exposed_inputs=[clip, oracle]), "hidden oracle"),
                    (dict(exposed_inputs=[clip, recipe]), "declared case input"),
                    (dict(exposed_inputs=["artifacts/" + "9" * 64 + ".json"]), "exposed task input pin")]:
        with pytest.raises(SP.SelectionError, match=msg):
            fz(**kw)
    peek = cand(s, "peek", "worker-c", source=[clip, oracle])  # candidate built from hidden oracle
    sib = cand(s, "sib", "worker-d", source=[clip, v1])  # candidate built from a sibling of hidden oracle lineage
    with_recipe = cand(s, "rcp", "worker-e", source=[clip, recipe])
    rcases = [dict(c, refs=[clip, recipe]) for c in cases]  # recipe known to cases but not declared exposed
    for cands, cs in (((a, peek), cases), ((a, sib), cases), ((a, with_recipe), rcases)):
        with pytest.raises(SP.SelectionError, match="leakage"):
            fz(cands=cands, cs=cs)
    SP.ingest(s, cid, report(s, cid, a, "e1", ev, otype="media", receipts=False))
    pin = s.root / clip; pin.write_bytes(pin.read_bytes() + b" ")  # pins are immutable: tamper is refused afterwards
    with pytest.raises(SP.SelectionError, match="exposed task input pin"):
        SP.ingest(s, cid, report(s, cid, a, "e2", ev, otype="media", receipts=False))
    d = SP.evaluate(s, cid)
    assert d["decision"] == "INCONCLUSIVE" and any("exposed task input pin" in r for r in d["reasons"])


def test_s2_min_groups_counts_transitive_components_not_group_names(tmp_path):
    related = [{"case_id": "e1", "group": "g1", "split": "evaluation", "refs": ["clip:a"]},
               {"case_id": "e2", "group": "g2", "split": "evaluation", "refs": ["clip:a", "in:e2"]},  # renamed related copy
               {"case_id": "r1", "group": "g3", "split": "retention", "refs": ["in:r1"]}]
    with pytest.raises(SP.SelectionError, match="exceeds the 1 independent"):
        world(tmp_path / "rel", cases=related, min_groups=2)
    s = Store(tmp_path / "lin"); v1, v2 = _variants(s)
    x, y = cand(s, "m1", "w1"), cand(s, "m2", "w2")
    with pytest.raises(SP.SelectionError, match="exceeds the 1 independent"):  # sibling parameter variants share an ancestor
        SP.freeze(s, requirement=REQ, candidates=[x, y], incumbent=None, evaluator={"identity": EVAL, "version": "1", "sha256": "a" * 64},
                  cases=[dict(CASES[0], refs=[v1]), dict(CASES[1], refs=[v2]), CASES[2]], operating_conditions={},
                  retention={"holder": EVAL, "case_ids": ["r1"]}, output_type="code", author="c", min_groups=2)
    win = lambda a, b: {(a, "e1"): [P], (a, "e2"): [P], (a, "r1"): [P], (b, "e1"): [F], (b, "e2"): [F], (b, "r1"): [P]}
    s, a, b, cid, ev, _ = world(tmp_path / "one", cases=related)
    fill(s, cid, ev, win(a, b))
    d = SP.evaluate(s, cid)
    assert d["decision"] == "SELECTED" and len(d["group_scores"][a]) == 1  # two names, one independent component
    assert ["g1", "g2"] in d["component_groups"].values()
    s, a, b, cid, ev, _ = world(tmp_path / "two", min_groups=2)
    fill(s, cid, ev, win(a, b))
    d = SP.evaluate(s, cid)
    assert d["decision"] == "SELECTED" and len(d["group_scores"][a]) == 2  # disconnected components can meet min_groups=2
    s, a, b, cid, ev, _ = world(tmp_path / "tie", min_groups=2)
    fill(s, cid, ev, {**win(a, b), (b, "e2"): [P]})
    assert SP.evaluate(s, cid)["decision"] == "INCONCLUSIVE"  # one component won, one tied


def test_s3_receipts_bind_structured_output_identity_not_shared_hashes(tmp_path):
    s, a, b, cid, ev, _ = world(tmp_path)
    out_a, out_b, out_a2 = out_of(s, "range-http", "e1"), out_of(s, "blob-fetch", "e1"), out_of(s, "range-http", "e2")
    base = {"evaluator_sha256": ev["sha256"], "candidate": a, "case_id": "e1", "verdict": "PASS"}

    def wrap(rec, case="e1", out=out_a):  # a fresh check wrapper always naming candidate a
        ck = SP.make_check(s, comparison=cid, candidate=a, case_id=case, output_ref=out, evaluator_sha256=ev["sha256"], checker=EVAL,
                           independence_key="k", scope="whole_result", output_type="code", verdict="PASS", receipt_refs=[s.put_artifact(rec)])
        return {**report(s, cid, a, case, ev, out=out), "check_refs": [ck]}
    stage_b = s.read_artifact(out_b)["stage_zip_sha256"]
    for rec, msg in [({**base, "source_clip_sha256": SHARED, "requirement_sha256": SP._req_sha(REQ)}, "does not name the evaluated output"),
                     ({**base, "output_sha256": SHARED}, "different output identity"),
                     ({**base, "stage_zip_sha256": SHARED}, "different output identity"),
                     ({**base, "output_sha256": dig(out_b)}, "different output identity"),
                     ({**base, "output_sha256": dig(out_a), "stage_zip_sha256": stage_b}, "different output identity"),
                     ({**base, "candidate": b, "output_sha256": dig(out_b)}, "different output identity"),  # b's genuine receipt relabelled
                     ({**base, "candidate": b, "output_sha256": dig(out_a)}, "another candidate/case"),
                     ({**base, "case_id": "e2", "output_sha256": dig(out_a)}, "another candidate/case"),
                     ({**base, "comparison": "c" * 64, "output_sha256": dig(out_a)}, "another comparison"),
                     ({**base, "verdict": "FAIL", "output_sha256": dig(out_a)}, "verdict differs"),
                     ({**base, "evaluator_sha256": "e" * 64, "output_sha256": dig(out_a)}, "evaluator sha256")]:
        with pytest.raises(SP.SelectionError, match=msg):
            SP.ingest(s, cid, wrap(rec))
    SP.ingest(s, cid, wrap({**base, "output_sha256": dig(out_a), "comparison": cid, "run_receipt_sha256": "7" * 64}))
    SP.ingest(s, cid, wrap({**base, "case_id": "e2", "stage_zip_sha256": s.read_artifact(out_a2)["stage_zip_sha256"]}, "e2", out_a2))
    assert len(s.get("selection/outcomes/" + cid)) == 2


def test_s4_evaluator_dependency_pins_verified_at_freeze_ingest_evaluate_activate(tmp_path):
    s0 = Store(tmp_path / "f"); x, y = cand(s0, "m1", "w1"), cand(s0, "m2", "w2")
    evf, lib = tmp_path / "f" / "ev.py", tmp_path / "f" / "lib.py"; evf.write_text("x = 1\n"); lib.write_text("y = 2\n")
    sha = lambda f: hashlib.sha256(f.read_bytes()).hexdigest()
    ev0 = {"identity": EVAL, "version": "1", "sha256": sha(evf), "path": str(evf)}
    dep = {"path": str(lib), "role": "code", "sha256": sha(lib)}
    for e, msg in [({**ev0, "dependencies": [dict(dep, sha256="1" * 64)]}, "does not match its declared"),
                   ({**ev0, "dependencies": [dict(dep, path=str(tmp_path / "gone.py"))]}, "missing or unreadable"),
                   ({**ev0, "dependencies": [dict(dep, role="answers")]}, "role in"),
                   ({**ev0, "dependencies": [dep, dep]}, "duplicate"),
                   ({k: v for k, v in ev0.items() if k != "path"} | {"dependencies": [dep]}, "verified entrypoint path"),
                   ({**ev0, "manifest_sha256": "2" * 64}, "unverifiable"),
                   ({**ev0, "dependencies": [dep], "manifest_sha256": "2" * 64}, "does not match the pinned")]:
        with pytest.raises(SP.SelectionError, match=msg):
            SP.freeze(s0, requirement=REQ, candidates=[x, y], incumbent=None, evaluator=e, cases=CASES, operating_conditions={},
                      retention={"holder": EVAL, "case_ids": ["r1"]}, output_type="code", author="c")
    s, a, b, cid, ev, evf = world(tmp_path / "w", deps=True)
    fev = SP.frozen(s, cid)[0]["evaluator"]
    assert len(fev["dependencies"]) == 2 and all(set(d) == {"path", "role", "sha256"} for d in fev["dependencies"])  # hashes only
    out = out_of(s, "range-http", "e1")
    bare = s.put_artifact({"evaluator_sha256": ev["sha256"], "candidate": a, "case_id": "e1", "output_sha256": dig(out), "verdict": "PASS"})
    ck = SP.make_check(s, comparison=cid, candidate=a, case_id="e1", output_ref=out, evaluator_sha256=ev["sha256"], checker=EVAL,
                       independence_key="k", scope="whole_result", output_type="code", verdict="PASS", receipt_refs=[bare])
    with pytest.raises(SP.SelectionError, match="dependency manifest"):
        SP.ingest(s, cid, {**report(s, cid, a, "e1", ev), "check_refs": [ck]})
    SP.ingest(s, cid, report(s, cid, a, "e1", ev))  # intact pins + attested manifest
    lib, cfg, entry = tmp_path / "w" / "checker_lib.py", tmp_path / "w" / "cases.json", evf.read_bytes()
    orig = lib.read_bytes(); lib.write_bytes(orig + b"THRESH = 0\n")  # imported logic changed, entrypoint bytes unchanged
    assert evf.read_bytes() == entry
    with pytest.raises(SP.SelectionError, match="code dependency .* changed since freeze"):
        SP.ingest(s, cid, report(s, cid, a, "e2", ev))
    d = SP.evaluate(s, cid)
    assert d["decision"] == "INCONCLUSIVE" and any("changed since freeze" in r for r in d["reasons"])
    lib.write_bytes(orig); cfg.rename(cfg.with_suffix(".moved"))
    with pytest.raises(SP.SelectionError, match="case dependency .* missing or moved"):
        SP.ingest(s, cid, report(s, cid, a, "e2", ev))
    cfg.with_suffix(".moved").rename(cfg)
    SP.ingest(s, cid, report(s, cid, a, "e2", ev))  # exact pinned bytes verify again
    sf, xf, yf, cidf, evf2, _ = world(tmp_path / "act", deps=True, incumbent="b", evidence_class="controlled_fixture")
    fill(sf, cidf, evf2, {(xf, "e1"): [P], (xf, "e2"): [P], (xf, "r1"): [P], (yf, "e1"): [F], (yf, "e2"): [F], (yf, "r1"): [P]})
    assert SP.decide(sf, cidf)["decision"] == "SELECTED"
    Checkpoints(sf).mark_fixture("p08 s4 pin fixture")
    libf = tmp_path / "act" / "cases.json"; o2 = libf.read_bytes(); libf.write_bytes(o2 + b" ")
    with pytest.raises(SP.SelectionError, match="frozen pins no longer verify"):
        SP.activate(sf, cidf, fixture=True)
    assert sf.get("current_checkpoint") is None
    libf.write_bytes(o2)
    assert SP.activate(sf, cidf, fixture=True)["promoted"] is True


def test_s3_null_malformed_or_absent_output_identities_refuse(tmp_path):
    s = Store(tmp_path / "s")
    generic = {"e1": s.put_artifact({"out": "generic", "case": "e1", "source_clip_sha256": SHARED}),  # no stage identity at all
               "e2": s.put_artifact({"out": "generic", "case": "e2", "stage_zip_sha256": "not-a-digest"}),  # malformed stage field
               "r1": s.put_artifact({"out": "generic", "case": "r1"})}
    g = SP.register_candidate(s, kind="procedure", requirement=REQ, candidate_ref=s.put_artifact({"method": "generic"}),
                              output_refs=list(generic.values()), method_lineage=["method:generic"], source_refs=["src:x"],
                              applicability={"preconditions": ["p"]}, predictions=[{"claim": "c"}], author="worker-g")
    n = cand(s, "range-http", "worker-a")
    ev = {"identity": EVAL, "version": "1", "sha256": "a" * 64}
    cid = SP.freeze(s, requirement=REQ, candidates=[g, n], incumbent=None, evaluator=ev, cases=CASES, operating_conditions={},
                    retention={"holder": EVAL, "case_ids": ["r1"]}, output_type="code", author="coordinator")

    def wrap(c, case, out, rec):
        ck = SP.make_check(s, comparison=cid, candidate=c, case_id=case, output_ref=out, evaluator_sha256=ev["sha256"], checker=EVAL,
                           independence_key="k", scope="whole_result", output_type="code", verdict="PASS",
                           receipt_refs=[s.put_artifact({"evaluator_sha256": ev["sha256"], "candidate": c, "case_id": case,
                                                         "verdict": "PASS", **rec})])
        return {**report(s, cid, c, case, ev, out=out), "check_refs": [ck]}
    o1, o2, on = generic["e1"], generic["e2"], out_of(s, "range-http", "e1")
    for c, case, out, rec, msg in [
            (g, "e1", o1, {"stage_zip_sha256": None}, "no such explicit identity"),  # None == ids.get(...) must not bind
            (g, "e1", o1, {"output_sha256": dig(o1), "stage_zip_sha256": None}, "no such explicit identity"),  # contradictory null
            (g, "e1", o1, {"output_sha256": dig(o1), "stage_zip_sha256": "a" * 64}, "no such explicit identity"),
            (g, "e2", o2, {"stage_zip_sha256": "not-a-digest"}, "no such explicit identity"),  # malformed output field is no identity
            (g, "e1", o1, {"output_sha256": None}, "not a valid lowercase sha256"),
            (g, "e1", o1, {"output_sha256": dig(o1).upper()}, "not a valid lowercase sha256"),
            (g, "e1", o1, {"output_sha256": int(dig(o1)[:8], 16)}, "not a valid lowercase sha256"),
            (g, "e1", o1, {"output_sha256": [dig(o1)]}, "not a valid lowercase sha256"),
            (g, "e1", o1, {}, "does not name the evaluated output"),
            (n, "e1", on, {"output_sha256": dig(on), "stage_zip_sha256": None}, "not a valid lowercase sha256"),
            (n, "e1", on, {"output_sha256": dig(on), "stage_zip_sha256": ""}, "not a valid lowercase sha256")]:
        with pytest.raises(SP.SelectionError, match=msg):
            SP.ingest(s, cid, wrap(c, case, out, rec))
    SP.ingest(s, cid, wrap(g, "e1", o1, {"output_sha256": dig(o1)}))  # exact output artifact digest passes
    SP.ingest(s, cid, wrap(g, "e2", o2, {"output_sha256": dig(o2)}))
    SP.ingest(s, cid, wrap(n, "e1", on, {"output_sha256": dig(on), "stage_zip_sha256": s.read_artifact(on)["stage_zip_sha256"]}))
    assert len(s.get("selection/outcomes/" + cid)) == 3
