# C1+C2 worker spec — goal submission, task contract, typed registry planning

Repo D:/Repos/hive-ai, branch build/working-prototype @ c7683fe. Do NOT commit; conductor commits.
Write LF line endings. Do not touch evaluator/, configs/operator_policy.json, build/m2/, build/operator/capabilities_m2.json.
Read only what you need: src/hive/operator_runtime.py (whole), src/hive/console.py (operator section ~356-420 + its HTML/JS
for the operator panel + routes ~585-650), src/hive/cli.py (operator parser ~46-58 and handler ~151+),
tests/test_operator_runtime.py (for fixture/docker patterns), scripts/operator_demo.py (for the end-to-end pattern).

## Goal (from the build prompt, Gates C1 and C2)
A goal enters the ordinary operator console/API/CLI, is normalised into a versioned, persisted task contract, and a
bounded typed plan is built from REGISTERED capabilities (no manually chosen workflow), then executed step by step
through the existing `run_task` path (container + independent oracle). The old explicit `op` interface must keep working.

## New file: configs/capability_types.json (type signatures; not a pin, not policy)
types: folder (directory under the allowed root), inventory_file (.csv/.json id,group,bytes — the existing CONTRACT),
canonical_rows (convert's output; JSON array of {id,group,bytes}; subtype of inventory_file), group_summary (merge's
merged.json), inventory_diff (NO capability produces it yet — this is the C3 gap).
capabilities:
- convert: in inventory_file arity [1,1] -> canonical_rows; verifier evaluator/m2/oracle.py (registry capability)
- merge: in inventory_file arity [2,20] -> group_summary; verifier evaluator/m2/oracle.py (registry capability)
- snapshot: in folder arity [1,1] -> inventory_file; kind "builtin_adapter" = existing operator_runtime.snapshot_dir
  (inventory-snapshot-v1); verifier = type check: output must pass operator_runtime.intake_check + structured_verifier
  parse_source in the INVENTORY_SCHEMA. Label it honestly as an engineering adapter, not a learned capability.
max_steps: 6.

## New module: src/hive/goal_runner.py (keep it small; reuse operator_runtime helpers: Store, _sha, _json, _now, _txn, resolve, run_task, intake_check, snapshot_dir, Refused)

### C1 contract
`make_contract(goal_text, inputs, *, deliverable=None, budget=None) -> dict` — inputs = [(name, kind, bytes|path)].
- Deterministic parser `deterministic-v1`: explicit `deliverable` wins; else keyword rules on goal_text only
  (convert/canonical/normalis|normaliz -> canonical_rows; merge/combine/summar/per group/total -> group_summary;
  compare/diff/reconcil/changes between/added/removed -> inventory_diff). Zero or >1 matches -> state NEEDS_CLARIFICATION
  (structured, lists the supported deliverables). Never read instructions from input file contents.
- Contract fields: schema "hive-task-contract-v1", goal_text, goal_sha256, deliverable, output_schema (type name +
  description), inputs [{name, type, sha256, bytes}] (folder input: sha256 of its snapshot CSV bytes, taken at intake),
  success_criteria (e.g. "every registry step independently verified PASS by its pinned oracle", "deliverable type
  matches", "no model calls"), allowed_operations (capabilities in the type table), permissions {network:false,
  model_calls:0, side_effects:"write verified outputs under store output/ only"}, budget {max_steps, container_runs,
  wall_s} (defaults 6/6/600; caller may only LOWER them), deadline (created + wall_s), parser "deterministic-v1",
  created_at. contract_id = "g-" + sha256 of canonical JSON of the contract WITHOUT created_at/deadline, first 20 hex.
- Persist BEFORE execution: contract as content-addressed artifact (store.put_artifact) + key `operator/goal/<id>`
  = {goal_id, contract_ref, state, plan, steps[], reason, stages[], submitted_at}. Malformed input (bad name/type,
  over limits, path outside allowed root) -> Refused raised before anything runs, counted via note_refusal.

### C2 planner
`plan_goal(store, contract) -> plan` — eligible capabilities only: registry ops must `resolve()` OK right now
(revoked/rolled-to-incompatible/tampered => excluded, with the reason kept in plan["excluded"]); builtin adapters
eligible by the type table. Bounded search (BFS by step count, deterministic tie-break by op name) from the given input
types to the deliverable type, honouring arity and the canonical_rows ⊂ inventory_file subtype, max_steps from the
contract budget. Plan = {schema "hive-typed-plan-v1", steps:[{step_id, op, kind, capability, genome|adapter, inputs:
["input:<i>"|"step:<id>"], expected_output, verifier, allowance {container_runs, timeout_s}, after:[step_ids]}],
excluded:[...]}. Validate the plan independently of the search (`validate_plan`): reject cycles, unknown/incompatible
types, arity violations, revoked/ineligible capabilities, steps beyond max_steps. No plan -> goal state UNRESOLVED
with a structured gap (below). Plan is persisted on the goal record before step 1 runs.
Expected plans: N inventory files + group_summary -> [merge]; 1 file + canonical_rows -> [convert];
folders A,B + group_summary -> [snapshot A, snapshot B, merge]; folder + canonical_rows -> [snapshot, convert].

### Gap record (C3 will consume it; do NOT start discovery)
key `operator/gap/<sha(unmet type + sorted input types)[:16]>` (dedup: second hit appends the goal_id to `goals`,
count++): {unmet_type, desired_behavior (from output_schema), input_types, capability_inventory (eligible ops + types),
goal_ids, allowed_tools ["registry capabilities", "builtin adapters"], success_criteria (from contract), status "OPEN",
discovery "not started (C3)"}.

### Execution
`run_goal(store_root, contract, inputs, *, stop_path=None)` executes steps in order through `run_task` (registry
ops) or snapshot_dir + type check (builtin). Intermediate outputs become the next step's input files (name
`<step_id>.json` / `.csv`, bytes = the exported artifact). Check STOP and remaining budget before every step
(STOPPED / BUDGET_EXHAUSTED; nothing further runs). If a step's state is not VERIFIED (incl. REJECTED for a
non-final step), stop dependents: goal state STEP_FAILED with the step's reason. Final goal state VERIFIED only if
every step verified; deliverable = final step's exported artifacts (refs). Record per step: task_id, mode
(`saved_result_replay` vs `retained_capability_reuse` vs `builtin_adapter`), genome/adapter, verdict, artifacts.
Goal-level counters: model_calls must stay 0 (assert from operator counters before/after). Same contract resubmitted:
steps replay via run_task's existing replay rule and the goal record says so (replay is NOT execution).
`recover()` in operator_runtime must also turn RUNNING goals into INTERRUPTED (extend it minimally).

## Interfaces (old interface unchanged)
- API: POST /api/operator/goal {goal, sources:[relpaths under allowed root; folders allowed for snapshot], deliverable?,
  budget?} -> {goal_id, state}; runs in the same single-task thread slot as op_submit. GET /api/operator adds
  `goals` (latest 50: contract summary, plan steps, step states, receipts/verdicts, reason, gap ref).
- Console HTML: one goal text box + optional deliverable select + submit, and a goals table (state, plan, steps,
  reason). Reuse the existing operator panel styles/JS; no new framework.
- CLI: `hive operator goal "TEXT" SOURCES... --allowed-root R [--deliverable T]` printing the goal record JSON.

## Tests: tests/test_goal_runner.py (follow test_operator_runtime.py fixtures; monkeypatch the container where the
existing tests do; keep ONE real-docker end-to-end test marked like the existing docker tests)
contract valid/ambiguous/malformed/outside-root; contract persisted before step 1; planner expected plans above;
validate_plan rejects cycle, incompatible type, arity, too many steps; revoked merge never executes (plan excludes it,
goal UNRESOLVED, container_runs unchanged); inventory_diff -> gap recorded + dedup; STOP before step; budget
exhaustion; prerequisite failure stops dependents; restart (close+reopen store, recover) preserves goal, contract ref
re-hashes, plan provenance; replay identified separately; model_calls == 0.

## Evidence script: scripts/goal_demo.py
Mirror scripts/operator_demo.py but drive the CONSOLE API (real server, real docker) with fresh goals on copies of
D:/HIVE-operator-inputs into build/c-series/c12-demo/: (1) convert goal, (2) merge goal, (3) folders->merge
composition, (4) revoked capability refused without execution then reselect, (5) inventory_diff -> gap, (6) restart
server + same goal -> replay identified, (7) old explicit op submit still works. Write a summary JSON with pass/fail
per check, downloads verified by sha256, operator counters (model_calls 0). Run it once and report the result.

## Report back (<= 400 words): files changed, test command + counts, demo summary path + pass/fail per check,
anything you could not do and why. Use pytest with `--basetemp D:/tmp/c12 -p no:cacheprovider`. Do not run the
full suite.
