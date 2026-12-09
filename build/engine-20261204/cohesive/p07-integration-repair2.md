# P07 integration repair 2 — two re-review blockers

Worker: Claude Opus shared integrator, requested claudeAgent/claude-opus-5-5 high; actual model claude-opus-5-5. Token/cache/subscription usage unknown. No nested delegates, no canonical/app/device/model/supervisor controls, no root integrator/runtime/native helper edits, no scratch files.

Proof: first command `Set-Location C:/hive-work/cmp` → root `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`. `dk-e0c585c87318` confirmed via p07-coordinator-admission.json token 134409873934074911 = Store hold token = `_start_token(27980)`, state RESERVED, before writes. Start hashes: workflow_graph 51c8f29f…, source_workflow 8f417945…, test_p07_workflows ce49d2b0…, task_context 841c9e39… (unchanged, not needed).

## Blocker 1 — source-child upstream was contract-only
- `source_workflow._packet`: a contract with `upstream` gets an `UPSTREAM DEPENDENCIES` section (`workflow_graph.upstream_context`): graph job/node/revision, each bound head (job, state, requirement revision, output_sha256, path) and the accepted deliverable bytes (`final/*` of a source delivery, the accepted artifact of a work order), each re-hashed against the producing child's accepted manifest. It is in the packet's user message, which `harness_bridge.packet_text` passes verbatim to the native T3/OpenCode worker. Packet record adds `upstream {graph_job, node, graph_revision, heads_sha256}`.
- `_upstream_guard` (recursive `upstream_problems`) runs in `_drive.stop_here` before EVERY step: prepare, packet, propose (dispatch), apply (native/model edits), check, behaviour, deliver — so redeliver (which reruns `_drive`) is covered — and in `finalize` before and inside the DELIVERED/VERIFIED transaction. Refusal: evidence `source.stale_upstream`, `Blocked(kind="upstream")` → BLOCKED; completed steps (proposal, delivery package) stay as evidence, nothing stale is applied/delivered/accepted. Next action names the workflow `rebind` as the only way to new heads.

## Blocker 2 — transitive ancestry
`_heads` now validates each complete child's bound upstream recursively (`upstream_problems(s, up, _stack)`, cycle-safe by job-id stack): B's head exists only while every bound ancestor (A, and A's ancestors) is still the exact accepted head. Because every fence (`combine_problems` at dispatch/in dispatch txn/pre-accept/in accept txn, `final_problems` before and inside VERIFIED, Body preflight, graph advance, rebind, source guards) goes through `_heads`/`upstream_problems`, A moving after READY refuses the integrator even when it names only B. Applies to source and work-order children.

## Tests (p07-check.py only)
- `p07-repair2a-8c58513b.json`: test_p07_workflows 31/31, same_source true.
- **Final: `p07-repair2final-3d6b4a74.json` — 372 passed, 1 skipped (speech file-symlink permission), exit 0, same_source true**, disk dk-7150307845e4 RELEASED. Suites: test_p07_workflows, test_tool_descriptors, test_speech_tools, test_work_orders, test_work_order_disk, test_work_order_claim_history, test_supervisor, test_supervisor_control_yield, test_harness_bridge, test_body_jobs, test_body_recovery_regressions, test_disk_consumers, test_p06_research_integration, test_p06_memory, test_p04_composition_context, test_p05_dispatch, test_p04_source_dispatch, test_source_workflow, test_task_control, test_task_cli, test_side_tasks, test_harness_controls, test_p_cli, test_p05_static_fixes, test_p06_resident_context.
- New: `test_transitive_ancestor_change_between_effect_and_acceptance_refuses[accept|final]` (A→B→combine deps [B]; A amended after the integrator's effect / after its last accepted step → BLOCKED, never integrated, candidate retained); `test_source_child_native_packet_contains_exact_bound_dependency_heads` (real source job, packet user message and `HB.packet_text` contain the heads and PART:A bytes); `test_source_child_with_moved_dependency_is_refused_at_every_boundary[dispatch|apply|deliver|acceptance|redeliver]` (real git snapshot + loopback model stub; zero model calls when stale before dispatch, proposal kept but never applied, no delivery, delivered package kept but acceptance refused, redeliver refused; `source.stale_upstream` evidence).
- Prior receipts untouched, including the 305-pass `p07-repairfinal-a1e3bf97.json`; the earlier invalid oracle stays acknowledged in p07-integration-repair.md.

## Final hashes
| File | sha256 |
|---|---|
| src/hive/workflow_graph.py | d76cd79bdeacf6a89fdc2ad28766ec6421fa20f49ea4dc89e6a6bad5757bab0d |
| src/hive/source_workflow.py | 7b3d1302d5f7020900e27dba510850f4e597e8325a39f49cdfadc3c1b22102a3 |
| tests/test_p07_workflows.py | 78e7dff7b62ac689e4ae45eb93853b67051027ab4928f53cc917a22a2e0836d6 |
| unchanged: task_context 841c9e39…, work_orders 75606367…, body_jobs 1127decc… | |

## Limitations
- Upstream bytes are inlined only for small UTF-8 deliverables (≤4 KiB each, ~12 KiB total); larger/binary ones are named with path + sha256. Inlined text counts toward the source packet's token limit (oversize → PREPARATION_REPAIRABLE, nothing clipped).
- Source acceptance checks are immediately before each step and inside the acceptance transaction; between `stop_here` and the effect inside a step (e.g. mid-apply writes) there is no separate in-transaction check, as with other source steps.
- A stale source child stays BLOCKED(upstream); the workflow graph (rebind → new child bound to current heads) is the only path forward.
- Ancestry recursion re-reads ancestor outputs on every check (bounded by graph size ≤16 nodes).
- Canonical supervisor remains old/paused until the repair review passes.

## Release
Ownership of workflow_graph.py, source_workflow.py, tests/test_p07_workflows.py and this report released to the coordinator.
