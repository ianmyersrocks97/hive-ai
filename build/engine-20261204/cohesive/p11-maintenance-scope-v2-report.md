# P11 maintenance scope v2: C1 cadence fix (patch-only)

Status: v2 patches + updated tests, verified on a COMPLETE scratch overlay. NOT applied; no existing src edited (MT `7576d1eb…`, SV `86c4ec68…`, AR `643ee816…`, AL `374730b4…` all re-proved unchanged). Target proved first: `C:/hive-work/cmp`, `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`; root hold `dk-bb2e4055a3ec` pid 21792 token `134410452943140077` proved live before and after writes. No model, torch, GPU, config, supervisor or canonical mutation other than my own DA reservations.

## Historical (retained, unchanged)
v1 patches `p11-maintenance-scope-maintenance.patch` (`5cd176ab…`) and `-supervisor.patch` (`2eb5eb72…`), v1 report, and the v1 test bytes saved as `p11-maintenance-scope-v1-test_maintenance_scope.py.txt` (`f5e999e4…`).

## v2 (apply onto the CURRENT unchanged bytes)
| file | before | v2 patch | after |
|---|---|---|---|
| src/hive/maintenance.py | 7576d1eb5790bed10b170746ab1b2a95f5d7df6aa3dcf03107e2addedcda819c | `p11-maintenance-scope-v2-maintenance.patch` 5cd176ab3d8ba24fe66f6616cc09a499397adff038b3e31c2959df65633a3509 (byte-identical to v1: C1 needs no change there) | 820196718004b3108ac3818fb327c61d1a6b1a8f3b645ab0030065077224bf7d |
| src/hive/supervisor.py | 86c4ec68c5de3ad7667609a627c3e18f66c20408e41fb9ed0c0ac4779ea2def7 | `p11-maintenance-scope-v2-supervisor.patch` 91111984c2df1606efe58c183b24a7c325150fc3cf62cb1b2446413142aee1a8 (6525 B) | 44fac47fdd6ab2a24f63a94bcd8007eee656abd3a56a4d920f9c6aedb1b2c2ee |
| tests/test_maintenance_scope.py | f5e999e47a7feb92db5c13d58a5c3f61a33758974f7bd44fb21c6d9842276fbc | (updated in place) | c6ca30f105c20a6363eb6d3619df369dec43f8cece4b5a3a0c634a1658019cee |
`git apply --check` clean for both on the complete overlay (CRLF preserved).

## C1 as implemented (existing EVERY_N/EVERY_S and counters only; no timer/quota/authority)
- `_due`: with a VALID scope, `base = m["scoped"]` when `m["scoped"]["scope"] == list(scope)`, else `base = m` (the full-cycle fields, so a first or different scope is due exactly when a full cycle would be). `new` uses `base`'s `last_count`, `last_composition_count`, `last_at` with the unchanged formula; the expired-EVALUATING composition term is dropped for a scope (`expired = not scope and any(...)`). No scope (or an invalid one, which `_step`/`_maintenance` already refuse) reads the full fields exactly as before. Returns `(m, due)`; numbering still uses `m["n"]`.
- `_maintenance`, completed non-YIELDED scoped cycle (including FAILED, which counts as run): MAINT = `{**prior, "n": n, "scoped": {scope, last_at, last_count, last_composition_count}}`; `last_at`, `last_count`, `last_composition_count` are preserved. The default full write is the ORIGINAL two source lines, untouched (the scoped line is an additive override after it), and it drops any `scoped` slot. YIELDED writes nothing (still due, ordinal reused).
- One scoped slot: only the latest scope's counters are kept; the same exact list (order-sensitive) waits, a different list is due immediately from the full triggers.

## Tests (corrected line-188 test + 8 new C1 tests; file now 53 tests)
Line 188 now asserts the full-cycle fields `(n=5, last_at 5.0, last_count 0, last_composition_count 3)` are preserved and `scoped == {scope, last_at 1000.0, last_count 8, last_composition_count}`; the `last_count == 8` freeze is gone. New: backlog >=8 plus expired EVALUATING does not retrigger after one scoped cycle (3 further `step()`s idle, full fields untouched, scoped consumed); scoped time trigger uses the scoped `last_at` and only new records (EVERY_S-1 not due, EVERY_S due, old backlog alone never); clearing the scope leaves the original triggers due and runs `CM.run_cycle` (full write exact, no `scoped`); different scope due while the same scope waits (and the exact list is the key; one slot); yield consumes nothing and stays due; a failed scoped cycle cannot hot-loop (FAILED then `idle` x3, no record 2); the full-path write has exactly the four original keys.

## Verification (own DA, scratch runner, Python311 `-B -X utf8`, no bytecode, no cacheprovider)
- COMPLETE overlay `p11-scope-v2b-20261206T131533/full`: 2711 files, 0 skipped by path limits, built from the whole working tree minus `node_modules`, `.git`, `.hive` and the four deep generated build trees (`build/composition-20261203`, `engine-20261204`, `function-first`, `work-loop-20261203`; the first full copy failed on Windows long paths in `.hive` and those trees, see attempts). It is a clean overlay, not a partial copy, but those excluded trees were not available to tests.
- Regression on it (supervisor, control_yield, operational_supervisor, maintenance, learning_maintenance, composition_maintenance, upstream_learning, operational_learning, scope): **unpatched 189 passed, 53 skipped (the scope file); patched v2 242 passed, 0 failed** (final test bytes; `p11-scope-v2d-20261206T131907`). On the first patched run 2 of my new tests failed (`m0["last_composition_count"]` KeyError: a fresh MAINT has no such key); only my tests were affected, fixed in the test; no existing test failed with or without the patch. No pre-existing failures appeared in the clean overlay (the earlier 12/135/42 was the partial-copy artefact).
- Discrimination (new tests vs mutants of the v2 supervisor): X1 `_due` ignores scoped counters 7 failed; X2 expired term kept for a scope 4; X3 scoped completion also consumes full fields 6; X4 scoped slot used for any scope 18; X5 no scoped counters stored 9; **the historical v1 patches 11 failed / 42 passed** (the reviewer's C1 hot loop and trigger theft are now caught).
- Clean-suite limits: only the focused supervisor/maintenance/learning family was run on the overlay; the broad suite was not repeated, and tests needing the four excluded build trees were not exercised. Root should run the real-tree tests after integration.

## Attempts retained
`p11-scope-v2-20261206T130553` (first overlay: `copytree` failed on long paths, nothing written); `p11-scope-v2b-20261206T131533` (v2 patches written, overlay regression: 2 failing new tests); `p11-scope-v2c-…131841` (diagnosis of those two); `p11-scope-v2d-…131907` (final). All four reservations RELEASED (dk-39eb4af79ff9, dk-c3e5159cd7c0, dk-989c7a4e4a68, dk-a2db700a934b). The orphan `dk-aeb2ee46a28c` was not touched.

## Notes
Procedure: use the v2 patches (supervisor patch changes; maintenance patch is identical to v1). Real runtime remains paused/held. Usage: native tokens/cache unknown; Claude Sonnet 5.5 (high), authorized subscription, $0 extra; no subagents, polling, cleanup or deletion.
