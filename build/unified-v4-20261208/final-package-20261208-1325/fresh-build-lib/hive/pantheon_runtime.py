"""HIVE v4 runtime bridge: attaches an immutable Pantheon task contract + recipe to ONE existing typed work order.

Nothing here schedules, queues, executes tools, grants authority or promotes anything. It reuses, unchanged:
  task_control.intent   once-only PREPARED outbox, stale-revision control intents (submit = new_task, halt = pause, resume)
  work_orders           submission, the executor (run_job: STOP, supervisor pause, held pause, leases), invocation receipts
  pantheon_contracts    task/recipe validation, fingerprints, risk, claim/effect gates
  slot_registry         recipe admission for a bound position
  pantheon_policy       S08 deterministic receipts for confined R0 Look / R1 Make output (read by the executor at every effect)
  pantheon_verification S05 exact-property verdicts, run automatically ONLY for checks the task's acceptance requested
Binding adds immutable submission/authority pins and evidence-only events. The
canonical executor authenticates them at queue, dispatch and effect boundaries;
ordinary legacy orders retain their existing path.

Executable path (everything else is refused with a reason, never faked):
  RCP01 / RCP02, topology RULES, zero models; tools: site.audit, site.preview (original site directory) and the six registered
  deterministic operators pantheon.arith/pyast/lexrank/fields/contradict/docparse (one frozen step-N.input.json payload each, run
  through the registered-subprocess adapter); risk R1 ("Make" inside the Store's output folder); no spend, no network, no extra
  permission. Markers: OBS from the executor's own exact observer receipt after the output bytes are re-hashed here; VER/REF only
  from an S05 receipt that `pantheon_verification` issued for an acceptance check bound at submit (or explicit `pantheon verify`).
  No S05 check requested = no VER. A refused operator result is never an accepted step. User grants cannot be supplied here at all.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import operator_runtime as O
from . import pantheon_contracts as PC
from . import pantheon_operators as PO
from . import pantheon_policy as PP
from . import task_control as TC
from . import work_orders as W
from .storage import Store

SCHEMA = "hive-pantheon-bound-job-v1"
BINDING_SCHEMA = "hive-pantheon-binding-v1"
RESULT_SCHEMA = "hive-pantheon-result-v1"
BIND, SUBMIT, RESULT, INDEX, VERIFIED = "pantheon/bind/", "pantheon/submit/", "pantheon/result/", "pantheon/bound", "pantheon/verification/"
INTENT_PREFIX = "pantheon-"          # task_control intent ids for the work-order creation; never collides with a plain `hive task new`
TEMPLATES = ("hive:rcp:RCP01", "hive:rcp:RCP02")
MODES, ACTIVITIES = ("duty", "practice"), ("RESEARCH", "PRACTICE")
RUN_MODES = (None, "sequential")
ORDER_FIELDS = {"schema", "goal", "input", "steps", "wall_s", "disk_bytes"}
STEP_FIELDS = {"capability", "attempts", "action", "args"}
NODE_SETTINGS = {"work_order_step"}
ACCEPTANCE_KEYS = {"required_outputs", "checks"}
CHECK_FIELDS = {"step", "output", "verifier", "acceptance", "reference", "reference_kind"}
ENVELOPE = "envelope.json"
_SITE_PORTS = {"site.audit": ({"site": "schema:site-dir@v1"}, {"report": "schema:site-audit-report@v1"}),
               "site.preview": ({"site": "schema:site-dir@v1"}, {"archive": "schema:site-preview-zip@v1"})}


def input_name(step):
    """The ONE frozen payload name a registered operator step may read: derived from the step number, never supplied."""
    return f"step-{step}.input.json"


def _operator_tools():
    return {t["tool_id"]: {"operator": t["operator"], "kinds": (t["operator_kind"],), "capabilities": (t["capability"],), "payload": True,
                           "ports": ({"input": t["operator_input_schema"]}, {"result": t["operator_output_schema"]})} for t in PO.list_tools()}


# Executable tools. `capabilities` = Pantheon capability ids the tool can honestly serve (task capability_ids must be covered).
# `payload`: the step reads one frozen JSON payload from the order's input directory (registered-subprocess operators).
TOOLS = {
    "site.audit": {"operator": "hive:tool:site.audit@1", "kinds": ("parser", "rules"), "capabilities": ("hive:cap:C08", "hive:cap:C20"), "payload": False, "ports": _SITE_PORTS["site.audit"]},
    "site.preview": {"operator": "hive:tool:site.preview@1", "kinds": ("rules",), "capabilities": (), "payload": False, "ports": _SITE_PORTS["site.preview"]},
    **_operator_tools(),
}
# The S05 checkers a task may request, with the exact output each tool can be checked on and whether a handwritten reference is needed.
VERIFIERS = {
    "verifier:json-required-fields@v1": {"reference": False},
    "verifier:exact-json-reference@v1": {"reference": True},
    "verifier:operator-envelope-reference@v1": {"reference": True},
}
REFUSED_TOOLS = {
    "hive.goal": ("planner_unsupported", "the typed planner/capability registry path needs the imported M2 bundle and is not proven zero-model for a Pantheon recipe"),
    "speech.transcribe": ("sense_unsupported", "speech is a Sense permission (R0 sensitive); outside the first executable scope"),
}
VER_WITHHELD = ("VER and REF are issued only by S05 (`pantheon_verification`): automatically for acceptance checks the task requested at submit "
                "(exact registered property of one JSON output), or by the explicit `pantheon verify` command. With no check requested nothing is verified; "
                "the bridge accepts no externally supplied verdict, marker, grant or qualification, and qualification stays UNKNOWN")


class Refused(ValueError):
    """An explicit refusal. `blockers` is [{code, detail}] for unsupported plans; nothing was created or changed."""
    def __init__(self, message, blockers=None):
        super().__init__(message)
        self.blockers = blockers or []


def _sha(x):
    return hashlib.sha256(x if isinstance(x, bytes) else PC.canonical_json(x).encode("utf-8")).hexdigest()


def _now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _with(root, fn):
    s = root if isinstance(root, Store) else Store(root)
    try:
        return fn(s)
    finally:
        if s is not root:
            s.close()


def _readonly(root):
    from .selection_pipeline import open_readonly
    return root if isinstance(root, Store) else open_readonly(root)


# ---------------------------------------------------------------- registry / interface (read-only)
def registry(kind=None, path=None):
    from . import slot_registry as SR
    reg = SR.load_registry(path)
    rows = [{"id": s.canonical, "kind": s.kind, "key": s.key, "plain_name": s.plain_name, "job": s.job, "lock": s.lock}
            for s in reg.slots if kind in (None, s.kind)]
    return {"version": reg.version, "counts": {k: len(reg.of_kind(k)) for k in SR.KINDS}, "slots": rows}


def interface(edition="edition.butler", level=None, pack="plain"):
    from . import slot_registry as SR
    return SR.project_interface(edition, level, pack)


# ---------------------------------------------------------------- validation and support matrix
def validate_task(task):
    task = PC.validate_task_contract(task)
    return {"valid": True, "task": task, "task_sha256": _sha(task)}


def validate_recipe(recipe):
    recipe = PC.validate_recipe(recipe)
    return {"valid": True, "recipe_id": recipe["recipe_id"], "template": recipe.get("template"), "topology_class": recipe["topology_class"],
            "nodes": [n["id"] for n in recipe["nodes"]], "recipe": recipe}


def supported():
    """The exact executable/blocked matrix (static; the same code the submit gate uses)."""
    return {"executable": {"templates": list(TEMPLATES), "topology": "RULES", "models": 0, "risk": "R1", "modes": list(MODES), "activities": list(ACTIVITIES),
                           "tools": {k: {"operator": v["operator"], "operator_kinds": list(v["kinds"]), "pantheon_capabilities": list(v["capabilities"]),
                                         "input": "one frozen payload step-N.input.json inside the order's input directory (args fixed by the step number)" if v["payload"] else "the order's site directory"}
                                     for k, v in TOOLS.items()},
                           "order_fields": sorted(ORDER_FIELDS), "step_fields": sorted(STEP_FIELDS), "node_settings": sorted(NODE_SETTINGS), "markers": ["OBS"],
                           "markers_via_s05": ["VER", "REF"],
                           "template_scope": {"hive:rcp:RCP01": "label for a RULES graph of the listed deterministic tools",
                                              "hive:rcp:RCP02": "label only: the actual classical-search extent is pantheon.lexrank frozen-candidate rerank (naive_substring vs tokenized_bm25); no retrieval, indexing or semantic relevance claim, and no qualification follows from the label"},
                           "verification": {"acceptance_key": "task.acceptance.checks", "verifiers": sorted(VERIFIERS), "automatic": "after each accepted step that a check names, run by `pantheon run`",
                                            "explicit": "hive pantheon verify", "reference": "handwritten reference only; the operator is never re-run to derive an expected answer"},
                           "policy": PP.limits()},
            "blocked": {"templates": "RCP03..RCP10 (any model, RELAY/PANEL/CHORUS/NESTED/SOLO)", "tools": {k: v[1] for k, v in REFUSED_TOOLS.items()} | {"<registry tools>": "unqualified external tool"},
                        "risk": "R0 (understated), R2 (needs exact pre/post + backup), R3 (needs a user grant), Remove/Change/Control/Reach/Spend/Sign in/Erase/Reforge",
                        "modes": "dream, experiment, stress, training", "activity": "EXPERIMENT", "markers": {"VER": VER_WITHHELD},
                        "semantics": "graph edges, non-sequential combine/run, context policy, member configuration, resources and preconditions"}}


def _full_acceptance(check):
    """The exact acceptance mapping S05 will receive, derived from the task's check (reference_ref is computed, never supplied)."""
    a = dict(check["acceptance"])
    if VERIFIERS[check["verifier"]]["reference"]:
        a["reference_ref"] = "artifacts/" + _sha(check["reference"]) + ".json"
        a["reference_kind"] = check["reference_kind"]
    return a


def _plan_blockers(task, recipe, steps, add):
    """Validate the task's requested S05 checks. A check names a registered property and a handwritten reference; it can carry no
    verdict, marker, outcome, grant or qualification field. Pure."""
    from . import pantheon_verification as V
    checks = task["acceptance"].get("checks")
    if checks is None:
        return
    if not isinstance(checks, list) or not 1 <= len(checks) <= 16:
        add("verification_unsupported", "acceptance.checks must be a list of 1..16 checks")
        return
    seen = set()
    for i, c in enumerate(checks, 1):
        if not isinstance(c, dict) or set(c) - CHECK_FIELDS or not {"step", "output", "verifier", "acceptance"} <= set(c):
            add("verification_unsupported", f"check {i}: exactly {sorted(CHECK_FIELDS)} are allowed; step, output, verifier and acceptance are required (no verdict/marker/outcome fields)")
            continue
        step, out, vid = c["step"], c["output"], c["verifier"]
        if type(step) is not int or not 1 <= step <= len(steps) or not isinstance(steps[step - 1], dict):
            add("verification_unsupported", f"check {i}: step must be one of 1..{len(steps)}")
            continue
        cap = steps[step - 1].get("capability")
        allowed = ENVELOPE if TOOLS.get(cap, {}).get("payload") else "audit.json" if cap == "site.audit" else None
        if out != allowed:
            add("verification_unsupported", f"check {i}: output {out!r} is not a JSON output S05 can check for step {step} {cap} (only {allowed!r})")
        if vid not in VERIFIERS:
            add("verifier_unsupported", f"check {i}: {vid!r} is not a registered S05 exact checker")
            continue
        if recipe["verifier"] != vid:
            add("verifier_not_declared", f"check {i}: recipe.verifier must declare {vid} for the task to request it")
        if (seen_key := (step, out, vid)) in seen:
            add("verification_unsupported", f"check {i} repeats step {step} {out} {vid}")
        seen.add(seen_key)
        if not isinstance(c["acceptance"], dict) or {"reference_ref", "reference_kind"} & set(c["acceptance"]):
            add("verification_unsupported", f"check {i}: acceptance must be a mapping without reference_ref/reference_kind (those are derived)")
            continue
        if VERIFIERS[vid]["reference"] != ("reference" in c) or ("reference_kind" in c) != ("reference" in c):
            add("verification_unsupported", f"check {i}: {vid} {'requires' if VERIFIERS[vid]['reference'] else 'accepts no'} reference + reference_kind")
            continue
        if vid.endswith("operator-envelope-reference@v1") and c["acceptance"].get("tool_id") != cap:
            add("verification_unsupported", f"check {i}: acceptance.tool_id must be the step's tool {cap}")
            continue
        try:
            full = _full_acceptance(c)
            if "reference" in c and len(PC.canonical_json(c["reference"]).encode("utf-8")) > V.MAX_BYTES:
                raise V.VerificationError("reference exceeds bounded checker input")
            V._check(vid, {}, [{"ref": full["reference_ref"], "value": c["reference"]}] if "reference" in c else [], full)
        except (V.VerificationError, PC.ContractError, TypeError, KeyError) as exc:
            add("verification_unsupported", f"check {i}: acceptance is not valid for {vid}: {str(exc)[:160]}")


def _blockers(task, recipe, order):
    """Everything that makes (task, recipe, order) not executable here. Pure; never executes."""
    b = []
    add = lambda code, detail: b.append({"code": code, "detail": detail})
    if task["mode"] not in MODES:
        add("mode_unsupported", f"mode {task['mode']} is not executable here (duty/practice only)")
    if task["activity"] not in ACTIVITIES:
        add("activity_unsupported", f"activity {task['activity']} needs sandbox candidates and trials (S15), not wired")
    if task["risk"] in ("R2", "R3"):
        add("risk_unsupported", f"{task['risk']} needs " + ("exact pre/post checks and a restorable backup" if task["risk"] == "R2" else "an action-specific user grant") + "; this bridge wires neither")
    elif task["risk"] != "R1":
        add("risk_understated", "the computed operation risk is R1 (Make into HIVE output); declare risk R1")
    budget = task["budget"]
    for k in ("input_tokens", "output_tokens", "spend"):
        if budget.get(k) not in (None, 0):
            add("budget_unsupported", f"budget.{k} must be 0 or null: zero-model, zero-spend path")
    unknown = sorted(set(task["acceptance"]) - ACCEPTANCE_KEYS)
    if unknown:
        add("acceptance_unsupported", f"acceptance keys {unknown} cannot be evaluated here (supported: {sorted(ACCEPTANCE_KEYS)})")
    if not (isinstance(order, dict) and isinstance(order.get("steps"), list) and order["steps"]):
        add("order_invalid", "a work order with steps is required")
        return b
    extra = sorted(set(order) - ORDER_FIELDS)
    if extra:
        add("order_field_unsupported", f"order fields {extra}: composition (models), save_as (route retention), graph and registries are not part of this path")
    steps = order["steps"]
    for i, st in enumerate(steps, 1):
        cap = st.get("capability") if isinstance(st, dict) else None
        if not isinstance(st, dict) or set(st) - STEP_FIELDS:
            add("step_field_unsupported", f"step {i} fields beyond {sorted(STEP_FIELDS)}")
        elif cap in TOOLS and TOOLS[cap]["payload"]:
            if st.get("args") != {"input": input_name(i)}:
                add("args_unsupported", f"step {i} {cap}: args must be exactly {{\"input\": \"{input_name(i)}\"}}: the one frozen payload; no other argument, path or environment is accepted")
            if st.get("action", "run") != "run":
                add("action_unsupported", f"step {i} {cap}: the only action is run")
        elif isinstance(st, dict) and "args" in st:
            add("step_field_unsupported", f"step {i} {cap}: opaque args are not covered by a recipe")
        if cap in TOOLS:
            continue
        code, detail = REFUSED_TOOLS.get(cap, ("tool_unsupported", f"{cap!r} is not an admitted deterministic built-in (registry/external tools are unqualified)"))
        add(code, f"step {i} {cap}: {detail}")
    wall = task["budget"].get("wall_seconds")
    if wall is not None and order.get("wall_s", 600) > wall:
        add("budget_mismatch", f"order wall_s {order.get('wall_s', 600)} exceeds task budget.wall_seconds {wall}")
    attempts = task["budget"].get("attempts")
    if attempts is not None and any((st.get("attempts", 3) if isinstance(st, dict) else 3) > attempts for st in steps):
        add("budget_mismatch", f"a step's attempts exceed task budget.attempts {attempts}")
    # recipe
    learned = [n["id"] for n in recipe["nodes"] if n["operator_kind"] in PC.LEARNED_KINDS]
    if learned or recipe["topology_class"] != "RULES":
        add("model_unsupported", f"nodes {learned or '(none)'} / topology {recipe['topology_class']}: an unqualified model recipe is never run silently; "
                                  "this bridge calls no model, loads no model and has no S07 admission or qualification for one")
    if recipe.get("template") not in TEMPLATES:
        add("template_unsupported", f"template {recipe.get('template')} (executable: {', '.join(TEMPLATES)})")
    if recipe["verifier"] != "NONE" and recipe["verifier"] not in VERIFIERS:
        add("verifier_unsupported", f"recipe.verifier must be NONE or one registered S05 exact checker ({sorted(VERIFIERS)}): " + VER_WITHHELD)
    _plan_blockers(task, recipe, steps, add)
    if (recipe.get("qualification") or {}).get("status", "UNKNOWN") != "UNKNOWN":
        add("qualification_not_grantable", "qualification is an owner-validated record, not a recipe declaration")
    if recipe.get("run") not in RUN_MODES:
        add("run_unsupported", f"run {recipe.get('run')!r}: the executor is sequential")
    if recipe["combine"] != "sequential":
        add("combine_unsupported", "only sequential combine is implemented")
    if recipe["edges"]:
        add("edge_unsupported", "tools each consume the original site directory; graph edge transport is not implemented")
    if recipe["context_policy"]:
        add("context_policy_unsupported", "recipe context_policy is not implemented")
    if "binding" in recipe:
        bd = recipe["binding"]
        if bd["family"] != task["family"] or bd["activity"] != task["activity"] or (task.get("slot") and bd["slot"] != task["slot"]):
            add("binding_mismatch", "recipe.binding family/activity/slot differ from the task contract")
    mapped = {}
    for n in recipe["nodes"]:
        step = (n.get("settings") or {}).get("work_order_step")
        for k in ("child_recipe", "resources", "preconditions"):
            if k in n:
                add("node_unsupported", f"node {n['id']}: {k} is not supported")
        if set(n.get("settings") or {}) - NODE_SETTINGS:
            add("node_unsupported", f"node {n['id']}: settings beyond {sorted(NODE_SETTINGS)}")
        if type(step) is not int or not 1 <= step <= len(steps):
            add("mapping_invalid", f"node {n['id']} must set settings.work_order_step to one of 1..{len(steps)}")
            continue
        if step in mapped:
            add("mapping_invalid", f"step {step} is claimed by two nodes")
        mapped[step] = n
        cap = steps[step - 1].get("capability") if isinstance(steps[step - 1], dict) else None
        tool = TOOLS.get(cap)
        if tool and (n["inputs"], n["outputs"]) != tool["ports"]:
            add("ports_unsupported", f"node {n['id']}: ports do not match the implemented tool schema")
        for field in ("member_config", "resources", "preconditions", "parameters"):
            if n.get(field) and (field != "member_config" or any(v is not None for v in n[field].values())):
                add("node_unsupported", f"node {n['id']}: {field} is not implemented")
        if tool and (n["operator"] != tool["operator"] or n["operator_kind"] not in tool["kinds"]):
            add("mapping_mismatch", f"node {n['id']} ({n['operator']}, {n['operator_kind']}) does not describe step {step} {cap} (expected {tool['operator']} as {list(tool['kinds'])})")
        if n.get("effect_class", "idempotent") != "idempotent":
            add("effect_mismatch", f"node {n['id']}: bound tools are idempotent writes into the job's own output folder")
    for step in range(1, len(steps) + 1):
        if step not in mapped:
            add("mapping_invalid", f"step {step} has no recipe node: a recipe must describe every executed step")
    where = {n["id"]: (n.get("settings") or {}).get("work_order_step") for n in recipe["nodes"]}
    for e in recipe["edges"]:
        s1, s2 = where.get(e["source"]), where.get(e["target"])
        if type(s1) is int and type(s2) is int and s1 >= s2:
            add("edge_order_mismatch", f"edge {e['source']}->{e['target']} contradicts the executed step order")
    caps = set(task["capability_ids"])
    covered = {c for st in steps if isinstance(st, dict) and st.get("capability") in TOOLS for c in TOOLS[st["capability"]]["capabilities"]}
    if not caps or caps - covered:
        add("capability_mismatch", f"task capability_ids {sorted(caps - covered) or '(empty)'} are not served by the executed tools (cover: {sorted(covered)})")
    return b


def support(task, recipe, order=None):
    """validate task + recipe, then report whether they are executable against `order` (None: recipe/task checks only)."""
    task, recipe = PC.validate_task_contract(task), PC.validate_recipe(recipe)
    blockers = _blockers(task, recipe, order if order is not None else _stub_order(recipe))
    return {"executable": not blockers, "blockers": blockers, "task_sha256": _sha(task), "recipe_id": recipe["recipe_id"],
            "template": recipe.get("template"), "topology_class": recipe["topology_class"], "order_checked": order is not None}


def _stub_order(recipe):   # task/recipe-only check: pretend the steps are exactly what the recipe describes
    steps = {}
    for n in recipe["nodes"]:
        cap = next((c for c, t in TOOLS.items() if t["operator"] == n["operator"]), "?")
        idx = (n.get("settings") or {}).get("work_order_step")
        steps[idx] = {"capability": cap, **({"args": {"input": input_name(idx)}} if TOOLS.get(cap, {}).get("payload") else {})}
    top = max([k for k in steps if type(k) is int] or [0])
    return {"steps": [steps.get(i, {"capability": "?"}) for i in range(1, top + 1)] or [{"capability": "?"}]}


def _effects(s, job_id, rev, steps):
    """One effect per executed step, gated by the S08 policy: `gate.ready` is true only when an applicable, authenticated, CURRENT
    policy receipt exists (issued by the executor immediately before the effect). Read-only."""
    ops = []
    for i, st in enumerate(steps, 1):
        g = PP.gate(s, job_id, i)
        ops.append({"operation_id": f"hive:op:{job_id}/r{rev}/step-{i}", "step": i, "capability": st["capability"], "permission": "Make", "risk": g["risk"] or "R1",
                    "effect_class": "idempotent",
                    "gate": {"required": g["required"], "missing": g["missing"], "ready": g["ready"], "decision": g["decision"], "reasons": g["reasons"],
                             "policy_receipt": g.get("receipt_id"), "expected_policy_receipt": g.get("expected_receipt_id") or g.get("receipt_id")},
                    "basis": "S08 local policy receipt (pantheon_policy): confined Make into the job's own Store output folder; no user files, network, spend or sensing. "
                             "Other permissions and R2/R3 remain unsupported."})
    return ops


def _scope(task):
    return {"family": task["family"], "capability_ids": task["capability_ids"], "fixture_version": "none", "acceptance_version": _sha(task["acceptance"])[:16],
            "regime": {"mode": task["mode"], "profile": "profile.cpu", "latency": "batch"}, "runtime": "hive:runtime:work_orders@1"}


def tool_identity(s, job, saved, capability):
    """Canonical identity of the code that executes a step: built-in implementation pins, or the CURRENT registered descriptor with
    its source pins (adapter, operator source, interpreter, registry). Unavailable/stale is reported, never guessed."""
    specs, pins = W.builtin_identity()
    if capability in specs:
        return pins[capability]
    try:
        snap = W.current_snapshot(saved["registry"], (job.get("tools") or {}).get("registry_path"))
    except (ValueError, OSError) as exc:
        return {"unavailable": f"{type(exc).__name__}: {str(exc)[:160]}"}
    d = snap["tools"].get(capability)
    return {"descriptor_sha256": d["descriptor_sha256"], "source_pins": d["source_pins"]} if d else {"unavailable": "tool removed from the registry"}


def _fingerprints(s, job, task, recipe, saved, input_manifest):
    scope = dict(_scope(task), tool_schemas={st["capability"]: tool_identity(s, job, saved, st["capability"]) for st in saved["order"]["steps"]})
    return {"qualification": PC.qualification_fingerprint(recipe, scope),
            "run": PC.run_fingerprint(recipe, scope, inputs=input_manifest, environment={"python": f"{sys.version_info[0]}.{sys.version_info[1]}"})}


def _mapping(recipe, steps, input_manifest):
    m = []
    for n in recipe["nodes"]:
        step = n["settings"]["work_order_step"]
        row = {"node": n["id"], "step": step, "capability": steps[step - 1]["capability"], "operator": n["operator"], "operator_kind": n["operator_kind"]}
        if TOOLS[row["capability"]]["payload"]:
            name = input_name(step)
            row["input_name"], row["input_sha256"] = name, input_manifest.get(name)
            if row["input_sha256"] is None:
                raise Refused(f"frozen payload {name} is not in the hashed input manifest")
        m.append(row)
    return sorted(m, key=lambda x: x["step"])


def _input_scope(order, steps):
    """Every registered-operator step needs its frozen payload inside the declared input DIRECTORY (bounded, plain file). Raises Refused."""
    need = [(i, st) for i, st in enumerate(steps, 1) if isinstance(st, dict) and TOOLS.get(st.get("capability"), {}).get("payload")]
    if not need:
        return
    root = Path(order["input"])
    if not root.is_dir():
        raise Refused("input_scope_invalid: operator steps need the order's input to be a directory holding step-N.input.json payloads", [{"code": "input_scope_invalid", "detail": "input is not a directory"}])
    for i, _ in need:
        p = root / input_name(i)
        if not p.is_file() or p.is_symlink() or p.stat().st_size > 2 * 64 * 1024:
            raise Refused(f"input_scope_invalid: frozen payload {input_name(i)} is missing, linked or too large", [{"code": "input_scope_invalid", "detail": f"{input_name(i)} must be a plain file of at most 128 KiB in the declared input directory"}])


def _plan(s, task, steps):
    """Store the task's requested S05 checks as immutable acceptance/reference artifacts. -> [{step, output, verifier_id, acceptance_ref, input_refs}]"""
    plan = []
    for c in task["acceptance"].get("checks") or []:
        full = _full_acceptance(c)
        refs = []
        if "reference" in c:
            ref = s.put_artifact(c["reference"])
            if ref != full["reference_ref"]:
                raise Refused("reference canonicalization mismatch")
            refs = [ref]
        plan.append({"step": c["step"], "output": c["output"], "verifier_id": c["verifier"], "acceptance_ref": s.put_artifact(full), "input_refs": refs})
    return plan


# ---------------------------------------------------------------- submit
def submit(root, task, recipe, order, *, intent_id=None):
    """Create (or find) the canonical work order through task_control and bind the contract + recipe to it, once.
    Same intent_id + same documents => the same job, no duplicate work. Same intent with other documents, or a job already
    bound to other documents, refuses and changes nothing."""
    task, recipe = PC.validate_task_contract(task), PC.validate_recipe(recipe)
    if not isinstance(order, dict):
        raise Refused("order must be a work-order object")
    norm = json.loads(PC.canonical_json(order))
    blockers = _blockers(task, recipe, norm)
    if blockers:
        raise Refused("BLOCKED: " + json.dumps(blockers, sort_keys=True), blockers)
    if "input" in norm:
        norm["input"] = str(Path(norm["input"]).absolute())
    _input_scope(norm, norm["steps"])
    digest = _sha({"task": task, "recipe": recipe, "order": norm})
    iid = intent_id or "pt-" + uuid.uuid4().hex[:16]
    if not isinstance(iid, str) or not iid.strip():
        raise Refused("intent_id must be a non-empty string")

    def claim(s):
        with O._txn(s):
            cur = s.get(SUBMIT + iid)
            if cur is None:
                pin = s.put_artifact({"digest": digest, "task": task, "recipe": recipe, "order": norm})
                s.set(SUBMIT + iid, {"digest": digest, "submission_ref": pin, "state": "PREPARED", "job_id": None, "at": _now()})
            elif cur["digest"] != digest:
                raise Refused(f"intent_id {iid} was already used with a different contract, recipe or order; nothing was changed")
            return cur
    _with(root, claim)
    # task_control owns once-only creation; its own intent is namespaced so it cannot collide with a plain `hive task new`.
    created = TC.intent(root, {"kind": "new_task", "intent_id": INTENT_PREFIX + iid, "contract": json.loads(PC.canonical_json(order))})
    job_id = created["result"]["task_id"]
    return _with(root, lambda s: _bind(s, iid, digest, job_id, task, recipe))


def _bind(s, iid, digest, job_id, task, recipe):
    with O._txn(s):
        job = s.get(W.JOB + job_id)
        if job is None or job.get("kind", "work_order") != "work_order":
            raise Refused(f"{job_id} is not a work order")
        saved = s.read_artifact(job["definition_ref"])
        steps = saved["order"]["steps"]
        blockers = _blockers(task, recipe, saved["order"])   # the STORED definition is authoritative, not the request
        if blockers:
            s.set(SUBMIT + iid, {"digest": digest, "state": "REFUSED", "job_id": job_id, "at": _now()})
            raise Refused("BLOCKED against the stored work order: " + json.dumps(blockers, sort_keys=True), blockers)
        existing = s.get(BIND + job_id)
        if existing is not None:
            if existing["task_sha256"] != _sha(task) or existing["recipe_id"] != recipe["recipe_id"]:
                s.set(SUBMIT + iid, {"digest": digest, "state": "REFUSED", "job_id": job_id, "at": _now()})
                raise Refused(f"job {job_id} is already bound to a different contract or recipe (task {existing['task_sha256'][:12]}, recipe {existing['recipe_id'][:12]}); the association is immutable")
            s.set(SUBMIT + iid, {"digest": digest, "state": "DONE", "job_id": job_id, "at": _now()})
            return {"job_id": job_id, "bound": True, "duplicate": True, "binding": existing}
        if job.get("requirement_revision", 1) != 1 or job.get("amendments") or job.get("steps"):
            raise Refused("work order changed before binding; the original contract cannot authorize that revision")
        fp = _fingerprints(s, job, task, recipe, saved, saved["input_manifest"])
        rec = {"schema": BINDING_SCHEMA, "job_id": job_id, "digest": digest, "intent_id": iid, "bound_at": _now(),
               "task_ref": s.put_artifact(task), "recipe_ref": s.put_artifact(recipe), "task_sha256": _sha(task), "recipe_id": recipe["recipe_id"],
               "definition_ref": job["definition_ref"], "requirement_revision": job.get("requirement_revision", 1),
               "mapping": _mapping(recipe, steps, saved["input_manifest"]), "verification_plan": _plan(s, task, steps), "fingerprints": fp,
               "qualification": {"status": "UNKNOWN", "fingerprint": fp["qualification"], "evidence": []}}
        rec["authority_ref"] = s.put_artifact(rec)
        s.set(BIND + job_id, rec)
        s.set(INDEX, s.get(INDEX, []) + [job_id])
        s.set(SUBMIT + iid, {"digest": digest, "state": "DONE", "job_id": job_id, "at": _now()})
        s.record_evidence(job_id, "pantheon.bound", {k: rec[k] for k in ("job_id", "digest", "task_sha256", "recipe_id", "definition_ref", "requirement_revision", "mapping", "authority_ref")})
        return {"job_id": job_id, "bound": True, "duplicate": False, "binding": rec}


# ---------------------------------------------------------------- bound-job reads
def execution_binding(s, job, *, fresh=True):
    """Shared executor admission. Immutable creation pin and event history own authority."""
    jid = job["job_id"]
    saved = s.read_artifact(job["definition_ref"])
    binding = s.get(BIND + jid)
    # Read the creation event as well: deleting a mutable binding or changing
    # definition_ref must not turn a protected task into an ordinary legacy job.
    events = list(s.iter_events(jid))
    created = next((s.read_artifact(e["envelope"]["after_ref"]) for e in events
                    if e["event_type"] == "workorder.submitted"), None)
    original = s.read_artifact(created["definition_ref"]) if created else saved
    pending_ref = original.get("pantheon_submission_ref")
    bound_events = [e for e in events if e["event_type"] == "pantheon.bound"]
    if binding is None and not pending_ref and not bound_events:
        return None  # ordinary legacy task
    if binding is None:
        raise Refused("pending or missing immutable Pantheon binding")
    projection = s.project_job(jid)
    projected = dict(projection["record"] or {})
    compared = dict(job)
    projected.pop("event_cursor", None)
    compared.pop("event_cursor", None)  # commit_in_txn removes cursor before invoking its mutator
    if projection["gaps"] or projected != compared:
        raise Refused("Pantheon job differs from immutable event projection")
    ref = binding.get("authority_ref")
    pinned = s.read_artifact(ref)
    if pinned != {k: v for k, v in binding.items() if k != "authority_ref"}:
        raise Refused("Pantheon binding differs from immutable authority record")
    if len(bound_events) != 1 or s.read_artifact(bound_events[0]["envelope"]["evidence_ref"]).get("authority_ref") != ref:
        raise Refused("Pantheon binding has no authenticated owner event")
    if pending_ref:
        submission = s.read_artifact(pending_ref)
        if submission["digest"] != binding["digest"] or _sha(submission["task"]) != binding["task_sha256"] or submission["recipe"]["recipe_id"] != binding["recipe_id"]:
            raise Refused("Pantheon binding does not match immutable submission")
    task = PC.validate_task_contract(s.read_artifact(binding["task_ref"]))
    recipe = PC.validate_recipe(s.read_artifact(binding["recipe_ref"]))
    if _sha(task) != binding["task_sha256"] or recipe["recipe_id"] != binding["recipe_id"]:
        raise Refused("Pantheon documents differ from binding")
    bad = (_stale(binding, job, saved["order"], saved["input_manifest"]) if fresh else []) + [b["detail"] for b in _blockers(task, recipe, saved["order"])]
    if bad:
        raise Refused("stale or unsupported binding: " + "; ".join(bad))
    return binding


def _stale(binding, job, saved_order, input_manifest=None):
    problems = []
    if job.get("definition_ref") != binding["definition_ref"]:
        problems.append("work-order definition changed since binding")
    if job.get("requirement_revision", 1) != binding["requirement_revision"]:
        problems.append(f"requirement revision advanced r{binding['requirement_revision']} -> r{job.get('requirement_revision', 1)}; the bound contract describes the old revision")
    for m in binding["mapping"]:
        if m["step"] > len(saved_order["steps"]) or saved_order["steps"][m["step"] - 1]["capability"] != m["capability"]:
            problems.append(f"step {m['step']} no longer executes {m['capability']}")
        elif m["step"] <= len(job.get("steps", [])) and job["steps"][m["step"] - 1]["capability"] != m["capability"]:
            problems.append(f"executed step {m['step']} is {job['steps'][m['step'] - 1]['capability']}, not {m['capability']}")
        if m.get("input_name"):
            try:   # the frozen payload is re-hashed from disk at every binding check (submit manifest AND current bytes)
                current = hashlib.sha256((Path(saved_order["input"]) / m["input_name"]).read_bytes()).hexdigest()
            except OSError:
                current = None
            if current != m["input_sha256"] or (input_manifest is not None and input_manifest.get(m["input_name"]) != m["input_sha256"]):
                problems.append(f"step {m['step']} frozen input {m['input_name']} differs from the payload hashed at binding")
    return problems


def _rel(root, p):
    try:
        return Path(p).resolve().relative_to(Path(root).resolve()).as_posix()
    except (ValueError, OSError):
        return None


def _step_view(s, job, m):
    st = job["steps"][m["step"] - 1] if m["step"] <= len(job["steps"]) else None
    view = {**m, "state": "PENDING", "attempts": [], "outputs": [], "verified_on_disk": None, "observation_ok": None,
            "inputs": [{"name": m["input_name"], "sha256": m["input_sha256"]}] if m.get("input_name") else []}
    if not st:
        return view
    view["state"] = "ACCEPTED" if st.get("accepted") else "RUNNING"
    view["attempts"] = [{"attempt": n + 1, "action": a.get("action"), "state": a.get("state"), "invocation_id": a.get("invocation_id"), "observation_ok": (a.get("observation") or {}).get("ok"),
                         "discrepancy": ((a.get("observation") or {}).get("discrepancy") or "")[:300] or None,
                         "observation_ref": a.get("observation_ref")} for n, a in enumerate(st["attempts"])]
    if st.get("accepted"):
        folder = Path(st["accepted"]).parent
        try:
            W.confined_output(s.root, folder)
            view["verified_on_disk"] = W.manifest(folder) == st["output_manifest"]
        except (OSError, ValueError, W.IntegrityError):
            view["verified_on_disk"] = False
        winner = next((a for a in st["attempts"] if a.get("state") == "ACCEPTED" and a.get("artifact") == st["accepted"]), None)
        view["observation_ok"] = False
        try:
            if not winner or not winner.get("invocation_id"):
                raise ValueError("missing winning invocation")
            receipt = s.read_artifact(winner["observation_ref"])
            if receipt != winner.get("observation") or receipt.get("ok") is not True or receipt.get("artifact") != st["accepted"]:
                raise ValueError("observer receipt does not authenticate accepted artifact")
            packet = s.read_artifact(winner["packet_ref"])["packet"]
            if packet["artifact"] != st["accepted"] or packet["input"] != s.read_artifact(job["definition_ref"])["order"]["input"]:
                raise ValueError("observer packet linkage mismatch")
            if m.get("input_name"):
                facts = receipt.get("facts") or {}
                if (packet.get("args") != {"input": m["input_name"]} or facts.get("input_name") != m["input_name"] or facts.get("input_file_sha256") != m["input_sha256"]
                        or facts.get("tool_id") != m["capability"] or facts.get("operator") != m["operator"]
                        or facts.get("envelope_sha256") != st["output_manifest"].get(ENVELOPE) or facts.get("status") != "ok"):
                    raise ValueError("observer facts do not bind this step's tool identity, frozen payload and accepted envelope")
            events = [e for e in s.iter_events(job["job_id"]) if e["event_type"] == "workorder.attempt_observed"]
            linked = [s.read_artifact(e["envelope"]["after_ref"]) for e in events]
            if not any(p["definition_ref"] == job["definition_ref"] and m["step"] <= len(p["steps"])
                       and p["steps"][m["step"] - 1] == st for p in linked):
                raise ValueError("missing immutable executor observation event")
            projection = s.project_job(job["job_id"])
            if projection["record"] != job or projection["gaps"]:
                raise ValueError("observer job differs from immutable event projection")
            saved = s.read_artifact(job["definition_ref"])
            if W.manifest(saved["order"]["input"]) != saved["input_manifest"]:
                raise ValueError("observer source/input drift")
            view["observation_ok"] = True
        except (KeyError, ValueError, OSError) as exc:
            view["evidence_problem"] = "step %s observer evidence refused: %s" % (m["step"], exc)
        view["winning_attempt"] = {"invocation_id": winner.get("invocation_id"), "observation_ref": winner.get("observation_ref"),
                                   "requirement_revision": winner.get("requirement_revision", 1)} if winner else None
        view["outputs"] = [{"name": k, "sha256": v, "store_path": _rel(s.root, folder / k)} for k, v in sorted(st["output_manifest"].items())]

    return view


def _claims(job_id, rev, binding, steps_view, job):
    """OBS claims through validate_claim, with a trusted resolver built ONLY from this call's own re-verified executor receipts."""
    receipts, claims, problems = {}, [], []
    for v in steps_view:
        if not (v["state"] == "ACCEPTED" and v["verified_on_disk"] and v["observation_ok"] and v.get("winning_attempt")):
            continue
        st = job["steps"][v["step"] - 1]
        for name, digest in sorted(st["output_manifest"].items()):
            stem = f"{job_id}/step-{v['step']}/{name}"
            scope = f"hive:scope:work-order/{job_id}/step-{v['step']}"
            rid, cid, aid = f"hive:receipt:{stem}", f"hive:claim:{stem}", f"hive:artifact:{stem}"
            observed = datetime.fromtimestamp((Path(st["accepted"]).parent / name).stat().st_mtime, timezone.utc).replace(microsecond=0).isoformat()
            evidence = f"hive:evidence:{(v['winning_attempt'].get('observation_ref') or 'none')[10:74] or 'none'}"
            observed_rev = v["winning_attempt"]["requirement_revision"]
            receipts[rid] = {"id": rid, "kind": "observation", "issuer": TOOLS[v["capability"]]["operator"], "status": "active", "subject": aid, "scope": scope,
                             "evidence_ids": [evidence], "artifact_id": aid, "artifact_revision": observed_rev, "artifact_digest": digest, "source": TOOLS[v["capability"]]["operator"], "observed_at": observed, "quality": "exact_tool_receipt"}
            try:
                claim = PC.validate_claim({"claim_id": cid, "artifact_id": aid, "artifact_revision": observed_rev, "artifact_digest": digest,
                                           "origin": {"kind": "observed", "receipt_id": rid, "source": receipts[rid]["source"], "observed_at": observed, "quality": "exact_tool_receipt"},
                                           "derivation": {"kind": "direct"}, "scope": scope, "evidence_ids": [evidence]},
                                          authority=PC.AuthorityContext(receipts.get))
                claims.append({"claim_id": cid, "artifact": f"step-{v['step']}/{name}", "artifact_revision": observed_rev, "sha256": digest, "markers": claim["markers"], "scope": scope})
            except PC.ContractError as exc:
                problems.append(f"{stem}: {exc}")
    return claims, problems


def _verification(s, job, binding):
    """Resolve the S05 verdicts for the checks bound at submit. Read-only; every verdict is re-executed (`read_verdict`) and every claim
    passes `validate_stored_claim`. Drift of source/input/output/acceptance makes a stored verdict INVALID (UNKNOWN), never relabelled."""
    from . import pantheon_verification as V
    jid, index = job["job_id"], s.get(VERIFIED + job["job_id"]) or {}
    checks, claims, problems = [], [], []
    for item in binding.get("verification_plan") or []:
        key = f"{item['step']}/{item['output']}/{item['verifier_id']}"
        row = {"step": item["step"], "output": item["output"], "verifier": item["verifier_id"], "status": "pending", "outcome": None, "receipt_id": None, "markers": []}
        rid = index.get(key)
        if rid:
            try:
                body = V.read_verdict(s, rid)
                req = body["evidence"]["request"]
                if (req["verifier_id"], req["acceptance_ref"], list(req["input_refs"])) != (item["verifier_id"], item["acceptance_ref"], item["input_refs"])                         or body["claim"]["artifact_id"] != f"hive:artifact:{jid}/step-{item['step']}/{item['output']}/canonical-json":
                    raise V.VerificationError("verdict does not belong to this planned check")
                claim = V.validate_stored_claim(s, body["claim"])
                row.update(status="valid", outcome=body["receipt"]["outcome"], receipt_id=rid, markers=claim["markers"])
                claims.append({"claim_id": claim["claim_id"], "artifact": f"step-{item['step']}/{item['output']}", "artifact_revision": claim["artifact_revision"],
                               "sha256": claim["artifact_digest"], "markers": claim["markers"], "scope": {"property": claim["scope"]["property"]},
                               "verdict_id": rid, "outcome": body["receipt"]["outcome"], "verifier": item["verifier_id"]})
            except (V.VerificationError, PC.ContractError, ValueError, KeyError, OSError) as exc:
                row.update(status="invalid", outcome="UNKNOWN", reason=str(exc)[:240])
                problems.append(f"verification {key}: stored verdict invalid: {str(exc)[:160]}")
        checks.append(row)
    return {"checks": checks, "claims": claims, "problems": problems}


def _acceptance(task, steps_view, verification=None):
    names = {o["name"] for v in steps_view if v["state"] == "ACCEPTED" and v["verified_on_disk"] for o in v["outputs"]}
    need = task["acceptance"].get("required_outputs", [])
    checks = [{"required_output": n, "present": n in names} for n in need]
    planned = (verification or {}).get("checks") or []
    s05 = [{k: c[k] for k in ("step", "output", "verifier", "status", "outcome", "receipt_id")} for c in planned]
    checked = all(c["status"] == "valid" and c["outcome"] == "accepted" for c in planned)
    return {"evaluated": bool(need) or bool(planned), "met": (bool(need) or bool(planned)) and all(c["present"] for c in checks) and checked, "checks": checks,
            "verification": s05, "verified": bool(planned) and checked,
            "note": "mechanical presence check against re-hashed outputs"
                    + ("; plus every requested S05 exact check must be a valid accepted verdict (a refused operator, a REF, pending or invalid check is NOT accepted)" if planned
                       else "; not a VER verdict (no S05 check was requested)")}


def _costs(job, views):
    usage = job.get("usage") or {}
    attempts = sum(len(v["attempts"]) for v in views)
    return {"wall_s": round(float(usage.get("active_s") or 0), 3), "attempts": attempts, "model_calls": 0, "spend": 0,
            "input_tokens": None, "cached_tokens": None, "output_tokens": None,
            "executor_reported_model_calls": usage.get("model_calls"),
            "basis": {"wall_s": "executor-measured active seconds (includes rejected attempts)",
                      "model_calls_spend": "0 because every bound tool is a pinned deterministic local program with no model, network or paid path; the executor leaves registered-subprocess usage unmeasured (null), and tokens are unmeasured (null)"}}


def _controls(s, job):
    sup = s.get("supervisor/control") or {}
    return {"stop_file": (s.root / "STOP").exists(), "supervisor_pause": bool(sup.get("pause")), "held_pause": job.get("held_pause"),
            "desired_state": job.get("desired_state", "RUNNING"), "lease_live": W._live(job)}


def inspect_bound(root, job_id, *, canonical=False):
    """READ-ONLY bound-job view; the stable API for the public projection exporter. Opens the Store query-only; absolute
    paths and credentials are never included (outputs carry name, sha256 and a store-relative path). UNKNOWN stays UNKNOWN."""
    s = _readonly(root)
    close = s is not root
    try:
        job = s.get(W.JOB + job_id)
        if job is None:
            raise KeyError(job_id)
        binding = s.get(BIND + job_id)
        usage = job.get("usage", {})
        base = {"schema": SCHEMA, "job_id": job_id, "bound": binding is not None,
                "canonical": {"state": job["state"], "desired_state": job.get("desired_state"), "requirement_revision": job.get("requirement_revision", 1),
                              "cursor": job.get("cursor"), "event_cursor": job.get("event_cursor"), "blocker": job.get("blocker"),
                              "model_calls": usage.get("model_calls"), "active_s": usage.get("active_s")}}
        if canonical:
            base["canonical"]["projection"] = TC._project(s, job_id)
        if binding is None:
            return base | {"reason": "legacy or unbound work order: no Pantheon contract is attached; it runs and reads exactly as before"}
        task, recipe = s.read_artifact(binding["task_ref"]), s.read_artifact(binding["recipe_ref"])
        saved = s.read_artifact(job["definition_ref"])
        stale = _stale(binding, job, saved["order"], saved["input_manifest"])
        views = [_step_view(s, job, m) for m in binding["mapping"]]
        rev = job.get("requirement_revision", 1)
        claims, claim_problems = _claims(job_id, rev, binding, views, job)
        binding_refused = False
        try:
            execution_binding(s, job, fresh=False)
        except (ValueError, KeyError, OSError) as exc:
            claims, binding_refused = [], True
            claim_problems.append("binding evidence refused: " + str(exc))
        scope = dict(_scope(task), tool_schemas={st["capability"]: tool_identity(s, job, saved, st["capability"]) for st in saved["order"]["steps"]})
        current_fp = PC.qualification_fingerprint(recipe, scope)
        verification = _verification(s, job, binding) if not binding_refused else {"checks": [], "claims": [], "problems": []}
        claims = claims + verification["claims"]
        problems = list(stale) + claim_problems + verification["problems"] + [v["evidence_problem"] for v in views if v.get("evidence_problem")] + [f"step {v['step']}: accepted output no longer matches its manifest" for v in views if v["verified_on_disk"] is False]
        return base | {
            "task": {k: task[k] for k in ("task_id", "task_rev", "family", "capability_ids", "mode", "activity", "risk", "budget", "acceptance")} | {"sha256": binding["task_sha256"]},
            "recipe": {"recipe_id": recipe["recipe_id"], "template": recipe.get("template"), "topology_class": recipe["topology_class"], "combine": recipe["combine"],
                       "verifier": recipe["verifier"], "models": 0,
                       "template_scope": ("label only; classical-search extent is pantheon.lexrank frozen-candidate rerank, no retrieval claim" if recipe.get("template") == "hive:rcp:RCP02" else None)},
            "binding": {"intent_id": binding["intent_id"], "bound_at": binding["bound_at"], "requirement_revision": binding["requirement_revision"], "digest": binding["digest"]},
            "stale": bool(stale), "problems": problems,
            "qualification": {"status": "UNKNOWN", "fingerprint": binding["qualification"]["fingerprint"], "current_fingerprint": current_fp,
                              "fingerprint_current": current_fp == binding["qualification"]["fingerprint"], "evidence": []},
            "run_fingerprint": binding["fingerprints"]["run"],
            "steps": views, "effects": _effects(s, job_id, rev, saved["order"]["steps"]), "acceptance": _acceptance(task, views, verification),
            "verification": {"requested": bool(binding.get("verification_plan")), "checks": verification["checks"]}, "costs": _costs(job, views),
            "claims": claims, "markers": {"issued": sorted({m for c in claims for m in c["markers"]}), "withheld": {"VER": VER_WITHHELD}},
            "controls": _controls(s, job), "result": s.get(RESULT + job_id)}
    finally:
        if close:
            s.close()


def list_bound(root):
    s = _readonly(root)
    try:
        return [{"job_id": j, "state": (s.get(W.JOB + j) or {}).get("state"), "recipe_id": (s.get(BIND + j) or {}).get("recipe_id"),
                 "task_sha256": (s.get(BIND + j) or {}).get("task_sha256")} for j in s.get(INDEX, [])]
    finally:
        if s is not root:
            s.close()


def status(root, job_id):
    v = inspect_bound(root, job_id)
    c, ctl = v["canonical"], v.get("controls") or {}
    nxt = ("run: no Pantheon contract attached (use `hive work`)" if not v["bound"] else "stale: submit a new contract" if v["stale"] else "verified: done" if c["state"] == "VERIFIED"
           else f"resume --pause-intent {ctl['held_pause']}" if ctl.get("held_pause") else "resume --clear-stop" if ctl.get("stop_file")
           else "blocked: see blocker; `hive work retry` is the existing control" if c["state"] == "BLOCKED" else "run")
    return {"job_id": job_id, "bound": v["bound"], "state": c["state"], "blocker": c["blocker"], "cursor": c["cursor"], "stale": v.get("stale"), "controls": ctl,
            "steps": [{k: x[k] for k in ("step", "capability", "state")} for x in v.get("steps", [])], "next": nxt}


# ---------------------------------------------------------------- run / halt / resume (existing executor and controls)
def _fresh_binding(s, job_id):
    job = s.get(W.JOB + job_id)
    if job is None:
        raise KeyError(job_id)
    binding = s.get(BIND + job_id)
    if binding is None:
        raise Refused(f"{job_id} has no Pantheon contract attached; run it with `hive work run --job {job_id}` (legacy path untouched)")
    execution_binding(s, job)
    task, recipe = s.read_artifact(binding["task_ref"]), s.read_artifact(binding["recipe_ref"])
    saved = s.read_artifact(job["definition_ref"])
    stale = _stale(binding, job, saved["order"], saved["input_manifest"]) + [b["detail"] for b in _blockers(task, recipe, saved["order"])]
    if stale:
        raise Refused("stale or unsupported binding, nothing run: " + "; ".join(stale), [{"code": "stale_binding", "detail": d} for d in stale])
    return job, binding, task, recipe


def _auto_verify(root, job_id):
    """After the executor returns: run each S05 check bound at submit whose step is accepted. Idempotent (identical reissue writes
    nothing). A refused/missing/drifted check leaves that check pending and is reported; it never raises and never grants anything."""
    from . import pantheon_verification as V

    def go(s):
        job, binding = s.get(W.JOB + job_id), s.get(BIND + job_id)
        plan = (binding or {}).get("verification_plan") or []
        if not plan or job is None:
            return []
        try:
            execution_binding(s, job)
        except (ValueError, KeyError, OSError) as exc:
            return [f"verification skipped: {str(exc)[:200]}"]
        issued, errors = {}, []
        for item in plan:
            st = job["steps"][item["step"] - 1] if item["step"] <= len(job["steps"]) else None
            if not st or not st.get("accepted"):
                continue
            try:
                res = V.verify_bound_step(s, job_id, item["step"], item["output"], verifier_id=item["verifier_id"],
                                          acceptance_ref=item["acceptance_ref"], input_refs=item["input_refs"])
                issued[f"{item['step']}/{item['output']}/{item['verifier_id']}"] = res["id"]
            except (V.VerificationError, PC.ContractError, ValueError, KeyError, OSError) as exc:
                errors.append(f"step {item['step']} {item['output']} {item['verifier_id']}: {str(exc)[:200]}")
        if issued:
            with O._txn(s):
                cur = s.get(VERIFIED + job_id) or {}
                if any(cur.get(k) != v for k, v in issued.items()):
                    s.set(VERIFIED + job_id, {**cur, **issued})
        return errors
    return _with(root, go)


def run(root, job_id, *, max_steps=None):
    """Drive the bound job through the EXISTING executor (work_orders.run_job). STOP, supervisor pause, held pause and live
    leases are honoured by that executor; a held/stopped job comes back unchanged and is reported as such. Requested S05 checks
    then run for every accepted step (idempotently)."""
    def pre(s):
        job, *_ = _fresh_binding(s, job_id)
        held = W._held(job) or W._live(job) or W._paused(s) or job["state"] == "VERIFIED"
        return job["cursor"], held
    cursor0, held = _with(root, pre)
    after = W.run_job(root, job_id, max_steps=max_steps)
    verify_errors = _auto_verify(root, job_id)
    out = inspect_bound(root, job_id)
    measured = after["usage"]["model_calls"]
    out["run"] = {"attempted": not held, "advanced_steps": after["cursor"] - cursor0, "model_calls": 0 if measured is None else measured,
                  "model_calls_basis": "executor-measured" if measured is not None else "declared: pinned deterministic local tools; the executor leaves registered-subprocess usage unmeasured",
                  "not_run_because": ("held pause, live lease, STOP/supervisor pause or already verified" if held else None),
                  "verification_errors": verify_errors}
    if after["state"] == "VERIFIED":
        out["result"] = _with(root, lambda s: _record_result(s, job_id, out))
    return out


def _record_result(s, job_id, view):
    """Immutable result manifest (V3 section 9 + members[]); set once, a differing later manifest is reported, never overwritten."""
    if view["stale"] or view["problems"]:
        return {"recorded": False, "problems": view["problems"]}
    pending = [c for c in view["verification"]["checks"] if c["status"] != "valid"]
    if pending:
        return {"recorded": False, "problems": [f"S05 check step {c['step']} {c['output']} {c['verifier']} is {c['status']}" for c in pending]}
    manifest = {"schema": RESULT_SCHEMA, "job_id": job_id, "binding_digest": view["binding"]["digest"], "recipe_id": view["recipe"]["recipe_id"],
                "members": [{"node": v["node"], "operator": v["operator"], "member_config": None, "inputs": v["inputs"],
                             "raw_output": [{k: o[k] for k in ("name", "sha256")} for o in v["outputs"]], "outputs": [{k: o[k] for k in ("name", "sha256")} for o in v["outputs"]],
                             "attempts": [{k: a[k] for k in ("attempt", "action", "state", "invocation_id", "observation_ref", "observation_ok", "discrepancy")} for a in v["attempts"]],
                             "winning_attempt": v.get("winning_attempt")} for v in view["steps"]],
                "combine": view["recipe"]["combine"], "diversity_note": None, "claims": view["claims"], "markers": view["markers"]["issued"],
                "acceptance": view["acceptance"], "verification": view["verification"]["checks"],
                "effects": [{"operation_id": e["operation_id"], "step": e["step"], "policy_receipt": e["gate"]["policy_receipt"], "ready": e["gate"]["ready"]} for e in view["effects"]],
                "costs": view["costs"], "qualification": {"status": "UNKNOWN", "note": "no exact scoped check, fixture or run qualifies a capability"}}
    with O._txn(s):
        cur = s.get(RESULT + job_id)
        ref = s.put_artifact(manifest)
        if cur is None:
            s.set(RESULT + job_id, {"ref": ref, "sha256": ref[10:74], "recorded_at": _now()})
            s.record_evidence(job_id, "pantheon.result_recorded", {"ref": ref})
            return {"recorded": True, "ref": ref, "sha256": ref[10:74]}
        return dict(cur, recorded=False, same=cur["ref"] == ref)


def _control_revision(s, job_id, expected_revision=None):
    job = s.get(W.JOB + job_id)
    if job is None:
        raise KeyError(job_id)
    if s.get(BIND + job_id) is None:
        raise Refused(f"{job_id} has no Pantheon contract attached")
    execution_binding(s, job, fresh=False)
    revision = job.get("requirement_revision", 1)
    if expected_revision is not None and (type(expected_revision) is not int or expected_revision < 1):
        raise Refused("expected_revision must be a positive integer")
    if expected_revision is not None and expected_revision != revision:
        raise Refused("stale control revision")
    return revision


def halt(root, job_id, *, reason=None, intent_id=None, expected_revision=None, stop=False):
    """Explicit held pause through task_control (survives restart, released only by the named resume). `stop=True` also writes the
    Store's STOP file, exactly what `hive stop` writes; nothing else is stopped or killed."""
    r = _with(root, lambda s: _control_revision(s, job_id, expected_revision))
    iid = intent_id or "halt-" + uuid.uuid4().hex[:12]
    res = TC.intent(root, {"kind": "pause", "task_id": job_id, "expected_revision": r, "intent_id": iid, "reason": reason})
    if stop:
        (Path(root if not isinstance(root, Store) else root.root) / "STOP").write_text("Operator stop requested (hive pantheon halt --stop)\n", encoding="utf-8")
    return {"job_id": job_id, "held_pause": iid, "stop_file": bool(stop), "job": res["result"].get("job"), "status": status(root, job_id)}


def resume(root, job_id, *, pause_intent=None, clear_stop=False, reason=None, expected_revision=None):
    """Explicit release: the held pause must be named (`pause_intent`), and the STOP file is removed only with `clear_stop`.
    Neither runs anything; `run` does."""
    if not pause_intent and not clear_stop:
        raise Refused("resume is explicit: name the held pause with --pause-intent and/or pass --clear-stop")
    r = _with(root, lambda s: _control_revision(s, job_id, expected_revision))
    res = None
    if pause_intent:
        res = TC.intent(root, {"kind": "resume", "task_id": job_id, "expected_revision": r, "pause_intent_id": pause_intent, "reason": reason,
                               "intent_id": "resume-" + uuid.uuid4().hex[:12]})
    if clear_stop:
        (Path(root if not isinstance(root, Store) else root.root) / "STOP").unlink(missing_ok=True)
    return {"job_id": job_id, "released": pause_intent, "stop_cleared": bool(clear_stop), "job": (res or {}).get("result", {}).get("job"), "status": status(root, job_id)}
