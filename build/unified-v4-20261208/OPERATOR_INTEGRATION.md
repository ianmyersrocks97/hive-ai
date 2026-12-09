# Operator + S08 policy + S05 integration into the existing executor — 8 December 2026

Local implementation evidence, not independent acceptance. Target verified before editing: `C:/hive-work/cmp`, branch `build/prototype`, HEAD
`561aa33f0887cd6b1d135939e04327a4ba83fd87`; every command ran with that working directory. Dirty/untracked source preserved; no git mutation, nested agent,
live/canonical Store (`c5d`), MOM/OBS, private evaluator/holdout/brain, network, model call, service, download or spend. All tests use pytest tmp Stores and fresh
CLI subprocesses with `HIVE_RESOURCE_FIXTURE=1`. Model identity: the parent selected Claude Sonnet 5.5 (subscription); that is the parent's record, not something this worker measured.
Router no-match 30% / Sonnet 88% as supplied.

## What connects to what

```
pantheon submit (task+recipe+order)  -> task_control intent -> work_orders.submit  (derived operator registry) -> immutable binding
pantheon run   -> work_orders.run_job (existing executor)
                    S08 gate (receipt issued before the effect; re-verified in the dispatch txn and the effect txn)
                    registered subprocess:  python -I pantheon_operator_adapter.py run <tool> <operator source>  -> envelope.json
                    observer subprocess:    ... verify <tool> <operator source>  -> {ok, discrepancy, facts}   (refusal => ok:false)
                 -> S05 checks the task requested (pantheon_verification.verify_bound_step, idempotent) -> result manifest
```

No new queue, scheduler, lease, retry or state machine: the adapter is one packet-in/file-out program run by `work_orders._command`.

## Files (ownership)

New: `src/hive/pantheon_operator_adapter.py`, `src/hive/pantheon_policy.py`, `tests/test_pantheon_operator_runtime.py`, `configs/pantheon-operator-example/`, this report.
Changed (released owner): `work_orders.py` (derived operator registry for `pantheon-` intents; `_gate_effect` at queue→dispatch, dispatch txn, body launch and native-effect txn),
`pantheon_runtime.py`, `pantheon_verification.py` + `configs/pantheon-verifiers.yaml` (third exact checker, hash updated after the last edit), `docs/PANTHEON_RUNTIME.md` (semantics only).
Not touched: `pantheon_cli.py`, contracts, slot registry, pure operators, catalog, resources, guide, setup/packaging.

## Operators (the six lanes)

* Tool ids `pantheon.arith/pyast/lexrank/fields/contradict/docparse` → C02/C03/C07/C08/C09/C20 come from `pantheon_operators.list_tools()`; operator `hive:tool:<id>@1`.
* One step = one admitted recipe node (`settings.work_order_step`), ports exactly `{"input": schema:<tool>.input@v1}` / `{"result": schema:<tool>.result@v1}`, kind from operator metadata.
* Step `args` must equal `{"input": "step-N.input.json"}` (N = step number). The payload is a plain file directly in the order's input **directory**; its SHA-256 is recorded in the binding
  mapping at bind time (`input_name`, `input_sha256`), re-hashed from disk at every binding check, covered by the executor's input manifest before and after each dispatch, and bound to the observer's
  `facts.input_file_sha256`. No other argument, environment variable or path exists. The adapter re-validates name pattern, no links, size, `envelope.json` as the only artifact, no overwrite.
* Output `envelope.json` is the operator's own canonical envelope, byte-for-byte (the adapter calls the pinned operator's `main`). The attempt folder also keeps the executor's request/stdout/stderr files (raw output preserved).
* Refusal: the operator exits 0 with a `refused` envelope; the **observer** returns `ok:false` ("operator refused: <code>") so the attempt is `REJECTED`, the step stays unaccepted, the job BLOCKED, no OBS/VER. The observer also checks
  schema, tool identity, live `module_sha256`/`spec_sha256`, recorded input hashes, `result_sha256`, and byte equality with a fresh pure evaluation of the frozen payload.
* Pins in the existing descriptors: argv names the adapter file and the operator source file, so the registry loader pins both (plus the registry file and the Python executable) into `source_pins`; dispatch,
  body preflight and `verify_bound_step` re-assert the descriptor. The adapter loads the operator from that exact path and refuses if the bytes changed during load. Wrapper-only pinning was insufficient, so the **operator module is in the argv by design**.
  Proven by a test that appends one byte to a copy of the operator source: dispatch refuses before any invocation.
* Registry: bound jobs get `<Store>/pantheon-operators/registry.json`, derived (absolute paths of this installation, idempotent) by `ensure_registry`. No caller path. For the legacy `hive work --registry` form:
  `python -m hive.pantheon_operator_adapter write-registry DIR`. **No repo-relative registry is shipped** (an installed wheel would not resolve `../../src`).
* Not pinned (honest gap): the Python standard library itself; only the interpreter binary and `major.minor` fingerprint.

## S08 local policy (`pantheon_policy.py`)

Fixed default deny. Operation, permission (Make), risk (computed by `risk_for_operation`), scope (`hive:scope:store-output/<job>`), revision, tool identity (live descriptor + source pins) and physical output location
(`output/workorders/<job>/step-N`, `confined_output`) are derived from the authenticated binding (`execution_binding`) — never from a caller boolean. Allowed only: R0 Look / R1 Make of the fixed tools, zero spend/model budget,
declared task risk equals the computed risk. The receipt (`hive:policy:<sha>`, issuer `slot:position:S08`, `decision: allow`, pins incl. `source_policy_fingerprint`) is an owner event + immutable artifact; reads re-derive it from current
state, so source/tool/revision/binding/location drift or a forged row makes it unresolvable (`authority()`), never relabelled. `gate()` runs `pantheon_contracts.gate_effect` with that resolver, so `effects[].gate.ready` is true only with an applicable
current receipt (and false before the executor issues one). The executor issues it immediately before the directory/packet/tool starts and re-verifies it inside the dispatch and effect transactions, for Pantheon-bound jobs always — including through
`work_orders.run_job` (legacy `hive work run`); ordinary legacy jobs are untouched. The user's existing local task instruction authorises Make in an explicit Store; no `user_action` or grant is fabricated and no grant issuer exists.
R2, R3, sensitive, Sense/Control, Reach/network/downloads, Spend and Change/Remove are explicit `UNSUPPORTED` (`PP.limits()`, `pantheon supported`).

## S05 (`verifier:operator-envelope-reference@v1`)

Registered exact checker, independent of the operators (no import; literal tool list). Property: the output is a consistent known envelope of the named tool (schema, identity, `result_sha256` re-derived here) **and** its
`{status, result}` (or `{status:"refused", refusal_code}`) projection equals, or is a recursive subset of, one pinned hand-written reference. Acceptance: `{kind, tool_id, reference_ref, reference_kind, compare}`. Fixture `expected` blocks are the references; the operator is never run to
derive an expected answer; a label proves nothing about empirical truth. Exact property only: qualification stays `UNKNOWN` everywhere, the catalog `NONE` entries are untouched, nothing is promoted.

Requesting checks (no CLI change needed): `task.acceptance.checks = [{step, output, verifier, acceptance, reference, reference_kind}]`, the recipe must declare the same `verifier`. At bind the runtime stores the acceptance and reference as immutable artifacts
and records `verification_plan` in the authority-pinned binding. `run` calls `verify_bound_step` for every accepted planned step (idempotent); `inspect` resolves each verdict through `read_verdict` **and** `validate_stored_claim` (mandatory) — a verdict invalidated by source,
input, output or acceptance drift reads as `status: invalid`, outcome `UNKNOWN`, no marker. Caller `verdict/outcome/marker/qualification` fields or a caller `reference_ref` are refused at submit. `verified`/`met` are true only if every requested check is a valid **accepted** verdict (REF, pending, invalid ⇒ false);
a refused operator never reaches S05. Explicit `pantheon verify` keeps working (existing CLI; for this verifier pass an existing `--input-ref`, since `--reference` is wired to `exact-json-reference` only).

## Run / inspect / result manifest

`inspect`: per step `inputs[]` (name+sha256), `outputs[]` (name, sha256, store path), `attempts[]` (state, action, invocation, observation ref, discrepancy), `effects[]` (S08 gate with policy receipt), `verification.checks[]`, `claims[]` (OBS per output, VER/REF per verdict),
`acceptance`, `costs`, `qualification`. `costs`: `wall_s` = executor-measured active seconds; `attempts`; `model_calls: 0`, `spend: 0` declared because every bound tool is a pinned deterministic local program with no model/network/paid path (the executor leaves registered-subprocess usage
unmeasured — `executor_reported_model_calls: null` is shown beside it); token fields are `null` (unmeasured). The set-once result manifest (`pantheon/result/<job>`) carries members (inputs, outputs, attempts, winning attempt), claims, markers, acceptance, verification, effects, costs and `qualification: UNKNOWN`; it is recorded only when VERIFIED, unstale, problem-free and every requested check has a valid verdict.
Double replay adds no usage rows, receipts, verdicts or output (tested); `--max-steps` resume preserves completed outputs (mtime unchanged).

## Exact commands for the CLI worker / runbook (fresh process each)

```powershell
$S = "$env:TEMP\pantheon-ops"; $E = "configs/pantheon-operator-example"; $env:HIVE_RESOURCE_FIXTURE = "1"
python -m hive pantheon validate --task $E/task.json --recipe $E/recipe.json --order $E/order.json     # executable: true, order_checked
$j = (python -m hive --store $S pantheon submit --task $E/task.json --recipe $E/recipe.json --order $E/order.json --intent-id ops-1 | ConvertFrom-Json).job_id
python -m hive --store $S pantheon run $j            # arith, lexrank, fields -> OBS + S05 VER (3 checks), S08 receipts, result manifest
python -m hive --store $S pantheon inspect $j --canonical
python -m hive --store $S pantheon verifier status   # the three verdicts, qualification UNKNOWN
python -m hive pantheon guide                        # (tutorial acts live in pantheon_guide; unchanged here)
```
`order.json` uses the cwd-relative input `configs/pantheon-operator-example/input`; submit absolutises it. API changes (all additive, CLI compatible): `R.submit/run/inspect_bound/...` signatures unchanged; new keys `inputs`, `verification`, `costs`, `effects[].gate.{decision,reasons,policy_receipt,expected_policy_receipt}`,
`run.verification_errors`, `run.model_calls_basis`; new helpers `R.tool_identity`, `R.input_name`, `PP.*`, `PA.registry_document/ensure_registry`.

## Tests

New `tests/test_pantheon_operator_runtime.py`: 57 cases — all six lanes real CLI → executor → output → observer → S05 → fresh-process inspect (read-only byte/KV snapshot unchanged, double replay), the 3-lane example, wrong-reference baseline (REF, never accepted), operator
refusal exit 0, four malformed-input refusals, 20 smuggle/mapping/schema/scope refusals, frozen-input and output drift, source drift via a copied operator, registry drift, default-deny/missing/forged/drifted receipts, STOP+held pause, checkpoint resume, legacy-entry enforcement, adapter packet/tamper/identity cases, checker independence.
Source-frozen results (SHA table below): batch A (test_pantheon_operator_runtime, execution_review, execution_fixes, verification, cli_surface, operators, contracts; per-file counts not separately recorded) **287 passed in 166.86s**, no xfail/skip. Batch B (runtime, task_control, work_orders, claim_history, disk, catalog_cli_review, projection, packaging, fixture_defaults)
ran green earlier in this session on the same sources (no failures reported); a final counted re-run was not executed because the session declined it — **re-run it for the formal count**. The catalog-review failures assigned elsewhere were not touched.
Three old assertions were objectively contradicted by the stronger contract and updated, nothing removed or weakened: receipt-backed `gate.ready` (was bare false) in `test_pantheon_runtime` and `test_pantheon_execution_review`; verifier inventory 2→3 in `test_pantheon_verification` and `test_pantheon_cli_surface`.
`pantheon inspect --canonical` ContractError seen by the catalog review was my transient tuple-in-canonical-JSON bug in `pantheon_policy._rules` (fixed before the review; that test passes).

## Source identity (SHA-256)

| File | SHA-256 |
|---|---|
| `src/hive/pantheon_operator_adapter.py` | `3c802a97371d1a625f641f6eb718b9ffa6db3a818cbd9207b7b6a708a431c015` |
| `src/hive/pantheon_policy.py` | `4f061184a6c624db7bc0ed60558af36da90e3e2660193501c577a49b23dd90ba` |
| `src/hive/pantheon_runtime.py` | `8401c851e78fe9c2f0777a074035a4a2d07b47c8a02f10c1d9e9819411b03782` |
| `src/hive/work_orders.py` | `c9d7abe02277db21c266b2de4cc8ad4cfe2dc4edbb7196fc9dfd5c3f3168fe61` |
| `src/hive/pantheon_verification.py` | `1a1a3dda5ebe5f088a17b55fef3e3275847004b5f31ccb7fd3f27d861147b044` (= `implementation_sha256`) |
| `configs/pantheon-verifiers.yaml` | `63ba68d83bd59ca7ea85f2c92cdf3a3c202228a74675da869d449f98c4c270cb` |
| `tests/test_pantheon_operator_runtime.py` | `f2367493955365778b2468fd36e290e386e2ba3060c7bead1f87ef6fe75b0112` |
| `src/hive/pantheon_operators.py` (unchanged) | `ade80c5f04ef597633ce105c6a8bb1adab3b283d20b880dcedceeff287c2c9d1` |
| `docs/PANTHEON_RUNTIME.md` | `9610eb891ad4f8b47218d88e154842add76d24302de3b3b10a12713c6f0f8115` |

Example: `order.json f08fc403…`, `recipe.json f993352b…`, `task.json 91fb0467…`, inputs `456620a4…`, `c58d9c84…`, `a146d2d5…`.

## Honest gaps

* Pre-repair bindings without `authority_ref` still fail closed; no migration. Old receipts invalidate on drift; any later edit to `pantheon_verification.py` needs `implementation_sha256` refreshed again.
* Graph edges, non-sequential combine/run, context policy, member config, resources/preconditions stay refused (not faked). Operator steps each read their own payload; no data flows between steps.
* `RCP02` is advertised as a label only; its sole classical-search extent is `pantheon.lexrank` frozen-pool rerank. No retrieval/indexing/relevance claim; no qualification from templates, fixtures or verdicts.
* `model_calls 0 / spend 0` is a declared basis from pinned pure tools, not an executor measurement; tokens are null.
* The two S05 CLI forms: `pantheon verify --reference` only supports `exact-json-reference`; use `--input-ref` with an existing artifact for the envelope checker (the automatic path needs neither).
* The adapter's `verify` re-evaluates the pure operator to prove the file is its output (OBS/reproducibility); that is **not** used to derive any S05 expected answer.
* Standard-library and OS-level drift is not pinned; portable ancestor checks are not an OS sandbox. No wheel was rebuilt; `setup.py` already ships the example directory (root's change), which now contains no registry file.
* A policy receipt does not authorise anything beyond one confined Make; it is not a grant and no interactive grant/revoke exists.
