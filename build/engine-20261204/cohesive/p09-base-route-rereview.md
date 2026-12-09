# P09 base-only route: independent re-review of B1/I1 fixes

**Launch verdict: CLEARED from a code standpoint for ONE first real queued base-only run, once the residual conditions below hold.** B1 and I1 are closed. I re-ran my own original probes on the new bytes. No new blocker. This is not CPU qualification and no acceptance is claimed.

Target was proved as the first shell action: `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`.

Hashes verified:
- Changed: SMS `bc86d8f3…`, SW `8d9dc68c…`, tests `1f30abfd…`.
- Unchanged: m2 `31198845…`, SV `86c4ec68…`, AR `643ee816…`, AL `374730b4…`.

Root hold `dk-bb2e4055a3ec` (pid 21792, token `134410452943140077`) equals the live `_start_token`. I checked it through a closed ReadOnlyStore before my probe and again immediately before writing these files. Read: `p09-base-route-fixes-report.md`. I did not rerun the author's unchanged suites.

## Code verification (static)

- **`SMS.recovered`**: an `after` event counts as proof only with:
  - event == after,
  - the row's exact `request_sha256` **and** `response_sha256`,
  - `binding_verified is True`,
  - `request_binding == pin`.

  These fields are exactly what the unchanged `finish_call` writes. It takes `request_sha256`/`response_sha256` from the newest Model ledger row (`last`), and `request_binding`/`binding_verified=True` only on its ok and fully verified path. m2 logs them as `{"event":"after", **svc}` (`m2_model.py:1128`).
- **`SW._recover_reply`**: for a bound row (`hive_binding` present), it returns the receipt only if `live_service_proof is True` and `binding_verified is True` (pin == echo, adapter None). Otherwise it returns **None** on the newest matching row, so it never falls back to an older row. Unbound rows give `svc == {}`, so the path is byte-for-byte unchanged.
- **Follow-on in `_recon_propose`** (unchanged):
  - ServiceError after an ok settlement: the lease is SETTLED, so it returns None and `_step` starts a new invocation and operation key. The rejected row is then excluded by `since`.
  - Crash before `after`: the lease is RESERVED/UNKNOWN, giving `NeedsReconciliation`.
  - In-Model echo mismatch: `DispatchedError`, then the job is FAILED terminal; the child is charged in full at service close.
- **I1 in `_launch`**: `left = expires_at - now` if `expires_at` is truthy and in the future, else `SW.LEASE_S`; `timeout_s = int(min(LEASE_S, max(1.0, left)))`. This mirrors `_run_claimed`'s renewal rule.

## Independent reproducer (own scratch)

Scratch: `C:/hive-work/p09-checks/p09-base-rereview-20261206T115600/probe-result.json`, reservation `dk-aff03890f910` RELEASED ok. I called the real `_recover_reply`/`_launch` with fakes only at the store and Operation edges. No model, torch, server or canonical write.

| case | result |
|---|---|
| my original probe 1 (echo equal, no `after`) | **None** (was: returned, edits applied) |
| my original probe 2 (echo mismatch, no `after`) | **None** (was: returned, edits applied) |
| valid `after` with exact request+response hash, verified, exact pin | receipt returned, live=True, verified=True, edits kept |
| `after` with wrong response hash / wrong request_binding / binding_verified False | None / None / None |
| echo mismatch with a forged verified `after` | None (fails `binding_verified`) |
| legacy (no `since`): newest row rejected, older row validly proved | **None** (older row not substituted) |
| unbound ok row | receipt returned, no `service` key (unchanged) |
| I1 work lease: absent / `{}` / expired / `expires_at:0` / 400 s left | 1800 / 1800 / 1800 / 1800 / 399 (`LEASE_S` = 1800) |

## Residual notes (not blockers)

- **I1 edge**: a still-valid but nearly expired work lease (remaining under about 31 s plus model load time) still yields a refused or short service, and the job parks BLOCKED. `_run_claimed` would also not renew it at that instant, so the two stay consistent. Rare. A fresh QUEUED first job (`work_lease: None`) is unaffected.
- Nits N1–N4 from the first review are unchanged and accepted.
- Not proven live: real child, Operation, disk admission, listener, the `after` event write, and crash recovery. All are exercised only through fakes plus the unchanged m2 writer.

## Exact residual launch conditions

1. Freeze these source hashes for the run: SMS `bc86d8f3…`, SW `8d9dc68c…`, m2 `31198845…`, SV `86c4ec68…`, AR `643ee816…`, AL `374730b4…`. **Restart or refresh the registered supervisor onto them before the first base-only dispatch.** A running process keeps the old SW bytes. Leave the terminal-v2 closure untouched.
2. Apply the config and approval from `p09-base-route-backend-proposal.json` (sha `4587176d…`) with gate `[]`.
3. Add the base record to `c5d`, producing exactly `artifacts/48eef8bc…a5f.json`. It was absent at my last check. Then dry-run `SMS._resolve("hive/qwen3-0.6b-base-only")` with no launch.
4. `c5d` has `SP.active` None, `current_checkpoint` None and is not fixture-labelled. Record that any later canonical activation disables this route (fail-closed).
5. At claim time:
   - No live GPU lease; idle resident gpt-oss is fine. (I2/E: no CPU eligibility change.)
   - No CPU live leases or UNKNOWN holds, and no `lifecycle_unknown` or resident-uncertain lease.
   - An active campaign authorization, or `remaining.active_s ≥ 1800 + call timeout + margin`.
6. Host:
   - `obs64.exe` not running.
   - Measured idle CPU cores ≥ 4.
   - Available RAM ≥ `ram_reserve_mib + 5017`.
   - Port 27121 has no listener.
   - About 260 MiB admissible on C: for `C:/hive-work/demo/service-<nonce>`.
7. Task (I2 precondition):
   - A fresh QUEUED job with contract limits `in ≤ 2048` and `out ≤ 512`.
   - `M.prompt_bound(full built packet messages + response_schema) ≤ 2048`, checked before submission.
   - No `resident_context`, `collect_stats`, `background` or trial; contract backend `hive/qwen3-0.6b-base-only`; no harness route.
8. Evidence to read back after the run:
   - One parent: `local_training`, CPU 5017/4, `peft:48eef8…`, `until_completion`.
   - Each child: CPU 0/0, joined to the parent, same pid and token.
   - `service_calls.jsonl` before/after events, with `binding_verified: true` and exact hashes.
   - The service `report.json` closing with exits confirmed, parent SETTLED, disk RELEASED.
   - gpt-oss still resident, with no GPU lease taken by this job.

Usage: native tokens and cache unknown. Actual model: Claude Opus 5.5 (reviewer kept for continuity), authorized subscription, $0 extra. No nested workers, no polling, no source/config/canonical/supervisor/model action. Only my own scratch reservation was made, and it is RELEASED.
