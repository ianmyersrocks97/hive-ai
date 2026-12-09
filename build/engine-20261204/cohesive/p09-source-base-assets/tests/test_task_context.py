"""P05 task_context units over a real Store and real source job records (no model, no process, no canonical Store)."""
import json
from pathlib import Path

import pytest

from hive import side_tasks as ST
from hive import source_workflow as SW
from hive import task_context as TC
from hive import task_packet as TP
from hive.storage import Store
import test_source_workflow as T


def job(tmp_path, evidence=("notes.txt",), **kw):
    store, contract, _ = T.make(tmp_path)
    repo = Path(contract["repository"]["path"])
    (repo / "notes.txt").write_text("current note\n", encoding="utf-8")
    (repo / "AGENTS.md").write_text("root rule\n", encoding="utf-8")
    jid = SW.submit(store, contract)["job_id"]
    TC.configure(store, jid, expected_context_revision=0, intent_id="c0", project_root=str(repo), touched_paths=["app.txt"], evidence_refs=list(evidence), **kw)
    return store, jid, repo


def test_event_head_counts_evidence_only_and_pagination_reads_everything(tmp_path):
    s = Store(tmp_path / "s")
    try:
        for i in range(7): s.record_evidence("sj-000000000000", "x.evidence", {"i": i})
        assert s.event_head("sj-000000000000") == max(e["seq"] for e in s.events_after("sj-000000000000"))
        assert len(list(s.iter_events("sj-000000000000", page=2))) == 7 and len(list(s.iter_events("sj-000000000000", through_seq=3, page=2))) == 3
    finally: s.close()


def test_configure_is_revision_checked_and_intent_deduplicated(tmp_path):
    store, jid, repo = job(tmp_path)
    with pytest.raises(TC.Stale): TC.configure(store, jid, expected_context_revision=0, intent_id="c-other", project_root=str(repo))
    again = TC.configure(store, jid, expected_context_revision=0, intent_id="c0", project_root=str(repo), touched_paths=["app.txt"], evidence_refs=["notes.txt"])
    assert again["duplicate"] and again["context_revision"] == 1
    with pytest.raises(ValueError, match="different payload"):
        TC.configure(store, jid, expected_context_revision=0, intent_id="c0", project_root=str(repo))
    rec = SW.get_job(store, jid)
    assert rec["context"]["revision"] == 1 and rec["requirement_revision"] == 1      # context revision is distinct from the requirement


def test_required_exact_ref_fails_closed_but_stale_optional_hint_does_not(tmp_path):
    store, jid, repo = job(tmp_path, evidence=("gone.txt",))
    s = Store(store)
    try:
        cap = TC.capture(s, s.get(SW.JOB + jid))
        assert any("required evidence gone.txt is missing" in p for p in cap["problems"])
    finally: s.close()
    (tmp_path / "b").mkdir()
    store2, jid2, repo2 = job(tmp_path / "b", evidence=(), indexed_candidates=[{"path": "old-name.txt", "sha256": "0" * 64}], query="current note")
    s = Store(store2)
    try:
        cap = TC.capture(s, s.get(SW.JOB + jid2))
        assert cap["problems"] == [] and any(e["status"] == "missing" and e["method"] == "index" for e in cap["evidence"])
        assert any(e["method"] == "lexical" and e["rel_path"] == "notes.txt" for e in cap["evidence"])
    finally: s.close()


def test_route_models_are_bound_and_unauthorized_routes_refused(tmp_path):
    store, jid, repo = job(tmp_path, authorized_routes=["t3-codex", {"route": "t3-claude", "model": "claude-opus-5-5"}])
    with pytest.raises(ValueError, match="not among"): TC.select_route(store, jid, "opencode-local", expected_context_revision=1, intent_id="r0")
    TC.select_route(store, jid, "t3-claude", expected_context_revision=1, intent_id="r1")
    rec = SW.get_job(store, jid)
    h = TC.effective_harness(rec, {"harness": {"route": "t3-codex"}})
    assert h["route"] == "t3-claude" and h["model"] == "claude-opus-5-5"
    assert TC.normalize_routes(["t3-codex"])[0]["model"] == "codex/host-selected"
    with pytest.raises(ValueError, match="pinned"): TC.normalize_routes([{"route": "opencode-local", "model": "other"}])
    assert ST.dispatch_basis(rec)["context_revision"] == 2


def test_portable_text_keeps_whitespace_and_all_amendments(tmp_path):
    store, jid, repo = job(tmp_path)
    (repo / "AGENTS.md").write_text("rule A\n\n    indented   spacing\n", encoding="utf-8")
    for i in range(5): ST.steer(store, jid, f"amendment {i} " + "y" * 1500, expected_revision=i + 1, intent_id=f"s{i}")
    out = TC.show(store, jid)
    assert "    indented   spacing" in out["text"] and all(f"amendment {i} " + "y" * 1500 in out["text"] for i in range(5))
    assert TP.portable_problems(out["portable"]) == []
    s = Store(store)
    try: inputs = ST.dispatch_inputs(s, s.get(SW.JOB + jid))
    finally: s.close()
    assert len(inputs["amendments"]) == 5 and len(inputs["amendments"][0]["note"]) > 1000   # no last-three / truncation on the P05 path


def test_merge_digest_must_bind_artifact_and_supersession_is_explicit(tmp_path):
    store, jid, repo = job(tmp_path)
    s = Store(store)
    bound = lambda br, txt: {"r": txt, "basis": {"task_id": jid, "branch_id": br, "requirement_revision": 1, "context_revision": 1}}
    try: a, b, loose, foreign = s.put_artifact(bound("x", "a")), s.put_artifact(bound("y", "b")), s.put_artifact({"r": "no basis"}), s.put_artifact(bound("z", "c"))
    finally: s.close()
    basis = {"requirement_revision": 1, "context_revision": 1}
    with pytest.raises(ValueError, match="binds no producing identity"):
        TC.merge_branch(store, jid, branch_id="x", result={"ref": loose, "sha256": loose[10:74], "basis": basis}, expected_requirement_revision=1, expected_context_revision=1, intent_id="m-loose")
    with pytest.raises(ValueError, match="bound to branch 'z'"):
        TC.merge_branch(store, jid, branch_id="x", result={"ref": foreign, "sha256": foreign[10:74]}, expected_requirement_revision=1, expected_context_revision=1, intent_id="m-foreign")
    with pytest.raises(ValueError, match="artifact's digest"):
        TC.merge_branch(store, jid, branch_id="x", result={"ref": a, "sha256": "f" * 64, "basis": basis}, expected_requirement_revision=1, expected_context_revision=1, intent_id="m0")
    TC.merge_branch(store, jid, branch_id="x", result={"ref": a, "sha256": a[10:74], "basis": basis}, expected_requirement_revision=1, expected_context_revision=1, intent_id="m1", kind="claim")
    with pytest.raises(ValueError, match="same branch id"):   # same digest but changed metadata is not a replay
        TC.merge_branch(store, jid, branch_id="x", result={"ref": a, "sha256": a[10:74], "basis": basis}, expected_requirement_revision=1, expected_context_revision=1, intent_id="m2", kind="skill")
    sup = TC.merge_branch(store, jid, branch_id="y", result={"ref": b, "sha256": b[10:74], "basis": basis}, expected_requirement_revision=1, expected_context_revision=1, intent_id="m3", kind="claim", supersedes=a)
    assert sup["kind"] == "claim" and [m["supersedes"] for m in SW.get_job(store, jid)["context"]["merges"]] == [None, a]


def test_usage_observations_keep_absent_counters_unknown():
    t3 = TC.usage_observations({"invocation_id": "i1", "route": "t3-claude", "ha_result": {"usage": {"raw": None}}})
    assert t3[0]["fields"]["input_total"] is None and t3[0]["added_to_gateway"] is False
    gw = TC.usage_observations({"invocation_id": "i2", "route": "opencode-local", "ha_result": {"usage": {"in": 100, "out": 5, "cache_read": None, "harness_native": {"in": 90, "out": 6}}}})
    assert gw[0]["fields"]["input_total"] == 100 and gw[0]["fields"]["cache_read"] is None and gw[1]["added_to_gateway"] is False


def test_compaction_refuses_stale_revision_and_keeps_history(tmp_path):
    store, jid, repo = job(tmp_path)
    cand = TC.prepare_compaction(store, jid)
    ST.steer(store, jid, "late correction", expected_revision=1, intent_id="late")
    with pytest.raises(TC.Stale, match="requirement revision moved"): TC.install_compaction(store, jid, cand["candidate_ref"], intent_id="i1")
    s = Store(store)
    try:
        assert "context.compaction_refused" in [e["event_type"] for e in s.events_after(jid)]
        before = s.event_head(jid)
    finally: s.close()
    c2 = TC.prepare_compaction(store, jid)
    TC.install_compaction(store, jid, c2["candidate_ref"], intent_id="i2")
    s = Store(store)
    try: assert len(list(s.iter_events(jid))) >= before   # nothing pruned
    finally: s.close()
    assert "late correction" in TC.show(store, jid)["text"]
