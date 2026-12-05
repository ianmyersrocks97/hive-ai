# Recovery/source shared interface — diagnostic proposal

Requirement `hive-cohesive-20261204-r1`. Fresh-context Sol read-only diagnosis at committed `783cae815a1ccd3f9ac36eb83a052790a1619624`, with P01 dirty disk edits distinguished. No runtime behavior was exercised for Prompt02. Astra accepts the reuse boundaries below as the starting implementation contract; worker code must validate compatibility, not create a second queue or controller.

## Add to the existing authority

| Semantic | Existing location | Additive invariant |
|---|---|---|
| Task and current requirement | workorder/job and source/job, immutable definition_ref/contract_ref | requirement_revision, immutable amendments, desired_state, acceptance/checker version; dispatch pins current revision and late receipts retain producing revision. |
| Operation versus invocation | source _step/_skey, work steps/attempts, canonical resource operation_key | Stable semantic operation binds task/revision/logical step; each actual model/tool attempt gets a separate invocation identity. Retry cannot mint a new uncertain effect. |
| Intent/outbox | operator_runtime.O._txn and existing job mutation helpers | Persist typed intent, operation, dispatch-ready state and event atomically before launch. Embed PREPARED/DISPATCHED/UNKNOWN/RECONCILED and receipt in existing step/job, no duplicate queue. |
| Event cursor | Store events(seq,job_id,state,detail), per-job history | Commit compatible typed events with each authoritative mutation and cursor. Rebuild projections from immutable initial definition plus amendments/events without replaying effects. |
| Body handle | engine_tools execute/observe, .engine-control/body-started.json, native receipt | Runner/operation identity, native PID plus start token, input/script hashes, control/output paths/state/receipt. Publish through persistent Body owner, not inferred PID. |
| Fence | supervisor gen, work owner, source claim | Fence all authoritative mutations by owner/generation/current revision. Current source _mut/_beat need scrutiny; _claim increments generation without returning it in me. Preserve stale callbacks as evidence only. |
| Operator intents | supervisor control/stop_job, source _control_paused, work _paused/_park | Address intent/task/revision/attempt/turn; requested, acknowledged-at-boundary, exit-observed and resource-released are distinct. Held task pause must survive restart; PAUSED must not automatically resume. |
| Resource lifetime | resource_leases plus P01 disk admission | Live Body owns its reservations independently of Mind; dead reasoning owner never proves released resource. Unknown remains charged until reconciliation/readback. |

## Body lifetime connection

Current `work_orders._command`, `engine_tools._native` and `bounded.run_bounded` synchronously own Windows kill-on-close guards. Replacing their owner terminates children; retaining a PID does not demonstrate healthy Body continuity.

Use a narrow durable native-job runner for one already-committed trusted operation. That runner owns Blender's guard, deadline, output bounds, cancellation and receipt independently of replaceable reasoning. It cannot schedule new work. Launch it outside the replaceable Mind's kill-on-close tree through an explicit supported path. Keep all ordinary bounded/timeout tree safety. Missing launch acknowledgment must reconcile handle/readback rather than duplicate launch; do not globally enable breakaway or disable guards.

## File ownership for next fresh assignments

- Prompt02 Claude recovery: new `src/hive/body_jobs.py`, `work_orders.py`, `engine_tools.py`, specifically assigned supervisor control/dispatch portions, focused tests and runbook. Shared storage/event additions remain integrator-owned unless explicitly transferred as one unit. Coordinate all P01 resource changes after that worker releases ownership.
- Prompt03 worker: separate harness adapter module(s), harness tests/coverage and isolated frozen-base repair artifacts. No shared source_workflow/supervisor edits while P02 owns those contracts. Parent integrates a minimal source caller bridge after P01 ownership release and revision/fence interface agreement.
- One native session controller per route: T3 controls T3-owned sessions. Common result: task/revision, operation, invocation, native session/turn, owner/generation, cursor, output/check refs and actual usage coverage.

## Required real evidence

1. Bound purple/wide Blender task through ordinary staged work path. Observe active native PID/start token, replace only reasoning worker, reattach SAME native runner/Body and finish original receipt. Fresh reopen plus actual image/hash check.
2. Suppress acknowledgment after owned Blender output/receipt save. Resume/reconcile preserved operation by readback; one native start and one intended output set. Keep lost ack genuinely uncertain until resolved. Controlled injection is labeled, native Blender stays real.
3. Held task pause survives restart; matching resume proceeds. Stale control and late completion retain evidence without changing new ownership/current requirement.
4. Focused crash-transaction, deduplication, projection, revision, PID-reuse, inaccessible-owner and reservation-lifetime checks, plus ordinary bounded process-tree regressions. No full suite merely to repeat old count.

P02 and P03 implementation are not started or accepted by this proposal. Historical source challenge uses frozen `ce512f7…`; current maintenance source is already repaired. Preserve immutable evaluator and failure receipts.
