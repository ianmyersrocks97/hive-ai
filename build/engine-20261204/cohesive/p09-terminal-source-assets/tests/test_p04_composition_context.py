"""The actual composition model packet follows accepted operator context; stubs are explicit."""
import json

from hive import compositions as C, side_tasks as ST, m2_model as M, work_orders as W
from hive.storage import Store


def test_packet_delayed_before_commit_never_dispatches_after_its_deadline(tmp_path, monkeypatch):
    import types
    import pytest
    source = tmp_path / "input"
    source.mkdir()
    (source / "index.html").write_text("<h1>Handoff</h1>", encoding="utf-8")
    root = tmp_path / "store"
    jid = W.submit(root, {"goal": "Audit", "input": str(source), "steps": [{"capability": "site.audit"}],
                          "composition": {"mode": "local", "use_memory": False}})["job_id"]
    clock, original = [0.0], C._mut
    monkeypatch.setattr(C, "time", types.SimpleNamespace(monotonic=lambda: clock[0]))

    def delayed(s, task, fn):
        if fn.__name__ == "start":
            clock[0] = 121.0
        return original(s, task, fn)

    monkeypatch.setattr(C, "_mut", delayed)
    monkeypatch.setattr(M, "source_call", lambda *a, **k: pytest.fail("request sent after its deadline"))
    s = Store(root)
    try:
        with pytest.raises(RuntimeError, match="deadline exhausted"):
            C._call(s, jid, "expired", "proposer", {"allowed_actions": ["page"], "research_sources": [], "retrieved_procedures": []})
        comp = s.get(W.JOB + jid)["composition"]
        assert comp["usage"]["model_calls"] == 0 and comp["calls"] == {}
    finally:
        s.close()


def test_promotion_between_snapshot_and_dispatch_rebuilds_before_the_only_call(tmp_path, monkeypatch):
    import types
    from test_p04_source_dispatch import promote_status
    source = tmp_path / "input"
    source.mkdir()
    (source / "index.html").write_text("<h1>Handoff</h1>", encoding="utf-8")
    root = tmp_path / "store"
    jid = W.submit(root, {"goal": "Audit", "input": str(source), "steps": [{"capability": "site.audit"}],
                          "composition": {"mode": "local", "use_memory": False}})["job_id"]
    original, promoted, sent = C._mut, [], []
    clock, timeouts = [0.0], []
    monkeypatch.setattr(C, "time", types.SimpleNamespace(monotonic=lambda: clock[0]))

    def race(s, task, fn):
        if fn.__name__ == "start" and not promoted:
            other = Store(root)
            try:
                promoted.append(promote_status(other, jid, "composition-race"))
                clock[0] = 90.0
            finally:
                other.close()
        return original(s, task, fn)

    def call(s, outdir, messages, *args, **kwargs):
        sent.append(json.loads(messages[1]["content"]))
        timeouts.append(args[4])
        return {"status": "ok", "content": '{"action":"page","reason":"current context"}',
                "usage": {"prompt_tokens": 100, "completion_tokens": 20}, "active_s": .01, "outcome": "ok"}

    monkeypatch.setattr(C, "_mut", race)
    monkeypatch.setattr(M, "source_call", call)
    s = Store(root)
    try:
        C._call(s, jid, "race", "proposer", {"allowed_actions": ["page"], "research_sources": [], "retrieved_procedures": []})
        assert len(sent) == 1 and promoted[0] in json.dumps(sent[0]["current_operator_context"])
        assert timeouts == [30.0]
        comp = s.get(W.JOB + jid)["composition"]
        assert comp["usage"]["model_calls"] == 1 and len(comp["calls"]) == 1
        assert next(iter(comp["calls"].values()))["dispatch_basis"] == {"requirement_revision": 1, "attached": 1}
    finally:
        s.close()


def test_current_amendment_changes_call_identity_and_unpromoted_side_stays_out(tmp_path, monkeypatch):
    source = tmp_path / "input"
    source.mkdir()
    (source / "index.html").write_text("<h1>Handoff</h1>", encoding="utf-8")
    root = tmp_path / "store"
    job = W.submit(root, {"goal": "Audit the page", "input": str(source), "steps": [{"capability": "site.audit"}],
                          "composition": {"mode": "local", "use_memory": False}})
    seen = []
    def call(s, outdir, messages, op, *args, **kwargs):
        seen.append((op, json.loads(messages[1]["content"])))
        return {"status": "ok", "content": '{"action":"page","reason":"scoped check"}',
                "usage": {"prompt_tokens": 100, "completion_tokens": 20}, "active_s": .01, "outcome": "ok"}
    monkeypatch.setattr(M, "source_call", call)
    s = Store(root)
    try:
        payload = {"allowed_actions": ["page"], "research_sources": [], "retrieved_procedures": []}
        C._call(s, job["job_id"], "same-decision", "proposer", payload)
        side = ST.ask(s, job["job_id"], "What is the status?", context="UNPROMOTED-SIDE-SENTINEL", intent_id="side-status")
        assert side["state"] == "ANSWERED"
        ST.steer(s, job["job_id"], "Keep OpenCode session resume explicitly UNQUALIFIED.", expected_revision=1, intent_id="late-correction")
        C._call(s, job["job_id"], "same-decision", "proposer", payload)
        assert len(seen) == 2 and seen[0][0] != seen[1][0]
        assert "current_operator_context" not in seen[0][1]
        current = seen[1][1]["current_operator_context"]
        assert current["amendments"][-1]["revision"] == 2
        assert "OpenCode session resume explicitly UNQUALIFIED" in current["amendments"][-1]["note"]
        assert "UNPROMOTED-SIDE-SENTINEL" not in json.dumps(seen)
        calls = s.get(W.JOB + job["job_id"])["composition"]["calls"]
        assert len(calls) == 2 and all(x["state"] == "complete" for x in calls.values())
        assert {x["dispatch_basis"]["requirement_revision"] for x in calls.values()} == {1, 2}
    finally:
        s.close()
