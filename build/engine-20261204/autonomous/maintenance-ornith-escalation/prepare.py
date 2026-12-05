"""Prepare evidence only: never submit jobs, open a Store, or invoke a model."""
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
AUTONOMOUS = HERE.parent
SOURCE = AUTONOMOUS / "maintenance-history-gpt-counterexample.contract.json"
CHECKER = AUTONOMOUS / "check_maintenance_history_source.py"
BASELINE = AUTONOMOUS / "maintenance-history-ce512f7-supervisor.py"
SUBMISSION = AUTONOMOUS / "maintenance-history-gpt-counterexample-submission.json"
OUTCOME = AUTONOMOUS / "maintenance-history-gpt-counterexample-current.json"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def changes(left, right, path=""):
    if isinstance(left, dict) and isinstance(right, dict):
        assert left.keys() == right.keys(), f"keys changed at {path}"
        return [row for key in left for row in changes(left[key], right[key], path + "/" + key)]
    if isinstance(left, list) and isinstance(right, list):
        assert len(left) == len(right), f"length changed at {path}"
        return [row for i, (a, b) in enumerate(zip(left, right)) for row in changes(a, b, path + "/" + str(i))]
    return [] if left == right else [{"path": path, "before": left, "after": right}]


original = json.loads(SOURCE.read_text(encoding="utf-8"))
submission = json.loads(SUBMISSION.read_text(encoding="utf-8"))
outcome = json.loads(OUTCOME.read_text(encoding="utf-8"))
digest = hashlib.sha256(canonical(original).encode("utf-8")).hexdigest()
assert submission["job_id"] == outcome["job_id"] == "sj-" + digest[:12] == "sj-f3b2b87dfb69"
assert submission["contract_ref"] == "artifacts/" + digest + ".json"
assert CHECKER == Path(original["checks"][0]["argv"][1])
assert sha(CHECKER) == "cce8a5c2b1f5967c26cb19278180b5370953f89c2f523ee5357cd39f9bc817e0"
assert sha(BASELINE) == "2458bcccf6943087690bc191eedfdbe127d5aa5791099266ec4077b76c4118b5"

candidate = deepcopy(original)
candidate["backend"] = "ornith-1.0-9b"
diff = changes(original, candidate)
assert diff == [{"path": "/backend", "before": "openai/gpt-oss-20b", "after": "ornith-1.0-9b"}]
sys.path.insert(0, str(ROOT / "src"))
from hive.source_workflow import contract_problems
assert not contract_problems(candidate), contract_problems(candidate)

HERE.mkdir(parents=True, exist_ok=True)
for source, name in ((SOURCE, "original-gpt.contract.json"), (CHECKER, CHECKER.name), (BASELINE, BASELINE.name),
                     (SUBMISSION, "gpt-submission.frozen.json"), (OUTCOME, "gpt-outcome.frozen.json")):
    shutil.copyfile(source, HERE / name)
target = HERE / "ornith.contract.json"
target.write_text(json.dumps(candidate, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
assert changes(json.loads((HERE / "original-gpt.contract.json").read_text(encoding="utf-8")),
               json.loads(target.read_text(encoding="utf-8"))) == diff
record = {
    "prepared_at": datetime.now(timezone.utc).isoformat(),
    "status": "PREPARED_NOT_SUBMITTED", "submitted": False,
    "classification": "exposed debugging case; operator-selected fallback; no automatic arbiter or held-out quality claim",
    "original_job": submission["job_id"], "original_contract_ref": submission["contract_ref"],
    "original_contract_canonical_sha256": digest,
    "proposed_contract_canonical_sha256": hashlib.sha256(canonical(candidate).encode("utf-8")).hexdigest(),
    "field_diff": diff, "only_backend_changed": True, "contract_problems": [],
    "checker_path_preserved": str(CHECKER), "checker_sha256": sha(CHECKER),
    "frozen_checker_sha256": sha(HERE / CHECKER.name), "baseline_sha256": sha(BASELINE),
    "limits_preserved": candidate["limits"], "base_preserved": candidate["repository"],
    "gpt_observed_state": outcome["state"], "gpt_observed_usage": outcome["usage"],
    "gpt_last_diagnostic": outcome["last_diag"],
    "native_calls": 0, "model_calls": 0, "canonical_store_access": False,
    "files": {p.name: sha(p) for p in HERE.iterdir() if p.is_file() and p.name != "verification.json"},
}
(HERE / "verification.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print(json.dumps({key: record[key] for key in ("status", "field_diff", "checker_sha256", "contract_problems")}, indent=2))
