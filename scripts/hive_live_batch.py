"""Queue and measure real file tasks using the existing HIVE work-order APIs.

The plan explicitly names owned local inputs. Outputs stay in staging and the
canonical Store. This harness adds no scheduler, service, or memory database.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import threading
import time

from hive import local_profile as LP, work_orders as W
from hive_pressure_campaign import snapshot_source


def write(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def run(store, output, plan, backend, label):
    output.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    report = {"label": label, "started_at": datetime.now(timezone.utc).isoformat(), "backend": backend,
              "commit": subprocess.run(["git", "rev-parse", "HEAD"], text=True, capture_output=True, check=True).stdout.strip(),
              "origin": "owned real source snapshots", "jobs": []}
    for index, item in enumerate(plan):
        dest = output / "inputs" / str(index)
        source = snapshot_source(Path(item["source"]), dest)
        order = {"goal": item.get("goal", "Audit local page and CSS references, then package the exact public files for offline review."),
                 "input": str(dest.resolve()), "save_as": f"{label}-{index}",
                 "steps": [{"capability": "site.audit", "attempts": 3}, {"capability": "site.preview", "attempts": 1}],
                 "composition": {"mode": item.get("mode", "local"), "backend": backend,
                                 "use_memory": item.get("use_memory", True), "collect_stats": True}}
        if item.get("research"):
            order["research_sources"] = item["research"]
            order["composition"]["require_research"] = True
        submitted = time.monotonic()
        job = W.submit(store, order)
        duplicate = W.submit(store, order)
        row = {"job_id": job["job_id"], "source": source, "contract": order,
               "submitted_offset_s": round(submitted - started, 3), "deduplicated": duplicate["job_id"] == job["job_id"]}
        report["jobs"].append(row)
        write(output / f"job-{index}-submitted.json", job)
    write(output / "campaign.json", report)
    stop = threading.Event()
    def sample():
        while not stop.is_set():
            try:
                rows = W.list_jobs(store)
                ids = {x["job_id"] for x in report["jobs"]}
                sample = {"offset_s": round(time.monotonic() - started, 3), "resources": LP.measure(store),
                          "jobs": [x for x in rows if x["job_id"] in ids]}
                with (output / "telemetry.jsonl").open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps(sample) + "\n")
            except Exception as exc:
                with (output / "sampler-errors.txt").open("a", encoding="utf-8") as stream:
                    stream.write(f"{type(exc).__name__}: {exc}\n")
            stop.wait(2)
    sampler = threading.Thread(target=sample, daemon=True)
    sampler.start()
    try:
        for index, row in enumerate(report["jobs"]):
            begin = time.monotonic()
            row["queue_wait_s"] = round(begin - started - row["submitted_offset_s"], 3)
            try:
                job = W.run_job(store, row["job_id"])
                # A background supervisor may own the job; RUNNING is not final.
                while job["state"] not in {"VERIFIED", "BLOCKED", "PAUSED"}:
                    if time.monotonic() - begin > 1800:
                        raise TimeoutError("job has not returned a terminal receipt within its observation window")
                    stop.wait(1)
                    job = W.inspect(store, row["job_id"])
                row.update(state=job["state"], usage=job["usage"], blocker=job.get("blocker"),
                           reuse=job.get("composition", {}).get("reuse"),
                           attempts=sum(len(x["attempts"]) for x in job["steps"]),
                           duration_s=round(time.monotonic() - begin, 3))
                write(output / f"job-{index}-final.json", job)
            except Exception as exc:
                row.update(state="HARNESS_ERROR", error=f"{type(exc).__name__}: {exc}")
            row["end_to_end_s"] = round(time.monotonic() - started - row["submitted_offset_s"], 3)
            write(output / "campaign.json", report)
            print(json.dumps({k: row[k] for k in ("job_id", "state", "queue_wait_s", "end_to_end_s")}), flush=True)
    finally:
        stop.set()
        sampler.join(timeout=10)
    report["elapsed_s"] = round(time.monotonic() - started, 3)
    report["verified"] = sum(x["state"] == "VERIFIED" for x in report["jobs"])
    report["attempted"] = len(report["jobs"])
    report["observed_verified_per_hour"] = round(report["verified"] * 3600 / report["elapsed_s"], 3)
    report["rate_caveat"] = "Short-run observed rate; repeated inputs across batches are not counted as novel useful outputs."
    write(output / "campaign.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--store", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--backend", default="openai/gpt-oss-20b")
    parser.add_argument("--label", required=True)
    args = parser.parse_args()
    run(args.store, args.out, json.loads(args.plan.read_bytes()), args.backend, args.label)
