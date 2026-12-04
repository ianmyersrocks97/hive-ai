"""Run an explicit, deterministic real-source HIVE memory-transfer experiment."""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import time
import uuid
import zipfile


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
sys.path.insert(0, str(SRC))
SOURCE_ROOT = Path("D:/HIVE-operator-inputs/mom-site/0b3854a")
CAPABILITIES = ("site.audit", "site.preview")
MAX_BYTES, MAX_FILES = 128 << 20, 4096
ROLES = {"train": ("coach-setup", SOURCE_ROOT / "coach-setup"),
         "gala-terminal": ("gala-terminal", SOURCE_ROOT / "gala" / "terminal"),
         "apps-fuel": ("apps-fuel", SOURCE_ROOT / "apps" / "fuel")}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")


def is_link(path: Path) -> bool:
    try:
        st = path.lstat()
    except FileNotFoundError:
        return False
    return path.is_symlink() or bool(getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def snapshot(source: Path, destination: Path) -> dict:
    source = source.resolve(strict=True)
    if is_link(source) or not source.is_dir():
        raise ValueError(f"source must be an owned real directory, not a link: {source}")
    entries, total = [], 0
    for parent, dirs, names in os.walk(source, topdown=True, followlinks=False):
        parent = Path(parent)
        dirs[:] = sorted(name for name in dirs if not name.startswith("."))
        if any(is_link(parent / name) for name in dirs):
            raise ValueError(f"source has a linked directory: {parent}")
        for name in sorted(names):
            item = parent / name
            if name.startswith("."):
                continue
            if is_link(item) or not item.is_file():
                raise ValueError(f"source has a linked or non-regular file: {item}")
            size = item.stat().st_size
            total += size
            if total > MAX_BYTES or len(entries) >= MAX_FILES:
                raise ValueError(f"source exceeds existing site-tool limits: {source}")
            entries.append((item, item.relative_to(source)))
    if not any(rel.as_posix().casefold() == "index.html" for _, rel in entries):
        raise ValueError(f"source needs root index.html: {source}")
    destination.mkdir(parents=True, exist_ok=False)
    file_hashes, copied = {}, 0
    for original, rel in entries:
        before = original.stat()
        data = original.read_bytes()
        after = original.stat()
        if is_link(original) or before.st_size != after.st_size or before.st_mtime_ns != after.st_mtime_ns or len(data) != after.st_size:
            raise ValueError(f"source changed during snapshot: {original}")
        target = destination / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        file_hashes[rel.as_posix()] = digest(data)
        copied += len(data)
    fingerprint = digest(json.dumps(file_hashes, sort_keys=True, separators=(",", ":")).encode())
    return {"source_path": str(source), "snapshot_path": str(destination.resolve()), "file_count": len(entries),
            "bytes": copied, "sha256": fingerprint, "file_hashes": file_hashes,
            "origin": "real owned source snapshot; no sibling directories copied"}


def trusted_registry(path: Path):
    from hive import work_orders as W, site_tools
    actual = deepcopy(site_tools.CAPABILITIES)
    subset = {key: actual[key] for key in CAPABILITIES}
    payload = {"schema": "hive-builtin-adapter-pin-v1", "capabilities": {},
               "trusted_builtin_subset": subset,
               "note": "Metadata pin for the existing built-in implementations; runtime continues to use hive.site_tools directly."}
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8"))
        if existing != payload:
            raise ValueError("pinned registry file differs from the existing built-in adapter values")
    else:
        write_json(path, payload)
    if payload["trusted_builtin_subset"] != {key: site_tools.CAPABILITIES[key] for key in CAPABILITIES}:
        raise ValueError("pinned registry subset differs from the existing built-in adapter values")
    frozen = W._registry(path)
    module_path = Path(site_tools.__file__).resolve()
    frozen["pins"][str(module_path)] = digest(module_path.read_bytes())
    return frozen, {"path": str(path.resolve()), "sha256": digest(path.read_bytes()),
                    "site_tools_source": str(module_path), "site_tools_sha256": frozen["pins"][str(module_path)],
                    "subset": payload["trusted_builtin_subset"]}


def order_for(case: str, source: Path, round_id: str, mode: str, use_memory: bool = True) -> dict:
    goals = {
        "train": "Audit the owned Coach setup source and package its exact public files; retain the observed audit route.",
        "gala-memory": "Audit the unseen Gala terminal source and package its exact public files with retained memory enabled.",
        "gala-no-memory": "Audit the same unseen Gala terminal source and package its exact public files with retained memory disabled.",
        "fuel-memory": "Audit the unseen Fuel app source and package its exact public files with retained memory enabled.",
        "fuel-no-memory": "Audit the same unseen Fuel app source and package its exact public files with retained memory disabled.",
    }
    return {"schema": "hive-work-order-v1", "goal": goals[case], "input": str(source.resolve()),
            "steps": [{"capability": "site.audit", "attempts": 2},
                      {"capability": "site.preview", "attempts": 1}],
            "save_as": f"memory-transfer-{round_id}-{case}"[:80], "wall_s": 600,
            "composition": {"mode": mode, "use_memory": use_memory}}


def prepare(out: Path, round_id: str) -> dict:
    from hive import site_tools
    from hive import compositions as C
    from hive import work_orders as W
    if is_link(out):
        raise ValueError("output may not be a link")
    if out.exists():
        if not out.is_dir() or any(out.iterdir()):
            raise ValueError(f"output already exists and is not empty: {out}")
    out.mkdir(parents=True, exist_ok=True)
    inputs = out / "inputs"
    inputs.mkdir(exist_ok=True)
    source_receipts = {}
    for key, (_, path) in ROLES.items():
        source_receipts[key] = snapshot(path, inputs / key)
    registry, registry_receipt = trusted_registry(out / "pinned-builtin-registry.json")
    safe_round = "".join(c for c in round_id if c.isascii() and (c.isalnum() or c == "-"))[:40].strip("-") or uuid.uuid4().hex[:10]
    cases = {"train": order_for("train", inputs / "train", safe_round, "replay", True)}
    for site in ("gala", "fuel"):
        case_key = "gala-terminal" if site == "gala" else "apps-fuel"
        for arm, use_memory in (("memory", True), ("no-memory", False)):
            case = f"{site}-{arm}"
            cases[case] = order_for(case, inputs / case_key, safe_round, "replay", use_memory)
    # Ensure no route is accidentally baked into a fixed action in any order.
    for order in cases.values():
        if any("action" in step for step in order["steps"]):
            raise AssertionError("transfer contract unexpectedly fixes an action")
    for case, order in cases.items():
        write_json(out / "contracts" / f"{case}.json", order)
    family = C.digest({"capabilities": [step["capability"] for step in cases["train"]["steps"]], "registry": registry})[:24]
    legacy_family = C.digest({"capabilities": [step["capability"] for step in cases["train"]["steps"]],
                              "registry": {"capabilities": {}, "pins": {}}})[:24]
    if family == legacy_family:
        raise ValueError("pinned adapter subset did not create an isolated HIVE memory family")
    manifest = {"schema": 1, "round_id": safe_round, "created_at": now(), "data_origin": "real owned source snapshots",
                "sources": source_receipts, "pinned_registry": registry_receipt,
                "capabilities": list(CAPABILITIES), "cases": list(cases), "isolated_family": family,
                "legacy_builtin_family": legacy_family,
                "comparison_design": {"train": "coach-setup, replay, memory enabled, no actions fixed",
                                      "heldout": ["gala-terminal", "apps-fuel"],
                                      "arms": ["replay/use_memory=true", "replay/use_memory=false"],
                                      "step_policy": "all heldout arms share exact input and action-free steps per source"},
                "execution_started": False, "usage_claim": "Replay mode: expected 0 model calls; receipts decide."}
    write_json(out / "campaign.json", manifest)
    return manifest


def file_hashes(directory: Path) -> dict:
    return {p.name: digest(p.read_bytes()) for p in sorted(directory.iterdir()) if p.is_file()}


def harvest(job: dict, case: str, source: Path) -> dict:
    from hive import site_tools
    result = {"case": case, "job": job, "model_calls": job.get("usage", {}).get("model_calls"),
              "composition_model_calls": job.get("composition", {}).get("usage", {}).get("model_calls"),
              "active_s": job.get("usage", {}).get("active_s"), "composition_usage": job.get("composition", {}).get("usage"),
              "attempt_count": 0, "rejection_episodes": [], "attempt_artifacts": [], "zip_byte_check": None}
    for si, step in enumerate(job.get("steps", [])):
        for ai, attempt in enumerate(step.get("attempts", []), 1):
            result["attempt_count"] += 1
            artifact = Path(attempt["artifact"]) if attempt.get("artifact") else None
            observation = attempt.get("observation") or {}
            record = {"step_index": si, "capability": step.get("capability"), "attempt_index": ai,
                      "action": attempt.get("action"), "state": attempt.get("state"),
                      "verifier_ok": observation.get("ok"), "discrepancy": observation.get("discrepancy"),
                      "artifact": str(artifact) if artifact else None,
                      "artifact_hashes": file_hashes(artifact.parent) if artifact and artifact.parent.is_dir() else {}}
            result["attempt_artifacts"].append(record)
            if observation.get("ok") is False:
                result["rejection_episodes"].append({"step_index": si, "attempt_index": ai,
                    "action": attempt.get("action"), "discrepancy": observation.get("discrepancy")})
            if step.get("capability") == "site.preview" and artifact and artifact.is_file():
                try:
                    public = site_tools._public_files(source)
                    expected = site_tools._read_public_files(public)
                    with zipfile.ZipFile(artifact) as archive:
                        actual = {name: archive.read(name) for name in archive.namelist() if not name.endswith("/")}
                    byte_equal = actual.keys() == expected.keys() and all(actual[k] == expected[k] for k in expected)
                    result["zip_byte_check"] = {"passed": byte_equal, "file_count": len(expected),
                        "expected_sha256": {k: digest(v) for k, v in expected.items()},
                        "actual_sha256": {k: digest(v) for k, v in actual.items()},
                        "zip_sha256": digest(artifact.read_bytes())}
                except (OSError, zipfile.BadZipFile, ValueError) as exc:
                    result["zip_byte_check"] = {"passed": False, "error": f"{type(exc).__name__}: {exc}"}
    return result


def execute(out: Path, store_root: Path) -> dict:
    from hive import work_orders as W
    manifest_path = out / "campaign.json"
    if not manifest_path.is_file():
        raise ValueError("prepare campaign first")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    registry_path = out / "pinned-builtin-registry.json"
    frozen, registry_receipt = trusted_registry(registry_path)
    # Existing preparation reused on resume must remain byte-identical.
    if registry_receipt["sha256"] != manifest["pinned_registry"]["sha256"]:
        raise ValueError("pinned registry changed since preparation")
    contracts = {name: json.loads((out / "contracts" / f"{name}.json").read_text(encoding="utf-8"))
                 for name in manifest["cases"]}
    submissions, results, queue_snapshots = {}, {}, []
    suite_started = time.monotonic()

    def submit_case(case):
        order = contracts[case]
        start = time.monotonic()
        rec = W.submit(store_root, order, frozen_registry=frozen)
        submissions[case] = rec["job_id"]
        submissions_receipt = {"case": case, "job_id": rec["job_id"], "state_at_submit": rec["state"],
                               "submitted_at": now(), "submit_elapsed_s": round(time.monotonic() - start, 3),
                               "retrieved_at_submit": rec.get("composition", {}).get("retrieved", []),
                               "composition_family": rec.get("composition", {}).get("family"),
                               "definition_ref": rec.get("definition_ref")}
        write_json(out / "evidence" / "submissions" / f"{case}.json", submissions_receipt)
        return rec

    def queue_snapshot(label, case_names):
        wanted = {submissions[c] for c in case_names if c in submissions}
        state_rows = [row for row in W.list_jobs(store_root) if row["job_id"] in wanted]
        snapshot_row = {"label": label, "at": now(), "visible_jobs": state_rows,
                        "visible_count": len(state_rows), "queued_count": sum(x["state"] == "QUEUED" for x in state_rows)}
        queue_snapshots.append(snapshot_row)
        write_json(out / "evidence" / "queue" / f"{label}.json", snapshot_row)

    def run_case(case):
        jid = submissions[case]
        start = time.monotonic()
        final = W.run_job(store_root, jid)
        run_elapsed = time.monotonic() - start
        if final.get("state") not in {"VERIFIED", "BLOCKED"}:
            # Read ordinary work-order status while a live owner settles. Never
            # take over, force-release, or run a second worker for this job.
            deadline = time.monotonic() + 600
            while time.monotonic() < deadline and final.get("state") not in {"VERIFIED", "BLOCKED"}:
                time.sleep(1)
                final = W.inspect(store_root, jid)
            run_elapsed = time.monotonic() - start
        source_key = manifest["sources"]["train"]["snapshot_path"] if case == "train" else (
            manifest["sources"]["gala-terminal"]["snapshot_path"] if case.startswith("gala-") else manifest["sources"]["apps-fuel"]["snapshot_path"])
        details = harvest(final, case, Path(source_key))
        details["run_wall_s"] = round(run_elapsed, 3)
        details["returned_at"] = now()
        write_json(out / "evidence" / "jobs" / f"{case}.json", details)
        results[case] = details
        write_json(out / "evidence" / "submissions.json", {"jobs": submissions, "at": now()})
        return final

    (out / "evidence").mkdir(parents=True, exist_ok=True)
    train = submit_case("train")
    queue_snapshot("after-train-submit", ["train"])
    train_done = run_case("train")
    queue_snapshot("after-train-terminal", ["train"])

    heldout = [name for name in manifest["cases"] if name != "train"]
    for case in heldout:
        submit_case(case)
    queue_snapshot("heldout-pair-queued", heldout)
    # Each input's memory arm runs before its matched no-memory control.
    for site in ("gala", "fuel"):
        for arm in ("memory", "no-memory"):
            run_case(f"{site}-{arm}")
            queue_snapshot(f"after-{site}-{arm}", heldout)

    train_ref = train_done.get("composition", {}).get("retained_update")
    checks = {"training_verified": train_done.get("state") == "VERIFIED",
              "training_retained_procedure": bool(train_ref), "training_uses_cold_page_then_styles": False,
              "all_replay_jobs_have_zero_model_calls": all(
                  r["model_calls"] == 0 and r["composition_model_calls"] == 0 for r in results.values()),
              "memory_arms_retrieve_training_procedure": True, "no_memory_arms_retrieve_nothing": True,
              "no_memory_arms_bypass_cached_route": True, "all_preview_byte_checks_pass": True}
    train_audit = train_done.get("steps", [{}])[0].get("attempts", [])
    checks["training_uses_cold_page_then_styles"] = (len(train_audit) >= 2 and
        train_audit[0].get("action") == "page" and (train_audit[0].get("observation") or {}).get("ok") is False and
        train_audit[1].get("action") == "styles" and (train_audit[1].get("observation") or {}).get("ok") is True)
    for site in ("gala", "fuel"):
        mem_case, no_case = f"{site}-memory", f"{site}-no-memory"
        mem = results[mem_case]["job"]["composition"]
        no = results[no_case]["job"]["composition"]
        checks["memory_arms_retrieve_training_procedure"] &= mem.get("used_procedure") == train_ref and train_ref in mem.get("retrieved", [])
        no_audit = results[no_case]["job"].get("steps", [{}])[0].get("attempts", [])
        checks["no_memory_arms_retrieve_nothing"] &= no.get("retrieved") == [] and not no.get("used_procedure")
        # Route state remains append-only after training; use_memory=false must
        # bypass it, which is observable because the first action is cold page.
        checks["no_memory_arms_bypass_cached_route"] &= (not contracts[no_case]["composition"]["use_memory"] and
            bool(no_audit) and no_audit[0].get("action") == "page")
        checks["all_preview_byte_checks_pass"] &= results[mem_case]["zip_byte_check"] is not None and \
            results[mem_case]["zip_byte_check"].get("passed") is True and \
            results[no_case]["zip_byte_check"] is not None and results[no_case]["zip_byte_check"].get("passed") is True

    report = {"schema": 1, "campaign": str(out.resolve()), "store": str(store_root.resolve()),
              "round_id": manifest["round_id"], "started_at": manifest["created_at"], "finished_at": now(),
              "total_wall_s": round(time.monotonic() - suite_started, 3), "source_count": len(manifest["sources"]),
              "source_hashes": {k: v["sha256"] for k, v in manifest["sources"].items()},
              "jobs": {case: {"job_id": result["job"]["job_id"], "state": result["job"]["state"],
                              "attempt_count": result["attempt_count"], "rejection_count": len(result["rejection_episodes"]),
                              "model_calls": result["model_calls"], "composition_model_calls": result["composition_model_calls"],
                              "active_s": result["active_s"], "run_wall_s": result["run_wall_s"],
                              "rejection_episodes": result["rejection_episodes"],
                              "procedure_ref": result["job"].get("composition", {}).get("used_procedure"),
                              "retained_update": result["job"].get("composition", {}).get("retained_update"),
                              "retrieved": result["job"].get("composition", {}).get("retrieved", []),
                              "zip_byte_check": result["zip_byte_check"]}
                       for case, result in results.items()},
              "queue_observations": queue_snapshots,
              "trial_cost": {"metered_usd": 0.0, "basis": "all five jobs use deterministic local replay; no model or hosted calls are requested"},
              "checks": checks,
              "claim_boundary": "Full jobs and artifact hashes are preserved. Any failed check remains a failed transfer result; no model success is synthesized."}
    write_json(out / "evidence" / "report.json", report)
    write_json(out / "campaign.json", {**manifest, "execution_started": True,
                                        "jobs": {case: result["job"]["job_id"] for case, result in results.items()},
                                        "terminal_summary": {case: result["job"]["state"] for case, result in results.items()}})
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--round-id", default=None)
    parser.add_argument("--store", required=True, type=Path, help="explicit canonical HIVE store")
    parser.add_argument("--execute", action="store_true", help="submit and run the five real-source deterministic jobs")
    args = parser.parse_args(argv)
    try:
        out = args.out.resolve()
        if not (out / "campaign.json").exists():
            manifest = prepare(out, args.round_id or datetime.now(timezone.utc).strftime("transfer-%Y%m%dT%H%M%S"))
        else:
            manifest = json.loads((out / "campaign.json").read_text(encoding="utf-8"))
        if args.execute:
            result = execute(out, args.store.resolve())
        else:
            result = {"prepared": str(out), "round_id": manifest["round_id"], "source_count": len(manifest["sources"]),
                      "job_count": len(manifest["cases"]), "execution_started": False}
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
        return 0
    except (OSError, ValueError, KeyError, RuntimeError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
