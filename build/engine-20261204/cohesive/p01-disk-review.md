# P01 disk admission — independent review receipt

Reviewer: Claude Opus 5.5 (`claude-opus-5-5`), fresh context, separate checker. No nested workers. Read-only on source. Nothing was staged, committed, restarted or published, and the live Store was not touched.
Checkout: `C:/hive-work/cmp`, git root confirmed, branch `build/prototype`, HEAD `783cae815a1ccd3f9ac36eb83a052790a1619624`, plus the uncommitted P01 patch. Review date: 2026-12-04.

## Reviewed file hashes (sha256). Acceptance is limited to these exact bytes.
| File | sha256 |
|---|---|
| src/hive/disk_admission.py (new) | 1af8a4fe6910f47bdcb313056a315bfe1a64908c326f1593a5ee91bf758d2c36 |
| tests/test_disk_admission.py (new) | f74d080e2d26a4e333808c0e3915f5ab492c83e6980638be744f99fc9453c65f |
| src/hive/source_workflow.py | f64fd40d47d626ea9bbde88c59036bfa4c7b97b0e3cf89618ca8db84912d1330 |
| src/hive/resource_leases.py | 26861e2cb1064088260fc6c958e1477f05883bcc70e3e03028a5c3d7c858a1a8 |
| `git diff` source_workflow.py + resource_leases.py | ece37ab5a455b019c5a8d882c47727aec0dde4cef652c5e7da7c3dc1adde90f6 |

`src/hive/work_orders.py` (c70349f2…) and `tests/test_work_order_disk.py` were already modified or added by the parent while I reviewed. I did NOT review them. Anything that changes the hashes above voids this receipt.

## Verdict
**Not accepted as final.** The core design is sound:
- It uses one canonical store and BEGIN IMMEDIATE.
- Refusal is per operation.
- Dead owners are held as UNCERTAIN, without `os.kill`.
- An outcome of `unknown` stays held.
- Fixture and live stores are kept separate.

One defect can stall the queue (F1). Two defects let it overcommit disk once more consumers arrive (F2, F3). F4 leaks a reservation and a job claim on an ordinary exception. All four reproduced (see Repros).

## Findings (severity · location · scenario · remedy)

**F1 — HIGH · liveness · `disk_admission.reserve` wake (`disk_admission.py:155`) + `source_workflow.next_runnable` (`source_workflow.py:989`)**
- The wake condition is `free >= need + held_at_refusal + reserve`. When another reservation settles having written less than it reserved, `held` drops but `free` does not rise. The job becomes admissible, yet `next_runnable` never returns it. It stays BLOCKED until free space happens to grow by the old held amount, or an operator runs it by hand.
- The refusal text promises "wake when a reservation settles", which does not happen.
- The worker's test 13 sidesteps this by calling `run_job` explicitly after the release.
- Repro R1 passes.
- Remedy: make the wake predicate re-evaluate admissibility, i.e. `free - current_held(volume) - reserve >= need`. Expose a read-only `DA.admissible(store, wake)` that uses `_held` without a write transaction. Alternatively, wake disk-blocked jobs whenever any disk reservation on that volume is released.

**F2 — MEDIUM (HIGH once work_orders/datasets share roots) · overcommit · `_remaining` / `_held` (`disk_admission.py:86-102`)**
- Growth is observed per path with no ownership. If two reservations have nested or equal paths, one owner's writes count as the other's growth.
- Repro R2: outer=500 reserved, nothing written; inner=400 reserved and written. A third reservation is admitted with `held == 100` while 500 is truly held, so 400 bytes are overcommitted.
- Source jobs use unique `base/<jid>` paths, so they are safe today. The parent is now wiring work_orders (Blender/media outputs often share an output root), and the API is advertised for datasets and checkpoints.
- Remedy: in `reserve`, refuse a demand whose path equals, contains or is contained by another ACTIVE reservation's path on the same volume, unless it is the same op. Alternatively, never credit growth to an overlapping path (hold in full).

**F3 — MEDIUM · overcommit · `tree_bytes` growth as a proxy for consumed space (`disk_admission.py:61-74, 91`)**
- (a) A same-volume rename or move into the reserved path counts as growth, although free space is unchanged. Repro R3: 1000 free, true hold 500, yet a 900 demand is admitted.
- (b) A subtree that was unreadable at baseline (AV or sharing lock, permission) and readable later inflates the observed growth.
- (c) Logical size is used where free space is measured in allocated clusters. This is conservative for holds, but understates the estimate for many small files.
- Remedy (cheapest): cap credited growth at `max(0, free_at_reserve - free_now)` for that volume. It cannot be fully attributed, but it bounds the error to real consumption. Alternatively, record the error count from `tree_bytes` and hold in full when the walk was partial at either time.

**F4 — MEDIUM · exception cleanup · `run_job` (`source_workflow.py:540-547`)**
- `_admit_disk` books the reservation. Then `_mut(... disk_lease)` and `jd.mkdir(...)` run OUTSIDE the `try/finally` that releases it.
- Any exception there leaves the reservation RESERVED under the live long-running supervisor pid. It is never released and never adoptable while that pid lives. Examples: PermissionError or an OSError for a full disk on an alternate root, or a sqlite busy error.
- The job is also left RUNNING, claimed by the live process, so `next_runnable` skips it. This is a regression: `mkdir` previously ran before `_claim`.
- Repro R6 passes.
- The same applies to non-DiskRefused errors raised inside `_admit_disk`: RL.Refused from canonical validation, an OSError from `volume_id`, or a ValueError from `_clean`. These leave the job RUNNING and claimed, with no park.
- Remedy: move `_mut` and `mkdir` inside the `try`. Catch `Exception` from `_admit_disk` and park it (kind `disk`, or `failed`).

**F5 — LOW-MEDIUM · stable re-entry mismatch · `reserve` (`disk_admission.py:140`)**
- The same live owner plus the same op_key returns the prior reservation (`reused=True`) whatever the new demands are, with a different path or a larger byte count. Repro R5: 10 is reused for a 5000 demand on another path, and 5000 exceeds free.
- In `run_job`, after F4 leaves a reservation behind, the next run in the same supervisor reuses it. `reserve_placed` can then return `base=default` while the reused reservation covers the alternate path.
- Remedy: reuse only when the cleaned demands are identical. Otherwise release and re-admit within the same transaction, or refuse with "demand changed".

**F6 — LOW · malformed demand · `_clean` (`disk_admission.py:105-113`)**
- `path=""` is accepted and becomes `abspath("")`, the process cwd. Repro R4 passes.
- A non-dict demand raises AttributeError, not the documented ValueError.
- `op_key` is unvalidated (None or non-str raises TypeError on key concatenation).
- Remedy: require a non-empty str or PathLike that is absolute, or normalised against an explicit base; type-check dict entries and `op_key`.

**F7 — LOW-MEDIUM · lock duration · `reserve` (`disk_admission.py:149, 160`)**
- `_held` walks EVERY active reservation's tree and calls `shutil.disk_usage`, all inside BEGIN IMMEDIATE on the CANONICAL store. That store is shared with every model lease.
- A large tree (Gradle or Android build dirs, a Blender cache) holds the SQLite write lock for seconds. Other writers have `timeout=30` and then fail with "database is locked".
- Remedy: compute the observations before BEGIN IMMEDIATE. Inside the transaction, re-read only the index and recompute if it changed. Or cap the walk (time or entries) and hold in full when the cap is hit.

**F8 — LOW · release outcome on BaseException · `run_job` finally (`source_workflow.py:557`)**
- On KeyboardInterrupt or SystemExit, `outcome` remains `"ok"`, so the hold is dropped while a check subprocess (a new process group) may survive the interrupt.
- Remedy: set `outcome="unknown"` by default and change it to `"ok"` or `"error"` only on known paths.

**F9 — LOW · estimate coverage · `_disk_demand` (`source_workflow.py:186-199`)**
- `assets` copies (`_prepare` line 258) are not estimated. These are arbitrary repo files and may be large media.
- A job dir with `baseline.json` present but `work/` missing re-archives the tree while only the margin is reserved.
- Store-side writes are never in the demand: artifacts, logs and WAL on the Store's volume. With a D: redirect, these still land on C:.
- The 64 MiB margin is unmeasured for Android builds; the worker acknowledges this.
- Remedy: add the summed asset sizes. Key the "fresh" estimate on `work/` plus `baseline.json`, not `baseline.json` alone. Add a small Store-volume demand.

**F10 — LOW · reporting · `summary` (`disk_admission.py:236`)**
- Volumes are keyed by drive-letter label, not by `st_dev`. A junction or mounted folder from C: to another volume therefore collides with C: and overwrites it.
- Admission itself correctly uses `st_dev`; Windows `os.stat` follows junctions.
- Remedy: key by volume id, with the label as a field.

Observations, not defects:
- Every disk BLOCKED park calls `_learn_failure`, which records an environment wait as a TOOL failure episode. This mirrors the existing `resource` behaviour, but it inflates failure statistics on low-disk days.
- A DiskRefused with `wake=None` (an op holding an UNCERTAIN or live hold) is never auto-woken, even after `confirm_released`. There is no operator CLI for `confirm_released`.

## Requirement clarity
- Prompt 01 asks for admission across temp, build, output, dataset, checkpoint and export. Only source jobs are gated. The dataset, checkpoint and export kinds have no consumers.
- Source-only integration cannot close the selected Blender work-order path. The parent owns that work and it is in progress in work_orders.py; I did not review it. F2 is the main risk for that wiring.
- The Store and evidence paths are preserved. Nothing deletes user files, and the source baseline is retained: rmtree only touches the job's own `work/`, `deliver/` and `verify/`, which is unchanged pre-existing behaviour.
- Windows liveness uses pid plus start token through `storage._lease_alive`, with no `os.kill(pid, 0)` on the nt path.

## Checks actually run
- Verified cwd, git root, branch and HEAD as above.
- `pytest tests/test_disk_admission.py -q -p no:cacheprovider`, with HIVE_RESOURCE_FIXTURE=1, PYTHONPATH=src;tests and a short scratch basetemp: **17 passed**. I did not re-run the worker's 48-test set or the wider set; their counts are the worker's claims.
- Independent repro file, outside the repo: `C:/Users/ianmy/AppData/Local/Temp/claude/0fa2f3b7e932577a/e9b7e9ae-87a8-4de0-91ee-58d5b3591f73/scratchpad/test_p01_repro.py` (sha256 6d22665f69f9dad57bfdcf3647fd2bc50d65c6796c491b757eea8ec93945407a). It uses the same environment and fixture stores with substituted volumes, and **6 passed**. Every test asserts the defective behaviour:
  - R1: F1 wake starvation.
  - R2: F2 nested overcommit.
  - R3: F3 rename-in overcommit.
  - R4: F6 empty path becomes cwd.
  - R5: F5 reuse ignores demand.
  - R6: F4 leaked reservation and claim.
  - After a fix, the matching test should fail or be inverted.
- No live Store, service control, model call, spend, full suite or evaluator input was used. Test artifacts are tiny and confined to scratch basetemp.

## Unresolved risk
- I did not test real concurrent multi-process reservations. I rely on BEGIN IMMEDIATE by reading the code; it is sound for live mode, while fixture stores are per caller by design.
- I did not test junction or mount-point free-space measurement on real volumes.
- I did not measure the estimate against a real Android or Blender job.
- The work_orders integration has not been reviewed.
- The resident_trial `TimedOut.pol` baseline failure has not been re-verified by me.
