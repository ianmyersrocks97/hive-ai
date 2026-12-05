# P01 disk-aware admission — worker receipt

Worker: Claude Sonnet 5.5 (implementation, no nested workers). Checkout `C:/hive-work/cmp`, branch `build/prototype`, HEAD `783cae815a1ccd3f9ac36eb83a052790a1619624` (verified before any write). Nothing staged, committed, pushed, restarted or deployed. No live Store, live lease or model config was touched; tests use fixture accounting on temp stores plus one temp canonical store.
AGENTS.md shows as modified in the worktree: not mine.

## Measured free space (2026-12-04, `shutil.disk_usage`, st_dev from `os.stat`)
| Path | volume id | free |
|---|---|---|
| `C:/` (also `C:/hive-work/demo/c5d`, `C:/hive-work/cmp`) | 2321877076 | 1,493,065,728 B (1423.9 MiB) |
| `D:/` | 889102292 | 1,430,786,048 B (1364.5 MiB) |

C: and D: are distinct volumes and are tracked separately. The parent's samples (1,583,079,424 / 1,430,814,720) were earlier; free space on C: fell about 90 MB meanwhile. With the 512 MiB reserve, about 912 MiB on C: and about 852 MiB on D: are admissible to new work, minus any active reservations.

## Changed files (exact)
- NEW `src/hive/disk_admission.py` — the whole mechanism.
- `src/hive/resource_leases.py` — 2 lines: `status()` now returns a `"disk"` section (per-volume free/held/reserve/available + active disk reservations), so `work resources` shows it.
- `src/hive/source_workflow.py` (the permitted dispatch call site; the only extra path):
  - `run_job` reserves disk before `_drive`, releases in `finally`, and parks only that job as `BLOCKED` kind `disk` when refused.
  - `_jobdir` honours a persisted `placement`.
  - `_disk_demand` and `_admit_disk` are new.
  - `next_runnable` wakes a disk-blocked job when its wake condition is met.
  - `contract_problems` validates the optional `limits.disk_bytes`.
  - `_FC` classes a disk block as `TOOL` (an environment failure, not a model one), like `resource`.
- NEW `tests/test_disk_admission.py` (17 tests).
- This receipt.

## Design (reuses the existing system; no new queue, DB or governor)
- Disk reservations live in the SAME canonical accounting store and BEGIN IMMEDIATE transaction as model leases (kv `resources/disk/<rid>`, `resources/disk-ops/<op>`, `resources/disk-index`). Fixture mode books on the caller's store (`df-` ids), live on the canonical store (`dk-` ids), through the existing `RL._anchor`/`_validate`. Test and copied stores cannot mint a fresh envelope.
- It sits beside the GPU/RAM gate, not inside the one-GPU-lease slot, so it does not alter token accounting or `gpu_concurrency`. The existing store-volume check in `local_profile.check` and the supervisor's 1 GiB floor are unchanged.
- Admit when `need(volume) <= free(volume) - held(volume) - reserve(volume)`.
  - **free**: measured now on the nearest existing ancestor of the demanded path. Volumes are told apart by `st_dev`, so mount points and drive letters are handled correctly.
  - **held**: for every other ACTIVE reservation, `reserved - observed growth`, where observed growth is the bytes now under the owner's path minus the baseline taken at reserve time. Bytes already written have already left `free`, so they are not charged twice. Growth past the reservation floors the hold at 0. An unobservable path stays held in full (conservative).
  - **reserve**: `configs/local_profile.json` `disk_reserve_mib` (512 MiB) per volume. No new config file.
  - A multi-volume operation must fit on every volume it touches. Only that operation is refused.
- Demand kinds are `temp|build|output|dataset|checkpoint|export` (validated, recorded, and reported in the refusal).
- **Source-job default estimate**: 64 MiB build/output margin, plus, until the snapshot exists, the `git archive` peak (sum of `ls-tree -r -l` blob sizes + 1024 B per entry) and the extracted tree. Once `baseline.json` exists only the margin remains. The contract may set `limits.disk_bytes` to replace the estimate.
- **Uncertain ownership**:
  - RESERVED with a dead owner (pid + start token; never `os.kill(pid, 0)`) is reported UNCERTAIN and keeps holding its bytes. A dead process proves nothing about a child still writing.
  - The same operation resuming in a new process supersedes it (re-baselined, recorded as `superseded`). A live different owner is never taken over.
  - A release with outcome `unknown` also holds (UNCERTAIN) until `confirm_released(rid, authority, evidence)`.
  - Only the owner can `release`. A live reservation cannot be confirm-released.
  - `ok|error|timeout|cancelled` release immediately and idempotently, recording the observed growth.
- **Refusal text** names the volume and path, the need and its kinds, free, the held amount and which operations hold it, the reserve, available, the shortfall and the wake condition. Example from the tests: `disk admission refused on volume C: (...): need N bytes (output), free F, held by 1 other reservation(s) 1024 ['tiny'], reserve 536870912, available A, shortfall S; wake when W bytes are free on C: ...`. `DiskRefused` subclasses `RL.Refused`, so existing handlers still catch it. The structured `wake` is `{volume, path, need_free_bytes, free_bytes}`. A blocked source job is woken automatically by `next_runnable` when `free(path) >= need_free_bytes`, and not before (no spin). Nothing is written or dispatched while blocked.
- **Placement redirect** only when supported: a NEW source job with no contract `workdir_root`, no `HIVE_SOURCE_ROOT` and no existing job data, when its default volume is short and `HIVE_DISK_ALT_ROOTS` (os.pathsep-separated) names a volume with headroom. It is persisted as `job.placement`, so `_jobdir` (and `inspect`) survive restarts. A contract-fixed workdir is never redirected; the Store and evidence paths are never moved. Default `HIVE_DISK_ALT_ROOTS` is unset, so no redirect happens until the parent sets it, e.g. `D:/hive-work/jobs` (D: shows about 1.36 GiB free). Cleanup never happens.

## Tests
Command (cwd `C:/hive-work/cmp`, `PYTHONPATH=C:/hive-work/cmp/src`, Python311):
`python -m pytest tests/test_disk_admission.py tests/test_source_workflow.py tests/test_resource_leases.py -q -p no:cacheprovider` -> **48 passed**. A wider affected set (test_resource_profile, campaign_authorization/integration_review/recovery/gateway/discovery, learning_evidence/maintenance, lmstudio_stats, resident_trial, runtime_cli/gates, skills_integration, source_delivery_paths/provenance/python_guard, compositions, work_orders, mom_work_tools, work_order_claim_history) -> 146 passed, 1 skipped, plus 66 passed, plus 27 of 28 in resident_trial.
- **One failure, unrelated and pre-existing**: `tests/test_resident_trial.py::test_gateway_transport_timeout_preserves_uncertain_trial_occupancy` fails with `AttributeError: 'TimedOut' object has no attribute 'pol'` at `m2_model.py:875`. I reproduced it identically on a pristine `git archive HEAD` extract in the scratchpad (not a worktree), so it is not caused by this change. It is not repaired here; m2_model is not in my ownership.
- No broad suite was run.

The new tests (17) exercise:
1. Real-volume measurement, tiny reservation with no created/moved/deleted files, and an exact refusal with its wake.
2. Demand validation.
3. Concurrent reservations sharing one headroom and idempotency per operation.
4. A per-operation refusal that lets a smaller operation still run.
5. Distinct volumes, including a two-volume operation needing both.
6. Observed growth not double-counted, and the hold flooring at 0.
7. Release.
8. Unknown outcome held until confirmed.
9. A dead owner held, then superseded by the same operation.
10. A live other owner never taken over.
11. A temp canonical store being the single owner (no second DB in caller stores, visible from another caller store).
12. A real `run_job` blocked by disk (no model call, no files written, wake only when free, then DELIVERED and released).
13. Another operation's reservation blocking a real job.
14. Redirect only when an alternate root is configured, with the placement surviving `inspect`.
15. A contract-fixed workdir never redirected.
16. `limits.disk_bytes` and the fresh-versus-prepared estimate.
17. A crashed job owner adopted by the next run.

Mutation check: with growth accounting disabled, held ignored, or dead-owner detection disabled, the matching tests fail (1, 9 and 1 respectively). The real-volume test was flaky from the live drive's changing free bytes and from my own wrong assertions (it exact-matched a free-byte prefix, then a stale measurement, then omitted its own 1 KiB hold). Fixed, then 6+ consecutive passes.

## Coverage and gaps
- Covered: source-workflow jobs, which are the large disk consumers (snapshot, archive, build outputs, deliver), through the real `run_job`/`next_runnable`.
- NOT gated (follow-up call sites, outside my ownership): `work_orders` adapters (Blender/media outputs), `compositions`, `discovery`/`adapter_learning` datasets/checkpoints, and Docker/pip staging in `acq_stage`. The API (`DA.reserve`/`release`) is ready for them; each needs a one-call-site wiring plus a demand estimate.
- No operator CLI for `confirm_released` (`cli.py` is not mine). Until one is added, an operator calls `disk_admission.confirm_released(store, rid, authority, evidence)` in Python. `work resources` already lists active reservations and their effective state.
- `RL._classify` locates job logs via contract `workdir_root` or `store/source`; for a redirected job it falls back to its documented conservative "model-call log missing: charged" path.
- Growth is observed by a directory walk of the owned path at admission time. This is fine for job dirs, but would be slow for very large trees. A writer outside its reserved path is not seen and stays held in full.
- A hard kill leaves the reservation UNCERTAIN, as designed, until the job re-runs or an operator confirms. This can hold bytes after a crash if the job is abandoned.
- The 64 MiB margin and 1 KiB per-entry archive overhead are defaults, not measured peaks for Android builds. Set `limits.disk_bytes` in a contract with a heavy build.
- The parent owns the live smoke. Not done here: no live Store access, so the canonical store has no disk records yet.

## Rollback (compatible)
Revert the `resource_leases.py` and `source_workflow.py` hunks and delete `disk_admission.py` and `tests/test_disk_admission.py`. Stored `resources/disk*` keys and the job fields `placement`, `disk_wake` and `disk_lease` are additive and ignored by the old code. Caveat: a job redirected via `HIVE_DISK_ALT_ROOTS` would be re-prepared under its default path by the old code. Leave `HIVE_DISK_ALT_ROOTS` unset to avoid that.
