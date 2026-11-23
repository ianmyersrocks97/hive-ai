# BC review — slices B + C (commit bc0450c)

Reviewer: independent (did not author). Branch `build/working-prototype`. Read-only on src/tests; zero model inference; no commits.
Scope: directive §2B, §2C, §5 A2/A3; worker claims in `BC_WORKER_REPORT.md`.

## Runs

- `python -m pytest -q --basetemp=D:/tmp/rv1 tests/test_cross_process_adversarial.py tests/test_model_route_shadow.py tests/test_dispatch_gate.py` → **77 passed in 19.2s**.
- **Revert check** (parent tree `bc0450c^` extracted to `D:/tmp/rv-old` with `git archive`, new tests copied over, repo untouched): 6/8 adversarial tests FAIL on old code. The key one: `test_concurrent_dispatchers_cannot_overdraw_a_finite_budget` → `[4, 4, 2, 4]`, **14 calls vs a solo allowance of 4** (the worker reported 13; the race is nondeterministic). The two that pass on old code (`recover_and_claim_race`, `run_state_sequence`) cover the Store/RunStates mechanisms, which this commit did not change. They are regression coverage, not proof of this fix.
- Tests use real `subprocess.Popen` workers released by a barrier file, real OS file locks (msvcrt/flock), and a real kill of a lock holder. Locking is not mocked.
- Probes in `D:/tmp/rv-probe/probe.py` (outside the repo, run against current src): see defects 1 and 2.

## A2 — PASS (cross-process guarantee), with must-fix defect 1

Evidence:
- Allocation is now atomic. In `dispatch_gate.py:103-114`, re-syncing from the shared ledger (spend plus outstanding reservations), the preflight, and `reserve()` all run inside one `ledger.locked()`. The old per-process `_seeded` seeding is gone. The revert check shows this was the real hole (14 vs 4).
- Chain and seq: `append()` (`usage_ledger.py:84`) reads the tail, assigns `prev_sha256` and `seq`, then writes and fsyncs under the cross-process lock. `verify_chain` checks seq. 6 writers × 30 rows give 180 gapless seq values with 180 distinct parents. The seq-tamper test is detected.
- Fail closed: lock timeout or an unusable lock path raises `DispatchBlocked` with nothing appended. A killed holder's lock is released by the OS (no stale-lock wedge).
- Interrupted request: its reservation is never refunded, and a new gate instance on the same store still sees the hold. Exactly one process wins the recover+claim race.

Caveat: the ceiling is enforced on the **estimate**, not on actual spend (defect 1). The test passes only because the fake response reports less than the estimate.

## A3 — PASS

Evidence:
- `begin()` calls `shadow_route` after `_begin` succeeds (and on `DispatchBlocked`). Nothing reads `proposed_model` or `route_shadow` to change the request: grep of `src/` shows the only consumer is the ticket field. The adapter sends its own `model` argument. `test_shadow_proposes_cheaper_model_but_executes_the_request_unchanged` asserts this at the transport payload.
- Shadow cannot block: every failure is caught (`except Exception` in `_shadow` and in `shadow_route`, plus the log-append guard). Gateway-down and log-unwritable tests pass, and the dispatch is still reserved.
- No switch path exists in any mode. `switch_executed` and `switch_allowed` are hard-false. canary/active are logged with `SWITCH_TOGGLE_NOT_EXECUTED`, and an unknown mode is coerced to shadow with `BAD_MODE`. The toggle is off by default (no `model_route` section means shadow). Tests cover 4 modes × 5 approval states.
- Unmeasured quality gives `QUALITY_UNMEASURED` and the candidate is ineligible. Unknown, unavailable, unpinned, replay, budget exhaustion and role denial each have tests.
- Order for candidates: role → allowlist/digest → preflight (DecisionGateway) → approval → accounting, enforced in `_route`.
- Order for the **executed** route as actually run: Executor barrier (finite request/token approval) → role → allowlist+preflight → reserve → digest (adapter, after the reservation, voided by `abort` on failure) → transport. This is equally safe, because nothing leaves the process before the digest check. It is not documented anywhere (defect 6).

## Defects

1. **Medium — must fix before release. The finite budget can be overdrawn whenever actual usage exceeds the estimate.** `dispatch_gate.py:100` reserves `policy.models[name].cost_usd(est_in, max_tokens)`. `est_in` is a bytes/4 heuristic, and the price comes from the `models` table. `finish` charges real `prompt_eval_count` at the `pricing` table rate (`usage_ledger.cost_usd`), which can differ: in the test policy, model output is priced 0 but pricing output is 2.0.
   - Counterexample (probe): run_usd = 0.01, reservation $0.002002 per call. Two gates begin (both admitted), then Ollama reports 3000 prompt tokens and 16 output tokens. Actual ledger spend is **$0.012064 > $0.01**.
   - This is latent in production while local prices are $0, but A2's "cannot overdraw" claim is only true for estimates.
   - Minimal fix: reserve an upper bound priced with the same table as the ledger. For example, `ledger.cost_usd(UsageRecord(..., fresh_input_tokens=len(prompt.encode())+margin, output_tokens=max_tokens))`, since UTF-8 bytes are ≥ tokens for BPE tokenizers. Add a test where the fake response exceeds the estimate.

2. **Medium-Low. A torn tail permanently corrupts the chain and wedges dispatch with a non-gate exception.** `usage_ledger.py:90` appends without checking that the file ends in `\n`.
   - Counterexample (probe): a crash mid-write leaves `{"run_id":"r","task` with no newline. The next `record()` is accepted and concatenated onto it, so `verify_chain()` is False forever. `totals()` and every later `begin()` raise raw `JSONDecodeError`. This is still fail-closed, but the exception is not `DispatchBlocked`, no shadow row is written, and there is no recovery path.
   - Minimal fix: in `append`, raise if the last byte is not `\n` (or truncate to the last newline and append a `repair` entry under the lock). In `_begin`, catch `ValueError` together with `OSError/TimeoutError` and raise `DispatchBlocked`.

3. **Medium (blocks A5, not A2). An interrupted request is re-dispatched after recovery.** `orchestrator.py:530-534` builds `effect_id` from the generation. After a crash between transport and `finish`, the recovering claimant runs `g{N+1}:model_dispatch`, and the prior effect stays `effects_unknown` without being refused. The adversarial test proves a single claimant, not at-most-once dispatch. Budget stays safe because the old reservation is held, but the same logical request reaches Ollama twice (the worker disclosed this).
   - Fix (slice D/E): before dispatch, refuse or require operator resolution when `runs.resume(job)["effects_unknown"]` contains a prior `model_dispatch` for the job.

4. **Low. The route log's `executed_model` means "admitted", not "executed".** In `model_route.py:74`, the row is written before the adapter's digest check. If the digest fails and the reservation is released, the log still says `executed_model=LOCAL` with a `reservation_id`.
   - Fix: rename the field to `admitted_model`, or document that the ledger's `release` row is authoritative.

5. **Low (perf / latency). Shadow and ledger work is O(n) per dispatch on the hot path.** `model_route.py:105` and `:63` scan the whole route log twice. `usage_ledger.py:131` reads and parses the whole ledger under the lock on every `begin`. Route-log lock contention can add up to 10 s before transport. This is acceptable at current scale; add a cursor or index when the logs grow.

6. **Nit. The executed-route order is undocumented.** The `model_route.py` header describes the candidate order only. Document the executed order (barrier → role → preflight → reserve → digest → transport) and why digest-after-reserve is safe (pre-transport `abort`).

7. **Nit.** `model_route.py:87-88` tests `blocked.startswith("role")`, so "role check unavailable" (a config error) is logged as `ROLE_DENIED`. Match "may not dispatch" instead.

8. **Pre-existing, Low.**
   - `adapters/ollama.py:51` never passes `role`, so every real dispatch is checked as `"builder"`. The role deny check is effectively a constant on the real path.
   - An adapter built with `gate=None` skips all gates. Production paths always inject a gate (`experiment_runner.py:99`, `orchestrator.py:157`).
   - The request/token allowance (`max_requests`) is not part of the ledger reservation. It relies on `worker_lock` per store (disclosed). For $0 local models, the gate's reservation bounds nothing cross-process; the Executor store budget is the only bound.

## Verdict

A2 PASS, A3 PASS. Must fix before release: **1** (reservation must be an upper bound on actual spend). Should fix: **2**, and add `ValueError` → `DispatchBlocked`. **3** must be resolved before A5 can pass.
