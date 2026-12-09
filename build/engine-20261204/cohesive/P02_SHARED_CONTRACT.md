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

## Accepted concrete implementation interface — resume 5 December 2026

Fresh Sol diagnosis at `561aa33f0887cd6b1d135939e04327a4ba83fd87` confirmed the
source mutation/heartbeat fence gaps, operation/invocation conflation and
automatic PAUSED selection. Astra accepts this additive interface before edits.
The diagnostic paragraph above remains historical, not the current dispatch state.

- **One integration owner:** Claude Opus owns `body_jobs.py`, `work_orders.py`,
  `engine_tools.py`, source fencing in `source_workflow.py`, required supervisor
  and CLI controls, disk/resource ownership handoff, associated focused tests
  and runbook. `storage.py` and all shared canonical event changes are explicitly
  transferred to this same owner as one unit. No other worker edits these files.
  Coordinator owns reports, acceptance, live controls and the later P03 bridge.
- **Store API:** `commit_record(key, *, fence, event_id, event_type, mutate,
  evidence_ref=None)` atomically validates `{owner,generation,requirement_revision}`,
  updates the existing KV record, inserts a typed envelope in existing `events`
  and writes `event_cursor`. `events_after(job_id, after_seq=0, limit=1000)` and
  `project_job(job_id, through_seq=None)` read/rebuild without executing effects.
  Existing transaction callers may use a transaction-internal equivalent; never
  nest transaction-owning helpers. Event payload includes sufficient immutable
  initial/amendment/after-state references to reconstruct the projection.
- **Job fields:** `requirement_revision`, immutable `amendments`, `desired_state`,
  acceptance/checker binding, `event_cursor`, complete fenced lease. Work-order
  `cursor` remains its step index. Legacy histories remain intact and accurately
  labeled; a migration baseline does not establish historical crash consistency.
- **Step fields:** stable `operation_id` for task/revision/logical step,
  `input_digest`, `request_ref`, `outbox_state` PREPARED/DISPATCHED/UNKNOWN/RECONCILED,
  append-only invocations and Body handle/receipt refs. Existing legacy `op_key`
  stays preserved. Each actual call has a fresh `invocation_id`; accounting binds
  that call and retains its semantic operation separately. Unknown effects cannot
  authorize another native start. Known rejected candidates retain their receipts.
- **Body API:** `submit(s, *, job_key, fence, operation_id, request_ref)`,
  `observe(s, *, operation_id)`, `cancel(s, *, operation_id, fence, intent_id)`,
  `reconcile(s, *, job_key, fence, operation_id)` and
  `run_committed(store_root, operation_id)`. This runner executes one committed
  trusted operation only. Launch from the existing supervisor path outside the
  replaceable guarded adapter; runner owns the native guard, deadline and logs.
  No scheduler, second supervisor, global breakaway or disabled guards.
- **Body handle:** runner/native PID and start tokens, operation/invocation,
  request/input/script hashes, output/control paths, deadline, resource IDs and
  receipt. Missing or inaccessible identity remains uncertain. Native readback
  proves a result; a dead Mind or received cancel request does not prove exit.
- **Controls:** addressed intent ID, task/revision/operation/invocation/turn,
  distinct request/acknowledgement/exit/resource-release evidence. Held task pause
  survives restart; only matching resume releases it. Stale callbacks remain
  immutable evidence and cannot update current ownership or requirement.
- **Disk handoff:** additive `transfer_owner(store_root, rid, *, expected_owner,
  new_owner, operation_id, evidence_ref)` or transaction-equivalent validates the
  committed operation and positively observed Body identity. Retain reservation,
  demands and full charge; a Mind finally block cannot release a live Body hold.
- **P03 bridge:** optional harness route only at source `_propose`, request binds
  task/revision/operation/invocation, pinned base/workspace, packet, allowed files,
  deadline and native execution owner. Result supplies edits/patch plus native
  session/turn, output/check refs, actual provider/model and usage coverage.
  Existing source apply/check/delivery/rollback remains authoritative. Match
  recovered replies by invocation and request digest. T3 owns its native sessions.

Implementation may refine argument plumbing to reuse current helpers, but any
semantic change to these boundaries must be resolved with the coordinator before
editing that boundary. No P02 completion is claimed by this interface agreement.


Ownership update: all implementation workers released their files. Coordinator owns shared Store/events, Body/work/source/resource integration, adapters and bridge. Final independent review is read-only. Unknown launch writers and unknown native effects retain disk holds even when registration is fenced or process exit is known.

## Exercised canonical contract

All prior file ownership has returned to the coordinator. p02-acceptance-summary.json qualifies same live runner/native identity, generation reattachment, one-effect lost-ack reconciliation, held pause across restart and typed projection reconstruction on canonical c5d. The runner retains ordinary containment and owns its native guard. Unknown disk/effect holds remain charged; abandoned unregistered launch does not itself prove every possible refusal writer exited. Superseded revision and late controls are evidence only. Other Store topologies and native families remain later qualifications.

## P03 exercised bridge and ownership release

All P02/P03 source ownership has returned to the coordinator. Native local read/edit/check, T3-owned Codex control/continuation, and ordinary source Claude delivery are bound in p03-acceptance-summary.json. Intent/outbox, invocation identity, generation reattachment, usage book-once and late result evidence share the canonical Store. Structured operator native-exit proof does not replace actual observation, stop a process or release a resource hold. No second scheduler, queue or supervisor was introduced.
