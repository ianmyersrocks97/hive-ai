# HIVE observed work orders

The existing operator now accepts ordered tool work as well as source-editing
contracts. Both queues live in the existing SQLite Store and are drained by the
same supervisor. An exhausted or blocked order keeps its evidence while the next
job proceeds. Existing Android/source jobs keep their resource and visual gates.

On this workstation, use `C:/hive-work/cmp` (`build/prototype`) and the existing
`C:/hive-work/demo/c5d` store. Set `PYTHONPATH` to the checkout's `src` directory.
The accepted M2 bundle must already be imported for the inventory step:

```powershell
$env:PYTHONPATH = 'C:\hive-work\cmp\src'
python -m hive --store C:/hive-work/demo/c5d operator import
.\scripts\hive-work.cmd configs/work-order.example.json C:/hive-work/demo/c5d
```

That launch submits the example and drains the queue. If the scheduled supervisor
already owns the store, it receives the queued job; the second worker exits with
the owner's PID. `work launch --contract FILE --watch` keeps a foreground worker
watching the queue. No service is registered by submission or launch.

```powershell
python -m hive --store C:/hive-work/demo/c5d work status
python -m hive --store C:/hive-work/demo/c5d work inspect JOB_ID
python -m hive --store C:/hive-work/demo/c5d work workflows
python -m hive --store C:/hive-work/demo/c5d work reuse mom-site-preview D:/another/public/site
python -m hive --store C:/hive-work/demo/c5d work start --max-idle-s 0
```

A work order has `goal`, `input`, `steps` and optional `save_as`. Each step names a
`capability`, optional `args`, an optional initial `action`, and an `attempts`
budget (default three, maximum eight). Inputs are fingerprinted when submitted;
an edited input requires a new submission. Repeating an identical order is
idempotent. Maximums are twelve steps, 1,200 goal characters, 2,048 UTF-8 bytes
of arguments per step, 8,192 bytes per dispatch packet, and 1,800 active wall
seconds (default 600). Inputs and outputs are bounded to 4,096 files / 128 MiB.

The first `site.audit` action checks `index.html`. If linked stylesheet coverage
is missing, the observer rejects it and the mind selects `styles`. The accepted
`audit.md` and `audit.json` explicitly report missing and out-of-scope references.
This is an audit, so a correctly reported missing asset is an accepted result.
Scope is the entry page, its inline CSS and one level of linked CSS `url()`;
there is no nested import, srcset, generated URL, external-site or visual check.

`hive.goal` calls the existing typed planner and signed/retained capability
registry. Its `args` include `deliverable` and optional relative `sources`
(default the input directory). The body writes `goal.json`. The observer checks
current admission eligibility, reopens the outputs and replays the goal through
the existing independent verifiers, within the order's remaining wall budget.
The example's inventory uses the existing retained M2 `convert` capability.

`site.preview` writes `preview.zip` from supported public web file types only.
The observer compares every archived path and byte with the selected input.
Hidden paths and links are refused/excluded; non-web files are excluded. Use an
already-public output directory, never a repository containing private data.
An archive's byte fidelity does not establish that the site is visually correct
or that references outside the selected directory will work when opened alone.

Each attempt has its own `output/workorders/JOB/step-N/attempt-N` directory.
The job records the goal, cursor, budget, compiled task packet, observer findings,
artifact pointers and hashes. A restart preserves accepted steps. An interrupted
attempt consumes its reserved time and attempt; it cannot silently replenish
either. Changed inputs, accepted artifacts or tool pins block the job.
Ordinary pause waits for the current bounded attempt; STOP prevents acceptance
of an interrupted adapter. `work retry JOB --reason TEXT` retains spent attempts
and completed steps; it does not reset a budget.

Only a fully accepted job retains its successful route. `save_as` makes that
sequence directly reusable after the first success. Two distinct successful
input manifests mark it `repeated-verified-sequence`. Without `save_as`, the
second success automatically creates a `workflow-<signature>` name. The next
input reuses the successful actions and undergoes all observers again. This
retains and parameterizes a working sequence; it does not generate new code or
claim model-weight learning.

## Operator-registered tools

Pass `--registry tools.json` to `work submit` or `work launch`. Each entry uses
the handoff's `file`, `expect`, `actions` (argument lists) and `verify` contract.
Commands run in the registry's directory; `{python}` resolves at registration.
The registry, referenced local files and resolved executable are hashed and
checked at dispatch. Built-in capabilities cannot be overridden. A verifier
returns `ok`, `discrepancy` and `facts` after reopening the declared artifact.

Body and verifier receive JSON on stdin with `goal`, `input`, `args`, `action`,
`expected`, `artifact`, `prior_artifacts`, `last_observation`, `previous_attempt`,
`attempt`, `remaining_attempts` and `remaining_s`. The last observation contains
the bounded discrepancy plus a pointer to full evidence. `can_revise: true`
allows the same action to revise its previous candidate. `repeat_safe: true`
declares that a crashed staged attempt can be retried; otherwise the job blocks
for inspection. `timeout_s` defaults to 60 and cannot exceed 300. Responses are
limited to 64 KiB. Process trees are terminated on time/output limits.

These are trusted operator tools with the local user's access, not a sandbox or
a way to admit model-generated code. Newly generated capabilities continue to
use `scripts/hive_admission.py` and its existing evaluation, signing, rollback
and revocation path. Adapters that invoke models must use HIVE's governed model
gateway and usage ledger. Opaque adapter costs are marked unknown; they are
never invented as zero. The built-in audit/inventory/ZIP path makes zero model
calls. `work status` reports accepted jobs and processed-token efficiency; the
ratio is undefined for zero-token runs.

For runtime updates, use the existing runbook's graceful pause, supervisor stop
and scheduled restart sequence. A submitted order does not hot-reload an already
running Python process.

## Persistent Body, typed history and held controls (P02)

**Revision and history.** Every work-order mutation is a typed, fenced commit (`Store.commit_in_txn`): it checks
`{owner, generation, requirement_revision}`, writes the record and appends an event envelope with before/after state
references to the existing `events` table. `event_cursor` is the typed-history position; `cursor` stays the step index.
`hive --store S work projection JOB` rebuilds the record from history alone (read-only) and reports gaps where an
untracked writer (legacy records, composition-internal writes) changed it between typed events. A migration baseline
does not prove historical crash consistency.

**Operation and invocation.** Each step has a stable `operation_id` (`JOB/rREV/step-N`). Each actual call is a new
attempt with its own `invocation_id`, `input_digest`, `request_ref` and `outbox_state`
(PREPARED → DISPATCHED → RECONCILED | UNKNOWN). Usage-ledger rows carry both identities.

**Persistent Body.** Operator-registered adapters that are not `repeat_safe` (or that set `persistent_body: true`) run as
a Body: the attempt and its committed Body invocation (`body/inv/ID`) are written in ONE transaction, then the
supervisor process launches `python -m hive.body_jobs run STORE ID` with an ordinary Popen, outside the Mind's
kill-on-close guard (no breakaway flag, no guard disabled). The runner registers itself first (a launch that never
registers is fenced out as ABANDONED and cannot start later), takes over the job's disk reservation with
`disk_admission.transfer_owner`, owns its own kill-on-close guard, deadline, 64 KiB response bound and logs, and records
runner/adapter/native PID + start token. The Mind only attaches: a replaced Mind's successor claims a new generation and
re-attaches to the same invocation. Under the scheduled task the runner remains inside the Task Scheduler job
(normal task completion leaves it running; *ending* the task kills it, and it then reconciles as uncertain/readback).

`hive --store S work body JOB` shows handles and liveness (`alive | dead | unknown`). Dead requires positive evidence:
the PID is gone or its start token differs (PID reuse). Access denied/unreadable token is `unknown`, never dead.

**Lost acknowledgement.** If the runner disappears without writing EXITED, the Mind reconciles from native readback
only: all identities positively dead, a JSON result on the retained stdout, the declared artifact present, the engine
marker `COMPLETED` and exactly one `native-start` for execute. Proven: RECONCILED, and the disk hold is released with that
evidence. Otherwise UNKNOWN: charged, job BLOCKED, and no new native start is possible for that operation until an
operator reconciles. `work body-fault --operation OP --label TEXT` is a LABELLED acceptance-only fault confined to one
exact operation that suppresses the acknowledgement after the effect.

**Controls.** `work pause JOB [--reason]` records an addressed intent and a held pause (`desired_state: PAUSED`). It is
acknowledged at a committed step boundary (a running Body finishes its current step first), survives restart and is
never auto-selected. Only `work resume JOB --intent ID` naming that pause releases it; a mismatch or an older
revision/invocation is stored as STALE evidence and not applied. `work run --job JOB --max-steps N` checkpoints and the global `work pause` keep
`desired_state: RUNNING` and resume normally (e2e checkpoint workflows are unchanged). `work cancel JOB` requests the
current Body invocation to stop; request, acknowledgement, exit observed and resource release are separate fields, and an
interrupted native write keeps its disk hold UNCERTAIN. `work amend JOB --note --by` appends an immutable amendment and
advances `requirement_revision`; an execution fenced to the old revision yields and its late result is evidence only.
`work submit --binding FILE` stores campaign requirement/checker identities as additive metadata; the order, registry
and input manifest — and therefore the job id — are unchanged.

## Exercised P02 canonical recovery runbook

Canonical cases are recorded in `build/engine-20261204/cohesive/p02-acceptance-summary.json`. Use Python311 with explicit cwd `C:/hive-work/cmp`, `PYTHONPATH=C:/hive-work/cmp/src`, `PYTHONDONTWRITEBYTECODE=1`. The admitted helper `p02-test-acceptance-helper.py` used:

```
submit-mom
mind-replace --job wo-0ab27e440c0e0a7d --kill --restart --resume-queue --pause-after-reattach
verify --job wo-0ab27e440c0e0a7d --case A
reopen --job wo-0ab27e440c0e0a7d
submit-probe
fault --job wo-50796f748763f471
hold --job wo-50796f748763f471
restart
verify-held --job wo-50796f748763f471
resume-held --job wo-50796f748763f471
verify --job wo-50796f748763f471 --case B
reopen --job wo-50796f748763f471
```

These are receipts of completed labelled cases; do not blindly repeat fault controls on accepted jobs. The Mind replacement helper first pins the live canonical PID/start token and confirms a healthy runner/native identity, terminates only that Mind, then starts the same registered task. **Do not use Task Scheduler End/Stop or a tree kill while a Body runs**: that terminates the Body too. Ordinary restart uses cooperative stop and positively observes old-owner exit. Cancellation request, acknowledgement, native exit and resource release are separate facts. Unknown holds require proof of actual writer completion, never a dead Mind alone. Fresh observer reopen and actual image review are separate acceptance steps; append exact output hashes rather than editing earlier observer facts.

## Exercised P03 harness routes and operator recovery

P03 acceptance and exact receipts are in `build/engine-20261204/cohesive/p03-acceptance-summary.json` and `p03-route-coverage.json`. Use explicit cwd `C:/hive-work/cmp`, Python311, `PYTHONPATH=C:/hive-work/cmp/src`, and `PYTHONDONTWRITEBYTECODE=1`. Prefix these commands with `python -m hive --store C:/hive-work/demo/c5d`:

```
work harness-pending
work harness-status INVOCATION
work harness-supply INVOCATION --receipts HOST_RECEIPTS.json
work harness-reconcile RESERVATION --authority OPERATOR --evidence COMPLETION_PROOF
work disk-release RESERVATION --authority OPERATOR --evidence WRITER_EXIT_PROOF
work harness-supersede INVOCATION --authority OPERATOR --evidence OBSERVATION --native-proof NATIVE_PROOF.json
work reconcile JOB --step propose#N --redo --authority OPERATOR --evidence OBSERVATION --native-proof NATIVE_PROOF.json
```

Pending/status are read-only. For T3 routes, the authenticated parent owns delegate/read/control, records the actual provider/model and native task/thread/run/cursor receipts, then supplies them. HIVE does not create a second T3 session owner or daemon. Late callbacks remain evidence; an on-time durable result can be recovered after its deadline. Unknown usage stays unknown. Local gateway usage is authoritative; native output plus reasoning is a comparison, never added again.

Before supersede/redo, positively observe native execution and result writers stopped and resolve each matching model/disk hold through its own evidence path. A stop request, dead Mind, absent directory, parked source job, or empty hold list is insufficient. `--native-proof` takes a JSON object (or list for several invocations), schema `hive-harness-native-proof-v1`: exact invocation/task/operation/route/native request digest; native terminal state (`completed`, `interrupted`, `cancelled`), `active_run_id: null`, task/session/thread identity, last cursor or terminal receipt ref; observer and Unix time. T3 requires the provider, echoed request digest and every known task/thread identity. Local proof additionally binds the invocation directory, `writers.exited: true`, writer-exit evidence, and retained native session if present. The refusal prints the exact template. Proof is persisted and hashed; validation checks structure and binding, while the operator owns the truth of the observation. These commands stop nothing and do not implicitly release holds. `--accept` without a candidate records a diagnostic; it cannot bypass ordinary apply/check.

Local OpenCode read/edit/check passed on the pinned isolated historical input. Session `-s` resume remains unqualified. Candidate checks execute with user OS access; the post-run tree diff constrains delivered workspace changes and is not an OS sandbox. LM Studio logical resident identity and complete load configuration are captured; physical bundle-to-GGUF mapping is explicitly unverified. Preserve all native ledgers, session stores, failed candidates, forward/rollback patches and held evaluator boundaries.

For source reload, use the existing cooperative `p02-test-acceptance-helper.py restart` only after a fresh owner/start-token observation, global pause, and no healthy Body. It observes old-owner exit before starting the same registered task. Keep the boundary pause in place; never substitute a Task Scheduler End or tree kill for designated Mind replacement.
