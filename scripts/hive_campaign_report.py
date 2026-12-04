"""Normalize saved and live HIVE campaign evidence into portable JSON/JSONL.

The optional --store path uses only public read APIs (work-order inspect/list
and source-workflow get/list). Usage totals come from one canonical job record
per ID. Composition and gateway per-call statistics are supplemental, kept
separate so the same tokens are never added twice.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys


TERMINAL = {"VERIFIED", "BLOCKED", "FAILED", "DELIVERED", "ROLLED_BACK", "STOPPED"}


def known_totals(rows, fields):
    """Return null-safe totals without treating unavailable fields as zero."""
    result = {}
    for field in fields:
        values = [row.get(field) for row in rows]
        known = [value for value in values if isinstance(value, (int, float)) and not isinstance(value, bool)]
        missing = len(values) - len(known)
        subtotal = sum(known) if known else 0
        result[field] = {
            "total": subtotal if not missing else None,
            "known_only_subtotal": subtotal,
            "known_count": len(known),
            "missing_count": missing,
            "contributor_count": len(values),
        }
    return result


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
            for line_number, line in enumerate(stream, 1):
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except OSError:
        pass
    return rows


def unwrap_job(value):
    """Support inspect output, campaign job rows, and transfer {job: ...} receipts."""
    if not isinstance(value, dict):
        return None
    for key in ("job", "result", "status", "final"):
        child = value.get(key)
        if isinstance(child, dict) and child.get("job_id"):
            return child
    if value.get("job_id"):
        return value
    return None


def attempt_rows(job):
    rows = []
    steps = job.get("steps") or []
    if isinstance(steps, dict):
        steps = [dict(value, step_name=name) if isinstance(value, dict) else {"step_name": name}
                 for name, value in steps.items()]
    if not isinstance(steps, list):
        return rows
    for step_index, step in enumerate(steps):
        if not isinstance(step, dict):
            continue
        attempts = step.get("attempts") or []
        if not isinstance(attempts, list):
            continue
        for attempt_index, attempt in enumerate(attempts, 1):
            if not isinstance(attempt, dict):
                continue
            observation = attempt.get("observation")
            if not isinstance(observation, dict):
                observation = {}
            rows.append({"step_index": step_index, "step_name": step.get("step_name"),
                         "capability": step.get("capability"), "attempt_index": attempt_index,
                         "action": attempt.get("action"), "state": attempt.get("state"),
                         "verifier_ok": observation.get("ok"), "discrepancy": observation.get("discrepancy"),
                         "observation": observation, "observation_ref": attempt.get("observation_ref"),
                         "artifact": attempt.get("artifact"), "artifact_hashes": attempt.get("artifact_hashes") or {}})
    return rows


def call_stats(job):
    composition = job.get("composition") if isinstance(job.get("composition"), dict) else {}
    calls = composition.get("calls") if isinstance(composition.get("calls"), dict) else {}
    result = []
    for name, call in calls.items():
        if not isinstance(call, dict):
            continue
        usage = call.get("usage") if isinstance(call.get("usage"), dict) else {}
        prompt_details = usage.get("prompt_tokens_details") if isinstance(usage.get("prompt_tokens_details"), dict) else {}
        cached_tokens = usage.get("cached_tokens")
        if cached_tokens is None:
            cached_tokens = prompt_details.get("cached_tokens")
        result.append({"call_key": name, "state": call.get("state"), "lease": call.get("lease"),
                       "provider_request_id": call.get("provider_request_id"),
                       "prompt_tokens": usage.get("prompt_tokens"),
                       "completion_tokens": usage.get("completion_tokens"),
                       "total_tokens": usage.get("total_tokens"),
                       "cached_tokens": cached_tokens,
                       "cache_creation_input_tokens": usage.get("cache_creation_input_tokens"),
                       "active_s": call.get("active_s"), "wall_s": call.get("wall_s"),
                       "measurement_source": "HIVE per-call composition receipt"})
    return result


def rank_job(job, source_kind, mtime=0):
    attempts = attempt_rows(job)
    hist = job.get("history") if isinstance(job.get("history"), list) else []
    terminal = job.get("state") in TERMINAL or job.get("outcome") in TERMINAL
    # A current public API snapshot is authoritative even if it is RUNNING and
    # an older saved receipt for the same ID is terminal. Keep the latter in
    # observations/failure history, but never select it as the current state.
    canonical = int(source_kind in ("work_order_api", "source_workflow_api"))
    return (canonical, int(terminal), int(bool(attempts)), len(attempts), len(hist), mtime)


def attempt_identity(attempt):
    """Stable across receipt refreshes whose observation_ref changes by state."""
    return (attempt.get("step_index"), attempt.get("attempt_index"),
            attempt.get("artifact"), attempt.get("action"))


def attempt_version_key(attempt):
    # Within one source tier prefer a terminal attempt receipt to a transient
    # RUNNING one, then retain deterministic state/observation ordering.
    state = str(attempt.get("state") or "")
    terminal = int(state not in ("", "QUEUED", "RUNNING", "VERIFYING"))
    return terminal, state, json.dumps(attempt.get("observation") or {}, sort_keys=True, ensure_ascii=False)


def _campaign_observations(roots):
    rows = []
    for root in roots:
        for path in root.rglob("campaign.json"):
            try:
                campaign = load_json(path)
            except (OSError, ValueError, UnicodeError):
                continue
            jobs = campaign.get("jobs")
            if isinstance(jobs, list):
                items = jobs
            elif isinstance(jobs, dict):
                items = []
                for key, value in jobs.items():
                    if isinstance(value, dict):
                        items.append({"case": key, **value})
                    elif isinstance(value, str):
                        items.append({"case": key, "job_id": value,
                                      "state": (campaign.get("terminal_summary") or {}).get(key)})
            else:
                items = []
            for item in items:
                if isinstance(item, dict) and item.get("job_id"):
                    rows.append({"job_id": item["job_id"], "campaign_file": str(path), "campaign": campaign,
                                 "receipt": item})
    return rows


def _saved_receipts(roots):
    candidates = []
    for root in roots:
        candidates.extend(root.rglob("*.stdout.json"))
        candidates.extend(root.rglob("*.job.json"))
        candidates.extend(root.rglob("job-*-final.json"))
        candidates.extend(root.rglob("job-*-submitted.json"))
        for evidence_dir in (p for p in root.rglob("evidence") if p.is_dir()):
            candidates.extend(evidence_dir.rglob("*.json"))
    # Keep only job-relevant records; preserve each distinct receipt location.
    rows = []
    seen = set()
    for path in candidates:
        try:
            value = load_json(path)
        except (OSError, ValueError, UnicodeError):
            continue
        job = unwrap_job(value)
        if not job:
            continue
        key = (job.get("job_id"), str(path.resolve()))
        if key in seen:
            continue
        seen.add(key)
        rows.append((job, str(path), "saved_receipt", value))
    return rows


def _store_receipts(store_root: Path, since: str | None, job_ids: list[str]):
    """Read work-order/source-workflow jobs via documented public module APIs only."""
    if not since and not job_ids:
        raise ValueError("--store requires --since or at least one --job-id to bound the read")
    from hive import work_orders as W, source_workflow as SW
    selected = []
    cutoff = parse_time(since) if since else None
    if since and cutoff is None:
        raise ValueError("--since must be an ISO-8601 timestamp")
    wanted = set(job_ids)
    for stub in W.list_jobs(store_root):
        jid = stub.get("job_id")
        if wanted and jid not in wanted:
            continue
        job = W.inspect(store_root, jid)
        created = parse_time(job.get("created_at"))
        if cutoff is not None and (created is None or created < cutoff) and jid not in wanted:
            continue
        selected.append((job, f"HIVE work_orders.inspect({jid})", "work_order_api", job))
    for stub in SW.list_jobs(store_root):
        jid = stub.get("job_id")
        if wanted and jid not in wanted:
            continue
        job = SW.get_job(store_root, jid)
        created = parse_time(job.get("created_at"))
        if cutoff is not None and (created is None or created < cutoff) and jid not in wanted:
            continue
        selected.append((job, f"HIVE source_workflow.get_job({jid})", "source_workflow_api", job))
    return selected


def _gateway_calls(roots, since):
    cutoff = parse_time(since) if since else None
    records, seen = [], set()
    for root in roots:
        for path in root.rglob("model_calls.jsonl"):
            for row in read_jsonl(path):
                ts = parse_time(row.get("ts"))
                if cutoff is not None and (ts is None or ts < cutoff):
                    continue
                request_id = row.get("provider_request_id") or row.get("request_sha256")
                key = (str(path.resolve()), request_id or row.get("run_id"), row.get("attempt"), row.get("ts"))
                if key in seen:
                    continue
                seen.add(key)
                usage = row.get("usage") if isinstance(row.get("usage"), dict) else {}
                stats = row.get("stats") if isinstance(row.get("stats"), dict) else {}
                records.append({"source": str(path), "at": row.get("ts"), "provider_request_id": row.get("provider_request_id"),
                                "run_id": row.get("run_id"), "task_id": row.get("task_id"),
                                "job_id": row.get("job_id"), "campaign": row.get("campaign"),
                                "model": row.get("model"), "status": row.get("status"),
                                "measurement_source": row.get("measurement_source"),
                                "latency_s": row.get("latency_s"), "http_response_wall_s": row.get("http_response_wall_s"),
                                "time_to_first_token_s": stats.get("time_to_first_token"),
                                "generation_s": stats.get("generation_time"), "tokens_per_second": stats.get("tokens_per_second"),
                                "prompt_tokens": usage.get("prompt_tokens"), "completion_tokens": usage.get("completion_tokens"),
                                "total_tokens": usage.get("total_tokens", row.get("tokens")),
                                "cache_count_available": row.get("cache_count_available"),
                                "cache_read_tokens": usage.get("cached_tokens", row.get("cached_read_tokens")),
                                "cache_write_tokens": row.get("cache_write_tokens"),
                                "cost_usd": row.get("cost_usd"),
                                "attribution": "job-linked" if row.get("job_id") else "gateway diagnostic; no HIVE job ID in log"})
    return records


def _memory_samples(roots, since):
    cutoff = parse_time(since) if since else None
    samples, seen = [], set()
    for root in roots:
        paths = set(root.rglob("telemetry.jsonl")) | set(root.rglob("*resources.jsonl")) | set(root.rglob("events.jsonl"))
        for path in paths:
            batch_start = None
            for campaign_path in (path.parent / "campaign.json", path.parent.parent / "campaign.json"):
                if campaign_path.is_file():
                    try:
                        batch_start = parse_time(load_json(campaign_path).get("started_at"))
                    except (OSError, ValueError, UnicodeError):
                        pass
                    if batch_start:
                        break
            for idx, row in enumerate(read_jsonl(path)):
                value = row.get("resources") if isinstance(row.get("resources"), dict) else row
                if not any(key in value for key in ("gpu_used_mib", "gpu_mem_used_mib", "ram_available_mib", "ram_avail_mib")):
                    continue
                at = value.get("at", row.get("at"))
                if isinstance(at, (int, float)):
                    timestamp = float(at)
                else:
                    timestamp = parse_time(at)
                if timestamp is None and isinstance(row.get("offset_s"), (int, float)) and batch_start is not None:
                    timestamp = batch_start + row["offset_s"]
                if cutoff is not None and (timestamp is None or timestamp < cutoff):
                    continue
                key = (str(path.resolve()), row.get("seq", idx), timestamp)
                if key in seen:
                    continue
                seen.add(key)
                samples.append({"source": str(path), "at": datetime.fromtimestamp(timestamp, timezone.utc).isoformat() if timestamp else None,
                                "gpu_total_mib": value.get("gpu_total_mib", value.get("gpu_mem_total_mib")),
                                "gpu_used_mib": value.get("gpu_used_mib", value.get("gpu_mem_used_mib")),
                                "gpu_free_mib": value.get("gpu_free_mib", value.get("gpu_mem_free_mib")),
                                "ram_available_mib": value.get("ram_available_mib", value.get("ram_avail_mib")),
                                "disk_free_mib": value.get("disk_free_mib"), "obs_running": value.get("obs_running")})
    return samples


def _background_maintenance_events(roots):
    """Keep supervisor maintenance receipts out of work-order/job totals."""
    records = []
    seen = set()
    for root in roots:
        paths = set(root.rglob("supervisor-stop-wait.json")) | set(root.rglob("idle-yield.json"))
        for path in sorted(paths):
            try:
                receipt = load_json(path)
            except (OSError, ValueError, UnicodeError):
                continue
            source = str(path.resolve())
            if path.name == "supervisor-stop-wait.json":
                maintenance = receipt.get("active_maintenance")
                acquisition = ((maintenance or {}).get("result") or {}).get("acquisition")
                if not isinstance(acquisition, dict):
                    continue
                key = (source, (maintenance or {}).get("started_at"), acquisition.get("improvement_id"), acquisition.get("capability"))
                if key in seen:
                    continue
                seen.add(key)
                cost = acquisition.get("cost") if isinstance(acquisition.get("cost"), dict) else {}
                records.append({"kind": "maintenance_acquisition", "source": source,
                                "state": acquisition.get("state"), "capability": acquisition.get("capability"),
                                "started_at": (maintenance or {}).get("started_at"),
                                "finished_at": (maintenance or {}).get("finished_at"),
                                "model_calls": cost.get("calls"), "container_runs": cost.get("container_runs"),
                                "wall_s": cost.get("wall_s"), "cost_usd": None,
                                "useful_work_verification": "not a work-order or source-delivery verifier result"})
            elif path.name == "idle-yield.json":
                maintenance = ((receipt.get("idle_api_result") or {}).get("maintenance"))
                if not isinstance(maintenance, dict):
                    continue
                incoming = receipt.get("incoming_job") if isinstance(receipt.get("incoming_job"), dict) else {}
                post = receipt.get("job_after_cycle") if isinstance(receipt.get("job_after_cycle"), dict) else {}
                key = (source, maintenance.get("started_at"), incoming.get("job_id"))
                if key in seen:
                    continue
                seen.add(key)
                start, finish = parse_time(maintenance.get("started_at")), parse_time(maintenance.get("finished_at"))
                records.append({"kind": "maintenance_yield", "source": source,
                                "state": maintenance.get("state"), "started_at": maintenance.get("started_at"),
                                "finished_at": maintenance.get("finished_at"),
                                "maintenance_elapsed_s": round(finish - start, 3) if start is not None and finish is not None else None,
                                "arrival_to_yield_observed_s": receipt.get("elapsed_s"),
                                "incoming_job_id": incoming.get("job_id"), "incoming_job_state_after_cycle": post.get("state"),
                                "model_calls": None, "cost_usd": None,
                                "useful_work_verification": "incoming job was not terminal in this receipt"})
    return records


def job_outcome_counts(rows):
    states = {s: sum(r.get("state") == s for r in rows)
              for s in sorted({r.get("state") for r in rows if r.get("state")})}
    delivered = states.get("DELIVERED", 0)
    verified = states.get("VERIFIED", 0)
    return {"count": len(rows), "states": states, "verified": verified, "delivered": delivered,
            "terminal_success": verified + delivered, "blocked": states.get("BLOCKED", 0),
            "failed": states.get("FAILED", 0),
            "deduplication": "one summary per job_id; all distinct receipt observations and attempt failures retained"}


def collect(roots, store_root=None, since=None, job_ids=None):
    receipts = _saved_receipts(roots)
    campaign_rows = _campaign_observations(roots)
    cutoff = parse_time(since) if since else None
    wanted = set(job_ids or [])
    if cutoff is not None:
        receipts = [row for row in receipts
                    if row[0].get("job_id") in wanted
                    or (parse_time(row[0].get("created_at")) is not None
                        and parse_time(row[0].get("created_at")) >= cutoff)]
        campaign_rows = [row for row in campaign_rows
                         if row["job_id"] in wanted
                         or (parse_time((row.get("campaign") or {}).get("started_at")) is not None
                             and parse_time((row.get("campaign") or {}).get("started_at")) >= cutoff)]
    if store_root is not None:
        receipts.extend(_store_receipts(store_root, since, job_ids or []))
    jobs = {}
    for job, source, kind, raw in receipts:
        jid = job.get("job_id")
        if not jid:
            continue
        item = jobs.setdefault(jid, {"observations": [], "attempts": {}, "attempt_versions": {},
                                     "attempt_history": {}, "chosen": None, "rank": None,
                                     "campaign_observations": []})
        observation = {"source": source, "source_kind": kind, "state": job.get("state"),
                       "outcome": job.get("outcome"), "created_at": job.get("created_at"),
                       "goal": job.get("goal") or job.get("objective"),
                       "history": job.get("history") or [], "usage": job.get("usage") or {},
                       "raw_observations": []}
        score = rank_job(job, kind, Path(source).stat().st_mtime_ns if kind == "saved_receipt" and Path(source).is_file() else 0)
        for attempt in attempt_rows(job):
            identity = attempt_identity(attempt)
            version_identity = (identity, attempt.get("state"), json.dumps(attempt.get("observation") or {},
                                                                            sort_keys=True, ensure_ascii=False))
            item["attempt_history"].setdefault(version_identity, attempt)
            previous = item["attempt_versions"].get(identity)
            version = (score[0], attempt_version_key(attempt))
            if previous is None or version > previous[0]:
                item["attempt_versions"][identity] = (version, attempt)
                item["attempts"][identity] = attempt
            if attempt.get("observation"):
                observation["raw_observations"].append(attempt["observation"])
        item["observations"].append(observation)
        if item["rank"] is None or score > item["rank"]:
            item["chosen"] = (job, source, kind, raw)
            item["rank"] = score
    for row in campaign_rows:
        if row["job_id"] in jobs:
            jobs[row["job_id"]]["campaign_observations"].append(row)
        else:
            # Campaign-only rows remain visible, but are explicitly partial.
            jobs[row["job_id"]] = {"observations": [], "attempts": {}, "attempt_versions": {},
                                   "attempt_history": {}, "chosen": None, "rank": None,
                                   "campaign_observations": [row]}
    gateway = _gateway_calls(roots, since)
    memory = _memory_samples(roots, since)
    background_maintenance = _background_maintenance_events(roots)
    result = []
    for jid, item in sorted(jobs.items()):
        chosen = item["chosen"]
        if chosen:
            job, source, kind, raw = chosen
            result.append(job_summary(jid, job, source, kind, raw, item))
        else:
            result.append({"job_id": jid, "state": None, "source": None, "campaign_observations": item["campaign_observations"],
                           "attempts": [], "raw_observations": [], "receipt_sources": [], "usage": {}})
    return result, gateway, memory, background_maintenance


def _timestamps(job):
    history = job.get("history") if isinstance(job.get("history"), list) else []
    created = parse_time(job.get("created_at"))
    running = next((parse_time(x.get("at")) for x in history if isinstance(x, dict) and x.get("state") == "RUNNING" and parse_time(x.get("at")) is not None), None)
    terminal = next((parse_time(x.get("at")) for x in reversed(history) if isinstance(x, dict) and x.get("state") in TERMINAL and parse_time(x.get("at")) is not None), None)
    return created, running, terminal


def job_summary(job_id, job, source, source_kind, raw, aggregate):
    usage = job.get("usage") if isinstance(job.get("usage"), dict) else {}
    # Source-workflow counters have different names but the same measured units.
    model_calls = usage.get("model_calls", usage.get("calls"))
    input_tokens = usage.get("input_tokens", usage.get("in"))
    output_tokens = usage.get("output_tokens", usage.get("out"))
    cached = usage.get("cached_tokens")
    campaign_metrics = []
    for item in aggregate["campaign_observations"]:
        receipt = item.get("receipt") or {}
        campaign_metrics.append({k: receipt.get(k) for k in ("state", "duration_s", "end_to_end_s", "queue_wait_s", "attempts", "usage", "blocker", "deduplicated")})
    duration_hint = raw.get("run_wall_s") if isinstance(raw, dict) else None
    if duration_hint is None:
        duration_hint = raw.get("duration_s") if isinstance(raw, dict) else None
    created, running, terminal = _timestamps(job)
    duration = terminal - (running or created) if terminal and (running or created) else None
    duration_source = "history_since_running" if terminal and running else "history_since_created" if terminal and created else None
    if duration_hint is not None and job.get("state") in TERMINAL:
        duration, duration_source = duration_hint, "saved_run_wall_or_campaign_duration"
    queue_wait = None
    for metrics in campaign_metrics:
        if isinstance(metrics.get("queue_wait_s"), (int, float)):
            queue_wait = metrics["queue_wait_s"]
    if queue_wait is None and running is not None and created is not None:
        queue_wait = running - created
    composition_calls = call_stats(job)
    source_steps = []
    if isinstance(job.get("steps"), dict):
        for name, step in job["steps"].items():
            if not isinstance(step, dict):
                continue
            receipt = step.get("receipt") if isinstance(step.get("receipt"), dict) else {}
            source_steps.append({"step": name, "state": step.get("state"), "tries": step.get("tries"),
                                "receipt_state": receipt.get("state"), "receipt_hash": receipt.get("sha256") or receipt.get("log_sha256"),
                                "error": step.get("error")})
    attempts = list(aggregate["attempts"].values())
    attempt_history = list(aggregate.get("attempt_history", {}).values())
    failures = [x for x in attempt_history if x.get("verifier_ok") is False or x.get("state") in ("REJECTED", "BLOCKED", "FAILED")]
    return {"job_id": job_id, "state": job.get("state"), "outcome": job.get("outcome"),
            "goal": job.get("goal") or job.get("objective"), "source": source, "source_kind": source_kind,
            "created_at": job.get("created_at"),
            "started_at": datetime.fromtimestamp(running, timezone.utc).isoformat() if running else None,
            "terminal_at": datetime.fromtimestamp(terminal, timezone.utc).isoformat() if terminal else None,
            "duration_s": round(duration, 3) if isinstance(duration, (int, float)) and duration >= 0 else None,
            "duration_source": duration_source, "queue_wait_s": round(queue_wait, 3) if isinstance(queue_wait, (int, float)) and queue_wait >= 0 else None,
            "active_s": usage.get("active_s"), "model_calls": model_calls,
            "input_tokens": input_tokens, "output_tokens": output_tokens, "cache_read_tokens": cached,
            "usage_semantics": "Canonical usage fields counted once per deduplicated job ID; composition/per-call and gateway records are supplemental.",
            "provider_calls": composition_calls,
            "source_workflow_steps": source_steps,
            "campaign_metrics": campaign_metrics,
            "receipt_sources": [o["source"] for o in aggregate["observations"]],
            "receipt_count": len(aggregate["observations"]), "attempt_count": len(attempts),
            "attempt_history_count": len(attempt_history), "failure_count": len(failures),
            "attempts": attempts, "attempt_history": attempt_history, "failure_observations": failures,
            "raw_observations": [o for receipt in aggregate["observations"] for o in receipt["raw_observations"]],
            "state_observations": [{k: o[k] for k in ("source", "source_kind", "state", "outcome", "created_at", "goal", "history", "usage")} for o in aggregate["observations"]],
            "campaign_observations": [{"campaign_file": x.get("campaign_file"), "case": (x.get("receipt") or {}).get("case"),
                                       "receipt": x.get("receipt")} for x in aggregate["campaign_observations"]]}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--root", action="append", type=Path, required=True, help="saved snapshot/evidence directory; repeatable")
    p.add_argument("--store", type=Path, help="optional canonical store; read through public HIVE list/inspect APIs only")
    p.add_argument("--since", help="ISO-8601 inclusive cutoff; required with --store unless using --job-id")
    p.add_argument("--job-id", action="append", default=[], help="explicit work-order or source-job ID; repeatable")
    p.add_argument("--out", required=True, type=Path, help="new JSON report path; sibling .jsonl contains per-job rows")
    args = p.parse_args(argv)
    try:
        rows, gateway, memory, background_maintenance = collect([x.resolve() for x in args.root], args.store.resolve() if args.store else None,
                                                                args.since, args.job_id)
    except (OSError, ValueError, KeyError, RuntimeError, ImportError) as exc:
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}), file=sys.stderr)
        return 2
    durations = [r["duration_s"] for r in rows if isinstance(r.get("duration_s"), (int, float))]
    waits = [r["queue_wait_s"] for r in rows if isinstance(r.get("queue_wait_s"), (int, float))]
    job_counts = job_outcome_counts(rows)
    usage_fields = ("model_calls", "input_tokens", "output_tokens", "cache_read_tokens", "active_s")
    usage = known_totals(rows, usage_fields)
    # Gateway call logs and composition calls remain separate from per-job totals.
    gateway_tokens = known_totals(gateway, ("prompt_tokens", "completion_tokens", "total_tokens", "cache_read_tokens", "cache_write_tokens"))
    gateway_latency = {key: {"n": sum(isinstance(x.get(key), (int, float)) for x in gateway),
                             "median": statistics.median([x[key] for x in gateway if isinstance(x.get(key), (int, float))]) if any(isinstance(x.get(key), (int, float)) for x in gateway) else None,
                             "p95_nearest_rank": percentile([x[key] for x in gateway if isinstance(x.get(key), (int, float))], .95)}
                       for key in ("latency_s", "time_to_first_token_s", "generation_s", "tokens_per_second")}
    gpu_pairs = [(x["gpu_used_mib"], x["gpu_total_mib"]) for x in memory if isinstance(x.get("gpu_used_mib"), (int, float)) and isinstance(x.get("gpu_total_mib"), (int, float))]
    report = {"schema": 4, "generated_at": datetime.now(timezone.utc).isoformat(),
              "classification": "Private local evidence; includes raw goals, observations, local paths, job IDs, and receipt references. Not sanitized for public release.",
              "inputs": [str(x.resolve()) for x in args.root],
              "scope": {"store": str(args.store.resolve()) if args.store else None, "since": args.since, "explicit_job_ids": args.job_id,
                        "store_access": "public read APIs only; no direct SQLite queries" if args.store else "saved receipts only"},
              "jobs": job_counts,
              "background_maintenance": {"count": len(background_maintenance), "events": background_maintenance,
                                          "semantics": "Supervisor maintenance/acquisition receipts are separate events, never work-order/source-job outcomes or usage totals."},
              "work_interpretation": "VERIFIED and DELIVERED are recorded system outcomes, not automatic claims of downstream usefulness. Gateway probe/diagnostic rows are not jobs and stay separate from job counts and usage.",
              "timing": {"duration_s": {"n": len(durations), "median": statistics.median(durations) if durations else None,
                                        "p95_nearest_rank": percentile(durations, .95),
                                        "small_n_caveat": "Descriptive only; p95 is unstable for n < 20." if len(durations) < 20 else None},
                         "queue_wait_s": {"n": len(waits), "median": statistics.median(waits) if waits else None,
                                          "p95_nearest_rank": percentile(waits, .95),
                                          "small_n_caveat": "Descriptive only; p95 is unstable for n < 20." if len(waits) < 20 else None}},
              "per_job_usage_totals": usage,
              "token_semantics": "Per-job totals use one chosen canonical job record per ID. Each metric reports a complete total only when all contributor rows are known; known_only_subtotal is explicitly partial when missing_count > 0. Per-row nulls remain null. Cached input tokens are subsets when present and must not be added to prompt totals.",
              "gateway_per_call_stats": {"count": len(gateway), "attribution": "Only rows with an explicit job_id are attributable; unlinked diagnostics stay separate from job totals.",
                                          "token_totals_supplemental_not_additive": gateway_tokens,
                                          "token_semantics": "Each complete total is null when any gateway row lacks that field; known_only_subtotal is partial and accompanied by known/missing counts.",
                                          "latency_stats": gateway_latency, "calls": gateway},
              "memory": {"samples": len(memory), "peak_gpu_used_mib": max((x["gpu_used_mib"] for x in memory if isinstance(x.get("gpu_used_mib"), (int, float))), default=None),
                         "minimum_gpu_free_mib": min((x["gpu_free_mib"] for x in memory if isinstance(x.get("gpu_free_mib"), (int, float))), default=None),
                         "minimum_ram_available_mib": min((x["ram_available_mib"] for x in memory if isinstance(x.get("ram_available_mib"), (int, float))), default=None),
                         "observations": memory},
              "claim_boundary": "Raw attempts/failures/observations and duplicate receipt locations remain in per-job rows. Gateway fields are an explicit diagnostic allowlist; gateway per-call data is never added to job usage."}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    gateway_out = args.out.with_name(args.out.stem + "-gateway-calls.jsonl")
    if args.out.exists() or args.out.with_suffix(".jsonl").exists() or gateway_out.exists():
        p.error("output or sibling JSONL already exists; choose a new path")
    args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    args.out.with_suffix(".jsonl").write_text("".join(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n" for row in rows), encoding="utf-8")
    gateway_out.write_text("".join(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n" for row in gateway), encoding="utf-8")
    print(json.dumps({"report": str(args.out), "per_job": str(args.out.with_suffix('.jsonl')),
                      "gateway_calls": len(gateway), "memory_samples": len(memory), "jobs": len(rows)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
