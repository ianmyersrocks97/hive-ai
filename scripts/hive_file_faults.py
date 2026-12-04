"""Exercise missing/changed input and output-name conflicts on designated staging files."""
import argparse
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path

from hive import work_orders as W
from hive_pressure_campaign import snapshot_source


def run(store, output, source):
    output.mkdir(parents=True, exist_ok=False)
    staged = output / "input"
    snapshot = snapshot_source(source, staged)
    base = {"goal": "Verify the supplied owned page in isolated staging.", "input": str(staged.resolve()),
            "steps": [{"capability": "site.preview", "action": "package"}],
            "save_as": output.name + "-collision"}
    result = {"at": datetime.now(timezone.utc).isoformat(), "source": snapshot, "cases": {}}
    missing = deepcopy(base)
    missing["input"] = str(output / "missing")
    try:
        W.submit(store, missing)
        result["cases"]["missing"] = {"passed": False, "reason": "unexpectedly queued"}
    except (ValueError, OSError) as exc:
        result["cases"]["missing"] = {"passed": True, "error": f"{type(exc).__name__}: {exc}"}
    good = W.submit(store, base)
    again = W.submit(store, base)
    good = W.run_job(store, good["job_id"])
    original_flow = W.workflows(store)[base["save_as"]]
    result["cases"]["duplicate"] = {"passed": again["job_id"] == good["job_id"] and good["state"] == "VERIFIED", "job": good}
    collision = deepcopy(base)
    collision["steps"] = [{"capability": "site.audit", "action": "styles"}]
    rejected = W.run_job(store, W.submit(store, collision)["job_id"])
    result["cases"]["workflow_collision"] = {"passed": rejected["state"] == "BLOCKED" and original_flow == W.workflows(store)[base["save_as"]], "job": rejected}
    changed = deepcopy(base)
    changed["save_as"] = output.name + "-changed"
    queued = W.submit(store, changed)
    page = staged / "index.html"
    original = page.read_bytes()
    page.write_bytes(original + b"\n<!-- designated changed-input fault -->\n")
    blocked = W.run_job(store, queued["job_id"])
    result["cases"]["changed_input"] = {"passed": blocked["state"] == "BLOCKED" and "input changed" in blocked.get("blocker", ""), "job": blocked}
    page.write_bytes(original)
    partial_order = deepcopy(base)
    partial_order["save_as"] = output.name + "-artifact-change"
    partial_order["steps"] = [{"capability": "site.audit", "action": "styles"}, {"capability": "site.preview"}]
    partial = W.run_job(store, W.submit(store, partial_order)["job_id"], max_steps=1)
    artifact = Path(partial["steps"][0]["accepted"])
    original_artifact = artifact.read_bytes()
    (output / "pre-tamper-audit.md").write_bytes(original_artifact)
    artifact.write_bytes(original_artifact + b"\nDesignated corruption fault.\n")
    blocked = W.run_job(store, partial["job_id"])
    result["cases"]["changed_completed_artifact"] = {"passed": blocked["state"] == "BLOCKED" and "artifact changed" in blocked.get("blocker", ""), "job": blocked,
                                                       "retained_fault": str(artifact)}
    result["passed"] = all(x["passed"] for x in result["cases"].values())
    (output / "report.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"passed": result["passed"], "cases": {k: x["passed"] for k,x in result["cases"].items()}}))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--store", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--source", type=Path, required=True)
    a = p.parse_args()
    run(a.store, a.out, a.source)
