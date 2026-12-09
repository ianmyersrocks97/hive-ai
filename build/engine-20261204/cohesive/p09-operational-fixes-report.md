# P09 operational learning: review-directed fixes (B1-B4, S1-S6) + supervisor seam

Implementer: Claude Sonnet 5.5 (bounded review-directed fix, subscription, no paid API). This is **not** an independent review of its own fix: the parent integrates and reviews.
Repo `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`, dirty P08/P09 tree preserved.
Owned files only: `src/hive/operational_learning.py`, `tests/test_operational_learning.py`, this report. No change to `supervisor.py`, `maintenance.py`, the canonical hypothesis/contract/acceptance, or any runtime/control/registration record.
No model inference or training, no brain, no private held source, media or TV input, no installs/downloads.

## Final hashes
| file | sha256 |
|---|---|
| src/hive/operational_learning.py | 520d52d9f79f7d05827d90e0b5b458979b12a102f8c2e38b0e98ce6a18a5f2b0 (was 3a9630b2…) |
| tests/test_operational_learning.py | 576ff32a62a9176c37e3d30f58ced07d8707faf380729b94b01d17ee0cc1a029 (was da24e418…) |
| tests/test_operational_supervisor.py (parent, run unchanged) | c3c1515a5009998e49881b628e03d4f336e900cc8ace89deb5370dc97c2b6bef |
| src/hive/supervisor.py (parent, unchanged by me) | 93ce28b5f4d084bc42d3ea394ebc2ead75e3c1dda023b2e973153ccec3e5f492 |
| src/hive/maintenance.py (unchanged) | fdc1b75e8606d1968c1f4a41f8ee42361f14c2d5af17ce3945a5b84aee97d34d |
| `_observed()` body (lines 49-59), sha256 of those lines | 5ab99cc3f00bd265f1d9914cb09dce5ecd4b83967c70138080ea768d20e31726, identical before and after |

## Write admission
Coordinator hold `dk-bb2e4055a3ec` was read through `executable_skills.ReadOnlyStore` (explicit `close()`) twice, before the test runs and again before writing this report: state RESERVED, pid 21792, token `134410452943140077`, equal to the live `storage._start_token(21792)`.
Every test run used the admitted runner `p09-operational-run-tests.py` with `P09_TESTS` set explicitly. The runner took its own scratch+canonical-growth reservation and released it after the child exited.
`python` was Python311, `-B -X utf8`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=C:/hive-work/cmp/src`, and the runner passes `-p no:cacheprovider`.

## Test runs (every attempt is retained, nothing cleaned up)
| run | reservation | files | result | log dir under C:/hive-work/p09-checks/ |
|---|---|---|---|---|
| 1 focused | dk-55ba25b27e04 RELEASED | test_operational_learning.py (38) + parent's test_operational_supervisor.py (5) | **43 passed** | operational-20261206T082402 |
| 2 regression | dk-ab267b3f9894 RELEASED | tests/test_maintenance.py + tests/test_learning_maintenance.py | **43 passed** | operational-20261206T082427 |
| 3 mutation check | dk-769d307e67a7 RELEASED | test_operational_learning.py against deliberately broken source | **6 failed, 32 passed** (expected) | operational-20261206T082457 |

Run 3 temporarily broke four fixes: `_cand_refs` re-including source_refs (B3), `_delivered_ok` always true (S6), `_quarantine` re-raising (B2), and the S1 older-repeat rule disabled. The new tests that failed were: `b2_poisoned_records…`, `b2_a_raising_submit…`, `b2_transient_storage_errors…`, `b3_candidate_must_carry_both…`, `s1_a_successor_needs_evidence…`, `s6_a_rollback_retires…`.
The mutations were then reversed. One reversal left a one-space typo (`dl =((`), which I fixed. The final source hash is the same 520d52d9… that run 1 tested, so the shipped file is the tested file.
Run 3's pass/fail line is the proof the new tests bite. It is not a product result.

## What changed (review item -> behaviour)
- **B1** `_observed` is untouched. New `_facts(job, observed)` gives attempts = max(raw attempts, `propose#N` steps, `usage.calls`) and a `reason_head` (text after `Class:`, hex ids and digits masked, 60 chars; whole first line when there is no `Class:` prefix). `_signature(o, n, head)` includes `reason_head` and `zero_attempts: n == 0`. `_diagnose(o, n)` uses the corrected count. Register and observe both use them. A different RuntimeError reason is a different signature.
- **B2** `run_unit` never raises. Observe: a per-job try/except writes `oplearn/bad/<job>` (error, time), the job is excluded from `_unobserved`, and the other jobs are observed in the same transaction. An observe-level failure returns `did_work False, NEEDS_INPUT`. Any other unit: the hypothesis moves to the new final state `RUNTIME_REFUSED` with the exception text kept in history. A corrupt or missing state record is replaced by a RUNTIME_REFUSED record that keeps the old value as `corrupt_state`.
  - `sqlite3.Error` and `OSError` are retried `TRANSIENT_LIMIT = 3` times via `transient_errors` before quarantine, so one lock error does not burn a hypothesis.
  - `units()` turns a record that raises in its predicate into an `oplearn_inspect` unit, which re-raises into quarantine. `_unobserved` tolerates malformed obs/job records.
  - Tamper at watch/evaluate now goes to REGISTRATION_TAMPERED instead of raising. Malformed delivery evidence (`changed_files`/`checks`) becomes CANDIDATE_FAILED.
  - `tick` no longer returns on the first unit: it continues past a unit that did no work and returns the first that worked or yielded, else the first blocked/no-work result. Otherwise a no-work unit could block the units behind it in `tick`.
- **B3** `_cand_refs` is candidate_ref + output_refs only. Both evidence and manifest refs must be there (`exact <= refs`).
- **B4** Register content-verifies `evaluator_path` against `evaluator_sha256`. `evaluator_path` is now **required**, which is stricter than the review patch; the canonical acceptance has it. Attach requires the comparison evaluator to have a path equal to the registered one (normcase+realpath) and re-hashes the registered file, so changed content is refused.
- **S1** A successor must cite the head's own candidate job, a job whose signature differs from every family evidence signature (recomputed under the current rule, so legacy stored signatures cannot be bypassed), or a job with `created_at` strictly after the head's `registered_at`. Older repeats are refused.
- **S2** `status` shows per hypothesis `job{state, desired_state, blocker_kind, blocker_reason, next_action, parked}`, `runtime_error`, and `quarantined_jobs`.
- **S3** Register refuses `contract.resident_context`.
- **S4** Producer separation (`_producers`) covers author, backend, harness model, harness route and the episode's models, at register and at attach. See the risk below for the priority claim.
- **S5** Just before `SW.submit`, an existing job without our submission key gives OWNERSHIP_CONFLICT. After submit, a job whose `created_at` is earlier than our `claimed_at` also gives OWNERSHIP_CONFLICT. See the residual window below.
- **S6** Evidence must be a terminal, non-DELIVERED job. Attach and evaluate re-check that the job is still DELIVERED with the recorded receipt refs. Otherwise the hypothesis becomes CANDIDATE_FAILED (retained), and attach also raises Refused.
- **Seam** `actionable(s)` takes a caller-owned Store and does plain key reads only. It has no RunStates, no transaction, no open/close, and no observation scan, and is tested inside the caller's own `BEGIN IMMEDIATE`. `units(root, observe=True)` and `tick(root, ctx=None, observe=True)` exist so the parent can `tick(observe=False)`. Submit units now have `need=(0,0,0)`; the fake `(0,0,30)` gate is gone.

## Existing tests I had to change (and why)
- `test_interrupted_submit_resumes_without_duplicates`: a dying process is now a `BaseException` subclass, because an ordinary `RuntimeError` is now quarantined by design.
- `test_foreground_pause_and_resource_rules_skip_without_writing`: the real submit unit needs no lease, so the LOCAL_RESOURCE_LIMIT assertion now uses a patched unit that still declares a need, plus a check that no real unit declares one.
- `test_repeat_defect_is_coalesced…`: its `_diagnose` monkeypatch takes `(o, n)`.

## Deviations
- Early text-edit helpers and two read-only `python -c` lookups used bare `python` (system 3.12) instead of the Python311 -B invocation, and one probe of `python3 --version`. They only read or wrote the two owned text files, or printed version/JSON, and ran no hive code.
- **Unexplained bytecode:** `src/hive/__pycache__/{checkpoint_manager,model_registry,m2_model}.cpython-311.pyc` were written at 08:24:28 and `resource_leases.cpython-311.pyc` at 08:24:40, inside the window of run 2 (maintenance suites, started about 08:24:27). Every run I made used `-B`, `PYTHONDONTWRITEBYTECODE=1` and the runner's `-p no:cacheprovider`. Run 1 left none; run 3 is not what wrote them. I cannot say whether run 2, which executes `test_maintenance.py` (it has a `mklink`/subprocess test), or another process wrote them. I did **not** delete them, per "no cleanup". Treat the `.pyc` rule as possibly violated by run 2 and look at it.
- `evaluator_path` made mandatory at register (stricter than the review's patch).

## Remaining risk
- **S5 not fully closable here.** A foreign actor creating the exact job in the microseconds between my pre-submit check and `SW.submit`'s own transaction would still be adopted. Closing it needs `SW.submit` to report whether it created the job, which is outside my files.
- **S4 priority claim:** I did not change dispatch. For the registered t3-claude route, `background` still only changes the m2 lease category, so the candidate is not low-priority; the report text that claims otherwise should not be relied on.
- A `RUNTIME_REFUSED` hypothesis is final, but a successor must still satisfy S1. A refused submit leaves no candidate job, so the successor needs a different defect or a newer failed job; this is correct for old-repeat evidence but may surprise the operator.
- The `attempts` key in `evidence.expect` still compares the raw (legacy) value, as registered. I added no `proposals` expect key.
- No test touched the canonical Store, and nothing was run against it. B1 behaviour on the 13 real canonical failed jobs is argued from the review's read-only scan and the fixture, not reproduced.
- Run 2 and run 3 re-ran suites I did not modify. Run 1's supervisor tests pass against my API, but the parent's wider supervisor suite has not been run by me.
