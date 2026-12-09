# P09 operational loop: independent re-review (after the B1–B4 / S1–S6 fixes)

Verdict: **PASS_SCOPED**. The code is safe for the intended controlled run: set `maintenance_hold`, unpause, let the runtime submit, run the ordinary source job, watch, then stay idle. None of the prior blockers is still open, and I found no new blockers. One medium and two low concerns are listed below for fixing before any wider, multi-hypothesis use.

Reviewer: Claude Opus 5.5, independent, read-only. The first shell action verified:
- cwd `C:/hive-work/cmp`, git root `C:/hive-work/cmp`, branch `build/prototype`
- HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`; the accepted dirty P08/P09 tree is left as is

Constraints held:
- I made no edits and ran no tests, model calls or probes. I read nothing held or private.
- I made no supervisor or process control call.
- The canonical `C:/hive-work/demo/c5d` was read only through `ReadOnlyStore`, with an explicit `db.close()`.
- Python was always the explicit Python311 with `-B -X utf8`, `PYTHONDONTWRITEBYTECODE=1` and `PYTHONPATH=C:/hive-work/cmp/src`. No new `.pyc` appeared under src or tests.

Write admission: before writing this report I confirmed that `resources/disk/dk-bb2e4055a3ec` is RESERVED with pid 21792 and token 134410452943140077, and that this token equals `resource_leases._start_token(21792)`.

The root's final affected run is not mine. I took its result as reported: 61 passed, rc 0, disk `dk-d0a3bcc487b4` RELEASED, log at `C:/hive-work/p09-checks/operational-20261206T083409/pytest.log`. I checked that the log tail says `61 passed in 35.08s`.

## Reviewed files (hashed before the review and re-hashed after: all unchanged)
| file | sha256 |
|---|---|
| src/hive/operational_learning.py | 2347ff27305218fddd5060169471f544bbd0bee205393e736a68ebb78c44eb24 |
| src/hive/source_workflow.py (`submit` only) | 83a6c718a26be2be9ee514361fa2f0c3e316ae3813a11958cd40ae01967421e5 |
| src/hive/supervisor.py | 93ce28b5f4d084bc42d3ea394ebc2ead75e3c1dda023b2e973153ccec3e5f492 |
| cohesive/p09-supervisor-before.py | e103f5a04bcc5e977382f47b892860b4e95d08132899a37deb1dba05cf755239 |
| src/hive/maintenance.py (OL hooks) | fdc1b75e8606d1968c1f4a41f8ee42361f14c2d5af17ce3945a5b84aee97d34d |
| tests/test_operational_learning.py | c5ad77d89885169b3d3de1a43ac16df959a2fe08d672431a02266273f9add332 |
| tests/test_operational_supervisor.py | c3c1515a5009998e49881b628e03d4f336e900cc8ace89deb5370dc97c2b6bef |
| prior review md / json, fixes report, supervisor-change.json | f1d86a24… / 7bb0d186… / 00090bf3… / 2274263d… |

## Verified
- **`_observed` is byte-compatible.** Lines 47–57 hash to 5ab99cc3…. The `_observed` block in the registered base asset (`p09-source-base-assets/src/hive/operational_learning.py`, sha 3a9630b2…) hashes to the same value.
  - On the canonical store, `sha(_json(_observed(sj-1ac6d27be306)))` equals the registered `evidence_sha256`, and `_load(ol-a3c9433a43001d4a)` verifies.
  - So the first submit will not go EVIDENCE_REFUSED or REGISTRATION_TAMPERED.
- **Root's `SW.submit(exclusive_intent=True)` closes the S5 race in one transaction.** All of the following happen inside SW's own `BEGIN IMMEDIATE`:
  - An existing job without our intent raises `SubmissionConflict`.
  - A recorded intent that names a different or missing job also raises `SubmissionConflict`.
  - Our own recorded intent resumes the job, which keeps crash resume idempotent.
  - Without `exclusive_intent` the behaviour matches the previous `intent_id` path.
  - OL maps `SubmissionConflict` to OWNERSHIP_CONFLICT. `test_s5_foreign_submit_in_the_final_race_window…` and `test_exclusive_source_intent…` cover this.
  - `created_at` and `claimed_at` both come from `O._now()` (ISO, seconds), so the predates check compares like with like.
- **No nested Store or RunStates transaction:**
  - `_do_submit` closes its Store before `SW.submit` opens its own.
  - `_quarantine` opens a Store only after the failing unit's Store has closed (finally blocks run before the `except`).
  - `_txn` rolls back on exception.
  - `actionable` does plain key reads on the borrowed `self.s`. The supervisor connection is autocommit and is not inside a transaction when `tick` opens its own connections.
  - `_eval_key` is only called outside transactions.
  - Supervisor `_maintenance` runs the cycle, including `OL.units` in `_skill_units`, after its numbering transaction closes.
- **No unit starvation and no busy loop:**
  - `run_unit` never raises.
  - `tick` continues past units that did no work.
  - Quarantine leaves LIVE states. A quarantine it cannot record returns `did_work=False`.
  - Every `did_work=True` path changes state (or sets `eval_key`), so the supervisor's `"maintenance"` return without sleep cannot repeat on the same state.
  - Yield and resource refusal fall through to hold → idle → sleep. A supervisor-level exception is recorded once per distinct message.
- **Exactly two delivery refs and evaluator content:**
  - `_cand_refs` is candidate_ref plus output_refs only, and the candidate must carry both `exact <= refs`.
  - Register content-hashes a required `evaluator_path`.
  - Attach requires the same normcase/realpath path and re-hashes the file.
  - `_delivered_ok` re-checks DELIVERED and the receipt refs at attach and at evaluate.
  - On canonical, the evaluator file hash equals the registered one, and the evaluator identity is not in the producers set {claude-sonnet-5-5, p09-runtime-hypothesis-registration, t3-claude}.
- **History is append-only and submit is runtime-owned:**
  - Every transition goes through `_move`, which appends to history.
  - Supersession keeps the old records.
  - Corrupt state is replaced, but the old value is kept in `corrupt_state`.
  - The intent is `oplearn:<hid>` and the job is queued under `RL.background_work()`.
- **Supervisor diff against the before-copy** is exactly `_operational_cycle()` plus the `maintenance_hold` check, placed after the side-task drain and before `maintenance_due`. Pause, STOP, foreground jobs, orders and side tasks all still come first.
- **Canonical pre-run state (read-only):**
  - IDX = [ol-a3c9433a43001d4a], state REGISTERED (1 history entry), and `actionable` returns it.
  - The expected job `sj-8f1bf11ee1ac` does not exist, so there will be no OWNERSHIP_CONFLICT.
  - There is no intent key yet. `invoked_skill_id` is null, so `_hydrate` is the identity and expected == submitted.
  - `resident_context` is null and the harness is t3-claude / claude-sonnet-5-5.
  - Control is pause=True. There are no runnable source jobs, 0 OBS/BAD records, and no operational-errors or operational-last records.

## Findings
**Blockers:** none.

**M1 (medium, not reachable in the scoped run).** The supervisor's `OL.tick(observe=False)` runs every unit kind, including `oplearn_evaluate` and `oplearn_inspect`, sorted by tier and id. `actionable` only checks submit and watch, so once any submit or watch is ready, the supervisor cycle can run another hypothesis's `SP.evaluate` and write its result artifact.
- That contradicts the "evaluate only by the parent's explicit tick" design.
- It is unreachable now because canonical holds a single hypothesis.
- Fix: add a `kinds` filter, e.g. `units(store_root, observe=True, kinds=None)` / `tick(..., kinds=None)`, and call `OL.tick(self.root, ctx, observe=False, kinds=("oplearn_submit", "oplearn_watch"))` from `_operational_cycle`.

**L1 (low).** If `SW.submit` succeeds and a later step in `_do_submit` raises, the queued job runs unwatched. The later step is either the job-id mismatch or a storage error in the final SUBMITTED transaction. `_quarantine` then moves the hypothesis to RUNTIME_REFUSED, with only `expected_job_id` recorded and no `job_id`.
- The S1 own-candidate check (`jid == hs.get("job_id")`) then cannot cite that job.
- On canonical the job-id mismatch path is impossible (identity hydrate). Storage errors only happen beyond the 30 s busy timeout.
- Fix: in `_quarantine`, when `task/submission/<intent>` exists, record `job_id` = that value. Or accept `hs.get("expected_job_id")` in the S1 own-job test.

**L2 (low, accepted design).** Without a retry budget, a single storage error (beyond the 30 s busy timeout) in submit or watch moves the canonical hypothesis to RUNTIME_REFUSED for good. Its evidence is then spent: the same `evidence_sha256` gets NO_NEW_EVIDENCE, so a successor needs a new failed job. Document this operator cost. No code change is required.

**Nits:**
- N1: `status()` still reads `transient_errors` and `last_error`, which are dead since TRANSIENT_LIMIT was removed.
- N2: in `_operational_cycle`, the `self.s.get(key)` / `_inst_set` calls inside `except Exception` can raise (Stale or sqlite) out of `_step` and end `Supervisor.run`. The `except Stale` clause does not cover the handler. This is narrow: on Stale, another supervisor already owns the store. Wrap the handler's writes in `try/except Exception: pass`.
- N3: the pre-submit foreign-job check at operational_learning.py:447 is now redundant with `exclusive_intent`. It is harmless and can stay.

**Info (no fix in this lane):** S4 is unchanged. The native t3-claude candidate is marked `background=True`, which only changes the m2 lease category. It takes a normal-priority `coding_harness` slot and runs as soon as step 2 reaches `run_source_job`, and it will make a real harness model call (claude-sonnet-5-5). Do not describe it as low priority.

## The scoped run as I expect it to go
1. Set `maintenance_hold=True` while paused, then unpause.
2. Step 1: `_operational_cycle` submits. The hypothesis goes REGISTERED → SUBMITTING → SUBMITTED, and `sj-8f1bf11ee1ac` is QUEUED with background=True. The step returns `"maintenance"`.
3. Step 2: `run_source_job` drives the job.
4. Once the job is terminal, the watch moves the hypothesis to AWAITING_COMPARISON or CANDIDATE_FAILED.
5. After that the supervisor stays idle (hold): no observe, no CM, no ordinary maintenance.

If the job parks instead (BLOCKED, NEEDS_RECONCILIATION, AWAITING_CHECK, or QUEUED because `ensure_amendment` refuses), the hypothesis stays SUBMITTED. `actionable` is then empty, so the supervisor idles without spinning, and `OL.status` shows the parked job.

Do not clear `maintenance_hold` before fixing M1 if a second hypothesis has been registered. Keep the hold until the parent has inspected the result.

## Deviations
None. My only scratch writes were two read-only check scripts in the session scratchpad.
