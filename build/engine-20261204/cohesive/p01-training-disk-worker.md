# P01 training/export disk admission — worker receipt

Worker: T3 `claudeAgent/claude-sonnet-5-5` (Claude Sonnet 5.5), fresh context, no nested delegates. Time: 2026-12-05T02:10Z (2026-12-04 local). Source `C:/hive-work/cmp`, `build/prototype`, HEAD `783cae815a1ccd3f9ac36eb83a052790a1619624` plus concurrent dirty edits (preserved; root-owned `disk_admission.py`/`source_workflow.py`/`work_orders.py`/`resource_leases.py` not touched).

## Files (SHA256)

| File | SHA256 |
|---|---|
| `src/hive/skill_specialist.py` | `1193841079b27a3bfdba290e17de2a4c8e809d1ce98854666f539cbae1eaf9b5` |
| `src/hive/adapter_learning.py` | `320163ee5ad86688b4637716f77518f3171e65dda4561cb38056b0663e444b6f` |
| `tests/test_training_disk.py` (new) | `8a5ad22a50786e0686d6f855537665abd111f7e9a22b84fe460647099fbb4988` |
| `src/hive/disk_admission.py` (root's, observed only) | `9703a62ec3b1030bff2f9ddf1e8543ea70d1d4d0a1144e7c65ba844eff6a5491` |

## What changed

- `skill_specialist.train`: after readiness (COLLECTING_DATA still reserves nothing) and after the existing `local_training` lease is taken, calls `admit_store_disk` -> `disk_admission.reserve(store_root, "skill-ranker-train-disk:<dataset version>", [dataset, checkpoint])` on `<Store>/artifacts` with `observe_growth:false`. Lease-first keeps a duplicate run refused by the lease before it can reuse a disk reservation.
  - Refusal (`resource_leases.Refused`, incl. `DiskRefused`): lease settled `cancelled`, returns `status: LOCAL_RESOURCE_LIMIT` with `reason`, `disk_wake`, `checkpoint_persisted:false`, `parameter_updates:0`; no dataset/checkpoint artifact, no kv row, trainer not invoked. Any other admission exception settles the lease `error` and re-raises.
  - Disk release: `ok`/`timeout` on normal and deadline paths; `error` on an `Exception`; `unknown` (UNCERTAIN hold) on a non-`Exception` BaseException (the fresh-process reload child may still be running). Release is in `finally`, so it also runs if lease settlement raises. Success result gains `disk_reservation: <rid>`; nothing else in the API changed.
- `adapter_learning.plan`: reserves `dataset` + `export` before `put_artifact`/`adapter_task` write (op key `adapter-plan-disk:<digest(dataset)>`). Refusal returns `status: BLOCKED`, `failure_class: LOCAL_RESOURCE_LIMIT`, `reason`, `disk_wake`, `dataset_ref: null`, writes nothing (no `adapter_task` row). The write body moved unchanged into `_persist`; release is `ok` after success, `error` if it raises (pure in-process I/O, no subprocess). `export_dataset` (read-only) is untouched.
- Estimate (not a measured peak): artifact bytes = UTF-8 canonical-JSON length x 1.25 + 4096; plus `CHECKPOINT_MARGIN = 256 KiB` for the checkpoint doc, receipt/history rows and SQLite WAL growth (real checkpoint < 8 KiB). No parameter lets a caller lower either figure.

## Verification (all commands from `C:/hive-work/cmp`, fixture tmp stores only, free space mocked)

- `python -m pytest tests/test_training_disk.py -q` -> 10 passed (success reservation/kinds/estimate/release ok; low disk refuses, no artifacts/checkpoint/trainer, lease `cancelled`, wake then trains; COLLECTING_DATA and lease refusal hold no disk; in-process error -> `error`; KeyboardInterrupt -> UNCERTAIN + lease settled; timeout; plan refused persists nothing then succeeds; plan persist error -> `error`).
- Combined: `tests/test_training_disk.py test_skill_specialist test_disk_admission test_work_order_disk test_executable_skills test_skills_integration test_optional_adapters` -> 57 passed, 6 failed. All 6 failures are in `tests/test_disk_admission.py` (root's in-progress core; e.g. `source_workflow.py:543 KeyError 'need_free_bytes'` while root edits accounting). They exercise none of my files; not modified or asserted. Existing ranker/skill/adapter suites (`test_skill_specialist`, `test_executable_skills`, `test_skills_integration`, `test_optional_adapters`) all pass. No broad suite, no canonical Store, no service/GPU/model.

## Limitations

- `observe_growth:false` is passed but the current `disk_admission._clean` drops it until root lands the field (harmless; reservation then charges the demand fully).
- Reservation path is `<Store>/artifacts`; SQLite metadata rows share that volume. Same-process re-entry with the same dataset version would reuse the reservation (`reused`); the lease refuses it first.
- No real-device/volume test; the free-space mock stands in for a full volume.

## Rollback

Revert `src/hive/skill_specialist.py` and `src/hive/adapter_learning.py` to HEAD (`git checkout 783cae8 -- <file>`) and delete `tests/test_training_disk.py` and this file; no data or Store state was created outside tmp fixtures.
