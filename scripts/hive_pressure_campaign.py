"""Repeatable, opt-in pressure workload for ordinary HIVE work orders.

Preparation creates small public-site inputs and contracts. Execution uses only
``python -m hive ... work submit/run/inspect/status``; it does not start a new
worker, server, model, scheduler, or store. No action runs unless ``run`` is
given explicit ``--submit`` and/or ``--execute`` flags.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import stat
import time
import uuid


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "hive-work-order-v1"
CASES = ("ordinary", "preview", "verifier-rejection")
MAX_BYTES, MAX_FILES = 128 << 20, 4096


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")


def linked(path: Path) -> bool:
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return False
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)) or stat.S_ISLNK(mode)


def snapshot_source(source: Path, destination: Path) -> dict:
    """Copy one stable, bounded site tree, excluding hidden paths the site tools ignore."""
    source = source.absolute()
    if linked(source) or not source.is_dir():
        raise ValueError("--source must name a real directory, not a link")
    source = source.resolve(strict=True)
    entries: list[tuple[Path, Path]] = []
    omitted_hidden = 0
    total = 0
    for parent, dirs, names in os.walk(source, topdown=True, followlinks=False):
        parent_path = Path(parent)
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        for name in list(dirs):
            if linked(parent_path / name):
                raise ValueError(f"--source contains a linked directory: {name}")
        for name in sorted(names):
            candidate = parent_path / name
            if name.startswith("."):
                omitted_hidden += 1
                continue
            if linked(candidate):
                raise ValueError(f"--source contains a linked file: {name}")
            if not candidate.is_file():
                raise ValueError(f"--source contains a non-regular entry: {name}")
            size = candidate.stat().st_size
            total += size
            if total > MAX_BYTES:
                raise ValueError("--source exceeds the site tool 128 MiB limit")
            entries.append((candidate, candidate.relative_to(source)))
            if len(entries) > MAX_FILES:
                raise ValueError("--source exceeds the site tool 4096-file limit")
    if not any(rel.as_posix().casefold() == "index.html" for _, rel in entries):
        raise ValueError("--source needs a root index.html for the site tools")
    destination.mkdir(parents=True, exist_ok=False)
    digests = {}
    copied = 0
    for original, relative in entries:
        before = original.stat()
        if linked(original) or not original.is_file():
            raise ValueError(f"--source changed while snapshotting: {relative.as_posix()}")
        data = original.read_bytes()
        after = original.stat()
        if before.st_size != after.st_size or before.st_mtime_ns != after.st_mtime_ns or len(data) != after.st_size:
            raise ValueError(f"--source changed while snapshotting: {relative.as_posix()}")
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        digests[relative.as_posix()] = hashlib.sha256(data).hexdigest()
        copied += len(data)
    return {"source_path": str(source), "snapshot_path": str(destination.resolve()),
            "file_count": len(entries), "bytes": copied, "sha256": hashlib.sha256(
                json.dumps(digests, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest(),
            "file_hashes": digests, "omitted_hidden_files": omitted_hidden}


def write_site(path: Path, flavor: str, round_id: str) -> None:
    path.mkdir(parents=True, exist_ok=False)
    if flavor == "complete":
        page = ('<!doctype html><html><head><link rel="stylesheet" href="assets/site.css">'
                '</head><body><main><img src="assets/hero.svg" alt="HIVE">'
                '<script src="app.js"></script><p>Local pressure fixture ' + round_id + '</p></main></body></html>')
        (path / "assets").mkdir()
        (path / "assets" / "site.css").write_text('main{color:#26364a;background:url("hero.svg")}\n', encoding="utf-8")
        (path / "assets" / "hero.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="2" height="2"><rect width="2" height="2" fill="#456"/></svg>\n', encoding="utf-8")
        (path / "app.js").write_text('document.documentElement.dataset.pressure="' + round_id + '";\n', encoding="utf-8")
    elif flavor == "missing":
        page = ('<!doctype html><html><head><link rel="stylesheet" href="missing.css">'
                '</head><body><img src="missing.png"><p>Expected missing references ' + round_id + '</p></body></html>')
    elif flavor == "css":
        page = ('<!doctype html><html><head><link rel="stylesheet" href="site.css">'
                '</head><body><p>CSS coverage rejection fixture ' + round_id + '</p></body></html>')
        (path / "site.css").write_text('body{background:url("missing-background.webp")}\n', encoding="utf-8")
    else:
        raise ValueError("unknown fixture flavor")
    (path / "index.html").write_text(page + "\n", encoding="utf-8", newline="\n")
    (path / ".private-note.txt").write_text("Must stay out of public preview.\n", encoding="utf-8")
    (path / "notes.md").write_text("Non-public extension; excluded from preview.\n", encoding="utf-8")


def contract(goal: str, source: Path, steps: list[dict], label: str, round_id: str,
             composition: str = "none") -> dict:
    safe_round = "".join(c for c in round_id if c.isascii() and (c.isalnum() or c == "-"))[:40].strip("-") or "run"
    saved_name = f"pressure-{label}-{safe_round}"[:80]
    result = {"schema": SCHEMA, "goal": goal, "input": str(source.resolve()), "steps": steps,
              "save_as": saved_name}
    if composition != "none":
        mode = "local" if composition == "local-replay" and label == "ordinary" else "replay" if composition == "local-replay" else composition
        result["composition"] = {"mode": mode}
    return result


def prepare(out: Path, round_id: str, source: Path | None = None, composition: str = "none") -> dict:
    raw_out = out.absolute()
    if linked(raw_out):
        raise ValueError("output directory cannot be a symlink or junction")
    out = raw_out.resolve()
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise ValueError(f"output directory is not empty or is not a directory: {out}")
    out.mkdir(parents=True, exist_ok=True)
    inputs, contracts = out / "inputs", out / "contracts"
    ordinary_input = inputs / "ordinary-site"
    source_receipt = None
    data_origin = "synthetic local fixtures"
    if source is not None:
        ordinary_input = inputs / "real-source-snapshot"
        source_receipt = snapshot_source(source, ordinary_input)
        data_origin = "real source snapshot"
    else:
        write_site(ordinary_input, "complete", round_id)
    write_site(inputs / "preview-site", "missing", round_id)
    write_site(inputs / "verifier-site", "css", round_id)

    ordinary = contract("Audit linked page and CSS references, then package the exact public files.",
                        ordinary_input,
                        [{"capability": "site.audit", "action": "styles", "attempts": 2},
                         {"capability": "site.preview", "action": "package", "attempts": 1}], "ordinary", round_id, composition)
    preview_input = inputs / "preview-site"
    preview_steps = [{"capability": "site.preview", "action": "package", "attempts": 1}]
    if composition == "local-replay":
        # Reuse the same capability family learned on the caller's real source;
        # this generated input is independent and serves as held-out transfer.
        preview_input = inputs / "transfer-site"
        write_site(preview_input, "complete", round_id + "-heldout")
        preview_steps = [{"capability": "site.audit", "action": "styles", "attempts": 2},
                         {"capability": "site.preview", "action": "package", "attempts": 1}]
    preview = contract("Package the selected local public site while excluding hidden and unsupported files.",
                       preview_input, preview_steps, "preview", round_id, composition)
    rejection = contract("Produce a page-reference audit for this site.", inputs / "verifier-site",
                         [{"capability": "site.audit", "action": "page", "attempts": 1}], "verifier-rejection", round_id)
    rows = {"ordinary": ordinary, "preview": preview, "verifier-rejection": rejection}
    for name, value in rows.items():
        write_json(contracts / (name + ".json"), value)
    # These are intentionally invalid and are only submitted by the explicit
    # --submit action. Neither path reaches a worker or model.
    (contracts / "malformed-json.json").write_text('{"schema": "hive-work-order-v1", "goal": ', encoding="utf-8")
    invalid_capability = contract("Reject an unknown capability before queueing.", ordinary_input,
                                  [{"capability": "site.nonexistent"}], "invalid-capability", round_id)
    write_json(contracts / "invalid-capability.json", invalid_capability)
    manifest = {"schema": 1, "round_id": round_id, "created_at": utc_now(),
                "data_origin": data_origin, "source_snapshot": source_receipt,
                "composition_selection": composition,
                "cases": {name: {"contract": f"contracts/{name}.json",
                                 "input": str((ordinary_input if name == "ordinary" else preview_input if name == "preview" else inputs / "verifier-site").relative_to(out)),
                                 "composition": rows[name].get("composition", {}).get("mode")}
                          for name in CASES},
                "negative_submissions": ["contracts/malformed-json.json", "contracts/invalid-capability.json"],
                "usage_expectation": "site.* tools are deterministic local operations; no composition/local inference is requested"}
    write_json(out / "campaign.json", manifest)
    return manifest


def event(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n")


def compact(value: str, limit: int = 500) -> str:
    return " ".join(value.replace("\x00", "").split())[:limit]


def do_cli(store: Path, args: list[str], events: Path, label: str, timeout_s: int = 1800) -> dict:
    before = time.monotonic()
    started = utc_now()
    command = [sys.executable, "-m", "hive", "--store", str(store), *args]
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src") + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    try:
        proc = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, timeout=timeout_s)
        stdout = proc.stdout.decode("utf-8", errors="replace")
        stderr = proc.stderr.decode("utf-8", errors="replace")
        try:
            payload = json.loads(stdout) if stdout.strip() else None
        except json.JSONDecodeError:
            payload = None
        try:
            error = json.loads(stderr).get("error") if proc.returncode and stderr.strip() else None
        except (json.JSONDecodeError, AttributeError):
            error = compact(stderr) if proc.returncode and stderr.strip() else None
        row = {"type": "cli", "label": label, "python_executable": sys.executable,
               "store": str(store), "argv": ["-m", "hive", *args],
               "started_at": started, "finished_at": utc_now(), "elapsed_s": round(time.monotonic() - before, 3),
               "exit_code": proc.returncode, "error": str(error)[:500] if error else None,
               "result": payload}
    except subprocess.TimeoutExpired:
        row = {"type": "cli", "label": label, "python_executable": sys.executable,
               "store": str(store), "argv": ["-m", "hive", *args],
               "started_at": started, "finished_at": utc_now(), "elapsed_s": round(time.monotonic() - before, 3),
               "exit_code": 124, "error": f"CLI timeout after {timeout_s}s", "result": None}
    event(events, row)
    return row


def harvest_job(job: dict) -> dict:
    steps = []
    for step_index, step in enumerate(job.get("steps", [])):
        attempts = []
        for attempt_index, attempt in enumerate(step.get("attempts", [])):
            path = Path(attempt.get("artifact", "")) if attempt.get("artifact") else None
            hashes = {}
            if path and path.parent.is_dir():
                for child in sorted(path.parent.iterdir()):
                    if child.is_file():
                        hashes[child.name] = sha256(child)
            attempts.append({"attempt_index": attempt_index + 1, "action": attempt.get("action"),
                             "state": attempt.get("state"), "artifact": attempt.get("artifact"),
                             "artifact_hashes": hashes, "observation": attempt.get("observation"),
                             "observation_ref": attempt.get("observation_ref"), "body_ref": attempt.get("body_ref")})
        accepted = step.get("accepted")
        steps.append({"step_index": step_index, "capability": step.get("capability"),
                      "accepted": accepted, "output_manifest": step.get("output_manifest"), "attempts": attempts})
    return {"job_id": job.get("job_id"), "state": job.get("state"), "goal": job.get("goal"),
            "created_at": job.get("created_at"), "history": job.get("history", []), "cursor": job.get("cursor"),
            "blocker": job.get("blocker"), "usage": job.get("usage"),
            "composition_usage": job.get("composition", {}).get("usage"), "steps": steps}


def execute(out: Path, store: Path, selected: list[str], submit: bool, run: bool,
            timeout_s: int = 1800, job_timeout_s: int = 1800, refresh: bool = False) -> dict:
    out, store = out.resolve(), store.resolve()
    if not (out / "campaign.json").is_file():
        raise ValueError(f"prepared campaign not found under {out}; run prepare first")
    if out == store or out.is_relative_to(store) or store.is_relative_to(out):
        raise ValueError("campaign inputs/output and canonical HIVE store must not overlap")
    manifest = json.loads((out / "campaign.json").read_text(encoding="utf-8"))
    evidence = out / "evidence"
    evidence.mkdir(exist_ok=True)
    if refresh:
        refresh_id = datetime.now(timezone.utc).strftime("refresh-%Y%m%dT%H%M%SZ")
        evidence = evidence / refresh_id
        evidence.mkdir(exist_ok=False)
    events = evidence / "events.jsonl"
    completed = evidence / "execution-complete.json"
    if run and completed.exists():
        raise ValueError(f"execution already completed for this campaign: {completed}")

    submitted: dict[str, str] = {}
    if submit:
        for case in selected:
            path = out / "contracts" / (case + ".json")
            first = do_cli(store, ["work", "submit", "--contract", str(path)], events, "submit:" + case, timeout_s)
            if first["exit_code"]:
                raise RuntimeError(f"submission failed for {case}: {first['error']}")
            jid = first["result"].get("job_id")
            if not jid:
                raise RuntimeError(f"submission returned no job ID for {case}")
            submitted[case] = jid
            if case == "ordinary":
                duplicate = do_cli(store, ["work", "submit", "--contract", str(path)], events, "duplicate-submit:ordinary", timeout_s)
                duplicate_id = (duplicate.get("result") or {}).get("job_id")
                event(events, {"type": "assertion", "label": "duplicate_is_idempotent", "at": utc_now(),
                              "original_job_id": jid, "duplicate_job_id": duplicate_id, "passed": duplicate_id == jid})
        # Negative submissions must fail at the ordinary contract boundary and
        # must never produce a job ID or invoke a worker.
        for name in ("malformed-json", "invalid-capability"):
            result = do_cli(store, ["work", "submit", "--contract", str(out / "contracts" / (name + ".json"))],
                            events, "expected-rejection:" + name, timeout_s)
            event(events, {"type": "assertion", "label": "invalid_submission_rejected:" + name,
                          "at": utc_now(), "passed": result["exit_code"] != 0 and not (result.get("result") or {}).get("job_id"),
                          "error": result.get("error")})

    ids = submitted or {case: None for case in selected}
    if run or refresh:
        if not submitted:
            # --execute on its own runs only jobs previously recorded by this
            # harness, avoiding guessed IDs and accidental queue drains.
            state_path = out / "submission.json"
            if not state_path.is_file():
                raise ValueError("--execute requires --submit in this invocation or a submission.json from an earlier invocation")
            saved_ids = json.loads(state_path.read_text(encoding="utf-8"))["jobs"]
            ids = {case: saved_ids.get(case) for case in selected}
        terminal_states = {"VERIFIED", "BLOCKED"}
        for case in selected:
            jid = ids.get(case)
            if not jid:
                continue
            started_wait = time.monotonic()
            if run:
                row = do_cli(store, ["work", "run", "--job", jid], events, "run:" + case,
                             min(timeout_s, job_timeout_s))
                if row["exit_code"]:
                    event(events, {"type": "run_error", "case": case, "job_id": jid, "at": utc_now(), "error": row["error"]})
            state = None
            while time.monotonic() - started_wait < job_timeout_s:
                remaining_s = max(1, int(job_timeout_s - (time.monotonic() - started_wait)))
                status = do_cli(store, ["work", "status", jid], events, "poll-status:" + case,
                                min(timeout_s, remaining_s))
                job_status = status.get("result") or {}
                state = job_status.get("state")
                event(events, {"type": "job_poll", "case": case, "job_id": jid, "at": utc_now(),
                               "state": state, "elapsed_s": round(time.monotonic() - started_wait, 3)})
                if state in terminal_states:
                    break
                time.sleep(1)
            timed_out = state not in terminal_states
            if timed_out:
                event(events, {"type": "job_wait_timeout", "case": case, "job_id": jid, "at": utc_now(),
                               "timeout_s": job_timeout_s, "last_state": state})
            inspected = do_cli(store, ["work", "inspect", jid], events, "inspect:" + case, timeout_s)
            job = inspected.get("result") or {}
            summary = harvest_job(job)
            summary["wait"] = {"state_at_capture": state, "terminal": state in terminal_states,
                               "timed_out": timed_out, "timeout_s": job_timeout_s,
                               "elapsed_s": round(time.monotonic() - started_wait, 3)}
            write_json(evidence / (case + ".job.json"), summary)
            for step in summary["steps"]:
                for attempt in step["attempts"]:
                    obs = attempt.get("observation") or {}
                    event(events, {"type": "attempt", "case": case, "job_id": jid, "at": utc_now(),
                                  "step_index": step["step_index"], "capability": step["capability"],
                                  "attempt_index": attempt["attempt_index"], "action": attempt["action"],
                                  "state": attempt["state"], "verifier_ok": obs.get("ok"),
                                  "discrepancy": obs.get("discrepancy"), "artifact_hashes": attempt["artifact_hashes"]})
        all_terminal = all(not ids.get(case) or (evidence / (case + ".job.json")).is_file() and
                           json.loads((evidence / (case + ".job.json")).read_text(encoding="utf-8")).get("state") in terminal_states
                           for case in selected)
        if all_terminal and run:
            write_json(completed, {"finished_at": utc_now(), "jobs": ids, "terminal": True})

    statuses = {}
    for case, jid in ids.items():
        if jid:
            row = do_cli(store, ["work", "status", jid], events, "final-status:" + case, timeout_s)
            statuses[case] = row.get("result")
    summary = {"schema": 1, "campaign": str(out), "store": str(store), "python_executable": sys.executable,
               "created_at": manifest["created_at"],
               "finished_at": utc_now(), "selected_cases": selected, "submitted_jobs": ids,
               "status": statuses,
                "evidence_events": events.relative_to(out).as_posix(),
               "claim_boundary": "verifier receipts and hashes are observed HIVE records; no model success is synthesized"}
    if submit:
        write_json(out / "submission.json", {"jobs": submitted, "at": utc_now()})
    if not refresh:
        write_json(evidence / "summary.json", summary)
    else:
        write_json(evidence / "refresh-summary.json", summary)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare", help="write isolated fixtures and ordinary work-order contracts only")
    prep.add_argument("--out", required=True, type=Path)
    prep.add_argument("--round-id", default=None)
    prep.add_argument("--source", type=Path, help="snapshot one owned site directory into the campaign input")
    prep.add_argument("--composition", choices=("none", "local", "replay", "local-replay"), default="none",
                      help="local-replay learns on ordinary then replays the same step family on an independent fixture")
    run = commands.add_parser("run", help="use existing HIVE work CLI entry points (requires explicit action flags)")
    run.add_argument("--out", required=True, type=Path)
    run.add_argument("--store", required=True, type=Path, help="explicit canonical HIVE store")
    run.add_argument("--case", action="append", choices=CASES, help="repeatable; default: all three ordinary probes")
    run.add_argument("--submit", action="store_true", help="queue selected ordinary work orders and test duplicate/invalid submissions")
    run.add_argument("--execute", action="store_true", help="run selected submitted jobs one at a time, then inspect them")
    run.add_argument("--refresh", action="store_true", help="read existing submission IDs with status/inspect only; never submit or run")
    run.add_argument("--timeout-s", type=int, default=1800, help="per CLI command timeout watchdog, seconds")
    run.add_argument("--job-timeout-s", type=int, default=1800, help="maximum wait for each selected job to reach VERIFIED or BLOCKED")
    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            round_id = args.round_id or uuid.uuid4().hex[:10]
            result = prepare(args.out, round_id, args.source, args.composition)
            print(json.dumps({"prepared": str(args.out.resolve()), "round_id": round_id,
                              "cases": list(result["cases"]), "data_origin": result["data_origin"],
                              "composition": result["composition_selection"], "execution_started": False}, indent=2))
            return 0
        if sum((args.submit, args.execute, args.refresh)) == 0:
            parser.error("run requires an explicit --submit, --execute, or --refresh action; no work is dispatched by default")
        if args.refresh and (args.submit or args.execute):
            parser.error("--refresh is read-only and cannot be combined with --submit or --execute")
        cases = args.case or list(CASES)
        if args.timeout_s < 1 or args.job_timeout_s < 1:
            parser.error("--timeout-s and --job-timeout-s must be positive")
        summary = execute(args.out, args.store, cases, args.submit, args.execute,
                          args.timeout_s, args.job_timeout_s, args.refresh)
        print(json.dumps(summary, indent=2, ensure_ascii=False, allow_nan=False))
        return 0
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
