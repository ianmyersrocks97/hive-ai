"""Mechanical contract checks with simulated decisions, never live evidence."""
import json
from contextlib import closing
from pathlib import Path
import subprocess
import sys

import pytest

from hive import compositions as C, m2_model as M, resource_leases as RL, work_orders as W
from hive.research_tools import read_source
from hive.storage import Store


def source(path):
    path.mkdir()
    (path / "index.html").write_text('<link rel="stylesheet" href="style.css">')
    (path / "style.css").write_text('body{background:url(missing.svg)}')
    (path / "guide.txt").write_text('The styles action inspects linked CSS. The page action does not inspect linked CSS.')
    return path


def order(path, **extra):
    return {"goal": "Audit the linked CSS references and package this site", "input": str(path),
            "steps": [{"capability": "site.audit"}, {"capability": "site.preview"}],
            "composition": {"mode": "local", "knowledge_scope": "composition-fixtures"}, **extra}


def simulated(monkeypatch, replies):
    calls = []
    def call(store, outdir, messages, op, seed, *args, **kwargs):
        calls.append({"op": op, "messages": messages})
        value = replies.pop(0)
        if isinstance(value, Exception):
            raise value
        return {"status": "ok", "content": json.dumps(value), "usage": {"prompt_tokens": 100, "completion_tokens": 20},
                "finish": "stop", "lease": "simulation", "active_s": .01, "outcome": "ok", "est_in": 100}
    monkeypatch.setattr(M, "source_call", call)
    return calls


def test_research_decision_observation_retention_and_fresh_process_reuse(tmp_path, monkeypatch):
    root = tmp_path / "state"
    first = source(tmp_path / "first")
    calls = simulated(monkeypatch, [
        {"research": "guide.txt", "question": "Which action inspects linked CSS?"},
        {"action": "styles", "reason": "Retrieved documentation establishes styles coverage."},
        {"verdict": "complete"}, {"action": "package"}, {"verdict": "complete"}])
    j = W.submit(root, order(first, research_sources=["guide.txt"]))
    done = W.run_job(root, j["job_id"])
    assert done["state"] == "VERIFIED", done["blocker"]
    assert len(calls) == 5
    assert "supporting_passages" in calls[1]["messages"][1]["content"]
    assert "actual_observation" in calls[2]["messages"][1]["content"]
    assert done["usage"]["input_tokens"] == 500
    assert done["composition"]["usage"] == {"model_calls": 5, "tokens": 600, "source_reads": 1, "tool_actions": 3}
    second = source(tmp_path / "second")
    (second / "style.css").write_text("body{color:red}")
    request = order(second, composition={"mode": "replay", "knowledge_scope": "composition-fixtures"}, research_sources=["guide.txt"])
    j2 = W.submit(root, request)
    code = "import json,sys;from hive.work_orders import run_job;print(json.dumps(run_job(sys.argv[1],sys.argv[2])))"
    result = subprocess.run([sys.executable, "-c", code, str(root), j2["job_id"]], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    again = json.loads(result.stdout)
    assert again["state"] == "VERIFIED", again["blocker"]
    assert again["steps"][0]["attempts"][0]["action"] == "styles"
    assert again["composition"]["used_procedure"] == done["composition"]["retained_update"]
    assert again["composition"]["reuse"] == "parameterized_reuse"
    assert again["usage"]["model_calls"] == 0
    with closing(Store(root)) as s:
        inherited = s.read_artifact(again["composition"]["retained_update"])
        assert inherited["evidence"] == done["composition"]["evidence"]
    third = source(tmp_path / "third")
    (third / "guide.txt").write_text("Changed guidance cannot inherit verification")
    j3 = W.submit(root, order(third, composition={"mode": "replay", "knowledge_scope": "composition-fixtures"}, research_sources=["guide.txt"]))
    third_done = W.run_job(root, j3["job_id"])
    # P06: a research-dependent replay whose source changed refreshes it, then refuses; no silent default action.
    assert third_done["state"] == "BLOCKED" and "replay refused after refresh" in third_done["blocker"]
    assert "used_procedure" not in third_done["composition"] and third_done["composition"]["declined_reuse"]
    assert third_done["composition"]["usage"]["source_reads"] == 1 and len(third_done["composition"]["evidence"]) == 1


def test_model_cannot_mutate_arguments_or_make_failed_observer_pass(tmp_path, monkeypatch):
    root = tmp_path / "state"
    calls = simulated(monkeypatch, [{"action": "page"}, {"verdict": "complete"},
                                     {"action": "styles", "args": {"outside": True}}])
    j = W.submit(root, order(source(tmp_path / "input")))
    done = W.run_job(root, j["job_id"])
    assert done["state"] == "BLOCKED"
    assert "unauthorized" in done["blocker"]
    assert done["steps"][0]["attempts"][0]["state"] == "REJECTED"
    assert done["cursor"] == 0 and len(calls) == 3


def test_checker_resume_keeps_completed_artifact_and_call_budget(tmp_path, monkeypatch):
    root = tmp_path / "state"
    calls = simulated(monkeypatch, [{"action": "styles"}, RL.Refused("expired runtime window")])
    j = W.submit(root, order(source(tmp_path / "input")))
    blocked = W.run_job(root, j["job_id"])
    assert blocked["state"] == "BLOCKED" and "expired" in blocked["blocker"]
    artifact = Path(blocked["steps"][0]["accepted"])
    modified = artifact.stat().st_mtime_ns
    calls2 = simulated(monkeypatch, [{"verdict": "complete"}, {"action": "package"}, {"verdict": "complete"}])
    W.retry(root, j["job_id"], "simulated window reopened")
    done = W.run_job(root, j["job_id"])
    assert done["state"] == "VERIFIED", done["blocker"]
    assert artifact.stat().st_mtime_ns == modified
    assert len(calls2) == 3 and done["usage"]["model_calls"] == 4
    assert calls[1]["op"] != calls2[0]["op"]


def test_unknown_inflight_model_action_cannot_repeat(tmp_path, monkeypatch):
    root = tmp_path / "state"
    calls = simulated(monkeypatch, [RuntimeError("connection outcome unknown")])
    j = W.submit(root, order(source(tmp_path / "input")))
    failed = W.run_job(root, j["job_id"])
    W.retry(root, j["job_id"], "inspect interrupted operation")
    again = W.run_job(root, j["job_id"])
    assert "reconciliation" in again["blocker"] and len(calls) == 1
    assert again["composition"]["usage"]["tokens"] == failed["composition"]["usage"]["tokens"] > 0


@pytest.mark.parametrize("bad_reply", ["", "{}", '{"research":"guide.txt"}'])
def test_invalid_final_response_retries_without_refunding_usage(tmp_path, monkeypatch, bad_reply):
    root = tmp_path / "state"
    j = W.submit(root, order(source(tmp_path / "input")))
    monkeypatch.setattr(M, "source_call", lambda *a, **k: {"status": "ok", "content": bad_reply, "usage": {"prompt_tokens": 100, "completion_tokens": 20},
                       "finish": "stop", "lease": "simulated-empty", "active_s": .01, "outcome": "ok"})
    failed = W.run_job(root, j["job_id"])
    assert failed["state"] == "BLOCKED" and failed["usage"]["model_calls"] == 1
    simulated(monkeypatch, [{"action": "styles"}, {"verdict": "complete"}, {"action": "package"}, {"verdict": "complete"}])
    W.retry(root, j["job_id"], "repair final response contract")
    done = W.run_job(root, j["job_id"])
    assert done["state"] == "VERIFIED" and done["usage"]["model_calls"] == 5
    assert done["composition"]["usage"]["tokens"] == 600
    assert next(v for k, v in done["composition"]["calls"].items() if k.startswith("choose:0:1:0:"))["generation"] == 1
    assert M.prompt_bound([], C.reply_schema("checker", {})) > M.prompt_bound([])


def test_whole_job_budget_stops_checker_without_false_completion(tmp_path, monkeypatch):
    calls = simulated(monkeypatch, [{"action": "styles"}])
    root = tmp_path / "state"
    j = W.submit(root, order(source(tmp_path / "input"), composition={"limits": {"model_calls": 1}}))
    done = W.run_job(root, j["job_id"])
    assert done["state"] == "BLOCKED" and "allowance exhausted" in done["blocker"]
    assert len(calls) == 1 and "retained_update" not in done["composition"]


def test_research_confined_and_content_bound(tmp_path):
    inp = source(tmp_path / "input")
    outside = tmp_path / "outside.txt"
    outside.write_text("private")
    with pytest.raises(ValueError, match="authorized input"):
        read_source("../outside.txt", inp, "Which action?")
    with pytest.raises(ValueError, match="256 KiB"):
        (inp / "large.txt").write_text("x" * (256 * 1024 + 1))
        read_source("large.txt", inp, "Which action?")
    result = read_source("guide.txt", inp, "Which action inspects CSS?")
    assert result["source_date"] and result["sha256"] and result["status"] == "source_supported"
    assert result["operationally_demonstrated"] is False


def test_required_research_cannot_be_skipped_by_the_provider(tmp_path, monkeypatch):
    root = tmp_path / "state"
    calls = simulated(monkeypatch, [{"action": "styles"}])
    j = W.submit(root, order(source(tmp_path / "input"), research_sources=["guide.txt"],
                             composition={"mode": "local", "require_research": True}))
    done = W.run_job(root, j["job_id"])
    assert done["state"] == "BLOCKED" and done["composition"]["usage"]["tool_actions"] == 0
    assert json.loads(calls[0]["messages"][1]["content"])["allowed_actions"] == []
    assert next(v for k, v in done["composition"]["calls"].items() if k.startswith("choose:0:1:0:"))["state"] == "invalid_response"


@pytest.mark.parametrize("cfg", [{"limits": {"tokens": 24001}}, {"language": "yue"}, {"mode": "hosted"}, {"observer": "accept_everything"}])
def test_invalid_recipe_does_not_queue(tmp_path, cfg):
    with pytest.raises(ValueError):
        W.submit(tmp_path / "state", order(source(tmp_path / "input"), composition=cfg))


def test_bounded_improvement_uses_existing_queue_and_keeps_rollback(tmp_path):
    root = tmp_path / "state"
    j = W.submit(root, order(source(tmp_path / "first"), composition={"mode": "replay", "knowledge_scope": "composition-fixtures"}))
    origin = W.run_job(root, j["job_id"])
    assert origin["state"] == "VERIFIED"
    assert len(origin["steps"][0]["attempts"]) == 2
    fresh = source(tmp_path / "second")
    (fresh / "index.html").write_text('<link rel="stylesheet" href="style.css"><p>Changed request</p>')
    cycle = C.improve(root, j["job_id"], str(fresh))
    for jid in cycle["jobs"]:
        assert W.run_job(root, jid)["state"] == "VERIFIED"
    with closing(Store(root)) as s:
        result = C.status(s)["improvement_cycles"][cycle["id"]]
    assert result["status"] == "PROVISIONAL"
    third = source(tmp_path / "third")
    (third / "style.css").write_text('body{background:url(new-missing.svg)}')
    next_job = W.submit(root, order(third, composition={"mode": "replay", "knowledge_scope": "composition-fixtures"}))
    assert next_job["composition"]["recipe_ref"] == cycle["candidate"]
    assert W.run_job(root, next_job["job_id"])["state"] == "VERIFIED"
    explicit_local = W.submit(root, order(third))
    assert explicit_local["composition"]["recipe_ref"] != cycle["candidate"]
    rolled = C.rollback(root, next_job["composition"]["family"], "test restoration")
    assert rolled["active_recipe"] == cycle["parent"]


def test_changed_evidence_is_not_used_as_a_verified_procedure(tmp_path):
    root = tmp_path / "state"
    first = source(tmp_path / "first")
    j = W.submit(root, order(first, composition={"mode": "replay", "knowledge_scope": "composition-fixtures"}))
    done = W.run_job(root, j["job_id"])
    with closing(Store(root)) as s:
        ref = done["composition"]["retained_update"]
        procedure = s.read_artifact(ref)
        evidence = s.put_artifact(read_source("guide.txt", first, "Which action?"))
        procedure["evidence"] = [evidence]
        family = s.get(C.PREFIX + "family/" + done["composition"]["family"])
        family["procedures"] = [s.put_artifact(procedure)]
        s.set(C.PREFIX + "family/" + done["composition"]["family"], family)
    second = source(tmp_path / "second")
    (second / "guide.txt").write_text("Changed dependency documentation")
    newer = W.submit(root, order(second, composition={"mode": "replay", "knowledge_scope": "composition-fixtures"}, research_sources=["guide.txt"]))
    result = W.run_job(root, newer["job_id"])
    assert result["state"] == "BLOCKED" and "replay refused after refresh" in result["blocker"]   # P06: refresh, then refuse
    assert "used_procedure" not in result["composition"] and result["composition"]["evidence"]
    assert result["steps"][0]["attempts"] == []   # no tool effect ran on the stale basis
