# WO-03b: fix the R-01 review defects (qualification gate + sleep cycle)

Campaign c5d-20261128. Checkout C:/hive-work/cmp @ 0b0c67a. Owner: builder worker. Review report: the defects below (R-01, verdict BLOCK). Fix each with the smallest change and one test that fails before the fix.

1. **HIGH: pin the qualification set outside the store.**
   - Add a committed repo file `configs/qualification_pins.json` `{"schema":"hive-qualification-pins-v1","pins":{"site.ref-extract":["ecc1b0fd9c1bc026a2802d097c3f2fd995471e470ca188a68934ce49e133ad09"]}}`. The repo is a trust root, like `configs/admission_signers`; never put it in the contract (contract sha changes would invalidate admissions).
   - `maintenance register-qualification`, `discovery.open_improvement(qualification=…)` and `hive_admission._qualification_recheck` must all refuse a set_sha that is not pinned for that capability.
2. **MEDIUM:** `qualification_gate` refuses, rather than treating as "passed nothing", when the previous-version qualification receipt has a run_error. The experiment ends with a clear reason and no admission.
3. **MEDIUM:** every extra dev case's `expected` must equal `oracle.expected(env)`.
   - Check at registration (already computed there) and again in the authority (`_chain_and_improvement`, which already loads the oracle).
   - Keep `discovery.py` free of oracle and `cases.json` reads: `test_proposer_inputs_contain_no_private_bytes` must stay green. If discovery needs the check, use the existing `hive_admission.py` subprocess helper pattern.
4. **MEDIUM-LOW:** `maintenance` cleanup must refuse unless `tmp.resolve()` is inside `store_root.resolve()`. Windows junctions are not symlinks. Use the reviewer's proof: `C:/Users/ianmy/AppData/Local/Temp/claude/0fa2f3b7e932577a/1a18e7c2-46c8-473b-81ec-c7f491c43337/scratchpad/test_r01_cleanup_junction.py`, and fold it into `tests/test_maintenance.py`.
5. **LOW:** the authority must evaluate a temp copy of the exact verified body bytes, or assert that each re-run receipt's `candidate_sha256` equals the hash it verified (the new qualification re-runs and the existing re-run).
6. **LOW:** count today's model-using improvement experiments from `D.experiments` (improve experiments opened in the current campaign day) inside one store transaction with the decision, instead of a separate counter. Document that this is per store; the global cap is the campaign attempt ledger.
7. **LOW:**
   - Before the previous-version qualification run, stop with a resumable INTERRUPTED if less than 120 s of wall budget is left (the authority uses 120 s).
   - In `run_cycle`, if the target has a non-terminal improvement experiment, resume it (`run_experiment`) instead of opening a new one or burning a day slot.
8. **NIT:**
   - `run-once` re-checks the queue before the experiment (live check, not a stale snapshot).
   - `register_devcases` validates the capability before writing any artifact.

## Files
`src/hive/discovery.py`, `scripts/hive_admission.py`, `src/hive/maintenance.py`, `src/hive/cli.py` (maintenance only), `configs/qualification_pins.json` (new), `tests/test_improve_qualification.py`, `tests/test_maintenance.py`.

Do NOT touch `evaluator/**`, `capabilities/**`, `configs/admission_signers`, `m2_model.py`, `supervisor.py`, or the image work in `build/campaign-5d/image/`.

## Limits
- At most 90 min.
- Run the two new test files, plus `tests/test_p_improve.py tests/test_capability_admission.py tests/test_discovery.py tests/test_operator_authored.py tests/test_authored_derived_env.py` and the private-bytes test. Use `PYTHONPATH=src` and `--basetemp D:/tmp/c5d-w03b`, and delete it at the end.
- No full suite (one runs in C:/hive-work/g1run, so stay out). No model calls, no commits. LF endings. Never kill by image name.

## Hand back (≤600 tokens)
Per defect: fix and test name, then the test counts and anything not fixed.
