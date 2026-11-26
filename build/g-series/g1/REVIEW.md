# G1 review: 626b2ec..fa24ddc (build/compounding)

Reviewer: independent, read-only. Targeted runs only (`--basetemp C:/t/rv`, `-p no:cacheprovider`, no bytecode writes).

## Verdict: BLOCK

The fix is small (finding 1, about 10 lines plus one test). The rest of the change is ACCEPT WITH FIXES quality: the contract, the v1/v2 reader, the signed v2 statement, recheck on every use and the generic g1 evaluator all hold up. The gate also holds. `tests/test_g1_fixture.py -k docker` passed both capabilities (2 passed, 66 s) with real containers, a real `python -I` evaluator process, signed admission and fresh-process reuse. I found no task literals in the added core lines.

## Findings (most severe first)

### 1. HIGH: the store record picks which evaluator runs on the host, and admission trusts its receipt (regression)
- Where: `src/hive/discovery.py:240-241` (`--suite` and `_launch(args, rec["frozen"]["evaluator"]["path"])`), `discovery.py:213` (`CC.ROOT / evaluator`, where an absolute path wins), and `scripts/hive_admission.py:125`, where the admission re-run calls `D._evaluate(rec, ...)` with the store record.
- Admission checks four things: that `frozen_sha` recomputes, the contract sha, the pin value, and the receipt fields. It never checks that `frozen.evaluator.path` or `frozen.evaluator.suite` equals the contract's evaluator. `receipt_problems` only compares the pin string that the evaluator writes itself.
- Scenario: a store writer writes an experiment record with `frozen.evaluator.path` set to an absolute path to a script inside the store. It recomputes `frozen_sha` and `exp_id` and copies in the real pin and contract sha. The operator then runs `hive_admission.py admit`. The script runs as `python -I` on the host, outside any container, with read access to `%USERPROFILE%/.hive-admission/admission_ed25519`. Its forged receipt and per-case hashes match, so the authority signs an arbitrary body.
- Proof of concept: `D._evaluate` with such a record ran a scratch script. The script wrote a side-effect file and its receipt was accepted as `PASS`.
- Before G1 the path was hard-coded as `EVAL_DIR/evaluate.py`. The design doc (§ Admission) says "the re-run uses the same evaluator path from the contract". No test covers this, because `_launch` is monkeypatched everywhere.
- Fix:
  - In `_evaluate`, take the evaluator path and the suite (`suite_ref` when `suite_arg` is set) from `contract_of(rec)["verification"]`, through `CC._rel`.
  - In `_recheck` and `_loop`, refuse when `fz["evaluator"]["path"]` or `fz["evaluator"].get("suite")` differs from the contract.
  - Make `fz["contract"]` mandatory for `hive-c3-frozen-v2` records. Today `if fz.get("contract")` (`hive_admission.py:113`, `discovery.py:304`) lets a writer strip the field and skip the contract-sha check.
  - Add a test that sets a foreign evaluator path and expects Refused.

### 2. MEDIUM: the planner's search grows exponentially and nothing caps it
- Where: `src/hive/goal_runner.py:185-197`.
- The dedupe key `frozenset(items)` includes the depth-numbered labels `step:sN`, so equivalent states do not merge. `O.load_policy()` (a file read) also runs once per enumerated branch (`:189`).
- Measured with the shipped type table, on an unsatisfiable goal with mixed file and folder inputs:

  | Inputs | Old planner | New planner |
  |---|---|---|
  | 5 | under 0.1 s | 3.8 s (12.5k policy reads) |
  | 6 | under 0.1 s | 10.2 s |
  | 7 | under 0.1 s | 23.7 s (66k reads) |

  A sweep up to the allowed 20 inputs did not finish in 600 s. The planner runs synchronously inside `run_goal`, so neither STOP nor the wall budget can interrupt it.
- Fix:
  - Move `load_policy()` out of the loop.
  - Key `seen` on (remaining `input:` refs, sorted multiset of produced types).
  - Add a global expansion cap that returns "no plan" when it is hit.

### 3. MEDIUM-LOW: the wall clamp does not cover verification
- Discovered steps: `goal_runner.py:376` hands `CC.verify` the `left` value computed before the container ran, so the verifier gets the full remaining budget again.
- Registry steps: `run_task` clamps only the container. `independent_verify` still has a fixed 60 s timeout (`operator_runtime.py:328`).
- Scenario: 100 s are left, the container uses 100 s, then the verifier hangs until it is killed. The goal ends 60 s past `wall_s`.
- Fix: pass an absolute monotonic deadline, and clamp each phase to `deadline - now`. Plumb the cap into `independent_verify`.

### 4. LOW: the Windows tree kill can silently fail open
- `experiment_compare.py:129` returns `AssignProcessToJobObject`'s result, and `bounded.py:47` ignores it. If assignment fails (for example access denied under a restrictive parent job), only the direct child is killed.
- There is no suspended start, so a child could spawn a process before it is assigned to the job. This is theoretical for `python -I` children (uncertain, not reproduced).
- The job handle leaks when `Popen` raises (`bounded.py:43`).
- When no job exists, `taskkill /T` after a normal exit cannot find orphans.
- Temp-file output does remove the pipe-hang class, and the grandchild-kill test passes.
- Fix: on a 0 return, raise or fall back to `taskkill /T` before waiting, and close the job in a `finally` that wraps `Popen`.

### 5. LOW: `_rel` lets rooted Windows paths escape the repo
- `capcontract.py:92`. `_rel("/Windows")` passes, and `ROOT / _rel(...)` resolves to `C:\Windows` (verified). The schema patterns allow a leading `/`.
- Contracts are reviewed (v2 ones are also signed), so the impact is small, but the guard claims to fail closed.
- Fix: `if q.anchor or ".." in q.parts`.

### 6. LOW: v1 statements depend on unsigned repo-contract fields
- `capcontract.normalize` (`:240`) takes `outputs.artifact_name` and `inputs.format` from the repo `contract.json`.
- A format change fails closed, because the c3 oracle asserts `json`.
- An `artifact_name` change silently renames the export. `report.json` is allowed by the pattern and is then overwritten by the report (`goal_runner.py:384`).
- One invalid contract makes `contracts()` raise, which disables every v1 capability and all discovery. This fails closed, but across capabilities.
- Fix: reject `report.json` in `validate`, and pin the v1-synthesized fields by a recorded contract sha.

### 7. LOW and pre-existing: plan shape changed, and an ordered-input bug
- With an admitted capability and two folders, the plan changes from `snapshot,snapshot,convert,convert,diff` to `snapshot,convert,snapshot,convert,diff`. The meaning is the same but the plan JSON differs. `test_existing_plans_byte_identical` covers no folder inputs.
- Pre-existing, in both the old and new planner: inputs `[folder, file]` feed the ordered `inventory-diff` as `[input1, input0]`, so before and after are swapped. Outputs are appended in the order they are produced.

## Test edits (`git diff 626b2ec fa24ddc -- tests/`)
I found no weakening. The edits are mechanical:
- `evaluator_pin` became a `CC.pin` patch.
- Field asserts now use the v2 statement fields.
- The fake `_launch` signature changed.
- One extra ambiguity case was added.
- `capability_inventory` was renamed to `capability_catalog` in gap records. The rename has no reader and seems to exist only to pass the literal scan. Old records keep the old key.

## Re-check 456873b (fa24ddc..456873b)

I ran non-Docker targeted tests only. `test_g1_fix`, `test_capcontract`, `test_bounded` (without the container test), `test_goal_runner`, `test_capability_admission` and `test_discovery`: 132 passed. The Docker-backed tests were deselected.

### Verdict: ACCEPT WITH FIXES
The trust-boundary hole is closed. One new functional regression (N1) needs a small fix. No further re-review is needed if N1 gets the fix below plus a test.

| # | Status | Evidence |
|---|---|---|
| 1 | FIXED | I re-ran the proof of concept with the real `_launch` against four planted records: a v2 absolute path, a v1-downgraded record with no contract, a planted g1 suite, and a rooted path. Each was tried through `_evaluate` (`candidate` and `admission_rerun`) and through `hive_admission._recheck`. All 12 were Refused ("frozen evaluator path or suite differs from the contract") and nothing ran on the host. The evaluator path and suite now come only from the contract, with `_rel` and a `resolve()` check. Residual (low): a writer can relabel a record as `hive-c3-frozen-v1` and drop `contract`. That skips only the contract-sha binding: the evaluator, suite and pin stay bound to the repo contract. |
| 2 | FIXED for speed, see N1 | `load_policy` is read once and dedupe is label-insensitive. Unsatisfiable goals now take 0.01 s at 5 inputs, 0.02 s at 7 and 0.09 s at 20 (were 3.8 s, 23.7 s and over 600 s). |
| 3 | FIXED | One absolute deadline per goal. The container run and the verifier, for both discovered and registry steps, are each clamped with a fresh `left()`. The remaining overrun is at most about 1 s per phase, from the `max(1, ...)` floor. |
| 4 | FIXED | The assignment result is checked: a failure kills the tree via `taskkill /T` and raises OSError. The job handle is closed when `Popen` raises. The suspended-start race is documented as a ponytail ceiling (accepted). |
| 5 | FIXED | `q.anchor` is now checked. Tested with `/Windows`, `C:/x`, `\Windows\x`, `a/../b` and `../x`. |
| 6 | FIXED, residual | `report.json`, `sN.*`, `.` and `..` are reserved, and colliding names are refused. A bad contract now disables only itself. Residual (low): v1 `artifact_name`/`format` remain unsigned repo fields. Also, `contract_for_gap` now silently falls through to the next matching contract when the first one is invalid. |
| 7 | FIXED | n-ary takes are sorted by user input position, so `[folder, file]` reaches `inventory-diff` as `[0, 1]`. Side effect: `merge` input order in plans changes for mixed folder/file goals. That is semantically harmless, but replay task ids change. |

### N1 (MEDIUM, new): `MAX_EXPANSIONS = 300` drops plans the pre-G1 planner found
- Where: `src/hive/goal_runner.py:150,183-186`.
- Reproduced with real `eligible_caps` from an imported bundle (`convert`, `merge`, `snapshot`):
  - `group_summary` from 4 files plus 3 folders: the old planner gives `snapshot x3, merge`. The new one gives no plan, with reason "planner expansion limit (300) reached".
  - 2 files plus 4 folders: the same.
- A sweep over n ≤ 20 inputs with ≤ 5 folders found 324 configurations that the old planner solved and the new one refuses. Such goals now end UNRESOLVED.
- `test_existing_plans_byte_identical` has no case with 3 or more folders.
- Fix: run the old first-match BFS first (cheap, keeping every old plan, with the new user-order sort for n-ary ops). Enumerate under the cap only when it finds nothing. Add a test for 4 files plus 3 folders.

### Test diff (fa24ddc..456873b)
- No assertion was weakened.
- `test_goal_runner` restores the pre-G1 gap key `capability_inventory`.
- Nit: `test_capcontract.TASK` was narrowed from `inventory` to `inventory[-_](?:diff|file)` only to admit that key. It now also misses tokens like `INVENTORY_SCHEMA` and `inventory-snapshot`. Prefer an exact allowlist for `capability_inventory`.
- The new `test_g1_fix.py` uses the real `_launch` for the planted-evaluator proof. Its admission test mocks `_launch` only to show the refusal comes first.
