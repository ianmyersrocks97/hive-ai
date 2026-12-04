"""Aggregate saved HIVE campaign snapshots and telemetry without opening a store."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import statistics
import sys


def load_json(path: Path):
    raw = path.read_bytes()
    encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    return json.loads(raw.decode(encoding))


def parse_time(value):
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def percentile(values, p):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p * len(ordered)) - 1)]


def read_jsonl(path):
    rows = []
    try:
        with path.open(encoding="utf-8-sig") as stream:
            for line in stream:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except OSError:
        pass
    return rows


def job_summary(job, source, cli_rows=()):
    job_id = job.get("job_id")
    history = job.get("history") if isinstance(job.get("history"), list) else []
    created = parse_time(job.get("created_at"))
    terminal_at = next((parse_time(item.get("at")) for item in reversed(history)
                        if isinstance(item, dict) and item.get("state") in ("VERIFIED", "BLOCKED") and parse_time(item.get("at")) is not None), None)
    running_at = next((parse_time(item.get("at")) for item in history
                       if isinstance(item, dict) and item.get("state") == "RUNNING" and parse_time(item.get("at")) is not None), None)
    usage = job.get("usage") if isinstance(job.get("usage"), dict) else {}
    comp_usage = job.get("composition_usage") if isinstance(job.get("composition_usage"), dict) else {}
    calls = usage.get("model_calls")
    if calls is None:
        calls = comp_usage.get("model_calls")
    # Provider token details are represented per call by HIVE; aggregate only
    # fields actually reported and keep cache reads/writes as subsets.
    input_tokens = output_tokens = cache_read = cache_write = 0
    known_input = known_output = known_read = known_write = False
    composition = job.get("composition") if isinstance(job.get("composition"), dict) else {}
    call_records = composition.get("calls") if isinstance(composition.get("calls"), dict) else {}
    for call in call_records.values():
        u = call.get("usage") if isinstance(call, dict) and isinstance(call.get("usage"), dict) else {}
        if isinstance(u.get("prompt_tokens"), (int, float)):
            input_tokens += u["prompt_tokens"]; known_input = True
        if isinstance(u.get("completion_tokens"), (int, float)):
            output_tokens += u["completion_tokens"]; known_output = True
        details = u.get("prompt_tokens_details") or {}
        rd = next((u[k] for k in ("cached_tokens", "cache_read_input_tokens") if isinstance(u.get(k), (int, float))), details.get("cached_tokens"))
        wr = next((u[k] for k in ("cache_creation_input_tokens", "cache_write_tokens") if isinstance(u.get(k), (int, float))), None)
        if isinstance(rd, (int, float)):
            cache_read += rd; known_read = True
        if isinstance(wr, (int, float)):
            cache_write += wr; known_write = True
    if not known_input and isinstance(usage.get("input_tokens"), (int, float)):
        input_tokens = usage["input_tokens"]; known_input = True
    if not known_output and isinstance(usage.get("output_tokens"), (int, float)):
        output_tokens = usage["output_tokens"]; known_output = True
    if not known_read and isinstance(usage.get("cached_tokens"), (int, float)):
        cache_read = usage["cached_tokens"]; known_read = True
    fresh_input = input_tokens - cache_read if known_input and known_read and cache_read <= input_tokens else None
    cli_duration = None
    run_start = None
    submit_at = None
    poll_events = []
    for row in cli_rows:
        args = row.get("argv") or []
        label = row.get("label", "")
        payload = row.get("result") or {}
        matching_id = payload.get("job_id") == job_id or row.get("job_id") == job_id
        if not matching_id:
            continue
        st, fin = parse_time(row.get("started_at")), parse_time(row.get("finished_at"))
        if label.startswith("run:") or ("run" in args and "--job" in args):
            run_start = st if run_start is None else min(run_start, st or run_start)
            if payload.get("state") in ("VERIFIED", "BLOCKED") and isinstance(row.get("elapsed_s"), (int, float)):
                cli_duration = row["elapsed_s"]
        if label.startswith("submit:"):
            submit_at = st
        if row.get("type") == "job_poll" and parse_time(row.get("at")) is not None:
            poll_events.append(row)
    poll_start = next((parse_time(row.get("at")) for row in poll_events if row.get("state") == "RUNNING"), None)
    poll_terminal = next((parse_time(row.get("at")) for row in reversed(poll_events)
                          if row.get("state") in ("VERIFIED", "BLOCKED")), None)
    effective_start = running_at or poll_start
    effective_terminal = terminal_at or poll_terminal
    duration = effective_terminal - (effective_start or created) if effective_terminal and (effective_start or created) else cli_duration
    queue_wait = (effective_start - created if effective_start is not None and created is not None else
                  run_start - submit_at if run_start is not None and submit_at is not None else None)
    state = job.get("state")
    return {"job_id": job_id, "state": state, "source": source, "created_at": job.get("created_at"),
            "started_at": datetime.fromtimestamp(effective_start, timezone.utc).isoformat() if effective_start else None,
            "terminal_at": datetime.fromtimestamp(effective_terminal, timezone.utc).isoformat() if effective_terminal else None,
            "duration_s": round(duration, 3) if duration is not None and duration >= 0 else None,
            "duration_source": "history_since_running" if terminal_at and running_at else
                              "poll_since_running" if poll_terminal and poll_start else
                              "history_since_created" if terminal_at and created else
                              "poll_since_created" if poll_terminal and created else
                              "terminal_run_CLI_elapsed" if cli_duration is not None else None,
            "queue_wait_s": round(queue_wait, 3) if queue_wait is not None and queue_wait >= 0 else None,
            "active_s": usage.get("active_s"), "model_calls": calls,
            "input_tokens": input_tokens if known_input else None,
            "fresh_input_tokens": fresh_input,
            "output_tokens": output_tokens if known_output else None,
            "cache_read_tokens": cache_read if known_read else None,
            "cache_write_tokens": cache_write if known_write else None,
            "usage_source": "composition per-call receipts plus job usage"}


def collect(roots):
    jobs, cli_rows, memory = {}, [], []
    for root in roots:
        if not root.exists():
            continue
        candidates = list(root.glob("*.stdout.json")) + list(root.glob("*.job.json"))
        for evidence_dir in (p for p in root.rglob("evidence") if p.is_dir()):
            candidates.extend(evidence_dir.rglob("*.json"))
        for path in candidates:
            try:
                value = load_json(path)
            except (OSError, ValueError, UnicodeError):
                continue
            job = value.get("result") if isinstance(value, dict) and isinstance(value.get("result"), dict) else value
            if not isinstance(job, dict) or not job.get("job_id") or not job.get("state"):
                continue
            prior = jobs.get(job["job_id"])
            rank = (job.get("state") in ("VERIFIED", "BLOCKED"), path.stat().st_mtime_ns)
            if prior is None or rank > prior[2]:
                jobs[job["job_id"]] = (job, str(path), rank)
        event_paths = list(root.rglob("events.jsonl"))
        for path in event_paths:
            rows = read_jsonl(path)
            cli_rows += [r for r in rows if r.get("type") in ("cli", "job_poll")]
            memory += [r for r in rows if any(k in r for k in ("gpu_mem_used_mib", "ram_avail_mib"))]
        for path in root.rglob("*resources.jsonl"):
            memory += [r for r in read_jsonl(path) if any(k in r for k in ("gpu_mem_used_mib", "ram_avail_mib"))]
    result = [job_summary(j, source, cli_rows) for j, source, _ in jobs.values()]
    return result, memory


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--root", action="append", type=Path, required=True, help="saved snapshot/evidence directory; repeatable")
    p.add_argument("--out", required=True, type=Path, help="new JSON report path; sibling .jsonl contains per-job rows")
    args = p.parse_args(argv)
    rows, samples = collect([x.resolve() for x in args.root])
    durations = [r["duration_s"] for r in rows if isinstance(r["duration_s"], (int, float))]
    waits = [r["queue_wait_s"] for r in rows if isinstance(r["queue_wait_s"], (int, float))]
    states = {s: sum(r["state"] == s for r in rows) for s in sorted({r["state"] for r in rows if r["state"]})}
    gpu_pairs = [(r["gpu_mem_used_mib"], r["gpu_mem_total_mib"]) for r in samples
                 if isinstance(r.get("gpu_mem_used_mib"), (int, float)) and isinstance(r.get("gpu_mem_total_mib"), (int, float))]
    gpu = [used for used, _ in gpu_pairs]
    ram_avail = [r["ram_avail_mib"] for r in samples if isinstance(r.get("ram_avail_mib"), (int, float))]
    report = {"schema": 1, "generated_at": datetime.now(timezone.utc).isoformat(), "inputs": [str(x.resolve()) for x in args.root],
              "jobs": {"count": len(rows), "states": states, "verified": states.get("VERIFIED", 0), "blocked": states.get("BLOCKED", 0)},
              "timing": {"duration_s": {"n": len(durations), "median": statistics.median(durations) if durations else None,
                          "p95_nearest_rank": percentile(durations, .95), "small_n_caveat": "Descriptive only; p95 is unstable for n < 20." if len(durations) < 20 else None},
                         "queue_wait_s": {"n": len(waits), "median": statistics.median(waits) if waits else None,
                                          "p95_nearest_rank": percentile(waits, .95), "small_n_caveat": "Descriptive only; p95 is unstable for n < 20." if len(waits) < 20 else None}},
              "usage": {k: sum(r[k] for r in rows if isinstance(r.get(k), (int, float))) if any(isinstance(r.get(k), (int, float)) for r in rows) else None
                        for k in ("model_calls", "input_tokens", "fresh_input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")},
              "token_semantics": "Input tokens can include cached prompt tokens; fresh input is reported only when cache reads are known and do not exceed input. Cache fields are subsets/details, not additive totals.",
              "memory": {"samples": len(samples), "peak_gpu_used_mib": max(gpu) if gpu else None,
                         "minimum_gpu_free_mib": min((total - used for used, total in gpu_pairs)) if gpu_pairs else None,
                         "minimum_ram_available_mib": min(ram_avail) if ram_avail else None,
                         "source_limit": "Only saved JSON/JSONL telemetry was read; absent fields remain null."},
              "claim_boundary": "No store/database was opened. Missing timing or usage evidence is not inferred."}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    if args.out.exists() or args.out.with_suffix(".jsonl").exists():
        p.error("output or sibling JSONL already exists; choose a new path")
    args.out.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    args.out.with_suffix(".jsonl").write_text("".join(json.dumps(r, allow_nan=False) + "\n" for r in rows), encoding="utf-8")
    print(json.dumps({"report": str(args.out), "per_job": str(args.out.with_suffix('.jsonl')), "jobs": len(rows), "memory_samples": len(samples)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
