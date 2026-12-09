"""`hive task ...` against a recording fake facade. The core task_control module is owned elsewhere; nothing here runs a task or a model."""
import ast
import hashlib
import json
import sys
from pathlib import Path

import pytest

from hive import cli, task_cli


class FakeTC:
    """Records every call. Deduplicates by intent_id like the real facade must; counts real effects."""

    def __init__(self):
        self.calls, self.seen, self.effects, self.revision, self.cursor = [], {}, 0, 3, 7

    def projection(self, root, task_id):
        self.calls.append(("projection", Path(root), task_id))
        if task_id == "missing":
            raise KeyError(task_id)
        return {"task_id": task_id, "kind": "side_question" if task_id.startswith("sd-") else "work", "state": "RUNNING",
                "revision": self.revision, "cursor": self.cursor,
                "controls": {"pause": {"support": "native"}, "cancel": {"support": "emulated"}, "resume": "native", "steer": {"support": "weird"}},
                "usage": {"coverage": "partial", "calls": 2, "in": 10, "out": None},
                "evaluator": {"expected": "PRIVATE-1"}, "expected_answer": "PRIVATE-2", "result": {"answer": "visible"}}

    def intent(self, root, request):
        self.calls.append(("intent", Path(root), dict(request)))
        if request.get("expected_revision") not in (None, self.revision):
            raise ValueError(f"stale revision: expected {request['expected_revision']}, current {self.revision}")
        iid = request.get("intent_id")
        if iid in self.seen:
            return {**self.seen[iid], "deduplicated": True}
        self.effects += 1
        self.seen[iid] = {"intent_id": iid, "accepted": True, "kind": request["kind"]}
        return self.seen[iid]

    def bind_surface(self, root, task_id, proof):
        self.calls.append(("bind", Path(root), task_id, proof))
        return {"bound": True, "task_id": task_id}

    def pending(self, root):
        self.calls.append(("pending", Path(root)))
        return [{"task_id": "sd-1", "state": "QUEUED"}]


@pytest.fixture
def fake(monkeypatch):
    tc = FakeTC()
    monkeypatch.setattr(task_cli, "_facade", lambda: tc)
    return tc


@pytest.fixture
def store(tmp_path):
    from hive.storage import Store
    path = tmp_path / "store"
    Store(path).close()
    return path


def run(store, argv, capsys):
    rc = cli.main(["--store", str(store), "task", *argv])
    out = capsys.readouterr()
    return rc, (json.loads(out.out) if out.out.strip() else None), out.err


def test_status_is_a_zero_inference_projection_with_truthful_labels(fake, store, capsys):
    rc, out, _ = run(store, ["status", "wo-1", "--since", "7"], capsys)
    assert rc == 0 and out["revision"] == 3 and out["cursor"] == 7 and out["changed_since"] is False
    assert out["surface_model_calls"] == 0 and fake.calls == [("projection", store, "wo-1")]
    support = {c["kind"]: c["support"] for c in out["controls"]}
    assert support["pause"] == "native" and support["cancel"] == "emulated" and support["resume"] == "native"
    assert support["steer"] == "unknown" and support["promote"] == "unknown"  # odd or unreported labels are never upgraded
    assert "PRIVATE" not in json.dumps(out) and out["projection"]["result"]["answer"] == "visible"
    assert "native /side" in out["scope_notice"] and "A01" in out["scope_notice"]
    assert run(store, ["status", "wo-1", "--since", "5"], capsys)[1]["changed_since"] is True


def test_missing_usage_is_unknown_not_zero():
    assert task_cli.usage_view(None)["coverage"] == "unknown" and "not zero" in task_cli.usage_view(None)["note"]
    v = task_cli.usage_view({"coverage": "partial", "calls": 2, "in": 10, "out": None})
    assert v["in"] == 10 and v["out"] == "unknown" and v["cache_read"] == "unknown" and v["unknown_calls"] == "unknown"


def test_public_process_identity_survives_scrubbing():
    assert task_cli.scrub({"start_token": "123", "api_token": "secret", "token": "secret"}) == {"start_token": "123"}


def test_side_cancel_is_labelled_boundary_emulated(fake, store, capsys):
    side = {c["kind"]: c for c in run(store, ["status", "sd-1"], capsys)[1]["controls"]}
    assert "boundary-emulated" in side["cancel"]["note"] and "not a native model abort" in side["cancel"]["note"]
    plain = {c["kind"]: c for c in run(store, ["status", "wo-1"], capsys)[1]["controls"]}
    assert not plain["cancel"]["note"]


def test_typed_commands_build_scoped_requests(fake, store, capsys):
    ev = "a" * 64
    rc, out, _ = run(store, ["ask", "wo-1", "what changed?", "--evidence", f"wo-1/step0/r.txt:{ev}"], capsys)
    req = out["request"]
    assert rc == 0 and req["kind"] == "ask" and req["task_id"] == "wo-1" and req["text"] == "what changed?"
    assert req["evidence"] == [{"ref": "wo-1/step0/r.txt", "sha256": ev}] and req["intent_id"].startswith("i-")
    assert "expected_revision" not in req  # ask binds the snapshot itself; staleness is optional
    for argv, kind in ((["steer", "wo-1", "tighter", "--expected-revision", "3"], "steer"), (["pause", "wo-1", "--expected-revision", "3"], "pause"),
                       (["cancel", "wo-1", "--expected-revision", "3", "--invocation", "inv1", "--turn", "2", "--reason", "x"], "cancel"),
                       (["resume", "wo-1", "--expected-revision", "3", "--pause-intent", "i-held"], "resume"),
                       (["promote", "sd-1", "--into", "wo-1", "--expected-revision", "3", "--evidence", f"sd-1/a:{ev}"], "promote")):
        rc, out, _ = run(store, argv, capsys)
        assert rc == 0 and out["request"]["kind"] == kind and out["result"]["accepted"] is True
    assert fake.calls[-1][2]["destination_task_id"] == "wo-1" and fake.calls[-2][2]["pause_intent_id"] == "i-held"
    with pytest.raises(SystemExit):  # stale-able controls must name the revision they were read at
        cli.main(["--store", str(store), "task", "steer", "wo-1", "x"])


def test_dry_run_validates_and_calls_nothing(fake, store, capsys):
    rc, out, _ = run(store, ["cancel", "wo-1", "--expected-revision", "3", "--dry-run"], capsys)
    assert rc == 0 and out["dry_run"] is True and fake.calls == []


def test_retry_with_same_intent_id_does_not_act_twice(fake, store, capsys):
    argv = ["ask", "wo-1", "again?", "--intent-id", "i-retry1"]
    first, second = run(store, argv, capsys)[1], run(store, argv, capsys)[1]
    assert first["result"].get("deduplicated") is None and second["result"]["deduplicated"] is True and fake.effects == 1
    assert [c[2]["intent_id"] for c in fake.calls if c[0] == "intent"] == ["i-retry1", "i-retry1"]


def test_stale_revision_is_refused_unchanged(fake, store, capsys):
    rc, out, err = run(store, ["steer", "wo-1", "late", "--expected-revision", "2"], capsys)
    assert rc == 2 and "stale revision" in err and fake.effects == 0


def test_generic_intent_file_intake_and_refusals(fake, store, tmp_path, capsys):
    f = tmp_path / "enqueue.json"
    f.write_bytes(b"\xef\xbb\xbf" + json.dumps({"kind": "enqueue", "text": "follow up", "contract": {"goal": "follow up"}, "task_id": "wo-1"}).encode())
    rc, out, _ = run(store, ["intent", "--file", str(f)], capsys)
    assert rc == 0 and out["request"]["intent_id"].startswith("i-") and out["result"]["accepted"] is True
    bad = {"unknown kind": {"kind": "run_now", "task_id": "wo-1"}, "unscoped field": {"kind": "ask", "task_id": "wo-1", "text": "q", "command": "rm"},
           "no revision": {"kind": "cancel", "task_id": "wo-1"}, "bad id": {"kind": "status", "task_id": "../x"},
           "bad evidence": {"kind": "ask", "task_id": "wo-1", "text": "q", "evidence": [{"ref": "a", "sha256": "zz"}]},
           "bool revision": {"kind": "pause", "task_id": "wo-1", "expected_revision": True}}
    before = len(fake.calls)
    for name, request in bad.items():
        f.write_text(json.dumps(request), encoding="utf-8")
        assert run(store, ["intent", "--file", str(f)], capsys)[0] == 2, name
    f.write_text("[1]"); assert run(store, ["intent", "--file", str(f)], capsys)[0] == 2
    f.write_text("x" * (task_cli.MAX_JSON + 1)); assert run(store, ["intent", "--file", str(f)], capsys)[0] == 2
    f.write_bytes(b"\xff\xfe"); assert run(store, ["intent", "--file", str(f)], capsys)[0] == 2
    assert len(fake.calls) == before  # nothing refused ever reached the facade


def test_new_task_and_enqueue_from_files(fake, store, tmp_path, capsys):
    contract = tmp_path / "c.json"; contract.write_text(json.dumps({"objective": "do it"}))
    rc, out, _ = run(store, ["new", "--file", str(contract)], capsys)
    assert rc == 0 and out["request"]["kind"] == "new_task" and out["request"]["contract"] == {"objective": "do it"} and "task_id" not in out["request"]
    rc, out, _ = run(store, ["enqueue", "--file", str(contract), "--task", "wo-1"], capsys)
    assert rc == 0 and out["request"]["kind"] == "enqueue" and out["request"]["task_id"] == "wo-1"


def test_pending_and_bind_are_read_or_provenance_only(fake, store, tmp_path, capsys):
    assert run(store, ["pending"], capsys)[1]["pending"] == [{"task_id": "sd-1", "state": "QUEUED"}]
    proof = tmp_path / "proof.json"; proof.write_text(json.dumps({"thread": "t3-abc", "run": "r1"}))
    rc, out, _ = run(store, ["bind", "wo-1", "--proof", str(proof)], capsys)
    assert rc == 0 and "provenance only" in out["note"] and "no execution or control authority" in out["note"]
    assert fake.calls[-1] == ("bind", store, "wo-1", {"thread": "t3-abc", "run": "r1"})


def test_missing_facade_and_missing_store_refuse_cleanly(store, tmp_path, monkeypatch, capsys):
    import hive
    monkeypatch.delattr(hive, "task_control", raising=False)
    monkeypatch.setitem(sys.modules, "hive.task_control", None)  # not installed
    rc, _, err = run(store, ["status", "wo-1"], capsys)
    assert rc == 2 and "task facade" in err
    ghost = tmp_path / "typo-store"
    assert cli.main(["--store", str(ghost), "task", "pending"]) == 2 and not ghost.exists()  # a typo never creates a fresh store
    ghost.mkdir()
    assert cli.main(["--store", str(ghost), "task", "pending"]) == 2
    assert list(ghost.iterdir()) == []


def test_unknown_task_is_a_refusal_not_a_crash(fake, store, capsys):
    rc, _, err = run(store, ["status", "missing"], capsys)
    assert rc == 2 and "unknown task" in err


FORBIDDEN = {"supervisor", "work_orders", "body_jobs", "source_workflow", "m2_model", "model_dispatch", "resource_leases", "orchestrator",
             "harness_adapter", "harness_bridge", "harness_proxy", "engine_tools", "goal_runner", "side_tasks", "operator_runtime", "bounded",
             "threading", "subprocess", "multiprocessing", "socket", "http", "urllib", "asyncio"}


def test_task_surface_imports_no_execution_or_model_module():
    tree = ast.parse(Path(task_cli.__file__).read_text(encoding="utf-8"))
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            names |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            names |= {(n.module or "").split(".")[0]} | {a.name for a in n.names}
    assert not names & FORBIDDEN, names & FORBIDDEN


def test_outputs_and_artifact_commands_serve_only_hash_verified_manifest_files(store, tmp_path, capsys, monkeypatch):
    from hive.storage import Store
    base = store / "workorder" / "wo-9" / "step0"
    base.mkdir(parents=True)
    data = b"result bytes"
    (base / "result.txt").write_bytes(data)
    s = Store(store)
    s.set("workorder/job/wo-9", {"steps": [{"accepted": str(base / "result.txt"), "output_manifest": {"result.txt": hashlib.sha256(data).hexdigest()}}]})
    s.close()
    rc, out, _ = run(store, ["outputs", "wo-9"], capsys)
    assert rc == 0 and out["outputs"][0]["name"] == "step0/result.txt" and out["outputs"][0]["servable"] is True and "path" not in out["outputs"][0]
    dest = tmp_path / "got.txt"
    rc, out, _ = run(store, ["artifact", "wo-9", "step0/result.txt", "--sha256", hashlib.sha256(data).hexdigest(), "--out", str(dest)], capsys)
    assert rc == 0 and dest.read_bytes() == data
    assert run(store, ["artifact", "wo-9", "step0/result.txt", "--out", str(dest)], capsys)[0] == 2  # never overwrites
    assert run(store, ["artifact", "wo-9", "step0/result.txt", "--sha256", "0" * 64, "--out", str(tmp_path / "x")], capsys)[0] == 2
    assert run(store, ["artifact", "wo-9", "../../secret", "--out", str(tmp_path / "y")], capsys)[0] == 2


def test_existing_commands_and_console_flags_still_parse(tmp_path, monkeypatch, capsys):
    p = cli.parser()
    assert p.parse_args(["work", "status"]).command == "work" and p.parse_args(["job", "status"]).command == "job"
    assert p.parse_args(["console", "--allowed-root", "x"]).canonical is False and p.parse_args(["console", "--canonical"]).canonical is True
    seen = []
    import hive.console as console
    monkeypatch.setattr(console, "serve_console", lambda store, **kw: seen.append((store, kw)))
    assert cli.main(["--store", str(tmp_path), "console", "--allowed-root", str(tmp_path / "in")]) == 0
    assert cli.main(["--store", str(tmp_path), "console", "--canonical"]) == 0
    assert seen[0][1]["canonical"] is False and seen[0][1]["allowed_root"] == str(tmp_path / "in")
    assert seen[1][1]["canonical"] is True and seen[1][1]["allowed_root"] is None
