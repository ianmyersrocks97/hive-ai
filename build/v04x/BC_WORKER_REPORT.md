# BC worker report — slices B and C (uncommitted; conductor commits)

Branch `build/working-prototype`, base HEAD `0e54412`. Zero model inference (fake adapters/transport only).

## Files changed
- `src/hive/usage_ledger.py` — re-entrant `locked()` (non-blocking retry loop, `lock_timeout_s`, same code path on Windows/POSIX), public `append()` (hash chain + `seq` + fsync under the lock), `reserve()` / `release()` / `outstanding_reserved_usd()`; `verify_chain` also checks `seq`.
- `src/hive/dispatch_gate.py` — `begin()` now re-syncs budget from the shared ledger, preflights and reserves **inside one ledger lock**; lock/IO error → `DispatchBlocked` (fail closed); `abort()`; calls shadow route.
- `src/hive/adapters/ollama.py` — pre-transport failure voids the reservation.
- `src/hive/context_policy.py` — `reset_budget_state()`.
- NEW `src/hive/model_route.py` — shadow MODEL_ROUTE (gateway + hash-chained `model-route-log.jsonl`).
- Tests: NEW `tests/test_cross_process_adversarial.py`, `tests/_mp_workers.py`, `tests/test_model_route_shadow.py`; `tests/test_dispatch_gate.py` (3 small edits: usage-record helper ignores reservation lines; role-deny test now asserts no ledger/usage + a ROLE_DENIED route-log row instead of "policy never loaded").
- `.hive/agent-budget.json` — one checkpoint appended.

## Slice B finding
Commit 1116f10 locked only *append*. **Allocation was not covered**: each process seeded its in-memory budget once, so racing dispatchers each saw only their own spend. Reproduced on the old gate: 4 processes dispatched **13** calls against a one-writer allowance of **4**. Fix: reserve-under-lock (reservations stay counted if the process dies; never refunded). The ledger had no sequence numbers; `seq` added.

## Slice C
Order: role → allowlist/digest/measured-quality → DecisionGateway MODEL_ROUTE (preflight+budget) → finite operator approval file (`model-route-approval.json`, only for a proposal ≠ request) → usage accounting (existing reservation/ledger). Log holds proposed model, executed model, evidence, reason codes, replay flag, reservation id. Shadow never alters or blocks the executed route; gateway/log failure is logged and swallowed. Unmeasured quality ⇒ `QUALITY_UNMEASURED` ineligible. `mode` canary/active is recognised but **no mode executes a switch in this build** (`switch_executed` always false; test greps for it). Default mode shadow; production policy has no measured-quality data, so proposals are currently `null`.

## Tests
- Adversarial (8, real subprocesses + barrier): chain/seq under 6 writers; seq-skip tamper detected; no budget overdraw across 4 processes (== solo allowance); interrupted reservation never refunded; recover+claim race ⇒ exactly one claimant, wall debit once, generation 3; RunStates gapless + one winner + one effect row; lock recovery after kill; fail-closed on lock timeout and unusable lock.
- Shadow (39): proposed≠executed, unmeasured/weak quality, unknown/unavailable/unpinned, gateway failure, log failure, candidate budget exhaustion, exhausted budget, role denial, replay, unauthorized switching × 4 modes × 5 approval states, exhausted approval.
- Narrow: 138 passed. **Full suite: 736 passed, 3 skipped, 0 failed (32:05, `D:/tmp/full-bc.log`)** = 689 + 47 new.

## Acceptance
- **A2 PASS** — `tests/test_cross_process_adversarial.py` (8/8); pre-fix counterexample 13 vs 4.
- **A3 PASS (engineering)** — `tests/test_model_route_shadow.py` (39/39); P0/requested route is the executed route in every case. Conductor/reviewer should confirm.

## Defects / residual
- Executor's `budget` read-modify-write (requests/tokens) is not transactional; it relies on `worker_lock` (one executor per store) + the global inference lock. Not exercised by a multi-process test.
- Re-dispatch after crash uses a new effect id (`gN+1`); unknown prior effect is not auto-refused (existing design; single claim proven).
- Reservation uses the policy price estimate; ledger uses its own pricing table (pre-existing duplication).
- Active/canary execution intentionally absent; `model-route-approval.json` has no issuer tooling.

Estimated tokens: ~0.9M incl. cache reads (price unknown; token proxy only).
