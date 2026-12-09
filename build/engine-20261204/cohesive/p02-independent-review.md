# P02 review: persistent Body, controls, disk and harness holds

P02 is not ready to accept. Three defects are proven and four more are plausible, with minimal fixes below.

**Method.** Review only; no source edits and no Store writes. The reproductions are in-memory (`:memory:` SQLite, no files, no processes) and live in the scratchpad: `?/scratchpad/repro_p02_review.py` and `repro2.py`. I did not start any native Blender run, supervisor control, model call or server.

**Environment.** cwd `C:/hive-work/cmp`, `git rev-parse --show-toplevel` printed `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f?`. The Get-Location table printed after the git output; the earlier `git status` call exited 255.

**Model.** I am Claude Sonnet 5.5, per this session's system prompt. I have no evidence of the effective reasoning effort.

## Source drift

- At the end of the review, `work_orders.py` hashes to `b569c68e7c11aa23`. It no longer matches the worker's digest, because of your ContextVar change.
- `compositions.py` is `11e48a91fe95b68d` and `source_workflow.py` is `f1989258ea050382`.
- The acceptance helper is `d964cd2dc77300e8`, not the digest's `ffef20d5?`. It changed during or before my read, and I only read it once.
- These match the digest at the 16-character prefix and did not change: `body_jobs.py` (`2489477f77c245c0`), `engine_tools.py` (`212337a99d9e3e83`), `disk_admission.py` (`5b9467ac68a46502`), `resource_leases.py` (`4217da13b29969ed`), `storage.py` (`49c80880cd6ab69c`).
- I did not review your `_EXEC_FENCE` change beyond reading its call sites.

## Release and late-control findings, first

### 1. HIGH, proven: a late cancel overwrites a VERIFIED order

- `work_orders.control()` (~L812) sets state to BLOCKED on cancel whenever `r["state"] != "RUNNING"`, and nothing guards terminal states.
- Repro R1: a VERIFIED order after `control(cancel)` becomes `BLOCKED / CANCELLED`. `retry` can then re-queue and re-run an accepted order.
- Pause on a VERIFIED order sets `desired_state=PAUSED` and a held pause (R1b). That is harmless but wrong.
- Fix: in `control`'s mutate, refuse or record stale evidence when `state` is VERIFIED. Also leave BLOCKED alone unless the order is genuinely cancelled.

### 2. HIGH, proven: a launch that never registers stays PREPARED forever

- The window is the Mind dying after the `begin` commit and before `B.launch` records `launch`. A failed Popen leaves the same state.
- In `body_jobs.reconcile` (L240-249), `identity_state(None)` returns `"unknown"`, so the `launch_state in ("alive","unknown")` return fires every time and `_abandon` is never reached.
- Repro R2: submitter dead, one hour old, `launch` unset, so it stays PREPARED. R2b: the same record with a dead launch identity recorded becomes ABANDONED.
- Consequences:
  - `prepare_in_txn` refuses every later invocation of that operation (R2c).
  - `wait` ends in "cancel requested but the runner did not confirm exit".
  - The order BLOCKs permanently.
  - The dead Mind's disk hold is UNCERTAIN until an operator releases it.
- Safety is not at stake: the register compare-and-set (CAS) already fences a late runner.
- Fix: abandon when `rec["launch"] is None` and either the submitter is not alive or the launch grace has elapsed. Only treat `launch_state` as protective when a launch identity exists.
- Related, even once ABANDONED works:
  - After a Mind replacement, the next loop's `admit_disk` hits `DiskRefused` for the UNCERTAIN hold left by the dead Mind.
  - The order BLOCKs again until `disk-release`.
  - The ABANDONED path should `confirm_released` the hold with evidence, since the CAS proves nothing started. This is inference from `DA.reserve` L197-198.

### 3. MEDIUM-HIGH, code-proven with timing inferred: the Mind can re-admit disk before the runner has released

- After `body.exited`, the runner runs `DA.release`. That first measures growth over the output directories, which can take a while.
- Meanwhile `reconcile` returns EXITED at once and `wait` hands back control. The Mind then runs `held_by_me`, finds the hold still owned by the live runner, and calls `admit_disk`.
- `DA.reserve` L199-200 refuses because the operation already holds a live reservation owned by another PID, and `_park(BLOCKED, "disk admission: ?")` follows.
- `C.terminal` also records a BLOCKED episode in the composition family memory.
- The order self-heals via `wake_ready` once the runner releases, but it is a spurious BLOCK and a polluted episode.
- Fix: in `B.wait` and `reconcile`, when the record is EXITED with `disk_owner == "body"` and neither `disk_released` nor `disk_held` is set and the runner is not dead, keep polling for a bounded time.

### 4. MEDIUM, proven: a control's staleness check is outside the transaction

- `control()` reads `inspect()`, tests for staleness, then commits with `fence=None`. The mutate function never rechecks.
- Repro: with pauseA held, a control call that read that state commits after another operator has resumed and set pauseB. The old `resume(pauseA)` returns `desired_state=RUNNING, held_pause=None`, so the newer hold is dropped.
- Cancel and pause have the same gap against `amend`, which can move the revision between the read and the commit.
- A cancel also dereferences `cur_inv` with an unguarded `next()` after commit, which can raise StopIteration.
- Fix: recompute staleness inside `f(r)` and raise there, which rolls back. Give the `next()` a default.

### 5. MEDIUM: cancel, deadline and STOP are always recorded as "unknown"

- `body_jobs._run` maps every BodyUncertain to `outcome="unknown"`, even though the guard close and the adapter wait were confirmed.
- `DA.release` then keeps the hold UNCERTAIN, and `resource_released_at` is never set on the cancel path.
- Cancelled and timeout outcomes exist in `DA.OUTCOMES` and release normally.
- `prepare_in_txn` then blocks every retry of that operation at the same revision. The only way out is `amend`, which gives a new `operation_id`, plus an operator `disk-release`.
- This is conservative, so it is not a safety bug. It does conflict with the contract's separate request, acknowledgement, exit and release facts.
- Fix if you want it: when the guard close and adapter wait are confirmed, use outcome `cancelled` or `timeout`. Retention of the candidate and the engine's own `Action already started` marker still prevent an automatic re-run.

### 6. MEDIUM, amendment adoption (design/inference)

- On re-attach, `old["requirement_revision"]` is never compared with the current revision.
- A Body result produced under revision 1 is verified and accepted under revision 2, advancing the cursor.
- The amendment note is advisory: only the immutable order's verifier decides.
- Late completions are not treated as evidence-only after an amend.
- Decide whether that is intended. Otherwise, on a revision mismatch, store the result as evidence and mark the attempt INTERRUPTED.

### 7. MEDIUM, plausible from reading `resource_leases.settle` (L1027-1050)

- `settle()` guards only `outcome == "unknown"` on a harness lease.
- Any ok, timeout, error or cancelled settle, or an ordinary settle of an UNKNOWN harness lease, frees the physical slot without completion evidence. That bypasses `settle_harness` and `reconcile_harness`.
- Fix: in `settle`, refuse `category == "coding_harness"` and point to the two harness functions.

## Lower findings

- **Disk finally can raise.**
  - `held_by_me` followed by `DA.release` is a time-of-check/time-of-use race against the runner's `transfer_owner`.
  - `DA.release` then raises `Refused` from the `finally` in `run_job`, masking the return value.
  - Wrap it in `try/except RL.Refused`.
- **Double counting.**
  - `_live_leases` now includes physical holds, and `_check` adds `physical_holds` again.
  - A single hold counts twice, so a `gpu_concurrency` above 1 blocks every slot.
  - This is over-conservative only.
- **Readback is weak when evidence is missing.**
  - `_readback` accepts when the marker or `events.jsonl` is absent (`None`), and it does not know the adapter's exit code.
  - For adapters other than the engine, proof is stdout plus artifact only. The observer still verifies the result afterwards.
  - The engine's own `body-started.json` marker blocks a second execute in the same attempt directory, so a duplicate native start is blocked there.
- **Store topology.**
  - `DA._open` ignores `store_root` unless it is the canonical store.
  - `transfer_owner` and `latest()` therefore read the Body record from the accounting store.
  - This works for C5D, where the supervisor store is the canonical store (`C:/hive-work/demo/c5d`). With any other `--store`, the handoff refuses and falls back to `disk_owner=mind`, which is safe but defeats the design.

## Topology and process identity (inspection only)

- **Launch path.**
  - The supervisor `step()` calls `run_job` in its own process, and `launch()` is a plain Popen with no breakaway flag and no disabled guard.
  - The runner owns its own kill-on-close job over adapter ? Blender. `guard[1]()` is `CloseHandle`, so a return of 0 means the close failed, not that nothing was running.
  - Native identity comes from `.engine-control/execute-native.json`, which is per attempt directory.
  - A stale native file and event reuse are blocked by the engine's `already_started()` check, so the earlier dedup concern is not a bug.
- **What survives.**
  - `taskkill /PID <supervisor> /F` without `/T` (what the helper does) leaves the runner and Blender running.
  - A `/T` tree kill of the supervisor, a Task Scheduler End or Stop, or the job's execution time limit would kill the Body. The runbook should say not to restart the supervisor with Stop-ScheduledTask while a Body runs.
  - I could not prove survival without a native run, so that is the coordinator's acceptance Case A.
- **Process identity.**
  - Dead needs the PID to be gone or the start token to differ. Access-denied, or an unreadable token on a live PID, is "unknown". The code matches the contract.
  - The register CAS and the `_abandon` CAS are serialized under `BEGIN IMMEDIATE` and are correct.
  - Runner death before the Popen leaves the invocation UNKNOWN (never provable as not-started, which is conservative). Runner death after effects is resolved by readback or stays UNKNOWN.

## Acceptance helper

- `mind-replace` is safe. It checks `supervisor run`, `c5d`, the start token and `lease.pid == supervisor pid`, then runs `taskkill /PID ? /F` with no `/T`.
- It does not enforce that the runner and native stay alive before restarting the supervisor. `verify` never reads the `after_mind_termination` result.
- Case A would pass on an EXITED/ok record by the original runner, but the check should also assert `mind_alive == "dead"` and `runner_alive` and `native_alive` true in the mind-replace file.
- `native_starts_execute` counts only the last attempt's `events.jsonl`. An earlier attempt's native start is invisible, so the check can claim "one native start" falsely.
- Fix: assert one attempt in total, or sum across all attempt directories.
- `verify-held` emits the supervisor instance but never asserts that a restart actually happened.

## What I did not cover

- I did not review `source_workflow.py` beyond grepping for `_kill_tree` (parent owns storage and source integration).
- I did not review the P03 bridge or the private evaluator.
- I did not run the repo test suite.

Fix priority: items 1 and 2 first, then 3 and 4.