# Unified v4 CLI surface and offline guide

Target confirmed before edits: `C:/hive-work/cmp`, `build/prototype`, HEAD
`561aa33f0887cd6b1d135939e04327a4ba83fd87`. Existing dirty work preserved.
Local staging only; no canonical c5d Store, evaluator/holdout/private brain,
network, model, download, service, publication, git mutation or spend.

Dispatch provenance supplied by the coordinator: advisory router returned weak
44% refactor and heuristic Opus 66%; coordinator selected native Sol high as
the cheaper capable worker. This is the coordinator's selection record, not
an independent measurement of provider identity or comparative performance.
Fresh scoped worker; no nested agents.

## Delivered files and routes

- `src/hive/pantheon_cli.py`: real argparse routes and library calls.
- `src/hive/pantheon_guide.py`: registry-driven offline instructions, controls,
  text renderer and read-only progress reconstructed from actual job evidence.
- `tests/test_pantheon_cli_surface.py`: fresh-process CLI checks.
- `docs/PANTHEON_RUNTIME.md`: actual command syntax, acceptance contracts,
  supported scopes, fixture instructions and limitations.
- This report. No tutorial assets or packaging changes required.

Existing `hive.cli` Pantheon dispatch is reused unchanged. Defaults resolve
through `hive.resources.config_path`, never an unrelated cwd config directory.

```text
hive pantheon verifier list
hive pantheon verifier describe VERIFIER_ID
hive --store SCRATCH pantheon verifier status [--receipt RECEIPT_ID]
hive --store SCRATCH pantheon verify JOB --step N --output-name NAME
    --verifier VERIFIER_ID --acceptance FILE
    [--input-ref EXISTING_STORE_REF ...]
    [--reference FILE --reference-kind synthetic_fixture|owner_supplied_reference]
hive pantheon projection export --output FILE --public-evidence-root TRUSTED_ROOT
    [--as-of YYYY-MM-DD] [--source-head SHA]
hive pantheon catalog list [--path FILE]
hive pantheon catalog query [--path FILE] [--category VALUE] [--publisher VALUE]
    [--max-params INTEGER] [--license-hint VALUE] [--require-license VALUE]
hive pantheon guide [--edition ID] [--level LEVEL] [--pack NAME]
    [--format json|text] [--job JOB]
hive pantheon tutorial ...   # same offline guide
```

Verification reads an already accepted, unchanged Pantheon-bound executor step;
it never runs the job. It invokes `pantheon_verification.verify_bound_step`
and then `validate_stored_claim`. Required-fields and exact-reference are the
only executable verifiers. VER addresses one canonical JSON snapshot property,
never overall tool behavior or a broad capability. False properties persist REF.
Caller outcome, marker, verdict and authority inputs are unsupported. JSON is
bounded, rejects duplicates/nonfinite values, and acceptance and available
input/output validation occurs before avoidable Store artifact writes. The
private existing `_check` acceptance validator is reused before issuance to
avoid duplicating its strict acceptance schema. Issuance still executes the
registered checker on the authenticated output and immutable references.

Public projection export calls `export_projection` with an explicit trusted
published root and explicit destination. No caller readiness map is accepted.
The default CLI path exports the registry and UNKNOWN rows, with null counts;
it supplies no status callback. Invalid export leaves the old output unchanged.
The known `public-evidence` tree is a 6 December snapshot, not live verification.
No publication manifest or public deployment is created.

Catalog list/query call the existing catalog query API after strict bounded
JSON, schema, row identity and filter-type validation. Matches are supplied
candidate metadata; installation, usability and qualification are not established.
License hints are not verified licenses. No fit result becomes permission and
no endpoint, filesystem model scan, weight load or download occurs.

## Offline guide and restart

The seven registry controls remain reachable at every valid edition/level/pack:
Stop, Permissions, Activity, Memory, Data/export, Limits, Why this result.
Supported routes point to real commands. Memory keep/fix/forget, personal data
reset/export and S08 grant/revoke explicitly state unsupported or partial scope.
No fake button, GUI, server, memory store, queue or tutorial completion flag exists.

First-run PowerShell instructions create a unique disposable Store and explicitly
set `HIVE_RESOURCE_FIXTURE=1`, rewrite only the scratch example order to its
absolute packaged input, validate, submit, run one step, inspect, resume and
inspect again. They print the exact Store/job IDs for restart. Optional
`guide --job` reads existing canonical binding, accepted observations and current
output hashes; it does not mark anything complete. Checkpoint progress survives
fresh processes through the existing Store. Tampered output removes completion.
Edition/pack switches do not write or change authority/evidence.

## Validation

All shell commands ran with `C:/hive-work/cmp` as workdir. Subprocess tests use
fresh Python processes, disposable Stores and fixture accounting. Like the
existing work-order/runtime tests, tiny deterministic tool fixtures pin free
disk bytes; this does not test physical drive admission.

Initial new surface suite: **6 passed in 34.97s**. Final validation is recorded
below after preflight and malformed-catalog hardening.

```powershell
$env:PYTHONPATH = 'C:/hive-work/cmp/src'
& 'C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe' -m pytest -q tests/test_pantheon_cli_surface.py tests/test_pantheon_runtime.py
```

Combined surface and existing runtime result: **33 passed in 86.59s**. After
adding malformed-catalog, unexecuted-job no-write/no-run, existing immutable
reference and owner-supplied-reference assertions, final surface rerun:
**7 passed in 32.90s**. Existing runtime tests were unchanged.

Coverage includes verifier list/describe/status, accepted VER and failed REF,
exact comparison with both fixed reference provenance labels, existing pinned
inputs, fresh-process idempotence, tampered output invalidation and refusal,
queued-job verification refusing without execution or new artifacts, malformed
acceptance/catalog rejection, unknown subcommands, missing Stores creating
nothing, all 18 valid edition/level/pack combinations with seven controls,
plain text output, persisted one-step checkpoint/reopen/completion, completion
removed after tamper, and public export sanitization/UNKNOWN values/old-output
preservation on failed validation.

SHA-256 at handoff:

| File | SHA-256 |
|---|---|
| `src/hive/pantheon_cli.py` | `69274ab4c11421d0290cb3435dd7607aa5f231f82b976609b4c60d5234368bec` |
| `src/hive/pantheon_guide.py` | `042c67b635e85161d82ec527ae4ac19593b2e7cfe8dba516527dfeb05a242f77` |
| `tests/test_pantheon_cli_surface.py` | `c190f0ce1309f2c570fd8a6bb0c97bde4489d2150086b44ac29a0342a0ed7319` |
| `docs/PANTHEON_RUNTIME.md` | `2d085b54fce4ad7c8633af63e35a7abc1a55e9006a5088e67b50320cbc51e9eb` |

No broad qualification, production-accounting, live URL, phone, browser or model
acceptance is claimed. Known runtime repair work belongs to its separate owner;
no failures are masked or marked expected here.
