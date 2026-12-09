# Prompt 04 shared implementation contract

Requirement: hive-cohesive-20261204-r1. Source C:/hive-work/cmp, build/prototype, HEAD 561aa33f0887cd6b1d135939e04327a4ba83fd87; accepted P02/P03 dirty aggregate 77da51086780fb80ab74f0fc7d3fe7db2683239efd1c90c73253794f8876feed. Preserve all prior effects and evidence.

Fresh readback: autonomous/operational-snapshots/cohesive-p02-audit-1796486035373579000/snapshot.json SHA256 e177a1fcb02ffbaa0c831e2547c97dbab2e7167fd62e6919831d462a099a1d8b. Source/full model config/plan bindings match, original A/B match, Android waiting states match, no other unsettled holds. Existing supervisor was alive and paused; identities require re-observation before controls.

## One task and execution authority

- Reuse workorder/job/<id>, workorder/jobs and Store typed events for side children, with additive kind=side_question. No separate queue/table/scheduler/daemon. Existing work/source records remain authoritative.
- Child binds immutable parent task/revision/event_cursor, selected evidence refs/hashes, read-only scope, separate question/context, current child requirement, desired state, owner/generation, operation/invocation, route/usage/result refs. Ordinary side text never enters parent dispatch.
- Persist the child, snapshot, immutable packet and deterministic eligible route BEFORE generation. Status/receipts require zero inference. Laya advice cannot grant eligibility; absent/failed advice falls back to the qualified resident route. Refusals/resource waits stay persisted and use ordinary wake semantics.
- Existing registered supervisor owns side execution: bounded side drain at a native Body polling or main step boundary, and ordinary idle selection. HTTP/CLI enqueue/read/control only. No console-owned competing inference thread. Global hold/STOP, owner fences and per-operation deadlines apply. No nested side drain/recursive delegation.
- Side generation is one read-only call through existing m2_model.source_call and canonical resource admission. Reuse resident base without loading/swapping. Actual HTTP cancellation may be unsupported: persist request and discard result at a supported boundary, retain active/unknown holds until positive completion. Never equate logical cancellation with stopped inference.
- Source/work pause/resume/cancel use current canonical controls with atomic revision/invocation/turn checks. Steering and side promotion append immutable amendments against expected revision. Wire accepted amendments into subsequent dispatched packets. A late old result is evidence only.
- Promotion is a single Store transaction checking destination revision and child lineage/result identity, deduplicating an explicit intent ID and child evidence. It updates parent amendment and child promotion receipt/events together. Never rerun a side effect. Changed destination requires explicit reconciliation against its current revision; stale requests reject unchanged.

## Public Python facade (task_control.py)

Use Store root or Store consistently and document finalized signatures before integration. Agreed external entrypoints:

- projection(root, task_id): canonical task state/revision/cursor, current attempts/operations/native handles, exact output refs/checks and truthful control labels; no evaluator/private input disclosure.
- intent(root, request): object with kind=status|ask|steer|enqueue|new_task|pause|resume|cancel|promote, task_id where applicable, expected_revision, invocation_id/turn when addressed, intent_id for dedup, and kind-specific data. Returns JSON-serializable intent/result/projection. Refuse unknown/unscoped kinds. No inference from this function.
- bind_surface(root, task_id, proof): records a host-provided T3 thread/run/project/workspace observation as provenance only; it never grants new execution/control authority.
- pending(root): existing side children eligible/waiting with canonical IDs (read only).

The supervisor calls side_tasks drain/run helpers internally, never through a recursive T3 host request. Concrete signatures may be refined with coordinator agreement.

## Ownership

- Claude integration worker: new task_control.py, side_tasks.py; narrow required changes to work_orders.py, body_jobs.py, supervisor.py, source_workflow.py and storage.py only if existing transaction API cannot suffice; tests/test_side_tasks.py and tests/test_task_control.py. No other source/reports/runbook writes.
- Claude surface worker: new task_cli.py, thin task command registration/dispatch in cli.py, a canonical bridge mode in existing console.py/console.html, tests/test_task_cli.py, tests/test_task_surface.py and docs/TASK_CONTROL_RUNBOOK.md. No core/schema writes. Canonical console mode must skip legacy allocation/recovery and must never start inference or task execution. It uses facade above and reports any required API refinement.
- Astra: this contract, all cohesive/campaign reports, acceptance runners, exact-source checks, live controls and actual T3 host observation/integration. Independent checker is read-only against completed bytes.

## Surface honesty and acceptance

Installed native T3 /side immediately forks and starts generation with composer modelSelection; no exposed HIVE pre-reply hook has yet been found. Do not claim the new bridge intercepts /side. Keep explicit A01 native projection/artifact/reconnect evidence versus the CLI/host bridge's own scope. Missing mandatory native access remains named; do not reimplement native ownership.

Focused tests need stale revision/turn, restart-held pause, transaction rollback/dedup, no parent text contamination, child-only cancellation with late result, pre-generation route/admission and Laya fallback. Then exercise useful main work and interpretive side work under the sole supervisor, exact timings/resource waits, deliberate promotion and reconnect. Compose preserved P02 native and P03 repair evidence without rerunning accepted effects. Existing CLI journeys must remain passing. Do not open held source or reserved TV evaluators.

Development source/report writes (combined incremental allowance 8 MiB) are held by live coordinator reservation dk-650f43acd834; p04-edit-admission.json names paths. Worker tests/native outputs require a separate canonical P01 reservation at actual destinations. No deletion, publication, new provider spend, model swap or unrelated process control.
