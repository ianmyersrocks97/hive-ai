# Application workflows runbook (P07)

Implementation: `src/hive/workflow_graph.py` plus narrow hooks in `work_orders.py`, `supervisor.py`,
`source_workflow.next_runnable`, `compositions._tool_identity`, `tool_descriptors.snapshot(builtin_pins)` and the CLI
(`hive workflow ...`). No new queue, table, database, daemon, supervisor or native-session owner.

## 1. Dependency graph on one work order, one integrator

A graph is additive metadata (`graph`) on ONE parent work order. The parent's own steps are the single integrator
("combine" node). Child nodes are ordinary jobs on the existing queues: a source contract (`sj-…`, may use a T3 route
and the HOST_PENDING bridge), a work order (`wo-…`) or an existing job id.

```
hive --store S workflow submit --order parent.json --graph graph.json --registry registry.json
hive --store S workflow show wo-…
```

`graph.json`:

```json
{"nodes": [
  {"id": "viewer_js",  "type": "execute", "child": {"source_contract": { ...hive-source-contract-v1, harness.route "t3-claude", allowed_files ["viewer.js"] ... }}},
  {"id": "viewer_css", "type": "execute", "child": {"source_contract": { ... allowed_files ["viewer.css"] ... }}},
  {"id": "review", "type": "combine", "deps": ["viewer_js", "viewer_css"]}
]}
```

Node types: retrieve / reason / execute / verify / combine. Exactly one combine (the parent), DAG only, ≤16 nodes.

Supervisor pass (`Supervisor._step`, registered owner only, skipped while paused):
1. `consume_hooks` (section 3), 2. `advance`: submits ready children in dependency order (content-derived ids, so
re-submission is idempotent), mirrors child state (source DELIVERED / work order VERIFIED = DONE; AWAITING_CHECK and
BLOCKED = WAITING, never complete), records producing revision/context revision, invocation ref and a live output
manifest digest (coalesced batched reads). When every dependency is DONE the heads are frozen (`expected_heads`) and the
graph becomes READY. Only then does `work_orders.next_runnable/run_job` let the parent run.

Integrator packet: `packet["graph"] = {revision, inputs: [{node, job_id, path, output_sha256}]}`. The heads are re-derived
live before dispatch, inside the dispatch transaction and before/inside the acceptance transaction. Any moved head, an
older graph revision or an existing integrated head refuses: the late result is kept as `workflow.stale_combine`
evidence, the parent parks BLOCKED, nothing is integrated. On VERIFIED the accepted artifact becomes
`graph.integrated` (immutable; `rebind` refuses on a DONE graph).

A completed child whose head moves later turns STALE and every pending dependent turns STALE: never rebased.
Explicit continuation: `hive workflow rebind wo-… --by WHO --reason WHY` (new graph revision, current heads re-derived),
then `hive work retry wo-… --reason …` if the parent was BLOCKED.

Addressed child updates: `hive workflow address wo-… NODE --request intent.json` forwards a task-facade intent
(`steer`, `pause`, …; `task_id` filled with the child) to the child's own owner; parent records evidence.

## 2. Native T3 children

A child with `harness.route` `t3-claude`/`t3-codex` reaches HOST_PENDING through the existing bridge and parks
BLOCKED(host). T3 (the parent host) performs the native delegate/read/control and files the receipts as a hook:

```
hive --store S work harness-pending
hive --store S workflow hook --provider claudeAgent --task sj-… --invocation INV --cursor 17 --type host_result --payload receipts.json
```

`receipts.json` = `{"receipts": {"delegate": {...}, "read": {...}, "control": [...]}}` (same shape as `work harness-supply`).

## 3. Hooks: durable, deduplicated, supervisor-owned

`ingest_hook` binds provider/task/invocation/cursor/type into the hook id and stores the payload digest. Identical
redelivery returns `duplicate: true` (no effect). A different payload under the same binding is refused and recorded
(`workflow.hook_conflict`). Ingestion is never acceptance. The CURRENT registered supervisor (owner + pid + start token)
consumes: `host_result` → `harness_bridge.supply_host_result` (stale/late/invalid stay evidence). A recorded result sets
a wake marker so the ordinary source run adopts it and runs its own apply/check/deliver; a stale callback (revision moved
by an addressed update) wakes the job only so it parks NEEDS_RECONCILIATION with the exact
`work reconcile --redo --native-proof` next step.

## 4. Typed recipes

```
hive --store S workflow compile <saved-workflow | wo-VERIFIED | procedure_id>
hive --store S workflow run-recipe artifacts/<recipe>.json INPUT_DIR
hive --store S workflow stages wo-…
```

The recipe records retrieve/reason/execute/verify/combine stages with descriptor, checker and input identity; compile
and submission refuse when a used descriptor is no longer current. Execution is the existing work-order run: effects
serialize, an interrupted run resumes the next stage and completed steps keep their operation/invocation ids.

## 5. Live tool descriptors

Every new work order stores `tools` = projection of the selected tools from a snapshot of its authorized registry plus
built-ins. Built-in identity pins the executing code: `site.*` → `site_tools.py`; `hive.goal` → `goal_runner.py` +
`work_orders.py`; `speech.transcribe` → `speech_tools.py` + `windows_speech.ps1`. At each dispatch HIVE reloads the
ORIGINAL registry file (frozen registries: the pinned registry JSON in their cwd), re-hashes, and asserts the selected
descriptor before, inside the dispatch transaction and immediately before the native launch (a prepared Body is
abandoned, proven never started). The packet carries `tools = {snapshot_revision, projection_ref, selected, expandable}`.
`hive workflow tools-expand wo-… TOOL…` re-projects against a changed snapshot (prior descriptors must be byte-identical)
then expands. Legacy jobs without `tools` are unchanged. Parameter schemas stay the explicit legacy packet contract.

## 6. Application / device target freshness

```
hive --store S workflow target-register app1 --kind staged-web --probe '["C:/…/python.exe","…/staged_app_probe.py","STAGED_DIR","server.json"]'
hive --store S workflow target-observe app1     # -> {generation, identity_sha256, ...}
```

A step whose args contain `"target": "app1"` (optionally `"target_binding": {generation, identity_sha256}`) re-runs the
probe at dispatch, re-checks inside the dispatch transaction and re-observes immediately before the effect. A changed
target/session/build/reconnect generation refuses the stale action. The probe is the family-specific check owned by the
operator/coordinator; HIVE only binds and compares. Sample probe:
`build/engine-20261204/cohesive/p07-scratch/integrator/staged_app_probe.py` (process start token, never `os.kill(pid, 0)`).

## Limits

- Graph FAILED leaves the parent QUEUED but gated; status is in `workflow show`.
- Hook types: `host_result`, `native_status` (observation only).
- Integrator and family checks (playback, pixels, interaction, install) are separate coordinator-owned evidence.
