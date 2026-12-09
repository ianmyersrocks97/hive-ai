**Verdict:** I found no release-blocking defect in the six source files at these bytes. The ten prior fixes you listed all hold in the code. One medium issue is worth fixing before acceptance, because it can release a resource early and start a second native run of the same operation. Two lower findings follow.

**Environment:** cwd `C:/hive-work/cmp`. `git rev-parse --show-toplevel` printed `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`. The first command exited 255: the git output came before the Get-Location table, and `git status` was the last command. I read files only: no edits, no Store writes, no processes, no model calls, no scripts executed.

**Model:** Claude Opus 5.5 (`claude-opus-5-5`), per this session's system prompt. I cannot observe the effective effort.

**SHA-256, start and end.** All six source files and `test_body_jobs.py` were identical at start and end:

| File | SHA-256 |
|---|---|
| `body_jobs.py` | `6abcc5143a989cfcecb981d7f49121589ff90f298079f1177d7ce2b0d3bcafa5` |
| `work_orders.py` | `1ed6a16429b2218dada0850e3177243a1939188ebb745ef1bc5dee148c28a9db` |
| `storage.py` | `49c80880cd6ab69c32ec6510187b81e33291115df85414b422397ca6089e7e36` |
| `compositions.py` | `11e48a91fe95b68d4d1f9804d676ad8fa10698937f05f2a361e44e8c34cdd596` |
| `source_workflow.py` | `06e3a817402dadb8a0a4af370f70e448264d7f59f73185069bb2bdf0d9d7bee9` |
| `resource_leases.py` | `dc92978907562bf3d76bcd26492f73cf62d8129eb59cfff151d67d6ec8fb3547` |
| `tests/test_body_jobs.py` | `fe5c888bb24a07b147684df559fb950768786e86b060fa7b9f97b46af954f240` |

`tests/test_body_recovery_regressions.py` changed while I was reviewing:
- Start: `e081521ca55e3b24f4d900109acddd4e093338f1b2d2ded3c1c23328630a8352`
- End: `5fd5415fb4f9903ac36c9d3e70c5049008279c90d90e542309b97254351e18ec`

## Findings

**1. MEDIUM. Mind-side errors after a Body launch are treated as a known adapter failure.**
- **Where:** `work_orders.py` `run_job`, the generic `except Exception` (~L362?366 in the current bytes). It covers the Body branch from `B.launch` and `_mut(workorder.dispatched)` through `B.wait`, `acked`, `B.result_of` and the observer `admit_disk`.
- **Mechanism:** An error that is not Fenced, IntegrityError or BodyUncertain sets `disk_outcome="error"` and marks the attempt REJECTED. Examples are a SQLite lock timeout (30 s) in `launch`'s commit, the dispatched commit or `acked`, an `OSError` from `_readback`, or a failure in `read_artifact`. The comment says "the Body runner closed the guard and observed exit", but nothing has observed that.
- **Counterexample (a), early disk release in canonical topology:**
  1. Popen succeeds, then the `body.dispatched` commit raises.
  2. The attempt is REJECTED. The next loop iteration's `prepare_in_txn` raises BodyUncertain (prior PREPARED), then `_park(BLOCKED)`.
  3. The `finally` sees `held_by_me` still true, because the runner has not finished starting and `transfer_owner` has not run. It calls `DA.release(rid,"error")` and the hold becomes RELEASED.
  4. The runner's `transfer_owner` is then refused ("only RESERVED transfers"), so it sets `disk_owner=mind` and runs Blender with no disk charge.
  5. With `disk_owner=mind` (non-canonical store), any such error during `wait` releases a hold a live Body is writing.
- **Counterexample (b), a second native start:**
  1. The Body reaches EXITED/ok and settles its disk hold.
  2. `acked` or `result_of` then hits a transient error, so the attempt is REJECTED.
  3. The next iteration's `admit_disk` succeeds, and `prepare_in_txn` allows it because the prior invocation is EXITED with outcome ok.
  4. A second Blender invocation of the same operation starts, and the successful result is recorded as REJECTED.
- **Fix:** Inside `if body:`, let Fenced, IntegrityError, `B.BodyFailed`, BodyUncertain and AdapterInterrupted pass through. Re-raise anything else as `AdapterInterrupted("Body plumbing error; effect unresolved: ?")`. The attempt then becomes INTERRUPTED and `disk_outcome` stays `"unknown"`.
- **Reachability:** The trigger is a transient Store or OS error, so I don't rate it blocking. It is the exact "wrongly releases / retries effects" class you asked about.

**2. LOW (gets stuck; safety is not affected). If Popen raises inside `B.launch`, the invocation stays PREPARED with no RUNNING attempt.**
- **Where:** `body_jobs.py:96?104` (`prepare_in_txn`) and `body_jobs.py:122?139` (`launch`).
- **Mechanism:** Only `wait` calls `reconcile`, and `wait` is only reached through a RUNNING Body attempt. So `_abandon` never runs for this invocation. Every retry hits "unresolved invocation ? PREPARED" and the order stays BLOCKED until someone amends the requirement.
- **Fix:** On any exception from `B.launch`, call `B._abandon(s, invocation_id)`. Its compare-and-set on runner registration makes this safe even if Popen actually succeeded. Alternatively, apply the reconcile abandon rule inside `prepare_in_txn` when the prior invocation has no runner registered.

**3. LOW. Cancel followed by retry releases a held pause without its matching resume.**
- **Where:** `work_orders.py` `control` (cancel branch, ~L469?475) and `retry` (~L417?423).
- **Mechanism:**
  1. Pause holds the order: `desired_state=PAUSED` with `held_pause` set.
  2. Cancel overwrites `desired_state` with CANCELLED.
  3. Retry sets `desired_state` back to RUNNING while `held_pause` still names the old intent, so the order runs.
- **Why it matters:** This contradicts retry's own comment ("a held pause still needs its matching resume") and the contract rule that a held pause survives until a matching resume.
- **Fix:** In retry, set `desired_state = "PAUSED" if j.get("held_pause") else "RUNNING"`.

**Nit, already raised in the prior review and still present:**
- **Where:** `resource_leases.py`, `_check` (~L857) and `_live_leases` (L770).
- **Mechanism:** `_check` adds `physical_holds` on top of `live_leases`, and `_live_leases` already includes them, so each harness hold counts twice.
- **Impact:** Over-conservative only. It has no effect at `gpu_concurrency` 1.

## Checks that came out clean
- **Fences:** Store `commit_in_txn` fences owner, generation and revision.
- **Nested commits:** the INV commit nested inside the job mutation (cancel) touches a different key and is safe.
- **Late controls:** the VERIFIED check and the staleness recheck both run inside the transaction.
- **Abandon:** the compare-and-set races correctly with runner registration.
- **Unregistered launches:** a missing launch identity abandons the invocation and keeps its disk hold.
- **Exit and cancel:** `exit.confirmed=false` gives UNKNOWN. A cancel or deadline gives EXITED with outcome unknown and keeps the disk hold.
- **Readback:** readback upgrades an invocation only when every identity is dead. `confirm_released` targets the specific reservation id, so it cannot free a newer hold.
- **Settlement wait:** `wait` keeps waiting until the Body's disk hold settles.
- **Superseded revisions:** a Body result from an earlier revision is kept as evidence only, and the order goes to BLOCKED.
- **Harness slot:** ordinary `settle` can no longer free a `coding_harness` lease, and an expired or dead harness lease becomes UNKNOWN and keeps its slot.
- **Compositions:** they commit under the captured ContextVar fence.
- **Source jobs:** `_claim` advances the generation, and a Fenced writer leaves evidence only.
- **Harness accounting:** usage is booked once per invocation inside the same fenced commit, and unreported dimensions are listed as unknown.

I did not cover the P03 bridge internals (`H.recover` and `H.propose`) or real Blender topology, and I ran no tests.