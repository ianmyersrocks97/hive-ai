# Original G2 failures: cause remains unresolved

The original failures establish a filesystem-path failure during manifest output
and a separate Git fixture-setup failure. They do **not** establish a G2 retry
logic defect or prove that another pytest process deleted an active directory.
No causal attribution is justified by the retained evidence. The later 16/16
focused pass is a non-reproduction, not causal proof or erasure of the failures.

Reviewed checkout: `C:/hive-work/cmp`, `build/prototype`, HEAD `b4d5fec`.
The relevant acquisition and G2 fixture/test source files have no diff from
original frozen revision `7ec6064`. Original log/XML remain unchanged.

## What the original evidence proves

* `test_chain_has_at_most_three_retries` failed after 71.679 seconds in
  `acquire._record_outcome`, opening `run-manifest.json` in write mode beneath
  `pytest-171/test_chain_has_at_most_three_r0/store/acquisition/a-dd909a3ed1f7c3a32535/`.
  Write mode would create a missing final file, so ENOENT means a parent path
  component was unavailable (including a possible dangling link), not merely
  that the manifest did not yet exist. `A.run` had successfully called
  `rdir.mkdir(parents=True, exist_ok=True)` before `_drive`. Reviewed acquisition
  deletion targets only oversized clones beneath the separate acquisition cache;
  it does not identify a deletion of this run directory. The test's retry-count
  assertions were never reached. Four captured evaluator PASS rows do not prove
  that those unexecuted assertions passed.
* The immediately following `test_resume_mid_chain_makes_no_repeat_model_call`
  failed after 0.422 seconds in fixture setup: `git -C .../o0_a/repo config
  user.email t@t.test` returned 128. In the reviewed `make_repo`, directory
  creation and checked `git init` precede that command, so both had returned
  successfully. No acquisition/resume call or no-repeat assertion was reached.
  The helper captured stderr into `CalledProcessError.stderr`; neither the
  original console log nor JUnit failure text includes its value. **Unrecorded
  stderr is not evidence that stderr was empty.**
* Both tests share the numbered session root
  `C:/Users/ianmy/AppData/Local/Temp/pytest-of-ianmy/pytest-171`. At the bounded
  metadata check on `2026-12-04T23:42:09.539158+00:00`, that exact root and its
  `.lock` no longer existed. This post-run observation gives neither deletion
  time nor actor; no historical lock PID, age, or cleanup receipt survives here.
* Original XML: 2506 tests, 28 failures, 24 skips, 3889.062 seconds, start
  `2026-12-04T13:47:07.337679-08:00`. The subsequent focused log records
  pytest 9.1.1 / Python 3.11.9 and 16 passes in 548.67 seconds.

## What installed pytest actually does

Installed pytest is 9.1.1; `_pytest/pathlib.py` and `tmpdir.py` have recorded
mtime `2026-10-14T05:01:23Z`, predating the original run. Defaults are retention
count 3 and policy `all`; repository pytest configuration overrides neither.
Original command-line/environment overrides were not retained in the reviewed
evidence, so defaults are not proof of the original effective settings.

For default numbered roots, `make_numbered_dir_with_cleanup` creates `.lock`
when retention count is nonzero. Cleanup is registered for session finish/exit.
Older-than-count candidates still pass `ensure_deletable`: an existing fresh
lock prevents deletion. The stale threshold is the new directory's filesystem
mtime minus `LOCK_TIMEOUT` (three days), not the number of later test sessions.
Thus ordinary retain-three churn by concurrent runs is **insufficient** to
explain deleting a fresh locked root during this roughly 65-minute suite.
No evidence shows the original lock was missing, prematurely removed, or stale.

There are real unprotected paths: retention count zero/policy `none` omits the
lock; a missing or stale lock permits numbered-root cleanup. An explicit
`--basetemp` is recursively removed at first use if it already exists, without
that numbered-root lock protection. Sharing/reusing such a path can therefore
delete another run's data. No retained evidence shows that any of these paths
caused the original failures. Fixture teardown under policy `failed` only
removes a passed test's path after its call; it does not normally delete that
same test's directory during its call.

## Plausible explanations, not findings

An external deletion/rename or a shared/unprotected temp-root cleanup could
explain both adjacent symptoms, but no deletion audit, contemporaneous lock
metadata, original effective retention settings, or offending process is known.
For Git alone, a missing repository/cwd, `.git/config.lock` collision, access
failure, or configuration/environment problem also remains possible; exit 128
without the captured diagnostic cannot distinguish them. Antivirus or disk
failure is not evidenced. Current absence of `pytest-171` can be ordinary
post-run retention cleanup and must not be backdated to the failure.

## Cheap justified prevention and diagnostic improvement

Keep a **fresh unique `--basetemp` for every independently running pytest
invocation**, outside shared numbered cleanup; never point two runs at it or
manually clean it while active. Root already chose
`C:/hive-test-final-20261204` for the current independent full suite. This reduces
one plausible interference channel, but is not a proven fix for the original
cause. A fixed explicit path must not be reused concurrently, because pytest
itself removes existing explicit basetemp on startup.

On future fixture Git failure, preserve `CalledProcessError.stderr`, stdout,
command and return code in the assertion/log. If the path failure recurs, capture
only that invocation's exact root/run-directory existence and `.lock` metadata
immediately, with UTC time. These would supply the missing discriminating
evidence. Do not add blind retries or recreate the missing acquisition tree to
hide possible persistence loss. No production patch is justified by this trace.

This diagnosis ran no tests, changed no source or temp content, cleaned nothing,
and signaled no process. Only this report and its companion JSON were written;
no unrelated temp data, evaluator-private contents, model or service was accessed.
