"""Read current preservation evidence and admit this small receipt through P01."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

from hive import disk_admission as D, resource_leases as R, work_orders as W
from hive.storage import Store

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
CANONICAL = Path("C:/hive-work/demo/c5d")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    baseline = json.loads((OUT / "p01-source-manifest.json").read_bytes())
    actual = {p: sha(ROOT / p) for p in baseline["source_files"]}
    identity = hashlib.sha256(json.dumps(actual, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    assert actual == baseline["source_files"], "source changed since P01; reconcile before implementation"
    plans = json.loads((OUT / "source-plans.json").read_bytes())
    plan_hashes = {p["name"]: sha(p["path"]) for p in plans["plans"]}
    assert all(plan_hashes[p["name"]] == p["sha256"] for p in plans["plans"])
    binding = json.loads((OUT / "mom-task.acceptance.json").read_bytes())
    assert sha(OUT / binding["order"]) == binding["order_sha256"]
    order = json.loads((OUT / binding["order"]).read_bytes())
    for name, expected in binding["input_manifest"].items():
        path = Path(order["input"]) / name
        assert path.stat().st_size == expected["bytes"] and sha(path) == expected["sha256"]
    preserved = []
    for name in ("artifact-a-v2-inspect.stdout.json", "artifact-b-inspect.stdout.json"):
        previous = json.loads((OUT.parent / name).read_bytes())
        for step in previous["steps"]:
            folder = Path(step["accepted"]).parent
            assert W.manifest(folder) == step["output_manifest"]
            preserved.append({"job_id": previous["job_id"], "accepted": step["accepted"],
                              "manifest_equal": True, "scene_sha256": sha(folder / "scene.blend"),
                              "preview_sha256": sha(folder / "preview.png")})
    s = Store(CANONICAL)
    try:
        resources = R.status(s)
        report = {"at": datetime.now(timezone.utc).isoformat(), "source_tree_sha256": identity,
                  "git_head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                  "source_matches_p01": True, "seven_plan_hashes": plan_hashes,
                  "bound_task_unchanged": True, "accepted_artifacts": preserved,
                  "source_awaiting_check": [jid for jid in s.get("source/jobs", [])
                                            if s.get("source/job/" + jid)["state"] == "AWAITING_CHECK"],
                  "resources": resources, "disk_free_bytes": {p: shutil.disk_usage(p).free for p in ("C:/", "D:/")},
                  "new_storage_plan": {"this_receipt_bytes": 4 << 20,
                                       "focused_test_tmp_allowance_bytes": 128 << 20,
                                       "native_work": "ordinary work-order admission; actual output peak remains to measure",
                                       "heavy_caches_or_model_weights": "none authorized for this phase"}}
        target = OUT / "p02-resume.json"
        lease = D.reserve(s, "cohesive-p02-resume-receipt-v1", [{"path": str(target), "bytes": 4 << 20, "kind": "output", "observe_growth": False}])
        try:
            target.write_text(json.dumps(report, indent=2), encoding="utf-8")
        finally:
            D.release(s, lease["rid"])
        print(json.dumps({"receipt": str(target), "sha256": sha(target), "source_tree_sha256": identity,
                          "disk": resources.get("disk"), "awaiting_check": report["source_awaiting_check"],
                          "disk_free_bytes": report["disk_free_bytes"]}))
    finally:
        s.close()


if __name__ == "__main__":
    main()
