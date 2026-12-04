"""Prepare and measure a bounded, real-source HIVE sustained workload.

All execution goes through the existing work-order store and supervisor APIs.
The harness never starts/stops a supervisor, calls W.run_job, switches a model,
or fabricates a model result. ``prepare`` is offline/read-only with respect to
HIVE; ``sustain`` and ``idle-yield`` require an explicit ``--execute``.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import threading
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from hive import local_profile as LP, source_workflow as SW, supervisor as SV, work_orders as W  # noqa: E402
from hive.storage import Store, _alive, _lease_alive  # noqa: E402
from hive_pressure_campaign import linked, snapshot_source  # noqa: E402


CANONICAL_STORE = Path("C:/hive-work/demo/c5d")
DEFAULT_SOURCE_ROOT = Path("D:/HIVE-operator-inputs/mom-site/0b3854a")
HOLDOUTS = {"haunt/architecture", "haunt/mechanics", "arcade/tub-flight"}
TERMINAL = {"VERIFIED", "BLOCKED"}
SOURCE_TERMINAL = {"DELIVERED", "FAILED", "BLOCKED", "STOPPED"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def write_json(path: Path, obj: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")


def append_jsonl(path: Path, obj: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n")
        stream.flush()


def iso_epoch(value):
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def is_holdout(rel: str) -> bool:
    rel = rel.casefold().strip("/")
    # Also protect ancestor directories: snapshot_source copies descendants,
    # so a page in ``haunt`` or ``arcade`` would otherwise read holdout files.
    return any(rel == item or rel.startswith(item + "/") or item.startswith(rel + "/")
               for item in HOLDOUTS)


def assert_source_root(root: Path) -> Path:
    actual = root.resolve(strict=True)
    expected = DEFAULT_SOURCE_ROOT.resolve(strict=True)
    if actual != expected:
        raise ValueError(f"source root must be the authorized owned-input root {expected}")
    return actual


def inventory(root: Path) -> list[str]:
    """Find owned root-index pages without descending into the named holdouts."""
    root = assert_source_root(root)
    found = []
    for parent, dirs, _files in os.walk(root, topdown=True, followlinks=False):
        current = Path(parent)
        rel = current.relative_to(root).as_posix()
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and
                         not _is_inside_holdout((rel + "/" if rel != "." else "") + d))
        if rel == "." or _is_inside_holdout(rel) or is_holdout(rel):
            continue
        page = current / "index.html"
        if page.is_file():
            found.append(rel)
    found = sorted(set(found), key=str.casefold)
    # Avoid overlapping source snapshots that would bundle nested pages twice.
    leaves = [rel for rel in found if not any(other.startswith(rel + "/") for other in found)]
    return leaves


def _is_inside_holdout(rel: str) -> bool:
    rel = rel.casefold().strip("/")
    return any(rel == item or rel.startswith(item + "/") for item in HOLDOUTS)


def ensure_new_output(path: Path) -> Path:
    raw = path.absolute()
    if linked(raw):
        raise ValueError("output cannot be a symlink")
    out = raw.resolve()
    canonical = CANONICAL_STORE.resolve(strict=True)
    if out == canonical or out.is_relative_to(canonical) or canonical.is_relative_to(out):
        raise ValueError("evidence output and canonical store must not overlap")
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise ValueError(f"output must be new or empty: {out}")
    out.mkdir(parents=True, exist_ok=True)
    return out


def prepare(out: Path, run_id: str, source_root: Path) -> dict:
    out = ensure_new_output(out)
    root = assert_source_root(source_root)
    sources = inventory(root)
    if not sources:
        raise ValueError("no eligible owned site pages with a root index.html")
    manifest = {"schema": 1, "run_id": run_id, "prepared_at": now(),
                "source_root": str(root), "data_origin": "owned real source directories; snapshot at first scheduled use",
                "eligible_source_directories": sources,
                "excluded_holdout_paths": sorted(HOLDOUTS),
                "snapshot_bounds": {"max_bytes_per_source": 128 << 20, "max_files_per_source": 4096,
                                    "enforced_by": "existing hive_pressure_campaign.snapshot_source/site tools"},
                "scheduler": "Existing canonical HIVE work-order store and existing supervisor only; harness does not start or stop the supervisor.",
                "execution_started": False}
    write_json(out / "prepared.json", manifest)
    return manifest


def open_store_status(store_path: Path) -> dict:
    s = Store(store_path)
    try:
        return SV.supervisor_status(s)
    finally:
        s.close()


def lease_liveness(pid, token, heartbeat_at, stale_s: float, now_s: float | None = None) -> tuple[bool | None, bool]:
    """Return safe process liveness and whether the lease is stale.

    ``storage._alive`` uses OpenProcess/GetExitCodeProcess on Windows. Never
    use ``os.kill(pid, 0)`` here: Windows maps signal 0 to CTRL_C_EVENT, so it
    is not a read-only process-existence probe.
    """
    if not isinstance(pid, int) or pid <= 0:
        return None, False
    alive = _alive(pid)
    is_live_lease = _lease_alive(pid, token, heartbeat_at, time.time() if now_s is None else now_s, stale_s)
    return alive, not is_live_lease


def status_snapshot(store_path: Path, tracked_ids: set[str] | None = None) -> dict:
    orders = W.list_jobs(store_path)
    sources = SW.list_jobs(store_path)
    sup = open_store_status(store_path)
    order_counts = Counter(row.get("state", "UNKNOWN") for row in orders)
    source_counts = Counter(row.get("state", "UNKNOWN") for row in sources)
    active = []
    stale_candidates = []
    for row in orders:
        if row.get("state") not in {"RUNNING", "VERIFYING"}:
            continue
        job = W.inspect(store_path, row["job_id"])
        lease = job.get("lease") or {}
        pid = lease.get("pid")
        alive, stale_lease = lease_liveness(pid, lease.get("token"), lease.get("at"), 1800)
        detail = {"job_id": row["job_id"], "state": row.get("state"), "pid": pid,
                  "process_exists": alive, "lease_alive": not stale_lease if alive is not None else None,
                  "lease_owner": lease.get("owner"), "lease_at": lease.get("at")}
        active.append(detail)
        if stale_lease:
            stale_candidates.append(detail)
    source_active = []
    for row in sources:
        if row.get("state") not in {"RUNNING", "VERIFYING", "APPLYING", "QUEUED"}:
            continue
        job = SW.get_job(store_path, row["job_id"])
        lease = job.get("lease") or {}
        pid = lease.get("pid")
        alive, stale_lease = lease_liveness(pid, lease.get("token"), job.get("heartbeat_at"), 900)
        source_active.append({"job_id": row["job_id"], "state": row.get("state"), "pid": pid,
                              "process_exists": alive, "lease_alive": not stale_lease if alive is not None else None,
                              "lease_owner": lease.get("owner")})
        if row.get("state") in {"RUNNING", "VERIFYING", "APPLYING"} and stale_lease:
            stale_candidates.append(source_active[-1])
    tracked = []
    if tracked_ids:
        for jid in sorted(tracked_ids):
            try:
                job = W.inspect(store_path, jid)
                tracked.append({"job_id": jid, "state": job.get("state")})
            except KeyError:
                tracked.append({"job_id": jid, "state": "MISSING"})
    return {"at": now(), "supervisor": sup,
            "work_order_queue": dict(order_counts), "source_workflow_queue": dict(source_counts),
            "work_order_queue_depth": sum(v for k, v in order_counts.items() if k in {"QUEUED", "WAITING_RESOURCE"}),
            "source_workflow_queue_depth": sum(v for k, v in source_counts.items() if k in {"QUEUED", "WAITING_RESOURCE"}),
            "active_work_order_leases": active, "active_source_workflow_leases": source_active,
            "dead_pid_lease_candidates": stale_candidates,
            "tracked_campaign_jobs": tracked}


def resource_sample(store_path: Path) -> dict:
    try:
        return {"at": now(), "ok": True, "sample": LP.measure(store_path)}
    except Exception as exc:
        return {"at": now(), "ok": False, "error": f"{type(exc).__name__}: {str(exc)[:300]}"}


def artifact_hashes(job: dict) -> list[dict]:
    rows = []
    for step_index, step in enumerate(job.get("steps") or []):
        for attempt_index, attempt in enumerate(step.get("attempts") or [], 1):
            artifact = attempt.get("artifact")
            if not artifact:
                continue
            path = Path(artifact)
            digest, size = None, None
            if path.is_file():
                h = hashlib.sha256()
                size = 0
                with path.open("rb") as stream:
                    for block in iter(lambda: stream.read(1024 * 1024), b""):
                        h.update(block)
                        size += len(block)
                digest = h.hexdigest()
            rows.append({"step_index": step_index, "attempt_index": attempt_index,
                         "artifact": str(path), "exists": digest is not None,
                         "bytes": size, "sha256": digest,
                         "verifier": attempt.get("observation")})
    return rows


def summarize_job(store_path: Path, jid: str) -> dict:
    job = W.inspect(store_path, jid)
    history = job.get("history") or []
    created = iso_epoch(job.get("created_at"))
    started = next((iso_epoch(row.get("at")) for row in history if row.get("state") == "RUNNING" and iso_epoch(row.get("at")) is not None), None)
    terminal = next((iso_epoch(row.get("at")) for row in reversed(history) if row.get("state") in TERMINAL and iso_epoch(row.get("at")) is not None), None)
    queue_wait = started - created if started is not None and created is not None else None
    duration = terminal - started if terminal is not None and started is not None else None
    comp = job.get("composition") if isinstance(job.get("composition"), dict) else {}
    attempt_rows = []
    for step_index, step in enumerate(job.get("steps") or []):
        for attempt_index, attempt in enumerate(step.get("attempts") or [], 1):
            attempt_rows.append({"step_index": step_index, "capability": step.get("capability"),
                                 "attempt_index": attempt_index, "action": attempt.get("action"),
                                 "state": attempt.get("state"), "observation": attempt.get("observation"),
                                 "observation_ref": attempt.get("observation_ref"),
                                 "artifact": attempt.get("artifact")})
    return {"job_id": jid, "state": job.get("state"), "goal": job.get("goal"),
            "created_at": job.get("created_at"), "started_at": next((x.get("at") for x in history if x.get("state") == "RUNNING"), None),
            "terminal_at": next((x.get("at") for x in reversed(history) if x.get("state") in TERMINAL), None),
            "queue_wait_s": round(queue_wait, 3) if queue_wait is not None and queue_wait >= 0 else None,
            "duration_s": round(duration, 3) if duration is not None and duration >= 0 else None,
            "blocker": job.get("blocker"), "usage": job.get("usage"),
            "composition_usage": comp.get("usage"), "composition_calls": comp.get("calls"),
            "history": history, "attempts": attempt_rows, "artifacts": artifact_hashes(job)}


def make_contract(source: Path, row: dict, run_id: str, ordinal: int, backend: str) -> dict:
    slug = re.sub(r"[^A-Za-z0-9-]+", "-", row["source_rel"]).strip("-").lower()[:32] or "site"
    round_tag = re.sub(r"[^A-Za-z0-9-]+", "-", run_id).strip("-")[:28] or "run"
    save_as = f"sustain-{round_tag}-{ordinal:04d}-{slug}"[:80]
    goal = (f"Audit owned source {row['source_rel']} for local page and stylesheet references, "
            f"then package its exact public files for offline review; campaign {round_tag}, item {ordinal}." )
    order = {"schema": "hive-work-order-v1", "goal": goal, "input": str(source.resolve()), "save_as": save_as,
             "steps": [{"capability": "site.audit", "attempts": 3},
                       {"capability": "site.preview", "attempts": 1}]}
    if ordinal % 4 == 0:
        order["research_sources"] = ["index.html"]
        order["composition"] = {"mode": "local", "backend": backend, "use_memory": True,
                                "collect_stats": True, "require_research": True}
        row["workload_class"] = "local+research+audit+preview"
    else:
        order["composition"] = {"mode": "replay", "backend": backend, "use_memory": True,
                                "collect_stats": True}
        row["workload_class"] = "replay+audit+preview"
    return order


def ensure_campaign(out: Path) -> dict:
    out = out.resolve(strict=True)
    manifest_path = out / "prepared.json"
    if not manifest_path.is_file():
        raise ValueError(f"prepared campaign not found: {manifest_path}")
    return json.loads(manifest_path.read_text(encoding="utf-8"))


def assert_canonical_store(store: Path) -> Path:
    actual = store.resolve(strict=True)
    expected = CANONICAL_STORE.resolve(strict=True)
    if actual != expected:
        raise ValueError(f"store must be the authorized canonical HIVE store {expected}")
    return actual


def submit_one(store: Path, out: Path, source: Path, source_row: dict,
               run_id: str, ordinal: int, backend: str) -> dict:
    contract = make_contract(source, source_row, run_id, ordinal, backend)
    contract_path = out / "contracts" / f"job-{ordinal:04d}.json"
    write_json(contract_path, contract)
    submitted_at = now()
    start = time.monotonic()
    job = W.submit(store, contract)
    row = {"type": "submitted", "at": submitted_at, "submit_elapsed_s": round(time.monotonic() - start, 3),
           "ordinal": ordinal, "job_id": job["job_id"], "job_state_at_submit": job["state"],
           "source_rel": source_row["source_rel"], "source_snapshot": str(source),
           "source_sha256": source_row["source_sha256"], "source_bytes": source_row["source_bytes"],
           "repeated_source_content": source_row.get("repeat_of_ordinal") is not None,
           "repeat_of_ordinal": source_row.get("repeat_of_ordinal"),
           "workload_class": source_row.get("workload_class"), "contract": str(contract_path),
           "save_as": contract["save_as"]}
    return row


def wait_until(deadline: float, store: Path, out: Path, tracked: set[str], events: Path,
               resources: Path, sample_interval: float, poll_interval: float,
               start: float, next_resource: list[float]) -> None:
    while time.monotonic() < deadline:
        snap = status_snapshot(store, tracked)
        snap.update(type="queue_sample", offset_s=round(time.monotonic() - start, 3))
        append_jsonl(events, snap)
        if time.monotonic() >= next_resource[0]:
            sample = resource_sample(store)
            sample["offset_s"] = round(time.monotonic() - start, 3)
            append_jsonl(resources, sample)
            next_resource[0] = time.monotonic() + sample_interval
        time.sleep(min(poll_interval, max(0.0, deadline - time.monotonic())))


def sustain(out: Path, store: Path, *, run_id: str, duration_s: float, backend: str,
            arrival_interval_s: float, burst_every: int, burst_size: int,
            resource_interval_s: float, poll_interval_s: float, execute: bool) -> dict:
    if not execute:
        raise ValueError("sustain requires --execute; no jobs have been submitted")
    manifest = ensure_campaign(out)
    out = out.resolve(strict=True)
    store = assert_canonical_store(store)
    if duration_s <= 0 or arrival_interval_s <= 0 or burst_every < 0 or burst_size < 0:
        raise ValueError("duration and arrival interval must be positive; burst parameters cannot be negative")
    if resource_interval_s <= 0 or poll_interval_s <= 0:
        raise ValueError("sample and poll intervals must be positive")
    if out == store or out.is_relative_to(store) or store.is_relative_to(out):
        raise ValueError("campaign files and canonical store must not overlap")
    sup = open_store_status(store)
    if not sup.get("alive"):
        raise RuntimeError("existing HIVE supervisor is not alive; harness will not start it")
    if sup.get("control", {}).get("pause") or sup.get("control", {}).get("stop"):
        raise RuntimeError("existing HIVE supervisor is paused/stopping; harness will not change control state")
    sources = manifest["eligible_source_directories"]
    if not sources:
        raise ValueError("prepared manifest has no source directories")
    run_dir = out / "sustain" / run_id
    if run_dir.exists():
        raise ValueError(f"run directory already exists; use a new run_id: {run_dir}")
    (run_dir / "contracts").mkdir(parents=True)
    # Keep each run's frozen inputs separate so a later run_id can start from
    # the same prepared manifest without colliding with earlier snapshots.
    input_dir = run_dir / "snapshots"
    input_dir.mkdir()
    events, resources = run_dir / "events.jsonl", run_dir / "resources.jsonl"
    started_wall, start = now(), time.monotonic()
    end = start + duration_s
    snapshot_receipts: dict[str, dict] = {}
    submissions = []
    tracked: set[str] = set()
    source_hash_first_ordinal: dict[str, int] = {}
    next_resource = [start]
    ordinal = 0
    source_cursor = 0
    base_index = 0
    schedule = {"schema": 1, "run_id": run_id, "store": str(store), "out": str(out),
                "started_at": started_wall, "planned_duration_s": duration_s, "backend_for_local_jobs": backend,
                "arrival_interval_s": arrival_interval_s, "burst_every_base_arrivals": burst_every,
                "burst_size": burst_size, "local_research_every_nth_job": 4,
                "resource_interval_s": resource_interval_s, "poll_interval_s": poll_interval_s,
                "supervisor_status_before": sup, "submission_count": 0, "source_snapshot_count": 0,
                "claim_boundary": "Existing supervisor must already be running. Harness only submits ordinary work orders and observes; no W.run_job, service start/stop, model lifecycle, or output fabrication."}
    write_json(run_dir / "campaign.json", schedule)

    def arrival() -> None:
        nonlocal ordinal, source_cursor
        if time.monotonic() >= end:
            return
        source_rel = sources[source_cursor % len(sources)]
        source_cursor += 1
        if source_rel not in snapshot_receipts:
            snapshot_name = f"{len(snapshot_receipts):03d}-{re.sub(r'[^A-Za-z0-9-]+','-',source_rel).strip('-').lower()[:36]}"
            target = input_dir / snapshot_name
            receipt = snapshot_source(Path(manifest["source_root"]) / Path(source_rel), target)
            snapshot_receipts[source_rel] = {"source_rel": source_rel, "source_sha256": receipt["sha256"],
                                             "source_bytes": receipt["bytes"], "file_count": receipt["file_count"],
                                             "snapshot": str(target.resolve()), "source_receipt": receipt}
            source_hash_first_ordinal.setdefault(receipt["sha256"], ordinal + 1)
            schedule["source_snapshot_count"] = len(snapshot_receipts)
            write_json(run_dir / "campaign.json", schedule)
        src = snapshot_receipts[source_rel]
        ordinal += 1
        use = dict(src)
        use["repeat_of_ordinal"] = (source_hash_first_ordinal.get(src["source_sha256"])
                                     if source_hash_first_ordinal.get(src["source_sha256"]) != ordinal else None)
        row = submit_one(store, run_dir, Path(src["snapshot"]), use, run_id, ordinal, backend)
        row["offset_s"] = round(time.monotonic() - start, 3)
        submissions.append(row)
        tracked.add(row["job_id"])
        append_jsonl(events, row)
        schedule["submission_count"] = len(submissions)
        write_json(run_dir / "campaign.json", schedule)

    next_resource[0] = start
    append_jsonl(events, {"type": "run_start", "at": started_wall, "run_id": run_id,
                          "eligible_sources": len(sources), "excluded_holdouts": sorted(HOLDOUTS),
                          "supervisor_status": sup})
    # First arrivals are ordinary. At each configured boundary, add a small
    # burst of independent source jobs after the baseline arrival.
    while time.monotonic() < end:
        if base_index:
            target_time = start + base_index * arrival_interval_s
            wait_until(min(target_time, end), store, out, tracked, events, resources,
                       resource_interval_s, poll_interval_s, start, next_resource)
            if time.monotonic() >= end:
                break
        arrival()
        base_index += 1
        if burst_every and base_index % burst_every == 0:
            for _ in range(burst_size):
                if time.monotonic() >= end:
                    break
                arrival()
        # Sample once after each arrival group so zero-interval burst arrivals
        # still have a queue/resource observation associated with the wave.
        snap = status_snapshot(store, tracked)
        snap.update(type="queue_sample", offset_s=round(time.monotonic() - start, 3), wave=base_index)
        append_jsonl(events, snap)
        if time.monotonic() >= next_resource[0]:
            sample = resource_sample(store)
            sample["offset_s"] = round(time.monotonic() - start, 3)
            append_jsonl(resources, sample)
            next_resource[0] = time.monotonic() + resource_interval_s
    elapsed = time.monotonic() - start
    append_jsonl(events, {"type": "submission_window_closed", "at": now(), "elapsed_s": round(elapsed, 3),
                          "submitted_jobs": len(submissions), "note": "No jobs were cancelled; queued/in-flight work remains owned by the existing supervisor."})
    final_rows = []
    for submission in submissions:
        summary = summarize_job(store, submission["job_id"])
        summary.update({k: submission.get(k) for k in ("ordinal", "source_rel", "source_sha256", "repeated_source_content", "repeat_of_ordinal", "workload_class", "save_as")})
        final_rows.append(summary)
        write_json(run_dir / "jobs" / (submission["job_id"] + ".json"), summary)
    states = Counter(row.get("state") for row in final_rows)
    first_hashes = {row["source_sha256"] for row in submissions}
    verified = [row for row in final_rows if row.get("state") == "VERIFIED"]
    run_end = now()
    complete = {**schedule, "finished_at": run_end, "elapsed_s": round(elapsed, 3),
                "submission_count": len(submissions), "unique_job_ids": len({x["job_id"] for x in submissions}),
                "unique_source_content_sha256": len(first_hashes), "source_content_repeat_count": sum(bool(x["repeated_source_content"]) for x in submissions),
                "terminal_states_at_capture": dict(states), "verified_at_capture": len(verified),
                "unique_verified_source_content_at_capture": len({x["source_sha256"] for x in verified}),
                "observed_verified_jobs_per_hour": round(len(verified) * 3600 / elapsed, 3) if elapsed else None,
                "rate_note": "Window-end status only. Jobs still queued/running are not counted complete; refresh after the supervisor settles them. Reused source bytes are disclosed and never called novel inputs.",
                "snapshot_receipts": list(snapshot_receipts.values()), "job_summaries": final_rows,
                "final_supervisor_status": open_store_status(store)}
    write_json(run_dir / "campaign.json", complete)
    return complete


def refresh(out: Path, store: Path, run_id: str) -> dict:
    out = out.resolve(strict=True)
    store = assert_canonical_store(store)
    run_dir = out / "sustain" / run_id
    events = run_dir / "events.jsonl"
    if not events.is_file():
        raise ValueError(f"no prior sustain run: {run_dir}")
    ids = []
    for line in events.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if row.get("type") == "submitted" and row.get("job_id") not in ids:
            ids.append(row["job_id"])
    rows = [summarize_job(store, jid) for jid in ids]
    for row in rows:
        write_json(run_dir / "jobs" / (row["job_id"] + ".json"), row)
    counts = Counter(x.get("state") for x in rows)
    return {"refreshed_at": now(), "run_id": run_id, "jobs": len(rows), "states": dict(counts),
            "verified": counts.get("VERIFIED", 0), "blocked": counts.get("BLOCKED", 0),
            "nonterminal": sum(v for k, v in counts.items() if k not in TERMINAL),
            "job_summaries": rows, "queue_snapshot": status_snapshot(store, set(ids)),
            "supervisor_status": open_store_status(store)}


def refresh_idle(out: Path, store: Path, run_id: str) -> dict:
    out = out.resolve(strict=True)
    store = assert_canonical_store(store)
    source_path = out / "idle-yield.json"
    if not source_path.is_file():
        raise ValueError(f"idle-yield receipt not found: {source_path}")
    prior = json.loads(source_path.read_text(encoding="utf-8"))
    jid = (prior.get("incoming_job") or {}).get("job_id")
    if not jid:
        raise ValueError("idle-yield receipt has no submitted incoming job")
    result = {"refreshed_at": now(), "run_id": run_id,
              "previous_maintenance_yielded": prior.get("maintenance_yielded_to_incoming_job"),
              "job": summarize_job(store, jid), "queue_snapshot": status_snapshot(store, {jid}),
              "supervisor_status": open_store_status(store),
              "note": "Read-only refresh after the parent-controlled supervisor start/restart; no work is submitted or run here."}
    write_json(out / ("idle-yield-refresh-" + re.sub(r"[^A-Za-z0-9-]+", "-", run_id) + ".json"), result)
    return result


def idle_yield(out: Path, store: Path, source_root: Path, source_rel: str, run_id: str, execute: bool) -> dict:
    if not execute:
        raise ValueError("idle-yield requires --execute; no maintenance/job operation has been started")
    store = assert_canonical_store(store)
    root = assert_source_root(source_root)
    if is_holdout(source_rel) or source_rel not in inventory(root):
        raise ValueError("source must be an eligible owned page and cannot be a named holdout")
    out = ensure_new_output(out)
    before = status_snapshot(store)
    if before["supervisor"].get("alive"):
        raise RuntimeError("work idle refuses while the normal supervisor owns the store; harness will not stop it")
    if before["work_order_queue_depth"] or before["source_workflow_queue_depth"]:
        raise RuntimeError("idle-yield requires an empty runnable queue; no maintenance cycle started")
    if before["active_work_order_leases"] or before["active_source_workflow_leases"]:
        raise RuntimeError("idle-yield requires no active work leases; no maintenance cycle started")
    input_path = out / "input" / "source"
    source_receipt = snapshot_source(root / Path(source_rel), input_path)
    contract = {"schema": "hive-work-order-v1",
                "goal": f"Audit owned page {source_rel} for local stylesheet references and package its exact public files for offline review; idle-yield {run_id}.",
                "input": str(input_path.resolve()), "save_as": f"idle-yield-{re.sub(r'[^A-Za-z0-9-]+','-',run_id).strip('-')[:30]}",
                "steps": [{"capability": "site.audit", "attempts": 3}, {"capability": "site.preview", "attempts": 1}],
                "composition": {"mode": "replay", "use_memory": True, "collect_stats": True}}
    contract_path = out / "contract.json"
    write_json(contract_path, contract)
    status_store = Store(store)
    try:
        before_status = SV.supervisor_status(status_store)
    finally:
        status_store.close()
    maintenance_number = int(before_status.get("maintenance_runs", 0)) + 1
    maintenance_key = f"supervisor/maintenance/{maintenance_number}"
    idle_result: dict = {}
    idle_error: list[str] = []
    def run_idle():
        try:
            idle_result.update(SV.idle(store))
        except Exception as exc:
            idle_error.append(f"{type(exc).__name__}: {str(exc)[:400]}")
    thread = threading.Thread(target=run_idle, name="hive-existing-idle-cycle", daemon=False)
    start = time.monotonic()
    thread.start()
    submitted = None
    maintenance_observations = []
    while thread.is_alive():
        try:
            read_store = Store(store)
            try:
                record = read_store.get(maintenance_key)
            finally:
                read_store.close()
        except Exception as exc:
            record = None
            maintenance_observations.append({"at": now(), "read_error": f"{type(exc).__name__}: {str(exc)[:200]}"})
        if record:
            maintenance_observations.append({"at": now(), "record_state": record.get("state"),
                                             "started_at": record.get("started_at"), "finished_at": record.get("finished_at")})
            if submitted is None and record.get("state") == "MAINTENANCE":
                job = W.submit(store, contract)
                submitted = {"at": now(), "job_id": job["job_id"], "state": job.get("state"),
                             "contract": str(contract_path), "source_sha256": source_receipt["sha256"]}
        thread.join(timeout=0.01)
    thread.join()
    duration_s = round(time.monotonic() - start, 3)
    if not idle_result.get("ran") and submitted is None:
        # Do not enqueue a job when the cycle refused or was not entered.
        pass
    maintenance = idle_result.get("maintenance") if isinstance(idle_result.get("maintenance"), dict) else None
    # If the cycle completed before the first active-state sample, still run
    # the incoming-work half of P16 and label it as after-cycle, never as yield.
    if submitted is None and idle_result.get("ran"):
        job = W.submit(store, contract)
        submitted = {"at": now(), "job_id": job["job_id"], "state": job.get("state"),
                     "contract": str(contract_path), "source_sha256": source_receipt["sha256"],
                     "submitted_during_maintenance": False}
    elif submitted is not None:
        submitted["submitted_during_maintenance"] = True
    result = {"schema": 1, "run_id": run_id, "at": now(), "store": str(store),
              "source": source_receipt, "contract": contract,
              "supervisor_status_before": before_status, "queue_before": before,
              "maintenance_key": maintenance_key, "maintenance_observations": maintenance_observations,
              "idle_api_result": idle_result, "idle_error": idle_error or None,
              "incoming_job": submitted,
              "maintenance_yielded_to_incoming_job": bool(maintenance and maintenance.get("state") == "YIELDED" and
                                                           submitted and submitted.get("submitted_during_maintenance")),
              "elapsed_s": duration_s,
              "job_after_cycle": summarize_job(store, submitted["job_id"]) if submitted else None,
              "supervisor_status_after": open_store_status(store),
              "boundary": "Runs the production SV.idle single-cycle path and normal W.submit while the real MAINTENANCE record is live. It does not stop/start a service or run/cancel the incoming job; root can let the existing supervisor drain it and then use refresh."}
    write_json(out / "idle-yield.json", result)
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare", help="inventory allowed owned pages only; no HIVE job dispatch")
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--run-id", default=None)
    p.add_argument("--source-root", type=Path, default=DEFAULT_SOURCE_ROOT)
    p = sub.add_parser("sustain", help="stagger ordinary work-order submissions to an already-running supervisor")
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--store", required=True, type=Path)
    p.add_argument("--run-id", required=True)
    p.add_argument("--duration-s", type=float, default=5100)
    p.add_argument("--arrival-interval-s", type=float, default=75)
    p.add_argument("--burst-every", type=int, default=12)
    p.add_argument("--burst-size", type=int, default=2)
    p.add_argument("--backend", required=True, help="registered local model already selected by the operator")
    p.add_argument("--resource-interval-s", type=float, default=30)
    p.add_argument("--poll-interval-s", type=float, default=5)
    p.add_argument("--execute", action="store_true", help="explicitly submit real owned-source work orders")
    p = sub.add_parser("idle-yield", help="submit one incoming real work order while a production idle cycle is open")
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--store", required=True, type=Path)
    p.add_argument("--source-root", type=Path, default=DEFAULT_SOURCE_ROOT)
    p.add_argument("--source-rel", required=True)
    p.add_argument("--run-id", required=True)
    p.add_argument("--execute", action="store_true")
    p = sub.add_parser("refresh", help="read final states/receipts for a previously submitted sustain run")
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--store", required=True, type=Path)
    p.add_argument("--run-id", required=True)
    p = sub.add_parser("refresh-idle", help="read the incoming P16 job after the parent-controlled supervisor start/restart")
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--store", required=True, type=Path)
    p.add_argument("--run-id", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            result = prepare(args.out, args.run_id or uuid.uuid4().hex[:10], args.source_root)
        elif args.command == "sustain":
            result = sustain(args.out, args.store, run_id=args.run_id, duration_s=args.duration_s,
                             backend=args.backend, arrival_interval_s=args.arrival_interval_s,
                             burst_every=args.burst_every, burst_size=args.burst_size,
                             resource_interval_s=args.resource_interval_s, poll_interval_s=args.poll_interval_s,
                             execute=args.execute)
        elif args.command == "idle-yield":
            result = idle_yield(args.out, args.store, args.source_root, args.source_rel,
                                args.run_id, args.execute)
        elif args.command == "refresh-idle":
            result = refresh_idle(args.out, args.store, args.run_id)
        else:
            result = refresh(args.out, args.store, args.run_id)
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
        return 0
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        print(json.dumps({"error": f"{type(exc).__name__}: {str(exc)[:500]}"}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
