# P09 path-preflight — independent review of sj-b5e23e47217a

**Verdict: PASS_SCOPED.** The candidate meets requirement `hive-source-prepare-pathlength` rev 2 on this Windows host (LongPathsEnabled=0). There are no blockers. The nits below are not part of the requested scope.

Reviewer: claude-opus-5-5, an independent evaluator and not the author. Repo: C:/hive-work/cmp `build/prototype` @ 561aa33f. Accepted dirty P08/P09 changes were preserved. I made no source edits, did not activate anything, used no supervisor controls and did not change the canonical comparison.

## Identities (all verified)
- Comparison `db14727d…a982ce`. The frozen packet sha is b1f2d47b…8f8f.
- Candidate a938e2f5… → source 5d8756c2…07e2b3. This matches `deliver/final` and the pin.
- Incumbent b77e9a6b… → orig source 89a9395f…bc746.
- change.patch 903cb969…cdf7 and rollback.patch bd50ebb3…8176. orig + change gives 5d8756c2, and final + rollback gives 89a9395f.
- Checker v2 is 500dc178…1ece and acceptance v2 is 6b9c90a4…2cd. Evaluator manifest 31f22c54…7e41 (frozen). Every evaluator dependency hash matches, and all 110 shared pins match. The candidate has no unpinned modules.
- The candidate tree (3473 files) and the job tree outside work/ were unchanged before and after the runs.

## Independent execution
All runs went through `adapter_runtime scratch-run`, op `p09-path-preflight-independent-20261206-a`, disk hold dk-7da3697778cf. That hold is now RELEASED/ok with 16,018,492 B of scratch growth. Canonical growth is unknown because observe_growth was false for it. Scratch path: C:/hive-work/p09-checks/ppi-20261206-a.

| Run | Exit | Result |
|---|---|---|
| Frozen checker → candidate | 0 | both cases PASS |
| Frozen checker → incumbent (scratch copy of candidate src/hive + exact orig) | 1 | short PASS; long FAIL (FileNotFoundError, sentinel wiped, 00-safe.txt partially written) |
| Frozen checker → current parent + change.patch (scratch) | 0 | both cases PASS |
| pytest tests/test_source_workflow.py (PYTHONPATH candidate/src) | 0 | 9 passed in 16.96 s |

**Reconciliation**
- Short root: the member bytes are the same in all three runs and in the runtime author log: ef1a4eaf…, ff393c8d…, 428c7905…. A second `_prepare` returns the same receipt and leaves baseline.json byte-identical.
- Long root: `PreparationRepairable` lists 3 items: 2 files plus the intermediate directory. Nothing was written, the prior sentinel is preserved, baseline.json is absent, and the next action says to shorten `workdir_root` to at most 123 chars.

## Delta review (51 lines)
- **Boundary correctness.** The OS probe and real `_prepare` extraction agree exactly:
  - A 259-char file path is created and 260 is refused.
  - A 247-char directory path is created and 248 is refused.
  - Paths the candidate refuses also fail when created directly, so the check is not over-conservative.
  - The `base_max` arithmetic is right: work = root/jobid/work.
- **Capability detection.** `RtlAreLongPathsEnabled` returned 0, matching the registry value of 0. It is a read-only query. If the export is missing it falls back to the 260 limit.
- **Unsafe names and links.** `_unsafe` and symlink/hardlink checks now run before `rmtree` when the preflight is active. A symlink archive is refused with the prior work preserved and no snapshot.tar left. This is better than the incumbent, which wiped work first.
- **Subprocess lifecycle.** A 3 MiB archive exercised four paths: ok, bad ref (rc 128), tar error before read, and a foreign exception mid-stream. In every case the error surfaced and the git child exited (it was killed on the foreign exception). The pipe is drained by `communicate`, so nothing hangs. The 300 s timeout behaves like the existing `subprocess.run`.
- **Patch activation into the current parent.** `git apply --check` is clean on 784223eb with both hunks at offset +11, the result compiles, and the rollback restores 784223eb exactly. The patched sha is 0894096e…8f14, and the frozen checker passes against it. The parent's later changes (exclusive_intent, retry of BLOCKED) do not touch `_prepare`. Nothing was applied to the parent.

## Nits (not blockers)
1. Path lengths are counted in code points, not UTF-16 units. A name containing a non-BMP character, such as an emoji, can pass the preflight and still fail during extraction, which wipes work and leaves snapshot.tar. I confirmed this with the ASTRAL probe. The incumbent fails the same way, so it is pre-existing. Fix: `len(s.encode('utf-16-le'))//2`.
2. A tar parse error raises `CalledProcessError(1)` even when git exited 0. This only affects the diagnostic.
3. When long paths are off, `git archive` is streamed twice. That costs a little speed, and each pass is bounded by 300 s.
4. `RtlAreLongPathsEnabled` is a snapshot taken at process start. The advice to enable long paths "outside HIVE" should also say to restart the HIVE process.
5. The next action always points at contract `workdir_root`, even when the root came from HIVE_SOURCE_ROOT or a placement. It still works, because the contract value takes priority and produces a new job id.

## Out of scope (broader asset and base_patch preflight, not requested)
- Asset copy destinations, and new files created by `base_patch` through `git apply`, are not preflighted.
- `deliver/final/<rel>` is 9 chars longer than `work/<rel>`, and `verify/<rel>` is 2 chars longer, for changed files.
- Git `core.longpaths` is not set when long paths are enabled.
- Windows reserved names and case-only collisions are not handled.

## Accounting
- No model, torch or GPU calls, downloads or installs.
- Model tokens are not applicable. Reviewer session tokens and cost are unknown (recorded as unknown, not zero).
- Every native process's pid, start token, exit code, wall time and stdout/stderr sha is in the JSON report.

## Reports
- `p09-path-preflight-independent-review.json`: identities, the 4 receipts and process accounting.
- `p09-path-preflight-independent-{candidate,incumbent,parent-patched}.json`: exact checker stdout.
- `p09-path-preflight-independent-summary.json`: full runner summary.
- `p09-path-preflight-independent-pytest-candidate-junit.xml`: pytest JUnit output.
