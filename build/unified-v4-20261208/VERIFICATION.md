# S05 scoped verification implementation — 2026-12-08

Implemented and locally checked in `C:/hive-work/cmp`, branch `build/prototype`.
Before edits: toplevel `C:/hive-work/cmp`, HEAD
`561aa33f0887cd6b1d135939e04327a4ba83fd87`. Existing dirty/untracked work was
preserved. No git mutation, publication, service start, model/network call,
download, private evaluator/holdout/memory access or canonical c5d Store access.

Dispatch provenance supplied by coordinator: advisory Ruflo routing was weak
(feature-task 43%, heuristic Opus 53%); coordinator selected authorized native
Codex `gpt-6.1-sol`, high effort, as a bounded cheaper-capable implementation
worker. This is the coordinator's selection record, not an independently
measured provider/model identity or performance comparison. No nested workers.

## Delivered files

- `src/hive/pantheon_verification.py`: executable exact checkers, immutable Store
  verdict issuance, authenticated read resolver, scoped claim validation and
  read-only inventory/status.
- `configs/pantheon-verifiers.yaml`: two versioned registrations, source hash,
  input/output/acceptance profiles, lineage, reference type, blind spots,
  tolerances, failure/invalidation conditions, zero model/spend cost and explicit
  unsupported states. Config lookup uses the packaging owner's
  `hive.resources.config_path`, independent of process cwd.
- `tests/test_pantheon_verification.py`: 22 synthetic development tests, using
  actual local built-in and registered subprocess tools on disposable Stores.
- This report.

## Executable scopes

`verifier:json-required-fields@v1` proves that the canonical JSON snapshot is an
object containing exactly the requested top-level field names (extra fields are
allowed). Acceptance artifact:

```json
{"kind":"json-required-fields","required_fields":["references"]}
```

`verifier:exact-json-reference@v1` proves only exact canonical JSON equality to
one pinned reference. It does not prove that reference true. Acceptance artifact:

```json
{"kind":"exact-json-reference","reference_ref":"artifacts/<sha256>.json","reference_kind":"synthetic_fixture"}
```

The one `input_refs` entry must equal `reference_ref`. `owner_supplied_reference`
is the other supported reference label. Labels do not qualify empirical truth.
Boolean and numeric JSON values are distinct, as are distinct canonical number
representations; there is no numeric tolerance or semantic equivalence.

Inputs are bounded to 2 MiB per JSON artifact/output. No general JSON Schema,
non-JSON/media/code behavior, numeric correctness, semantic C20 recognition,
broad C03 capability, calibrated model verification or capability qualification
is implemented. Their states remain UNKNOWN/UNSUPPORTED. Synthetic fixture
checks are not real capability qualification or evaluator holdout results.

## Integration API

```python
from hive import pantheon_verification as V
from hive.storage import Store

s = Store(disposable_or_authorized_root)
acceptance_ref = s.put_artifact({"kind": "json-required-fields",
                                 "required_fields": ["references"]})
result = V.verify_bound_step(s, job_id, 1, "audit.json",
                            verifier_id="verifier:json-required-fields@v1",
                            acceptance_ref=acceptance_ref)
checked_claim = V.validate_stored_claim(s, result["claim"])
read_only_authority = V.authority(s)  # or an existing Store path
assert read_only_authority.resolver(result["id"]) == result["receipt"]
s.close()
```

`verify_bound_step(store, job_id, step, output_name, *, verifier_id,
acceptance_ref, input_refs=())` verifies an already accepted work-order step. It
does not schedule or execute a producer. It obtains the actual immutable
`workorder.attempt_observed` after-artifact from canonical executor history,
validates that history against current KV, and rejects missing/counterfeit or
changed producer receipts. It checks requirement revision, definition, immutable
observer receipt, invocation ID, original input manifest, live descriptor/source
pins and the entire output manifest. Only a top-level JSON output is supported.

The output becomes an immutable canonical JSON snapshot in the existing Store.
The artifact ID explicitly ends `/canonical-json`. Its digest differs when the
original file used different whitespace; evidence separately pins the original
file bytes and descriptor, invocation, observation and definition. The claim
asserts the checked snapshot property, not all behavior of the producing tool.

Lower-level `scope_for(...)` derives exact property/input/acceptance/artifact
revision pins. `verify(...)` accepts that exact base claim plus immutable refs
and an authenticated canonical producer receipt after-ref; it accepts no outcome,
marker, independence boolean or model-defined resolver. Base claims pass
`pantheon_contracts.validate_claim`; the final derived assertion passes it again
with only the freshly executed checker result as authority. A false property
creates a durable REF receipt. Unsupported or forged requests fail before
verdict issuance, retaining existing evidence without rewriting it.

`read_verdict(store, receipt_id)` checks the single typed owner event against its
immutable after-artifact and KV row, current checker/dependency/config hashes,
all referenced content and producer pins, and independently re-executes the
registered check. A copied or forged row/outcome cannot substitute for the
check. Revocation or any relevant drift invalidates current resolution; original
receipt/evidence remain stored. Same-checker source hash/path reuse is refused;
the verifier never imports or reruns the producer function as its oracle.

`authority(store_or_path)` creates `PC.AuthorityContext` exclusively from those
read-checked receipts. Path resolution opens SQLite `mode=ro`, never creates a
Store. `validate_stored_claim` also compares the entire claim to the persisted
owner-validated assertion, preventing artifact revision/identity relabeling even
if a consumer used a weaker contract validator. `status(root, receipt_id=None)`,
`list_verifiers()` and `describe_verifier(id)` are read-only; status lists stale
rows as invalid/UNKNOWN and reports qualification UNKNOWN.

Host ownership is the existing Store trust boundary, not cryptographic defence
against arbitrary same-user Python/SQL or filesystem privileges. Exact property
execution and current pins prevent minting a false property by changing a row.
No permissions, grants, promotions, scheduler or parallel state machine added.

## Integration steps for the parent

1. Connect existing runtime/CLI verifier list/describe/status and verification
   calls to this library. No new execution scheduler is needed.
2. Operators must run through canonical `work_orders` accepted-attempt records.
   Registered descriptor pins must include the actual operator module and any
   semantic dependencies, not only a wrapper/executable; existing descriptor
   machinery otherwise cannot detect unlisted imported-module changes.
3. Use `validate_stored_claim` for claims and `authority` for receipt resolution.
   `PC.validate_claim` should additionally compare receipt artifact ID/revision
   when present; this integration finding was sent to the parent.
4. A new exact checker requires a new versioned registration, allowlisted
   `_check` branch, explicit narrow scope/acceptance profile and independent
   fixtures. Do not register arbitrary callable/model outcomes.
5. On an owner code release that edits this module, update registry
   `implementation_sha256`. Old receipts intentionally fail closed after code,
   dependency, registry, producer source/input/output or acceptance drift.

## Validation evidence

Executed from canonical repo, all disposable stores only:

```powershell
& 'C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe' -m pytest -q tests/test_pantheon_verification.py tests/test_pantheon_contracts.py tests/test_slot_registry.py
```

Result: **156 passed in 20.07s**. Earlier subset 17/17 and broader 155/155 passed;
the final run includes the extra real registered-subprocess source-drift test.

Coverage: accepted checks, false outputs and retained REF; exact reference
comparison; forged claim markers/verdict/scope/digest/revision/evidence;
counterfeit KV-only receipts, changed immutable owner rows and consistent forged
owner row/event outcomes; input/output/acceptance/snapshot/reference/producer
receipt drift; current checker fingerprint and producer descriptor/source drift;
revoked verifier, missing producer pins and same-checker lineage; wrong subject
or scope; repeated issuance; fresh-process read and identical reissuance; and
unchanged Store KV/events/artifact bytes after reads. Actual mutable temporary
producer source was changed after execution and its prior receipt failed closed.

No production/phone/browser acceptance or broad factual calibration is claimed.

## Source fingerprints at this worker handoff

SHA-256:

| Source | Hash |
|---|---|
| Unified v4 attachment `...ca8d40b3-e808-437d-8199-6d6c8c616618-md.md` | `5370f1e2537554f2e5e797ba10c7dfad4523ff92b697dae896ceb5f9f0dfdcf8` |
| V3 attachment `...95670956-7403-48ab-a308-1432aff53352-md.md` | `fed88e67f5a1575b5539da808045ed8d345115f1e608f8100c920f9dc68ba22f` |
| `src/hive/pantheon_verification.py` | `95adbf4f6610bca569285522c3433a2e14cfece035a6a9060b036ddea256ec69` |
| `tests/test_pantheon_verification.py` | `ead75a6466eb51be4afcd03bfc12ab3ba1214bf01caa0696bd272e6f560ec77d` |
| `configs/pantheon-verifiers.yaml` | `6db7c7e8b9830f0cbde8fd5ee25b35424122c828149756637c6676ae59510e6e` |

Requirements used: Unified v4 sections 5–6 and W02/T35/T36/T45 references; V3
sections 3, 4.2, 6 and 9. Existing Store typed events, content-addressed artifacts,
work-order observer/descriptor patterns and contract authority validation were
reused. `src/hive/storage.py` is this checkout's actual Store module; the task's
`store.py` spelling did not exist.
