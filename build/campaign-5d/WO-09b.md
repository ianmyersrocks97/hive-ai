# WO-09b: fix the R-04 review defects (sleep-cycle promotion + gap fallback)

Campaign c5d-20261128. Worktree `C:/hive-work/c5d-w06`, branch `build/c5d-s2` @ baa873c. Do NOT touch `C:/hive-work/cmp`. Owner: builder worker. Review verdict: CHANGES REQUIRED. Each defect gets the smallest fix and a test that fails before the fix.

1. **High (`src/hive/maintenance.py` ~276).** `promote` reads `fz["contract"]` and only catches `Refused`. An old-format experiment record (no `frozen.contract`; e.g. copies of `build/c-series/c3-run`, `c4-run`, `c6-run/store`) raises KeyError and aborts **every** cycle.
   - Fix: derive the capability with `D.contract_of(x)` (or skip records with no `frozen.contract`) inside a guard catching Refused/KeyError/TypeError.
   - Guard each experiment so one bad record can never abort the cycle.
   - Test with an old-format record. You may copy a real one from `C:/hive-work/cmp/build/c-series/c3-run` read-only into a tmp store.
2. **Medium: "once" must be crash-safe and concurrency-safe.**
   - Inside `D._txn`, write a placeholder improvement record (state ATTEMPTING, with pid and time) **before** calling `admit`. Skip any experiment that already has one.
   - On the next cycle, finish a leftover ATTEMPTING placeholder from the chain: an admit event for that exp means ADMITTED and the record is written; otherwise mark it ADMISSION_UNKNOWN for the operator. Never re-admit.
   - Catch all exceptions around `admit` and the record write.
   - Tests: a crash after admit, before the record; two concurrent `run_cycle` calls (two processes or threads) admit at most once.
3. **Medium (`src/hive/goal_runner.py` ~536).** The fallback must return a gap only when a repo contract's slots match it (`CC.contract_for_gap(sig)` or the existing equivalent); otherwise return None, as before. Add a differential test: for the existing planner test goals, old and new `missing_step` agree wherever the old code returned a gap or None.
4. **Medium-low: narrow `promote` to:**
   - experiments not opened by `acq_run` (the acquisition driver waits for the key holder on purpose);
   - experiments with at least one motivating **supervisor job** recorded on the gap;
   - experiments opened after promotion was enabled: store the enable time once in kv (`maintenance/promote_enabled_at`) at the first cycle, and only take experiments with `opened_at` after it.
   - Tests for each.
5. **Low: preflight.** Before `admit`, check that the default key file exists, ssh-keygen is available and the container runtime answers (reuse the existing checks in `capability_registry` / isolation). If any fails, record PREFLIGHT_FAILED, which is retryable next cycle, instead of spending the single attempt.
6. **Low.** Cap the fallback's partial plan by `max_steps`. Keep the promotion list in the cycle result even when the cycle later yields. Derive `change_type` from the gap (composition if the contract has more than one input type, else "new capability").

## Tests
Run the new and changed tests plus `tests/test_change_impact_route.py tests/test_maintenance.py tests/test_goal_runner.py tests/test_p_site_planner.py tests/test_release_pair_plan.py tests/test_g3_planner.py tests/test_p_planner.py tests/test_discovery.py tests/test_p_dev_split.py` in the worktree.

## Limits
- At most 90 min. `PYTHONPATH=C:/hive-work/c5d-w06/src`, `--basetemp C:/hive-work/tmp/c5d-w09b`. Delete it, and `C:/hive-work/c5d-w06/.hive`, by absolute path at the end.
- No model calls, no commits, no suite or evaluator edits. LF endings.

## Hand back (≤600 tokens)
Per defect: the fix and its test, then the counts.
