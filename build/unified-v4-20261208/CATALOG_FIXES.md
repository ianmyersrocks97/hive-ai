# Catalog review repairs, 2026-12-08

R1-R6 and R8 are repaired in the assigned catalog module and catalog-only CLI
branch. This is local staging evidence, not full-runtime acceptance or deployment.
The parent owns R7 (`resources.py`) and R9 (`CATALOG.md`).

Verified checkout before and after: `C:/hive-work/cmp`, `build/prototype`, HEAD
`561aa33f0887cd6b1d135939e04327a4ba83fd87`. Worker: native Codex, assigned Sol high
by the parent; no nested workers or model/provider calls. Read the repository
AGENTS, README, brief, independent review/tests, existing catalog/CLI tests,
projection path helper and supplied spec selection section 6.3. Scope and
authorization came from the parent's fresh packet. No private memories,
evaluators, holdouts, canonical Store, real model directories, service changes,
downloads, inference, network, commits, resets, cleanup or publication were used.
Existing dirty/untracked work was preserved.

## Final behavior

- **R1:** `public_inventory` constructs detached nested objects from explicit
  allowed fields and validates the retained primitive types. Unknown keys in
  machine/memory/GPU/devices, roots/entries, skipped rows, counts, evidence,
  unknown counts and limits cannot be copied through. Labels are checked as
  single safe labels; local path syntax, controls and unsafe strings become
  `unknown`. `write_public_export` validates and projects the catalog too,
  including lineage, source assertions and conflict observations; unknown
  catalog fields are refused. Source URLs require HTTP(S), a hostname and no
  credentials; explicit/percent-encoded local path syntax is sanitized.
- **R2:** Inventory roots reuse `pantheon_projection._root`, which checks every
  ancestor with `lstat` for symlinks and Windows reparse attributes. Descendants
  use `lstat`, reject symlinks/reparse points and require resolved containment.
  Real disposable junction tests cover selected roots, root ancestors, immediate
  descendants and nested descendants. No weight contents are opened.
- **R3:** `evaluate_fit` always returns `eligible: false` with
  `metadata_incomplete` and `authenticated_feasibility_not_evaluated`. There is
  no authenticated feasibility/evidence contract in this metadata API; caller
  booleans cannot authenticate policy, trust/license, compatibility, runtime,
  resource admission or task constraints. Diagnostic checks also require actual
  boolean flags, known quantization spelling, positive fit/trust labels and an
  explicit false conflict flag. Runtime admission remains with its existing
  selection authority.
- **R4:** `validate_catalog` is the shared closed candidate schema used by both
  library query and CLI loading, including the default catalog. Known authority
  fields are normalized to candidate metadata, not-observed installation,
  unknown trust/quantization/fit and false license/runtime flags. Extra fields
  such as `permissions`, `arbitrary_authority` or `eligible` are refused, including
  nested unknown lineage/source/observation fields. No file path is a trusted
  authority source. License hints remain queryable, but no supplied boolean or
  hint can satisfy `require_license` without an authenticated evidence contract.
- **R5:** Reconciliation compares all distinct nonempty values across every
  source, without mutating parsed inputs. Disagreements in the established six
  reconciled facts (category, publisher, specialization, license hint, runtime
  hint, parameter estimate) retain typed values and source IDs in conflict
  observations. Any such conflict or duplicate marks the row conflicted, and
  disputed unified fields become null. Blank first-source fields cannot hide
  later disagreement. Other source-specific text differences are retained as
  `source_assertions`; the unified field becomes null without turning source
  prose into a model eligibility gate. Schema loading also fixes historical
  false conflict flags and suppresses their chosen disputed filter values.
- **R6:** `max_listed` requires an actual integer from 0 through 10,000; bools,
  fractional values and negative values are refused. The default is 500. Roots
  consumed, directory entries inspected, model files observed and output entries
  each have a shared global allowance, across all roots. Traversal uses lazy
  `os.scandir`; empty directories and nonmatching files debit the entry budget.
  At most one entry/root lookahead detects truncation without inspecting that
  item's metadata. Directory depth is at most four below the root. Zero consumes
  no roots and observes no filesystem metadata; it reports unevaluated/truncated
  coverage conservatively. Root and aggregate traversal/output truncation are
  distinct flags, with per-root reasons and explicit limits. Numbers are partial
  observed counts, not an absence census. These are metadata checks in a trusted
  local process, not an atomic OS handle sandbox against hostile concurrent
  filesystem replacement.
- **R8:** The library validates its own optional string filters, empty filters,
  strict nonnegative integer parameter budget, model rows, IDs/duplicates,
  parameters, lineage, sources, counts, conflicts and source assertion shapes.
  Malformed metadata raises deliberate `CatalogError`. Query returns detached
  normalized candidates and retains ordinary category/publisher/license-hint
  and parameter-budget filtering.

## Corrected deterministic artifact

Only the three known metadata members were read from the authorized attached
ZIP using `zipfile`, with a 2 MiB uncompressed member/read limit and exact
expected SHA-256 checks. Nothing was extracted or executed; `registry.py` was
not opened. Repeated `build_catalog(..., generated_at="2026-12-08")` outputs
were byte-identical before writing `configs/pantheon-model-catalog.json`.

| Input member | SHA-256 | Bytes |
|---|---|---:|
| hive_models.csv | `747a1aaa2fbd2a5c4f49e32427e0af0843603352a11331cf7b8287b33c93acf5` | 147726 |
| seed.tsv | `bc918de7ff1de2c153382bdbd517cf0096559c9a56ad4110cae0da166870398a` | 53046 |
| hive_models.sqlite | `f21f14c69d4e56b7660355f0c59575e6ca62067f500270f57860fddebb39e0b6` | 229376 |

Final artifact: **338 candidates, one reconciled category conflict and one
conflicted model**, plus **338 non-gating evidence-status source assertion
differences**. `lyuwenyu/RT-DETR:r18` has null unified category and the source
category values/provenance retained. The differing evidence-status prose is
`primary listing checked; weights not tested` versus
`candidate; source/size needs recheck`. Those are source claims at different
scopes, not proof of contradictory model identity or capability. Each row keeps
both source assertions; its unified evidence status is null. Consequently the
corrected artifact's evidence-status tally is `unknown: 338`. This supersedes
the earlier report's selected-primary evidence-status tally, while its 338
model/one category-conflict counts remain valid. Positive imported license,
runtime and installation evidence counts remain zero; candidate installation
mappings and actual machine candidate presence remain unknown.

## Verification

All commands ran in the checkout, using Python
`C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe`, with
`PYTHONPATH=C:/hive-work/cmp/src`, `PYTHONDONTWRITEBYTECODE=1`,
`HIVE_RESOURCE_FIXTURE=1`, `HIVE_RUNTIME_PROFILE=development`, `-B` and
`-p no:cacheprovider`. Synthetic fixture files and disposable Stores only.

```
python -B -m pytest -p no:cacheprovider -q --tb=short tests/test_pantheon_catalog.py tests/test_pantheon_catalog_fixes.py tests/test_pantheon_catalog_cli_review.py tests/test_pantheon_cli_surface.py tests/test_pantheon_packaging.py
87 passed in 54.51s

python -B -m pytest -p no:cacheprovider -q --tb=short tests/test_pantheon_catalog.py tests/test_pantheon_catalog_fixes.py tests/test_pantheon_catalog_cli_review.py -k 'not existing_store_readers'
76 passed, 1 deselected in 7.06s
```

The first command includes all **36 independent review cases**, including the
previously transient canonical read-only CLI reader, and all **33 added gap
cases**. The second intentionally isolates the runtime-dependent reader for
catalog evidence; that reader is not skipped or masked in the complete first
run. The independent test and original catalog tests were not edited, xfailed
or weakened. Original review baseline (reported by that reviewer, not rerun by
this repair worker): 17 passed/27 failed across original catalog + independent
review, with 26 catalog/resource failures and one in-flight runtime failure.

Gap cases check affirmative caller flags without authenticated feasibility,
preserved metadata and detached query results, malformed nested row/filter
types, all-source typed provenance without input mutation, source prose versus
category conflicts, retained-field/label path injection, deep projection
detachment, shared multi-root budgets, lazy empty-directory traversal, zero
root consumption, depth reporting, hard bounds and selected-root/ancestor
junctions. Existing tests also prove fixture weight bytes are never opened.

Own catalog/CLI/artifact hashes stayed fixed through both final runs. Runtime,
verification, policy and work-order hashes sampled during the broader run were
unchanged at close, but no before-start freeze was provided. The guide owner
reported an additive tutorial change during that broader run. Therefore its
runtime/guide/CLI observations are integration evidence, not frozen full-runtime
certification. The parent will perform final integrated verification after all
owners hand off. No browser, live URL, real model census, license clearance,
hardware/resource feasibility or runtime quality claim is made here.

## Source hashes and release of ownership

| File | Before SHA-256 | After SHA-256 |
|---|---|---|
| src/hive/pantheon_catalog.py | `3bd7a7257035292dbe1964caa7845a9befddc636a63840b64aad8491c24a2a98` | `6fcbd04636d2a493a1d8a2426e55a65ee5af8ce615147018d560164668056101` |
| src/hive/pantheon_cli.py | `69274ab4c11421d0290cb3435dd7607aa5f231f82b976609b4c60d5234368bec` | `f4201005d7ad9b57927b26a9fec5053c06050909dd98ebd9c71e1e4502b6193a` |
| configs/pantheon-model-catalog.json | `91e50e59aec26c08c8bb4b37bf8881b0118977ba67584e808875bb8f4fd87850` | `415ef28ebf8e04bac4fa10428d951397d26e25edf9b89faf764bd46ea71eb63e` |
| tests/test_pantheon_catalog_fixes.py | absent | `832d903de7351c201d923ec3998e524d33625841eefa422360144d1345b19d82` |
| tests/test_pantheon_catalog.py | `74a65455aa845a96c3cd760c96204f790c5fd78242c98a151f70050cf25e81d1` | same |
| tests/test_pantheon_catalog_cli_review.py | `c1aba5d11ef78e264816117b8de12581a89c850286cabc9c78693cb9825e68b5` | same |

Integration dependencies sampled during run and at close:

| File | SHA-256 at both observations |
|---|---|
| pantheon_runtime.py | `8401c851e78fe9c2f0777a074035a4a2d07b47c8a02f10c1d9e9819411b03782` |
| pantheon_verification.py | `1a1a3dda5ebe5f088a17b55fef3e3275847004b5f31ccb7fd3f27d861147b044` |
| pantheon_policy.py | `4f061184a6c624db7bc0ed60558af36da90e3e2660193501c577a49b23dd90ba` |
| work_orders.py | `c9d7abe02277db21c266b2de4cc8ad4cfe2dc4edbb7196fc9dfd5c3f3168fe61` |

The modified catalog, catalog-only CLI branch, corrected config artifact, added
gap tests and this report are released to the parent. Original tests remain
unchanged. No runtime/guide/projection/source-owner files were modified.

## 2026-12-08 dated correction after independent recheck (P3-1–P3-3)

The earlier "338 non-gating evidence-status source assertion differences"
interpretation above was wrong: seed.tsv's documented `V` and `C` are encodings
of the matching CSV/SQLite prose, not differing claims. Re-reading only the three
known bounded metadata members verified all 338 row identities and aligned
statuses across sources. The importer now normalizes `V` to `primary listing
checked; weights not tested` and `C` to `candidate; source/size needs recheck`.
The deterministic re-import therefore restores 120 and 218 metadata hints, zero
unknown evidence statuses, and zero evidence-status source assertions. Unknown
codes stay uninterpreted. This gives no runtime verification or admission.
The one material category conflict (`lyuwenyu/RT-DETR:r18`) and all original
source hashes/provenance remain unchanged. Artifact SHA-256:
`6c732294e7251de84e8c24b80a3f5879b0a4ccb0578cb72cb204244c3016ec48`.

The P3 public exporter also sanitizes forward-slash UNC, home/relative/environment
paths, nested percent encodings and local/nonpublic URL syntax offline. Public
metadata links and model IDs remain available. The former independent strict
xfail reproduction is now an ordinary assertion. Finally, the unreachable
`output_limit` scan branch was removed: shared traversal budgets bound output,
and `output_truncated: false` remains compatible and truthful. Earlier review
results and source identities above describe their historical state; see
`CATALOG_POLISH.md` for the new hashes, checks and limits.
