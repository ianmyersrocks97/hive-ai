"""P08: read-only grounded outcome collection + readiness. Every store here is a tmp fixture; nothing touches the canonical Store, a model or a native app."""
import hashlib
import json
from pathlib import Path

import pytest

from hive import executable_skills as ES
from hive import outcome_learning as OL
from hive import skill_specialist as SS
from hive.storage import Store


def snap(root):
    """Names, sizes, mtimes and content hashes of EVERYTHING under the store root (so a created -wal/-shm/dir or a rewritten byte is visible)."""
    root = Path(root)
    return {p.relative_to(root).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest()) if p.is_file() else "dir" for p in sorted(root.rglob("*"))}


def sha(b): return hashlib.sha256(b).hexdigest()


class W:
    """Writes canonical-shaped records into a tmp Store (the writer side is the production Store class; only the observer under test is read-only)."""
    def __init__(self, root):
        self.root = Path(root)
        self.s = Store(self.root)
    def close(self): self.s.close()
    def lease(self, rid, op_key, i, o, secs, state="SETTLED"):
        rec = {"rid": rid, "state": state, "category": "local_inference", "in": 2000, "out": 500, "timeout_s": 240, "fixture": False, "op_key": op_key, "outcome": "ok"}
        if state == "SETTLED": rec["settled_usage"] = {"in": i, "out": o, "active_s": secs}
        self.s.set("resources/lease/" + rid, rec); self.s.set("resources/ops/" + op_key, rid)

    def job(self, jid, kind="verified", group="g1", after=(), pre="aa" * 32, skill="sk-1", usage=((100, 40, 1.5),), log_text="ok\r\n", tamper_log=False, evidence=True, revision="rev1", repo="C:/r/site", fname="a.py", argv0="pytest", prep_extra=None):
        s = self.s
        contract = {"objective": "fix the resolver " + " ".join(after), "repository": {"path": repo, "revision": revision}, "source_group": group, "after_jobs": list(after),
                    "checks": [{"name": "unit", "argv": [argv0]}]}
        cref = s.put_artifact(contract)
        log = self.root / "logs" / f"{jid}.log"
        log.parent.mkdir(exist_ok=True)
        log.write_bytes(log_text.encode().replace(b"\n", b"\r\n") if "\r" not in log_text else log_text.encode())
        want = sha(log_text.replace("\r\n", "\n").encode())
        steps = {"prepare": {"state": "DONE", "op_key": f"{jid}:prepare:1", "receipt": dict({"files": {fname: pre}}, **(prep_extra or {}))},
                 "apply#1": {"state": "DONE", "op_key": f"{jid}:apply#1:1", "planned": {"pre": {fname: pre}, "post": {fname: "bb" * 32}}, "receipt": {"files": {fname: {"pre": pre, "post": "bb" * 32}}, "rejected": False}}}
        for n, (i, o, secs) in enumerate(usage, 1):
            op = f"{jid}:propose#{n}:1"
            self.lease(f"rl-{jid}-{n}", op, i, o, secs)
            steps[f"propose#{n}"] = {"state": "DONE", "op_key": op, "receipt": {"lease": f"rl-{jid}-{n}", "finish": "stop"}}
        passed = kind == "verified"
        steps["check#1"] = {"state": "DONE", "op_key": f"{jid}:check#1:1", "receipt": {"passed": passed, "checks": [{"name": "unit", "status": "PASS" if passed else "CHECK_FAILED", "log": str(log), "log_sha256": ("0" * 64) if tamper_log else want, "duration_s": 2.0}],
                                                                                         **({} if passed else {"diagnostic": {"kind": "CHECK_FAILED", "summary": "unit failed"}})}}
        ep = {"job_id": jid, "outcome": "VERIFIED", "objective": contract["objective"], "repository": "C:/r/site", "allowed_files": ["a.py"], "checks": [{"name": "unit", "status": "PASS"}], "source_group": group,
              "provenance": {"workflow": "source_workflow", "model": "openai/gpt-oss-20b (local)"}}
        tot = {"calls": len(usage), "in": sum(u[0] for u in usage), "out": sum(u[1] for u in usage), "active_s": round(sum(u[2] for u in usage), 6)}
        j = {"job_id": jid, "kind": "source", "state": "DELIVERED" if passed else "FAILED", "outcome": "VERIFIED" if passed else "FAILED", "contract_ref": cref, "artifact_refs": {}, "steps": steps,
             "skills": {"invoked": skill, "retrieval": {"ids": [skill], "state": "ok"}}, "source_group": group, "objective": contract["objective"], "usage": tot, "episode": ep if passed else {**ep, "outcome": "FAILED", "failure_class": "CHECK_FAILED"}}
        if kind == "blocked":
            j.update(state="BLOCKED", outcome="BLOCKED", blocker={"kind": "resource", "reason": "timeout"}); del steps["check#1"]
        if kind == "awaiting":
            j.update(state="AWAITING_CHECK", outcome="PROVISIONAL")
        if passed:
            steps["behavior"] = {"state": "DONE", "op_key": f"{jid}:behavior:1", "receipt": {"passed": True, "assertions": []}}
            steps["deliver"] = {"state": "DONE", "op_key": f"{jid}:deliver:1", "receipt": {}}
            if evidence: j["artifact_refs"]["evidence_ref"] = s.put_artifact({"job_id": jid, "kind": "delivery_evidence"})
            s.set("source/episode/" + jid, ep)
        s.set(ES.SRC_JOB + jid, j)
        return j

    def inv(self, i, jid, state="AWAITING_CHECK", group="g1"):
        self.s.set(ES.K_INV + i, {"inv_id": i, "skill_id": "sk-1", "version": 1, "state": state, "job_id": jid, "source_group": group, "prereq_ok": True, "data_kind": "real",
                                  "features": {"prior_score": 0.7, "kw_overlap": 0.4, "ext_match": 1.0, "repo_match": 1.0, "n_files": 1, "n_checks": 1}, "stats": {"verified": 1, "failed": 0}})


@pytest.fixture
def w(tmp_path):
    x = W(tmp_path / "store")
    yield x
    x.close()


@pytest.fixture
def closed(w):
    """A cleanly closed store with one verified, one failed, one blocked and one awaiting job + the two invocation rows that still say AWAITING_CHECK."""
    w.job("sj-000000000001", "verified", usage=((100, 40, 1.5), (80, 30, 1.0)))
    w.job("sj-000000000002", "failed", pre="cc" * 32, usage=((90, 20, 2.0),))
    w.job("sj-000000000003", "blocked", group="g2", pre="dd" * 32, usage=())
    w.inv("i1", "sj-000000000001"); w.inv("i2", "sj-000000000002")
    w.close()
    return w.root


# ---------------------------------------------------------------- read-only
def test_collect_and_readiness_leave_the_filesystem_and_store_unchanged(closed, monkeypatch):
    before = snap(closed)
    assert not any(n.endswith(("-wal", "-shm")) for n in before)
    monkeypatch.setattr(Store, "__init__", lambda *a, **k: (_ for _ in ()).throw(AssertionError("a writable Store was opened")))
    monkeypatch.setattr(Store, "put_artifact", lambda *a, **k: (_ for _ in ()).throw(AssertionError("an artifact was written")))
    ids = ["sj-000000000001", "sj-000000000002", "sj-000000000003"]
    a, b = OL.collect(closed, ids), OL.collect(closed, ids)
    snapshot = OL.readiness_snapshot(closed)
    assert snap(closed) == before  # no file created/changed/touched (no WAL, no schema, no artifact, no mtime)
    assert a == b and a["document_sha256"] == b["document_sha256"]  # deterministic for unchanged evidence
    assert a["schema"] == "hive-grounded-outcomes-v1" and a["read_only"]["writes"] == 0 and snapshot["read_only"]["store_initialized"] is False


def test_missing_store_is_refused_not_created(tmp_path):
    with pytest.raises(FileNotFoundError):
        OL.collect(tmp_path / "nope", ["sj-000000000001"])
    with pytest.raises(FileNotFoundError):
        OL.readiness_snapshot(tmp_path / "nope")
    assert not (tmp_path / "nope").exists()


def test_readonly_store_cannot_write(closed):
    s = ES.ReadOnlyStore(closed)
    try:
        with pytest.raises(Exception):
            s.db.execute("INSERT INTO kv(key,value) VALUES ('x','1')")
        assert not hasattr(s, "put_artifact") and not hasattr(s, "set")
    finally:
        s.close()


def test_readonly_dataset_is_the_same_label_definition_as_the_trainer(closed):
    ro = SS.export_dataset(closed, readonly=True)
    rw = SS.export_dataset(closed)  # the original path (it persists episode artifacts)
    assert ro["version"] == rw["version"] and [(e["id"], e["label"]) for e in ro["examples"]] == [(e["id"], e["label"]) for e in rw["examples"]] == [("i1", 1), ("i2", 0)]
    assert SS.status(closed, readonly=True)["readiness"] == SS.status(closed)["readiness"]


# ---------------------------------------------------------------- grounding
def test_labels_come_from_canonical_receipts_not_invocation_rows_and_infra_is_not_a_negative(closed):
    doc = OL.collect(closed, ["sj-000000000001", "sj-000000000002", "sj-000000000003"])
    by = {r["task_id"]: r for r in doc["records"]}
    assert by["sj-000000000001"]["outcome"]["class"] == "verified" and by["sj-000000000001"]["outcome"]["skill_applicability_label"] == 1
    assert by["sj-000000000002"]["outcome"]["class"] == "failed_with_grounded_cause" and by["sj-000000000002"]["outcome"]["skill_applicability_label"] == 0
    blocked = by["sj-000000000003"]["outcome"]
    assert blocked["class"] == "infrastructure_failure" and blocked["skill_applicability_label"] is None and "never a skill-applicability negative" in blocked["label_note"]
    assert doc["coverage"]["skill_applicability_labels"] == {"positive": 1, "negative": 1, "unknown": 1}
    snap_ = OL.readiness_snapshot(closed)
    assert snap_["counts"]["positives"] == 1 and snap_["counts"]["negatives"] == 1  # both invocation rows say AWAITING_CHECK; the source receipts resolve them


def test_annotations_never_certify_a_label_and_need_provenance(closed):
    ann = {"sj-000000000003": {"label": 0, "outcome": "FAILED", "task_family": "claimed", "provenance": {"source": "reviewer-note"}},
           "sj-000000000001": {"task_family": "no provenance"}, "sj-9": {"task_family": "x", "provenance": {"source": "a"}}}
    doc = OL.collect(closed, ["sj-000000000001", "sj-000000000003"], ann)
    r = {x["task_id"]: x for x in doc["records"]}["sj-000000000003"]
    assert r["outcome"]["skill_applicability_label"] is None and r["outcome"]["class"] == "infrastructure_failure"
    assert r["declared_annotation"] == {"origin": "caller_annotation", "certifies_label": False, "provenance": {"source": "reviewer-note"}, "task_family": "claimed"}
    reasons = {(x["task_id"], x.get("field")): x["reason"] for x in doc["annotation_rejections"]}
    assert "cannot certify" in reasons[("sj-000000000003", "label")] and "cannot certify" in reasons[("sj-000000000003", "outcome")]
    assert "provenance" in reasons[("sj-000000000001", None)] and "not a collected task" in reasons[("sj-9", None)]


def test_tampered_or_missing_outcome_evidence_removes_the_label(w):
    w.job("sj-0000000000aa", "verified", revision="r-aa"); w.job("sj-0000000000bb", "verified", evidence=False, revision="r-bb"); w.job("sj-0000000000cc", "verified", tamper_log=True, revision="r-cc")
    w.close()
    j = Store(w.root); cref = j.get(ES.SRC_JOB + "sj-0000000000aa")["contract_ref"]; evid = j.get(ES.SRC_JOB + "sj-0000000000cc")["artifact_refs"]["evidence_ref"]; j.close()
    (w.root / cref).write_bytes((w.root / cref).read_bytes() + b" ")  # contract no longer matches its digest
    (w.root / evid).unlink()  # delivery evidence gone
    doc = OL.collect(w.root, ["sj-0000000000aa", "sj-0000000000bb", "sj-0000000000cc"])
    by = {r["task_id"]: r for r in doc["records"]}
    a = by["sj-0000000000aa"]
    assert a["outcome"]["class"] == "evidence_unverified" and a["outcome"]["skill_applicability_label"] is None
    assert {(x["role"], x["status"]) for x in a["refs"]} >= {("contract", "tampered")}
    assert by["sj-0000000000cc"]["outcome"]["class"] == "evidence_unverified" and ("job:evidence_ref", "missing") in {(x["role"], x["status"]) for x in by["sj-0000000000cc"]["refs"]}
    b = by["sj-0000000000bb"]  # never had delivery evidence: the Store cannot vouch for it either
    assert b["outcome"]["class"] != "verified" and b["outcome"]["skill_applicability_label"] is None
    assert doc["coverage"]["refs_failed_or_missing"] >= 3


def test_check_log_hash_is_verified_independently_with_crlf_normalisation(w):
    w.job("sj-0000000000dd", "verified"); w.job("sj-0000000000ee", "verified", tamper_log=True)
    w.close()
    doc = OL.collect(w.root, ["sj-0000000000dd", "sj-0000000000ee"])
    logs = {r["task_id"]: [x for x in r["refs"] if x["role"].startswith("check_log")][0] for r in doc["records"]}
    assert logs["sj-0000000000dd"]["status"] == "ok" and logs["sj-0000000000dd"]["hash_basis"] == "crlf_to_lf"
    assert logs["sj-0000000000ee"]["status"] == "tampered"
    ee = {r["task_id"]: r for r in doc["records"]}["sj-0000000000ee"]
    assert ee["outcome"]["class"] == "verified"  # a supporting log is flagged but does not by itself void the grounded verdict


def test_protected_paths_are_never_opened(w):
    w.close()
    sink = []
    ctx = OL._Ctx.__new__(OL._Ctx)
    assert OL._Ctx.file(ctx, "D:/x/evaluation-reservation.json", "0" * 64, "r", True, sink) == "not_opened_protected_path"
    assert OL._Ctx.file(ctx, "D:/x/holdout/answers.json", None, "r", True, sink) == "not_opened_protected_path"


# ---------------------------------------------------------------- attempts, usage, unknowns
def test_every_attempt_failed_rejected_and_superseded_is_kept_with_exact_effort(w):
    j = w.job("sj-0000000000f1", "failed", usage=((100, 40, 1.0), (110, 50, 2.0), (120, 60, 3.0)))
    j["steps"]["apply#1"]["receipt"] = {"rejected": True, "diagnostic": {"kind": "EDIT_REJECTED"}}
    w.lease("rl-old", "sj-0000000000f1:propose#9:1", 300, 70, 4.0)
    j["superseded_steps"] = [{"name": "propose#9", "at": "t", "reason": "steer", "step": {"state": "DONE", "op_key": "sj-0000000000f1:propose#9:1", "receipt": {"lease": "rl-old", "finish": "stop"}}}]
    w.s.set(ES.SRC_JOB + "sj-0000000000f1", j); w.close()
    r = OL.collect(w.root, ["sj-0000000000f1"])["records"][0]
    assert [a["attempt"] for a in r["attempts"]] == [1, 2, 3, 9]
    a1 = r["attempts"][0]
    assert a1["rejected"] is True and any(s["kind"] == "apply" and s["outcome"] == "rejected" for s in a1["steps"])
    assert r["attempts"][3]["superseded_steps"] == 1 and r["attempts"][3]["steps"][0]["superseded"] is True
    e = r["total_effort"]
    assert (e["calls"]["value"], e["in"]["value"], e["out"]["value"], e["active_s"]["value"]) == (4, 630, 220, 10.0) and e["complete"] is True  # superseded call counted, none dropped
    assert r["outcome"]["class"] == "failed_with_grounded_cause" and r["unchosen_alternatives"]["outcome"] == "UNKNOWN"


def test_unknown_usage_stays_null_and_native_is_never_double_counted(w):
    w.job("sj-0000000000a1", "verified", usage=())
    j = w.s.get(ES.SRC_JOB + "sj-0000000000a1")
    j["steps"]["propose#1"] = {"state": "DONE", "op_key": "sj-0000000000a1:propose#1:1", "receipt": {"finish": "stop"}}  # ran natively: no gateway lease exists
    w.s.set(ES.SRC_JOB + "sj-0000000000a1", j)
    for iid, st in (("inv-1", "RESULT_RECORDED"), ("inv-2", "SUPERSEDED")):
        w.s.set("harness/inv/" + iid, {"invocation_id": iid, "task_id": "sj-0000000000a1", "operation_id": "sj-0000000000a1/r1/propose#1", "state": st, "route": "t3-claude", "host_request": {"provider": "claudeAgent"}})
    w.close()
    obs = {"kind": "usage_observation", "observation": {"observation_id": "inv-1:t3", "invocation_id": "inv-1", "mode": "per_request", "added_to_gateway": False, "fields": {"input_total": None, "output_total": None}, "issues": ["usage_missing"]}}
    (w.root / "usage-ledger.jsonl").write_text(json.dumps(obs) + "\n" + json.dumps(obs) + "\n", encoding="utf-8")  # an identical observation repeated
    r = OL.collect(w.root, ["sj-0000000000a1"])
    rec = r["records"][0]
    e = rec["total_effort"]
    assert e["model_attempts"] == 2 and e["unknown_attempts"] == 2 and e["complete"] is False  # the step is counted via its native invocation; the superseded retry stays separate
    assert all(e[f]["value"] is None for f in ("calls", "in", "out", "active_s"))  # unknown is null, never 0
    assert r["coverage"]["dedup"]["usage_observations"] == 1
    assert {n["invocation_id"]: n["superseded"] for n in rec["native_invocations"]} == {"inv-1": False, "inv-2": True}
    assert rec["actual_runtime"]["route"]["value"] == "t3-claude" and rec["actual_runtime"]["model"]["value"] == "openai/gpt-oss-20b (local)"
    assert rec["versions"]["checker_names"]["value"] == ["unit"] and rec["task_family"]["value"]  # derived family keeps its source label
    gw = w.root / "usage-ledger.jsonl"
    gw.write_text(json.dumps({"kind": "usage_observation", "observation": {**obs["observation"], "observation_id": "inv-1:gw", "added_to_gateway": True}}) + "\n", encoding="utf-8")
    e2 = OL.collect(w.root, ["sj-0000000000a1"])["records"][0]["total_effort"]
    assert e2["included_in_gateway"] == 1  # gateway-counted native usage is not added a second time


def test_unsettled_lease_is_not_a_measurement(w):
    w.job("sj-0000000000a2", "verified", usage=((10, 5, 1.0),))
    w.lease("rl-sj-0000000000a2-1", "sj-0000000000a2:propose#1:1", 0, 0, 0, state="UNKNOWN")
    w.close()
    e = OL.collect(w.root, ["sj-0000000000a2"])["records"][0]["total_effort"]
    assert e["in"]["value"] is None and e["unknown_attempts"] == 1 and e["complete"] is False


# ---------------------------------------------------------------- lineage / leakage
def test_related_copies_and_ancestry_share_one_group_and_callers_cannot_separate_them(w):
    w.job("sj-0000000000b1", group="alpha", pre="11" * 32)
    w.job("sj-0000000000b2", group="beta", pre="11" * 32)            # same immutable input hash, different declared group: a copy
    w.job("sj-0000000000b3", group="gamma", pre="22" * 32, after=("sj-0000000000b2",))  # declared ancestry
    w.job("sj-0000000000b4", group="delta", pre="33" * 32)           # unrelated
    w.close()
    ids = ["sj-0000000000b1", "sj-0000000000b2", "sj-0000000000b3", "sj-0000000000b4"]
    doc = OL.collect(w.root, ids, {"sj-0000000000b1": {"split_group": "totally-separate", "provenance": {"source": "caller"}}})
    g = {r["task_id"]: r["source_lineage"] for r in doc["records"]}
    assert len({g[i]["split_group"] for i in ids[:3]}) == 1 and g["sj-0000000000b4"]["split_group"] == "delta"
    assert all(g[i]["conflict"] for i in ids[:3]) and g[ids[0]]["split_group"].startswith("conflict-")  # conflicting declarations fail closed, nothing is silently separated
    assert doc["conflicts"] and set(doc["conflicts"][0]["members"]) == set(ids[:3]) and {"alpha", "beta", "gamma", "totally-separate"} == set(doc["conflicts"][0]["declared_groups"])
    assignment = {ids[0]: "train", ids[1]: "eval", ids[2]: "train", ids[3]: "eval"}
    chk = OL.check_split_leakage(doc, assignment)
    assert chk["ok"] is False and chk["leaks"][0]["splits"] == ["eval", "train"] and chk["conflicts"]
    clean = OL.check_split_leakage(doc, {i: ("train" if i != ids[3] else "eval") for i in ids})
    assert [x["split_group"] for x in clean["leaks"]] == [] and clean["conflicts"]  # still not ok: conflicting lineage is never certified clean
    assert OL.check_split_leakage(doc, {ids[0]: "train"})["unassigned"]


def test_transitive_ancestry_links_through_an_uncollected_job(w):
    w.job("sj-0000000000c1", group="x", pre="44" * 32, after=("sj-00000000ffff",)); w.job("sj-0000000000c2", group="x", pre="55" * 32, after=("sj-00000000ffff",))
    w.job("sj-0000000000c3", group="y", pre="66" * 32, after=("sj-0000000000c2",))
    w.close()
    doc = OL.collect(w.root, ["sj-0000000000c1", "sj-0000000000c2", "sj-0000000000c3"])
    assert len({r["source_lineage"]["split_group"] for r in doc["records"]}) == 1  # c1~c2 via the shared uncollected ancestor, c3 via c2
    doc2 = OL.collect(w.root, ["sj-0000000000c1", "sj-0000000000c2"])
    assert doc2["split_groups"] == {"x": ["sj-0000000000c1", "sj-0000000000c2"]} and not doc2["conflicts"]
    assert list(doc["split_groups"])[0].startswith("conflict-")  # y and x are linked by ancestry but declared apart


# ---------------------------------------------------------------- fixtures vs real, thresholds
def test_fixture_data_is_labelled_and_never_counts_as_real(w):
    w.job("sj-0000000000d1", "verified", group="fx1"); w.job("sj-0000000000d2", "failed", group="fx2", pre="77" * 32)
    w.inv("f1", "sj-0000000000d1", group="fx1"); w.inv("f2", "sj-0000000000d2", group="fx2")
    for k in ("f1", "f2"):
        r = w.s.get(ES.K_INV + k); r.pop("data_kind"); w.s.set(ES.K_INV + k, r)
    w.s.set(ES.FIXTURE_MARKER, {"fixture": True, "label": "unit", "note": None, "retroactive": False})
    w.close()
    doc = OL.collect(w.root, ["sj-0000000000d1", "sj-0000000000d2"])
    assert {r["evidence_class"] for r in doc["records"]} == {"controlled_fixture"} and doc["coverage"]["evidence_classes"] == {"controlled_fixture": 2}
    rd = OL.readiness_snapshot(w.root)
    assert rd["counts"]["real"] == 0 and rd["state"] == "COLLECTING_DATA" and rd["ready"] is False and any("non-bootstrap" in g or "more" in g for g in rd["gaps"])


def test_stub_jobs_are_not_real(w):
    w.job("sj-0000000000d3", "verified"); w.s.set(ES.K_JOBKIND + "sj-0000000000d3", "stub"); w.close()
    assert OL.collect(w.root, ["sj-0000000000d3"])["records"][0]["evidence_class"] == "stub"


def test_thresholds_are_unchanged_and_two_labels_stay_collecting_data(closed):
    rd = OL.readiness_snapshot(closed)
    assert rd["thresholds"] == {"min_total": 12, "min_pos": 4, "min_neg": 4, "min_groups": 3, "min_real": 6} == {k: SS.CONFIG[k] for k in rd["thresholds"]}
    assert rd["state"] == "COLLECTING_DATA" and rd["ready"] is False and rd["checkpoint"]["ref"] is None
    assert (rd["counts"]["n"], rd["counts"]["positives"], rd["counts"]["negatives"], rd["counts"]["groups"], rd["counts"]["real"]) == (2, 1, 1, 1, 2)
    assert rd["gaps"] and rd["desired_work"] and rd["dataset_version"] == SS.export_dataset(closed)["version"]
    assert rd["lineage_check"]["count"] == 1


# ---------------------------------------------------------------- work orders
def make_wo(w, tmp_path, tid, goal="audit", inputs=None, rejected=0, obs=None, pkt=None, obs_ref=True, pkt_ref=True, embedded=True, manifest=True, registry=None, tools=None, caps=("site.audit",), content=b"report"):
    """A canonical-shaped work order. Defaults are what the real accepted record carries: an immutable {artifact, ok, facts} observation naming the accepted output, a packet binding task/attempt/output,
    the accepted file inside the step's output_manifest. Keyword overrides break exactly one binding."""
    out = tmp_path / "out" / tid / "step-1" / f"attempt-{rejected + 1}"
    out.mkdir(parents=True)
    f = out / "audit.md"
    f.write_bytes(content)
    o = {"artifact": str(f), "discrepancy": "", "facts": {"k": 1}, "ok": True, **(obs or {})}
    p = {"compiled": {"task_id": tid}, "gate": {"task_id": tid}, "packet": {"attempt": rejected + 1, "artifact": str(f)}}
    for k, v in (pkt or {}).items(): (p["compiled"] if k == "task_id" else p["packet"])[k] = v
    acc = {"state": "ACCEPTED", "reserved_s": 120, "artifact": str(f), "operation_id": f"{tid}/r1/step-1"}
    if embedded: acc["observation"] = o
    if obs_ref: acc["observation_ref"] = w.s.put_artifact(o)
    if pkt_ref: acc["packet_ref"] = w.s.put_artifact(p)
    d = w.s.put_artifact({"input_manifest": inputs or {"index.html": "ab" * 32}, "order": {"goal": "g", "composition": {"backend": "openai/gpt-oss-20b"}, "steps": [{"capability": c} for c in caps]}, "registry": registry or {"capabilities": {}, "pins": {}}})
    step = {"capability": caps[0], "accepted": str(f), "operation_id": f"{tid}/r1/step-1", "attempts": [{"state": "REJECTED", "reserved_s": 120} for _ in range(rejected)] + [acc]}
    if manifest: step["output_manifest"] = {"audit.md": sha(b"report")}
    j = {"job_id": tid, "kind": "work_order", "state": "VERIFIED", "definition_ref": d, "steps": [step], "goal": goal, "composition": {"family": "fam-1"}, "usage": {}}
    if tools: j["tools"] = tools
    w.s.set("workorder/job/" + tid, j)
    return j, f


def test_work_order_outputs_are_hash_checked_and_usage_rows_dedup(w, tmp_path):
    j, out = make_wo(w, tmp_path, "wo-1", rejected=1)
    w.s.set("workorder/job/wo-2", {"job_id": "wo-2", "kind": "work_order", "state": "BLOCKED", "definition_ref": j["definition_ref"], "steps": [], "blocker": {"kind": "resource"}, "composition": {}})
    w.close()
    row = lambda att, model: {"task_id": "wo-1", "step": 0, "attempt": att, "model": model, "model_calls": 1 if model != "local-tool" else 0, "fresh_input_tokens": 10, "output_tokens": 4, "active_s": 0.5, "observation_ref": f"artifacts/{att:064x}.json", "seq": att}
    lines = [row(1, "local-tool"), row(2, "openai/gpt-oss-20b"), dict(row(2, "openai/gpt-oss-20b"), seq=7, prev_sha256="x")]  # the last repeats attempt 2's identical evidence
    (w.root / "workorder-usage.jsonl").write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")
    doc = OL.collect(w.root, ["wo-1", "wo-2"])
    r, b = doc["records"]
    assert r["outcome"]["class"] == "verified_work_order" and r["outcome"]["skill_applicability_label"] is None and b["outcome"]["class"] == "blocked"
    assert r["outcome"]["acceptance_proof"]["accepted_attempts"] == 1 and r["outcome"]["acceptance_proof"]["verified"] == 1
    assert [a["steps"][0]["state"] for a in r["attempts"]] == ["REJECTED", "ACCEPTED"] and r["total_effort"]["in"]["value"] == 20 and r["total_effort"]["calls"]["value"] == 1
    assert doc["coverage"]["dedup"]["usage_rows"] == 1 and r["actual_runtime"]["model"]["value"] == ["local-tool", "openai/gpt-oss-20b"]
    assert r["actual_runtime"]["declared_backend"]["source"].endswith("declared, not observed)") and r["source_lineage"]["input_fingerprints"] == ["in:index.html:" + "ab" * 32]
    assert r["task_family"]["value"] == "fam-1" and b["task_family"]["value"] is None and b["task_family"]["unknown_reason"]
    roles = {x["role"]: x for x in r["refs"]}
    assert roles["step1:observation_ref"]["outcome_bearing"] is True and roles["step1:packet_ref"]["outcome_bearing"] is True  # the accepted observation is outcome-bearing now
    out.write_bytes(b"tampered")
    r2 = OL.collect(w.root, ["wo-1"])["records"][0]
    assert r2["outcome"]["class"] == "evidence_unverified" and any(x["status"] == "tampered" and x["role"].startswith("step1:output") for x in r2["refs"])


def test_accepted_work_order_needs_an_immutable_ok_observation_bound_to_this_attempt(w, tmp_path):
    other = tmp_path / "elsewhere" / "audit.md"
    cases = {"wo-ok": {},
             "wo-notok": {"obs": {"ok": False}},                                                    # observation did not accept the output
             "wo-foreign": {"obs": {"artifact": str(other)}},                                      # an observation about another output/job
             "wo-pkt-task": {"pkt": {"task_id": "wo-someone-else"}}, "wo-pkt-att": {"pkt": {"attempt": 7}}, "wo-pkt-art": {"pkt": {"artifact": str(other)}},
             "wo-noobsref": {"obs_ref": False}, "wo-nopktref": {"pkt_ref": False}, "wo-nomanifest": {"manifest": False}}
    for tid, kw in cases.items(): make_wo(w, tmp_path, tid, **kw)
    jt, _ = make_wo(w, tmp_path, "wo-embedded", embedded=False)  # embedded copy is optional; the immutable artifact is what counts
    jd, _ = make_wo(w, tmp_path, "wo-diverge")
    jd["steps"][0]["attempts"][0]["observation"] = {"artifact": jd["steps"][0]["accepted"], "discrepancy": "", "facts": {"k": 2}, "ok": True}  # record disagrees with the immutable artifact
    w.s.set("workorder/job/wo-diverge", jd)
    jm, _ = make_wo(w, tmp_path, "wo-tampered"); jx, _ = make_wo(w, tmp_path, "wo-missing")
    jo, _ = make_wo(w, tmp_path, "wo-nooutput")
    jo["steps"][0]["output_manifest"] = {"other.md": "00" * 32}
    w.s.set("workorder/job/wo-nooutput", jo)
    w.close()
    st = Store(w.root)
    ref = lambda t: st.get("workorder/job/" + t)["steps"][0]["attempts"][-1]["observation_ref"]
    refs_ = {t: ref(t) for t in ("wo-tampered", "wo-missing")}; st.close()
    (w.root / refs_["wo-tampered"]).write_bytes((w.root / refs_["wo-tampered"]).read_bytes() + b" ")  # no longer matches its digest
    (w.root / refs_["wo-missing"]).unlink()
    ids = [*cases, "wo-embedded", "wo-diverge", "wo-tampered", "wo-missing", "wo-nooutput"]
    by = {r["task_id"]: r for r in OL.collect(w.root, ids)["records"]}
    cls = {t: by[t]["outcome"]["class"] for t in ids}
    assert cls["wo-ok"] == "verified_work_order" and cls["wo-embedded"] == "verified_work_order"
    for t in ("wo-notok", "wo-foreign", "wo-pkt-task", "wo-pkt-att", "wo-pkt-art", "wo-diverge", "wo-tampered", "wo-missing", "wo-nooutput"): assert cls[t] == "evidence_unverified", (t, by[t]["outcome"]["basis"])
    for t in ("wo-noobsref", "wo-nopktref", "wo-nomanifest"): assert cls[t] == "unresolved" and "incomplete" in by[t]["outcome"]["basis"], (t, by[t]["outcome"]["basis"])  # historical-incomplete, not a failure
    assert all(by[t]["outcome"]["skill_applicability_label"] is None for t in ids)  # a missing/tampered proof never becomes a negative label
    assert {(x["role"], x["status"]) for x in by["wo-tampered"]["refs"]} >= {("step1:observation_ref", "tampered")} and ("step1:observation_ref", "missing") in {(x["role"], x["status"]) for x in by["wo-missing"]["refs"]}
    assert by["wo-ok"]["outcome"]["acceptance_proof"]["proofs"][0]["verified"] is True and by["wo-noobsref"]["outcome"]["acceptance_proof"]["verified"] == 0


def test_tool_versions_report_pinned_hashes_and_checker_identity_or_null_with_reason(w, tmp_path):
    proj = w.s.put_artifact({"descriptors": {"site.audit": {"descriptor_sha256": "d1" * 32, "semantics_sha256": "e1" * 32, "source": "builtin", "source_pins": {"hive/site_tools.py": "f1" * 32}, "verify": None}}, "snapshot_revision": "snap1"})
    make_wo(w, tmp_path, "wo-pinned", tools={"projection_ref": proj, "snapshot_revision": "snap1"})
    reg = {"capabilities": {"eng.studio": {"actions": {"go": ["py.exe", "tool.py", "execute"]}, "verify": ["py.exe", "tool.py", "observe"]}}, "pins": {"py.exe": "a1" * 32, "tool.py": "b1" * 32}}
    make_wo(w, tmp_path, "wo-registry", registry=reg, caps=("eng.studio",))
    make_wo(w, tmp_path, "wo-bare")  # an older record: no projection, empty registry pins
    w.close()
    by = {r["task_id"]: r for r in OL.collect(w.root, ["wo-pinned", "wo-registry", "wo-bare"])["records"]}
    t = by["wo-pinned"]["versions"]["tool"]["value"]
    assert t["pinned"]["site.audit"] == {"descriptor_sha256": "d1" * 32, "semantics_sha256": "e1" * 32, "source": "builtin", "source_pins": {"hive/site_tools.py": "f1" * 32}} and t["snapshot_revision"] == "snap1"
    assert by["wo-pinned"]["versions"]["checker"]["value"] is None and by["wo-pinned"]["versions"]["checker"]["unknown_reason"]  # no verifier exposed: null with reason, not invented
    r = by["wo-registry"]["versions"]
    assert r["tool"]["value"]["pinned"]["eng.studio"]["registry_pins"] == {"py.exe": "a1" * 32, "tool.py": "b1" * 32}
    assert r["checker"]["value"]["eng.studio"] == {"verify": ["py.exe", "tool.py", "observe"], "pinned": {"py.exe": "a1" * 32, "tool.py": "b1" * 32}, "source": "definition registry"}
    bare = by["wo-bare"]["versions"]
    assert bare["tool"]["value"] is None and "predates tool projection" in bare["tool"]["unknown_reason"] and bare["tool_capabilities"]["value"] == ["site.audit"]  # names kept, but flagged as not a version


def test_task_evidence_class_is_unknown_unless_a_backed_restriction_narrows_it(w, tmp_path):
    w.job("sj-0000000000e1", "verified", group="e1"); make_wo(w, tmp_path, "wo-e2")
    ok = w.s.put_artifact({"task_id": "wo-e2", "task_evidence_class": "synthetic"})
    decl = tmp_path / "decl.json"; decl.write_text(json.dumps({"task_ids": ["sj-0000000000e1"], "task_evidence_class": "controlled"}), encoding="utf-8")
    w.close()
    ids = ["sj-0000000000e1", "wo-e2"]
    base = {r["task_id"]: r for r in OL.collect(w.root, ids)["records"]}
    for t in ids:  # the execution store says real; that does NOT make the task natural
        assert base[t]["execution_data_kind"]["value"] == "real" and base[t]["task_evidence_class"]["value"] is None and base[t]["task_evidence_class"]["unknown_reason"]
        assert base[t]["evidence_class"] == "unknown_task_class"
    cov = OL.collect(w.root, ids)["coverage"]
    assert cov["task_evidence_classes"] == {"unknown": 2} and cov["execution_data_kinds"] == {"real": 2} and cov["evidence_classes"] == {"unknown_task_class": 2}
    p = lambda **k: dict({"source": "reviewer"}, **k)
    bad = {"wo-e2": {"task_evidence_class": "natural", "provenance": p(ref=ok)}, "sj-0000000000e1": {"task_evidence_class": "synthetic", "provenance": p()}}
    d1 = OL.collect(w.root, ids, bad)
    assert {r["task_id"]: r["task_evidence_class"]["value"] for r in d1["records"]} == {"sj-0000000000e1": None, "wo-e2": None}  # cannot upgrade to natural; an unbacked claim is not a declaration
    why = {(x["task_id"], x.get("field")): x["reason"] for x in d1["annotation_rejections"]}
    assert "cannot certify" in why[("wo-e2", "task_evidence_class")] and "unbacked" in why[("sj-0000000000e1", "task_evidence_class")]
    foreign = OL.collect(w.root, ids, {"sj-0000000000e1": {"task_evidence_class": "synthetic", "provenance": p(ref=ok)}})  # the verified declaration names another task
    assert any("does not name this task" in x["reason"] for x in foreign["annotation_rejections"])
    good = OL.collect(w.root, ids, {"wo-e2": {"task_evidence_class": "synthetic", "provenance": p(ref=ok)}, "sj-0000000000e1": {"task_evidence_class": "controlled", "provenance": p(path=str(decl), sha256=sha(decl.read_bytes()))}})
    g = {r["task_id"]: r for r in good["records"]}
    assert g["wo-e2"]["task_evidence_class"]["value"] == "synthetic" and g["wo-e2"]["evidence_class"] == "synthetic" and g["wo-e2"]["task_evidence_class"]["restricts_only"] is True
    assert g["sj-0000000000e1"]["evidence_class"] == "controlled" and g["sj-0000000000e1"]["task_evidence_class"]["declaration"]["sha256"] == sha(decl.read_bytes())
    assert g["sj-0000000000e1"]["outcome"] == base["sj-0000000000e1"]["outcome"] and g["wo-e2"]["outcome"] == base["wo-e2"]["outcome"] and not good["annotation_rejections"]  # restriction never touches a label/outcome
    decl.write_text(decl.read_text(encoding="utf-8") + " ", encoding="utf-8")  # declaration edited after hashing
    stale = OL.collect(w.root, ids, {"sj-0000000000e1": {"task_evidence_class": "controlled", "provenance": p(path=str(decl), sha256=sha(b"x"))}})
    assert {r["task_id"]: r for r in stale["records"]}["sj-0000000000e1"]["task_evidence_class"]["value"] is None and any("not hash-backed" in x["reason"] for x in stale["annotation_rejections"])


# ---------------------------------------------------------------- independent-review regressions (B1/B2/B3)
def test_b1_same_input_bytes_share_a_group_across_repos_names_and_source_vs_workorder(w, tmp_path):
    X, Y = "9a" * 32, "9b" * 32
    w.job("sj-0000000000f2", group=None, pre=X, repo="C:/r/site", fname="a.py")
    w.job("sj-0000000000f3", group=None, pre=X, repo="D:/elsewhere/copy", fname="renamed/b.txt")  # same bytes: another repository, path and filename
    w.job("sj-0000000000f5", group=None, pre=Y, repo="C:/r/site", fname="a.py")                   # same repo/path, DIFFERENT bytes: unrelated
    make_wo(w, tmp_path, "wo-f4", inputs={"copy.csv": X})                                         # the bytes arrive through a work order's input_manifest
    w.job("sj-0000000000f6", group=None, pre="9c" * 32)                                           # parameter variants: different bytes, one known common ancestor
    make_wo(w, tmp_path, "wo-f7", goal="variant of sj-0000000a1b2c", inputs={"p.csv": "9d" * 32})
    w.s.set(ES.SRC_JOB + "sj-0000000000f6", dict(w.s.get(ES.SRC_JOB + "sj-0000000000f6"), objective="variant of sj-0000000a1b2c"))
    w.close()
    doc = OL.collect(w.root, ["sj-0000000000f2", "sj-0000000000f3", "sj-0000000000f5", "wo-f4", "sj-0000000000f6", "wo-f7"])
    g = {r["task_id"]: r["source_lineage"] for r in doc["records"]}
    assert g["sj-0000000000f2"]["split_group"] == g["sj-0000000000f3"]["split_group"] == g["wo-f4"]["split_group"]
    assert g["sj-0000000000f5"]["split_group"] != g["sj-0000000000f2"]["split_group"]
    assert g["sj-0000000000f6"]["split_group"] == g["wo-f7"]["split_group"] != g["sj-0000000000f2"]["split_group"]  # the known-ancestor link is kept
    assert X in g["sj-0000000000f3"]["input_content_hashes"] and X in g["wo-f4"]["input_content_hashes"]
    assert g["sj-0000000000f2"]["input_fingerprints"] != g["sj-0000000000f3"]["input_fingerprints"]  # path provenance stays visible, but it no longer separates copies
    leak = OL.check_split_leakage(doc, {"sj-0000000000f2": "train", "sj-0000000000f3": "eval", "wo-f4": "train", "sj-0000000000f5": "eval", "sj-0000000000f6": "train", "wo-f7": "train"})
    assert leak["ok"] is False and leak["leaks"][0]["tasks"]["eval"] == ["sj-0000000000f3"]


def test_b2_missing_required_refs_are_explicit_and_never_produce_a_label_or_verified_order(w, tmp_path):
    j, _ = make_wo(w, tmp_path, "wo-nodef"); j["definition_ref"] = None; w.s.set("workorder/job/wo-nodef", j)
    make_wo(w, tmp_path, "wo-okdef")
    w.job("sj-0000000000g1", "failed", pre="a1" * 32)                                  # control: with its contract a grounded failure is label 0
    w.job("sj-0000000000g2", "failed", pre="a2" * 32); w.job("sj-0000000000g3", "verified", pre="a3" * 32); w.job("sj-0000000000g4", "failed", pre="a4" * 32)
    for t in ("sj-0000000000g2", "sj-0000000000g3"):
        r = w.s.get(ES.SRC_JOB + t); r["contract_ref"] = None; w.s.set(ES.SRC_JOB + t, r)
    r = w.s.get(ES.SRC_JOB + "sj-0000000000g4"); r["contract_ref"] = w.s.put_artifact(["not", "an", "object"]); w.s.set(ES.SRC_JOB + "sj-0000000000g4", r)
    w.close()
    ids = ["wo-nodef", "wo-okdef", "sj-0000000000g1", "sj-0000000000g2", "sj-0000000000g3", "sj-0000000000g4"]
    doc = OL.collect(w.root, ids)
    by = {r["task_id"]: r for r in doc["records"]}
    assert by["wo-okdef"]["outcome"]["class"] == "verified_work_order"
    nd = by["wo-nodef"]
    assert nd["outcome"]["class"] == "unresolved" and nd["outcome"]["skill_applicability_label"] is None and "definition" in nd["outcome"]["basis"]
    assert {"role": "definition", "ref": None, "status": "absent", "outcome_bearing": True} in nd["refs"] and nd["requirement"]["identity"]["value"] is None
    assert by["sj-0000000000g1"]["outcome"]["class"] == "failed_with_grounded_cause" and by["sj-0000000000g1"]["outcome"]["skill_applicability_label"] == 0
    for t in ("sj-0000000000g2", "sj-0000000000g3"):  # failed AND verified without a contract: nothing may be labelled, in particular no grounded_failure / 0
        o = by[t]["outcome"]
        assert o["class"] == "unresolved" and o["skill_applicability_label"] is None and "contract" in o["basis"] and {"role": "contract", "ref": None, "status": "absent", "outcome_bearing": True} in by[t]["refs"]
        assert by[t]["requirement"]["identity"]["value"] is None
    g4 = by["sj-0000000000g4"]["outcome"]
    assert g4["class"] == "evidence_unverified" and g4["skill_applicability_label"] is None  # a contract that is not an object is not requirement evidence either
    assert doc["coverage"]["skill_applicability_labels"]["negative"] == 1 and doc["coverage"]["refs_failed_or_missing"] >= 3


def test_b3_source_versions_are_pins_or_null_with_reason_and_names_are_separate(w, tmp_path):
    w.job("sj-0000000000h1", pre="b1" * 32, argv0="pytest")                                                              # absolute/unpinned executable
    w.job("sj-0000000000h2", pre="b2" * 32, argv0="{work}/gradlew.bat", prep_extra={"revision": "r" * 40, "tree": "t" * 40, "baseline_sha256": "c1" * 32})
    w.job("sj-0000000000h3", pre="b3" * 32, argv0="{work}/gradlew.bat")                                                  # in-tree but no pinned revision recorded
    w.close()
    st = Store(w.root); cref = st.get(ES.SRC_JOB + "sj-0000000000h1")["contract_ref"]; c = st.get(ES.SRC_JOB + "sj-0000000000h1"); st.close()
    by = {r["task_id"]: r["versions"] for r in OL.collect(w.root, ["sj-0000000000h1", "sj-0000000000h2", "sj-0000000000h3"])["records"]}
    h1 = by["sj-0000000000h1"]
    assert h1["tool"]["value"] is None and "no executable/code/descriptor pin" in h1["tool"]["unknown_reason"] and "pytest" in h1["tool"]["unknown_reason"]
    assert h1["tool_names"]["value"] == ["pytest"] and "not a version" in h1["tool_names"]["source"] and h1["checker_names"]["value"] == ["unit"]  # names live only in names fields
    ck = h1["checker"]["value"]
    assert ck["contract_sha256"] == Path(cref).stem and len(ck["checks_sha256"]) == 64 and ck["behavior_sha256"] is None and "unit" not in json.dumps(h1["checker"])
    assert by["sj-0000000000h2"]["tool"]["value"] == {"in_tree_tools": ["{work}/gradlew.bat"], "pinned_by": {"revision": "r" * 40, "tree": "t" * 40, "baseline_sha256": "c1" * 32}, "unpinned_executables": []}
    assert by["sj-0000000000h3"]["tool"]["value"] is None  # an in-tree wrapper with no recorded revision/tree pin is not a version
    assert h1["checker"]["value"]["checks_sha256"] != by["sj-0000000000h2"]["checker"]["value"]["checks_sha256"]  # the check definition (argv) is part of the identity
    (w.root / cref).write_bytes((w.root / cref).read_bytes() + b" ")                                                      # contract no longer verifies
    t = {r["task_id"]: r["versions"] for r in OL.collect(w.root, ["sj-0000000000h1"])["records"]}["sj-0000000000h1"]
    assert t["checker"]["value"] is None and "did not verify" in t["checker"]["unknown_reason"] and t["tool"]["value"] is None


# ---------------------------------------------------------------- shared label prerequisite (trainer export == outcome reader)
def test_missing_or_tampered_contract_can_never_train_a_label_in_trainer_reader_or_readiness(w):
    """Sol's reproduced divergence: an absent-contract FAILED source with an AWAITING_CHECK invocation was `unresolved` in collect but a grounded negative-0 in the trainer export. The contract
    prerequisite now lives in the shared grounding functions, so the trainer (readonly AND default path), the reader and readiness all refuse the same four defects, for failures and successes."""
    w.job("sj-0000000000k1", "failed", group="gk1", pre="d1" * 32, revision="r-k1"); w.job("sj-0000000000k2", "verified", group="gk2", pre="d2" * 32, revision="r-k2")
    w.inv("ok-neg", "sj-0000000000k1", group="gk1"); w.inv("ok-pos", "sj-0000000000k2", group="gk2")
    variants = {}
    for kind in ("failed", "verified"):
        for defect in ("absent", "tampered", "deleted", "nonobject"):
            tid = f"sj-{'f' if kind == 'failed' else 'v'}{defect[:3].encode().hex()}{'0' * 8}"[:15]
            w.job(tid, kind, group="g-" + tid, pre=sha(tid.encode()), revision="r-" + tid)
            rows = {"awaiting-" + tid: "AWAITING_CHECK", ("failed-" if kind == "failed" else "verified-") + tid: "FAILED" if kind == "failed" else "VERIFIED"}
            for iid, st in rows.items():
                w.inv(iid, tid, state=st, group="g-" + tid)
                if st == "FAILED": r = w.s.get(ES.K_INV + iid); r["failure_class"] = "CHECK_FAILED"; w.s.set(ES.K_INV + iid, r)
            j = w.s.get(ES.SRC_JOB + tid)
            if defect == "absent": j["contract_ref"] = None; w.s.set(ES.SRC_JOB + tid, j)
            elif defect == "nonobject": j["contract_ref"] = w.s.put_artifact(["not", "an", "object"]); w.s.set(ES.SRC_JOB + tid, j)
            variants[tid] = (kind, defect, j["contract_ref"], list(rows))
    w.close()
    for tid, (kind, defect, cref, _) in variants.items():
        if defect == "tampered": (w.root / cref).write_bytes((w.root / cref).read_bytes() + b" ")
        elif defect == "deleted": (w.root / cref).unlink()
    inv_ids = {i for *_, rows in variants.values() for i in rows}
    before = snap(w.root)
    ro = SS.export_dataset(w.root, readonly=True)
    doc = OL.collect(w.root, ["sj-0000000000k1", "sj-0000000000k2", *variants])
    rd = OL.readiness_snapshot(w.root)
    assert snap(w.root) == before  # read-only end to end
    assert [(e["id"], e["label"]) for e in ro["examples"]] == [("ok-neg", 0), ("ok-pos", 1)]  # the two controls keep their labels; no defective job trained anything
    assert {x["id"] for x in ro["excluded"]} == inv_ids and not ({e["id"] for e in ro["examples"]} & inv_ids)
    by = {r["task_id"]: r["outcome"] for r in doc["records"]}
    assert by["sj-0000000000k1"]["skill_applicability_label"] == 0 and by["sj-0000000000k2"]["skill_applicability_label"] == 1
    for tid, (kind, defect, *_) in variants.items():  # reader and trainer agree on every defect: no label either way
        o = by[tid]
        assert o["skill_applicability_label"] is None, (tid, o)
        assert o["class"] == ("unresolved" if defect == "absent" else "evidence_unverified"), (tid, o["class"])
    assert (rd["counts"]["n"], rd["counts"]["positives"], rd["counts"]["negatives"]) == (2, 1, 1) and rd["state"] == "COLLECTING_DATA" and rd["ready"] is False and rd["checkpoint"]["ref"] is None
    rw = SS.export_dataset(w.root)  # the actual default (mutating) trainer path applies the same prerequisite
    assert [(e["id"], e["label"]) for e in rw["examples"]] == [(e["id"], e["label"]) for e in ro["examples"]] and rw["version"] == ro["version"]
    assert {(x["id"], x["why"]) for x in rw["excluded"]} == {(x["id"], x["why"]) for x in ro["excluded"]}
    for tid in variants:  # direct shared-function checks, both modes
        for ro_mode in (True, False):
            assert ES.grounded_episode(w.root, tid, readonly=ro_mode)["ok"] is False and ES.grounded_failure(w.root, tid, readonly=ro_mode)["ok"] is False
    assert ES.grounded_failure(w.root, "sj-0000000000k1", readonly=True)["ok"] and ES.grounded_episode(w.root, "sj-0000000000k2", readonly=True)["ok"]  # controls still ground
    assert SS.CONFIG["min_total"] == 12 and SS.CONFIG["min_groups"] == 3 and SS.CONFIG["min_real"] == 6


# ---------------------------------------------------------------- task total effort: composition model calls (actual-data blocker, P06 shape)
P06_CALLS = [("check:0:1", "complete", 740, 63, 0.641), ("check:0:2", "complete", 745, 166, 1.297), ("check:1:1", "complete", 532, 208, 1.516), ("choose:0:1:0:research:aa", "complete", 4154, 1015, 6.375),
             ("choose:0:1:0:research:bb", "invalid_response", 4154, 1024, 6.25), ("choose:0:2:0:research:cc", "complete", 5045, 980, 6.078), ("choose:1:1:0:research:dd", "complete", 4361, 927, 5.781)]


def make_p06(w, tid, calls=P06_CALLS, step_active=1.719, residual=0.251, source_reads=5, logs=True, report=True, tmp_path=None, **kw):
    """Shaped like canonical wo-8bfecdca50f240f3: tool-step rows with 0 model calls, composition.calls keyed choose:/check: with a settled lease each (one invalid_response that still consumed tokens), the
    same lease reachable through resources/ops, job.usage and composition.usage as UPPER aggregates, plus the task's model/model_calls.jsonl and usage-ledger.jsonl."""
    j, f = make_wo(w, tmp_path, tid, **kw)
    comp = {"calls": {}, "usage": {"model_calls": len(calls), "source_reads": source_reads, "tokens": sum(c[2] + c[3] for c in calls), "tool_actions": 1}}
    for n, (key, state, i, o, secs) in enumerate(calls):
        rid = f"rl-{tid[-6:]}{n:02d}"
        w.lease(rid, f"{tid}:composition:{key}:0", i, o, secs)
        comp["calls"][key] = {"state": state, "lease": rid, "generation": 0, "usage": {"prompt_tokens": i, "completion_tokens": o}}
    j["composition"] = comp
    j["usage"] = {"model_calls": len(calls), "input_tokens": sum(c[2] for c in calls), "output_tokens": sum(c[3] for c in calls), "cached_tokens": 0,
                  "active_s": round(sum(c[4] for c in calls) + step_active + residual, 6)} if report else {}
    w.s.set("workorder/job/" + tid, j)
    if logs:
        d = w.root / "output" / "workorders" / tid / "model"
        d.mkdir(parents=True)
        (d / "model_calls.jsonl").write_text("\n".join(json.dumps({"status": "ok", "usage": {"prompt_tokens": c[2], "completion_tokens": c[3]}}) for c in calls), encoding="utf-8")
        (d / "usage-ledger.jsonl").write_text("\n".join(json.dumps({"kind": "reservation", "reservation_id": str(n)}) + "\n" + json.dumps({"measured": True, "fresh_input_tokens": c[2], "output_tokens": c[3]}) for n, c in enumerate(calls)), encoding="utf-8")
    return j


def step_rows(w, tid_active):
    rows = [{"task_id": t, "step": 0, "attempt": 1, "model": "local-tool", "model_calls": 0, "fresh_input_tokens": 0, "output_tokens": 0, "active_s": a, "observation_ref": "artifacts/" + sha(t.encode()) + ".json", "seq": n}
            for n, (t, a) in enumerate(tid_active.items())]
    (w.root / "workorder-usage.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")


def effort(root, tid): return OL.collect(root, [tid])["records"][0]["total_effort"]


def test_task_total_includes_every_composition_model_call_once_and_never_claims_complete_zero(w, tmp_path):
    make_p06(w, "wo-p06-aaaa01", tmp_path=tmp_path); step_rows(w, {"wo-p06-aaaa01": 1.719}); w.close()
    doc = OL.collect(w.root, ["wo-p06-aaaa01"])
    e = doc["records"][0]["total_effort"]
    tin, tout, tact = sum(c[2] for c in P06_CALLS), sum(c[3] for c in P06_CALLS), round(sum(c[4] for c in P06_CALLS) + 1.719, 3)
    assert (e["calls"]["value"], e["in"]["value"], e["out"]["value"], e["active_s"]["value"]) == (7, tin, tout, tact) == (7, 19731, 4383, 29.657)  # the invalid_response call (4154 in / 1024 out) counts
    assert e["components"]["composition_gateway_calls"] == 7 and e["components"]["composition"]["dedup_same_lease"] == 7 and not e["components"]["composition"]["conflicts"]  # calls.lease == ops->lease: one call each
    assert {c["call_state"] for c in e["components"]["composition_calls"]} == {"complete", "invalid_response"} and doc["coverage"]["composition_gateway_calls_measured"] == 7
    assert e["components"]["composition"]["corroboration"]["model_calls"]["status"] == "match" and e["components"]["composition"]["corroboration"]["ledger"]["status"] == "match"
    assert e["upper_aggregates"]["job_usage"]["model_calls"] == 7 and e["upper_aggregates"]["composition_usage"]["source_reads"] == 5  # aggregates retained beside components, not added
    assert {f: e["reconciliation"][f]["status"] for f in ("calls", "in", "out")} == {"calls": "match", "in": "match", "out": "match"}
    assert e["reconciliation"]["active_s"]["status"] == "grounded_below_reported" and abs(e["reconciliation"]["active_s"]["unattributed"] - 0.251) < 1e-6
    assert e["complete"] is False and {m["field"] for m in e["missing_coverage"]} == {"active_s", "source_reads"}  # un-itemised elapsed time is explicit, never complete
    assert e["in"]["value"] != 2 * tin and e["calls"]["value"] != 14  # aggregate not added to children


def test_task_total_is_complete_only_when_components_reproduce_the_reported_aggregate(w, tmp_path):
    make_p06(w, "wo-p06-bbbb02", residual=0.0, source_reads=0, tmp_path=tmp_path); step_rows(w, {"wo-p06-bbbb02": 1.719}); w.close()
    e = effort(w.root, "wo-p06-bbbb02")
    assert e["complete"] is True and not e["missing_coverage"] and e["reconciliation"]["active_s"]["status"] == "match" and e["calls"]["value"] == 7


def test_missing_or_inconsistent_composition_data_makes_the_total_incomplete_never_zero(w, tmp_path):
    two = P06_CALLS[:2]
    make_p06(w, "wo-p06-cccc03", calls=two, residual=0.0, source_reads=0, tmp_path=tmp_path)                      # baseline: a complete two-call total
    make_p06(w, "wo-p06-dddd04", calls=two, residual=0.0, source_reads=0, tmp_path=tmp_path)                      # one call's lease is missing from the Store (interrupted)
    make_p06(w, "wo-p06-eeee05", calls=two, residual=0.0, source_reads=0, tmp_path=tmp_path)                      # lease reserved but never settled: a reservation is not a measurement
    make_p06(w, "wo-p06-ffff06", calls=two, residual=0.0, source_reads=0, tmp_path=tmp_path)                      # the job's own aggregate undercounts
    make_p06(w, "wo-p06-gggg07", calls=two, residual=0.0, source_reads=0, tmp_path=tmp_path)                      # an extra composition op the call list never mentions (prior generation)
    make_p06(w, "wo-p06-hhhh08", calls=two, residual=0.0, source_reads=0, tmp_path=tmp_path)                      # an independent request log disagrees with the leases
    make_p06(w, "wo-p06-iiii09", calls=two, residual=0.0, source_reads=0, report=False, tmp_path=tmp_path)       # no aggregate to reconcile against
    make_p06(w, "wo-p06-jjjj10", calls=two, residual=0.0, source_reads=0, tmp_path=tmp_path)                      # call record disagrees with its own lease
    ids = [f"wo-p06-{x}" for x in ("cccc03", "dddd04", "eeee05", "ffff06", "gggg07", "hhhh08", "iiii09", "jjjj10")]
    step_rows(w, {t: 1.719 for t in ids})
    lease = lambda t, n: f"rl-{t[-6:]}{n:02d}"
    w.s.db.execute("DELETE FROM kv WHERE key=?", ("resources/lease/" + lease(ids[1], 0),)); w.s.db.commit()  # the lease behind the first call is gone
    w.lease(lease(ids[2], 1), f"{ids[2]}:composition:{two[1][0]}:0", 0, 0, 0, state="RESERVED")
    j = w.s.get("workorder/job/" + ids[3]); j["usage"]["model_calls"] = 1; w.s.set("workorder/job/" + ids[3], j)
    w.lease("rl-orphan", f"{ids[4]}:composition:choose:9:9:0", 11, 5, 1.0)
    (w.root / "output" / "workorders" / ids[5] / "model" / "model_calls.jsonl").write_text(json.dumps({"status": "ok", "usage": {"prompt_tokens": 1, "completion_tokens": 1}}), encoding="utf-8")
    j = w.s.get("workorder/job/" + ids[7]); next(iter(j["composition"]["calls"].values()))["usage"]["prompt_tokens"] += 1; w.s.set("workorder/job/" + ids[7], j)
    w.close()
    ef = {t: effort(w.root, t) for t in ids}
    assert ef[ids[0]]["complete"] is True and ef[ids[0]]["calls"]["value"] == 2 and ef[ids[0]]["in"]["value"] == 740 + 745
    for t in ids[1:]: assert ef[t]["complete"] is False, t
    assert ef[ids[1]]["in"]["unknown_attempts"] == 1 and ef[ids[1]]["in"]["value"] == 745 and ef[ids[1]]["calls"]["value"] == 1  # lower bound only; the missing call is visible, not zero
    assert ef[ids[2]]["in"]["unknown_attempts"] == 1 and any("not settled" in c["reason"] for c in ef[ids[2]]["components"]["composition_calls"] if c["status"] == "unknown")
    assert ef[ids[3]]["reconciliation"]["calls"]["status"] == "grounded_above_reported" and ef[ids[3]]["calls"]["value"] == 2
    assert ef[ids[4]]["calls"]["value"] == 3 and any(m["reason"] == "composition_op_not_in_calls" for m in ef[ids[4]]["missing_coverage"])  # kept, flagged, not dropped
    assert ef[ids[5]]["components"]["composition"]["corroboration"]["model_calls"]["status"] == "mismatch"
    assert ef[ids[6]]["missing_coverage"][0]["field"] == "all" and ef[ids[6]]["upper_aggregates"]["job_usage"] == {}
    assert any(c["kind"] == "call_usage_differs_from_lease" for c in ef[ids[7]]["components"]["composition"]["conflicts"])


def test_unobserved_native_usage_is_never_erased_by_a_matching_job_report(w, tmp_path):
    make_p06(w, "wo-p06-kkkk11", calls=P06_CALLS[:2], residual=0.0, source_reads=0, tmp_path=tmp_path); step_rows(w, {"wo-p06-kkkk11": 1.719})
    w.s.set("harness/inv/inv-n1", {"invocation_id": "inv-n1", "task_id": "wo-p06-kkkk11", "operation_id": "wo-p06-kkkk11/r1/step-1", "state": "RESULT_RECORDED", "route": "t3-claude", "host_request": {"provider": "claudeAgent"}})
    w.close()
    e = effort(w.root, "wo-p06-kkkk11")
    assert e["reconciliation"]["calls"]["status"] == "lower_bound_unknown_components" and e["complete"] is False  # job aggregate matches the gateway calls, yet native usage is unobserved
    assert e["unknown_attempts"] == 1 and e["calls"]["value"] == 2 and e["in"]["value"] == 740 + 745 and e["components"]["native_invocations"] == 1
    assert e["calls"]["unknown_attempts"] == 1 and e["in"]["unknown_attempts"] == 1  # unknown, not 0: the figures are a lower bound


def test_mixed_controlled_synthetic_and_unknown_records_serialise_with_a_stable_digest(w, tmp_path):
    """Actual shape: controlled + synthetic restrictions plus unknown others in one collection. The unknown coverage key must be a string (a None key broke sort_keys serialisation of the digest)."""
    w.job("sj-0000000000m1", group="m1", pre="e1" * 32, revision="r-m1"); make_wo(w, tmp_path, "wo-m2"); make_wo(w, tmp_path, "wo-m3", inputs={"m3.csv": "e3" * 32}); make_wo(w, tmp_path, "wo-m4", inputs={"m4.csv": "e4" * 32})
    ctl = w.s.put_artifact({"task_ids": ["wo-m2"], "task_evidence_class": "controlled"}); syn = w.s.put_artifact({"task_id": "wo-m3", "task_evidence_class": "synthetic"})
    w.close()
    ids, ann = ["sj-0000000000m1", "wo-m2", "wo-m3", "wo-m4"], {"wo-m2": {"task_evidence_class": "controlled", "provenance": {"source": "p", "ref": ctl}}, "wo-m3": {"task_evidence_class": "synthetic", "provenance": {"source": "p", "ref": syn}}}
    a, b = OL.collect(w.root, ids, ann), OL.collect(w.root, ids, ann)
    assert a["coverage"]["task_evidence_classes"] == {"controlled": 1, "synthetic": 1, "unknown": 2} and all(isinstance(k, str) for k in a["coverage"]["task_evidence_classes"])
    json.dumps(a, sort_keys=True)  # serialisable with sorted keys: no str/None key mix anywhere in the document
    assert a["document_sha256"] == b["document_sha256"] and len(a["document_sha256"]) == 64 and OL._sha({k: v for k, v in a.items() if k != "document_sha256"}) == a["document_sha256"]
    by = {r["task_id"]: r for r in a["records"]}
    assert by["wo-m4"]["task_evidence_class"]["value"] is None and by["wo-m4"]["task_evidence_class"]["unknown_reason"] and by["sj-0000000000m1"]["task_evidence_class"]["value"] is None  # per-record unknown stays null + reason
    assert by["wo-m2"]["evidence_class"] == "controlled" and by["wo-m3"]["evidence_class"] == "synthetic" and by["wo-m4"]["evidence_class"] == "unknown_task_class"
    plain = {r["task_id"]: r for r in OL.collect(w.root, ids)["records"]}  # restrictions are label/outcome-neutral
    assert all(by[t]["outcome"] == plain[t]["outcome"] for t in ids) and not a["annotation_rejections"]
