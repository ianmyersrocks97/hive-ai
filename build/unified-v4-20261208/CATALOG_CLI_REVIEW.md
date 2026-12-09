# HIVE v4 catalog and CLI independent correctness review

Date: 2026-12-08. **Changes requested; catalog/CLI sign-off withheld.**

Verified before work and again at close: `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`. This is a fresh-context review, not a full-runtime completion claim. Reviewer runtime: Codex Sol high, as assigned. Router/provider comparisons in the packet are supplied coordinator provenance, not independently measured here. No nested agents or other model calls were made.

Only `tests/test_pantheon_catalog_cli_review.py` and this report were authored. Existing dirty/untracked work was preserved. No commits, network, deployment, service changes, model load/download/inference, canonical Store access, private evaluator/holdout access, or agent/character memory access occurred. All shell execution used an explicit checkout workdir. Tests used disposable fixtures and `HIVE_RESOURCE_FIXTURE=1`. The tests invoke real fresh CLI subprocesses; the only execution-admission fixture is the existing suites' fixed 8 GiB free-disk response. Synthetic `.gguf` fixtures contain a few bytes; actual model files were neither scanned nor opened.

Read: checkout `AGENTS.md`, `README.md`, `docs/brief.md`, `build/unified-v4-20261208/CATALOG.md`, `CLI_SURFACE.md`, `docs/PANTHEON_RUNTIME.md`, catalog/CLI original tests, relevant catalog/runtime/verifier/projection/resource/Store dependencies, and attachment sections 3.4, 4.5, 6.3, 7.1 and 10. The report paths in the assignment resolve inside `build/unified-v4-20261208`, not the repository root.

## Reproduction setup

Run from `C:/hive-work/cmp` in PowerShell:

```powershell
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:HIVE_RESOURCE_FIXTURE = '1'
$env:HIVE_RUNTIME_PROFILE = 'development'
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONPATH = 'C:/hive-work/cmp/src'
$PY = 'C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe'
```

Each command below uses that same workdir and environment. `-p no:cacheprovider` and `-B` avoid repository pytest/bytecode writes. No failed assertion is skipped, xfailed, or converted into an expected pass.

## Findings

### R1 — P1: public inventory is a shallow copy, not a privacy projection

Location: `src/hive/pantheon_catalog.py:552` (`machine` at 557; `entries` at 560; `skipped`/counts/evidence at 561–564), `write_public_export` at 568.

Reproduce:

```powershell
& $PY -B -m pytest -p no:cacheprovider -q tests/test_pantheon_catalog_cli_review.py -k public_inventory_projects_nested_fields
```

Observed: both tests fail. Add the synthetic string `C:/synthetic-private-fixture/owner-secret.txt` under an extra nested key in machine, entries, skipped, counts, evidence or unknown_counts. `public_inventory()` and `write_public_export()` retain it verbatim. `machine=` is already an exposed injection point; `write_public_export()` also copies the catalog wholesale. No actual private path was read to reproduce this.

Expected: construct a detached object from an explicit nested field/type allowlist; refuse or omit unrecognized data before describing an export as path-free. Validate labels too. The current generated default inventory is narrower than this API, so this finding does not assert that the historical exported snapshot already leaked private content. Priority is high because this function is the declared sanitation boundary for future public exports. The separate `pantheon projection export` implementation does not call this helper and is not implicated by this reproduction.

### R2 — P2: inventory follows Windows junctions beyond the selected tree

Location: `src/hive/pantheon_catalog.py:471`, `:485`, `:493`, `:514`.

Reproduce:

```powershell
& $PY -B -m pytest -p no:cacheprovider -q tests/test_pantheon_catalog_cli_review.py -k inventory_does_not_follow_disposable_junction
```

Observed: two real Windows junction fixtures, one immediately under the root and one nested, each expose an outside sibling's 22-byte synthetic `.gguf`; both inventories report one observed file instead of zero. `_scan_root` does not reject links; `_collect` rejects only `is_symlink()`, which is false for these junctions. Root links are also unchecked by inspection. No real outside/private paths were visited.

Expected: reject symlinks/reparse points at selected roots, ancestors and descendants before traversal, and constrain resolved paths. Use `lstat`/Windows reparse attributes, as the existing public projection module does. A normal top-level symlink also lacks a rejection in `_scan_root` by source inspection, but the executable link evidence here is specifically junctions. This is a metadata-boundary failure, not evidence of weight-content reads.

### R3 — P2: eligibility and library license filtering accept unproven/failed values

Location: `src/hive/pantheon_catalog.py:347`, especially 352–359; `query` at 384–387.

Reproduce:

```powershell
& $PY -B -m pytest -p no:cacheprovider -q tests/test_pantheon_catalog_cli_review.py -k 'fit_rejects_unproven_or_failed_gates or library_license_filter_requires_boolean_evidence'
```

Observed: ten failures. Starting from an otherwise affirmative fixture, each separate change still produces `eligible: true, reasons: []`: `license_verified="false"`, `runtime_verified="false"`, `quantization=null`, empty quantization, `profile_fit=false`, null profile fit, unknown trust, quarantined trust, or `conflicted=true`. The library's `require_license="MIT"` also accepts `license_verified="false"`.

Expected: strict boolean/evidence checks, explicit recognized positive fit/quantization/trust values, conflict refusal, and no eligibility without the additional feasibility gates promised by spec 6.3. If those gates are outside this metadata module, its result must remain metadata-incomplete rather than claiming eligibility. Ordinary importer-produced rows do correctly remain ineligible; no current runtime model assignment or actual permission bypass was demonstrated.

### R4 — P2: custom CLI catalogs can carry fabricated verification and arbitrary authority-shaped fields

Location: `src/hive/pantheon_cli.py:116`–139; `src/hive/pantheon_catalog.py:389`.

Reproduce:

```powershell
& $PY -B -m pytest -p no:cacheprovider -q tests/test_pantheon_catalog_cli_review.py -k 'cli_untrusted_catalog or cli_unknown_fields_rejected'
```

Observed: both tests fail. `catalog query --path <synthetic-json> --require-license MIT` returns a row whose supplied flags say license/runtime/trust verified, installed observed and eligible true. No verification receipt is required. An extra `permissions: {grant: true}` also survives `catalog list` unchanged, with exit 0. The top-level metadata disclaimer is present, but does not remove contradictory row claims.

Expected: validate a closed candidate-metadata schema, preserve unknown labels as unknown, and refuse or downgrade unauthenticated authority/installed/licensed/eligible fields. If verified catalog rows are intended, they require a separate authenticated source/evidence contract. This reproduction proves misleading JSON/filter results; it does not prove those extra fields grant runtime authority.

### R5 — P2: reconciliation loses conflicts and emits false row-level conflict flags

Location: `src/hive/pantheon_catalog.py:297`–308 and `:331`.

Reproduce:

```powershell
& $PY -B -m pytest -p no:cacheprovider -q tests/test_pantheon_catalog_cli_review.py -k 'cross_source_disagreement or later_sources_disagreement'
```

Observed: two failures. CSV category Text vs TSV category Vision yields a top-level conflict but `models[0].conflicted` is false: that flag considers duplicate IDs only. If the primary row's category is absent, later Text and Vision sources yield no category conflict at all; both comparisons are against the still-empty primary, then the first value silently fills it. The latter unit uses precisely the parsed-row shape with three synthetic sources to isolate reconciliation.

Expected: compare all distinct nonempty source values per field, retain disagreement/source provenance, and mark the model conflicted for any unresolved field conflict. Do not silently promote a preferred field value into a trusted selection input.

### R6 — P2: inventory's listing cap is not a global traversal/file budget

Location: `src/hive/pantheon_catalog.py:464`, `:485`, `:494`, `:502`, `:508`–518.

Reproduce:

```powershell
& $PY -B -m pytest -p no:cacheprovider -q tests/test_pantheon_catalog_cli_review.py -k 'inventory_file_budget or inventory_requires_positive or inventory_zero_budget'
```

Observed: four failures. With three publisher directories each containing three tiny fixtures, `max_listed=2` reports four model files: the per-directory allowance resets. Negative/boolean limits are accepted, and zero still observes one top-level file. An additional instrumented disposable 40-empty-directory probe with `max_listed=1` enumerated 40 children and called `iterdir` 41 times, returning `truncated:false`. The eager `sorted(iterdir())` consumes an entire directory before caps are checked; empty/unmatched directories do not debit the allowance. Depth is bounded, breadth and supplied-root count are not. At defaults, up to 500 top-level entries can each collect 500 files per root, before considering unmatched-directory traversal.

Expected: define and enforce a shared budget for roots, visited directory entries and files, validate limits strictly, honor a zero allowance without observation, and report traversal truncation separately from output-list truncation. If `max_listed` is intentionally only a presentation limit, add a separately documented finite traversal budget; the current implementation does not provide one.

### R7 — P2: installed defaults may select an unrelated ancestor configs directory

Location: `src/hive/resources.py:8`–20.

Reproduce:

```powershell
& $PY -B -m pytest -p no:cacheprovider -q tests/test_pantheon_catalog_cli_review.py::test_installed_defaults_ignore_unrelated_site_packages_configs
```

Observed: a subprocess imports an unchanged copy of the real resource module from synthetic `<tmp>/site-packages/hive/resources.py`. Both packaged `_data/fixture.json` and unrelated `<tmp>/configs/fixture.json` exist. The helper returns the unrelated file. `parents[2]` is assumed to be a source checkout without verifying the source layout. In a conventional wheel install this corresponds to an unrelated `Lib/configs` directory. Source-checkout CWD shadowing is correctly avoided; this is a different installed-layout case. Only the production helper and empty package initializer are executed in this fixture.

Expected: use checkout defaults only after verifying a source-checkout layout/identity; installed packages must use package data regardless of an unrelated ancestor configs directory. No full wheel build/install or installed production environment was modified for this check.

### R8 — P2: the public library query API lacks strict filter validation

Location: `src/hive/pantheon_catalog.py:368`–380.

Reproduce:

```powershell
& $PY -B -m pytest -p no:cacheprovider -q tests/test_pantheon_catalog_cli_review.py::test_library_filters_require_strict_types
```

Observed: three failures. Boolean and fractional `max_params` values are silently accepted as numeric budgets. A numeric category throws an incidental `AttributeError` instead of a deliberate invalid-input error. The CLI adds some of its own validation, but the advertised library API does not share it.

Expected: validate `type(max_params) is int`, nonnegative range, and optional string filters at the library boundary; validate row shapes there as well. Return a consistent `CatalogError`/documented invalid-input result.

### R9 — P2 documentation: zero imported installation flags are not proof of zero installed candidates

Location: `build/unified-v4-20261208/CATALOG.md:39`; `src/hive/pantheon_catalog.py:264` (installed count) and `:333` (every imported row is hardcoded not_observed).

Inspect/reproduce the source claim without scanning any real models:

```powershell
Select-String -LiteralPath build/unified-v4-20261208/CATALOG.md -Pattern 'Installed among catalog'
Select-String -LiteralPath src/hive/pantheon_catalog.py -Pattern 'installed_observed|installation.*not_observed'
```

Observed: the report says **Installed among catalog candidates: 0**. The importer performs no model-ID/revision-to-file reconciliation; it sets every row to not_observed before summing observed flags. The separate directory inventory is only aggregate file metadata and does not prove candidate absence.

Expected: say “candidate installation mappings not established” / unknown. A zero may describe imported rows with positive installation evidence, with that exact scope; it cannot describe installed candidate absence. No installation census was attempted during review.

## Test results and limits

Original suites command:

```powershell
& $PY -B -m pytest -p no:cacheprovider -q tests/test_pantheon_catalog.py tests/test_pantheon_cli_surface.py tests/test_pantheon_runtime.py tests/test_pantheon_packaging.py tests/test_pantheon_projection.py tests/test_pantheon_verification.py
```

Observed: **94 passed, 23 failed, 117 collected, 108.14s**. The failures were the original exact-reference CLI test plus all 22 verifier tests, with `VerificationError: verifier implementation drift`. The runtime/verifier sources were concurrently edited during this run, and the registry still pinned the initial verifier hash when inspected. This is a failed in-flight integration run, not frozen-source proof and not 23 independently established CLI defects. No original failure was masked or any policy pin rewritten by this reviewer.

Final targeted command:

```powershell
& $PY -B -m pytest -p no:cacheprovider -q --tb=no tests/test_pantheon_catalog.py tests/test_pantheon_catalog_cli_review.py
```

Observed: **17 passed, 27 failed, 44 collected, 8.48s**. Breakdown: original catalog **8 passed**; new review **9 passed, 27 failed, 36 collected**. Of the 27 failures, **26** are the reproducible catalog/resource cases R1–R8. One is the read-only CLI integration regression described next. Counts include parameterized cases, not unique bugs. R9 is a source/documentation finding.

The first new-suite run was **7 passed, 25 failed, 32 collected, 10.88s**. Its full-file read-only CLI test passed. After correcting the installed-layout fixture to put its unrelated configs at the actual `parents[2]` location and adding four bounded/malformed-input checks, the final 36-case suite surfaced **`ContractError: contract contains non-JSON or nonfinite value`** from a fresh queued-job `pantheon inspect JOB --canonical`. The integration worker had changed runtime source in between. That assertion remains a genuine failure in the test file, not skipped. Reproduce with:

```powershell
& $PY -B -m pytest -p no:cacheprovider -q --tb=short tests/test_pantheon_catalog_cli_review.py::test_cli_existing_store_readers_do_not_touch_any_file
```

The current integration owner should re-run that case after completing its changes; this report does not assign its root cause to the frozen CLI/guide modules.

Positive evidence and its limits:

- All 8 original catalog tests pass in the final run. Ordinary imported candidates keep unknown trust/quantization/fit, not_observed installation, and false license/runtime flags; unknown parameter budget rows are excluded. Reconciliation sorts IDs; query preserves source-row order deterministically.
- New tests pass for source-CWD independence, missing Store no-creation, duplicate/nonfinite/boolean-parameter catalog refusal, 16 MiB catalog byte bound, public projection failure preserving the prior output, and metadata scan never opening fixture weight bytes.
- The final committed-WAL read-only test passes: it observes a value present in the live fixture WAL and compares **every Store file's name, SHA-256, size and mtime_ns** before/after. The first full CLI-reader run also preserved every Store file across inspect/list/status/guide/verifier-status and refused queued-job verification without execution or writes. The final full reader test cannot complete because of the new canonical-inspection error; no blanket current-CLI no-write certification is claimed.
- Original guide tests exercised all 18 valid edition/level/pack combinations, seven real/honestly unsupported controls, text rendering, restart/checkpoint progress and completion removal after output tampering. Those tests were among the original passing cases, but their dependency source changed during the suite.
- Required-fields VER/REF and queued-producer refusal were exercised by original CLI tests; exact-reference/reference-provenance acceptance remains **unresolved on the changed integration source** because its test hit verifier drift. A passing historical handoff is not substituted for this run.
- JSON CLI reads use 2 MiB (general acceptance/reference) and 16 MiB (catalog) bounds. `open_readonly` copies a stable main+WAL pair under a combined 512 MiB bound, with five attempts/two captures per attempt, into a temporary SQLite snapshot instead of opening source SQLite. These are implementation bounds, not concurrency stress proof.
- Inventory scans are synthetic metadata-only; no real model census, hardware/GPU admission, license truth, trust authority, broad capability verification, live URL, deployment, browser/device, producer/model quality, or full-runtime completion is established.

## Source identity

The three assigned frozen modules had identical before/after hashes. Dependent source changed concurrently; runtime validation is explicitly not source-frozen. Hash table and final identity follow.

| Source | Before SHA-256 | After SHA-256 |
|---|---|---|
| `src/hive/pantheon_catalog.py` | `3bd7a7257035292dbe1964caa7845a9befddc636a63840b64aad8491c24a2a98` | `3bd7a7257035292dbe1964caa7845a9befddc636a63840b64aad8491c24a2a98` |
| `src/hive/pantheon_cli.py` | `69274ab4c11421d0290cb3435dd7607aa5f231f82b976609b4c60d5234368bec` | `69274ab4c11421d0290cb3435dd7607aa5f231f82b976609b4c60d5234368bec` |
| `src/hive/pantheon_guide.py` | `042c67b635e85161d82ec527ae4ac19593b2e7cfe8dba516527dfeb05a242f77` | `042c67b635e85161d82ec527ae4ac19593b2e7cfe8dba516527dfeb05a242f77` |
| `src/hive/resources.py` | `7481948718a35946153b5c3287451c12a5773e35364d82bed87d863d14da5c02` | `7481948718a35946153b5c3287451c12a5773e35364d82bed87d863d14da5c02` |
| `src/hive/pantheon_runtime.py` | `17d497e034b529031fc3756854f7f2f90def523540345a5253b2277794e098e6` | `649baee30ef7a70e70afcab7f2fbbe8ac2341e5714a6a5df1efa0c3a1749f62c` |
| `src/hive/pantheon_verification.py` | `95adbf4f6610bca569285522c3433a2e14cfece035a6a9060b036ddea256ec69` | `1a1a3dda5ebe5f088a17b55fef3e3275847004b5f31ccb7fd3f27d861147b044` |
| `src/hive/pantheon_policy.py` | `absent` | `4f061184a6c624db7bc0ed60558af36da90e3e2660193501c577a49b23dd90ba` |
| `src/hive/work_orders.py` | `401b0bbf69ce019a244332286fab4c27b48f5005f50a9d43d1ea9d3fa7f1d34a` | `c9d7abe02277db21c266b2de4cc8ad4cfe2dc4edbb7196fc9dfd5c3f3168fe61` |
| `src/hive/selection_pipeline.py` | `edc68936a60f9c4dea60feee56bc5a45238a3d4400a90084843a1471675a3e00` | `edc68936a60f9c4dea60feee56bc5a45238a3d4400a90084843a1471675a3e00` |
| `src/hive/storage.py` | `011dfd092f0f34ccd7c0385a8ba7a10b78206b47c477150cef52bea5a8b22e92` | `011dfd092f0f34ccd7c0385a8ba7a10b78206b47c477150cef52bea5a8b22e92` |
| `src/hive/pantheon_projection.py` | `b906f1c7f3d980e32cf0b01b9838f43aac699dc557403679233b6b385e5405e5` | `b906f1c7f3d980e32cf0b01b9838f43aac699dc557403679233b6b385e5405e5` |
| `src/hive/pantheon_contracts.py` | `602062b4c9e4d0900e88f5a832f04c131a9765f209f2586166e2f6d402035d2a` | `602062b4c9e4d0900e88f5a832f04c131a9765f209f2586166e2f6d402035d2a` |
| `src/hive/cli.py` | `2ed99268d8cfafe3c26e65cac75c81de3730e9589b34108c10109ec56d9c55e1` | `2ed99268d8cfafe3c26e65cac75c81de3730e9589b34108c10109ec56d9c55e1` |
| `src/hive/task_control.py` | `eb8cb9a174ff7df612a48549a8ea5544d8c885e496e64681f58ba7499bf03688` | `eb8cb9a174ff7df612a48549a8ea5544d8c885e496e64681f58ba7499bf03688` |

The final sweep observed concurrent changes to runtime, verification, policy and work_orders. These are the states sampled at review boundaries, not a record of every intermediate edit. The CLI's runtime/verifier behavior must be rerun after integration stabilizes. The frozen catalog/resource reproductions do not rely on those changed modules for their direct assertions.

Additional SHA-256 identities:

- New regression test: `c1aba5d11ef78e264816117b8de12581a89c850286cabc9c78693cb9825e68b5`.
- `configs/pantheon-model-catalog.json`: `91e50e59aec26c08c8bb4b37bf8881b0118977ba67584e808875bb8f4fd87850`.
- `configs/pantheon-verifiers.yaml` at observed drift: `18bc19a510a4511c0213abae70fcb5c009032f190803eb3427f9c630bc15db74`; its `implementation_sha256` still named the initial verifier `95adbf4f6610bca569285522c3433a2e14cfece035a6a9060b036ddea256ec69`.
- Original catalog test: `74a65455aa845a96c3cd760c96204f790c5fd78242c98a151f70050cf25e81d1`.
- Original CLI surface test: `c190f0ce1309f2c570fd8a6bb0c97bde4489d2150086b44ac29a0342a0ed7319`.
- Runtime documentation: `2d085b54fce4ad7c8633af63e35a7abc1a55e9006a5088e67b50320cbc51e9eb`.

No production file was edited by this reviewer. The owning integration worker should resolve its source/pin mismatch and canonical-inspection regression; catalog/CLI owners should fix R1-R9 and rerun the unmasked tests before requesting sign-off.

