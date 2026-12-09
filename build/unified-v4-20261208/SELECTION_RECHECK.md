# Independent bounded selection recheck — 8 December 2026

**Acceptance: findings; do not accept this frozen integration yet.** Existing requested suites: **48 passed, 1 failed**. Final independent cases: **3 passed, 7 failed**. The seven new failures reproduce a retained-report authentication gap; assertions remain failing, with no xfail, skip, or production fix.

## Target and scope

Observed shell and Python cwd: `C:/hive-work/cmp`; branch `build/prototype`; HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`. All seven supplied frozen implementation/dependency hashes matched before testing. The 31-entry bridge source manifest was unchanged at final readback: SHA-256 `782e8846a068240335b4b9c2ab02ec4140d1af7a60826a4f126111e905b75630`. The seven named implementation hashes were read before the tests; the full manifest snapshot was captured during the test window and compared after completion. Source is honestly `dirty:true`, not clean release evidence.

Review packet dispatch provenance: router tester 95%, heuristic Opus 65%; parent selected the authorized cheaper Sol/high worker. No router/model/inference call was made by this reviewer. No nested agents.

Only new repository files owned/written: `tests/test_pantheon_selection_recheck.py` and this report. No production or existing-test edits, Git mutations (including fixture repositories), publication, deployment, model/API/inference/download/service use, canonical c5d Store access, live MOM/OBS access, private evaluator/holdout/brain access, or broad-core reruns. All execution was on synthetic disposable temporary Stores. Every independent execution Store was explicitly initialized with `B.initialize`.

Read the bridge handoff, trial example README, bridge/trials implementation, typed SP seams, tests/conftest/helpers, local site-tool implementation, setup resource copy rules, and relevant v4 selection/acceptance/stop/test text. Helper audit found no fixture Git commits or network/server/model paths in these selected tests: bridge jobs execute pinned local deterministic operators; legacy CLI jobs execute local site audit/ZIP tools. The existing CLI bootstrap patches disk free-byte measurement for fixture admission; it does not replace producers, S05, or network/model responses. The autouse fixture initializes a temporary campaign ledger only.

## Findings

### P1 — Retained reports are not authenticated against their own frozen arm/case/output/evaluator at evaluate and fixture activation

Locations: `src/hive/selection_pipeline.py:394` (`_case_verdict`), `:424` (`evaluate`), `:515` (`activate`); bridge `:580`.

Ingest correctly enforces report binding and calls `B.validate_report` / `validate_output`. Evaluation subsequently checks a retained report's `frozen_ref`, but does not revalidate its evaluator/output/detail identity or bind each check to the enclosing report's candidate/case/output. The hardcoded check resolver authenticates the check's **own** fields. A real valid check from baseline/case-retain can therefore be counted as challenger/case-trap when an indexed retained report points to that check.

Reproducer: use the real completed public comparison, create a new immutable report artifact changing one field, and substitute only that artifact ref in `selection/outcomes/<cid>`. Original reports, source bytes, owner freeze, canonical jobs, receipt artifacts and all event journals remain intact. Restore the pointer in `finally`. This tests a retained/indexed source substitution, not arbitrary rewriting of the entire Store history.

All three substitutions below yielded `SELECTED` with `unknown=[]` and also passed `B.activate`:

- `output_ref`: another real job's output, from baseline/case-retain.
- `evaluator.sha256`: all zeros instead of the frozen evaluator digest.
- `check_refs`: baseline/case-retain's real accepted check attached to challenger/case-trap.

Tests: `test_retained_report_substitution_is_reauthenticated[output_ref/evaluator/check_refs]` and `test_fixture_activation_refuses_rebound_retained_evidence[output_ref/evaluator/check_refs]`.

Actual first activation with the wrong output created governing fixture checkpoint `artifacts/c33c4b3e97503792e378a2c2e6cd37b36ad6e1f8094ea54dc580ff1fd5c5b8ad.json`, with `promoted:true` and incumbent `artifacts/1e45415c3a5cf54bca909bc55aaf8c0342db4e82c765ddbfc91a4c6834493c0e.json`. Evaluator/check substitutions subsequently returned `promoted:true, duplicate:true`. No production activation was attempted or granted.

Suggested bounded correction: add a pure retained-report validator used by evaluate and activation, checking exact report schema/bindings and check-to-report identities. It must not rely solely on reproducing an evaluation that ignores the changed fields. Keep historical reports immutable and return UNKNOWN/INCONCLUSIVE or refuse when their current evidence fails.

### P2 — Retained report effort can be replaced with unauthenticated totals

Location: `src/hive/selection_pipeline.py:424` and effort accumulation immediately below it.

`test_retained_report_substitution_is_reauthenticated[effort]` changes only retained `effort.wall_s` by +1000 seconds. Evaluation still returns `SELECTED`, no unknowns, and wall time changes from **1.5** to **1001.5** seconds, although real canonical execution totals are unchanged. This makes inspection cost and cost-per-correct-completion untruthful. New ingest does reject invented costs; the gap is retained evaluation. Activation of the inflated-cost variant was not exercised by this case; its stored-decision equality check may refuse it.

Revalidate the whole ordered report history against canonical cumulative job totals, preserving pause/resume deltas and checking attempts/status/costs without charging an invocation twice. Do not compare old UNFINISHED status directly with today's completed job without accounting for its historical observation boundary.

### P2 validation-fixture gap — Current isolated installed-layout test omits a transitive resource

Existing failure: `tests/test_pantheon_selection_bridge.py::test_isolated_installed_layout_runs_standalone_and_integrated_cli`, line 416, during integrated `validate`, before any installed job execution:

```
{"error": "FileNotFoundError: HIVE packaged configuration resource not found: theme-packs"}
```

The new registered-slot validation imports `slot_registry`; its module-level `DEFAULT_PACKS=config_path("theme-packs")` needs that resource even for validation. The test copy includes slots and other listed configs but omits `theme-packs`. `setup.py` already copies theme-packs, so this failure is **not evidence of a broken real wheel**. It does mean the claimed relocated-package E2E is not green on the final dependencies; run the corrected isolated fixture and the separately owned real-wheel check. Existing test left unchanged under file ownership.

## Successful bounded checks

The source-layout bridge tests passed: **17 passed / 1 installed-fixture failure** (including all five parent malformed-slot cases). Legacy selection **24 passed** and CLI surface **7 passed**. They exercise actual output/S05 binding, real REF=0, source and immutable binding drift, before-effect sealing/no retrofit, index method/job rerouting refusal, no-gain incumbent retention, rejected challenger lineage, exact later method reuse, production activation refusal, fixture checkpoint activate/compatible revert, source read-only inspection, and paused replay. The installed test failed before its E2E actions.

Independent successes:

- **STOP + restart:** while STOP/held pause were active, all four reports were UNFINISHED with zero effort; no invocations, receipts or usage rows existed. P_correct_completed and no_gain stayed null. Explicit release resumed the same four jobs. Exactly four distinct invocation IDs, four verdict keys, four usage rows, eight report observations; usage invocation IDs matched committed attempts. Completed replay changed none of those counts or outcomes. Canonical wall seconds summed to **1.39**, exactly the report delta total.
- **Pending report authority:** caller COMPLETED and FAILED_INFRA claims refused against unexecuted jobs; caller calls=1 or wall_s=1 refused; real zero-cost UNFINISHED accepted and all four cases remained UNKNOWN. No executed effects.
- **Later method override:** an input containing `method=naive_substring` refused before new input execution/job binding, while the retained selected method was tokenized BM25. Counts stayed unchanged.

Actual STOP fixture readback: `C:/Users/ianmy/AppData/Local/Temp/pytest-of-ianmy/pytest-355/test_stop_restart_preserves_jo0/stop-synthetic-store`; comparison `cfac0b3f8e7a1b23ba2479792842882a9f17a8e5353c526404487eb029c76afd`; unique owner freeze sequence **9**.

| Arm/case | Canonical job | bound seq | observed attempt seq | S05 receipt seq | active seconds |
|---|---|---:|---:|---:|---:|
| baseline/retain | wo-9ac74f554860cc90 | 4 | 17 | 19 | 0.312 |
| baseline/trap | wo-28fe7b716c746043 | 2 | 26 | 28 | 0.328 |
| challenger/retain | wo-dee651dfde9bb751 | 8 | 35 | 37 | 0.437 |
| challenger/trap | wo-6387235ed8126f16 | 6 | 44 | 46 | 0.313 |

Thus all bind events precede seal and each actual observation/receipt follows it; no duplicate verdicts occurred. Baseline accepted/refuted 1/1 (P=0.5, active 0.64s, 0.64s per accept); challenger accepted/refuted 2/0 (P=1, active 0.75s, 0.375s per accept). These are constructed public reference properties, not generalization or learning gains.

## Commands and exact results

All pytest processes used this absolute interpreter and environment:

```powershell
$env:HIVE_RESOURCE_FIXTURE='1'
$env:HIVE_RUNTIME_PROFILE='development'
$env:PYTHONPATH='C:/hive-work/cmp/src'
$env:PYTHONDONTWRITEBYTECODE='1'
```

Requested final-dependency baseline:

```powershell
& 'C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe' -B -m pytest -p no:cacheprovider -q --tb=short tests/test_pantheon_selection_bridge.py tests/test_selection_pipeline.py tests/test_pantheon_cli_surface.py
```

**48 passed, 1 failed in 278.45s**, exit 1. Only failure: missing theme-packs in isolated installed fixture.

Independent first seven cases (before adding three explicit activation reproducers):

```powershell
& 'C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe' -B -m pytest -p no:cacheprovider -q --tb=short tests/test_pantheon_selection_recheck.py
```

**3 passed, 4 failed in 92.73s**, exit 1.

Same command against the final ten-case independent file:

**3 passed, 7 failed in 107.56s**, exit 1. Four retained-substitution evaluation failures; three fixture-activation refusal failures. No skipped/xfail cases. Final two commands together cover 59 cases: 51 passes and 8 failures; this is not represented as a single combined run. Earlier author 44-pass evidence is not final acceptance.

Read-only manifest capture/recheck used `python.exe -B -c 'import json; from hive import pantheon_selection_bridge as B; print(json.dumps(B.source_snapshot()))'`. Additional read-only fixture evidence was extracted using `SP.open_readonly`, `R.inspect_bound`, `iter_events`, and the existing frozen/indexed artifacts, without running jobs. A first cwd/manifest diagnostic hit a PowerShell/native-argument quoting NameError; it was corrected with `dict(cwd=..., snapshot=...)` and completed. It did not mutate source or affect test results.

## API and truth limits

Bridge surface: initialize, validate_plan, champion_key, slot_binding, freeze, run, inspect, activate, reuse, rollback. Thin standalone `python -m hive.pantheon_trials` and integrated `python -m hive ... pantheon trials` route through the existing canonical executor, S05, SP and checkpoint APIs. No extra queue, evaluator callback, promotion authority, or method-level qualification.

Typed recipe_case_refs bind execution contracts before the unique owner seal; output_refs remain empty. Recipe graph/qualification fingerprint may match across methods; procedure payload_settings.method, run fingerprints and payload hashes remain distinct. Champion identity is family version + capability set + fixture version + regime; the registered slot is a separate routing/display binding. Source and installed manifest truth labels, same_source_mechanism public reference pools, fixture-only authority, unmeasured tokens/RAM/energy, deterministic zero model calls/spend, and UNKNOWN qualification remain intact in observed valid execution.

No natural learning acceptance, independent dataset holdout, calibrated verifier population claim, C07 qualification, model/null-model arm, R2/R3 effect, PANEL/CHORUS, production activation, deployment, or actual wheel acceptance is established here. Retained-report authentication remains the substantive blocker.

## Frozen bytes before/after

Each listed implementation/dependency hash was unchanged; the complete 31-file source-manifest aggregate also matched. No production or existing-test edits were made.

| File | SHA-256 |
|---|---|
| `src/hive/pantheon_selection_bridge.py` | `6f4ff0221290d27543751775ff48c8fc5b4c12b848e7476561f842606b2a02eb` |
| `src/hive/pantheon_trials.py` | `76e44600ca8efd1f379247bc1008888f0bac01ee1938cdd1f9cf700debe48d0c` |
| `src/hive/selection_pipeline.py` | `0eeff180442afbc1c73cf53dd4bf24a02b5c7cf43acc028cb443393fb8b2c6a9` |
| `src/hive/pantheon_cli.py` | `f61785e4242b5bedd78fc4e4582b80d1eea7f001dc627350220432c11f1efcd6` |
| `src/hive/pantheon_verification.py` | `cd65f589e6d15401f42e888f8780eac4f0e82066a875b2cd680caff0171178fd` |
| `configs/pantheon-verifiers.yaml` | `67c7fbd05c81038f6e7b98110e13d2c6bc1e4f95bc23f0a99265e249bb36b34f` |
| `src/hive/work_orders.py` | `47725be7d83b7a8b789eae3fa1b7436610a8bb46e64b3f559a8da0d19bbd325c` |
| `src/hive/slot_registry.py` | `b540727bd8c4121f0f478ac4d814957c2fb15e3e9941e312ff2f76db17ec86fe` |
| `configs/slots.yaml` | `b77cfc4787360f38c9a6478fef4fe044d8c30faf5ac0fc5b020a759aafdd61c1` |

Existing test hashes observed during the run and checked at closeout: bridge `1488545d696792384493e90245d6bc589a19e7d201ce28491cdb8dbb47a4bc69`; selection `465ed113206af0eb189fde8551adca0a3391291408ad49db372fcb8c226ab716`; CLI `ffc8f0d9208dcc0033918fd4ea22d12ac35eaedaa7027f43f6bffa4ccef83663`. Setup remains `0d72acf6767d726080d4c3bb7e0e88e712bf37bc4a2a4c9ddd56c8bbbba9399d`.

Both reviewer-owned files are released to the parent at closeout. No edits or additional workers remain pending.

