"""Independent bounded integration review: fresh synthetic inputs, no live Stores.

Expected properties below are hand-written, never obtained from the producer.
Every subprocess is local, fixture-accounted, bytecode-disabled and bounded.
"""
import copy
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from hive import pantheon_operators as O
from hive import pantheon_policy as P
from hive import pantheon_runtime as R
from hive import pantheon_verification as V
from hive import selection_pipeline as S
from hive import work_orders as W
from hive.storage import Store

ROOT = Path(__file__).resolve().parents[1]
VERIFIER = "verifier:operator-envelope-reference@v1"
BOOT = "from hive import disk_admission as d; d.free_bytes=lambda p: 8<<30; from hive.cli import main; raise SystemExit(main())"
META = {m["tool_id"]: m for m in O.list_tools()}
# These are new synthetic review inputs, independent of the author's fixture cases.
CASES = {
    "pantheon.arith": ({"expression": "(19-4)/6"},
                        {"canonical": "5/2", "numerator": "5", "denominator": "2", "is_integer": False, "decimal": "2.5"}),
    "pantheon.pyast": ({"source": "def review_only(x):\n    return x * 4\n", "required_functions": ["review_only", "absent"]},
                        {"syntax_valid": True, "missing_required": ["absent"], "functions": [{"qualname": "review_only", "lineno": 1, "args": 1}]}),
    "pantheon.lexrank": ({"query": "cobalt", "method": "tokenized_bm25", "candidates": [{"id": "no", "text": "amber"}, {"id": "yes", "text": "COBALT"}]},
                          {"method": "tokenized_bm25", "ranking": [{"id": "yes", "rank": 1}, {"id": "no", "rank": 2}]}),
    "pantheon.fields": ({"format": "json", "data": '{"review":{"count":17}}', "fields": [{"name": "count", "path": ["review", "count"], "type": "integer"}]},
                         {"complete": True, "missing_required": [], "records": [{"row": 0, "fields": [{"name": "count", "found": True, "type": "integer", "value": 17, "provenance": {"pointer": "/review/count"}}]}]}),
    "pantheon.contradict": ({"claims": [{"entity": "Review", "property": "count", "value": 17}, {"entity": "Review", "property": "count", "value": 17}]},
                             {"label": "agreement", "reasons": ["same_assertion"], "context": {"comparable": True}}),
    "pantheon.docparse": ({"format": "markdown", "data": "## Review\n\nA bounded paragraph.\n"},
                           {"format": "markdown", "block_count": 2, "blocks": [{"type": "heading", "level": 2, "text": "Review", "line": 1}, {"type": "paragraph", "text": "A bounded paragraph.", "line": 3}]}),
}


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    return path


def cli(store, *args, rc=0):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONDONTWRITEBYTECODE="1",
               HIVE_RESOURCE_FIXTURE="1", HIVE_RUNTIME_PROFILE="development", PYTHONIOENCODING="utf-8")
    p = subprocess.run([sys.executable, "-B", "-c", BOOT, "--store", str(store), *map(str, args)],
                       cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert p.returncode == rc, (p.returncode, p.stdout[-3000:], p.stderr[-3000:])
    return json.loads(p.stdout) if rc == 0 else p.stderr


def documents(tmp, tools, *, wrong=False, refusal=False):
    inp = tmp / "input"
    task = {"task_id": "hive:task:independent-integration-recheck", "task_rev": 1,
            "objective": "Check bounded operators against hand-written synthetic properties.",
            "family": "hive:family:deterministic-operators@v1", "capability_ids": [META[t]["capability"] for t in tools],
            "mode": "practice", "activity": "PRACTICE", "constraints": {}, "risk": "R1",
            "budget": {"input_tokens": 0, "output_tokens": 0, "context_tokens": 0, "wall_seconds": 600, "spend": 0, "attempts": 1},
            "acceptance": {"required_outputs": ["envelope.json"], "checks": []}}
    recipe = {"template": "hive:rcp:RCP01", "nodes": [], "edges": [], "combine": "sequential",
              "run": "sequential", "verifier": VERIFIER, "context_policy": {}}
    order = {"schema": "hive-work-order-v1", "goal": "Independent synthetic operator check", "input": str(inp), "steps": [], "wall_s": 300}
    for n, tool in enumerate(tools, 1):
        payload, expected = copy.deepcopy(CASES[tool])
        if wrong:
            expected["canonical"] = "999"
        if refusal:
            payload = {"expression": "8/(4-4)"}
        write(inp / f"step-{n}.input.json", payload)
        m = META[tool]
        recipe["nodes"].append({"id": f"n{n}", "operator": m["operator"], "operator_kind": m["operator_kind"],
                                "inputs": {"input": m["operator_input_schema"]}, "outputs": {"result": m["operator_output_schema"]},
                                "settings": {"work_order_step": n}})
        order["steps"].append({"capability": tool, "attempts": 1, "args": {"input": f"step-{n}.input.json"}})
        task["acceptance"]["checks"].append({"step": n, "output": "envelope.json", "verifier": VERIFIER,
            "acceptance": {"kind": "operator-envelope-reference", "tool_id": tool, "compare": "subset"},
            "reference": {"status": "ok", "result": expected}, "reference_kind": "synthetic_fixture"})
    return task, recipe, order


def submit(tmp, tools=("pantheon.arith",), **kw):
    store = tmp / "state"
    task, recipe, order = documents(tmp, tools, **kw)
    result = cli(store, "pantheon", "submit", "--task", write(tmp / "task.json", task),
                 "--recipe", write(tmp / "recipe.json", recipe), "--order", write(tmp / "order.json", order), "--intent-id", "review-submit")
    return store, result["job_id"]


def snapshot(root):
    return {p.relative_to(root).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
            for p in root.rglob("*") if p.is_file()}


def rows(root):
    s = S.open_readonly(root)
    try:
        return dict(s.db.execute("SELECT key,value FROM kv")), s.db.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    finally:
        s.close()


@pytest.mark.parametrize("tool", sorted(CASES))
def test_fresh_six_lanes_cli_observed_reference_checked_and_restart(tmp_path, tool):
    store, jid = submit(tmp_path, (tool,))
    pre = cli(store, "pantheon", "inspect", jid)
    assert not pre["effects"][0]["gate"]["ready"] and not pre["acceptance"]["met"]
    done = cli(store, "pantheon", "run", jid)
    assert done["canonical"]["state"] == "VERIFIED" and not done["problems"]
    assert done["acceptance"]["met"] is True and done["acceptance"]["verified"] is True
    assert done["markers"]["issued"] == ["OBS", "VER"]
    assert done["verification"]["checks"][0]["outcome"] == "accepted"
    assert done["qualification"]["status"] == "UNKNOWN" and done["qualification"]["evidence"] == []
    step = done["steps"][0]
    assert step["observation_ok"] is True and step["verified_on_disk"] is True
    assert step["attempts"][0]["state"] == "ACCEPTED"
    output = next(o for o in step["outputs"] if o["name"] == "envelope.json")
    raw = (store / output["store_path"]).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == output["sha256"]
    assert json.loads(raw)["tool_id"] == tool
    assert done["costs"]["wall_s"] > 0 and done["costs"]["attempts"] == 1
    assert done["costs"]["model_calls"] == done["costs"]["spend"] == 0
    assert done["costs"]["executor_reported_model_calls"] is None
    assert all(done["costs"][k] is None for k in ("input_tokens", "output_tokens", "cached_tokens"))
    s = S.open_readonly(store)
    try:
        rid = done["effects"][0]["gate"]["policy_receipt"]
        receipt = P.read_receipt(s, rid)
        assert receipt["receipt"]["issuer"] == "slot:position:S08"
        assert P.require(s, jid, 1) == rid
        policy_seq = [e["seq"] for e in s.events_after(P.PREFIX + rid, 0, 10000) if e["event_type"] == P.EVENT]
        dispatch_seq = [e["seq"] for e in s.iter_events(jid) if e["event_type"] == "workorder.dispatch_prepared"]
        assert len(policy_seq) == len(dispatch_seq) == 1 and policy_seq[0] < dispatch_seq[0]
        verdict = V.read_verdict(s, done["verification"]["checks"][0]["receipt_id"])
        assert V.validate_stored_claim(s, verdict["claim"])["markers"] == ["VER"]
    finally:
        s.close()
    before = snapshot(store)
    fresh = cli(store, "pantheon", "inspect", jid, "--canonical")
    assert fresh["acceptance"]["met"] and fresh["verification"]["checks"] == done["verification"]["checks"]
    assert snapshot(store) == before
    before_rows = rows(store)
    ledger = (store / "workorder-usage.jsonl").read_bytes()
    replay = cli(store, "pantheon", "run", jid)
    assert replay["run"]["attempted"] is False and replay["result"]["same"] is True
    assert rows(store) == before_rows and (store / "workorder-usage.jsonl").read_bytes() == ledger
    assert (store / output["store_path"]).read_bytes() == raw


def test_wrong_reference_is_ref_not_task_acceptance_even_when_job_verified(tmp_path):
    store, jid = submit(tmp_path, wrong=True)
    done = cli(store, "pantheon", "run", jid)
    assert done["canonical"]["state"] == "VERIFIED"
    assert done["markers"]["issued"] == ["OBS", "REF"]
    assert done["verification"]["checks"][0]["outcome"] == "refuted"
    assert done["acceptance"]["met"] is False and done["acceptance"]["verified"] is False
    assert cli(store, "pantheon", "inspect", jid)["acceptance"]["met"] is False


def test_exit_zero_refusal_never_observed_or_s05_accepted(tmp_path):
    store, jid = submit(tmp_path, refusal=True)
    done = cli(store, "pantheon", "run", jid)
    assert done["canonical"]["state"] == "BLOCKED" and done["steps"][0]["state"] != "ACCEPTED"
    assert done["steps"][0]["attempts"][0]["state"] == "REJECTED"
    assert done["markers"]["issued"] == [] and done["verification"]["checks"][0]["status"] == "pending"
    assert done["acceptance"]["met"] is False and not done["acceptance"]["verified"]


@pytest.mark.parametrize("target", ["input", "output", "reference", "verdict"])
def test_persisted_tamper_cannot_retain_acceptance(tmp_path, target):
    store, jid = submit(tmp_path)
    done = cli(store, "pantheon", "run", jid)
    if target == "input":
        write(tmp_path / "input/step-1.input.json", {"expression": "3"})
    elif target == "output":
        out = next(o for o in done["steps"][0]["outputs"] if o["name"] == "envelope.json")
        (store / out["store_path"]).write_bytes(b'{}')
    else:
        s = Store(store)
        try:
            if target == "reference":
                plan = s.get(R.BIND + jid)["verification_plan"][0]
                (store / plan["input_refs"][0]).write_bytes(b'{}')
            else:
                key = V.PREFIX + done["verification"]["checks"][0]["receipt_id"]
                body = s.get(key)
                body["receipt"]["outcome"] = "refuted"
                s.set(key, body)
        finally:
            s.close()
    before = snapshot(store)
    inspected = cli(store, "pantheon", "inspect", jid)
    assert inspected["acceptance"]["met"] is False and inspected["acceptance"]["verified"] is False
    assert "VER" not in inspected["markers"]["issued"]
    assert inspected["verification"]["checks"][0]["status"] == "invalid"
    assert inspected["verification"]["checks"][0]["outcome"] == "UNKNOWN"
    assert snapshot(store) == before


def test_all_six_checkpoint_held_stop_restart_then_once_only_finish(tmp_path):
    store, jid = submit(tmp_path, tuple(CASES))
    first = cli(store, "pantheon", "run", jid, "--max-steps", 2)
    assert first["canonical"]["cursor"] == 2
    pinned = {o["store_path"]: (store / o["store_path"]).stat().st_mtime_ns for st in first["steps"] for o in st["outputs"]}
    cli(store, "pantheon", "halt", jid, "--intent-id", "review-hold", "--stop")
    # A new process using the legacy entry cannot bypass either persisted control.
    cli(store, "work", "run", "--job", jid)
    held = cli(store, "pantheon", "run", jid)
    assert held["run"]["attempted"] is False and held["canonical"]["cursor"] == 2
    assert len((store / "workorder-usage.jsonl").read_text().splitlines()) == 2
    cli(store, "pantheon", "resume", jid, "--pause-intent", "review-hold")
    stopped = cli(store, "pantheon", "run", jid)
    assert stopped["canonical"]["cursor"] == 2 and (store / "STOP").is_file()
    cli(store, "pantheon", "resume", jid, "--clear-stop")
    done = cli(store, "pantheon", "run", jid)
    assert done["canonical"]["state"] == "VERIFIED" and done["acceptance"]["met"]
    assert [c["outcome"] for c in done["verification"]["checks"]] == ["accepted"] * 6
    assert all((store / p).stat().st_mtime_ns == stamp for p, stamp in pinned.items())
    before = rows(store)
    cli(store, "pantheon", "run", jid)
    assert rows(store) == before
    assert len((store / "workorder-usage.jsonl").read_text().splitlines()) == 6


@pytest.mark.parametrize("corrupt", [False, True])
def test_legacy_executor_requires_authentic_policy_at_the_actual_effect(tmp_path, monkeypatch, corrupt):
    from hive import disk_admission as D
    monkeypatch.setattr(D, "free_bytes", lambda p: 8 << 30)
    store, jid = submit(tmp_path)
    real_issue, real_invoke = P.issue, W._invoke
    calls = []

    def issue(s, job, step):
        body = real_issue(s, job, step)
        assert not (store / "output/workorders" / jid).exists()
        if corrupt:
            row = s.get(P.PREFIX + body["id"])
            row["receipt"]["scope"] = "hive:scope:wrong"
            s.set(P.PREFIX + body["id"], row)
        return body

    def invoke(s, *args, **kwargs):
        rid = P.require(s, jid, 1)
        assert P.read_receipt(s, rid)["receipt"]["decision"] == "allow"
        calls.append(kwargs.get("verify", False))
        return real_invoke(s, *args, **kwargs)

    monkeypatch.setattr(P, "issue", issue)
    monkeypatch.setattr(W, "_invoke", invoke)
    result = W.run_job(store, jid)
    if corrupt:
        assert calls == [] and result["cursor"] == 0 and result["state"] == "BLOCKED"
        inspected = cli(store, "pantheon", "inspect", jid)
        assert inspected["acceptance"]["met"] is False and inspected["markers"]["issued"] == []
        assert inspected["effects"][0]["gate"]["ready"] is False
        out = store / "output/workorders" / jid
        assert not out.exists(), [p.relative_to(store).as_posix() for p in out.rglob("*")]
    else:
        assert result["state"] == "VERIFIED" and calls == [False, True]
        pending = cli(store, "pantheon", "inspect", jid)
        assert pending["acceptance"]["verified"] is False and pending["verification"]["checks"][0]["status"] == "pending"
        assert cli(store, "pantheon", "run", jid)["acceptance"]["met"] is True


def test_fresh_process_readers_leave_live_wal_shm_and_all_files_unchanged(tmp_path):
    store, jid = submit(tmp_path)
    cli(store, "pantheon", "run", jid)
    writer = Store(store)
    try:
        writer.db.execute("PRAGMA wal_autocheckpoint=0")
        writer.set("review/committed-in-wal", {"n": 73})
        assert (store / "hive.sqlite3-wal").stat().st_size > 0
        assert (store / "hive.sqlite3-shm").is_file()
        before = snapshot(store)
        ro = S.open_readonly(store)
        try:
            assert ro.get("review/committed-in-wal") == {"n": 73}
            with pytest.raises(sqlite3.OperationalError):
                ro.set("review/forbidden-write", 1)
        finally:
            ro.close()
        for args in [("inspect", jid, "--canonical"), ("status", jid), ("list",), ("verifier", "status")]:
            cli(store, "pantheon", *args)
            assert snapshot(store) == before, args
        R.inspect_bound(store, jid)
        R.status(store, jid)
        R.list_bound(store)
        V.status(store)
        assert snapshot(store) == before
    finally:
        writer.close()
