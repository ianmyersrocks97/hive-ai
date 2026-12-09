# P07 integration worker report (shared source/schema integration owner)

Worker: Claude Opus implementation sub-agent. Requested claudeAgent/claude-opus-5-5 high; actual model claude-opus-5-5. Token/cache/subscription usage unknown. No nested delegates, no model calls, no canonical jobs/controls/devices/apps, no publication, no new spend. Developer collaboration (Sonnet descriptors, Sonnet speech) is NOT runtime graph evidence.

## Proof of target
First command: `Set-Location C:/hive-work/cmp` → Get-Location `C:\hive-work\cmp`, git root `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`. P06 dirty aggregate a9a1bd7b… never reset. Admission `dk-e0c585c87318`: RESERVED, pid 27980, `_start_token(27980)` = token 134409873934074911 verified before edits. Canonical supervisor observed paused (`pause: true`), instance sup-34044-37e577; not controlled.

## Files (final sha256)
| File | Change | sha256 |
|---|---|---|
| src/hive/workflow_graph.py | NEW | d56d367a6b7f5260a86e4aa70db9b3efe885a24d9649d96fe35d5be8cb1d44d0 |
| src/hive/work_orders.py | descriptors/graph/target hooks, speech builtin | c25768e9405b944c11dc9921d9e19b1ec4a748dec404a02957f6e84a0a60bc7e |
| src/hive/supervisor.py | consume_hooks + advance in `_step`; hooks in `_queue_waiting` | e103f5a04bcc5e977382f47b892860b4e95d08132899a37deb1dba05cf755239 |
| src/hive/source_workflow.py | `next_runnable`: BLOCKED(host) wake via supervisor marker only | 8f417945a9c8942fb2b858138aa93827929cba2b86b5463835db50780363a24c |
| src/hive/compositions.py | `_tool_identity` adds `speech_tools_sha256` ONLY for speech orders | fd681a0c6224ef98570b9a4a5544fd553e9b5cb3f2a8426ec12b35388a9b03fb |
| src/hive/tool_descriptors.py | `snapshot(..., builtin_pins=None)` | 7c50c174d3e0d18b178af23df2ab29528454c9d0d9529042d657ba0c1bfc97d0 |
| src/hive/cli.py | `hive workflow …` registration/dispatch (4 lines) | 1574183e538da74b020981893e0bfbecfabf6335e8b975d05601dc9182b0f008 |
| tests/test_p07_workflows.py | NEW (17 tests) | 33c49a7d8bbf9c679c259870966ca56a5f776e24c3df9c71c44c8d7ae2af3b61 |
| docs/APPLICATION_WORKFLOWS_RUNBOOK.md | NEW | 41151829e65eb565a94c47d8caa09fdd5efd02cb03c7b1c5dc3102086005d056 |
| p07-scratch/integrator/integrate.py | NEW sample adapter | a3e458a2b96866114cb5e92167a6c827f40495ea3332ffd323a46bdc4fb2992c |
| p07-scratch/integrator/registry.json | NEW sample registry | d6a78ef2fac26096ba1a7f7b196b3af47eb72bca2667690e2dae9a7c8a9a465a |
| p07-scratch/integrator/staged_app_probe.py | NEW process-safe probe | 2c1eeaa255a8d6832f2c0480aa688e53763b1b69e21206d2e4d9f3cc9b15547f |

Unchanged (read, no edit needed): harness_bridge.py, task_context.py, body_jobs.py, storage.py, task_cli.py, speech_tools.py (7f9f4ff6…), windows_speech.ps1 (122d0a8b…), tests/test_tool_descriptors.py (096889e6…). No deletions.

## Checks (all via p07-check.py; fixture stores only)
- **Final stable: `p07-final1-5ddfef0f.json` — 278 passed, 1 skipped (speech file-symlink permission), exit 0, same_source true**, disk dk-95985dcbffb6 RELEASED. Suites: test_p07_workflows, test_tool_descriptors, test_speech_tools, test_work_orders, test_work_order_disk, test_work_order_claim_history, test_supervisor, test_supervisor_control_yield, test_harness_bridge, test_body_jobs, test_p06_research_integration, test_p06_memory, test_p04_composition_context, test_p05_dispatch, test_p04_source_dispatch, test_source_workflow, test_task_control, test_task_cli, test_side_tasks, test_harness_controls, test_p_cli.
- Earlier: integ1 (3 fail, fixed), integ2 (1 fail, fixed), integ3 24/24, affected1 138/138, integ4 101 passed but same_source false (my speech edit mid-run) — superseded by final1.
- Sources were stable only for MY run; coordinator must rerun affected final checks if other authors changed source.

## Contracts implemented
1. **Graph on ONE work order** (`graph` field, typed events `workflow.graph_advanced/graph_rebound`; projection matches). Nodes retrieve/reason/execute/verify/combine, deps, child (source contract artifact / work order+registry artifacts / existing job id), `child_job_id`, `invocation_ref`, `producing {requirement_revision, context_revision}`, input/output manifest, head, state. Parent's own steps = single integrator. Index `workflow/graphs` (KV list, not a queue).
2. **Supervisor-owned advancement**: `advance(s, owner)` refuses unless owner+pid+start token = `supervisor/instance`. Submits ready nodes through SW.submit/WO.submit (content ids → idempotent), mirrors child state (DELIVERED/VERIFIED = DONE; AWAITING_CHECK/BLOCKED = WAITING), freezes `expected_heads` → READY. WO `next_runnable/run_job` gate the parent until READY.
3. **Integrator fence**: `packet.graph = {revision, inputs[{node, job_id, path, output_sha256}]}`; heads re-derived live before dispatch, inside dispatch txn, before and inside acceptance txn. Moved head / old revision / existing integrated head → `workflow.stale_combine` evidence, BLOCKED, nothing integrated. VERIFIED → `graph.integrated` (immutable). Moved completed child → STALE + pending dependents STALE (no rebase); `rebind` = explicit new revision.
4. **Addressed updates**: `address()` forwards a task_control intent to the child's own owner.
5. **Hooks**: `ingest_hook` id = sha(provider, task, invocation, cursor, type); payload digest compared (Store's global event dedup never reached for a changed payload); identical → duplicate; changed → refused + `workflow.hook_conflict`. `consume_hooks` (registered supervisor only): host_result → `HB.supply_host_result`; recorded → wake marker → ordinary source run adopts/checks; stale (revision moved) → wake → run parks NEEDS_RECONCILIATION (existing `work reconcile --redo --native-proof`). Hook never mutates the job or accepts.
6. **Typed recipes**: `compile_recipe` (saved workflow / VERIFIED wo / procedure id) → stages with descriptor/checker/input identity, refuses when the proven run's frozen descriptors aren't current; `submit_recipe` re-checks; `stages` derives from the job record. Resume = existing WO run (op/invocation ids kept; tested).
7. **Reads**: `read_batch` coalesces identical, batches unique concurrently, preserves every failure.
8. **Live tools**: each new WO stores `tools` (projection ref, authorized ids, original registry path; frozen registries locate their pinned registry JSON). Built-in identity: site.* → site_tools.py; hive.goal → goal_runner.py + work_orders.py; speech.transcribe → speech_tools.py + windows_speech.ps1. Fresh reload + `assert_current` before dispatch, in dispatch txn, immediately before launch (a prepared Body is `_abandon`ed = proven not started). Packet `tools = {snapshot_revision, projection_ref, selected, expandable}`. `expand_tools` re-projects on unrelated change (prior descriptors must be identical) then strict `TD.expand`. Legacy jobs without `tools` unchanged.
9. **Targets**: `register_target` (operator probe argv), `observe_target` (generation bumps on identity change), step args `target` (+ optional `target_binding`) re-observed at dispatch, compared in txn, re-observed immediately before effect → StaleTarget → BLOCKED.
10. **Speech builtin** integrated (dispatch prefix `speech.`, not registry-shadowable). Retained site/goal procedure `tool_identity` bytes unchanged (key only added for speech orders). No microphone/general ASR claim.

## Executable scenario example (coordinator runs it; not run by me)
Registry: `p07-scratch/integrator/registry.json` (`media_review`: integrate.py body/verify, repeat_safe). Parent order:
```json
{"goal": "Integrate both verified viewer parts with the native Tub Flight MP4 and its editable recipe into one staged review bundle",
 "input": "C:/hive-work/p07-apps/media/parent-input",
 "steps": [{"capability": "media_review", "args": {"mp4": "<abs MP4>", "recipe": "<abs editable recipe>"}}]}
```
Graph: two `source_contract` children (tiny pinned staged repo, disjoint `allowed_files` viewer.js / viewer.css, `harness.route` "t3-claude", own checks), one `combine` node with deps both. Sequence:
```
hive --store C:/hive-work/demo/c5d workflow submit --order parent.json --graph graph.json --registry …/p07-scratch/integrator/registry.json
hive --store … work start            # registered supervisor: advance → children submitted → HOST_PENDING (BLOCKED host)
hive --store … work harness-pending  # T3 parent runs the two native children
hive --store … workflow address wo-… viewer_css --request steer.json      # addressed update while pending
hive --store … workflow hook --provider claudeAgent --task sj-… --invocation INV --cursor N --type host_result --payload receipts.json   # repeat once = duplicate
#  stale child callback → evidence; run parks NEEDS_RECONCILIATION → work reconcile --redo --native-proof … → fresh invocation
#  stop/restart the supervisor mid-graph → next pass continues from canonical records
hive --store … workflow show wo-…    # READY → COMBINING → DONE, integrated head
```
Staged-app freshness: register `staged_app_probe.py <staged_dir> <server.json {pid, token}>` as a target; actions bind generation; rebuilt bundle or replaced server refuses. Probe self-locates C:/hive-work/cmp/src; use `_start_token`, never `os.kill`.

## Gaps / notes for coordinator
- The canonical supervisor process (pid 34044) runs pre-P07 code in memory; graph/hook consumption needs a supervisor restart under coordinator control.
- New hive.goal jobs pin work_orders.py: editing it between submit and dispatch refuses them as stale (by design).
- Graph FAILED leaves parent QUEUED-but-gated (visible via `workflow show`); no auto-cancel.
- A BLOCKED(host) source job becomes runnable only via a consumed hook marker; historical BLOCKED jobs are untouched.
- Integrator verify is structural (reopen + hashes + references); playback/pixels/interaction remain separate family evidence. Android sj-206f16fc3b21/sj-ad0176f5abf1 untouched (AWAITING_CHECK). OpenGame dependency untouched.
- Alternative structure considered: separate graph record keyed by graph id. Rejected: a second authority beside the work order; the chosen design keeps one record, typed events and existing gates.

## Release
Ownership of all files above (incl. tool_descriptors.py, speech files, scratch/integrator) released to the coordinator. Scratch kept; nothing deleted.
