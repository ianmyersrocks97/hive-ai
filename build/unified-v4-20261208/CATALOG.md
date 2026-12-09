# Pantheon model catalog (metadata import)

Generated 2026-12-08 from the supplied HIVE model-registry seed export. This is a
**metadata candidate catalog plus a read-only installed-file snapshot** — not a
census, benchmark, license clearance, admission decision or runtime binding.

## Evidence stance

- Supplied listing presence is **not** installation, usability, qualification or
  licensing. Every imported record carries `installation: not_observed`,
  `license_verified: false`, `runtime_verified: false`, `quantization: unknown`,
  `profile_fit: unknown`, `trust: unknown`.
- `evaluate_fit()` therefore returns `eligible: false` for every candidate; the
  deterministic importer never authorizes a download, load or assignment.
- Unknown sizes are retained as unknown and excluded by budget filters rather than
  treated as zero. Unknown licenses never satisfy a `require_license` filter.

## Sources (hashed, format quirks recorded)

| Source | SHA-256 | Bytes | Entries | Quirk |
|---|---|---:|---:|---|
| `hive_models.csv` | `747a1aaa2fbd2a5c4f49e32427e0af0843603352a11331cf7b8287b33c93acf5` | 147726 | 338 | header carries UTF-8 BOM |
| `seed.tsv` | `bc918de7ff1de2c153382bdbd517cf0096559c9a56ad4110cae0da166870398a` | 53046 | 338 | pipe-delimited despite `.tsv`; `params_m` is in millions |
| `hive_models.sqlite` | `f21f14c69d4e56b7660355f0c59575e6ca62067f500270f57860fddebb39e0b6` | 229376 | 338 | read-only temp copy, fixed projection, no user SQL |

Attached `registry.py` was inspected as text only and **not executed**. No archive
member was extracted to disk beyond the disposable read-only SQLite copy.

## Import result

- Models: **338** unique ids; exact-id reconciliation across all three sources.
- Duplicate ids within a source: **0**.
- Cross-source field conflicts: **1** — `lyuwenyu/RT-DETR:r18` category is
  `segmentation` in one source and `vision-detection` in another; both values are
  retained in `conflicts` rather than silently merged.
- Evidence-status metadata hints: **120** "primary listing checked; weights not
  tested", **218** "candidate; source/size needs recheck"; **0** unknown after
  the 2026-12-08 P3 correction. None execution-tested. The seed's documented
  `V`/`C` codes match this prose row for row in CSV and SQLite; these are
  equivalent labels, so there are **0** evidence-status source assertions.
- License hints present on **14 / 338** records; **0** verified.
- Installation mappings from catalog candidates to local files: **not established**.
  Imported records with positive installation evidence: **0**; this is not an
  installed-candidate count.

Normalization note: the seed's `params_m` column was scaled by 1e6 to absolute
counts so it reconciles against `hive_models.csv.parameters_est`. Before that
normalization the join produced 200 spurious size conflicts (unit mismatch, not
disagreement); the one remaining conflict is genuine.

2026-12-08 catalog polish: the deterministic artifact has 338 candidates, one
category conflict, one conflicted row, and zero positive license/runtime/
installation evidence counts. Its SHA-256 is
`6c732294e7251de84e8c24b80a3f5879b0a4ccb0578cb72cb204244c3016ec48`
(380404 bytes). Re-import read only the three exact metadata members above,
verified their hashes, and preserved their provenance. Unknown seed evidence
codes remain uninterpreted hints. See `CATALOG_POLISH.md` for scoped checks.

## Installed-file snapshot (public, path-free)

- Roots scanned: 2 (`D:/LMStudio/models`, `D:/HIVE-operator-inputs`); no roots
  skipped, none truncated.
- Model files observed: **5** across **3** publisher directories
  (`jiguack` 1, `lmstudio-community` 3, `ornith-ai` 1); **≈41.1 GB** total by
  file size. `HIVE-operator-inputs` held no top-level model files.
- Machine: 16 CPUs; 68,617,617,408 B RAM total / 18,951,995,392 B available;
  1 GPU observed (RTX 5070 Ti, 17,094,934,528 B total / 3,435,134,976 B free).
- Observed ≠ usable: `usable: unknown`, `qualified: false`,
  `weights_hashed: false`, `runtime_admission: not_evaluated`. Free bytes are
  observations, never a capacity grant.

The published `installed-inventory.json` strips absolute filesystem paths; only
top-level labels and numeric metadata are emitted.

## Module surface (`src/hive/pantheon_catalog.py`)

`parse_csv`, `parse_tsv`, `parse_sqlite`, `build_catalog`, `catalog_json`,
`evaluate_fit`, `query`, `read_installed_inventory`, `public_inventory`,
`write_public_export`, plus `CatalogError`.

- `query(catalog, category=, publisher=, max_params=, license_hint=,
  require_license=)` — fail-closed filtering; `require_license` matches only
  verified licenses.
- `read_installed_inventory(paths, machine=, max_listed=500, probe_gpu=False)` —
  metadata-only directory scan (symlinks skipped, no hashing), one optional
  bounded `nvidia-smi` query. Shared traversal limits also bound output; partial
  traversal is reported honestly while compatible `output_truncated` stays false.
- `config_path("pantheon-model-catalog.json")` resolves the trusted catalog
  resource (source checkout `configs/` then packaged `hive/_data`; never CWD).

## Verification

`python -m pytest tests/test_pantheon_catalog.py -q` → **8 passed**. No network,
model download, load, inference or API spend occurred.

## Files

- `src/hive/pantheon_catalog.py`
- `tests/test_pantheon_catalog.py`
- `configs/pantheon-model-catalog.json`
- `build/unified-v4-20261208/CATALOG.md`
- `build/unified-v4-20261208/installed-inventory.json`
