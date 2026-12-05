# HIVE autonomous campaign resume handoff

Checkpoint: **2026-12-04 23:19 UTC — work is still running.** This is a local candidate, not a published release. Final duration, regression results and pressure totals will replace this checkpoint after the active runs drain.

## Exact target and authority

- Checkout: `C:/hive-work/cmp`, branch `build/prototype`.
- Original integrated baseline: `e6c19f1a42b60c3a7423d91f0c09c69f838139cf`. Current source checkpoint: `5ce05bb04357a78ab68a04905d814949c6afb729`.
- Canonical Store: `C:/hive-work/demo/c5d`. Do not create another runtime store, reset counters, or import test stores into it.
- Existing scheduled service: `HIVE-supervisor-c5d`, enabled. Current supervisor PID `33260`, start token `134408996995766910`, after the documented graceful restart to load UTF-8 capture and atomic claim history. This second planned pause lasted 38.418 seconds; see `autonomous/claim-history-restart/`.
- Runtime: Python 3.11 at `C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe`. The task launcher sets `PYTHONPATH=C:/hive-work/cmp/src` and `HIVE_REAL_DOCKER=1`.
- LM Studio: only `openai/gpt-oss-20b` should remain loaded, with the exact original 32,768-context, four-parallel configuration. The full configuration, rather than those two fields alone, is bound by `autonomous/lifecycle-restore-gpt-01.json`.
- Explicit local campaign authority: `hive-autonomous-20261204`. Its four-hour planning target is advisory, not an expiry. Historical aggregate limits remain recorded but do not block the authorized local campaign. Actual context limits, individual-operation deadlines, physical headroom, paid-provider refusal and emergency stop still apply.
- Added expenditure: $0. Available subscription workers were used; no new API purchase or billable provider was initiated. Provider/cache values that were not exposed remain unavailable.

`D:/Repos/hive-ai` was not the active checkout. No source was pushed or deployed; live MOM sites were not changed. The older release statements inside the preserved native-engine report describe that earlier milestone.

## Read the real state

```powershell
Set-Location 'C:/hive-work/cmp'
$env:PYTHONPATH='C:/hive-work/cmp/src'
$hivePython='C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe'
& $hivePython -m hive --store C:/hive-work/demo/c5d supervisor status
& $hivePython -m hive --store C:/hive-work/demo/c5d work status
& $hivePython -m hive --store C:/hive-work/demo/c5d work resources
& 'C:/Users/ianmy/.lmstudio/bin/lms.exe' ps --json
Get-ScheduledTask -TaskName 'HIVE-supervisor-c5d'
```

For a particular work order or source job, use `work inspect <job-id>` and `work status <job-id>`. Report the actual states separately: work-order `VERIFIED`, source `DELIVERED` with its outcome/check evidence, `BLOCKED`, `FAILED`, and `AWAITING_CHECK` are not interchangeable.

## Active checkpoint work

1. `sustained-85m-02`, harness PID `37680`, began at 22:37:06 UTC and is scheduled to stop submitting at about 00:02:06 UTC on December 5. The normal service executes its jobs. Its output is `autonomous/sustained-pressure-20261204-v2/sustain/sustained-85m-02/`.
2. `sustained-burst10m-01` completed its submission window at 22:58:27.506 UTC after starting at 22:48:26.404 UTC. All 100 jobs subsequently verified; all 100 output archives passed independent exact-byte and CRC checks. The sampled shared queue peak was 12, and the last burst job completed about 64 seconds after submissions ended. There were 38 distinct source contents and 62 repeated-content requests. This overlapped the longer run and the planned ~20-second supervisor restart window at 22:51 UTC.
3. The original frozen regression at `7ec6064` finished: 2,454 passed, 28 failed, 24 skipped. Its complete log remains in `autonomous/full-suite-7ec6064.log`. Specific test fixes address an expired generic campaign fixture, backend expectations, a PID reuse race, and incomplete evaluator-data prerequisites. Two G2 temporary-directory/Git failures remain unexplained; a separate focused run passed all 16 tests. A final isolated full run started at 22:56:32 UTC, child PID `4400`, checkout `C:/hive-verify-55cf917`, unique basetemp `C:/hive-test-final-20261204`, log `autonomous/full-suite-55cf917.log`. Do not edit that frozen checkout. The later UTF-8 repair and atomic winning-claim history have separate targeted and independent tests; neither is part of that frozen revision. Old work-order records were not backfilled; only the new claim cohort supports canonical queue-wait calculations.
4. Coding retest `sj-8229c79e9709` and counterexample-guided follow-up `sj-f3b2b87dfb69` both failed the unchanged behavioral verifier. The syntax guard preserved valid Python staging during the real retry, but did not solve the task. All three exposed maintenance-source attempts and their costs are retained in `autonomous/maintenance-source-repair-comparison.json`; no identical retry is scheduled.

The harnesses stop submitting at their own experiment endpoints; they do not kill jobs or the service. Inspect and drain remaining jobs before the final report. Do not start duplicate harness instances with the same run ID.

Refresh completed pressure receipts without resubmitting work:

```powershell
& $hivePython scripts/hive_sustained_pressure.py refresh --out build/engine-20261204/autonomous/sustained-pressure-20261204-v2 --store C:/hive-work/demo/c5d --run-id sustained-85m-02
& $hivePython scripts/hive_sustained_pressure.py refresh --out build/engine-20261204/autonomous/sustained-pressure-20261204-v2 --store C:/hive-work/demo/c5d --run-id sustained-burst10m-01
```

## Proven acceptance and retained failures

- Frozen acceptance A, B with memory, B without memory, and C, held out from this campaign's debugging, passed the independent artifact checker. A's learned procedure survived a real supervisor restart and was retrieved/cited by B. The memory arm was slower and used more tokens in that one local-model pair; no efficiency gain is claimed for it. `autonomous/independent-acceptance/RESULT.md` and `verification.json` contain the evidence.
- Separate tool-based transfer on two sources held out from its bounded training run reduced each run from three attempts to two. This is procedure reuse, not a weight update. See `autonomous/transfer-01/evidence/paired-memory-matrix.json`.
- Existing Blender A/B were reopened in fresh Blender processes without modifying accepted artifacts. See `independent-blender-regression.md`.
- P16's yielded maintenance record was preserved exactly in `supervisor/maintenance/13/history`; the same ordinal resumed and completed. The completed cycle still reported an interrupted improvement and a visual check awaiting evidence. See `autonomous/independent-maintenance-resume.md`.
- The first sustained harness failed because its Windows liveness probe used `os.kill(pid, 0)`. This is not a safe read-only liveness check on Windows. The harness now uses the existing Windows-safe process/start-token helpers; its first failure and the source-job recovery remain recorded.
- The designated killed-worker and hung-tool cases produced explicit blocked states; a following ordinary job verified. Do not relabel the blocked injected cases as successful task deliveries.
- Original readiness coding jobs and the first maintenance-history coding job failed. Failed model edits were not applied to the parent checkout. Exact contracts, attempts and checker logs remain available.
- Older source jobs `sj-206f16fc3b21` and `sj-ad0176f5abf1` require Android visual evidence. They are not runnable backlog and must not be marked verified by this campaign.

## Safe pause, restart and rollback

Use the existing supervisor control, and let the active bounded unit finish. Do not kill a PID based on a stale number, call `os.kill(pid, 0)` on Windows, clear an uncertain lease, delete a lock, or reset the accounting store to force progress.

```powershell
& $hivePython -m hive --store C:/hive-work/demo/c5d supervisor pause
& $hivePython -m hive --store C:/hive-work/demo/c5d supervisor stop
& $hivePython -m hive --store C:/hive-work/demo/c5d supervisor status
# After the old owner has actually exited and outstanding work is reconciled:
& $hivePython -m hive --store C:/hive-work/demo/c5d supervisor resume
Start-ScheduledTask -TaskName 'HIVE-supervisor-c5d'
```

If a scheduled trigger could restart the task during a controlled stop, disable that named task first and re-enable it afterward. Preserve its original configuration. Stop/pause is checked between maintenance units; an already-running acquisition may still take its bounded timeout. One observed stop waited 100.413 seconds, while the later guarded restart exited in 1.008 seconds. These are different conditions.

Each delivered source task contains `change.patch`, `rollback.patch`, manifests and checker evidence for its pinned base. Apply only after checking that base and local modifications. They are comparison artifacts, not automatic replacements for the independently integrated source.

For code rollback, create a separate checkout at the desired known revision and run relevant checks before changing the registered launcher. Do not reset this dirty evidence checkout or rewind the live Store. Commit `e6c19f1` predates the campaign fixes; restoring it also removes those fixes. Recipe rollback uses the existing `work recipe-rollback <family> --reason <text>` interface and retains history; its controlled campaign exercise already restored the incumbent recipe.

## Remaining work and limits

- Finish the sustained run, drain the queue, verify exact artifacts, and compute separate per-window and aggregate counts, latency, resource drift and orphan checks.
- Finish the isolated regression rerun. Preserve both the original failures and corrected focused results; do not call the G2 cause solved merely because an isolated rerun passes.
- The final source candidate was restarted and all four frozen acceptance repeats independently passed; see `autonomous/final-acceptance-repeat/RESULT.md`. Repeat B-memory cited an earlier verified procedure, not repeat A's new procedure. These are repeat inputs. No additional unused top-level case with complete assets existed in the authorized snapshot; `autonomous/final-unseen-acceptance/README.md` records that finding.
- Shared-base adapter switching and model-weight training were not run: the inspected setup lacks an exercised adapter/trainer path. The existing trainable ranker has only two grounded labels from one group and no checkpoint. Do not manufacture examples or relax readiness merely to report training.
- Resident 9B requests overlapped in native model state, but GPU-kernel concurrency and KV-cache hit counts were not observable. One controlled two-model run does not establish general high-contention reliability.
- Conflicting valid specialist-answer arbitration remains partial. No new general local vision or unattended Android visual acceptance was established.

The four handoff documents, canonical immutable evidence, local commits and raw exports together are the record. Keep unknown values null/unavailable, distinguish synthetic checks from live acceptance, and preserve earlier failures.
