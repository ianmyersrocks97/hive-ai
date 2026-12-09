# P11 restrictive maintenance_scope: independent review (read-only)

**Verdict: NOT ACCEPTED for recurring runtime as written. One blocker (C1, cadence bookkeeping) has a small, exact fix.** The validator, the gating, the default-path preservation and the yield behaviour are correct. As written, the patches are acceptable only as a **bounded single observed cycle under `maintenance_hold`**, which is the root's stated procedure. They are not acceptable as recurring semantics.

Target was proved first: `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f…`. Root hold `resources/disk/dk-bb2e4055a3ec` was RESERVED (pid 21792, token `134410452943140077`) with a matching start token, checked through a closed ReadOnlyStore immediately before writing these files.

Hashes:
- Patches: MT `5cd176ab…` and SV `2eb5eb72…`, both match the brief.
- Live sources are the unpatched "before" bytes: MT `7576d1eb…`, SV `86c4ec68…`. SW is `fabce357…` and was not reviewed.
- New test: `tests/test_maintenance_scope.py` = `f5e999e4…`.

Read: the report, both patches, the test file (targeted), and the live `_step`, `_due`, `_maintenance` and `learning_unit`, plus `OL.units`, `UL.units` and `UL._ordinal`.

I executed no tests. My only action was one read-only canonical counter read (below). I relied on the 46 retained patched tests as the author's evidence and did not rerun them. The partial-copy regression (12 failed / 135 passed / 42 errors, identical with and without the patch) is a no-difference comparison. It is not a clean pass.

## Verified correct (static)

- **Validator:** `maintenance_scope` accepts only a non-empty list of unique strings from `upstream_watch`, `oplearn_evaluate`, `oplearn_observe`. Absent or null returns `(None, None)`, and `_maintenance_scope` does not import `hive.maintenance` in that case.
- **Gate order:** stop, then pause/STOP, then recover/hooks/jobs/source/orders/side, then `_operational_cycle`, then `maintenance_hold`. Only after all of those does the scope check run, and only then `maintenance_due`. An invalid scope records once per distinct error, by sha key and fenced through `_inst_set`, and then idles. `_maintenance` refuses an invalid scope before numbering or any CM/unit call. Instance fencing is unchanged, and the scoped path stays inside `RL.background_work()`.
- **Default path:** absent or null gives the same code. The only changes are `composition = None if scope else CM.run_cycle(...)`, `prior = self._due()[0]` (the same value as before) and the scope-conditional `last_composition_count`.
- **Enumeration:** `OL.units(store_root, observe=True, kinds=None)` really accepts `kinds`. `UL.units(store_root)` never raises; errors become `upstream_inspect`. Failures surface as `oplearn_unavailable` or `upstream_inspect` report units, which never do work. A final kind filter acts as defence in depth.
- **Yield:** a queue wait, or a unit returning None, gives YIELDED. MAINT is not written, the ordinal is reused and earlier records are archived to `/history`, as on the full path.

## C1 (BLOCKER for recurring use): a scoped cycle consumes the wrong cadence and never consumes the one that keeps it due

Patched MAINT write after a non-YIELDED scoped cycle: `n += 1`, `last_at = now` and `last_count = len(episodes)` are **consumed**, while `last_composition_count` is **kept**. `_due` adds supervisor episodes, composition backlog and expired EVALUATING composition cycles together. Consequences:

1. **Hot loop (back-to-back cycles at poll rate)** whenever either condition holds while the scope is set and the hold is released:
   - the composition backlog is at least `EVERY_N = 8`, or
   - an EVALUATING composition cycle is past its deadline.

   A scoped cycle never runs CM, so neither condition can ever clear. FAILED scoped cycles also count as run, so a failing unit loops the same way. Each iteration numbers a new record. `UL.units` yields one unit per watch "not yet observed in the current supervisor-numbered cycle" (`_ordinal` = MAINT.n + 1), so **every loop iteration re-fetches every upstream watch over the network**.
2. **A perpetual time trigger.** With a backlog between 1 and 7, the unconsumed backlog keeps a scoped cycle due every `EVERY_S` (4 h) forever, triggered by composition work the scope can never do.
3. **It steals full-cycle triggers.** A scoped cycle consumes `last_count` (new supervisor episodes, which are full-cycle work: consolidation, improvement, repair) and resets `last_at`. After the scope is cleared, the unrun full cycle loses its episode trigger and is delayed by up to 4 h. The test at `test_maintenance_scope.py:188` freezes this (`last_count == 8` after a scoped cycle).

**Live canonical state, read-only now:** MAINT `n=31`, `last_count=13`, `last_composition_count=242`. Supervisor episodes are 13 (0 new). Composition episodes are 244 (**2 new**). Age is 19.6 h, so the cycle is **due now** through the time trigger. No EVALUATING cycle has expired. CTL has `maintenance_hold` true, `pause` true and scope null.

So with the patch as written, the first scoped cycle would not loop immediately; it would recur every 4 h forever. It would hot-loop with network fetches as soon as 6 more composition episodes land or a composition evaluation passes its deadline.

### Exact smallest fix (no timer, quota or new authority; existing `EVERY_N`/`EVERY_S` and counters only)

The scoped cadence bookkeeping goes in a sub-dict of MAINT, keyed by the exact scope. The full-cycle fields are never touched by a scoped cycle.

1. **`_due`:** read the current valid scope (`scope = self._maintenance_scope()[0]`; an invalid scope is already refused in `_step` and `_maintenance`).
   - If `scope` is set: `base = m["scoped"]` when `m.get("scoped", {}).get("scope") == list(scope)`, else `base = m`. Falling back to `m` means the first scoped cycle is due exactly when a full cycle would be.
   - Compute `new` with the same formula from `base`'s `last_count`, `last_composition_count` and `last_at`. **Drop the `expired` term for a scope**, because a scope cannot resolve composition cycles.
   - Return `(m, due)`. Numbering still uses `m["n"]`, and `UL._ordinal` is unchanged.
2. **`_maintenance`, non-YIELDED scoped completion:** write `MAINT = {**prior, "n": n, "scoped": {"scope": list(scope), "last_at": now, "last_count": len(ctx["episodes"]), "last_composition_count": len(CM.episodes(self.s))}}`. The prior full-cycle fields `last_at`, `last_count` and `last_composition_count` stay as they were. A full-cycle completion keeps today's exact write, which drops `scoped`.
3. **Update the test at line 188**, so the full-cycle fields are unchanged and the `scoped` sub-dict is consumed. Add three cases:
   - (a) backlog ≥ 8 plus an expired EVALUATING cycle: after one scoped cycle, `maintenance_due()` is False;
   - (b) clearing the scope makes the full cycle due again with its original triggers, and it runs CM;
   - (c) switching to a different scope list is due immediately (it falls back to `m`), while the same scope is not due again until there are new triggers.

Results of the fix:
- A completed scoped cycle consumes only its own cadence, and it is due again only on new episodes or composition records under the existing N/S rule. That removes both the hot loop and the perpetual 4 h re-run.
- No full-cycle trigger is consumed, so switching back restores the full cycle exactly.
- The yield and ordinal logic is unchanged, and the network watch runs at most once per due scoped cycle.

## Bounded-run limits (not blockers)

- **L1, order.** `learning_unit` runs units in `(tier, id)` order and stops at the first unit that does work: OL evaluate (tier 1), then tier 2 sorted by id (`observe` versus the watch ids). The order of the scope list is ignored. So "upstream_watch, then OL" is **not** what one cycle does, and a cycle that does real work runs exactly one unit.
  - If that order matters, run two observed cycles: `["upstream_watch"]`, then `["oplearn_evaluate","oplearn_observe"]`.
  - With the C1 fix, the second, different scope is due immediately. With the current patch, it is due only through the leftover trigger.
- **L2, scoped need is not a trigger.** After the C1 fix, a further pending OL unit waits for new episodes or composition records under the existing cadence. That is intentional (no invented timer). Operator scope switches or hold cycles drive any extra observed cycles.
- **L3, scope read twice.** `_step` and `_maintenance` each read the scope. A control change between the two reads is resolved by `_maintenance`'s own single read, which is acceptable. With the C1 fix, `_due` reads it a third time, which is also acceptable.
- **L4, procedure.** For the first real run, keep the root's procedure: set the scope, release the hold, observe one `step()` that returns `"maintenance"` with `rec.scope` and `result.unit`, re-hold. The live state is also `pause: true`, which must be cleared for any cycle to run. **Do not leave the hold released with the scope set on the current patch.**
- `oplearn_inspect` (corrupt hypothesis) units are hidden in scoped cycles, as the report discloses. JSON storage turns tuples into lists, so the "non-list" refusal applies only to stored shapes.

## Recommendation

The author applies the C1 fix in the two patch files and test, the root re-reviews that diff only, and the root then runs the real-tree regression after integration. Until then, the patches as written are usable only for one held, observed cycle. Not touched: the orphaned hold `dk-aeb2ee46a28c` (parent reconciliation is the root's job), the running Qwen CPU job `sj-3ff304b61808`, any source, test, config or canonical write. Earlier reports are preserved.

Usage: native tokens and cache unknown. Actual model: Claude Opus 5.5, authorized subscription, $0 extra. No nested agents and no polling.
