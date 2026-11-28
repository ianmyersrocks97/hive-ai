# WO-06b: fix the R-02 review defects (upgrade path) in worktree c5d-w06

Campaign c5d-20261128. Worktree `C:/hive-work/c5d-w06`, branch `build/c5d-s2` @ 54aa168. Do NOT touch `C:/hive-work/cmp`. Owner: builder worker. Review verdict was BLOCK. The reviewer's failing repro tests are in `C:/Users/ianmy/AppData/Local/Temp/claude/0fa2f3b7e932577a/1a18e7c2-46c8-473b-81ec-c7f491c43337/scratchpad/r02/` (`test_r02_h1.py`, `test_r02_count.py`). Fold them into the repo tests.

1. **Important: DAG planning with a two-input resolve.**
   - With resolve v2 (inputs raw_reference_table + site_pages) active, H1 (pages + manifest → broken_ref_report) and the raw-folder job (pack-manifest, pack-pages, extract, resolve, check) plan to `[]`.
   - Cause (`goal_runner.py` ~356/363/365): a produced output may be used once; an item may not be taken together with something derived from it; a typed-slot op may not re-bind an input it already took.
   - Make the smallest planner change that allows **fan-out of one produced item to several consumers** (site_pages → extract and resolve), and allows a typed-slot op to take an item together with an item derived from it. Keep the planner's search bounds (max_steps 6, container runs 6) and its choice ordering.
   - Tests:
     - with v2 active, H1 and the folder job plan the expected 5-op chain;
     - with v1 active, plans are byte-identical to before. Compare `plan_goal` output on a fixed store from 54aa168 for the existing planner tests.
     - `tests/test_p_site_planner.py` and `tests/test_release_pair_plan.py` stay green.
2. **Important: the per-base-version experiment counter must not reset on a contract move.** Count improvement experiments (and check for an open one) across **all** `experiments(store)` with the same `improve.cap_id` and `base_version`, whatever the gap. Use the reviewer's `test_r02_count.py`.
3. **Plausible livelock:**
   - `maintenance._pending` must only resume an experiment of the same kind (qualified vs upgrade) whose frozen contract sha matches what that kind needs.
   - A `check_frozen` failure on resume ends in a **terminal** state (e.g. REJECTED with reason "frozen contract no longer current"), not INTERRUPTED.
4. **Minor:** the `contract_upgrade` objective is accepted only when the record carries `improve.upgrade`, at open and in the `_loop` re-validation. The plain `--objective` path refuses it.
5. **Minor: feedback validation.**
   - Require the job to be COMPLETE and verified, with the capability in its `selected_recipe`.
   - On a repeat, return `{"duplicate": true}` and store nothing.
   - Do not read files for `--evidence`: store the text as given, capped at 2000 characters, plus the path string if one is given.
6. **Low:** `_revoked_iface` uses the pinned version's interface, not the newest admitted one.
7. **Nit:** an upgrade's old-version baseline must not treat an infrastructure error (Docker down, OSError, RuntimeError) as "fails every case". It should end INTERRUPTED and resumable, as other container errors do. Also fix the `_authored_gap` stale `input_types`.

## Also, because the sleep cycle upgrades automatically
Before admitting an **upgrade**, the authority (or the improve path, just before admission) must check that every `held_out_workflows` entry in `configs/capability_types.json` naming this capability still plans with the candidate's interface. If one does not, refuse with the reason. Add a test.

## Limits
- At most 2 h. Run the new and changed tests plus `tests/test_contract_upgrade.py tests/test_p_site_planner.py tests/test_release_pair_plan.py tests/test_goal_runner.py tests/test_maintenance.py tests/test_supervisor.py tests/test_improve_qualification.py tests/test_capability_admission.py tests/test_discovery.py` in the worktree.
- `PYTHONPATH=C:/hive-work/c5d-w06/src`, `--basetemp C:/hive-work/tmp/c5d-w06b` (delete it at the end). If tests create `C:/hive-work/c5d-w06/.hive`, delete it at the end by absolute path.
- No full suite, no model calls, no commits. Normalise changed files to LF. Never kill by image name.

## Hand back (≤700 tokens)
Per defect: fix + test, plus counts and the planner change described exactly.
