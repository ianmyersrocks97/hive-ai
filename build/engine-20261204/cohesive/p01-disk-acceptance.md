# P01 disk admission: final recheck receipt

Reviewer: Claude Opus 5.5 (`claude-opus-5-5`), a fresh independent checker with no nested workers. Date: 2026-12-04.
This is a NEW review of changed bytes. The earlier receipt `p01-disk-review.md` (F1–F10) is preserved unchanged as history. It does not accept these bytes.
Scope: read only on source. Nothing was staged, committed or published, and nothing was cleaned up. I used no live Store, service or model, and did not run the full suite. I read no evaluator or MOM memories.

Checkout: cwd `C:/hive-work/cmp`, which is the git root. Branch `build/prototype`, HEAD `783cae815a1ccd3f9ac36eb83a052790a1619624`, plus the dirty candidate.

## Reviewed file hashes (sha256)
These were re-checked unchanged at the end of the review. Acceptance applies only to these exact bytes.

| File | sha256 |
|---|---|
| src/hive/disk_admission.py (new) | 9703a62ec3b1030bff2f9ddf1e8543ea70d1d4d0a1144e7c65ba844eff6a5491 |
| src/hive/source_workflow.py | b0e320dc9633650d415498dc0729395e13e60a1070ebc65cd24d2c987d10c83b |
| src/hive/resource_leases.py | 26861e2cb1064088260fc6c958e1477f05883bcc70e3e03028a5c3d7c858a1a8 |
| src/hive/work_orders.py | d0f8cea867246977d758b9a6a32d5d932ce924b946ad2650a395c11130e82e5e |
| src/hive/cli.py | 47619d8d12d517223423093df8400baeccf0494585f5ea072df1bd04f0cf43e1 |
| src/hive/skill_specialist.py | d85bafccba028bd5878870c5dab0cb805a73b9d10b6f65202f04c389651be599 |
| src/hive/adapter_learning.py | 320163ee5ad86688b4637716f77518f3171e65dda4561cb38056b0663e444b6f |
| tests/test_disk_admission.py | de7df0b1b00fd7fd1502d32938b29db1e7ddc66c0dd4134c8d2519a8f677fbc1 |
| tests/test_disk_recovery.py | 0e390790c1e112d37b35629faf22335fce71917966643e4e98bfddc3641e5269 |
| tests/test_work_order_disk.py | f055c3153ce6a1f78dbeefceed4d9e908c8a663ee7447420cbb13ef00466a064 |
| tests/test_training_disk.py | 8a5ad22a50786e0686d6f855537665abd111f7e9a22b84fe460647099fbb4988 |
| AGENTS.md | 5266a1af48d6f34300212179e15ad48e267872b505f31a52fb56d687830301b2 |

## Verdict
**NOT ACCEPTED: 1 HIGH and 2 MEDIUM findings remain (A1–A3), all reproduced.**

The disk-admission core is accepted as designed. The defects are in how two consumers classify a failure, and in one consumer's demand estimate. None of them causes overcommit. All three fail safe on disk, but they break or strand work that should keep running.

## Status of earlier findings F1–F10 against these bytes
| Finding | Status |
|---|---|
| F1 wake | Fixed. `wake_ready` recomputes `_admission` over current held and free space for every demanded volume. It returns False while the same op's prior record is ACTIVE. Test `test_current_hold_release_wakes_without_free_increase`. |
| F2 overlap | Fixed. An overlapping path with `observe_growth` on both sides is refused. Shared metadata (Store root, `artifacts/`, TEMP overrides) uses `observe_growth:false`. Growth is no longer credited at all, so overlap cannot manufacture headroom. |
| F3 rename/sparse/partial | Fixed by design. `_remaining` holds the full unsettled demand. Growth is recorded at release only as a diagnostic. This is conservative and may double-charge writes in flight; that is accepted, as declared. |
| F4 leak on early error | Fixed. `_mut` and `mkdir` run inside the try. Early exceptions park the job and release with `error`. Tests: mkdir and record parametrisations. |
| F5 idempotency | Fixed. Same live owner, same `_clean` demands and same floor are required. Anything else is refused with "demand changed". |
| F6 malformed input | Fixed. Relative or empty path, non-dict demand, bad `op_key` and bad floor all raise ValueError. |
| F7 lock-held walk | Fixed. Baseline and release observations run before BEGIN IMMEDIATE. Inside the transaction there is only `stat`/`disk_usage`. Test asserts `not s.db.in_transaction`. The walk is bounded (10000 entries / 0.25 s) and a partial walk gives None. |
| F8 BaseException | Fixed. Source `outcome` is `unknown` once started. A KeyboardInterrupt keeps the hold UNCERTAIN (test). |
| F9 estimate | Fixed within its stated scope: assets ×4, Store-volume 8 MiB demand, "fresh" keyed on `work/` and `baseline.json`. A declaration can raise the estimate but never lower it. Placement on an alternate root applies only to new jobs. Job-local TEMP is used unless an absolute override is declared. |
| F10 status keying | Fixed. `summary` is keyed by `st_dev`, with the label kept as a field. |

Also verified:
- A dead owner becomes UNCERTAIN with no takeover until `confirm_released` with authority and evidence. The `hive work disk-release` CLI requires `--authority` and `--evidence`.
- The real two-process race test passes.
- The `skill_specialist.admit_store_disk` Path.root trap is closed: it uses `hasattr(store_root, "db")`, and `test_training_demand_measures_the_actual_store_volume` passes.
- Work orders reserve before `C.choose` and `_invoke`.
- Training and adapter-plan reserve before writes. A refusal settles the model lease as cancelled with nothing written.

## Findings

**A1 — HIGH · regression of the existing retry/repair loop · `work_orders.run_job` (`work_orders.py:559-562`)**
- `except Exception` now sets `fatal = external` and `disk_outcome = "unknown"` for every registered-tool exception.
- An ordinary adapter failure is an exception: `_command` raises `RuntimeError("adapter exit N")`, and a verifier returning the wrong shape raises `ValueError`. Either one now:
  1. parks the job BLOCKED after the FIRST attempt, so the 3-attempt `previous_attempt`/`last_observation` repair loop never runs;
  2. leaves the disk reservation UNCERTAIN.
- After `W.retry`, the job re-parks on "uncertain disk reservation" and `next_runnable` never wakes it. Only a manual `disk-release` clears it.
- There is no writer uncertainty in this case. `_command`'s `finally` closes the kill-on-close job object (or `killpg`) and waits on the process before any of these exceptions propagate.
- Repro RA passes on the candidate. The same flow on the HEAD source (`git archive HEAD`) gives VERIFIED with 2 attempts (`test_head_ra.py` passes).
- Remedy: keep `unknown`/fatal only for `AdapterInterrupted`, the guard-attach failure, and `subprocess.TimeoutExpired` from the final `proc.wait`. Restore HEAD's non-fatal handling with `disk_outcome = "error"` for ordinary exits and verifier errors. Add a test that a flaky tool succeeds on attempt 2.

**A2 — MEDIUM · a transient resource wait becomes a manual-only disk block · `source_workflow.run_job` (`source_workflow.py:575`)**
- `Blocked` of kind `resource` sets `outcome = "unknown"`.
- Its only raiser inside `_drive` is `_propose` on `RL.Refused` ("nothing was sent to the model"). No subprocess is running at that point.
- The disk hold becomes UNCERTAIN. The next run of the job (BLOCKED source jobs are re-runnable) is refused with "uncertain disk reservation", parks as kind `disk`, and `wake_ready` stays False until an operator runs `disk-release`.
- Repro RB passes.
- Remedy: use `outcome = "error"` for `resource` (and the model-gateway kinds). Keep `unknown` only for kinds where a check subprocess may survive.

**A3 — MEDIUM-LOW · work-order input estimate can block the job with a non-disk reason that never wakes · `work_orders._disk_demand` (`work_orders.py:248`)**
- `DA.tree_bytes(c["input"])` counts hidden folders that `manifest` skips, such as `.git`. It raises OSError on more than 10000 entries, after 0.25 s (a cold or slow volume), or on any reparse point inside a hidden folder.
- The outer `except Exception` parks the job BLOCKED with "disk observation incomplete". There is no `disk_wake`, so it is never re-woken. An input that ran at HEAD now blocks.
- Repro RC passes: a `.git/objects` folder holding 10001 empty files.
- Remedy: estimate from the bounded manifest, whose size is already capped at `MAX_BYTES` (128 MiB), or fall back to `MAX_BYTES` on OSError.

## Residual scope (not defects)
- These hold the reservation until an operator runs `disk-release`, by declared conservative design:
  - a source job's generic exception after start (FAILED + UNCERTAIN);
  - a work order's IntegrityError on an external step;
  - a training BaseException.

  The message names `hive work disk-release`. Holds can pile up on bad days, and `resources` status shows them.
- Not claimed covered:
  - double-charge of in-flight writes;
  - logical size versus allocation;
  - no hard OS quota;
  - arbitrary heavy cache or output peaks, which still need accurate declarations;
  - the acquisition Docker/image-store;
  - a future model-weight trainer.
- The 64 MiB source margin and the work-order 64 MiB native margin are unmeasured against real Android or Blender peaks.
- `_learn_failure` records disk BLOCKED parks as TOOL failures, the same as `resource` (observation carried over from the earlier receipt).

## Checks actually run
- `Set-Location C:/hive-work/cmp; git rev-parse --show-toplevel; git branch --show-current; git rev-parse HEAD; git status --short`: root, branch and HEAD as above. The candidate files are untracked or modified as listed.
- `python -m pytest tests/test_disk_admission.py tests/test_disk_recovery.py tests/test_work_order_disk.py tests/test_training_disk.py -q -p no:cacheprovider --basetemp <scratch>/bt1`, with `HIVE_RESOURCE_FIXTURE=1` and `PYTHONPATH=C:/hive-work/cmp/src;C:/hive-work/cmp/tests`: **41 passed** (15.3 s). This set includes the real two-process race and interrupted-source ownership tests. I did not duplicate the coordinator's 13-file set.
- Repro file outside the repo: `C:/Users/ianmy/AppData/Local/Temp/claude/0fa2f3b7e932577a/d144584c-5138-4ffb-8085-bd153cce1339/scratchpad/test_p01_recheck.py`, sha256 `11bba2b3fa21773051968fcdb0aaef75f68dbc61ce02ce14ff89ae14328adc1d`.
  - Run from repo cwd, same environment, fixture stores: **3 passed** (RA, RB, RC).
  - Each test asserts the defect, so each should fail or be inverted after a fix.
  - The first attempt from the scratch cwd failed RA on a relative `configs/agent_context_policy.yaml`. That was an environment error, not a finding, and the rerun from the repo cwd passed.
- HEAD comparison: `git archive HEAD src tests` was extracted to scratch `head/` (no write to the repo), then `test_head_ra.py` (sha256 `d96ab544a996cb02318bc16bf1be40aebfb9e8b1044f19d92a392d096d96752a`) was run: **1 passed**. HEAD retries the flaky tool and verifies.
- No real full volume, junction or mount, Android/Blender job, live canonical store or model call was used. All test data is tiny and confined to scratch basetemp.
