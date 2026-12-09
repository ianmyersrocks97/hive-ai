# Campaign policy worker

Target verified: `C:/hive-work/cmp`, branch `build/prototype`, HEAD
`e6c19f1a42b60c3a7423d91f0c09c69f838139cf`. Runtime accounting remains the
existing `C:/hive-work/demo/c5d`; this worker did not open or modify that store.
Existing untracked files were preserved. No inference, service changes, model
switches, counter resets, lock deletion, publication or nested workers.

## Implementation

Owned source: `src/hive/resource_leases.py`. Added explicit persisted local
campaign authorization to the existing amendment and canonical accounting path.
An active authorization bypasses historical aggregate tokens, active seconds,
operating/validation window expiry and background token share. The four-hour
planning target is advisory and never becomes an expiration. Historical
ceilings, calibration, validation grants, closures, usage and leases remain
unchanged. Every new reservation still settles measured usage and names its
authorization ID. Authorization/closure append history; reusing an authorization
ID never renews or changes its terms.

Preserved: finite complete-packet/reply caps, operation timeouts, one live heavy
lease, desktop admission, paid category prohibition, fixture isolation,
operation-key idempotence and conservative UNKNOWN accounting. Authorization
and closure refuse outstanding reserved/unknown usage. Malformed campaign
records fail closed. Old finite behavior remains unchanged without opt-in.

API:

```python
RL.authorize_campaign(store, authorization_id, authority, planning_target_s=14400)
RL.campaign_authorization(store_root=None, fixture=None)  # active record or None
RL.close_campaign_authorization(store, authorization_id, reason)
```

All accept `fixture` and mutation methods accept deterministic `now` for tests.
The read API does not reconcile leases or create an allowance. Fixture mode
requires a caller store and remains incapable of authorizing live inference.
`status` reports `campaign_authorization` and `aggregate_limits_enforced`; its
existing remaining/ceiling fields intentionally retain historical finite values.

## Integration handed to parent

Parent-integrated CLI, verified against a temporary canonical store:
`work authorize-campaign --authorization-id ID --authority TEXT
--planning-target-s 14400`, and `work close-campaign --authorization-id ID
--reason TEXT`. No automatic enablement from configuration edits. Main owns
activation in the real canonical store.

Parent-integrated `compositions._call` exempts default aggregate tokens/calls
only with active authority; explicit contract limits, context and bounded repairs
remain. `m2_model.reserve_attempt` exempts real local campaign calls only and
preserves the hash-chained append, every reservation/outcome and hosted caps.
Its Model aggregate call/token exemption also excludes hosted and fixture calls.

`decision_gateway`/`ContextPolicy` have finite per-model context and actual USD
gates, not a cumulative 24,000-token blocker. They need no blanket relaxation.
The old 90-minute campaign and eight-dispatch prose appears in
`configs/campaign_limits.json` extension records; preserve historical records.

## Evidence and limitations

Command (offline, isolated temporary stores):

```powershell
$env:PYTHONPATH='C:/hive-work/cmp/src'
python -m pytest -q tests/test_campaign_authorization.py tests/test_resource_leases.py
```

Initial result: **29 passed in 9.15s**. Tests exercise closed windows and exhausted
ceilings, >24,000 combined tokens, >eight local reservations, >900 active seconds,
continuation past the advisory planning target, canonical anchoring, preserved
history, idempotent closure/restart reads, malformed records and retained safety
gates. `git diff --check` passed.

Added `tests/test_campaign_gateway.py` independently exercises the parent's
gateway/composition/CLI integration without any endpoint: real-temp-canonical
authorization, attempt hash-chain and historical byte-prefix retention,
corruption refusal, hosted/fixture isolation, twelve composition decisions using
61,440 combined tokens, explicit smaller limits, packet caps and STOP. The CLI
round trip leaves historical usage unchanged. Resource/campaign/composition set:
**55 passed in 20.28s**.

Two preexisting hosted tests initially failed because `ready` used November 28
with five day caps while the clock reached day six. With parent approval, changed
only `tests/test_runtime_profile.py::ready` to anchor its temporary t0 to the
current clock; explicit fixed-date cap tests retain their own unchanged limits.
Runtime-profile plus new gateway set: **25 passed in 5.74s**.

UNKNOWN lease behavior audit: `_live_leases` includes only unexpired live-owner
RESERVED records. Expired/dead-owner UNKNOWN records stay charged; settling
`outcome=unknown` stores SETTLED with full conservative charge. Same operation
keys always return reused and must not redispatch; different operations remain
eligible, matching existing P09 behavior. Parent explicitly directed preserving
these semantics. Added a separate central check of `model-lifecycle/unknown`
inside `RL.reserve` after returning any existing operation reservation. Any truthy
latch blocks new operations without changing usage. It survives process/lease
expiry and unrelated inference settlement. `RL.status` exposes `lifecycle_unknown`
and an instruction to reconcile against verified idle inventory. Only the
lifecycle owner writes and clears the latch; resource policy never clears it.
Tests cover string/dict latch forms, expired leases, operation reuse, unchanged
counters and resumed admission after explicit lifecycle reconciliation.

Final combined check:
`python -m pytest -q tests/test_campaign_authorization.py tests/test_resource_leases.py
tests/test_campaign_gateway.py tests/test_runtime_profile.py tests/test_compositions.py`
→ **72 passed in 23.26s**. `git diff --check` passed.
Additional lifecycle/dispatch integration:
`python -m pytest -q tests/test_model_lifecycle.py tests/test_model_dispatch.py`
→ **15 passed in 7.97s**.

This worker verifies only resource policy and accounting offline. It does not
claim live-model execution, full work-order integration, emergency-stop end-to-end
coverage, production CLI activation, or learning gains. Those checks remain with
the main run and the other owned integration files.

## Governed resident inference trial handoff

Added `enable_resident_trial(store_root, trial_id, models, seconds, authority,
sdk_root=None)` and `disable_resident_trial(store_root, trial_id, reason)` in
`resource_leases.py`. Enable requires the canonical store, active local campaign
authority, exactly two registered local models, exact idle loaded inventory,
captured effective configuration, fresh physical reserves, no live work, and no
uncertain lifecycle/inference. The trial has an explicit expiry and immutable
grant terms; reusing its ID does not renew it. No trial was enabled by this worker.

`source_call(..., backend=<named model>, resident_trial_id=<grant id>)` reserves
one accounted request under this grant. Default/global GPU concurrency remains
one. Trial inference permits two total outstanding requests, one per named model;
lifecycle, training, maintenance, fixtures, and unrelated inference remain
exclusive. Each reservation rechecks exact loaded identity/configuration and
fresh RAM/GPU/disk measurements inside the accounting transaction. Pending
requests are included in physical request buffers. Effective context includes
the complete response schema/input and output allowance. Tickets bind model,
context, configuration hash and timeout, and recheck that the full operation
timeout fits before expiry immediately before dispatch.

Resident identity binds the CLI-reported GGUF path and exact byte size to the
registered absolute weight file beneath LM Studio's explicitly configured
`downloadsFolder`. Missing, traversing, ambiguous, different or outside-root paths
fail closed. The normal gateway still verifies the pinned file hash. This proves
configured path/configuration/size identity; it does not attest GPU-resident
bytes. No directory root is inferred from a convenient suffix.

UNKNOWN, dead-owner/expired RESERVED, and settled-unknown trial requests block
new heavy work even after grant expiry/disablement. A transport failure after
dispatch is settled conservatively as unknown. This version does not provide a
new uncertain-inference reconciliation API; remote completion requires explicit
verified reconciliation rather than expiry or a blind clear.

Offline validation, temporary stores only:

```powershell
$env:PYTHONPATH='C:/hive-work/cmp/src'
python -m pytest -q tests/test_resident_trial.py tests/test_resource_leases.py tests/test_campaign_authorization.py tests/test_campaign_gateway.py tests/test_lmstudio_stats.py tests/test_model_lifecycle.py tests/test_campaign_integration_review.py tests/test_weights_cache.py
```

Result: **111 passed in 33.10s**. The 23 resident trial cases include competing
threads, actual simultaneous loopback fixture HTTP requests with two separately
accounted leases, exact-path/configuration attacks, memory/context boundaries,
expiry/disablement, forged tickets, and ambiguous transport outcomes. No native
model calls, live model changes, canonical-store writes, commits or publication
were performed by this worker. Independent review remains a separate check.

## Frozen regression diagnosis and cooperative maintenance yield

Read-only diagnosis against `C:/hive-verify-7ec6064`, with frozen `src` on
PYTHONPATH, bytecode disabled and pytest cache disabled: all 16 cases in
`tests/test_g2_carry_best.py` passed in **548.67s**. Full output is preserved in
`autonomous/full-suite-failure-repro.log`. Independent collection produced
exactly 2,506 cases; positions 766/767 are the suspected retry-chain and resume
cases, and both passed focused. The collection is preserved in
`autonomous/frozen-repro-collection.log`. No test/source change was made to hide
the two full-suite failure markers. Order or load interaction remains only a
hypothesis pending the authoritative full-suite traceback; the running full
suite was not stopped or modified.

For the separately reported slow supervisor stop, `_queue_waiting` now treats
pause, stop and the global STOP file as requests to yield maintenance. It leaves
stop consumption to the next supervisor step. The boundary after composition
also checks this callback when composition returned no report, so no subsequent
maintenance unit starts after a pending hold. Job claim/lease transitions are
unchanged. An already-running bounded unit completes normally; this is
cooperative yielding, not preemption or cancellation of uncertain work.

Validation on the main checkout:

```powershell
$env:PYTHONPATH='C:/hive-work/cmp/src'
python -m pytest -q tests/test_supervisor_control_yield.py tests/test_supervisor.py tests/test_maintenance.py tests/test_composition_maintenance.py tests/test_learning_maintenance.py
```

Result: **89 passed in 34.05s**. Nine new cases exercise all three controls,
requests arriving during a unit, normal completion of that unit, refusal to
start the next unit, still-due maintenance, stop consumption only by the loop,
and preservation of queued claims. No live supervisor was started or stopped by
this worker; real P16 acceptance remains with the parent.

The parent subsequently captured actual incoming-work yield in
`autonomous/idle-yield-20261204/idle-yield.json`. Follow-up inspection confirmed
that a YIELDED cycle reuses its cadence ordinal and previously overwrote the
earlier snapshot. The minimal fix archives the previous slot record to
`supervisor/maintenance/<n>/history` inside the same owner-fenced transaction
before replacement. This preserves cadence/counters and includes interrupted
MAINTENANCE snapshots. Focused history/controls plus supervisor and composition
maintenance regression: **48 passed in 20.90s**. History is an append-only array;
its growth is intentionally retained rather than silently pruned.

Read-only review of `maintenance.run_cycle` confirms the remaining response
limit: acquisition does not receive the supervisor callback once its existing
unit has begun. After it returns, deterministic ranking, cleanup and status may
still run before the loop consumes stop. Promotion leftovers and filesystem
scans also lack internal preemption. This change prevents subsequent work at
existing callback boundaries; it does not promise immediate cancellation of an
already-running unit. No further maintenance changes were made without a
reproduction.

Prepared (not submitted) `autonomous/maintenance-history-gpt.contract.json` for
the exact faulty base `ce512f7b753b9b71bde61d92e40cc2f56b198d8b`, with GPT
explicitly selected, stats enabled, 4096/2048 limits and two repairs. Contract
validation returned no problems; initial/representative repair packets estimate
1,950/2,021 input tokens. The external executable checker enforces the semantic
source boundary and independently checks exact durable snapshots, reopened
Store reads, original cadence, displaced-owner fencing and atomic rollback on
an injected replacement-write failure. It accepts alternate history layouts
beneath the documented maintenance namespace rather than matching an append
implementation. Baseline exact target module fails both retention cases;
current passes all three cases. `autonomous/maintenance-history-baseline-evidence.json`
records commands, hashes, results and the honest historical-target/current-fixture
dependency scope. No job submission or model call was made.

## Reject syntax-breaking source edits before writes

Committed only `src/hive/source_workflow.py` and
`tests/test_source_python_guard.py` as `1256606`, at the parent's explicit
request. The complete edit batch is rendered in memory, then changed `.py`
files are compiled without execution if their prior bytes compiled. A bad final
file returns an actionable file/line/column EDIT_REJECTED diagnostic before the
apply plan or any write. All files are validated before applying any of them.
Multiple edits may pass through invalid intermediate text when their final
combined text is valid. Previously invalid Python is still editable for repair;
prior valid behavioral progress is kept after a rejected proposal. The prompt
now explicitly asks for exact source text and preserved leading indentation.

Validation: source workflow, source delivery and initial guard set **20 passed
in 15.75s**; final guard set with an additional cumulative-progress case **10
passed in 0.52s**, for 21 unique cases across those checks. The tradeoff is a
current-interpreter Python syntax check, not behavior/type/cross-file validation;
non-Python files keep their existing checks. No model or service action was
performed by this worker. The parent owns the controlled live restart/retest.

## Completed frozen suite and test-fixture repairs

Frozen `7ec6064` full suite completed with **28 failed, 2,454 passed, 24 skipped,
2 warnings in 3,889.40s**. The original complete UTF-16 log remains unchanged at
`autonomous/full-suite-7ec6064.log`; `full-suite-summary.json` and
`full-suite-failure-causes.json` contain aggregate counts and all 28 exact failed
IDs with observed causes. Twenty-three failures were `campaign day 6 attempt cap
reached` before loopback-hosted assertions because the generic test fixture had
a November 28 start and only five day caps. One exact backend-list assertion was
stale after the two registered local additions. The other four failures concern
temporary G2 files/git, missing M2 final data and an immediately reused dead PID;
the parent assigned those to the independent reviewer. Their original traces
are preserved rather than recast as passes.

Committed only the two owned test files as `2bfebc9`: generic campaigns start at
current UTC, while deliberate expiry tests retain pinned limits; the exact
backend expectation includes the two registered local models. No production
campaign or paid-dispatch checks changed. Focused hosted regression and complete
runtime-profile suite: **81 passed, 1 intentional live-provider skip in 47.52s**.
The parent owns any final combined regression and live acceptance. No additional
full-suite run was started by this worker.

## Resident UTF-8 portability supplement

Committed `46d0bcd`: both resident `lms ps` and SDK capture subprocess reads now
decode explicitly as UTF-8. The regression sends non-escaped UTF-8 JSON through
a simulated cp1252 default and checks Unicode GGUF identity paths and SDK config
text roundtrip unchanged. All native calls are mocked and capture-only. Resident
trial/resource-lease/lifecycle tests: **60 passed in 16.66s**; final Unicode case
after tightening its silent-mojibake fixture: **1 passed in 0.40s**. Only the two
decode arguments and the regression were committed. This supplements, and does
not modify, the parent's independently running frozen `55cf917` full suite. No
model, GPU, canonical-store or service action was performed.

## Durable work-order claim telemetry

Committed `5ce05bb`, only `src/hive/work_orders.py` and the new focused tests.
The winning claim appends a RUNNING history row inside its existing transaction,
with UTC `at`, prior-state reason and copied lease owner/PID/start token/epoch.
Completion can clear the live lease without losing claim evidence. Resume and
dead-owner recovery each append their actual new claim; losing races, live-owner
calls, pause/STOP holds and terminal no-ops append none. No historical records
were backfilled or rewritten. Existing history UTC times retain second
resolution; copied `lease.at` retains the precise claim epoch, while old queue
latency remains unavailable.

Validation: new claim-history tests plus work orders, campaign recovery,
compositions, composition maintenance and citations: **42 passed in 24.17s**.
Tests exercise separate-connection visibility before execution, durable terminal
history, checkpoint/recovery claims, losing live/terminal races and rollback of
an injected failed claim commit. No service, GPU or canonical-store actions were
performed by this worker; the parent owns the controlled restart.
