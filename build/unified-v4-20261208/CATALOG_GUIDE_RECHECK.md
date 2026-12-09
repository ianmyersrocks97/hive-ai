# HIVE v4 catalog repairs and 12-act guide: independent bounded recheck

Date: 2026-12-08. **Result: bounded catalog/guide component ACCEPTED, with three P3 observations and no P1/P2 found.** This does not sign off the runtime, verifier, policy, work orders, the existing-store CLI readers, or an installed wheel.

Reviewer: Claude Sonnet 5.5, selected explicitly for an independent read of native Codex repairs (router had no match; heuristic Sonnet 53%). Fresh review, no nested agents, no network, model/service/inference, canonical Store, evaluator/holdout or character-memory access. Only synthetic fixtures and the committed catalog JSON were read. No actual model directory or weight file was opened. No production file was edited, nothing was committed, and existing dirty work was preserved.

Owned output: this report and `tests/test_pantheon_catalog_guide_recheck.py`. No existing test was edited.

## Identity

Checkout `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87` (before and after). Every scoped source hash matched the brief before and after the review.

| File | SHA-256 (before = after) |
|---|---|
| src/hive/pantheon_catalog.py | `6fcbd04636d2a493a1d8a2426e55a65ee5af8ce615147018d560164668056101` |
| src/hive/pantheon_cli.py | `f4201005d7ad9b57927b26a9fec5053c06050909dd98ebd9c71e1e4502b6193a` |
| src/hive/pantheon_guide.py | `db0608c33d16e4445e2701e740f55ed5bdf0b68800f4b2db3734586f42abd136` |
| src/hive/resources.py | `d4bd9ce995433d70a462cbe3d2229cf35721ae4d5c0095a36284eed639a7640a` (untracked, parent-repaired) |
| configs/pantheon-model-catalog.json | `415ef28ebf8e04bac4fa10428d951397d26e25edf9b89faf764bd46ea71eb63e` |
| build/unified-v4-20261208/CATALOG.md | `e953c11743eeb84bda8b64ec6cccd89a4dc6c9209c2951e07b7abdda174023d5` |
| tests/test_pantheon_catalog.py (original) | `74a65455…25e81d1` |
| tests/test_pantheon_catalog_cli_review.py (independent) | `c1aba5d1…e68b5` |
| tests/test_pantheon_catalog_fixes.py | `832d903d…19d82` |
| tests/test_pantheon_tutorial_acts.py | `f22060f5…ec47` |
| tests/test_pantheon_catalog_guide_recheck.py (new, mine) | `7c84ec4ceaa0b4d48ef71c940b47b647aac8668b53c04a1cb2d1ecdd24dd7ec1` |

Runtime/verification/policy/work_orders hashes were sampled and did not change during this review: `8401c851…03782`, `1a1a3dda…b044`, `4f061184…0ba`, `c9d7abe0…e61`. They are not frozen by this review.

I read AGENTS.md, README.md, docs/brief.md, CATALOG_CLI_REVIEW.md (R1-R9), CATALOG_FIXES.md, TUTORIAL_ACTS.md, CATALOG.md, the full catalog module, the guide module, `resources.py`, the CLI catalog/guide branches, the fix tests and spec attachment §§4.2, 4.5, 6.3, 7.2, 10.

## Commands and counts

Environment for every command: workdir `C:/hive-work/cmp`; `PYTHONPATH=C:/hive-work/cmp/src`, `PYTHONDONTWRITEBYTECODE=1`, `HIVE_RESOURCE_FIXTURE=1`, `HIVE_RUNTIME_PROFILE=development`, Python 3.11, `-B -m pytest -p no:cacheprovider`.

1. Catalog suites, runtime reader excluded:
   `pytest -q tests/test_pantheon_catalog.py tests/test_pantheon_catalog_fixes.py tests/test_pantheon_catalog_cli_review.py -k "not existing_store_readers"`: **76 passed, 1 deselected, 7.78s**. This reproduces the author's count; the author's figure was not used as evidence.
2. Guide, existing guide-18 presentation test and packaging:
   `pytest -q tests/test_pantheon_tutorial_acts.py tests/test_pantheon_packaging.py "tests/test_pantheon_cli_surface.py::test_guide_all_editions_levels_packs_have_real_or_honest_controls"`: **8 passed, 11.53s** (4 act tests, 3 packaging, 1 guide-18).
3. After adding my file, the whole scoped set (1 + 2 + new file) in one run: **88 passed, 1 deselected, 1 xfailed, 18.34s**. The xfail is the strict, intentional P3-1 reproduction below.
4. New file alone: 4 passed, 1 xfailed, 1.86s.

Not run, deliberately: `test_cli_existing_store_readers_do_not_touch_any_file` in the independent review file, and the broader CLI-surface, runtime, verification, policy, work-order and projection suites. That test builds a queued job and runs `pantheon inspect JOB --canonical`, which depends on the runtime/verifier/policy/work-order sources still under concurrent integration. The earlier reviewer already saw it fail with `ContractError` while those files changed. It is a runtime check, not catalog evidence, and is left to the final integrated validation. Failures from it would not be attributable to the catalog or guide.

Extra read-only probes (scratch scripts, outside the repo): the committed artifact's invariants, 27 edition/level/pack guide combinations, and 8 fresh CLI invocations with synthetic catalogs.

## Original findings, re-verified independently

| ID | Verdict | Evidence beyond the author's tests |
|---|---|---|
| R1 sanitized exports | Closed | `public_inventory` builds a detached object from explicit key lists and type checks. `write_public_export` refuses unknown catalog fields and projects every string. The 338-row default catalog exports with all model IDs preserved. See P3-1 for the narrow free-text exception. |
| R2 reparse points | Closed | `checked_root` reuses the projection `lstat`/reparse check for root and ancestors. Descendants use `lstat` with the 0x400 attribute and a resolved-containment test. The real junction tests (root, ancestor) pass. |
| R3 metadata never authority | Closed | `evaluate_fit` is constant `eligible: false` with `metadata_incomplete` and `authenticated_feasibility_not_evaluated`. All 338 committed rows evaluate ineligible. Matches spec §6.3: this module has no authenticated policy/resource receipts. |
| R4 closed schema | Closed | `validate_catalog` is one schema for library and CLI. A fresh CLI run on a synthetic file with `license_verified`/`trust: verified`/`installation: observed` returned the row as `not_observed`/`unknown`/`false` and 0 rows for `--require-license MIT`. An extra `eligible` field was refused. |
| R5 all-source conflicts | Closed | Observations are compared over all sources, including blank primary. Disputed fields become null and the row is conflicted. Committed artifact: exactly one conflict (`lyuwenyu/RT-DETR:r18` category: `segmentation` in seed.tsv vs `vision-detection` in csv+sqlite), one conflicted row, category null. |
| R6 bounds | Closed, with P3-2 | Global lazy budget, strict integer 0..10000. Unit tests prove empty directories debit the budget and zero does no observation. |
| R7 installed config | Closed | `_SOURCE_LAYOUT` requires `resources.py` to be exactly `<root>/src/hive/resources.py` and `pyproject.toml` to exist. A site-packages copy or one inside a venv under the repo falls to package data. The subprocess test passes. |
| R8 strict filters | Closed | Filters validated at the library boundary. |
| R9 install counts | Closed | `CATALOG.md` lines 39-41 now say installation mappings are "not established" and the imported-positive count is not an installed-candidate count. The artifact has `installed_observed: 0` and every row `not_observed`. |

Corrected artifact checked directly: 338 models, 1 category conflict, 338 `source_assertions` (evidence_status only), tally `unknown: 338`, `license_verified`/`runtime_verified`/`installed_observed` all 0. `validate_catalog` round-trips it unchanged.

Normal candidate queries are preserved. In-library: `publisher="liquidai"` returns 23, `license_hint="apache-2.0"` returns 1, `max_params=8e9` returns 260, `category="language"` plus a 1e9 cap returns 40 via CLI. `--require-license` returns 0 for every value, correctly, since nothing is verified. No false verified/installed label appears in any committed row, CLI output or fixture.

## Guide: 12 acts

Checked against spec §7.2 text, using literals in my own test rather than the module constant.

- Exactly 12 acts, numbered 0-11, in order intro, S01, P11, S07+P12, P02, P03, P05, P07, P13, first quest, P10, nightfall. All 27 valid edition/level/pack combinations were enumerated (my test covers every valid one via the registry); all gave identical IDs and slots.
- Slot IDs are qualified (`slot:place:P11`). The pack changes only labels (Greek example: `The Gates · Permission request`, `Atlas · Resources` plus `The Pillars · Resources`). Plain labels always stay beside theme names; under `plain` the label equals the plain name.
- All 14 places are listed at every level. At Simple, P04/P09/P13/P14 are `hidden` with `report-card:P01`, P08 `tab:P07`, P11 `tab:P10`, P12 `tab:P01`, matching §4.5 and §4.2.
- The existing seven controls keep their IDs and order: stop, permissions, activity, memory, data_export, limits, why_result. Memory is honestly `unsupported`.
- Completion is `not-tracked` on every act. Progress is `submitted:false, completed:false` unless an existing bound job is given. The guide has no persistence path. Text rendering includes every act and place. No Store, model or network call occurred.

Assumption, not a defect: spec §7.2 names slot references for 9 of the 12 acts only. The mapping of intro to P01, first quest to S01+S05+P06 and nightfall to S12+P13 is the author's interpretation, and TUTORIAL_ACTS.md says so. A later spec edit would be a one-line table change.

## Remaining issues (all P3, none blocking)

- **P3-1: forward-slash UNC text is not sanitized in public export** (`pantheon_catalog.py:765`). The strict-xfail test `test_public_export_sanitizes_forward_slash_unc_text` shows that `//synthetic-host/private/owner.txt` in a catalog free-text field (for example `strengths`) survives `write_public_export` verbatim. The author's backslash UNC, drive paths, leading-slash POSIX paths and `file:` are blocked. `~/…`, `../…`, `$HOME/…` and private-LAN `http://192.168…` source URLs also pass, as ordinary text. Free text comes only from supplied catalog metadata; the inventory side uses a strict label regex; the R1 structural leak is closed. This slightly overstates "local path syntax is sanitized". When fixed, `strict=True` turns the test into a hard failure so the marker is removed.
- **P3-2: output-truncation is unreachable** (`_scan_root`, lines 669-675). `listed` never exceeds `files`, and the `files >= limit` guard fires first, so `output_limit` is never set; `output_truncated` is always false. Traversal truncation is reported correctly and conservatively. Dead branch, not a wrong claim in behavior.
- **P3-3: evidence-status handling is misdescribed, and CATALOG.md is stale.** The 338 "differences" are one encoding apart, not disagreement: seed.tsv uses `V` (120 rows) and `C` (218 rows), while csv and sqlite use the matching prose ("primary listing checked; weights not tested", "candidate; source/size needs recheck"), perfectly aligned row for row. CATALOG_FIXES.md describes them as differing claims at different scopes. The effect is conservative (unified status null, all 338 `unknown`, raw values retained as assertions), but a harmless label was discarded. `CATALOG.md` line 36 still reports the old 120/218 tally, which disagrees with the artifact's `unknown: 338`; only the installation wording was updated.

## Limits

- Metadata-only on synthetic fixtures. No real model census, license clearance, trust authority, hardware admission or runtime quality is established. Runtime admission is intentionally not implemented by this module.
- Filesystem checks are not an atomic OS-handle sandbox against concurrent hostile replacement (the author states this too). The junction tests are Windows-only; I did not test creating symlinks.
- The prebuilt `build/unified-v4-20261208/wheel/` is stale (no guide module); I did not build or install a wheel. The `_data` copy path is `setup.py`'s job. Installed-wheel behavior awaits separate final validation.
- The guide claim is limited to the twelve acts, labels, hidden-place access, the seven controls and no persisted completion/effects. The onboarding UI, scratch-site walkthrough execution and runtime progress-from-job were not exercised here.
- Router/provider selection above is coordinator provenance, not a measurement of mine.

## Handoff

Accept the bounded catalog repairs (R1-R9) and the 12-act offline guide as component-correct on the hashes above. Open items for owners: P3-1 sanitizer variants and one wording fix in the `CATALOG.md` evidence-status line and the CATALOG_FIXES description (P3-3). Full runtime, existing-store readers and installed-wheel validation remain pending after the integration owners freeze.
