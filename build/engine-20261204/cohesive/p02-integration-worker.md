# P02 integration worker report: persistent Body and recovery

Requirement `hive-cohesive-20261204-r1`. Worker: claudeAgent / `claude-opus-5-5`, no child agents. Source:
`C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`, dirty (uncommitted; parent accepts and commits).
Aggregate digest of my files: `af4e1562977f4310bf68401d15e5bf328b2baad11a9104583bdd7222b62dbe89`. Per-file hashes are in
[p02-test-source-digest.json](p02-test-source-digest.json).
**Status: implemented and fixture-tested. Canonical acceptance has NOT been run** (it is coordinator-owned).

## Changed files (my ownership)

| File | Change |
|---|---|
| `src/hive/body_jobs.py` (new) | Body `prepare_in_txn` / `launch` / `submit` / `observe` / `cancel` / `reconcile` / `wait` / `run_committed`; runner `python -m hive.body_jobs run STORE INV`; `identity_state` (alive/dead/unknown); native readback; labelled `set_fault` |
| `src/hive/storage.py` | `commit_record` / `commit_in_txn` (fenced, typed envelope in the existing `events` table, `event_cursor`, duplicate `event_id` acknowledged without re-mutation), `record_evidence`, `events_after`, `project_job` (gaps reported), `Fenced`, `check_fence` |
| `src/hive/work_orders.py` | Typed fenced `_mut` (same 4-arg shape); claim generation; `requirement_revision` / `amendments` / `desired_state` / `controls` / `binding_ref`; per-step `operation_id`, per-attempt `invocation_id` / `input_digest` / `request_ref` / `outbox_state`; Body dispatch + re-attach; held pause/cancel at boundaries; stale-writer evidence + lease yield; `control` / `amend` / `body` / `projection`; finally never releases a Body-owned hold |
| `src/hive/engine_tools.py` | Writes `.engine-control/<mode>-native.json` (Blender PID + start token); `native_token` added to the event |
| `src/hive/source_workflow.py` | Fenced typed `_mut` (3-arg shape, `_ev`) incl. heartbeat; `_claim` returns generation/revision; `Fenced` → stale evidence; per-step `operation_id` + append-only `invocations` (`started_unix`); held pause not auto-selected + `control`; P03 seam (`_harness_request`, `_harness_receipt` atomic book-once, `H.propose` / `H.recover`); `_recover_reply` bound to invocation start + seed + messages |
| `src/hive/disk_admission.py` | `transfer_owner(...)` (validates the committed RUNNING Body invocation naming the rid and the positively observed runner); `held_by_me` |
| `src/hive/resource_leases.py` | `reserve_harness`, `settle_harness(completion_observed=)`, `reconcile_harness`, `_physical_hold`; `coding_harness` in LOCAL; `settle(unknown)` on a harness lease keeps the hold; `validate_ticket` binds `invocation_id` |
| `src/hive/cli.py` | `work submit --binding`; `work pause/resume [job] [--intent]`; `work cancel`, `amend`, `body`, `projection`, `body-fault` |
| `tests/test_body_jobs.py` (new) | 21 focused tests |
| `docs/WORK_ORDER_RUNBOOK.md`, `docs/ENGINE_RUNBOOK.md` | P02 sections |
| `cohesive/p02-test-wrapper.py`, `cohesive/p02-test-acceptance-helper.py` | Disk-admitted test wrapper; coordinator acceptance helper |

`supervisor.py` and `bounded.py` were not edited. The supervisor path already calls `work_orders.run_job`, which launches the
runner; `bounded.py` belongs to the coordinator.

## Accepted-contract mapping (no semantic boundary changed)

- **Intent/outbox before launch.** The attempt (`outbox_state` PREPARED) and the `body/inv/ID` record commit in one job
  transaction. Launch happens only after that commit.
- **Abandoned launch.** The runner must register (CAS) before it starts anything native. If a launched runner never
  registers, it is fenced out as ABANDONED and a late runner refuses. That is the only case where a fresh invocation of
  the same operation is allowed.
- **Unknown effects.** An UNKNOWN or unknown-outcome invocation refuses `prepare_in_txn`, so no native start can follow it.
- **Process ownership.** The runner owns its own kill-on-close guard over adapter → Blender. It is launched with a plain
  Popen from the supervisor process, not inside `W._command`'s guard. There is no breakaway flag and no guard is disabled.
- **Recorded identities.** Launch, runner, adapter and native, each as PID plus start token.
- **Dead vs unknown.** Dead needs positive evidence: the PID is gone, or the start token differs (PID reuse). Access
  denied is unknown, and reconcile stays attached rather than reading back.
- **Separate stop facts.** Cancel request, acknowledgement, exit observed and resource release are recorded separately.
  An interrupted write keeps its disk hold UNCERTAIN, so `resource_released_at` stays null.
- **Disk handoff.**
  - The runner takes the job's hold through `transfer_owner`.
  - The Mind's finally releases only holds it still owns.
  - After the Body finishes, the Mind admits disk again for the observer and later steps.
  - A readback-proven RECONCILED invocation releases the hold with that evidence (`confirm_released`); UNKNOWN keeps it.
- **Controls and amendments.**
  - Held pause sets `desired_state` PAUSED. It is acknowledged at a step boundary, is never auto-selected, and only the
    matching `--intent` releases it.
  - Finite `--max-steps` checkpoints and the global pause keep `desired_state` RUNNING, so the e2e checkpoint flow is
    unchanged.
  - Stale or mismatched controls are stored as evidence and not applied.
  - An amendment advances `requirement_revision`. The old-revision executor yields its lease, the new owner re-attaches,
    and the attempt keeps its producing revision.
- **Projection.** Rebuilt from typed after-state references only. Composition-internal writes (`compositions._mut`,
  not my file) appear as reported gaps between typed events, never hidden.

**Topology probe** (throwaway task `HIVE-p02-jobprobe-temp`, deleted afterwards). A child process survived normal
scheduled-task completion. So killing only the supervisor python leaves the runner and Blender alive, and
`Start-ScheduledTask` starts a fresh instance (`IgnoreNew` does not block it). Ending the task with End/Stop terminates
its job, Body included. That is a service stop, and the Body then reconciles as readback or UNKNOWN.

## Commands and results

All runs went through `p02-test-wrapper.py`: a 128 MiB P01 hold on the canonical accounting store, owned by the wrapper
and released after pytest exited; isolated fixture Stores (`HIVE_RESOURCE_FIXTURE=1`); short basetemp under
`%TEMP%/hp02` because the scratchpad path exceeded Windows MAX_PATH. The command for each run is in its
`p02-test-<label>.json` file; logs and junit are alongside.

- `body5`: `tests/test_body_jobs.py` plus `test_source_provenance` and `test_source_workflow`: **48 passed** (final bytes,
  includes book-once accounting).
- `final`: 31 affected test files: **361 passed, 1 failed, 1 skipped**. This ran before the last `_harness_receipt`
  book-once edit, whose paths `body5` re-covers.
- The single failure, `test_runtime_gates.py::test_uncertain_send_is_never_dispatched_again_until_reconciled`, fails
  identically on the untouched `git archive HEAD` source (`p02-test-headgate`). It pre-dates my changes and was not
  investigated further.
- `rl1`: resource/profile/runtime CLI/gateway: 61 passed. `harness1`: 3 harness envelope tests passed.
- Evidence covered:
  - stale generation and stale revision;
  - crash inside the transaction (no record or event change);
  - duplicate event delivery;
  - projection rebuild and gap reporting;
  - Body end-to-end with handles and disk ownership history;
  - Mind replacement (subprocess killed, same runner and native, new generation re-attaches, one start);
  - lost acknowledgement reconciled by readback (one start), and an unprovable one that stays UNKNOWN and never
    relaunches;
  - duplicate runner and ABANDONED launch fence;
  - PID reuse and access denied;
  - held pause across a fresh process plus matching resume;
  - checkpoint pause not held;
  - cancel facts;
  - source fence, held pause and invocation-bound recovery;
  - harness echo, unknown usage and book-once on recovery;
  - existing `_command` guard and cleanup suites unchanged and passing.
- **One error of mine, recorded.** The first wrapper version measured basetemp with the bounded walk after pytest had
  exited, and that walk raised. Hold `dk-44638b3d9253` was therefore left UNCERTAIN. I released it with
  `work disk-release` evidence (the child had exited) and fixed the wrapper. All 16 `cohesive-p02-tests-*` holds are now
  RELEASED and there are no active holds.
- Disk: C: 1.23 GB, D: 1.30 GB free at the end. My temp folders (183 MB) have been deleted.

## Interfaces handed to P03/parent (accepted names)

- `RL.reserve_harness(store_root, operation_key, input_tokens, output_tokens, timeout_s, *, model_id, context_length, invocation_id, fixture=None, now=None)`.
- `RL.settle_harness(store_root, rid, input_tokens, output_tokens, active_seconds, *, completion_observed, outcome)`:
  - True: slot released; missing usage becomes `finished_without_usage` at the full charge.
  - False: UNKNOWN, full charge, physical hold kept.
- `RL.reconcile_harness(store_root, rid, *, evidence, input_tokens=None, output_tokens=None, active_seconds=None)`.
  Fixture stores inject `RL._harness_snapshot`.
- Source seam:
  - `H.propose(s, request)` receives `invocation_id` (minted by `_step`), `source_request_digest` and
    `harness_request_digest`, and must echo `invocation_id` and `source_request_digest`.
  - `H.recover(s, {operation_id, invocation_id, source_request_digest, harness_request_digest})` returns a raw result
    or None. A result goes through `_harness_receipt` under the current fence: one atomic commit books usage once per
    invocation (`invocations[-1].usage_booked`) and never fabricates zeros. None means NEEDS_RECONCILIATION.
- **Note:** `contract_problems` still caps `limits` at 4096/2048 for every source contract. A larger harness packet needs
  the parent bridge to define how harness limits are declared.

## Remaining acceptance gaps (coordinator)

1. **Restart the paused supervisor** (pid 35824) so it loads the P02 modules. The running instance has the old code in
   memory.
2. **Case A.** `helper submit-mom`, resume, then `helper mind-replace --job J --kill --restart`, then
   `helper verify --job J --case A`, then `helper reopen`. Then the actual image review.
3. **Case B + C.** Pause the supervisor, then `helper submit-probe`, `helper fault --job P`, `hive work pause P`.
   Restart the supervisor, run `helper verify-held --job P`, then `hive work resume P --intent ID`. Finish with
   `helper verify --job P --case B`.
4. **Not covered by this unit:**
   - `compositions.py` writes the job record without typed events (reported as gaps);
   - a Mind killed during the observer step leaves the engine observe locks behind (pre-existing lock policy);
   - the `m2_model` call log carries no invocation id (binding uses start time plus seed);
   - real 32768-token single-request capacity under `parallel` 4 is unmeasured;
   - real native Blender runs only in canonical acceptance;
   - no real inference was run.
