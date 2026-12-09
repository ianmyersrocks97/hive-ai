# P07 integration repair (ordinal 3) — seven review findings

Worker: Claude Opus implementation sub-agent, requested claudeAgent/claude-opus-5-5 high; actual model claude-opus-5-5. Token/cache/subscription usage unknown. No nested delegates, no model/canonical/app/device/supervisor controls, no publication, no new spend.

Proof: first command `Set-Location C:/hive-work/cmp` → root `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`. Admission `dk-e0c585c87318` RESERVED, pid 27980, start token matched 134409873934074911 before writes. Base files at start: workflow_graph d56d367a…, work_orders c25768e9…, body_jobs e852254f…, test_p07_workflows 33c49a7d….

## Fixes
1. **Accepted-manifest heads** (`_heads`): a child head exists only when live bytes equal the child's OWN accepted manifests (source: delivery `manifest_ref` files, excluding the later-written manifest.json; work order: every accepted step's `output_manifest`). Head digest is over the accepted manifests. Rewritten bytes → node INVALID/STALE; `rebind` refuses ("refused: <node>: accepted output … no longer matches the child's accepted manifest"); only the child's own workflow can re-accept.
2. **Dependency heads bound into the child**: `_submit_child` adds `upstream {graph_job, node, graph_revision, heads}` to the child definition (work order definition artifact + record; source contract field) → content-derived job id requires current inputs. Child packet carries `upstream.inputs`; dispatch/acceptance/final fences re-verify them. Mirror marks a child STALE when its bound upstream ≠ live dependency heads. `rebind` clears child ids of dependent nodes (old ids kept in `superseded_children`), so A→B never reuses B made for old A. Existing-job children may not have deps (validation).
3. **Body-side authoritative check**: `work_orders.body_preflight` runs INSIDE `body_jobs._run` after runner registration and before disk handoff/adapter: `_pins`, fresh registry/built-in descriptor, re-observed target binding, upstream/graph heads. Refusal → invocation ABANDONED/outcome not_started with `preflight {refused, problems, evidence_ref}` artifact; passing check also recorded. Work order parks BLOCKED "Body refused before the effect" (no silent re-dispatch).
4. **Final atomic recheck**: `final_problems` re-runs the fence for EVERY accepted step's own packet; checked before `_park(VERIFIED)` (evidence `workflow.stale_final`, BLOCKED, accepted candidates retained) and again inside the VERIFIED transaction before `integrated()`.
5. **Procedure schema**: `_proven_job` uses `rec["source_job"]` / `rec["version"]` (memory_store.procedure_version).
6. **Research authority**: recipes keep `research_sources`; `submit_recipe` restores them with `composition.required_sources`.
7. **Integrator lineage**: `rebind` refuses when the parent already accepted any step under the old revision (submit a new parent); per-step and final checks also refuse accepted steps whose packet revision is not current. Evidence and operation/invocation ids are kept.

## Tests (p07-check.py only)
- `p07-repair1-d8aa3229.json`: 23/23 P07 focused, same_source true (before the sample test was decoupled).
- **Final stable: `p07-repairfinal-a1e3bf97.json` — 305 passed, 1 skipped (speech file-symlink permission), exit 0, same_source true**, disk dk-945c5ad98090 RELEASED. Suites: test_p07_workflows, test_tool_descriptors, test_speech_tools, test_work_orders, test_work_order_disk, test_work_order_claim_history, test_supervisor, test_supervisor_control_yield, test_harness_bridge, test_body_jobs, test_body_recovery_regressions, test_disk_consumers, test_p06_research_integration, test_p06_memory, test_p04_composition_context, test_p05_dispatch, test_p04_source_dispatch, test_source_workflow, test_task_control, test_task_cli, test_side_tasks, test_harness_controls, test_p_cli.
- New regressions: chain child bound to exact heads + rebind makes a NEW child + child dispatch fence; final recheck after last step (amended dependency during the boundary drain) keeps the accepted candidate; rebind refuses accepted step lineage; asynchronous Body (real separate process, non-repeat_safe registry tool) refused after target change and after registry change between the Mind's checks and Body registration, adapter never started; Body passes when nothing changed; procedure-id compile; P06 research recipe reuse VERIFIED with research sources preserved.

## Corrected test oracle
`test_combine_whose_dependency_moves_mid_flight_is_evidence_then_explicit_rebind` previously asserted `rebind → advance → READY` after the integrator rewrote partA's accepted bytes — it enshrined finding 1 (tampered bytes blessed as a new head). It now asserts the node is STALE with the accepted-manifest reason and that `rebind` refuses (revision stays 1). Prior receipts (integ1–4, affected1, final1 278/1skip) are preserved unchanged as historical; final1's pass included that invalid oracle and does not establish the repaired behavior.

`test_executable_sample_integrator_and_staged_app_probe` was reduced to the staged-app probe (`test_staged_app_probe_sample_identity`): the coordinator replaced `p07-scratch/integrator/integrate.py` with its fixed scenario integrator (media-binding.json, no args), so my old packet-shape test no longer applies to that coordinator-owned file.

## Final hashes
| File | sha256 |
|---|---|
| src/hive/workflow_graph.py | 51c8f29f3a6420e1da8f46e7ce91ed699457227cbe0b3c5878d5cf44bab484ea |
| src/hive/work_orders.py | 756063676b405441ceeb3499e664da01030492f31e3204991ea74f6e4f7217b5 |
| src/hive/body_jobs.py | 1127deccce446c9bcb21423fc1b44b6b4bfede2e0a6dfb1234f520bbbc5f9c0d |
| tests/test_p07_workflows.py | ce49d2b02df990fd399e2b6c0d799635c11a928523ddab7bd8ce1d07c7a87bf5 |
| unchanged: supervisor e103f5a0…, source_workflow 8f417945…, compositions fd681a0c…, tool_descriptors 7c50c174…, cli 1574183e… | |

## Remaining notes
- A source child receives its bound upstream heads in its contract (identity/provenance and the graph fences); whether the native brief exposes them to the T3 child depends on the scenario contract's own context fields.
- A tampered work-order child cannot be re-accepted (VERIFIED is terminal): recovery is a new graph. A source child can re-accept through its own `redeliver` (new delivery manifest).
- Body preflight refuses a Body whose work-order record is missing (fail-closed).
- The canonical supervisor still needs a coordinator-controlled restart to run this code.

## Release
Ownership of workflow_graph.py, work_orders.py, body_jobs.py, tests/test_p07_workflows.py and this report released to the coordinator.
