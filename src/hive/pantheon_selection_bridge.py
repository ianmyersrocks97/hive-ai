"""Fixture-only v4 recipe trials over the existing runtime and selection authority.

This module owns no executor, queue, promotion gate or learning service. A frozen
recipe-case is an execution contract, NEVER an expected or actual output. The
actual output identity comes exclusively from an authenticated S05 receipt.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

from . import lineage as L, pantheon_contracts as PC, pantheon_runtime as R
from . import pantheon_verification as V, selection_pipeline as SP, work_orders as W
from .checkpoint_manager import Checkpoints
from .resources import config_path
from .storage import Store, _json

SCHEMA = "hive-pantheon-trial-v1"
CASE_SCHEMA = "hive-pantheon-recipe-case-v1"
PROCEDURE_SCHEMA = "hive-pantheon-trial-procedure-v1"
PREFIX = "pantheon/trial/"
SEAL_EVENT = "pantheon.trial_frozen"
REPORT_EVENT = "pantheon.trial_report_admitted"
CHECKER = "hive:s05:deterministic-exact-checker"
VERIFIER = "verifier:operator-envelope-reference@v1"
SCORE_UNIT = "s05_exact_reference_acceptance"
ROOT = Path(__file__).resolve().parents[2]
_SOURCE_LAYOUT = Path(__file__).resolve() == ROOT / "src/hive/pantheon_selection_bridge.py" and (ROOT / "pyproject.toml").is_file()
SOURCE_FILES = tuple("src/hive/" + x + ".py" for x in (
    "pantheon_selection_bridge", "pantheon_trials", "selection_pipeline", "pantheon_runtime", "pantheon_contracts",
    "pantheon_operators", "pantheon_operator_adapter", "pantheon_policy", "pantheon_verification", "work_orders",
    "task_control", "storage", "operator_runtime", "lineage", "checkpoint_manager", "run_state", "tool_descriptors",
    "resource_leases", "disk_admission", "resources", "bounded", "context_policy", "task_packet", "usage_ledger",
    "workflow_graph", "body_jobs", "slot_registry")) + ("configs/pantheon-verifiers.yaml", "configs/pantheon-capabilities.yaml", "configs/agent_context_policy.yaml", "configs/slots.yaml")


class TrialError(ValueError):
    pass


def _need(ok, message):
    if not ok:
        raise TrialError(message)


def _sha(value):
    return hashlib.sha256(value if isinstance(value, bytes) else _json(value).encode("utf-8")).hexdigest()


def champion_key(family, capabilities, fixture_version, regime):
    PC.qualified_reference(family, prefix="hive:family:")
    _need("@" in family and isinstance(fixture_version, str) and fixture_version, "versioned family and fixture required")
    _need(isinstance(capabilities, list) and capabilities, "capability set required")
    for cap in capabilities:
        PC.qualified_reference(cap, prefix="hive:cap:")
    _need(isinstance(regime, dict) and regime, "regime required")
    return {"family": family, "capability_ids": sorted(set(capabilities)), "fixture_version": fixture_version, "regime": regime}


def slot_binding(slot, key, activity):
    from . import slot_registry as SR
    slot = SR.resolve_slot(slot)
    _need(slot.startswith("slot:position:"), "trial binding requires a registered position")
    return {"slot": slot, "family": key["family"], "activity": activity, "regime": key["regime"],
            "champion_key": key, "authority": "existing selection checkpoint journal; display/routing only"}


def initialize(root, *, label):
    """Explicit opt-in on a NEW, empty disposable directory only. Never relabel."""
    _need(os.environ.get("HIVE_RESOURCE_FIXTURE") == "1", "HIVE_RESOURCE_FIXTURE=1 required")
    _need(isinstance(label, str) and label.strip(), "explicit fixture label required")
    p = _safe_root(root)
    _need(not p.exists() or p.is_dir() and not any(p.iterdir()), "refusing to relabel an existing nonempty Store/directory")
    inputs = p.with_name(p.name + ".trial-inputs")
    _need(not inputs.exists(), "disposable fixture input directory already exists")
    s = Store(p)
    try:
        Checkpoints(s).mark_fixture(label)
        inputs.mkdir()
        s.set(PREFIX + "owner", {"schema": SCHEMA, "label": label, "fixture_only": True, "input_root": str(inputs)})
    finally:
        s.close()
    return {"fixture_only": True, "label": label}


def _fixture(s, *, mutation=False):
    if mutation:
        _need(os.environ.get("HIVE_RESOURCE_FIXTURE") == "1", "HIVE_RESOURCE_FIXTURE=1 required")
    _need(Checkpoints(s).is_fixture() and (s.get(PREFIX + "owner") or {}).get("schema") == SCHEMA,
          "explicitly initialized trial fixture Store required")


def _safe_root(root):
    path = Path(root).resolve()
    normalized = str(path).replace("\\", "/").casefold()
    _need(normalized != "c:/hive-work/demo/c5d" and not normalized.startswith("c:/hive-work/demo/c5d/"), "canonical Store forbidden")
    return path


def _open_fixture(root):
    _need(os.environ.get("HIVE_RESOURCE_FIXTURE") == "1", "HIVE_RESOURCE_FIXTURE=1 required")
    root = _safe_root(root)
    snapshot = SP.open_readonly(root)
    try:
        _fixture(snapshot)
    finally:
        snapshot.close()
    return Store(root)


def _input_root(s):
    path = s.root.resolve().with_name(s.root.name + ".trial-inputs")
    _need((s.get(PREFIX + "owner") or {}).get("input_root") == str(path), "fixture input root differs")
    _need(path.is_dir() and path.resolve() == path and not path.is_symlink(), "fixture input root missing or redirected")
    return path


def _write_input(path, data):
    for ancestor in (path, *path.parents):
        if ancestor.exists():
            _need(not ancestor.is_symlink() and not (getattr(ancestor.lstat(), "st_file_attributes", 0) & 0x400), "fixture input path is redirected")
    path.parent.mkdir(parents=True, exist_ok=True)
    _need(not path.exists() or path.read_bytes() == data, "existing fixture input changed")
    if not path.exists():
        path.write_bytes(data)


def _source_path(relative):
    if relative.startswith("src/hive/"):
        return Path(__file__).resolve().parent / relative[len("src/hive/"):]
    if relative.startswith("configs/"):
        return config_path(relative[len("configs/"):])
    # Test-only extra public dependencies; the shipped manifest uses only the
    # fixed code/config paths above and never discovers arbitrary files.
    return ROOT / relative


def source_snapshot():
    files = {rel: _sha(_source_path(rel).read_bytes()) for rel in SOURCE_FILES}
    head = None
    if _SOURCE_LAYOUT:
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    return {"schema": "hive-trial-source-snapshot-v1", "git_commit": head, "dirty": True if _SOURCE_LAYOUT else None,
            "layout": "source_dirty_engineering_snapshot" if _SOURCE_LAYOUT else "installed_byte_snapshot",
            "source_files": files, "source_sha256": _sha(files),
            "note": "Immutable byte manifest; repository source is dirty, installed bytes have no repository revision. Neither is a clean accepted learning source."}


def _source(s, ref):
    manifest = s.read_artifact(ref)
    _need(manifest.get("schema") == "hive-trial-source-snapshot-v1" and manifest["source_sha256"] == _sha(manifest["source_files"]),
          "source snapshot identity invalid")
    _need(set(manifest["source_files"]) == set(SOURCE_FILES), "source snapshot dependency set differs")
    for rel, digest in manifest["source_files"].items():
        _need(_sha(_source_path(rel).read_bytes()) == digest, "source drift: " + rel)
    return manifest


def _procedure(s, meta):
    body = s.read_artifact(meta["candidate_ref"])
    _need(meta["kind"] == "procedure" and body.get("schema") == PROCEDURE_SCHEMA, "typed recipe procedure required")
    recipe = PC.validate_recipe(s.read_artifact(body["recipe_ref"]))
    _need(recipe["recipe_id"] == body["recipe_id"], "recipe identity changed")
    _source(s, body["source_manifest_ref"])
    return body


def _bound(s, row):
    _need(row.get("schema") == CASE_SCHEMA, "recipe-case schema required")
    job = s.get(W.JOB + row["job_id"])
    _need(job is not None, "recipe-case job missing")
    binding = R.execution_binding(s, job)
    _need(binding is not None and binding["authority_ref"] == row["binding_authority_ref"], "stale recipe-case binding")
    for key in ("recipe_id", "recipe_ref", "task_ref", "definition_ref", "mapping", "fingerprints", "verification_plan"):
        _need(row[key] == binding[key], "changed recipe-case " + key)
    saved = s.read_artifact(job["definition_ref"])
    task = s.read_artifact(binding["task_ref"])
    recipe = s.read_artifact(binding["recipe_ref"])
    _need(R._fingerprints(s, job, task, recipe, saved, saved["input_manifest"]) == row["fingerprints"], "recipe/tool/source fingerprints changed")
    case = s.read_artifact(row["case_ref"])
    proc = s.read_artifact(row["procedure_ref"])
    payload = dict(case["input"], **proc["payload_settings"])
    _need(s.read_artifact(row["payload_ref"]) == payload, "input settings differ from frozen procedure/case")
    _need(saved["input_manifest"] == {R.input_name(1): _sha(_json(payload).encode("utf-8"))}, "frozen input manifest differs")
    _need(len(binding["mapping"]) == len(binding["verification_plan"]) == 1, "one checked operator step required")
    check = binding["verification_plan"][0]
    acceptance = s.read_artifact(check["acceptance_ref"])
    _need(check["step"] == 1 and check["output"] == "envelope.json" and check["verifier_id"] == VERIFIER,
          "fixed exact operator-envelope checker required")
    _need(acceptance == {"kind": "operator-envelope-reference", "tool_id": proc["tool"], "compare": "subset",
                         "reference_ref": case["reference_ref"], "reference_kind": "synthetic_fixture"}
          and check["input_refs"] == [case["reference_ref"]], "acceptance/reference pin differs")
    _source(s, row["source_manifest_ref"])
    return job, binding


def validate_registration(s, meta, refs):
    _fixture(s)
    _need(meta["output_refs"] == [], "typed recipe candidates cannot preregister expected outputs")
    _need(isinstance(refs, list) and refs and len(refs) == len(set(refs)), "unique recipe-case refs required")
    proc = _procedure(s, meta)
    ids = []
    for ref in refs:
        row = s.read_artifact(ref)
        _need(row["procedure_ref"] == meta["candidate_ref"] and row["recipe_id"] == proc["recipe_id"], "foreign recipe-case")
        _bound(s, row)
        ids.append(row["case_id"])
    _need(len(ids) == len(set(ids)), "duplicate recipe-case assignment")


def _assignments(s, spec):
    _fixture(s)
    _need(spec["evidence_class"] == "controlled_fixture" and spec["retention_mode"] == "same_source_mechanism"
          and spec["output_type"] == "scalar" and spec["unit"] == SCORE_UNIT and spec["direction"] == "higher",
          "recipe trials are controlled fixture scalar mechanism checks only")
    assignments = []
    key = spec["operating_conditions"]["champion_key"]
    _need(spec["requirement"].get("champion_key") == key, "requirement/champion scope differs")
    for candidate in spec["candidates"]:
        meta = L.metadata_of(s, candidate)
        validate_registration(s, meta, meta.get("recipe_case_refs"))
        rows = [s.read_artifact(ref) for ref in meta["recipe_case_refs"]]
        _need(sorted(r["case_id"] for r in rows) == sorted(c["case_id"] for c in spec["cases"]), "frozen case assignment differs")
        for row in rows:
            case = next(c for c in spec["cases"] if c["case_id"] == row["case_id"])
            _need(row["case_ref"] in case["refs"], "case input/reference is not frozen in comparison")
            _need(row["source_manifest_ref"] == spec["operating_conditions"]["source_manifest_ref"], "comparison source differs")
            task = s.read_artifact(row["task_ref"])
            _need(task["family"] == key["family"] and sorted(task["capability_ids"]) == key["capability_ids"]
                  and task["mode"] == key["regime"]["mode"] and task["activity"] == "PRACTICE" and task["risk"] == "R1", "task/champion scope differs")
            assignments.append((candidate, row))
    _need(len({r["job_id"] for _, r in assignments}) == len(assignments), "job reused across arm/case assignments")
    return assignments


def _seal(s, cid):
    events = [e for e in s.iter_events(cid) if e["event_type"] == SEAL_EVENT]
    _need(len(events) == 1, "comparison has no unique owner freeze event")
    event = events[0]
    payload = s.read_artifact(event["envelope"]["evidence_ref"])
    _need(payload == {"comparison": cid, "frozen_ref": f"artifacts/{cid}.json"}, "comparison freeze event changed")
    return event


def validate_freeze(s, spec):
    assignments = _assignments(s, spec)
    cid = _sha(spec)
    sealed = [e for e in s.iter_events(cid) if e["event_type"] == SEAL_EVENT]
    if sealed:
        return validate_chronology(s, spec)
    for _, row in assignments:
        job, _ = _bound(s, row)
        _need(not job.get("steps") and not any("attempt_" in e["event_type"] for e in s.iter_events(row["job_id"])),
              "cannot preregister an already-executed job")


def seal_comparison(s, cid):
    # One existing SQLite writer lock closes the check/seal race with execution.
    s.db.execute("BEGIN IMMEDIATE")
    try:
        spec, _ = SP.frozen(s, cid)
        validate_freeze(s, spec)
        if not any(e["event_type"] == SEAL_EVENT for e in s.iter_events(cid)):
            s.record_evidence(cid, SEAL_EVENT, {"comparison": cid, "frozen_ref": f"artifacts/{cid}.json"}, event_id="trial-freeze:" + cid)
        s.db.execute("COMMIT")
    except BaseException:
        s.db.execute("ROLLBACK")
        raise


def validate_chronology(s, spec):
    event = _seal(s, _sha(spec))
    for _, row in _assignments(s, spec):
        history = list(s.iter_events(row["job_id"]))
        _need(any(e["event_type"] == "pantheon.bound" and e["seq"] < event["seq"] for e in history), "job not bound before freeze")
        _need(all(e["seq"] > event["seq"] for e in history if "attempt_" in e["event_type"]), "execution predates freeze")


def validate_output(s, spec, candidate, case_id, output_ref):
    """Hardcoded owner resolver. No callbacks, booleans or positive allowlists."""
    validate_chronology(s, spec)
    meta = L.metadata_of(s, candidate)
    rows = [s.read_artifact(ref) for ref in meta["recipe_case_refs"]]
    row = next((r for r in rows if r["case_id"] == case_id), None)
    _need(row is not None, "unassigned recipe-case")
    _bound(s, row)
    view = R.inspect_bound(s, row["job_id"])
    _need(not view["problems"] and view["qualification"]["fingerprint_current"], "stale or unauthenticated runtime evidence")
    checks = view["verification"]["checks"]
    _need(len(checks) == 1 and checks[0]["status"] == "valid", "executed S05 verdict missing/invalid")
    body = V.read_verdict(s, checks[0]["receipt_id"])
    V.validate_stored_claim(s, body["claim"])
    request = body["evidence"]["request"]
    _need(request["artifact_ref"] == output_ref, "actual executed output identity differs")
    _need(body["claim"]["artifact_id"] == f"hive:artifact:{row['job_id']}/step-1/envelope.json/canonical-json", "foreign output receipt")
    check = row["verification_plan"][0]
    _need(request["acceptance_ref"] == check["acceptance_ref"] and request["input_refs"] == check["input_refs"], "verdict uses foreign reference")
    return body, view, row


def validate_check(s, spec, check):
    body, _, _ = validate_output(s, spec, check["candidate"], check["case_id"], check["output_ref"])
    value = 1.0 if body["receipt"]["outcome"] == "accepted" else 0.0
    _need(check["comparison"] == _sha(spec) and check["evaluator_sha256"] == spec["evaluator"]["sha256"], "foreign comparison/checker pins")
    _need(check["checker"] == spec["evaluator"]["identity"] == CHECKER and check["scope"] == "scalar"
          and check["output_type"] == "scalar" and check["independence_key"] == "s05-exact-mechanism"
          and check["unit"] == spec["unit"] == SCORE_UNIT and check["value"] == value and type(check["value"]) in (int, float)
          and check["verdict"] is None and check["receipt_refs"] == [_receipt_ref(s, body["id"])],
          "selection check is not derived from the authenticated S05 verdict")
    return body


def validate_report(s, spec, report):
    validate_chronology(s, spec)
    rows = [s.read_artifact(ref) for ref in L.metadata_of(s, report["candidate"])["recipe_case_refs"]]
    row = next(r for r in rows if r["case_id"] == report["case_id"])
    view = R.inspect_bound(s, row["job_id"])
    _need(not view["problems"] and view["qualification"]["fingerprint_current"], "stale or unauthenticated runtime report")
    checks = view["verification"]["checks"]
    status = "COMPLETED" if len(checks) == 1 and checks[0]["status"] == "valid" else (
        "FAILED_INFRA" if view["canonical"]["state"] in ("BLOCKED", "FAILED") else "UNFINISHED")
    _need(report["status"] == status, "report status differs from actual executed evidence")
    _need(report["effort"] == _effort_delta(s, spec, report["candidate"], report["case_id"], view, report["attempt"]),
          "report cost differs from actual runtime cost")
    _need((report.get("detail") or {}).get("job_id") == row["job_id"], "report job identity differs")
    detail = report.get("detail") or {}
    if "costs" in detail:
        _need(detail["costs"] == dict(view["costs"], ram_bytes=None, energy_joules=None), "report detail cost differs")


def record_report(s, spec, report, ref):
    """Seal admitted bytes and their canonical observation under the writer lock."""
    _need(s.db.in_transaction, "report admission needs the Store writer transaction")
    jid = report["detail"]["job_id"]
    projected = s.project_job(jid)
    _need(not projected["gaps"] and projected["record"] == s.get(W.JOB + jid), "report job projection differs")
    snapshot = {k: v for k, v in projected["record"].items() if k != "event_cursor"}
    s.record_evidence(_sha(spec), REPORT_EVENT,
        {"comparison": _sha(spec), "frozen_ref": f"artifacts/{_sha(spec)}.json", "report_ref": ref,
         "job_id": jid, "job_snapshot_ref": s.put_artifact(snapshot)},
        event_id="trial-report:" + _sha(spec) + ":" + ref)


def validate_report_history(s, spec):
    """Reauthenticate ordered reports against admission and historical job costs.

    Old UNFINISHED observations remain historical even after the job completes.
    The mutable outcomes index is never authority for replacing/dropping rows.
    """
    cid = _sha(spec)
    events = [e for e in s.iter_events(cid) if e["event_type"] == REPORT_EVENT]
    admissions = [s.read_artifact(e["envelope"]["evidence_ref"]) for e in events]
    refs = s.get("selection/outcomes/" + cid, [])
    _need(refs == [a["report_ref"] for a in admissions], "retained report index differs from owner admission history")
    seal = _seal(s, cid)
    rows = {(candidate, r["case_id"]): r for candidate, r in _assignments(s, spec)}
    previous, reports = {}, []
    for event, admission in zip(events, admissions):
        _need(event["seq"] > seal["seq"] and admission["comparison"] == cid
              and admission["frozen_ref"] == f"artifacts/{cid}.json", "report admission freeze differs")
        report = s.read_artifact(admission["report_ref"])
        key = (report["candidate"], report["case_id"])
        _need(key in rows and report["kind"] == "selection_report" and report["comparison"] == cid
              and report["frozen_ref"] == admission["frozen_ref"], "retained report binding differs")
        _need(report["evaluator"] == {k: spec["evaluator"][k] for k in ("identity", "version", "sha256")}, "retained evaluator differs")
        row = rows[key]
        _need(admission["job_id"] == report["detail"]["job_id"] == row["job_id"], "retained report job differs")
        projected = s.project_job(row["job_id"], through_seq=event["seq"] - 1)
        _need(not projected["gaps"] and projected["record"] is not None, "historical report job projection differs")
        job = {k: v for k, v in projected["record"].items() if k != "event_cursor"}
        _need(s.read_artifact(admission["job_snapshot_ref"]) == job and job["definition_ref"] == row["definition_ref"],
              "report observation does not match historical canonical job")
        attempt, spent = previous.get(key, (0, 0.0))
        _need(type(report["attempt"]) is int and report["attempt"] == attempt + 1, "retained report attempt order differs")
        total = round(float((job.get("usage") or {}).get("active_s") or 0), 3)
        delta = round(total - spent, 3)
        _need(delta >= 0 and report["effort"] == {"calls": 0, "wall_s": delta}, "retained report cost differs from historical runtime cost")
        _need(report["status"] in ("COMPLETED", "FAILED_INFRA", "UNFINISHED"), "retained report status differs")
        if report["status"] == "FAILED_INFRA":
            _need(job["state"] in ("BLOCKED", "FAILED"), "historical failed status differs")
        previous[key] = (report["attempt"], total)
        reports.append(report)
    return reports


def _effort_delta(s, spec, candidate, case_id, view, attempt):
    previous = validate_report_history(s, spec)
    spent = sum((r.get("effort") or {}).get("wall_s", 0) for r in previous
                if r["candidate"] == candidate and r["case_id"] == case_id and r["attempt"] < attempt)
    delta = round(view["costs"]["wall_s"] - spent, 3)
    _need(delta >= 0, "historical report costs exceed authenticated runtime cost")
    return {"calls": 0, "wall_s": delta}


def _read(s, cid):
    ref = s.get(PREFIX + cid)
    _need(ref is not None, "unknown trial")
    trial = s.read_artifact(ref)
    _need(trial["comparison"] == cid, "trial/comparison binding broken")
    spec, _ = SP.frozen(s, cid)
    _need(trial.get("schema") == SCHEMA and set(trial["candidates"]) == {"baseline", "challenger"}
          and sorted(trial["candidates"].values()) == spec["candidates"] and trial["candidates"]["baseline"] == spec["incumbent"],
          "trial candidates differ from frozen selection authority")
    _need(trial["source_manifest_ref"] == spec["operating_conditions"]["source_manifest_ref"]
          and trial["champion_key"] == spec["operating_conditions"]["champion_key"], "trial scope differs from frozen authority")
    expected = {arm: {s.read_artifact(ref)["case_id"]: s.read_artifact(ref)["job_id"]
                      for ref in L.metadata_of(s, candidate)["recipe_case_refs"]} for arm, candidate in trial["candidates"].items()}
    _need(trial["jobs"] == expected, "trial job routing differs from frozen recipe-case assignments")
    plan = s.read_artifact(trial["plan_ref"])
    _need(validate_plan(plan) == trial["champion_key"], "trial plan scope differs")
    for arm in plan["arms"]:
        candidate = trial["candidates"][arm["id"]]
        proc = s.read_artifact(L.metadata_of(s, candidate)["candidate_ref"])
        _need(proc["recipe_id"] == PC.validate_recipe(arm["recipe"])["recipe_id"] and proc["tool"] == arm["tool"]
              and proc["payload_settings"] == arm["payload_settings"], "trial plan method differs from frozen procedure")
        declarations = {s.read_artifact(ref)["case_id"]: s.read_artifact(s.read_artifact(ref)["case_ref"])
                        for ref in L.metadata_of(s, candidate)["recipe_case_refs"]}
        _need({c["id"] for c in plan["cases"]} == set(declarations), "trial plan cases differ")
        for case in plan["cases"]:
            decl = declarations[case["id"]]
            _need(decl["input"] == case["input"] and s.read_artifact(decl["reference_ref"]) == case["reference"], "trial plan input/reference differs")
    return trial


def validate_plan(plan):
    """Bounded operator-only public engineering plan, with handwritten references."""
    _need(isinstance(plan, dict) and set(plan) == {"schema", "family", "capability_ids", "fixture_version", "regime", "slot", "activity", "arms", "cases"},
          "plan has missing/unsupported fields (models/R2/R3/pack/outcome unsupported)")
    _need(plan["schema"] == SCHEMA and plan["activity"] == "PRACTICE", "fixture PRACTICE plan required")
    key = champion_key(plan["family"], plan["capability_ids"], plan["fixture_version"], plan["regime"])
    _need(plan["regime"] == {"mode": "practice", "profile": "profile.cpu", "latency": "batch"}, "only CPU batch practice regime supported")
    slot_binding(plan["slot"], key, plan["activity"])
    _need(isinstance(plan["arms"], list) and len(plan["arms"]) == 2, "exactly baseline/challenger required")
    _need([a.get("id") for a in plan["arms"]] == ["baseline", "challenger"], "ordered baseline/challenger required")
    tools = {t["tool_id"]: t for t in R.PO.list_tools()}
    for arm in plan["arms"]:
        _need(set(arm) == {"id", "tool", "recipe", "payload_settings"}, "unsupported arm fields")
        _need(arm["tool"] in tools and [tools[arm["tool"]]["capability"]] == key["capability_ids"], "operator/capability mismatch")
        recipe = PC.validate_recipe(arm["recipe"])
        _need(len(recipe["nodes"]) == 1 and recipe["verifier"] == VERIFIER, "one operator node with fixed S05 checker required")
        _need(isinstance(arm["payload_settings"], dict) and set(arm["payload_settings"]) <= {"method"}, "only fixed method payload setting supported")
        if arm["payload_settings"]:
            _need(arm["tool"] == "pantheon.lexrank" and arm["payload_settings"]["method"] in ("naive_substring", "tokenized_bm25"),
                  "unsupported deterministic method (models are not executable)")
    cases = plan["cases"]
    _need(isinstance(cases, list) and 2 <= len(cases) <= 8, "2..8 public cases required")
    _need(len({c["id"] for c in cases}) == len(cases) and {c["split"] for c in cases} == {"evaluation", "retention"}, "unique evaluation/retention cases required")
    for case in cases:
        _need(set(case) == {"id", "split", "input", "reference"} and isinstance(case["input"], dict) and isinstance(case["reference"], dict), "public input and handwritten reference required")
        _need(re.fullmatch(r"[a-zA-Z0-9_-]{1,60}", case["id"]), "safe bounded case id required")
        _need(not any(k in case["input"] for arm in plan["arms"] for k in arm["payload_settings"]), "method setting overlaps case input")
    return key


def _package(plan, arm, case, input_path):
    from . import pantheon_operators as PO
    meta = next(t for t in PO.list_tools() if t["tool_id"] == arm["tool"])
    task = {"task_id": "hive:task:trial-" + _sha({"plan": plan, "arm": arm["id"], "case": case})[:24], "task_rev": 1,
            "objective": "Execute one public synthetic operator fixture; exact reference is owner-authored, never producer-generated.",
            "family": plan["family"], "capability_ids": [meta["capability"]], "mode": "practice", "activity": "PRACTICE", "constraints": {}, "risk": "R1",
            "acceptance": {"required_outputs": ["envelope.json"], "checks": [{"step": 1, "output": "envelope.json", "verifier": VERIFIER,
                "acceptance": {"kind": "operator-envelope-reference", "tool_id": arm["tool"], "compare": "subset"},
                "reference": case["reference"], "reference_kind": "synthetic_fixture"}]},
            "budget": {"input_tokens": 0, "output_tokens": 0, "context_tokens": 0, "wall_seconds": 300, "spend": 0, "attempts": 1}}
    order = {"schema": "hive-work-order-v1", "goal": "One fixed public trial case", "input": str(input_path),
             "steps": [{"capability": arm["tool"], "attempts": 1, "args": {"input": R.input_name(1)}}], "wall_s": 120}
    return task, arm["recipe"], order


def freeze(root, plan):
    key = validate_plan(plan)
    s = _open_fixture(root)
    try:
        _fixture(s, mutation=True)
        plan_sha = _sha(plan)
        old = s.get(PREFIX + "plan/" + plan_sha)
        if old:
            validate_chronology(s, SP.frozen(s, old)[0])
            return _read(s, old)
        # Validate every package before submitting ANY canonical job.
        for arm in plan["arms"]:
            for case in plan["cases"]:
                task, recipe, order = _package(plan, arm, case, _input_root(s) / plan_sha / arm["id"] / case["id"])
                support = R.support(task, recipe, order)
                _need(support["executable"], "runtime refuses plan: " + str(support))
        source_ref = s.put_artifact(source_snapshot())
        common_ref = s.put_artifact({"public_synthetic_fixture": plan["fixture_version"], "scope": "shared engineering mechanism, not dataset holdout"})
        requirement = {"id": "hive:trial:" + _sha(key), "revision": "v1", "champion_key": key}
        cases, candidates, jobs = [], {}, {}
        for case in plan["cases"]:
            ref = s.put_artifact({"case_id": case["id"], "input": case["input"], "reference_ref": s.put_artifact(case["reference"])})
            cases.append({"case_id": case["id"], "group": "shared-public-fixture", "split": case["split"], "refs": [common_ref, ref]})
        for arm in plan["arms"]:
            recipe = PC.validate_recipe(arm["recipe"])
            proc = {"schema": PROCEDURE_SCHEMA, "recipe_ref": s.put_artifact(recipe), "recipe_id": recipe["recipe_id"], "tool": arm["tool"],
                    "payload_settings": arm["payload_settings"], "source_manifest_ref": source_ref,
                    "provenance": "manually fixed deterministic recipe and method; no model evidence"}
            proc_ref = s.put_artifact(proc)
            rows, jobs[arm["id"]] = [], {}
            for case, case_decl in zip(plan["cases"], cases):
                path = _input_root(s) / plan_sha / arm["id"] / case["id"]
                payload = dict(case["input"], **arm["payload_settings"])
                data = _json(payload).encode("utf-8")
                file = path / R.input_name(1)
                _write_input(file, data)
                task, recipe, order = _package(plan, arm, case, path)
                sub = R.submit(s, task, recipe, order, intent_id="trial-" + plan_sha + "-" + arm["id"] + "-" + case["id"])
                binding = sub["binding"]
                row = {"schema": CASE_SCHEMA, "case_id": case["id"], "case_ref": case_decl["refs"][1], "job_id": sub["job_id"],
                       "procedure_ref": proc_ref, "payload_ref": s.put_artifact(payload), "source_manifest_ref": source_ref,
                       "binding_authority_ref": binding["authority_ref"], **{k: binding[k] for k in
                           ("recipe_id", "recipe_ref", "task_ref", "definition_ref", "mapping", "fingerprints", "verification_plan")}}
                rows.append(s.put_artifact(row))
                jobs[arm["id"]][case["id"]] = sub["job_id"]
            candidates[arm["id"]] = SP.register_candidate(s, kind="procedure", requirement=requirement, candidate_ref=proc_ref,
                output_refs=[], recipe_case_refs=rows, method_lineage=["fixed-deterministic:" + arm["id"]], source_refs=[source_ref],
                applicability={"preconditions": ["explicit disposable fixture Store, exact source and operator pins, CPU batch PRACTICE"]},
                predictions=[{"claim": "Fixed method is checked against the same handwritten public references; no empirical gain assumed."}], author="fixture-trial-engineer")
        evaluator = {"identity": CHECKER, "version": "v1", "path": str(Path(V.__file__).resolve()), "sha256": _sha(Path(V.__file__).read_bytes()),
                     "dependencies": [{"path": str(_source_path(p)), "role": "code", "sha256": _sha(_source_path(p).read_bytes())}
                                      for p in SOURCE_FILES if _source_path(p).resolve() != Path(V.__file__).resolve()]}
        cid = SP.freeze(s, requirement=requirement, candidates=list(candidates.values()), incumbent=candidates["baseline"], evaluator=evaluator,
            cases=cases, operating_conditions={"source_manifest_ref": source_ref, "champion_key": key, "fixture_only": True},
            retention={"holder": CHECKER, "case_ids": [c["id"] for c in plan["cases"] if c["split"] == "retention"]},
            output_type="scalar", unit=SCORE_UNIT, direction="higher", author="fixture-trial-engineer",
            evidence_class="controlled_fixture", retention_mode="same_source_mechanism")
        trial = {"schema": SCHEMA, "comparison": cid, "plan_ref": s.put_artifact(plan), "candidates": candidates, "jobs": jobs,
                 "source_manifest_ref": source_ref, "champion_key": key, "slot_binding": slot_binding(plan["slot"], key, plan["activity"]),
                 "fixture_only": True, "qualification": "UNKNOWN", "natural_learning_acceptance": False,
                 "unverified_reasons": ["source_not_cleanly_pinned", "controlled_fixture_only", "independent_learning_receipt_chain_missing"]}
        s.set(PREFIX + cid, s.put_artifact(trial))
        s.set(PREFIX + "plan/" + plan_sha, cid)
        return trial
    finally:
        s.close()


def _receipt_ref(s, rid):
    return next(e["envelope"]["after_ref"] for e in s.iter_events(V.PREFIX + rid) if e["event_type"] == V.EVENT)


def run(root, cid):
    s = _open_fixture(root)
    try:
        _fixture(s, mutation=True)
        trial = _read(s, cid)
        spec, fref = SP.frozen(s, cid)
        validate_chronology(s, spec)  # all bindings before ANY new effect
        validate_report_history(s, spec)
        for arm, candidate in trial["candidates"].items():
            for case_id, jid in trial["jobs"][arm].items():
                existing = [s.read_artifact(ref) for ref in s.get("selection/outcomes/" + cid, [])]
                previous = [r for r in existing if r["candidate"] == candidate and r["case_id"] == case_id]
                if previous and previous[-1]["status"] in ("COMPLETED", "FAILED_INFRA"):
                    continue
                R.run(s, jid)
                view = R.inspect_bound(s, jid)
                check_rows = view["verification"]["checks"]
                checks, out = [], None
                status = "UNFINISHED"
                if len(check_rows) == 1 and check_rows[0]["status"] == "valid":
                    body = V.read_verdict(s, check_rows[0]["receipt_id"])
                    out = body["evidence"]["request"]["artifact_ref"]
                    validate_output(s, spec, candidate, case_id, out)
                    checks = [SP.make_check(s, comparison=cid, candidate=candidate, case_id=case_id, output_ref=out,
                        evaluator_sha256=spec["evaluator"]["sha256"], checker=CHECKER, independence_key="s05-exact-mechanism",
                        scope="scalar", output_type="scalar", value=1.0 if body["receipt"]["outcome"] == "accepted" else 0.0, unit=SCORE_UNIT,
                        receipt_refs=[_receipt_ref(s, body["id"])], note="Only the scoped handwritten-reference property; no capability qualification.")]
                    status = "COMPLETED"
                elif view["canonical"]["state"] in ("BLOCKED", "FAILED"):
                    status = "FAILED_INFRA"
                SP.ingest(s, cid, {"comparison": cid, "frozen_ref": fref, "candidate": candidate, "case_id": case_id, "attempt": len(previous) + 1,
                    "evaluator": {k: spec["evaluator"][k] for k in ("identity", "version", "sha256")}, "status": status,
                    "output_ref": out, "check_refs": checks, "effort": _effort_delta(s, spec, candidate, case_id, view, len(previous) + 1),
                    "detail": {"job_id": jid, "costs": dict(view["costs"], ram_bytes=None, energy_joules=None), "problems": view["problems"]}})
        latest = {}
        for ref in s.get("selection/outcomes/" + cid, []):
            report = s.read_artifact(ref)
            latest[report["candidate"], report["case_id"]] = report
        if all(r["status"] in ("COMPLETED", "FAILED_INFRA") for r in latest.values()):
            SP.decide(s, cid)
    finally:
        s.close()
    return inspect(root, cid)


def inspect(root, cid):
    s = SP.open_readonly(_safe_root(root))
    try:
        trial = _read(s, cid)
        spec, _ = SP.frozen(s, cid)
        d = SP.evaluate(s, cid)
        errors = []
        try:
            validate_chronology(s, spec)
            authenticated_reports = validate_report_history(s, spec)
        except (ValueError, KeyError, OSError) as exc:
            errors.append(str(exc))
            authenticated_reports = None
        active = SP.active(s)
        retained = active["active"] if active and active["requirement_sha256"] == spec["requirement_sha256"] else spec["incumbent"]
        metrics = {}
        for arm, candidate in trial["candidates"].items():
            verdicts = [v for v in d["verdicts"] if v["candidate"] == candidate]
            accepted = sum(v["verdict"] == "SCORED" and v["value"] == 1.0 for v in verdicts)
            recorded = [r for r in authenticated_reports or [] if r["candidate"] == candidate]
            wall = None if authenticated_reports is None else sum(r["effort"]["wall_s"] for r in recorded)
            unknown = sum(v["verdict"] == "UNKNOWN" for v in verdicts)
            metrics[arm] = {"assigned": len(verdicts), "accepted_exact_reference": accepted,
                            "rejected_exact_reference": sum(v["verdict"] == "SCORED" and v["value"] == 0.0 for v in verdicts),
                            "unknown": unknown, "p_correct_completed": None if unknown or errors else accepted / len(verdicts),
                            "wall_s": wall, "wall_s_per_correct_completion": wall / accepted if wall is not None and accepted else None,
                            "meaning": "Only exact reference property on this public synthetic engineering fixture."}
        reused = []
        for row in s.db.execute("SELECT value FROM kv WHERE key LIKE ? ORDER BY key", (PREFIX + "reuse/" + cid + "/%",)):
            ref = json.loads(row[0])
            record = s.read_artifact(ref)
            current = R.inspect_bound(s, record["job_id"])
            bad = errors + current["problems"]
            _need(record["source_comparison"] == cid and record["candidate"] in spec["candidates"], "foreign reuse record")
            if current["recipe"]["recipe_id"] != record["recipe_id"] or current["run_fingerprint"] != record["run_fingerprint"]:
                bad = bad + ["reuse recipe/run binding differs"]
            reused.append({"historical_ref": ref, "historical_record": record, "status": "UNKNOWN" if bad else "valid",
                           "accepted_now": not bad and current["acceptance"]["verified"], "problems": bad})
        return {"trial": trial, "evaluation": d, "no_gain": None if d["unknown"] or errors else d["winner"] in (None, spec["incumbent"]), "retained_candidate": retained,
                "problems": errors, "checkpoint": s.get("current_checkpoint"), "active": active,
                "costs": {"model_calls": 0, "spend": 0, "wall_s": d["effort"]["wall_s"], "ram_bytes": None, "energy_joules": None},
                "reuse": reused,
                "metrics": metrics, "scope": "public synthetic engineering comparison; no dataset holdout, model assistance, capability qualification or natural learning acceptance"}
    finally:
        s.close()


def activate(root, cid):
    s = _open_fixture(root)
    try:
        _fixture(s, mutation=True)
        _read(s, cid)
        current = SP.active(s)
        if current and current["comparison"] == cid:
            spec, _ = SP.frozen(s, cid)
            validate_chronology(s, spec)
            _need(SP.evaluate(s, cid)["winner"] == current["active"], "active trial no longer reproduces")
            return {"checkpoint": s.get("current_checkpoint"), "incumbent_checkpoint": s.get("previous_checkpoint"), "promoted": True, "fixture_only": True, "duplicate": True}
        return dict(SP.activate(s, cid, fixture=True), fixture_only=True)
    finally:
        s.close()


def rollback(root, target, expected_current):
    s = _open_fixture(root)
    try:
        _fixture(s, mutation=True)
        return SP.revert(s, target, expected_current)
    finally:
        s.close()


def reuse(root, cid, case):
    """Later disjoint public fixture reuse through active checkpoint recipe, or
    retained frozen incumbent on no gain. No model/procedure-memory claim."""
    _need(isinstance(case, dict) and set(case) == {"id", "input", "reference"}, "later public fixture input/reference required")
    _need(isinstance(case["input"], dict) and isinstance(case["reference"], dict), "later public input/reference must be mappings")
    s = _open_fixture(root)
    try:
        _fixture(s, mutation=True)
        trial = _read(s, cid)
        spec, _ = SP.frozen(s, cid)
        validate_chronology(s, spec)
        decision = SP.decide(s, cid)
        _need(SP.evaluate(s, cid) == {k: v for k, v in decision.items() if k not in ("decision_ref", "kind")}, "decision no longer reproduces")
        plan = s.read_artifact(trial["plan_ref"])
        _need(_sha(case["input"]) not in {_sha(c["input"]) for c in plan["cases"]}, "reuse input is not disjoint from public comparison inputs")
        policy = SP.active(s)
        if decision["decision"] == "SELECTED":
            _need(policy and policy["comparison"] == cid and policy["active"] == decision["winner"], "selected recipe must be fixture-activated before reuse")
            candidate = policy["active"]
        else:
            _need(not decision["unknown"] and not decision.get("reasons", []) or decision.get("reasons") == ["tie or insufficient independent group evidence"], "incomplete/stale trial cannot reuse")
            candidate = spec["incumbent"]
        arm = next(a for a in plan["arms"] if trial["candidates"][a["id"]] == candidate)
        procedure = _procedure(s, L.metadata_of(s, candidate))
        _need(not set(case["input"]) & set(procedure["payload_settings"]), "later input cannot override the frozen method")
        token = _sha({"comparison": cid, "candidate": candidate, "case": case})
        path = _input_root(s) / "reuse" / token
        payload = dict(case["input"], **procedure["payload_settings"])
        file = path / R.input_name(1)
        data = _json(payload).encode("utf-8")
        _write_input(file, data)
        task, recipe, order = _package(plan, arm, case, path)
        _need(PC.validate_recipe(recipe)["recipe_id"] == procedure["recipe_id"], "active recipe identity differs")
        sub = R.submit(s, task, recipe, order, intent_id="trial-reuse-" + token)
        _need(_seal(s, cid)["seq"] < next(e["seq"] for e in s.iter_events(sub["job_id"]) if e["event_type"] == "pantheon.bound"), "reuse was not later than freeze")
        view = R.run(s, sub["job_id"])
        result = {"label": "later disjoint public fixture reuse", "candidate": candidate, "job_id": sub["job_id"],
                  "recipe_ref": procedure["recipe_ref"], "recipe_id": procedure["recipe_id"], "source_comparison": cid,
                  "reuse_kind": "deterministic_recipe_replay", "model_assisted": False, "qualification": "UNKNOWN", "fixture_only": True,
                  "acceptance": view["acceptance"], "costs": dict(view["costs"], ram_bytes=None, energy_joules=None),
                  "verification": view["verification"], "problems": view["problems"], "run_fingerprint": view["run_fingerprint"]}
        result["output_manifest"] = [{"step": v["step"], "outputs": v["outputs"]} for v in view["steps"]]
        result["result_ref"] = (view.get("result") or {}).get("ref")
        key = PREFIX + "reuse/" + cid + "/" + token
        ref = s.put_artifact(result)
        _need(s.get(key) in (None, ref), "reuse evidence changed")
        if s.get(key) is None:
            s.set(key, ref)
        return result
    finally:
        s.close()
