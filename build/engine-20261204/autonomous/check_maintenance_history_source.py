"""Independent executable behavioral oracle; no models, services or canonical stores.

Usage: python check_maintenance_history_source.py REPOSITORY [--supervisor-file FILE]
The override verifies the exact historical target module with the same fixture
dependencies. Normal source-job checks import only the supplied candidate tree.
History may use any durable path below supervisor/maintenance/; exact snapshots,
not an append algorithm or a particular array shape, are the acceptance rule.
"""
import argparse
import ast
from contextlib import ExitStack, nullcontext
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

args = argparse.ArgumentParser()
args.add_argument("repository", type=Path)
args.add_argument("--supervisor-file", type=Path)
opts = args.parse_args()
sys.path.insert(0, str(opts.repository.resolve() / "src"))
from hive import composition_maintenance as CM, maintenance as M
from hive.storage import Store
if opts.supervisor_file:
    spec = importlib.util.spec_from_file_location("hive._history_target", opts.supervisor_file)
    S = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(S)
else:
    from hive import supervisor as S


class Clock:
    def __init__(self): self.value = 100.0
    def __call__(self):
        self.value += .25
        return self.value


def records(store):
    return {key: json.loads(value) for key, value in store.db.execute(
        "SELECT key,value FROM kv WHERE key LIKE 'supervisor/maintenance/%' ORDER BY key")}


def contains(value, wanted):
    if value == wanted: return True
    if isinstance(value, dict): return any(contains(v, wanted) for v in value.values())
    if isinstance(value, list): return any(contains(v, wanted) for v in value)
    return False


def preserved(store, wanted):
    paths = [key for key, value in records(store).items() if contains(value, wanted)]
    assert paths, f"exact {wanted['state']} snapshot was lost when cadence slot {wanted['n']} was reused"
    return paths


def repeated_yield(root):
    sv = S.Supervisor(root, clock=Clock())
    try:
        sv.s.set(S.EPI, [{"job_id": f"finished-{i}"} for i in range(S.EVERY_N)])
        assert sv.maintenance_due(), "fixture must make cadence due"
        sv._hold()
        with patch.object(CM, "run_cycle", return_value={"yielded": True, "opaque_evidence": {"receipt": ["a", 1, None]}}):
            first = sv.maintenance()
        before = records(sv.s)
        original_set = sv.s.set
        def fail_start(key, value):
            if key.startswith("supervisor/maintenance/") and isinstance(value, dict) and value.get("state") == "MAINTENANCE":
                raise OSError("injected failure before replacement write")
            return original_set(key, value)
        with patch.object(sv.s, "set", side_effect=fail_start):
            try: sv.maintenance()
            except OSError: pass
            else: raise AssertionError("replacement fault was not exercised")
        assert records(sv.s) == before, "failed replacement left partial history writes outside the transaction"
        with patch.object(CM, "run_cycle", return_value={"yielded": True, "opaque_evidence": {"receipt": ["b", 2, False]}}):
            second = sv.maintenance()
        assert first["state"] == second["state"] == "YIELDED"
        assert first["n"] == second["n"] == 1
        assert sv.s.get(S.MAINT)["n"] == 0 and sv.maintenance_due(), "yield advanced cadence"
        with patch.object(CM, "run_cycle", return_value=None):
            completed = sv.maintenance()
        assert completed["state"] == "COMPLETE" and completed["n"] == 1
        assert sv.s.get(S.MAINT)["n"] == 1 and not sv.maintenance_due(), "completion did not advance original cadence"
        sv.close()
        sv = None
        reopened = Store(root)
        try:
            return {"first": preserved(reopened, first), "second": preserved(reopened, second),
                    "completed": preserved(reopened, completed)}
        finally: reopened.close()
    finally:
        if sv is not None: sv.close()


def interrupted_and_fenced(root):
    sv = S.Supervisor(root, clock=Clock())
    def crash(*a): raise KeyboardInterrupt("simulated owner loss, no real worker")
    try:
        sv._hold()
        with patch.object(CM, "run_cycle", side_effect=crash):
            try: sv.maintenance()
            except KeyboardInterrupt: pass
            else: raise AssertionError("fixture failed to interrupt the unit")
        before = records(sv.s)
        interrupted = next(v for v in before.values() if isinstance(v, dict) and v.get("state") == "MAINTENANCE")
        sv.s.set(S.INST, {"owner": "independent replacement"})
        try: sv.maintenance()
        except S.Stale: pass
        else: raise AssertionError("displaced owner wrote maintenance history")
        assert records(sv.s) == before, "displaced owner changed records/history"
        sv.s.set(S.INST, {"owner": sv.owner})
        with patch.object(CM, "run_cycle", return_value=None):
            completed = sv.maintenance()
        assert completed["n"] == interrupted["n"] == 1 and completed["state"] == "COMPLETE"
        assert sv.s.get(S.MAINT)["n"] == 1
        sv.close()
        sv = None
        reopened = Store(root)
        try: return {"interrupted": preserved(reopened, interrupted), "completed": preserved(reopened, completed)}
        finally: reopened.close()
    finally:
        if sv is not None: sv.close()


def maintenance_boundary():
    baseline = Path(__file__).with_name("maintenance-history-ce512f7-supervisor.py")
    candidate = opts.supervisor_file or opts.repository.resolve() / "src/hive/supervisor.py"
    def outside(path):
        module = ast.parse(path.read_text(encoding="utf-8"))
        for item in module.body:
            if isinstance(item, ast.ClassDef) and item.name == "Supervisor":
                item.body = [node for node in item.body if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or node.name != "_maintenance"]
        return ast.dump(module, include_attributes=False)
    assert outside(candidate) == outside(baseline), "source changed outside Supervisor._maintenance"
    return {"scope": "only Supervisor._maintenance may change"}


results = []
try: results.append({"case": "source-boundary", "passed": True, "detail": maintenance_boundary()})
except Exception as exc: results.append({"case": "source-boundary", "passed": False, "error": f"{type(exc).__name__}: {exc}"})
with ExitStack() as seams, tempfile.TemporaryDirectory(prefix="hive-independent-history-") as folder:
    # These are the project's existing fixture seams: only deterministic local
    # unit returns are substituted, and actual Store/transactions/fencing run.
    seams.enter_context(patch.object(S.Supervisor, "_queue_waiting", return_value=False))
    seams.enter_context(patch.object(CM, "episodes", return_value=[]))
    seams.enter_context(patch.object(M, "run_cycle", return_value={"decision": "fixture completed", "proof": {"kept": True}}))
    from hive import resource_leases as R
    seams.enter_context(patch.object(R, "background_work", side_effect=nullcontext))
    for name, check in (("repeated-yield-durable-cadence", repeated_yield), ("interrupted-durable-owner-fence", interrupted_and_fenced)):
        try: results.append({"case": name, "passed": True, "durable_paths": check(Path(folder) / name)})
        except Exception as exc: results.append({"case": name, "passed": False, "error": f"{type(exc).__name__}: {exc}"})
passed = all(row["passed"] for row in results)
print(json.dumps({"passed": passed, "cases": results, "history_scope": "supervisor/maintenance/", "native_calls": 0, "canonical_store_writes": 0}, indent=2))
sys.exit(0 if passed else 1)
