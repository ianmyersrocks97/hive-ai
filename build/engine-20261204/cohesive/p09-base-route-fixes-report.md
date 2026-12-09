# P09 base-only route: fixes for independent review B1 and I1

Target confirmed first: `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`. No live run, model, torch, server, GPU, supervisor, config, approval or canonical change (only my own scratch DA reservations, all RELEASED). Not touched: `m2_model.py`, `supervisor.py`, `resource_leases.py`, config. Dirty state preserved. No `.pyc` cleanup. Read: `p09-base-route-independent-review.md`.

## Changes (smallest correct)

**B1** (reviewer reproduced: a discarded or unverified base-only reply was resurrected by step reconciliation and its edits applied).
- `source_model_service.recovered`: an `after` event now counts as live proof only if it has the same `request_sha256` AND the same `response_sha256` as the logged row AND `binding_verified is True` AND `request_binding == the row's pin`. (`response_sha256` is stricter than the review's wording: it also rejects a valid proof belonging to another reply to the same request.)
- `source_workflow._recover_reply` (bound-row branch only): if the row carries `hive_binding` and not (`live_service_proof is True` and `binding_verified is True`), it returns `None`. I chose `return None` rather than the review's `continue`: the newest matching row decides, so with legacy message-only matching an older verified row can never be substituted for a discarded newer reply. Consequence is as reviewed: a SETTLED lease (ServiceError after settlement) lets `_recon_propose` return None and the step re-dispatches under a new op key; a RESERVED/UNKNOWN lease still raises NeedsReconciliation. Unbound rows are untouched.

**I1.** `_launch` now uses `left = expires_at - now if work_lease.expires_at > now else SW.LEASE_S; timeout_s = int(min(SW.LEASE_S, max(1.0, left)))`, mirroring `_run_claimed`'s renewal. A resumed/paused/expired job no longer gets a 1 s service lease.

Not done by instruction: CPU-aware `eligible` (reviewer showed a partial change self-blocks); I2 stays a recorded launch precondition (contract limits <= 2048/512 and `prompt_bound(full packet) <= 2048` checked before submission); nits N1-N4 unchanged.

## Final bytes (report these to refresh readiness / restart before the next dispatch)

| file | sha256 |
|---|---|
| src/hive/source_model_service.py | bc86d8f3dfe95602f7294e923e1ea4921eedabfd278b77dbc12b5170630ad8c9 |
| src/hive/source_workflow.py | 8d9dc68c99670db05933a47878061974a125b8381a11df3d3d0686027d5ae6a1 |
| tests/test_source_model_service.py | 1f30abfd4cbde2025334350fc133dcd000eb646e60c98da6cc4eb80aef7df4cd |

Previous: SMS `e1e8bafb…`, SW `6aae7c39…`, test `f0b026c7…`. Unchanged and re-verified: m2 `31198845…`, SV `86c4ec68…`, AR `643ee816…`, AL `374730b4…`, resource_leases `c80faa06…`.
**Shared source `source_workflow.py` changed**: a running HIVE process (including the terminal-v2 job's supervisor) keeps its already-imported bytes; root must refresh readiness/restart before the next dispatch. I did not touch that process or its retained closure.

## Tests (own DA; scratch runner; Python311 `-B -X utf8`, no cacheprovider, `HIVE_RESOURCE_FIXTURE` empty)

New/changed tests in `tests/test_source_model_service.py` (51 -> 68 tests):
- B1: nine bound-row cases must return None and apply nothing (recovery is asserted to leave the job work tree unchanged): no service log; before-event only; echo mismatch with no after proof (review probe 2); echo mismatch with a falsely-verified after event; after proof for an unrelated request; after proof for another reply to the same request; after proof under a different pin; after proof with `binding_verified` False; after proof missing the flag.
- A fully proved bound reply is still recovered, carrying the exact pin/echo and `live_service_proof` True (replaces the old test that expected a returned receipt with no proof).
- `_recon_propose`: SETTLED lease + refused bound row -> None (re-dispatch); proved row recovered before any lease lookup.
- Unbound recovery unchanged (no `service` key); unit check of `SMS.recovered`.
- I1: expired (`-1`, `0`, past timestamp), `{}` and `None` work leases all get `SW.LEASE_S` and an available service; the earlier 400 s remaining-lease bound test still passes.

Results (every attempt retained under `C:/hive-work/p09-checks/`):
1. `p09-base-fix-20261206T114539` (dk-dbdae78d54f2): 67 passed, 1 FAILED — my test bug (`invocations: [None]` in the new `_recon_propose` test). Fixed in the test only.
2. `p09-base-fix-20261206T114609` (dk-7d3b2512862a): **68 passed** on the final bytes.
3. Discrimination against the reviewed bytes (the three edits reverted in a scratch copy of src, configs and docs, tests unchanged):
   - `...old-20261206T114643` (dk-7ebc50c13ff9): NOT discriminating. `pyproject.toml` `pythonpath=["src"]` put the real src first, so it ran the fixed code (19 passed). Kept, not used as evidence.
   - `...old2-20261206T114709` (dk-b3fce0cd8196): errored at setup (`ROOT` derived from package location needs `configs/`). Not used.
   - `...old3-20261206T114722` (dk-af30a68e9b2e): with `-o pythonpath` pointing at the reverted copy: **12 failed, 7 passed** of the 19 selected. All nine B1 cases and the reconciliation test fail (old code returns the reply and its edits), and the expired work lease cases (`-1`, past timestamp) fail with "the service lease is too short to serve a request" (the 1 s lease). The 7 that pass are the unaffected ones (proved reply, unbound, unit, `0`/`{}`/`None` leases, 400 s bound).
4. `p09-base-fix-reg-20261206T114742` (dk-c07481f8c287): regression on my tests plus the source-workflow files that exercise `_recover_reply`/`_propose` (`test_source_model_service`, `test_source_workflow`, `test_source_resident_context`, `test_p04_source_dispatch`, `test_source_provenance`, `test_source_delivery_paths`): **107 passed**, on the final hashes above. The broad 525-test suite was not repeated, per instruction; root's historical-pin and campaign test corrections were not read or modified.

## Notes

- Write authority `dk-bb2e4055a3ec` (pid 21792, token 134410452943140077) verified through a closed ReadOnlyStore plus `storage._start_token` before each write group and again at the end. Deviation: the one-line test fix after attempt 1 was written immediately after the previous check (not re-checked in between); hold verified True immediately before the next run.
- Not proven: still no real child/Operation/DA/listener run; the new recovery gate relies on `after` events written by the unchanged m2 `source_call` (`event`, `request_sha256`, `response_sha256`, `binding_verified`, `request_binding` all come from `finish_call`'s receipt) — a real crash between the ok row and `after` is covered by the NeedsReconciliation path as reviewed, not exercised live.
- Usage: native tokens and cache unknown. Actual model: Claude Sonnet 5.5 (high), authorized subscription, $0 extra. No nested agents or polling.
