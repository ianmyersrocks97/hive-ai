# P10 OBS wrapper: fixes for review B1, B2, I1

**FIXED_FAKE_VALIDATED. Still no real OBS, model, GPU or window; not run live.** First command proved `C:/hive-work/cmp`, `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`; root hold `dk-bb2e4055a3ec` (pid 21792, token 134410452943140077) was re-proved fresh through a closed ReadOnlyStore before every write group (`p10-obs-fix-scratch/logs/01-hold-proofs.log`). Requirements stay frozen `1a6d732b356526e029292b281c08460ae5812d19270e5764ff40601026511025` (unchanged); checker, plan, measure, src/config/P07/AppData, frozen AR/AL and root's `p10-obs-useful-packet-fit.json` (`a8388e3c...`) untouched. Exact originals are retained beside the artifacts as `p10-obs-{capture,fake,tests}.original-<sha8>.*.txt` and in `p10-obs-fix-scratch/backups/`. Note: `p10-obs-job-control.py` (not mine, not touched) currently hashes `17f8ab02e4b2906717b02ef8679212734de6257ac7fefde3c3fad1141a448104`, not the `7dd72389...` named in the request. Route: reused Sonnet 5.5 subscription, $0 extra, no nested worker.

## Final hashes

| File | SHA256 |
|---|---|
| p10-obs-capture.py (fixed) | 58ef99ffec9df5fba2314ab670dbdeab13cb4f90d441b7b7e63eb815c3aeb9bd |
| p10-obs-fake.py (flags --marker, --spawn-child, --rate) | 376357289531c61338c1a15e9dbef444bbc6c4555e75bb7701df99d69147c3a3 |
| p10-obs-tests.py (49 tests) | bca398e478168e9777dcd69704fa574e0fe48d346ee3c36c8a03cdf53fc53000 |
| p10-obs-check.py (unchanged) | 808345e31f20a36d2e8e2da1a1cc96566a7c4c3e04ddbde3ef9a779e7907ce55 |
| original capture / fake / tests | 82928438009e1f75a809ea62d78b414ff600488970205ea078addeb34facb8cf / a6a557755b028b72ffa1bf0caf9d3f628a38f28c3d578131ef95f1b5ea3ec43a / c6af85514212c8e77804d0279a645e16e7cb0c0a0dcb7ef6cb580d109e03917d |

`p10-obs-plan.json` and `p10-obs-prep-report.md` pin the earlier wrapper/fake/tests hashes and are superseded for those three files by this table (I did not edit them).

## B1: wrapper death must not leave an unowned recording OBS

`Host.spawn` now returns `(process, close_job)`. It creates the child with `CREATE_SUSPENDED`, assigns it to a kill-on-close Job Object from the existing `experiment_compare._new_job()`, and only then resumes it with `adapter_runtime._resume_process`. If the job cannot be made (None), the assignment returns 0, or the resume fails, the child is killed before it ran, the job handle is closed and the spawn raises, so `_launch` fails before any websocket or record effect. Kept as before: normal priority (no BELOW_NORMAL, no NO_WINDOW, no breakaway), the OBS cwd, separate stdout and stderr files, and the requested hidden window (STARTUPINFO SW_HIDE). `Capture` keeps `job_close` and calls it in `_exit_owned` AFTER the owned exit is confirmed (the muxer is closed first), or as the last resort when it is not. Wrapper death closes the handle through the OS and kills OBS and every descendant; the reservation correctly turns UNCERTAIN. `adapter_runtime` and `experiment_compare` are imported, not edited. A hook `Host.map_argv` (identity in production) lets the tests run the REAL confined spawn against the fake server.

## B2: recording against out, everything else against run

`dynamic_run_bytes` now EXCLUDES `out/`; the loop stops with RECORDING_ALLOWANCE_REACHED when `out_bytes >= demand.out` or `dynamic_run_bytes >= demand.run`. This matches the frozen disk text; no threshold or requirements change.

## I1: never release while the owned process lives

`_exit_owned` works when `ident` is None (token unavailable): the identity check runs only when a token exists, and termination uses the owned Popen handle, which can never name a reused pid. Exit confirmation is now decided from the handle (`poll()`), not from a token read. If `stop()` raises, `run()` marks the exit unconfirmed, then `_last_resort` closes the job, kills the owned handle and decides again only from the handle: gone = a confirmed FORCED exit (reservation `error`); still alive = UNCONFIRMED_EXIT held UNCERTAIN/unknown. `release()` itself refuses ok/error while `proc.poll() is None`. Docstring corrected per the reviewer: stdout must NOT be redirected into the run root (the root harness captures it elsewhere); `receipt.json` is authoritative.

## Exact tests and results (all against the fake only, under fresh scratch `C:/hive-work/p10-obs-fix-scratch`, own DA reservations)

Run (root may re-run): `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=C:/hive-work/cmp/src C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe -B -X utf8 -W error::DeprecationWarning -m pytest -p no:cacheprovider --basetemp=<admitted scratch>/pt -q build/engine-20261204/cohesive/p10-obs-tests.py`. Final result on the final bytes: **49 passed** (`logs/13-tests-c-final.log`); the 36 original tests still pass in the same file. The 13 new tests:

- `test_b1_confined_spawn_keeps_normal_priority_cwd_separate_stdout_and_hidden_window`: creationflags exactly CREATE_SUSPENDED, STARTUPINFO hidden, cwd = exe dir, separate stdout/stderr, the child's own priority class equals its owner's and is not BELOW_NORMAL.
- `test_b1_assignment_or_resume_failure_means_the_child_never_executed[assign_fails|resume_fails|no_job_object]`: the fake's first-effect marker never appears, stdout stays empty, nothing listens, the job handle is closed, reservation `error`.
- `test_b1_graceful_exit_closes_the_job_after_the_confirmed_exit_and_kills_descendants`: a descendant started by the fake is dead afterwards; receipt `job_closed_after_confirmed_exit` true.
- `test_b1_wrapper_owner_death_kills_the_fake_obs_and_its_descendants`: a separate owner process runs `Capture.run` with the fake and a descendant; both are alive and listening, the owner is killed abruptly (no QUIT file, no stop), the fake OBS and its descendant die, the port frees, and the dead owner's reservation is UNCERTAIN.
- `test_b2_a_recording_larger_than_the_run_allowance_continues_while_under_the_out_cap` (recording above the 120000 run allowance, under out: CLOSED_CLEAN, checker ACCEPTED_MECHANICAL) and `test_b2_non_recording_growth_beyond_the_run_allowance_still_stops_positively`.
- `test_i1_token_unavailable_after_spawn_is_stopped_from_the_owned_handle_and_settles_only_after_the_exit` (ident None, process gone, reservation `error` only after exit), `test_i1_token_unavailable_and_unstoppable_stays_uncertain_never_error`, `test_i1_an_exception_inside_stop_cleans_up_through_the_owned_handle_before_any_release` (FORCED_STOP, error after confirmed exit), `test_i1_an_exception_inside_stop_with_an_unstoppable_process_holds_the_reservation` (UNCERTAIN), `test_i1_release_itself_refuses_ok_or_error_while_the_owned_process_is_alive`.

Mutants of the fixed wrapper against these tests (`logs/20-mut-*.log`, `21-mutation-summary.log`; baseline 49/49): **no-job (the requested "nojob must fail") 4 failed**, assignment failure ignored 2 failed, job never closed after exit 1, dynamic bytes include out (B2 reverted) 1, token dereference when ident is None 1, no last-resort cleanup 1, release ignores a live process 1. One survived: removing the `exit_confirmed = False` line before `_last_resort` is an EQUIVALENT mutant (`_last_resort` recomputes it from the handle and `release()` guards a live process), kept as belt-and-braces.

## Failure attempts and disclosed gaps (all retained, nothing cleaned)

1. First run of the new tests: 2 failed, 47 passed (`10-tests-a.log`), both my test defects: the Popen spy was overwritten by later helper subprocess calls; a redundant half of the release-guard test waited forever for a job marker. Fixed (`11-tests-b.log` 49 passed); the pre-correction test file is kept as `p10-obs-tests.after-first-run.py`.
2. A `\H` invalid-escape DeprecationWarning from the old mutex name in the test file (present in the original tests) was fixed; the final run uses `-W error::DeprecationWarning`.
3. Mutation tooling: the first `mutate.py` was corrupted by shell escaping (5 immediate SyntaxErrors, no test ran; kept as `mutate.first-attempt-broken.py.txt`), then one pattern (`ident-deref`) did not match and was corrected before any mutant ran.
4. Small scratch writes (mutant files produced by `mutate.py`, plus copying the corrected tool) happened outside a per-run reservation but inside the fresh scratch; every test and mutant run itself ran inside a reservation owned by the writing process. All 15 fix reservations are RELEASED/ok (`logs/30-canonical-readback.log`); root hold still RESERVED.
5. No leftover fake OBS, descendant or obs64 process after the runs (checked).

## Limits (unchanged)

Real OBS behavior is still unverified (kind ids, websocket shapes, scroll motion, WM_CLOSE on a hidden tray window, muxer flush, firewall); `NtResumeProcess` and the job object were exercised only against the fake. Priority equality is against the owner's class, so a wrapper launched at BELOW_NORMAL would pass its child on. The retained run-root config still holds the websocket secret. Root's preconditions 1-7 from the review (no pre-created stdout in the run root, long-lived `--root-pid`, detached long timeout, single runnable job with `maintenance_hold` kept, no desktop OBS, no CPU-heavy admission during the window, disk headroom) remain procedure.
