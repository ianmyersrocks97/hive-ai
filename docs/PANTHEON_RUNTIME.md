# HIVE v4 runtime bridge (`hive pantheon`)

Attaches an immutable Pantheon **task contract + recipe** to **one existing typed work order** and drives it through the
existing executor. It adds no scheduler, queue, task authority, model call, permission or promotion path.

| Concern | Authority reused, unchanged |
|---|---|
| Once-only creation, stale-revision controls | `task_control.intent` (`new_task`, `pause`, `resume`; PREPARED outbox) |
| Execution, STOP, supervisor pause, held pause, leases, invocation receipts, observers | `work_orders.run_job` / `control` |
| Contract / recipe / claim / risk / effect validation, fingerprints | `pantheon_contracts` |
| Slot admission of a bound recipe, registry, interface | `slot_registry` |
| Learning status | not used: `learning_status.status_from_root` is a one-comparison, query-only projection, not readiness |

Source: `src/hive/pantheon_runtime.py` (library), `src/hive/pantheon_cli.py` (argparse), three additive lines in `src/hive/cli.py`.
Tests: `tests/test_pantheon_runtime.py` (real subprocess CLI, disposable Stores). Example inputs: `configs/pantheon-example/`.

## Run it (from the checkout root, PowerShell)

Run from `C:\hive-work\cmp` for the relative example order's `input`. Trusted defaults use packaged resource lookup,
independent of the working directory. Use a **disposable** store for the first run; the canonical store is
`C:/hive-work/demo/c5d` and is untouched unless you pass it.

```powershell
Set-Location C:\hive-work\cmp; $env:PYTHONPATH = "$PWD\src"
$S = "$env:TEMP\pantheon-demo"; $E = "configs/pantheon-example"
$env:HIVE_RESOURCE_FIXTURE = "1"                                      # disposable synthetic tutorial only; no inference
python -m hive pantheon supported                                     # exact executable vs blocked matrix
python -m hive pantheon registry --kind domain                        # slots.yaml rows
python -m hive pantheon interface --edition edition.genie             # edition/level/pack + the seven controls
python -m hive pantheon validate --task $E/task.json --recipe $E/recipe.json --order $E/order.json   # executable: true
$j = (python -m hive --store $S pantheon submit --task $E/task.json --recipe $E/recipe.json --order $E/order.json --intent-id demo-1 | ConvertFrom-Json).job_id
python -m hive --store $S pantheon submit --task $E/task.json --recipe $E/recipe.json --order $E/order.json --intent-id demo-1   # duplicate: true, same job
python -m hive --store $S pantheon inspect $j                         # QUEUED, no markers yet (read-only)
python -m hive --store $S pantheon run $j                             # existing executor; observer rejects 'page', accepts 'styles', then preview.zip
python -m hive --store $S pantheon inspect $j --canonical             # VERIFIED + task_control projection + OBS claims + result manifest
python -m hive --store $S pantheon halt $j --reason "look first" --intent-id hold-1   # held pause (add --stop to also write STOP)
python -m hive --store $S pantheon status $j                          # says exactly which explicit resume is needed
python -m hive --store $S pantheon resume $j --pause-intent hold-1    # releases the pause; add --clear-stop to remove STOP; does NOT run
python -m hive --store $S pantheon run $j --max-steps 1               # optional checkpoint: stops after one step, a later run continues
python -m hive --store $S pantheon list
```

`--store` goes before `pantheon`. Unknown job, unbound job, missing store: exit 2 with `{"error": ...}` on stderr.
A blocked or mismatched submit exits 2 and creates nothing (`BLOCKED: [{code, detail}, ...]`).

## Supported now (everything else is refused, never faked)

- Template `hive:rcp:RCP01` or `hive:rcp:RCP02`, derived topology `RULES`, **zero models**, `run` absent/`sequential`.
- Work-order tools `site.audit` (operator `hive:tool:site.audit@1`, kind `parser`|`rules`; serves `hive:cap:C08`, `C20`) and
  `site.preview` (operator `hive:tool:site.preview@1`, kind `rules`; serves no C-capability, so `capability_ids` must be covered by the audit).
- Task: mode `duty`/`practice`, activity `RESEARCH`/`PRACTICE`, `risk: "R1"` (computed from permission *Make* into the Store output folder),
  `budget.spend`/`input_tokens`/`output_tokens` 0 or null, `wall_seconds`/`attempts` no smaller than the order's, `acceptance` keys: `required_outputs` and `checks` (S05 exact checks, below) only.
- Six registered deterministic operators `pantheon.arith|pyast|lexrank|fields|contradict|docparse` (capabilities C02/C03/C07/C08/C09/C20) through the existing
  registered-subprocess executor and a thin packet adapter. Each step must carry `args: {"input": "step-N.input.json"}` (N = its step number): one frozen payload in the order's
  input **directory**, hashed at bind and re-hashed at every dispatch; no other argument, path or environment is accepted. Node ports are the operator's own
  `schema:<tool>.input@v1` / `.result@v1`. A refused operator result is exit 0 but the observer rejects it, so the step is never accepted. See
  `build/unified-v4-20261208/OPERATOR_INTEGRATION.md` and `configs/pantheon-operator-example/`.
- `task.acceptance.checks` may request S05 exact checks (`verifier:json-required-fields@v1`, `exact-json-reference@v1`, `operator-envelope-reference@v1`) on one JSON output of an
  accepted step (`envelope.json`, or `audit.json` for `site.audit`). The recipe must declare the same `verifier`. The check carries a hand-written `reference`; verdict/marker/outcome
  fields are refused. `run` issues the verdicts automatically after each accepted step; with no check requested nothing is verified.
- Order fields: `schema, goal, input, steps, wall_s, disk_bytes`; step fields `capability, attempts, action, args` (`args` only for the operators).
- **Every executed step needs exactly one recipe node** with `settings: {"work_order_step": N}` (1-based), the matching operator id and kind, and
  `effect_class` idempotent. A label on an unrelated step, a step with no node, or an edge against step order is refused.
  The check runs on the request, again on the **stored** work-order definition at bind time, and again before every `run`.

## Blocked, with the code you will see

`model_unsupported` (any learned/generative node or non-RULES topology: an unqualified model recipe is never run silently; the bridge calls and loads no model) ·
`template_unsupported` (RCP03–RCP10) · `risk_unsupported` (R2: needs exact pre/post checks + restorable backup; R3: needs a user grant) · `risk_understated` (R0) ·
`planner_unsupported` (`hive.goal`) · `sense_unsupported` (`speech.transcribe`) · `tool_unsupported` (registry/external tools) ·
`order_field_unsupported` (`composition`, `save_as`, graphs, registries) · `step_field_unsupported` (opaque `args`) · `budget_unsupported` / `budget_mismatch` ·
`acceptance_unsupported` · `mode_unsupported` / `activity_unsupported` (dream, stress, training, EXPERIMENT) · `verifier_unsupported` (recipe.verifier must be `NONE` or a registered S05 checker) ·
`args_unsupported` / `action_unsupported` / `verification_unsupported` / `verifier_not_declared` · `input_scope_invalid` ·
`qualification_not_grantable` (a recipe cannot declare itself qualified) · `binding_mismatch` · `capability_mismatch` · `mapping_invalid` / `mapping_mismatch` /
`effect_mismatch` / `edge_order_mismatch` · `node_unsupported`. Unknown fields in a task or recipe (`claims`, `grants`, `emits`, ...) fail validation outright.

## What is recorded (additive, Store kv + immutable artifacts + evidence-only events)

| Key | Content |
|---|---|
| `pantheon/submit/<intent_id>` | digest of task+recipe+order, `PREPARED`/`DONE`/`REFUSED`, job id. Same intent + other documents refuses |
| `pantheon/bind/<job_id>` | immutable binding: task/recipe artifact refs + digests, definition ref, bound requirement revision, node→step mapping, qualification (`UNKNOWN`) and run fingerprints |
| `pantheon/bound` | list of bound job ids |
| `pantheon/result/<job_id>` | set-once pointer to the result manifest (members[] with inputs/outputs/attempts, combine, OBS+VER/REF claims, acceptance, verification, effects, costs) written when the job is `VERIFIED` and every requested S05 check has a valid verdict |
| `pantheon/policy/<receipt id>` | immutable S08 policy receipt (owner event `pantheon.policy.issued`) for one confined Make operation; re-derived on every read |
| `pantheon/verification/<job_id>` | index of the S05 verdicts issued for the checks bound at submit (the verdicts themselves are `pantheon/verdict/...`) |
| events `pantheon.bound`, `pantheon.result_recorded` | evidence-only (do not move any record's `event_cursor`) |

Binding is additive metadata keyed by job id (the `pantheon/*` keys above, immutable artifacts and evidence-only events). The bridge writes no field into the job record; only the existing executor
advances a job, exactly as for any work order, so `hive work inspect`, `hive task status` and old readers still see bound jobs in their normal shape. The work order itself is created by
`task_control` under intent `pantheon-<intent_id>`. One job has one binding: another intent for the same job is a duplicate if the documents match, refused otherwise.
A `work amend` after binding marks the binding **stale**; `run` then refuses until a new contract is submitted.

## Evidence and markers

- `OBS` only, per output file, through `pantheon_contracts.validate_claim` with a resolver built from this call's own facts: the accepted attempt's exact observer
  `ok`, plus the output folder re-hashed against the job's manifest (`work_orders.manifest`). A changed byte removes that step's claims and reports a problem.
- Ordinary `run` produces OBS claims, plus `VER`/`REF` only for S05 checks the task requested at submit (`acceptance.checks`). Explicit `pantheon verify` can issue S05-owned `VER`/`REF` for the narrow canonical JSON property described below. Nothing in the CLI accepts caller verdicts, grants or markers. A refuted check is a durable `REF`, not an acceptance; `acceptance.met`/`verified` stay false.
- `qualification.status` is always `UNKNOWN`. The qualification fingerprint is recorded at bind time; `inspect` recomputes it from the current tool identity and reports `fingerprint_current: false`
  after drift. That field is reporting only: the bridge's own stale check (`stale`) covers definition, requirement revision, step mapping and frozen inputs, not tool code. Tool-implementation drift
  (registry bytes, adapter, operator source, interpreter pin) is refused by the shared executor at dispatch: the job goes `BLOCKED` with `registered tool changed` before any invocation, so `run` cannot execute drifted code.
- `effects[].gate` is `gate_effect` over an S08 **policy receipt** (`pantheon_policy`): the shared executor derives and journals it immediately before each new effect (also through the
  legacy `work run` entry) and re-verifies it inside the dispatch/effect transaction. `ready: true` only with an applicable, authenticated, current receipt; before the executor issues it,
  after drift, or when denied it is `false` with the missing kind. Allowed: confined R0 Look / R1 Make into the job's own Store output folder (no user files, network, spend, sensing).
  R2/R3, sensitive, Reach, Spend and interactive grants remain unsupported (no grant issuer exists; consent is never fabricated).
- `acceptance` has two scopes. `required_outputs` is a mechanical presence check on re-hashed outputs; it is not a verdict. When the task requested S05 `checks`, `acceptance.met` and `acceptance.verified` also require
  every requested check to be a valid **accepted** S05 verdict (a refused operator result, a REF, a pending or invalid check is not accepted). With no S05 check requested there is no VER and `verified` is false.

## Controls

Held pause (`halt`) is a `task_control` pause intent: survives restart, released only by `resume --pause-intent <that id>`. `halt --stop` also writes the Store's `STOP` file
(what `hive stop` writes); `resume --clear-stop` removes it. `run` honours held pause, `STOP`, supervisor pause and live leases through `work_orders.run_job` and reports
`run.attempted:false` with the reason. Neither `halt` nor `resume` runs or kills anything.

## Read-only API for the public projection exporter

`pantheon_runtime.inspect_bound(root, job_id)`, `list_bound(root)`, `status(root, job_id)`: open the Store query-only (`selection_pipeline.open_readonly`), write nothing, contain no absolute
paths (outputs: name, sha256, Store-relative path), keep `UNKNOWN` as `UNKNOWN`, and include failures/stale/problems.
`pantheon projection export` uses the separate public exporter described below.

## Exact-property verification (explicit, no producer execution)

```powershell
python -m hive pantheon verifier list
python -m hive pantheon verifier describe verifier:json-required-fields@v1
@{kind='json-required-fields'; required_fields=@('references')} | ConvertTo-Json | Set-Content "$S/acceptance.json" -Encoding utf8
$v = (python -m hive --store $S pantheon verify $j --step 1 --output-name audit.json --verifier verifier:json-required-fields@v1 --acceptance "$S/acceptance.json" | ConvertFrom-Json)
python -m hive --store $S pantheon verifier status --receipt $v.id
```

The job must already be Pantheon-bound and its selected step accepted, with unchanged producer history, inputs and output manifest.
Only a top-level JSON output file is supported. The verifier checks a canonical JSON snapshot, separately pinning the original output bytes.
Required-fields acceptance contains exactly `kind: json-required-fields` and a nonempty, unique `required_fields` list (up to 256 top-level names).
Extra output fields are allowed; no field values or semantics are checked. A failed property produces a durable REF, rather than passing or disappearing.

Exact comparison accepts either an already pinned Store reference or one explicit reference file:

```powershell
# reference.json is an explicit synthetic fixture or an owner-supplied reference, never an inferred oracle.
@{kind='exact-json-reference'; reference_kind='synthetic_fixture'} | ConvertTo-Json | Set-Content "$S/exact.json" -Encoding utf8
python -m hive --store $S pantheon verify $j --step 1 --output-name audit.json --verifier verifier:exact-json-reference@v1 --acceptance "$S/exact.json" --reference "$S/reference.json" --reference-kind synthetic_fixture
```

For `--reference`, acceptance contains exactly `kind` and the matching `reference_kind`; the CLI derives the immutable reference pin.
`owner_supplied_reference` is the other fixed label. Without a file, acceptance additionally contains `reference_ref`, with exactly one matching
`--input-ref artifacts/<sha256>.json`. Reference labels establish provenance only; equality does not establish the reference's truth.
Canonical JSON equality distinguishes booleans from numbers and provides no tolerance or semantic comparison.

Acceptance/reference JSON is bounded to 2 MiB, rejects duplicate fields and nonfinite numbers, and is checked before avoidable artifact writes.
Caller outcomes, authority dictionaries, markers and verdicts have no argument or acceptance field. Issuance invokes the registered verifier and
`validate_stored_claim`; status authenticates saved receipts again and lists changed/revoked evidence as invalid/UNKNOWN without rewriting it.
Inventory/describe/status are read-only; missing Stores create nothing. Unsupported commands and invalid requests exit 2.
These checks do not qualify a capability, verify arbitrary code or media behavior, or calibrate a model. Qualification stays UNKNOWN.

## Sanitized public export

```powershell
python -m hive pantheon projection export --output "$env:TEMP/CURRENT_PROJECTION.json" --public-evidence-root build/unified-v4-20261208/public-evidence --as-of 2026-12-08
```

Both destination and trusted public evidence root are explicit. Output must have an existing parent and lie outside the read-only evidence root.
`--source-head` optionally labels an explicit source SHA; the default is null. The known local evidence tree is a 6 December published snapshot,
not verified current live state. The CLI supplies no local readiness dictionary or status callback: rows remain UNKNOWN with null measurements
without anchored public receipts. Validation failure preserves the previous output. Export neither publishes nor creates a publication manifest.
The existing release flow must bind any later publication to file digests; no public website contacts this workstation.

## Candidate metadata and offline guide

```powershell
python -m hive pantheon catalog list
python -m hive pantheon catalog query --category language --max-params 9000000000
python -m hive pantheon catalog query --license-hint MIT
python -m hive pantheon catalog query --require-license MIT
python -m hive pantheon guide --format text
python -m hive pantheon tutorial --edition edition.genie --level simple --pack starship
python -m hive --store $S pantheon guide --job $j
```

Catalog commands read bundled supplied metadata (or explicit `--path` JSON) and filter by `--category`, `--publisher`, `--max-params`,
`--license-hint`, or `--require-license`. A license hint does not establish a verified license; the last filter excludes unverified records.
Metadata matches establish neither installation nor usability, admission or qualification. These commands do not scan models, load weights,
query endpoints or download anything. Unknown counts are not measured absence.

The scripted guide uses registry slot IDs and cosmetic names, returns JSON by default, and supports plain `--format text`.
All seven controls appear at every valid edition/level/pack combination: Stop, Permissions, Activity, Memory, Data/export, Limits, Why this result.
Each has actual existing command routes or an explicit unsupported reason. Personal-memory keep/fix/forget, reset and S08 grant/revoke remain unsupported.
The first-run sequence uses an explicit unique disposable Store, absolute packaged example paths and fixture accounting, then runs only existing deterministic tools.
Record the printed Store and job IDs. After restart, `guide --job` reconstructs progress from persisted bound-job execution evidence, rechecking output hashes;
reading a tutorial never marks work complete. Switching edition or pack writes no evidence and changes no authority. There is no GUI, service or separate tutorial queue.

## Installed use (validated on the accepted wheel, outside the checkout)

Current validated wheel: `build/unified-v4-20261208/final-package-20261208-051816-coverage-fixed/wheel/hive_local-0.4.0.dev1-py3-none-any.whl`, SHA-256 `57a2eab03f77f337292a2d8d3204285ac997db450f52bf74b8febc745f0aa36c`; its record is `PACKAGE_CURRENT.md` in `build/unified-v4-20261208/`. `PACKAGE_ACCEPTED.md` (wheel `5843ccac…8cad`) is historical: it predates the coverage detachment fix. The commands below were each executed by the installed interpreter from a directory containing deliberately invalid
`configs` files; trusted defaults come from the packaged resources, never from the working directory.

```powershell
$py0 = "C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe"
$wheel = "C:/hive-work/cmp/build/unified-v4-20261208/final-package-20261208-051816-coverage-fixed/wheel/hive_local-0.4.0.dev1-py3-none-any.whl"
$V = Join-Path $env:TEMP ("hive-v4-" + [guid]::NewGuid().ToString("N"))             # new directory outside the checkout
& $py0 -B -m venv --system-site-packages "$V\venv"                               # reuses the installed PyYAML 6.0.3
& "$V\venv\Scripts\python.exe" -B -m pip install --no-index --no-deps $wheel       # own wheel only: no index, no dependencies, not editable
$py = "$V\venv\Scripts\python.exe"; Set-Location $V; Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
$env:HIVE_RESOURCE_FIXTURE = "1"; $env:HIVE_RUNTIME_PROFILE = "development"; $env:PYTHONDONTWRITEBYTECODE = "1"; $env:PYTHONIOENCODING = "utf-8"
& $py -B -m hive pantheon supported                                              # query-only commands create no Store
& $py -B -m hive pantheon registry; & $py -B -m hive pantheon guide --edition edition.genie --level simple --pack starship
```

Smoke path with a **disposable** Store (`--store` goes before `pantheon`; never pass `C:/hive-work/demo/c5d`): `submit` → `run` → `inspect --canonical` exactly as in the checkout section above, with
the packaged example directory from `python -c "from hive.resources import config_path; print(config_path('pantheon-operator-example'))"` and `order.input` pointed at a writable directory holding the `step-N.input.json` payloads.
The installed source manifest records `layout: installed_byte_snapshot` with `git_commit: null`, `dirty: null`: an installed package never claims a clean Git source.

### Retained-selection trials (public synthetic fixtures only)

Fixture trials compare two deterministic recipes on constructed public cases under exact-reference acceptance. They are engineering fixtures: `fixture_only`, qualification `UNKNOWN`, natural-learning acceptance false.

```powershell
$T = "$V\trial-store"; $P = (& $py -B -c "from hive.resources import config_path as c; print(c('pantheon-trial-example'))")
& $py -B -m hive.pantheon_trials --store $T init --label "disposable fixture trial"
& $py -B -m hive --store $T pantheon trials validate --plan "$P\plan.json"
$c = (& $py -B -m hive.pantheon_trials --store $T freeze --plan "$P\plan.json" | ConvertFrom-Json).comparison
& $py -B -m hive --store $T pantheon trials run $c
& $py -B -m hive.pantheon_trials --store $T inspect $c                 # read-only: Store bytes and mtimes are unchanged
$a = (& $py -B -m hive --store $T pantheon trials activate $c | ConvertFrom-Json)     # fixture activation of the winner; replay is a no-op
& $py -B -m hive.pantheon_trials --store $T reuse $c --case "$P\later-public.json"    # later disjoint case: deterministic recipe replay, no model
& $py -B -m hive --store $T pantheon trials rollback --target $a.incumbent_checkpoint --expected-current $a.checkpoint
```

Repeating `freeze`, `run`, `reuse` or `activate` for a completed comparison adds no usage rows, verdicts or policy receipts. Standalone (`hive.pantheon_trials`) and integrated (`hive pantheon trials`) routes share one Store format.

### Coverage reconciliation (query-only, no Store)

```powershell
& $py -B -m hive pantheon coverage                                     # same JSON as: & $py -B -m hive.pantheon_coverage
& $py -B -m hive pantheon coverage --inventory <historical-public-inventory.json>   # optional, explicit, read only (2 MiB cap)
& $py -B -m hive pantheon coverage --inventory <inv.json> --mapping <links.json> --registry-snapshot <snapshot.json>
```

Default output: 37 HIVE rows (26 capabilities + 11 systems), every one `UNKNOWN` with `authority: NONE`; 338 catalog candidates, 1 conflict, all `not_observed` and ineligible; six deterministic operator registrations
with their public fixtures; no inventory, links or registry (`not_supplied`, null counts, never zero). The global `--store` is ignored; no Store is opened or created. A supplied historical inventory is labelled
historical public (dated, not live); supplied links and registry snapshots stay `UNVERIFIED`. Category hints are descriptive metadata only, never coverage proof. Nothing here qualifies a capability.

## Known gaps

- `site.audit`/`site.preview` and the six deterministic operators; no structured-data (`hive.goal`/M2) path, no model recipe, no RCP03+, no graph edges or non-sequential combine. `RCP02` is a label: the only classical-search extent is `pantheon.lexrank` frozen-pool rerank.
- S08 covers bounded local Make receipts only (no grants, R2/R3). S05 is exact-property only (no calibrated verifier); verdicts never move qualification from `UNKNOWN`.
- A changed requirement needs a new contract; there is no rebind. Tool-implementation drift (source, adapter, registry, interpreter) is refused by the executor at dispatch (job `BLOCKED`); `inspect` only reports `fingerprint_current: false`.
- Qualification scope: only `RCP01`/`RCP02` (label) on `RULES` topology with `site.audit`/`site.preview` and the six pure operators. Everything stays `UNKNOWN`. No model recipe, RCP03+, R2/R3 work, or natural-learning
  acceptance is qualified or claimed; fixture trials are engineering fixtures only.
- Retained selection history (`pantheon trials`/selection bridge) is accepted for the bounded single-writer history repair only. Reviewed leftovers (all P3): a spurious error can follow a report admitted just before a concurrent decision
  closes the run; active-seconds accounting could refuse a later report if two `run` processes shared one Store; completed/unfinished statuses rely on owner-journal authenticity (no journal rewriting is assumed).
  Multi-process concurrency and trust-boundary behaviour are **not qualified**; run one process per Store.
- Relative example input paths require the appropriate cwd; the guide rewrites the example order to its absolute bundled input.
- Disk admission is the existing executor's; a nearly full volume blocks a run with that reason (the tests pin free bytes exactly as `test_work_orders.py` does).
