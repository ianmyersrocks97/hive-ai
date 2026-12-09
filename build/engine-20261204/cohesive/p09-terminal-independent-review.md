# P09 terminal-disk: independent evaluation of sj-f732ca364858

**Verdict: PASS_SCOPED.** No blockers. Scope is the 12 gated cases (T1–T4 evaluation, R1–R3 and U1–U5 retention), same-source mechanism, `controlled_fixture`. I1 is observational and excluded. This is not an independent dataset and not a natural training label. The limits below are real but outside the gate.

Checkout `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f…`. Root hold `dk-bb2e4055a3ec` (pid 21792, token 134410452943140077) was live before and after. Parent `source_workflow.py` is `0894096e…` and the frozen checker and acceptance are unchanged. No source, config, acceptance, original job or comparison mutations. No model, GPU, build, download, brain or held/private evidence. No nested agents. Python 3.11 `-B -X utf8` with `PYTHONDONTWRITEBYTECODE=1` throughout.

## Identities (all re-hashed from disk)
- Comparison `20cd0c2e…ceca0`. Candidate `c5b911d1…027a6`, incumbent `6dfac974…ad341d`. The evaluator is `p09-test-subagent-terminal-disk-evaluator`, checker `be5f22bb…3a4a`, manifest `192e0c7a…fb6`, acceptance `98a142f8…9369`. All 60 freeze dependency pins match disk.
- Job work SW = `deliver/final` SW = `76c4c265…452077c`. `orig` is `0894096e…18f14`. `change.patch` is `87144259…15ea1ee7` and `rollback.patch` is `8b6a110c…80bf479`.
- The job's 54 frozen dependencies are byte-equal to the acceptance pins, with drift `[]`. Parent `executable_skills.py` is `445152…` (P12 shared reader) against the job's `fbe771…`. That is the only drift.
- The job directory (tree hash over all files) was unchanged by my runs.

## Independent execution (own holds, scratch `C:/hive-work/p09-checks/terminal-independent-{1,2,3}`)
| run | exit | target / retention / unknown |
|---|---|---|
| frozen checker + `--acceptance` on the exact `D:/hive-jobs/sj-f732ca364858/work` | 0 | 4/4, 3/3, 5/5, drift `[]`, infra false |
| same checker on a scratch incumbent copy of that workspace with orig SW restored | 1 | 0/4, 3/3, 5/5, drift `[]`, matches the acceptance's expected incumbent |
| current parent + `change.patch` (NOT certifying, ES-only drift reported, acceptance unweakened) | 0 | 4/4, 3/3, 5/5 |
| current parent as-is (NOT certifying) | 1 | 0/4, 3/3, 5/5 |

- **Bytes.** orig + change = `76c4c265…`, + rollback = `0894096e…`, and reverse-change on final = orig. All `git apply` exits were 0. The patch applies cleanly to the current parent and yields the delivered bytes.
- **Existing tests** (same trees; only `executable_skills.py` differs between job-state and parent-state; no test-outcome regressions in either pairing):

  | suite | tests | cand | inc | parent+cand | parent |
  |---|---|---|---|---|---|
  | `test_source_workflow` | 9 | 9 pass | 9 pass | 9 pass | 9 pass |
  | `test_disk_consumers`, `test_disk_admission`, `test_disk_recovery` | 34 | 34 pass | 34 pass | 34 pass | 34 pass |
  | `test_source_delivery_paths`, `_provenance`, `_python_guard`, `test_p04_source_dispatch`, `test_source_resident_context` | 40 | 40 pass | 40 pass | 40 pass | 40 pass |

- **Real run path.** The only runtime caller is `supervisor.run_source_job` → `source_workflow.run_job(self.s, jid)`. A read-only readback of the real supervisor-run job shows DELIVERED/VERIFIED with its hold `dk-01c6aa0862a3` RELEASED/ok. Its own 71 s check is non-certifying.

## Code review (`_no_writer` and `CalledProcessError`)
- **Tagging is typed.** The tag is a private attribute set on the exception instance, and `_run_claimed` requires `is True`. No match on message, id or type alone. Tagged: (1) the exhaustion `RuntimeError` after the `for` loop never broke, and (2) `subprocess.CalledProcessError` from inside `_prepare` only.
- **Preparation is narrow enough.** `_prepare` runs only git subprocesses (`rev-parse`, `ls-tree`, `archive`, `apply`), each `run`/`communicate`'d to completion before `CalledProcessError` can exist. `TimeoutExpired` and `OSError` stay untagged (U5 passes). Probe E3 shows `CalledProcessError` raised outside `_prepare` (the check step) is untagged and stays UNCERTAIN.
- **Resume safety.** A dead earlier owner's hold is UNCERTAIN and refuses same-operation re-admission, so a lingering writer from a previous run is not misclassified by a later tagged failure.
- **Retry path** (probe, both trees, exhausted job then `SW.retry`). The incumbent goes BLOCKED(kind disk) on the uncertain hold, and the hold stays UNCERTAIN. The candidate goes FAILED again with RELEASED/error holds and no active holds left. That is the intended operational difference.
- **Harness route** (probe E1: completed fake turns, no edits ×3). The candidate releases the job hold as error. A native harness writer is covered by the adapter's own per-invocation `harness-disk:{id}` holds, so this is consistent. I did not exercise the real adapter or T3.

## Limits (not blockers; please carry forward)
1. **Lingering detached writer (E5).** If a contract check command spawns a detached background writer and exits non-zero, the exhausted job is tagged no-writer and released as error. The detached writer wrote 9 s later. The incumbent kept the hold UNCERTAIN. The tag asserts that attempts completed, not that the check's process tree is gone. This is narrow, project-check-specific, not covered by the gate and not fixed here.
2. I1 (a behaviour-evidence `RuntimeError`) still leaves UNCERTAIN in both; it was not required.
3. The candidate diff is 4 semantic hunks plus 17 EOL-only lines (21 stray LF lines normalized to CRLF by the runtime). `deliver/final` bytes are exact.
4. Evaluator trust: the checker and this execution are the same Sonnet 5.5 role family. Both are independent of the separate native candidate author, and the evidence is same-source controlled fixtures. No adapter measurement and no real-store, real-model `run_job` were run.

## Receipts and hashes (`build/engine-20261204/cohesive/`)
- 24 structured receipts in `p09-terminal-independent-receipts.json` (`5e18fdf375c98f840bb065a856f4ce7c0aca2d16d6f85bab8c365ee49d81dbb0`). Each carries comparison, side id, case id and refs, output_ref, evaluator sha and manifest, the primary report hash, the result and a receipt sha256.
- Primary reports: candidate `d738306d…774b8` (`p09-terminal-independent-candidate-check.json`) and incumbent `e4ed79a0…c79b` (`p09-terminal-independent-incumbent-check.json`). Parent-compat `ae20f875…1716` and parent-incumbent `03fce653…1c1a`.
- Evidence: `p09-terminal-independent-stageA.json` `a1a18c0a…d59e`, `p09-terminal-independent-tests.json` `b46a0420…8051e`, `p09-terminal-independent-retry-probe.json` `acc7661e…85cf`.
- Structured review: `p09-terminal-independent-review.json` `7bd06ece6042cb9d15f993dbcf21b9cdbd0f75ce89f17ed87a1e1ccc2ecd4f76`.

## Admission and honesty
- Own holds: `dk-179edbfdf051`, `dk-7d78cb271e0d` and `dk-4acff758a7a2`. All were reserved before any scratch, temp, log or copy, and all read back RELEASED/ok. Scratch dirs `terminal-independent-1/2/3` are retained, and there were no failed attempts. Runner pids and start tokens are in the evidence files.
- Resources: CPU load was 42–80% during other work, so I ran children at below-normal priority.
- Bytecode: I did not scan for stray `.pyc`, so that stays unknown.
- Usage: 0 model calls, no GPU. Inherited Sonnet 5.5 on the subscription, $0 extra.
- I did not ingest, decide or activate anything. The parent does that after this report.
