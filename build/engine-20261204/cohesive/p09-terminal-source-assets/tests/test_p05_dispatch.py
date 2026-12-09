"""P05 integrated portable-context path on a REAL source job (git repo, Store, steps, bridge, fixture accounting). T3-owned routes need
host callbacks; here the coordinator's delegate/read receipts are supplied as data. No T3, model, process, network or canonical Store."""
import json
from pathlib import Path

import pytest

from hive import harness_bridge as B
from hive import side_tasks as ST
from hive import source_workflow as SW
from hive import task_context as TC
from hive import usage_ledger as UL
from hive.storage import Store
from test_harness_controls import Job, _fence_reset  # noqa: F401  (autouse fence reset)

ROOT_RULE = "# Root rules\n\nKeep  line2   exactly.\n  (two-space indent preserved)\n"
TOOLS_RULE_1 = "# tools rules\nReport every byte digest.\n"
TOOLS_RULE_2 = "# tools rules (changed)\nReport every byte digest AND the archive size.\n"


def w(path, text): path.write_bytes(text.encode("utf-8"))   # exact bytes (no CRLF translation): instruction text must arrive verbatim


def receipts(digest, provider, model, text, thread):
    return {"delegate": {"task_id": "t-" + thread, "child_thread_id": thread, "provider": provider, "model": model},
            "read": {"child_thread_id": thread, "final_json": {"request_digest": digest, "files": {"app.txt": text}, "summary": "done"}, "turn": 1, "event_cursor": 4,
                     "usage": {"input": 120, "output": 30} if provider == "codex" else None, "usage_semantics": "t3_thread"}, "control": []}


def pending_one(store):
    (p,) = B.pending_requests(store)
    return p


def setup(tmp_path, monkeypatch):
    J = Job(tmp_path, monkeypatch, route="t3-codex")
    repo = Path(J.contract["repository"]["path"])                   # the CURRENT worktree (dirty files here are not the pinned baseline)
    w(repo / "AGENTS.md", ROOT_RULE)
    (repo / "tools").mkdir(); w(repo / "tools" / "verify.py", "pass\n")
    w(repo / "notes.txt", "evidence v1: archive digest abc\n")
    TC.configure(J.store, J.jid, expected_context_revision=0, intent_id="cfg-1", project_root=str(repo), touched_paths=["app.txt", "tools/verify.py"],
                 evidence_refs=["notes.txt"], authorized_routes=["t3-codex", {"route": "t3-claude", "model": "claude-opus-5-5"}])
    return J, repo


def test_unfinished_task_continues_across_two_t3_harnesses_with_current_context(tmp_path, monkeypatch):
    J, repo = setup(tmp_path, monkeypatch)
    # ---- 1. first harness (T3 Codex): packet-bearing brief, partial result, check stays unfinished
    j = J.run(); assert j["state"] == "BLOCKED" and j["blocker"]["kind"] == "host"
    p1 = pending_one(J.store)
    brief = p1["host_request"]["brief"]
    assert p1["host_request"]["provider"] == "codex" and p1["host_request"]["packet_sha256"] in brief
    assert ROOT_RULE in brief and "evidence v1: archive digest abc" in brief and "Rename the title to New" in brief   # verbatim policy text, not flattened
    first_op = J.job()["steps"]["propose#1"]["operation_id"]; first_inv = J.invs()[0]
    ok = B.supply_host_result(J.store, p1["invocation_id"], receipts(p1["native_request_digest"], "codex", "gpt-6.1-sol", "title = Partial\nline2\nline3\n", "th-codex"))
    assert ok["accepted"]
    j = J.run(until="packet#2")
    assert j["state"] == "PAUSED" and j["steps"]["check#1"]["receipt"]["passed"] is False

    # ---- 2. late correction, dirty rename+edit of evidence, nested instruction added
    ST.steer(J.store, J.jid, "Late correction: the title must be exactly 'title = New' (not Partial).", expected_revision=1, intent_id="late-1")
    (repo / "notes.txt").rename(repo / "notes-current.txt"); w(repo / "notes-current.txt", "evidence v2: archive digest def\n")
    w(repo / "tools" / "AGENTS.md", TOOLS_RULE_1)
    with pytest.raises(TC.Stale, match="required evidence notes.txt is missing"):   # a required exact ref never silently disappears
        TC.prepare_compaction(J.store, J.jid)
    TC.configure(J.store, J.jid, expected_context_revision=1, intent_id="cfg-2", project_root=str(repo), touched_paths=["app.txt", "tools/verify.py"],
                 evidence_refs=["notes-current.txt"])
    route = TC.select_route(J.store, J.jid, "t3-claude", expected_context_revision=2, intent_id="route-1")
    assert route["context_revision"] == 3

    # ---- 3. stale compaction refused, rebuilt candidate installed; suffix retained exactly once
    stale = TC.prepare_compaction(J.store, J.jid, summary_text="attempt 1 produced Partial; check failed")
    w(repo / "tools" / "AGENTS.md", TOOLS_RULE_2)
    with pytest.raises(TC.Stale, match="instructions changed"):
        TC.install_compaction(J.store, J.jid, stale["candidate_ref"], intent_id="cmp-stale")
    fresh = TC.prepare_compaction(J.store, J.jid, summary_text="attempt 1 produced Partial; check failed")
    inst = TC.install_compaction(J.store, J.jid, fresh["candidate_ref"], intent_id="cmp-1")
    assert inst["through_seq"] == fresh["through_seq"] and TC.install_compaction(J.store, J.jid, fresh["candidate_ref"], intent_id="cmp-1")["duplicate"]
    shown = TC.show(J.store, J.jid)
    suf = shown["portable"]["compaction"]["suffix"]
    assert len({e["seq"] for e in suf}) == len(suf) and all(e["seq"] > fresh["through_seq"] for e in suf)
    assert "Late correction" in shown["text"]                        # amendment lives outside the lossy summary

    # ---- 4. a late stale branch result cannot overwrite newer work; exact replay is a no-op; changed same id refused
    env = lambda b, r, c, text: {"kind": "branch_result", "text": text, "basis": {"task_id": J.jid, "branch_id": b, "requirement_revision": r, "context_revision": c}}
    s = Store(J.store)
    try:
        old = s.put_artifact(env("b-old", 1, 1, "stale branch from r1")); new = s.put_artifact(env("b-1", 2, 3, "current branch finding"))
        other = s.put_artifact(env("b-1", 2, 3, "a different result under the same branch id"))
    finally: s.close()
    with pytest.raises(TC.Stale, match="stale result kept as evidence"):
        TC.merge_branch(J.store, J.jid, branch_id="b-old", result={"ref": old, "sha256": old[10:74]}, expected_requirement_revision=2, expected_context_revision=3, intent_id="m-old")
    codex = ok["result_ref"]                                          # the real r1 harness result: relabelling it r2/c3 must not pass
    with pytest.raises(TC.Stale, match="relabels a result produced at r1"):
        TC.merge_branch(J.store, J.jid, branch_id="b-codex", result={"ref": codex, "sha256": codex[10:74], "basis": {"requirement_revision": 2, "context_revision": 3}},
                        expected_requirement_revision=2, expected_context_revision=3, intent_id="m-relabel")
    with pytest.raises(TC.Stale, match="produced against r1"):
        TC.merge_branch(J.store, J.jid, branch_id="b-codex", result={"ref": codex, "sha256": codex[10:74]}, expected_requirement_revision=2, expected_context_revision=3, intent_id="m-codex")
    good = {"ref": new, "sha256": new[10:74]}
    m = TC.merge_branch(J.store, J.jid, branch_id="b-1", result=good, expected_requirement_revision=2, expected_context_revision=3, intent_id="m-1")
    assert TC.merge_branch(J.store, J.jid, branch_id="b-1", result=good, expected_requirement_revision=2, expected_context_revision=3, intent_id="m-1b")["duplicate"]
    with pytest.raises(ValueError, match="same branch id is refused"):
        TC.merge_branch(J.store, J.jid, branch_id="b-1", result={"ref": other, "sha256": other[10:74]}, expected_requirement_revision=2, expected_context_revision=3, intent_id="m-1c")

    # ---- 5. second harness (T3 Claude) receives the latest objective, nested rule and current evidence
    j = J.run(); assert j["state"] == "BLOCKED" and j["blocker"]["kind"] == "host"
    p2 = pending_one(J.store)
    req2 = Store(J.store)
    try: native2 = req2.read_artifact(p2["request_ref"])["native_request"]
    finally: req2.close()
    b2 = p2["host_request"]["brief"]
    assert p2["route"] == "t3-claude" and p2["host_request"]["provider"] == "claudeAgent" and native2["model"] == "claude-opus-5-5"
    assert "Late correction" in b2 and TOOLS_RULE_2 in b2 and "evidence v2: archive digest def" in b2 and "notes-current.txt" in b2 and "attempt 1 produced Partial" in b2
    assert "Order is authority, highest first" in b2 and "applies to tools/verify.py sha256" in b2   # scope/order explained, nested rule scoped
    app = TC.show(J.store, J.jid)["portable"]["instructions"]["applicability"]
    assert not any("tools/AGENTS.md" in o for o in app["app.txt"]) and any("tools/AGENTS.md" in o for o in app["tools/verify.py"])   # sibling isolation
    lineage = b2[b2.find("## Effects"):b2.find("## Merged")]
    assert first_op in b2 and first_inv in b2, lineage                       # original lineage
    merged = b2[b2.find("## Merged branch results"):b2.find("## Route")]
    assert new in merged and m["receipt_ref"] not in merged                   # merged result ref (the receipt is only the merge event's digest-bound suffix ref)
    assert f"context.branch_merged context.merge:m-1 evidence {m['receipt_ref']}" in b2
    assert p2["operation_id"].endswith("/r2/propose#2") and p2["invocation_id"] != first_inv
    ok2 = B.supply_host_result(J.store, p2["invocation_id"], receipts(p2["native_request_digest"], "claudeAgent", "claude-opus-5-5", "title = New\nline2\nline3\n", "th-claude"))
    assert ok2["accepted"]
    j = J.run()
    assert j["state"] == "DELIVERED", j.get("blocker")
    assert j["steps"]["propose#1"]["operation_id"] == first_op and j["steps"]["propose#1"]["invocations"][0]["invocation_id"] == first_inv
    assert j["steps"]["check#2"]["receipt"]["passed"] is True

    # ---- 6. provenance + usage observations (T3 usage nullable; never booked as gateway usage)
    prov = TC.provenance(J.store, J.jid)
    d1, d2 = prov["dispatches"]
    assert d1["route"]["selected"] == "t3-codex" and d2["route"]["selected"] == "t3-claude" and d2["route"]["requested"] == "t3-codex"
    assert d2["route"]["observed"]["provider"] == "claudeAgent" and any("notes-current.txt" in (e["resolved_path"] or "") for e in d2["evidence"])
    assert any(e["kind"] == "nested" for e in d2["instructions"])
    led = UL.UsageLedger(Path(J.store) / TC.USAGE_LEDGER, {})
    o1, = led.observations(first_inv); o2, = led.observations(p2["invocation_id"])
    assert o1["fields"]["input_total"] == 120 and o1["added_to_gateway"] is False and o2["fields"]["input_total"] is None
    work = prov["context_work"]
    assert work["accepted"] and work["packets"] >= 2 and work["harness_invocations_with_observations"] == 2 and len(work["usage"]["native"]["counted"]) == 2 and work["usage"]["native"]["fields"]["input_total"] is None and work["usage"]["native"]["known"]["input_total"] == 120 and work["usage"]["counted"] == []


def test_stale_host_callback_keeps_payload_and_checks_live_instruction_basis(tmp_path, monkeypatch):
    J, repo = setup(tmp_path, monkeypatch)
    J.run(); p = pending_one(J.store)
    w(repo / "tools" / "AGENTS.md", TOOLS_RULE_1)       # live nested rule appears after dispatch: echoed hashes alone are not enough
    rc = receipts(p["native_request_digest"], "codex", "gpt-6.1-sol", "title = New\nline2\nline3\n", "th-x")
    out = B.supply_host_result(J.store, p["invocation_id"], rc)
    assert out["accepted"] is False and "instruction_fingerprint" in out["reason"]
    s = Store(J.store)
    try:
        kept = s.read_artifact(out["receipts_ref"])
        assert kept["receipts"] == rc and B.status(s, p["invocation_id"])["state"] == "HOST_PENDING"
    finally: s.close()


def test_portable_harness_packet_is_not_capped_by_the_legacy_local_window(tmp_path, monkeypatch):
    J, repo = setup(tmp_path, monkeypatch)
    big = "x" * 30000
    w(repo / "AGENTS.md", ROOT_RULE + big)                 # ~10k tokens: over the legacy 4096 gateway limit, a T3 window is the provider's
    j = J.run(); assert j["state"] == "BLOCKED" and j["blocker"]["kind"] == "host"
    assert big in pending_one(J.store)["host_request"]["brief"]


def test_unreadable_required_instruction_blocks_before_dispatch(tmp_path, monkeypatch):
    J, repo = setup(tmp_path, monkeypatch)
    (repo / "AGENTS.md").write_bytes(b"\x80\x81 not utf8")
    j = J.run()
    assert j["state"] == "BLOCKED" and j["blocker"]["kind"] == "context" and B.pending_requests(J.store) == []
