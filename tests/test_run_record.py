import json
import subprocess
from pathlib import Path

from hive import run_record as RR


def _w(p, o):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    Path(p).write_text(o if isinstance(o, str) else json.dumps(o), encoding="utf-8")


def _fixture(tmp_path):
    run = tmp_path / "tasks" / "proj-recreation-20260101-x9"
    H = tmp_path / "h"
    hist = [
        {"n": 1, "status": "NO_CHANGE", "passed": [], "failed": ["t01_a", "t02_b"], "exit_code": 1, "tokens_in": 10, "tokens_out": 1, "elapsed_s": 5, "restored_best": False},
        {"n": 2, "status": "OK", "passed": ["t01_a"], "failed": ["t02_b"], "exit_code": 1, "tokens_in": 100, "tokens_out": 9, "elapsed_s": 50, "restored_best": False, "note": "context window full: x"},
        {"n": 3, "status": "FAILED", "passed": [], "failed": ["t01_a", "t02_b"], "exit_code": 1, "tokens_in": 5, "tokens_out": 1, "elapsed_s": 5, "restored_best": True},
    ]
    _w(run / "state.json", {"task_id": run.name, "project": "proj", "run_type": "recreation", "state": "running", "invocations": 3, "stall": 1,
                            "history": hist, "best_passed": ["t01_a"], "best_verifier": {"passed": ["t01_a"], "failed": ["t02_b"]}, "manifest": {}})
    _w(run / "run.log", "2026-01-01T00:00:01+00:00 iter 1: builder NO_CHANGE, verifier exit 1, 0/2 pass, stall 1\n"
                        "2026-01-01T00:00:02+00:00 iter 2: builder OK, verifier exit 1, 1/2 pass, stall 0\n"
                        "2026-01-01T00:00:03+00:00 iter 3: builder FAILED, verifier exit 1, 0/2 pass, stall 1\n"
                        "2026-01-01T00:00:04+00:00 final state parked: best 1 tests\n"
                        "2026-01-01T00:00:05+00:00 resuming x at iteration 4\n")
    inv = H / "inv" / "i2-x9"
    _w(inv / "opencode.json", {"permission": {"*": "deny", "read": "allow", "edit": {"*": "ask", "build/game.js": "allow"}, "bash": {"*": "ask", "python check.py": "allow"}}})
    _w(inv / "result.json", {"status": "OK", "route": "opencode-local", "actual": {"requested_model": "m"}, "usage": {"calls": 2, "in": 30, "out": 3, "harness_native": {"reasoning": 4}},
                              "patch": "--- a/build/game.js\n+++ b/build/game.js\n@@\n-a\n+b\n+c\n"})
    ev = [{"type": "tool_use", "part": {"tool": "read", "state": {"status": "completed", "input": {"filePath": "D:\\h\\x9\\workspace\\spec.md"}}}},
          {"type": "tool_use", "part": {"tool": "bash", "state": {"status": "error", "input": {"command": "pytest"}, "error": "The user rejected permission to use this specific tool call."}}}]
    _w(inv / "events.jsonl", "\n\n".join(json.dumps(e) for e in ev) + "\n\n")
    _w(inv / "proxy-ledger.jsonl", json.dumps({"state": "DISPATCHED", "ordinal": 1}) + "\n\n" +
       json.dumps({"state": "DONE", "ordinal": 1, "model_id": "m", "usage": {"prompt_tokens": 16384, "completion_tokens": 3, "completion_tokens_details": {"reasoning_tokens": 2}}}) + "\n")
    return run, H


def test_jsonl_skips_blank_and_corrupt(tmp_path):
    _w(tmp_path / "a.jsonl", '{"a":1}\n\nnot json\n{"b":2}\n')
    assert RR.read_jsonl(tmp_path / "a.jsonl") == [{"a": 1}, {"b": 2}]


def test_record_basics(tmp_path):
    run, H = _fixture(tmp_path)
    rec = RR.build_record(run, H, repo=tmp_path)
    r1, r2, r3 = rec["rounds"]
    assert r1["subtask"]["focus_test"] is None and r2["subtask"]["focus_test"] == "t01_a"
    assert r3["subtask"]["focus_test"] == "t02_b"  # carried verdict of iteration 2
    assert r2["score_delta_vs_best"] == 1 and r3["score_delta_vs_best"] == -1
    assert r2["fingerprint_basis"] == "failed-set only" and r2["failure_fingerprint"] == RR.failure_fingerprint({"failed": ["t02_b"], "tail": ""})
    assert r2["context_full"] and not r1["context_full"]
    assert r2["denied_calls"][0]["tool"] == "bash" and r2["tool_counts"] == {"read": 1, "bash": 1}
    assert r2["tokens"]["peak_pct_of_32768"] == 50.0 and r2["tokens"]["reasoning"] == 4 and "unavailable" in r2["tokens"]["cache"]
    assert r2["code_change"]["patch_stat"]["added"] == 2 and r2["code_change"]["patch_stat"]["removed"] == 1
    assert r3["code_change"]["discarded"] and r3["next_decision"]["restored_best"]
    assert r2["candidate_tools"]["available"] == ["bash", "edit", "read"] and r2["registry_consulted"] is False
    assert r1["tool_counts"] is None  # no harness evidence: unknown, not zero
    assert len(rec["segments"]) == 1 and rec["segments"][0]["name"] == "run"
    assert "Rounds" in RR.render_markdown(rec)


def test_segments_split(tmp_path):
    run, H = _fixture(tmp_path)
    _w(run / "segments.json", {"segments": [{"name": "a", "from": 1, "to": 2, "stall_cap": 8}, {"name": "b", "from": 3, "to": None, "stall_cap": 16}]})
    rec = RR.build_record(run, H, repo=tmp_path)
    assert [s["rounds"] for s in rec["segments"]] == [2, 1]
    assert rec["rounds"][2]["next_decision"]["stall_cap"] == 16 and rec["segments"][0]["best_passed"] == 1


def test_row_fingerprint_preferred(tmp_path):
    run, H = _fixture(tmp_path)
    st = json.loads((run / "state.json").read_text())
    st["history"][1]["fingerprint"] = "abc123"
    _w(run / "state.json", st)
    assert RR.build_record(run, H, repo=tmp_path)["rounds"][1]["fingerprint_basis"] == "row"


def test_layers(tmp_path):
    run, H = _fixture(tmp_path)
    kinds = [e["kind"] for e in RR.communication(run)]
    assert kinds.count("test_passed") == 1 and "regression_restored" in kinds and "park" in kinds and "resume" in kinds
    w = RR.work(run, H)
    assert w["remaining_failing"] == ["t02_b"] and w["checkpoints"].startswith("none") and w["segment"] == "run"
    t = RR.tools_layer(run, 2, H)
    assert t["registry"] == "not consulted" and t["calls"][1]["denied"] and RR.tools_layer(run, 1, H) is None
    k = RR.tokens_layer(run, 2, H)
    assert k["calls"][0]["pct_context"] == 50.0 and k["calls"][0]["load_time"].startswith("unavailable")
    c = RR.code_layer(run, 2, H)
    assert c["iterations"][2]["state"].startswith("no edits") and "+c" in c["diff"]


def test_commits_and_diff(tmp_path):
    run, H = _fixture(tmp_path)
    ws = run / "workspace"
    (ws / "build").mkdir(parents=True)
    g = lambda *a: subprocess.run(["git", "-C", str(ws), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True)
    g("init", "-q")
    (ws / "build" / "game.js").write_text("a\n")
    g("add", "-A"); g("commit", "-qm", "iter 2: 1/2")
    (ws / "build" / "game.js").write_text("a\nb\n")
    g("add", "-A"); g("commit", "-qm", "iter 4: 2/2")
    cm = RR.iteration_commits(ws)
    assert sorted(cm) == [2, 4]
    s = RR.commit_stat(ws, cm[4]["sha"])
    assert s["added"] == 1 and s["sizes"]["build/game.js"] == 4 and s["sizes"]["build/audio.js"] is None
    assert RR.commit_diff(ws, "not-a-sha") is None and "+b" in RR.commit_diff(ws, cm[4]["sha"])
