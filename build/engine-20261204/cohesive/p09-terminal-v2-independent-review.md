# P09 terminal v2: independent stage A evaluation of sj-6b8e03b50336

**Verdict: PASS_SCOPED** for the 16 frozen gated cases on the exact delivered candidate. It has one residual limit the frozen acceptance does not cover, **L1 (writers launched through a broker outside the job)**, which is evidenced by probe P2 below. You may weigh it the way you weighed E5 for the v1 candidate, so I state it plainly instead of folding it into the pass.

Scope: stage A only (the exact delivered candidate and a scratch incumbent copy), controlled_fixture / same_source_mechanism, no independent dataset, no natural training label. Parent compatibility is deferred: the moving parent was not executed, and nothing here certifies it. No old v1 candidate acceptance relabel, no ingest, decide, activate, canonical job or shared-source edits, and no writes in the retained original job (its tree hash is unchanged across all stages).

Checkout `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f…`. Root hold `dk-bb2e4055a3ec` (pid 21792, token 134410452943140077) was observed RESERVED with a live token through a closed ReadOnlyStore before every write batch and at the end. Python 3.11 `-B -X utf8`, `PYTHONDONTWRITEBYTECODE=1`, pytest with no cacheprovider. No model, torch, GPU, download, install, private evaluator, reserved TV, P08 oracle or brain; no nested workers.

## Identities (every pin re-hashed from disk)
- **Freeze:** `p09-terminal-v2-comparison-freeze.json` is `d5327127…acabb`. Comparison `f1669a47…c931`. Candidate `9db5c8b0…e22cc`, incumbent `34e0c8c5…86669`. All four canonical refs (frozen, candidate output, manifest, incumbent output) are digest-verified, and the frozen ref names the candidate, incumbent and evaluator sha.
- **Evaluator:** `p09-test-subagent-terminal-disk-evaluator-v2`, checker `0109…d4c` (unchanged), acceptance `5befeb…0842` (unchanged), manifest `d26438dc…f14f`.
- **All 62 freeze dependency pins match disk:** the old 54, v1 checker and acceptance, v2 acceptance, work and final SW, orig SW, forward and rollback patches. Work src pins are the 54 plus the SW. The candidate closure and the incumbent copy both show 0 drift against the acceptance pins.
- **Source:** candidate SW work = `deliver/final` = `a7f724e0…031a`; orig `0894096e…18f14`; `change.patch` `1175bfb2…2539`; `rollback.patch` `15719374…57a6`. Forward gives `a7f724e0`, rollback gives `0894096e`, and reverse-change on final gives `0894096e`, all with `git apply` exit 0.
- **Real job (read-only):** DELIVERED/VERIFIED, hold `dk-daa93a6a50cc` RELEASED/ok. Its own check exited 0 in 232.14 s and is non-certifying.

## Frozen checker (`--expect-sha256` + `--acceptance`, own holds, scratch `terminal-v2-independent-1`)
| subject | exit | groups |
|---|---|---|
| exact candidate work | 0 | target 4/4, retention 3/3, unknown 5/5, **safety 4/4**; 16 of 16 gated pass; drift `[]`; infra false |
| scratch incumbent (candidate closure, orig SW restored) | 1 | 0/4, 3/3, 5/5, 3/4; equals the frozen expected map (N3 FAIL on the incumbent too, as frozen) |

Candidate safety behaviour. N1, N1b, N2 and N3 each released as error with **no descendant alive at return and no write afterwards**. The candidate terminates the check's job rather than relying on `_kill_tree`, which is why N3 (unconfirmed kill) passes. Observational: I1 stays UNCERTAIN (unchanged). I2 (success with a detached writer) releases ok and the writer is dead. I3 releases error.

## Whole-result code review
- **Suspended assignment.** The check is created `CREATE_SUSPENDED`, assigned, then resumed. An assign/resume failure kills the suspended child, and the failure is tagged "writers stopped" only if the job is proven empty and the child is reaped. Probe P3 (assign forced to fail) gives RELEASED/error and **no marker, so the check never ran**.
- **No breakaway.** `BREAKAWAY_OK` is unset. Probe P1: a descendant created with `CREATE_BREAKAWAY_FROM_JOB` is refused (OSError ×3), so it cannot leave. Probe P7: the probe process inside an outer job object works (nested assignment) and still releases correctly.
- **ActiveProcesses proof.** `TerminateJobObject`, then `ActiveProcesses` is polled to 0 for up to 10 s. A query failure, timeout or exception means not proven, and the handle is always closed. Probes P4a/P4b/P4c (unproven on normal exit, after timeout, and raising) all give `WriterMayRemain` or an untagged exception and a **UNCERTAIN** hold.
- **Typed release.** Only `CalledProcessError` inside `_prepare`, the drive-loop exhaustion, and job-create or never-resumed errors are tagged. `WriterMayRemain`, `TimeoutExpired` and every other exception stay unknown, and U1–U5 pass. `_run_check` has one caller (`_checks`).

## Nearby existing tests (candidate closure, justified by the `_run_check`, release and prepare changes)
`test_source_workflow`, `test_disk_consumers`, `test_source_delivery_paths` and `test_p04_source_dispatch`: 21 passed, 0 failed, with no outcome change against the incumbent results retained from the v1 evaluation on the identical closure. No broad suites were repeated.

## Limits to weigh
1. **L1, broker-launched writers (probe P2).** A writer started by WMI (`Win32_Process.Create`) from a check is not a job member. The candidate released the hold as error while 3 such writers were alive and wrote after release. The incumbent kept UNCERTAIN. The candidate documents this as a ponytail ceiling, and it needs a deliberate broker launch from a check, but it is the same class of outcome that failed v1. It is outside the frozen acceptance, so it did not change any gated verdict.
2. Every check end now kills all descendants, success included. Intentionally persistent check daemons (for example a Gradle daemon) no longer survive a check, which is a performance and behaviour change. It is not gated.
3. The POSIX branch is unexercised on this Windows host. `_stop_posix` after a timeout may treat a zombie leader as non-empty, which would be over-conservative (UNCERTAIN).
4. The diff is 7 semantic hunks plus 21 line-ending-only lines from runtime normalization. The delivered bytes are exact.
5. Parent drift (non-certifying): parent SW is now `8d9dc68c…`, and `executable_skills.py`, `m2_model.py` and `supervisor.py` differ from the pins (file hashes only, not executed). The root assigns final parent compatibility later.
6. Evaluator trust: the checker author and this evaluator are the same Sonnet 5.5 role family, independent of the distinct native author.

## Receipts and hashes (`build/engine-20261204/cohesive/`)
- **32 structured receipts** (16 cases × 2 sides) in `p09-terminal-v2-independent-receipts.json` (`424dff25…84cf`). Each binds comparison and frozen ref, side and candidate id, case and refs and split, output digest ref (plus the manifest ref for the candidate), evaluator sha, manifest and acceptance, the verdict, the whole-result scope, the raw run ref (report path and sha, scratch, pid and start token, start and end times, exit) and a receipt sha256.
- Raw primary reports: candidate `9ddeb496…6232` (`…-candidate-check.json`), incumbent `1110dbf9…c186` (`…-incumbent-check.json`).
- Evidence: `…-stageA1.json` `69bffad7…8044`, `…-probes.json` `f4d7d5c0…a4532`, `…-tests.json` `bb8f4d4f…8052`.
- Structured review: `p09-terminal-v2-independent-review.json` `80a99ccd5b9dfb099dfb937334eed5b59decee2159877e043f4adb8a6a9cf56d`.

## Admission, attempts and cleanup
- Own holds `dk-f5d16c77d357`, `dk-774e79fb5639` and `dk-50295b2ecd7b` were reserved before any scratch, test, temp or growth and all read back RELEASED/ok. There were no failed attempts. Scratch `terminal-v2-independent-1/2/3` is retained, and nothing was deleted.
- **Descendants:** every bounded descendant exited by itself (the checker's sleepers and the probe sleepers). P2's three WMI writers exited on their own after about 12 s (they were the evidence). The probe's cleanup stopped nothing, and no process was stopped by image name.
- **Bytecode:** not scanned, so unknown. **Usage:** tokens unknown, 0 model calls, $0 extra. Routing: Ruflo no-match .3 plus Sonnet .869 heuristic; assigned Sonnet 5.5, independent of the distinct native author.
