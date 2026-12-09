# Job C — bounded read-only coverage reconciliation

Target confirmed: `C:/hive-work/cmp`, branch `build/prototype`, HEAD
`561aa33f0887cd6b1d135939e04327a4ba83fd87`. The shared dirty checkout is
preserved. Historical public URL `https://mominc.online/hive/` was not queried;
this is local engineering evidence, with no publication or release claim.

Worker provenance: coordinator-dispatched Codex worker, with Codex Sol/high
recorded in the coordinator's assignment after advisory routing (coder 30%;
heuristic Opus 55%, complexity 38%, uncertainty 65%). Provider/model selection
is dispatch provenance, not an independently measured model identity. No nested
workers, secondary model calls or added API spend were used.

## Delivered

- New `src/hive/pantheon_coverage.py`: `reconcile`, `validate_inventory`,
  `validate_links`, `registry_bookkeeping`, bounded duplicate-refusing `read_json`,
  and standalone `python -m hive.pantheon_coverage`.
- Five additive lines in `src/hive/pantheon_cli.py` expose
  `python -m hive pantheon coverage`. Removing those five lines reproduces the
  original CLI SHA-256 `f61785e4242b5bedd78fc4e4582b80d1eea7f001dc627350220432c11f1efcd6`.
- New `tests/test_pantheon_coverage.py` and generated
  `build/unified-v4-20261208/coverage-reconciliation.json`.

The JSON artifact was captured from an actual fresh `python -m hive pantheon
coverage --inventory <recovered-public-inventory>` process. It contains:

| Observed report scope | Result |
|---|---|
| HIVE capability rows | 26, `hive:cap:C01`–`hive:cap:C26` |
| HIVE system rows | 11, `hive:sys:SYS01`–`hive:sys:SYS11` |
| Broad qualification/readiness | all 37 `UNKNOWN`, broad verifier `NONE` |
| Deterministic operator registrations | 6; C02, C03, C07, C08, C09, C20 |
| Public development fixtures | 6 files, 52 listed cases; no cases executed by coverage |
| Narrow S05 checker candidates | 3 for each registered JSON operator output |
| Catalog candidates/conflicts | 338 / 1; all metadata-only, ineligible, installation `not_observed` |
| Catalog entries lacking an unambiguous category hint | 97; retained explicitly |
| Historical inventory | 48 capabilities / 15 principles / 12 objectives / 3 extensions |
| Historical capability associations | all 48 `UNMAPPED`; no owner links supplied |
| Registry associations | all candidates `not_reconciled`; snapshot missing, status/counts unknown |

Category hints use a finite exact-name table (for example `coding` → C03 and
`speech-asr` → C23). They are labeled `descriptive_metadata_only`, never coverage
proof. Ambiguous categories such as `reasoning`, `science`, `multimodal`,
`vision-pose` and the disputed category stay unmapped. These hints never join
inventory rows or registry admissions.

The authoritative capability loader, operator metadata and S05 inventory are
reused. Existing catalog validation normalizes all caller-supplied license,
installation, trust and runtime flags; `evaluate_fit` always remains ineligible.
The catalog's sanitized projection is reused, and the public report emits only
bounded identities, scopes and closed statuses instead of catalog provenance
prose. Credential-like/path-like identifiers are replaced by a content hash.

Exact structural/equality/reference checks are listed in
`scoped_verifier_candidates`, with their current method, status, scope,
promotion prohibition and null calibration. They do not replace the broad
capability YAML's verifier `NONE` or readiness `UNKNOWN`. The listed fixtures
are public synthetic development data, not private evaluators or qualification.

## API and explicit inputs

```python
reconcile(*, inventory=None, links=None, registry_snapshot=None,
          catalog=None, inventory_sha256=None) -> dict
```

Default resources resolve through `hive.resources.config_path`, independent of
the current working directory. No new packaged data or setup change is needed.
No default historical inventory file or Store is opened. Missing inventory has
null counts/rows; missing registry has null counts/rows; observed installation
count is null. An absence of observations is never reported as zero installed
or zero revoked models. Optional file inputs are capped at 2 MiB, refuse duplicate
JSON keys, nonfinite numbers and excessive nesting, and are never executed.

```text
python -m hive pantheon coverage
python -m hive pantheon coverage --inventory <historical-public.json>
python -m hive pantheon coverage --inventory <historical-public.json> --mapping <links.json> --registry-snapshot <snapshot.json>
```

CLI emits readable JSON to stdout and never exports a file automatically. The
global `--store` is ignored by this command. `--registry-store` is deliberately
unsupported because the existing registry cannot safely provide that query
under the stated constraints.

The historical inventory validator enforces exactly the projection's A01–F48
set (A01–A08, B09–B16, C17–C24, D25–D32, E33–E40, F41–F48), P01–P15,
01–12 and X12/X14/X15; duplicates, omissions and foreign namespaces are refused.
Its prose is not copied into public output. The raw file's SHA/date and the
upstream source-inventory SHA are retained. Direct Python inputs use canonical
JSON digests unless an exact inventory file digest is explicitly supplied.
These are integrity identifiers, not issuer authentication or live evidence.

Owner link schema (all five fields required):

```json
{
  "schema": "hive-pantheon-coverage-links-v1",
  "authority_ref": "note:owner-association-record",
  "inventory_links": [{"source": "inv:cap:C20", "target": "hive:cap:C03"}],
  "catalog_links": [],
  "registry_links": []
}
```

This is an illustrative association, not an assertion of equivalence. Every
source must exist in its supplied namespace. Inventory targets must be one of
the 37 HIVE IDs. Catalog links are `{model_id, target}` and registry links are
`{model_id, cap_id}`; model IDs must exist in the catalog and registry targets
must exist in the explicitly supplied snapshot. Duplicate source links,
including conflicting targets, are refused conservatively. Links use one target
per source per group; multiple inventory sources may point to one HIVE target.
Bare IDs and fuzzy semantic matches are never accepted. A note reference
records the caller's claimed authority but is not authenticated; linked rows
stay `REPORTED_LINK`, UNKNOWN and ineligible. Mapping SHA is canonical JSON.

## Registry limitation and safe seam

The existing public `capability_registry.eligible_discovered`, `find_duplicate`
and `rollback_target` reach `_state`, which calls `store_uuid` with `INSERT OR
IGNORE`. `resolve_discovered` also calls `capcontract.recheck` over implementation
files. A read-only Store wrapper alone therefore cannot satisfy zero Store
writes and no machine/implementation probes. The global `revocations` API reads
owner authority files. None of these functions, global authority files, or the
canonical Store is accessed by coverage. No core API or authority file changed.

The approved replacement is the pure `registry_bookkeeping(snapshot)` seam.
It is an explicit `UNVERIFIED` reported snapshot, not a signature verifier,
registry admission engine or a parallel selector. It mirrors only existing
registry bookkeeping semantics: earlier admitted/unrevoked rollback candidates;
global and Store-scoped version/body revocations; copied statement revocations;
capability-specific body revocations; duplicates by exact contract hash or a
complete exact repo/revision/tree-hash triple. No positive eligibility is
emitted, and no association from model name or provenance is inferred.

Snapshot shape:

```text
{
  schema: "hive-pantheon-registry-snapshot-v1",
  as_of: "YYYY-MM-DD", store_id: "synthetic-or-owner-id",
  capabilities: [{
    cap_id: "registry:cap:owner-id", current_version: integer|null,
    chain_revoked_versions: [integer],
    versions: [{version: integer, statement_sha256: hex64,
      impl_sha256: hex64, contract_sha256: hex64,
      provenance: null|{repo: string, revision: string, tree_sha256: hex64}}]
  }],
  revocations: [{cap_id: "registry:cap:owner-id", version: integer,
    scope: "global"|"store", store_id: null|string,
    statement_sha256: null|hex64, impl_sha256: null|hex64}]
}
```

Closed schemas, date/digest/range checks and bounded arrays reject invented
authority flags, unknown target capabilities, ambiguous versions and malformed
revocation scopes. Registry snapshot SHA is canonical JSON. Local/private paths
and credential-like provenance can participate in an exact equality comparison
but are never exported; only safe qualified registry IDs and reported numbers
cross the public boundary. No snapshot was supplied for the saved real report,
so no actual revocation, duplicate or rollback state is claimed.

## Verification

Environment: `HIVE_RESOURCE_FIXTURE=1`, `HIVE_RUNTIME_PROFILE=development`,
`PYTHONPATH=C:/hive-work/cmp/src`, `PYTHONDONTWRITEBYTECODE=1`,
`PYTHONIOENCODING=utf-8`. Python:
`C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe`.

```text
python -m pytest -q tests/test_pantheon_coverage.py tests/test_pantheon_cli_surface.py::test_inventory_catalog_and_missing_store_are_read_only tests/test_pantheon_cli_surface.py::test_malformed_catalog_filter_rows_refused tests/test_pantheon_catalog_polish.py -k "not shared_traversal_budget"
```

Final result: **90 passed, 1 deselected**. Coverage owns 28 of those checks;
remaining checks are existing catalog privacy/metadata and read-only CLI
regressions. The irrelevant filesystem traversal test was excluded.

Checks include the 37/338/1 scope, the exact historical file pin, distinct C20
namespaces, explicit links, duplicate/malformed/unknown links, invented catalog
authority normalization, narrow verifier separation, synthetic snapshot
duplicate/revocation/rollback bookkeeping, malformed snapshot refusal, no input
mutation, output privacy, input bounds/duplicate keys, fresh standalone and
integrated subprocess CLIs, successful linked snapshot CLI, and missing input
refusal. Guard tests fail if coverage invokes registry authority APIs, Store
construction, SQLite connection, process execution or installed-model scanning.

A synthetic SQLite fixture Store plus WAL/SHM sentinel files was byte-hashed
before and after a fresh CLI invocation with global `--store`. Every byte and
directory entry was preserved, and no default `.hive` Store was created. This
proves the explicit coverage route avoids Store access; it does not claim live
registry reconciliation. No broad core suite, real Store, machine probe,
network, model, service, private memory or evaluator was used.

## Frozen source and evidence hashes

| File | SHA-256 |
|---|---|
| `src/hive/pantheon_coverage.py` | `5deb99d44e1c8ac38d30b420ab71a6bb6895f3f32e4a1857eafea9ade6b2d0a5` |
| `src/hive/pantheon_cli.py` | `9152af16f738b986647c5e47c49574e99f4ec3133fa34c57203d8f4ba4bf579c` |
| `src/hive/pantheon_catalog.py` (untouched) | `ecb814fa5ea36f10311e4997db99bf8d3a616e1f8ff800697a7994ea8af9e5fe` |
| `src/hive/pantheon_contracts.py` (untouched) | `602062b4c9e4d0900e88f5a832f04c131a9765f209f2586166e2f6d402035d2a` |
| `src/hive/pantheon_operators.py` (untouched) | `ade80c5f04ef597633ce105c6a8bb1adab3b283d20b880dcedceeff287c2c9d1` |
| `src/hive/pantheon_verification.py` (untouched) | `cd65f589e6d15401f42e888f8780eac4f0e82066a875b2cd680caff0171178fd` |
| `src/hive/capability_registry.py` (untouched) | `4ab487522a7bc6fd6679b23bc8ed99cd0d86334ad7eefdb61389be28f0f16214` |
| `configs/pantheon-capabilities.yaml` (untouched) | `97757a95443e49ae9a7f4a34ef0c690c91f3b48c6ecd50453fa392a3909ac6b4` |
| `configs/pantheon-verifiers.yaml` (untouched) | `67c7fbd05c81038f6e7b98110e13d2c6bc1e4f95bc23f0a99265e249bb36b34f` |
| `configs/pantheon-model-catalog.json` (untouched) | `6c732294e7251de84e8c24b80a3f5879b0a4ccb0578cb72cb204244c3016ec48` |
| Public `implementation/cohesive-20261206/capability-inventory.json` | `3924cfff1f078aa4dac00575f54b21cce9ccfc89338d72f7e3dba28ce992c56b` |
| `coverage-reconciliation.json` (369672 bytes) | `958e300aee949aaa382f0fb462962790b35ccb930ce7a4601007e3604638b0cb` |

The historical inventory is dated **2026-12-06**, not a current live
qualification receipt. Concrete unresolved work is owner-supplied inventory and
registry associations, an authenticated query-only registry API if later
authorized, and separately granted installation/runtime/qualification evidence.
These tests establish the bounded reporting path only. U16/U17/U25 remain
partial; no whole U row is `implemented_verified`. Packaging/release work is
owned by the coordinator after these source files are frozen.
