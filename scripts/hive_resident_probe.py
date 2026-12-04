"""Measure explicitly admitted resident inference through HIVE, with no model swaps."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import threading
import time

from hive import local_profile as LP, m2_model as M, resource_leases as R
from hive_model_probe import CASES


def write(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def run(store, output, run_id):
    output.mkdir(parents=True, exist_ok=False)
    models = ["ornith-1.0-9b", "qwen35-9b-antidoom"]
    schema = {"type": "object", "properties": {"answer": {"type": "integer"}},
              "required": ["answer"], "additionalProperties": False}
    case = next(x for x in CASES if x["name"] == "code-review")
    messages = [{"role": "system", "content": "Solve the stated diagnostic exactly. Return the requested JSON object."},
                {"role": "user", "content": case["prompt"]}]
    report = {"run_id": run_id, "started_at": datetime.now(timezone.utc).isoformat(),
              "commit": subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip(),
              "source_sha256": {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in
                                [Path("src/hive/resource_leases.py"), Path("src/hive/m2_model.py")]},
              "scope": "Scored diagnostics, not delivered jobs or GPU kernel profiling", "calls": []}
    start, stop = time.monotonic(), threading.Event()
    write(output / "report.json", report)
    trial = R.enable_resident_trial(store, run_id, models, 600,
        "Ian's HIVE four-hour directive: measured concurrent installed small-model inference with physical headroom and canonical accounting",
        sdk_root="C:/hive-tools")
    write(output / "trial.json", trial)

    def sample():
        while not stop.is_set():
            row = {"offset_s": round(time.monotonic() - start, 4)}
            try:
                state = R.status(store)
                row.update(resources=LP.measure(store), live_leases=state["live_leases"],
                           ordinary_eligibility=R.eligible(store, 1, 1, 1, category="local_inference"),
                           loaded=json.loads(subprocess.run([str(Path.home() / ".lmstudio/bin/lms.exe"), "ps", "--json"],
                               capture_output=True, text=True, check=True, timeout=10).stdout))
            except Exception as exc:
                row["error"] = f"{type(exc).__name__}: {exc}"
            with (output / "telemetry.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(row, allow_nan=False) + "\n")
            stop.wait(.2)

    observer = threading.Thread(target=sample, daemon=True)
    observer.start()
    def call(model, phase, index, barrier=None):
        if barrier:
            barrier.wait(timeout=10)
        row = {"model": model, "phase": phase, "index": index, "started_offset_s": time.monotonic() - start}
        try:
            result = M.source_call(store, output / "gateway" / f"{phase}-{index}-{models.index(model)}", messages,
                f"resident:{run_id}:{phase}:{index}:{model}", 20261204, out_limit=1024, timeout_s=120,
                backend=model, response_schema=schema, collect_stats=True, resident_trial_id=run_id)
            row["result"] = result
            row["passed"] = result["status"] == "ok" and json.loads(result["content"]) == {"answer": case["answer"]}
        except Exception as exc:
            row.update(passed=False, error=f"{type(exc).__name__}: {exc}")
        row["finished_offset_s"] = time.monotonic() - start
        row["wall_s"] = row["finished_offset_s"] - row["started_offset_s"]
        return row

    try:
        for model in models:
            report["calls"].append(call(model, "serial", 0))
        write(output / "report.json", report)
        for index in range(3):
            barrier = threading.Barrier(2)
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(call, model, "parallel", index, barrier) for model in models]
                rows = [future.result() for future in futures]
            report["calls"].extend(rows)
            write(output / "report.json", report)
            print(json.dumps({"pair": index, "passed": [r["passed"] for r in rows],
                              "wall_s": [round(r["wall_s"], 3) for r in rows]}), flush=True)
            if any("error" in r for r in rows):
                break  # Investigate an actual failure before any repeated call.
        report["context_refusal"] = {"attempted": True}
        oversized = [{"role": "user", "content": "context data " * 730}]
        bound = M.prompt_bound(oversized, schema)
        assert bound <= 4096 and bound + 1024 > 4096, bound
        try:
            M.source_call(store, output / "context-refusal", oversized, f"resident:{run_id}:context-refusal", 20261204,
                          out_limit=1024, timeout_s=120, backend=models[0], response_schema=schema, resident_trial_id=run_id)
            report["context_refusal"].update(passed=False, reason="unexpectedly admitted oversized complete context")
        except R.Refused as exc:
            report["context_refusal"].update(passed=True, reason=str(exc), prompt_bound=bound, output_limit=1024)
    finally:
        stop.set()
        observer.join(timeout=15)
        report["disabled_trial"] = R.disable_resident_trial(store, run_id, "bounded resident measurement completed; ordinary exclusive admission retained")
        report["final_resources"] = R.status(store)
        report["elapsed_s"] = time.monotonic() - start
        write(output / "report.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    run(args.store, args.out, args.run_id)
