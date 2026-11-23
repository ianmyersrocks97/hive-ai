# R review: at-most-once model dispatch (ff9141c)

Reviewer: independent (not the author). Read-only on src/ and tests/. Zero model inference.

## Verdict: FAIL

The guard closes the window that BC_REVIEW defect 3 names (crash after transport, before the receipt), and the crash test proves it. A second window in the same defect is still open: a crash after the receipt but before `store.finish` re-dispatches the same logical request. The worker gave a reason for leaving it open, and that reason does not hold (see defect 1).

## Runs

- `python -m pytest -q --basetemp=D:/tmp/rvr tests/test_dispatch_at_most_once.py tests/test_prototype_learning.py tests/test_dispatch_gate.py`: **42 passed** (46 s).
- **Fails on old code: confirmed.** I extracted ff9141c with `git archive` to D:/tmp/rvr-old3 and swapped in the parent `orchestrator.py`. The crash test then fails with `assert 2 == 1`, meaning two requests reached the model. With the commit's code, both tests pass. The test uses a real subprocess killed by `os._exit(3)` after the request leaves, with the call counter on disk. That is a genuine crash. The second test also passes on the old code, so it is only a non-regression check.
- **Double-dispatch probe** (D:/tmp/rvr-probe/probe.py + worker.py, outside the repo). Run 1 commits the non-blocked receipt and then calls `os._exit(4)`. Run 2 is a normal restart. Result: **2 model calls for one logical request**. Effects done: `g1:model_dispatch`, `g3:model_dispatch`. Effects unknown: none.

## Questions asked

| Check | Finding |
|---|---|
| Other dispatch call sites | `/api/chat` is reached only through `OllamaAdapter.generate`, which is called only from `experiment_runner.execute`. `execute` is imported only by `orchestrator.py:547/549` and `pressure.py:603/772`, and pressure uses the `tool` route only. The adaptive, structured_data, mission/cli, lab, video, code_mission and integration paths all go through `Executor.run_one`, so the guard covers them. `model_registry` and `diagnostics` call only `/api/tags` and `/api/ps`, which run no inference. Non-local routes make no model request. |
| False positive: failure before transport | `DispatchBlocked` writes a `blocked:` receipt, and other exceptions receipt through the generic path, so these do not trip the guard. A *process death* before transport does trip it (defect 2). |
| Aborted reservation / completed receipt replay | An aborted reservation leaves a receipt, so the guard does not fire. A completed receipt also does not fire the guard, which is exactly the bug in defect 1. |
| `effects_unknown` reliability | Reliable for process crashes. It lives in the same SQLite file as the job store (`orchestrator.py:158`). `effect_begin` commits (BEGIN IMMEDIATE) before transport, and `resume()` reads every generation's effects. A corrupt chain raises `RunStateCorrupt` out of `run_one` before any dispatch, so it fails closed. |
| BLOCKED + FAILED budget | Correct. The guard returns before `requests`, `tokens_reserved`, `cycles` and `inflight` are touched. The crashed generation's reservation stays charged, and `storage.recover()` debits its `reserved_wall_s`. There is no new charge and no double charge. |

## Defects

1. **Medium, must fix. A crash after the receipt and before finish still re-dispatches.**
   - **Where:** `orchestrator.py:514` checks only `effects_unknown`. The receipt is written at `:570`, but `store.finish` runs much later, after verification, the artifacts and the feedback.
   - **Counterexample:** the probe above. The model is called twice and `effects_unknown` stays empty, so nothing is flagged.
   - **The worker's reason does not hold.** The worker said the same job legitimately re-dispatches on STOP resume for code missions. But `governor.py:64` restricts `code_mission` to the `tool` route, so that case never reaches this local-only guard. The v4 saved-feedback path (`_resume_verified_feedback`, `:453`) returns before the guard runs.
   - **Minimal fix:** refuse on any prior `%:model_dispatch` effect whose digest is NULL or does not start with `blocked:`. For example: `SELECT effect_id FROM run_effects WHERE run_id=? AND effect_id LIKE '%:model_dispatch' AND (digest IS NULL OR digest NOT LIKE 'blocked:%')`. Alternatively, have `resume()` return the digests. Add a `die_after_receipt` mode to `_amo_worker.py` as the regression test.

2. **Low. A kill while waiting for the GPU lock wedges the job permanently.**
   - **Where:** `effect_begin` (`:544`) runs before `worker_lock(...hive-local-inference)` (`:546`), and that lock is shared across all HIVE stores. It also runs before `gate.begin` and catalog `discover`.
   - **Counterexample:** a worker is killed while queued behind another store's inference. No request ever left, but on restart the job goes to BLOCKED/FAILED with NEEDS_RECONCILIATION.
   - **Minimal fix:** move `self.runs.effect_begin(...)` inside the `with` block, after the lock is acquired. Moving it into the adapter just before `self.transport` would be tighter.

3. **Low. The "normal retry" test is synthetic.**
   - **Where:** `test_dispatch_at_most_once.py:55-75` builds the blocked receipt and the RETRY_READY→QUEUED sequence by hand. The real `DispatchBlocked` path finishes the job BLOCKED, which is terminal, so this sequence never occurs in production.
   - **Effect:** the test does not cover a real pre-transport failure followed by a retry, and it passes on the old code.
   - **Minimal fix:** keep the test, add the defect-1 regression, and optionally add a subprocess kill before transport, which documents defect 2's conservative behaviour.

4. **Low, pre-existing. Reconciliation leaves no way to settle the dead dispatch.**
   - **Where:** the `DispatchGate` ledger reservation of the dead process is never released or settled, and NEEDS_RECONCILIATION has no operator command. The disclosed resolution is to re-enqueue.
   - **Effect:** the budget is over-reserved, which is the safe direction, but the overage accumulates per incident.
   - **Minimal fix:** a `hive reconcile <job>` that releases or settles the orphan reservation and receipts the effect as `reconciled:<note>`.

5. **Nit. A rerouted job carries an unknown effect into acceptance.**
   - **Where:** the guard is inside `if route.startswith("local_")`.
   - **Effect:** if recovery re-decides an unpinned job (`spec.route=None`) to `tool`, the job proceeds and can be ACCEPTED while it still holds an unknown model effect. That is not a double dispatch, but the OODA `no_unknown_effects` check will later fail with no matching job outcome.
   - **Fix:** check before route selection, or accept this behaviour and document it.

The learning-report test (`test_prototype_learning.py:210`) is fine as a field-level regression. It is fully stubbed, so it involves no model.

Leftover scratch outside the repo: D:/tmp/rvr-old (a partial copy I couldn't delete; the tool's safety check blocked it), D:/tmp/rvr-old3, and D:/tmp/rvr-probe.
