# P10 OBS: final independent pre-launch review (wrapper repair + job-controller repair), read-only

**Wrapper launch verdict: READY for a supervised launch.** B1, B2 and I1 are resolved as specified. What remains is the real-OBS behaviour nobody has verified yet.

**Controller launch verdict: READY ONLY UNDER SUPERVISED-LAUNCH CONDITIONS.** There is no new code blocker, but there are two concrete gaps.

- **C1 (root-noticed, confirmed): advance failures outside the I5 handler leave a ready OBS recording.** It stops only at an existing bound (abort, root death or the out allowance). It is not unbounded, and the supervisor stays paused and held. This needs either a 6-line fix or a mandatory root abort procedure.
- **C2: observation does not watch the capture.** After the wrapper ends (allowance reached or OBS exit), a released supervisor stays released until the job ends or parks. A QUEUED job has no existing deadline.

Neither gap produces unbounded recording or an unexplained unpaused supervisor beyond the stated hard-kill limit.

Nothing was executed: no OBS, model, test, native probe, submit, advance, supervisor control, or source, config or canonical write. Evidence classes:
- **S** = static read;
- **T** = the author's retained test or mutant logs, not rerun by me.

Target was proved first: `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`. Dirty bytes were preserved. Root hold `dk-bb2e4055a3ec` was RESERVED (owner 21792, token `134410452943140077`) and equal to the live start token, checked through a closed ReadOnlyStore immediately before writing these files.

## Rehash (identical before and after review)

| file | sha256 |
|---|---|
| p10-obs-fixes.md | 37e44ec1f122b45c760419afab6b60cfd725bad1178531727bd8a00774d5b220 |
| p10-obs-capture.py (repaired) | 58ef99ffec9df5fba2314ab670dbdeab13cb4f90d441b7b7e63eb815c3aeb9bd |
| capture original backup | 82928438009e1f75a809ea62d78b414ff600488970205ea078addeb34facb8cf |
| p10-obs-fake.py | 376357289531c61338c1a15e9dbef444bbc6c4555e75bb7701df99d69147c3a3 |
| p10-obs-tests.py | bca398e478168e9777dcd69704fa574e0fe48d346ee3c36c8a03cdf53fc53000 |
| requirements (frozen) | 1a6d732b356526e029292b281c08460ae5812d19270e5764ff40601026511025 |
| checker (unchanged) | 808345e31f20a36d2e8e2da1a1cc96566a7c4c3e04ddbde3ef9a779e7907ce55 |
| p10-obs-job-control.py | 17f8ab02e4b2906717b02ef8679212734de6257ac7fefde3c3fad1141a448104 |
| job-control before backup | a57359ccc0b79cbfaccf44033af90a85458317cc5b756270cd392e23f05dacb4 |
| job-control fixes tests | b6cdda02b286a94a3c675fa5cd6c12f79ec9050eb5fe6314824c193accfa80ae |
| contract (unchanged) | 6b6ee5b3965c45dd41ab8222f645faf7ed268460ec457ec6ad0856b1e71a1993 |
| root preflight | 1b7b3924265b51cdf604f637204301791b7d7af673c6400eb24da69681c64591 |

## A. Wrapper repair (B1, B2, I1): verified (S), with retained evidence (T)

- **B1, owner-death containment.** `Host.spawn` creates OBS with `CREATE_SUSPENDED` (`AR.CREATE_SUSPENDED` = 0x4) and assigns it to `experiment_compare._new_job()`. That job has `KILL_ON_JOB_CLOSE` (0x2000) and no breakaway flag, and the handle is non-inheritable (`CreateJobObjectW(None, None)`; Popen `close_fds` default). Only then does `AR._resume_process` run.
  - On assignment or resume failure: kill, wait, close the job, raise, so the child never ran. A failure to create the job raises `OSError` (the helper never returns None), which still fails closed before Popen. The job is then closed after a confirmed exit, or as the last resort.
  - Kept: normal priority (no BELOW_NORMAL or NO_WINDOW), `cwd` = the exe directory, separate stdout and stderr files, and the SW_HIDE startup window.
  - T: `test_b1_wrapper_owner_death_kills_the_fake_obs_and_its_descendants`, plus the no-job mutant, which fails 4.
- **B2.** `dynamic_run_bytes` now excludes `out/`. The stop condition is `out_bytes ≥ out demand` or `dynamic_run_bytes ≥ run demand`. T: the mutant that re-includes `out` fails 1.
- **I1.** `_exit_owned` no longer dereferences a missing `ident`, terminates through the owned handle (which is pid-reuse safe), and decides exit only from `proc.poll()`. If `stop()` raises, `run()` records the failure, sets unconfirmed, and `_last_resort` closes the job and kills the handle, again deciding only from the handle. `release()` refuses `ok` or `error` while the owned process lives, which keeps the reservation UNCERTAIN/unknown. T: one mutant each for the ident dereference, removal of the last resort, and an unguarded release.
- **Retained, not rerun:** `C:/hive-work/p10-obs-fix-scratch/logs/13-tests-c-final.log` = 49 passed. `21-mutation-summary.log` = 7 of 8 mutants killed. `stop-raise-keeps-confirmed` survived as an equivalent mutant; I agree, because `_last_resort` recomputes the exit from the handle and `release()` guards a live process.
- **Residual scope:**
  - After a graceful exit, closing the job kills any OBS descendants, but their exit is not read back (no ActiveProcesses query). C15 checks only obs64.exe, the listener and owner files.
  - Child priority equals the wrapper's, so the wrapper must run at normal priority.
  - Still unverified on real OBS: kind ids and settings, websocket shapes, scroll motion, WM_CLOSE on the hidden tray window, muxer flush, and the firewall prompt.

## B. Job controller (different reviewer from its author's reviewer)

**Verified (S):**
- Parked handling (I1/B1 of that review): terminal comes from `SW.TERMINAL`. A job is observed while QUEUED, RUNNING or LEASE_EXPIRED, while it is in `runnable_source_ids`, or while it has its own pending host hook. Every other non-terminal state, including PREPARATION_REPAIRABLE and unknown states, is parked and ends the interval.
- `restore_hold` is restrict-only and fenced. It writes only when the recorded owner, pid and token are unchanged (alive or dead) and the supervisor was released. A displaced owner is never controlled. It never raises, does a readback, and keeps the original error.
- Release uses the p09 `flags` (exact owner, alive). `stop` is never touched.
- Foreign work is checked across every lane (all runnable source ids, work orders, legacy jobs, side tasks, OL, hooks, open graphs) before the ledger reservation, again just before the marker, and at every poll.
- Pins cover the contract, asset, checker, acceptance record, the 120-file support closure and its configs, and the requirements.
- Session and ready are bound to the run root, the requirements sha and the reservation owner. The listener must be exactly the OBS pid, and the abort, started, finished and receipt files must be absent.
- The supervisor must have started after the newest pinned source mtime; the root preflight shows that holds: 13:44:43 versus 13:36:25.
- The campaign ledger path comes from `campaign_limits()`, with an intact ledger and an active non-fixture authorization immediately before the marker.
- Pre-start failures inside `run_advance`'s inner try write `abort.json`.
- **Retained, not rerun:** the author reports 97 fake tests passing and 22 of 22 mutants failing. I did not reread those logs, so this counts as author-reported only.

**C1 (concrete, root-noticed, confirmed S): advance failures before the I5 handler leave a ready OBS recording.**
- `main()` runs `hold()`, `verify_pins()`, `load_controls()`, `Store(CAN)`, the `--run-root` assertion and `json.loads(SUBMIT.read_bytes())` (an argument, evaluated before the call). Then `run_advance` runs `jid = sub['job']['job_id']` and `ctl.JID = jid` (line 234). **All of these sit outside the inner abort handler (lines 237–255).**
- Any failure there means a pin drift, a missing or invalid submission, a missing argument, a hold loss or a p09 import error. `restore_hold` sees owner None (no write), `started` is False (no finish marker), and `ledger` is None.
- The wrapper keeps recording until abort, root death (the root pid is 21792, which stays alive), OBS exit, or the **out allowance**: 668,725,017 B, which takes about 30 minutes at the proxy upper rate and many hours at real static rates.
- **Not unbounded, and the supervisor stays paused and held** (it was never released). The cost is a wasted capture, plus the governor sitting in `interactive_obs`, which refuses CPU and training admission while it runs.
- **Smallest fix, no new authority:** in `main()`, when the command is `advance` and `--run-root` is given, wrap everything from `hold()` through the `run_advance` call in `try/except BaseException` that, unless `job-started.json` already exists, calls `abort_marker(run, 'advance refused before run_advance: …')`, then re-raises. `abort_marker` is best effort: it needs `capture_hold`, which itself reads the canonical DA record.
- **Supervised mitigation if the bytes stay frozen (mandatory then):** if `advance` exits and `<run>/control/job-started.json` does not exist, root immediately writes `<run>/control/abort.json` as a **non-empty JSON object**, for example `{"reason":"advance exited before job-started","at":…}`. The wrapper tests truthiness, so `{}` is ignored; invalid JSON still stops it, but only through an error path. Re-run the same read-only pin, hold and submission checks immediately before starting the wrapper, so most of these failures happen before OBS exists.

**C2 (concrete, S): observation ignores the capture's end, and a QUEUED job has no deadline.**
- `observe()` never checks the wrapper. If the wrapper stops (allowance, OBS exit, abort, its own error) while the supervisor is released, the helper keeps observing until the job is terminal or parked, or the owner, control or foreign-work conditions change.
- RUNNING is bounded by the job's own `work_lease`. **QUEUED is not** (a disclosed limit). So the released supervisor can outlive the capture with nothing recording.
- Smallest fix, using an existing bound and no new quota: pass `run` to `observe` and end with `'capture ended'` when `(run/'receipt.json').exists()` or `capture_hold(run)` fails. `restore_hold` then re-pauses, and the finish marker records `finish_marker_error` (the wrapper is gone), which is already handled.
- Supervised mitigation: root watches the wrapper. On wrapper exit while `advance` is still running, root stops the helper cooperatively (Ctrl-C reaches `finally`), or, if it has to be killed hard, runs the existing `SV.control(CAN, pause=True, maintenance_hold=True)` with the registered owner's seam.

**End-state interaction analysis (S):**
- **Unbounded recording:** none, on any path. B1 makes OBS die with the wrapper. B2 bounds `out`. Abort, root death and OBS exit all stop it. The controller only writes markers.
- **Unpaused supervisor after the interval:**
  - (a) helper hard kill after release: the stated hard-kill limit;
  - (b) a displaced owner: by design, the new owner controls it;
  - (c) C2: released while not recording, but still observed and re-paused on any stop condition.
- **Normal path:** job terminal or parked, then restore, then the finish marker, then the wrapper takes exactly one more row and does a positive stop.
- The finish record's `terminal_state` may be a non-terminal word (for example RUNNING after the work-lease watchdog, or a parked state). C13 checks only that it is truthy, so C13 gives no useful-output or completion meaning. That is consistent with the root's independent join.

**Nits:**
- The fixes report says "268 lines", but the file has 316 lines. The hashes match, so this is a reporting nit only.
- On `SetInformationJobObject` failure, `_new_job` leaks its handle before raising. This is negligible.

## Exact launch preconditions (in addition to the root's stated ones)

1. Freeze and verify the reviewed hashes above. Root uses the final wrapper `58ef99ff…`, not the historical plan or prep hashes. Demands: 542297235 / 668725017 / 1225096 (unchanged).
2. Immediately before starting the wrapper, re-run the read-only checks that `main()` performs: hold, `verify_pins`, a valid `p10-obs-useful-submission.json`, and the submitted job QUEUED as the only runnable item.
3. Start the wrapper detached at **normal priority**, with no harness cutoff, `--root-pid 21792 --root-token 134410452943140077`, and stdout outside the run root. Wait for `control/ready.json`.
4. Run `advance --run-root <run>`. **If it exits without `control/job-started.json`, root writes a non-empty-JSON `control/abort.json` at once** (C1), unless the helper already wrote one (check `result.abort_marker`).
5. Throughout:
   - keep `maintenance_hold` true;
   - gpt-oss stays foreground-resident;
   - no desktop OBS;
   - no CPU-heavy or training admission;
   - root 21792 stays alive.
6. Watch both processes:
   - **wrapper exits first:** stop the helper cooperatively. If it was killed hard, run `SV.control(CAN, pause=True, maintenance_hold=True)` (C2 and the hard-kill limit).
   - **helper exits non-zero after release:** confirm `restore.held_confirmed`. If it is false, root restores the pause and hold through the registered owner's seam, then writes `abort.json`.
7. Acceptance requires the wrapper checker C01–C16 **plus** the root's independent join of canonical calls, leases and the frozen public-log checker v2 record. C13's `gpt-oss` and terminal-state strings alone prove nothing.

## Recommendation

Launchable now as a **supervised** run under preconditions 1–7. If the root prefers code over procedure, the C1 (`main()` guard) and C2 (capture-end in `observe`) fixes are about 10 lines together, need a re-pin of the helper sha, and need this reviewer to see only that diff.

Usage: native tokens and cache unknown. Actual model: Claude Opus 5.5 (high), authorized subscription, $0 extra. No subagents, polling, tests or writes beyond these two files.
