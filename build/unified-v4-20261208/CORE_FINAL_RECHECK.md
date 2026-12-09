# Core final recheck + real CLI E2E — 8 December 2026

**Disposition: IR-01 closed. One new P3 (E2E-01) found and left as a visible failing test. Not a clean sign-off of the "verifier idempotent" claim.**
Local source-tree evidence only: no installed wheel, no browser/device/server, no model.

## Target and ownership

Verified before and after: cwd `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`.
No git mutation, nested agent, network/loopback server, model call, download, deployment, canonical Store (`c5d`), MOM/OBS, private data.
Owned/created: `tests/e2e/pantheon-runtime.e2e.ts`, this file, `build/unified-v4-20261208/e2e-core-final-20261208-041149-225519/`
(`report.json`, `source-hashes-before.txt`) and `build/unified-v4-20261208/e2e-core-final-pytest-logs/pytest.txt` (log of the counted pytest run).
No production or existing test edited. Router/model choice is the parent's record, not measured here.

## Source identity (SHA-256)

| File | Hash | Drift |
|---|---|---|
| `work_orders.py` | `47725be7d83b7a8b789eae3fa1b7436610a8bb46e64b3f559a8da0d19bbd325c` | none (= corrected W) |
| `pantheon_operator_adapter.py` | `3c802a97…c015` | none |
| `pantheon_policy.py` | `4f061184…90ba` | none |
| `pantheon_runtime.py` | `8401c851…3782` | none |
| `pantheon_verification.py` | `1a1a3dda…b044` | none |
| `configs/pantheon-verifiers.yaml` | `63ba68d8…70cb` | none |
| `pantheon_operators.py` | `ade80c5f…c9d1` | none |
| `task_control.py` | `eb8cb9a1…3688` | none |
| `pantheon_cli.py` | `f61785e4242b5bedd78fc4e4582b80d1eea7f001dc627350220432c11f1efcd6` | unchanged across all my runs (selection agent's register/dispatch tuple is already in it; not reviewed) |
| `selection_pipeline.py` | start/pre-E2E `13404a6cc85abdf728946ca3c93fdbd21ba3c1d08ec0177ab1a9d53c66f9705f` → end `0eeff180442afbc1c73cf53dd4bf24a02b5c7cf43acc028cb443393fb8b2c6a9` | **drifted at 04:11:57, seconds after the final E2E run started** (concurrent selection agent; not mine) |
| `open_readonly` text (AST lines 581–633 + trailing newline) | `65b3b4fc029c5b3889a09307895c5bf5922c1f6a14a23ba2e35a8e910a3b2cb3` | **unchanged** (matches the prior record) |
| `tests/e2e/pantheon-runtime.e2e.ts` | `c98c7be2c8105063c47bc75314ce5d99becfa0d4d11f5290bc4efb3ee36289aa` | final |
| `tests/e2e/work-orders.e2e.ts` (retained) | `eadcdf111ecfa76dd31a8d05a2018861a294ea19feedcf4ed266ac652f4f7b48` | unchanged |

Consequence of the `selection_pipeline.py` drift: the pytest batch and most E2E subprocesses ran against `13404a6c…`; any CLI process started after 04:11:57 may have loaded the new file. Pantheon read paths depend only on `open_readonly`, whose function text is identical, so I attribute no result to the drift, but I did not re-run on the new file. Selection work is not reviewed here.

## IR-01 — closed

`work_orders._gate_effect` (line 122) now does `if issue: PP.issue(...)` then `return PP.require(...)`, so the shared path resolves an applicable, authenticated receipt immediately after issuance and before step/attempt directories or packet preparation (call at line 857; verify-only calls remain at 903, 968, 1011 in the dispatch and effect transactions, so those checks are not weakened).
Evidence: `tests/test_pantheon_integration_recheck.py::test_legacy_executor_requires_authentic_policy_at_the_actual_effect[True]` (the corrupting case, final `assert not out.exists()`) and `[False]` both PASSED in the counted run below. No skip/xfail.

## 1. Pytest regression (one complete run)

```
HIVE_RESOURCE_FIXTURE=1 HIVE_RUNTIME_PROFILE=development PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=C:/hive-work/cmp/src
C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe -B -m pytest -q -p no:cacheprovider --tb=short -rA \
  tests/test_pantheon_integration_recheck.py tests/test_pantheon_operator_runtime.py tests/test_pantheon_execution_review.py \
  tests/test_pantheon_execution_fixes.py tests/test_pantheon_verification.py tests/test_work_orders.py tests/test_task_control.py tests/test_work_order_claim_history.py
```
**182 passed in 241.10s; 0 failed/skipped/xfailed.** Per file: integration_recheck 16, operator_runtime 57, execution_review 35, execution_fixes 18, verification 22, work_orders 13, task_control 15, work_order_claim_history 6. Log: `build/unified-v4-20261208/e2e-core-final-pytest-logs/pytest.txt`.
Before running I grepped all eight files and their imports for git/`Stub`/HTTP server/socket use: none (`test_pantheon_execution_review.py` actively blocks `socket.connect`). The disk-suite files were **not** run. History retained: the prior reviewer's 185-pass batch included `test_source_workflow` fixture `git init/commit` and loopback `Stub` servers, contrary to scope; it is neither repeated nor counted here.

## 2. Real CLI E2E (Tester Army, tools-only target `cli`, workers 1, retries 0)

```
HIVE_PYTHON=<same python> npm_config_offline=true npm_config_update_notifier=false NO_UPDATE_NOTIFIER=1 E2E_TELEMETRY_DISABLED=1 DO_NOT_TRACK=1 \
HIVE_RESOURCE_FIXTURE=1 HIVE_RUNTIME_PROFILE=development PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=C:/hive-work/cmp/src
npx --no-install e2e run tests/e2e/pantheon-runtime.e2e.ts tests/e2e/work-orders.e2e.ts --workers 1 --retries 0 --trace on --no-cache \
  --output build/unified-v4-20261208/e2e-core-final-20261208-041149-225519
```
Report: `build/unified-v4-20261208/e2e-core-final-20261208-041149-225519/report.json` (run `01a25591-3c48-762f-86b0-245b1a44c4eb`, e2e 0.21.1, exit 1): **4 selected, 3 passed, 1 failed, 0 flaky** (8 other discovered tests in the repo were not selected). No installs, network or agent steps; telemetry disabled by env only (global settings untouched).

| Test | Result | Time |
|---|---|---|
| six deterministic operators journey | passed | 36.2 s |
| genuinely wrong reference is REF, never acceptance | passed | 4.0 s |
| checkpoint then continue leaves one active S05 verdict per check | **FAILED** (E2E-01) | 5.9 s |
| retained `work-orders.e2e.ts` (old flow) | passed | 3.4 s |

**Journey (every command a fresh `python -B -m hive` process, no monkeypatch, real disk headroom — C: had ~16 GB free, no admission block):** validate → submit (+ duplicate = same job) → pre-run inspect (no receipt, no output dir) → `run --max-steps 2` → `halt --stop` → status names the held pause → `run` and legacy `work run --job` refuse (ledger stays 2 lines) → restart `inspect --canonical` leaves every Store byte unchanged → `resume --pause-intent` alone still blocked by STOP → `resume --clear-stop` (does not run) → `run` completes `VERIFIED`, 6 steps over all six tools (arith, pyast, lexrank, fields-CSV, contradict, docparse), 6 S05 checks `accepted`, `acceptance.met/verified` true, markers OBS+VER, qualification `UNKNOWN`, 6 distinct `hive:policy:<sha>` S08 receipts all `gate.ready`, checkpointed outputs byte/mtime-identical → each envelope re-read from disk, hash equals reported, and compared with **hand-written literals in the test** (not S05, not the producer) → read-only `inspect/list/status/verifier status/guide --job` leave every Store file byte unchanged → replay: `attempted:false`, `result.same`, usage ledger bytes, `output/` snapshot and kv/event row counts (from a private copy of the db) all unchanged; 6 policy rows, ≥6 verdict rows, 1 result row.
Wrong-reference case: reference deliberately says `7/4` for `7/8 + 3*(1/8)` (true value `5/4`); job `VERIFIED`, markers OBS+REF, outcome `refuted`, `acceptance.met` false before and after restart and replay.

### E2E-01 — P3: checkpoint/resume mints a second active S05 verdict for already-verified steps

Minimal repro (the failing test): 2-step job, `run --max-steps 1` → `verifier status` shows 1 verdict; `run` again → job `VERIFIED`, acceptance met, but `verifier status` lists **3 active accepted verdicts for 2 checks** ("got 3 wanted 2"). The six-tool journey shows the same: 8 `pantheon/verdict/*` rows and 8 `pantheon.verification.issued` events for 6 checks; steps 1–2 each have two (events 14/15 then 37/38).
Root cause (diffed from the retained Store): `verify_bound_step` derives the claim id from the `producer_receipt_ref`, which is a snapshot of the whole job record (cursor, lease generation, controls/history, later steps). Any progress of the job after the first verification changes it, so a later `run` re-verifies the earlier steps under new ids. `inspect` resolves the latest one per check, so there is **no false acceptance and no wrong marker**; the exposed defect is duplicate evidence that contradicts the documented "idempotent" claim in `OPERATOR_INTEGRATION.md` and `docs/PANTHEON_RUNTIME.md` and inflates `verifier status`. The pytest suites never count verdict rows after a resumed run, so they did not see it. Either key the receipt on the step's own attempt/output evidence or narrow the documented claim. I made no repair; the test stays failing with no skip/xfail.

## Zero model calls vs measured inference
`costs.model_calls = 0` and `spend = 0` are **declared** from pinned pure deterministic tools (the executor reports `executor_reported_model_calls: null`, token fields null). Nothing in this review called a model, endpoint or network. Active wall time and attempts (6) are executor measurements.

## Remaining limits
- Tools-only target records no trace pages (the runner printed that notice; `--trace on` had no effect); evidence is `report.json` plus the labelled assertion messages. The runner reports no source line for these failures, so the test uses labelled `same()` checks.
- Source tree only. Installed-wheel behavior, Windows long paths/AV effects and OS/stdlib drift are not covered; interpreter + operator hash pins were checked by the retained pytest suites only.
- `site.audit/preview` flow was covered only through the retained `work-orders.e2e.ts` (audited first: fixed site tools, local files, no git/network).
- Real disk headroom was sufficient; no environmental block occurred.
- Seven disposable `pantheon-e2e-*` Stores remain under `%TEMP%` (from failing/probe runs; the passing tests remove theirs). I could not bulk-delete them under the tool's removal guard; they are safe to delete.
- Deleted by me: my own probe output directory `e2e-core-final-probe1` and a stray `probe1.err` at the repo root. An accidental interactive `python` launch in one probe command did nothing.
- Selection bridge/trials, `selection_pipeline` hook and the CLI register/dispatch tuple are not reviewed; no catalog or private-data authority was exercised. Catalog hashes you listed were not re-derived here.
