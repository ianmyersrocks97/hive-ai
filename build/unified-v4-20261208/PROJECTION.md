# W07c / T54 sanitized public projection

Local implementation verified on 8 December 2026. Target: `C:/hive-work/cmp`,
`build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`.
The dirty tree was preserved. Nothing was published, activated or deployed.
Historical public URL: `https://mominc.online/hive/`; current live state was not
queried or verified by this work.

Worker provenance: coordinator-dispatched Codex worker, native Sol selected
explicitly for correctness/cost after advisory router no-match/generic Sonnet.
That selection is dispatch provenance supplied by the coordinator, not an
independently measured provider identity. No secondary model/provider calls,
services or nested agents were used; $0 additional API spend.

## Delivered API

`src/hive/pantheon_projection.py` exposes:

```python
build_projection(public_evidence_root, *, inventory_ref=None,
                 status_source=None, as_of=None, source_head=None) -> dict
validate_projection(projection, public_evidence_root) -> dict
export_projection(path, public_evidence_root, **build_kwargs) -> dict
```

`public_evidence_root` must be an explicit operator-trusted published tree with
`CURRENT_STATUS.json`, `CURRENT_RELEASE.json`, `updates/index.json`, selected
publication manifests, their relevant published notes and the inventory.
The recovered local snapshot is `build/unified-v4-20261208/public-evidence`.
`as_of="2026-12-08"` pins the generation date for reproducible exports.
`source_head` defaults to null; the exporter never guesses a clean source commit
from a dirty checkout. An explicit SHA labels source identity only.

The optional `status_source` is a zero-argument **query-only callable**. A raw
readiness mapping is rejected. Existing `learning_status.status_from_root`
describes one comparison; its output cannot establish overall readiness and is
not imported or invoked here. Unrecognized query schemas yield the complete
UNKNOWN projection with a fixed limitation, without copying any local fields.

Accepted query shape:

```json
{"schema":"hive-public-projection-query-v1","evidence":[
  {"note_id":"note:PUBLIC_NOTE","manifest":"implementation/release-publication.json","sha256":"<manifest SHA-256>"}
]}
```

A status can change only when that selected publication manifest pins a file
ending `.public-projection-receipt.json` containing:

```json
{"schema":"hive-public-projection-receipt-v1","note_id":"note:PUBLIC_NOTE","claims":[
  {"section":"capabilities","row":{
    "id":"hive:cap:C02","readiness":"REJECTED",
    "scope":{"kind":"trial","regime":"public_fixture","profile":"profile.cpu"},
    "as_of":"2026-12-08","verifier":"hive:verifier:public_check@v1",
    "tested":3,"held_out":null
  }}
]}
```

This example is a synthetic format illustration, not a measured result. Receipt
rows omit `evidence`; the exporter attaches the verified pointer. Profile panel
claims additionally carry `profile` alongside `section` and `row`; their row
uses `edition` instead of `id`. Other sections cannot carry a profile binding.

Every manifest must already be selected by public `publication_manifest`
pointers. The note must uniquely resolve in the public note index and its bytes
must match both the index and the manifest. The claim artifact must match its
manifest digest, and the output row must exactly match its scoped public claim.
Missing/null digests never disable integrity verification. Claim date must be
no later than publication date and publication date no later than export date.

Hashes establish integrity inside the explicit trusted public snapshot. They
are **not issuer signatures**, nor proof that a local copy is current live state.
The existing publisher owns accepting a public receipt and changing publication
pointers. This module adds neither runtime authority nor a scheduler/state store.
`task_control` / `work_orders` remain task authority. No canonical Store,
evaluator, holdout or private memory is read.

## Projection coverage and sanitization

The registry is read from `slot_registry.load_registry()` and
`pantheon_contracts.load_capabilities()`: 21 positions, 14 places, nine domains,
26 operator capabilities, 11 system areas, ten recipe templates and three
editions. Theme names and pack metadata are excluded. For templates admitting
multiple topology classes, the singular `topology_class` is null rather than a
fabricated choice.

All status lists are populated: 26 C rows, 11 SYS rows, ten RCP rows, MS1–MS4,
N01–N06, six public compute profiles with all three edition panels, three public
device roles and all seven RT-X01–RT-X07 children. The six profile IDs and three
role IDs come from WEB §3's shared content registry; the two additional WEB
profiles (`client_only`, `unified`) supplement the four older WA profiles.

The recovered snapshot contains no v4 public projection receipt artifacts.
Therefore every generated status is UNKNOWN (gaps use the specified build
disposition `unknown`), scopes/dates are null, verifier is NONE, and all
unmeasured `tested`/`held_out` counts are **null**, never invented zeros.
State fields use the shared readiness vocabulary without adding a state machine;
gap dispositions use exactly SPEC §3.4's five values.

NonUNKNOWN values need an allowlisted structured scope, public date and resolving
evidence. Scope accepts only fixed kind/regime values and public profile/edition
IDs, not arbitrary text. Strict row keys, IDs, verifier format and enums prevent
copying untrusted metadata. Separate scoped results for one ID are retained,
including REJECTED, REVOKED, INCONCLUSIVE and BLOCKED; they are not overwritten
by a newer success. Website consumers must display these scoped histories.

`schemas/public-projection-v1.json` is a standalone Draft 2020-12 structural
schema. Enum lists and the public registry equal the current authoritative
configuration. Structural validation alone does not resolve receipts; callers
must also use `validate_projection` against the trusted public root.

Path resolution rejects absolute paths, traversal, noncanonical separators,
private/evaluator/holdout/memory/credential path components, symlinks and Windows
reparse points/junctions, including ancestor links. Only the public path prefixes
are readable. No local status strings, personal IDs, device identifiers,
per-case data, credentials or raw query results are exported.

Export validates before creating a temporary output, writes/fsyncs it and uses
atomic replacement. Failure preserves the previous destination and removes the
temporary file. Exports cannot overlap the evidence root. The caller explicitly
chooses the output; the module never writes the website or a publication
manifest automatically. Listing the generated projection digest in a release
manifest remains the existing publication flow's responsibility (SPEC §10.4.7).

## Recovered public inventory and intake corrections

The existing `intake.json` and `INTAKE.md` are preserved as historical intake.
Their earlier missing-input statements do not describe the completed W07c work.

The inventory was recovered from the known published snapshot
`D:/site-work/hive-public-access-20261206/hive`, without a network fetch.
Eight required public files were copied byte-for-byte, alongside
`public-evidence/source-receipt.json`, which records source, dates, all copied
hashes and exact note references. This is a known 6 December publication, **not
verification of the current live site**.

- Inventory: `implementation/cohesive-20261206/capability-inventory.json`, SHA-256
  `3924cfff1f078aa4dac00575f54b21cce9ccfc89338d72f7e3dba28ce992c56b`.
- Publication: `implementation/cohesive-20261206-publication.json`, SHA-256
  `d3fa24c445a0b920525a36567ace0be1816934dab0ba1007d8f690fa97142d2b`.
- `CURRENT_STATUS.latest_engineering_checkpoint` identifies note `COHESIVE` and
  that exact manifest. `CURRENT_RELEASE` separately retains historical
  `READINESS`; it is not silently relabeled as the newer engineering release.
- Notes `note:COHESIVE`, `note:PANTHEON` and `note:CAPDELTA` resolve to the copied
  public update paths. Their index SHA values, publication pins and actual bytes
  agree; the exact values are in `source-receipt.json`.

The 48 inventory capability IDs are **A01–A08, B09–B16, C17–C24, D25–D32,
E33–E40, F41–F48**, under `inv:cap:`. They are not the Cartesian product of six
prefixes with 01–48. The 15 principles, 12 objectives and three conditional
extensions remain separate published namespaces. None is repurposed as a v4
`hive:cap:C01–C26` operator capability or used to infer its readiness.

Consequently the intake's U16 absence blocker is resolved for **public inventory
input availability**, not for product qualification or learning. `configs/slots.yaml`
and the v4 capability catalog also now exist; their current registry behavior is
covered by tests. FWBO remains a website-only input and does not block SPEC §10's
runtime export contract. Missing unrelated source documents were not fetched.

Historical disposition strings (`implemented_partial`, `planned_spec_only`,
`schedule_only`, `blocked_missing_input`, `present_unverified`) are not exported
as v4 statuses. SPEC §3.4 permits only `implemented_verified`, `partial`,
`planned`, `blocked`, `unknown` for build disposition. This correction is recorded
here without rewriting the historical intake or claiming its rows are verified.

## Verification and remaining limits

Executed locally with zero model calls:

```text
python -m pytest tests/test_pantheon_projection.py tests/test_pantheon_contracts.py tests/test_slot_registry.py -q
184 passed in 21.92s
```

The projection suite contains 50 cases: full row/enum/config/schema coverage,
actual published inventory hash/member verification, all status kinds and profile
panels, retained negative/revoked results, counterfeit classifications, unselected
manifests, missing/null/tampered digests, missing notes/evidence, malicious
metadata/private paths, traversal, link/reparse rejection, source-byte identity,
clock-pinned repeated export identity, and atomic failure preservation.

All measured nonUNKNOWN test rows use explicitly synthetic publication fixtures;
none qualifies real hardware, recipes or abilities. Actual Windows junction
detection is exercised by a simulated reparse attribute; symlink creation is
tested when the host permits it. No physical device, canonical runtime execution,
overall learning gain, live site or new publication was tested. The CLI/runtime
hookup is owned by the separately assigned runtime worker and must be checked on
its real command path by the coordinator.
