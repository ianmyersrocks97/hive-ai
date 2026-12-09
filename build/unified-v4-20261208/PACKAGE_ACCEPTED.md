# Package acceptance — ACCEPTED (bounded engineering scope) — 8 December 2026

`PACKAGE_FINAL.md` stays as the historical HOLD record. This file supersedes its stale wheel with a fresh build from the corrected, frozen source.

**Verdict: the new wheel installs offline into a fresh external venv and its installed CLI/modules pass the acceptance below.** This is engineering-package acceptance on public synthetic fixtures. It is **not** capability qualification (all `UNKNOWN`), natural-learning acceptance, production activation, multi-process qualification, or publication.

## Target and pins (dirty tree; no clean-Git claim)

- Workspace `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87` (read-only `rev-parse`; the large dirty tree is preserved, no Git mutation, no `git status`).
- Frozen pins asserted by the build script before any build and again from the installed bytes:

| File | SHA-256 |
|---|---|
| `pantheon_selection_bridge.py` | `18fa1c7182851b417cad5c225b8d25b5ae08c0871dba5ef362544e4fb5a0c258` |
| `selection_pipeline.py` | `db33926faeb7661a27ae2a33c95c0be52d2753db8140f5617636302e9bb8e802` |
| `pantheon_verification.py` | `cd65f589e6d15401f42e888f8780eac4f0e82066a875b2cd680caff0171178fd` |
| `work_orders.py` | `47725be7d83b7a8b789eae3fa1b7436610a8bb46e64b3f559a8da0d19bbd325c` |
| `pantheon_coverage.py` (released freeze) | `5deb99d44e1c8ac38d30b420ab71a6bb6895f3f32e4a1857eafea9ade6b2d0a5` |
| `pantheon_cli.py` (released freeze) | `9152af16f738b986647c5e47c49574e99f4ec3133fa34c57203d8f4ba4bf579c` |
| `pantheon_catalog.py` / `pantheon_trials.py` | `ecb814fa…e5fe` / `76e44600…8d0c` (unchanged) |
| `setup.py` / `pyproject.toml` / `tools/build_portable_wheel.py` | `0d72acf6…399d` / `82255c54…1da41` / `ddb35705…27f9` |

Full source/config manifest (214 entries: all of `src/hive`, `configs`, `setup.py`, `pyproject.toml`, `tools/build_portable_wheel.py`) was identical before the build, after install, and again after all CLI processes (`source-before.json` = `source-after.json`).

## The wheel

- Directory: `C:/hive-work/cmp/build/unified-v4-20261208/final-package-20261208-045717-accepted/`
- Wheel: `.../final-package-20261208-045717-accepted/wheel/hive_local-0.4.0.dev1-py3-none-any.whl`
- **SHA-256 `5843ccacb403cc08d48de750ab9b87b34c8910f654c712b2188d92069da28cad`** (version `0.4.0.dev1`). Differs from the stale historical wheel `368770375d9d628dad67c0fc50cd20a6f9dbeacaffd3568f45fecf3eeb3b5d69`, which, with its venv, was verified present and unchanged before and after.
- Build tree `fresh-build-lib` and wheel directory asserted nonexistent and physically under the owned directory before setuptools ran. Old build trees and wheels retained.
- Checks on the wheel: 184 ZIP entries equal the 184 RECORD rows, every hash and length verified; 180 packaged Python/ps1/config files byte-equal the frozen source; the wheel's `hive/*.py` set equals the source set exactly (no extra, none missing, includes `pantheon_coverage.py`); 23 shipped resource files (themes, examples, operator/trial examples, six fixtures) byte-equal; six top-level data configs byte-equal.
- Generated, Git-ignored `src/hive_local.egg-info/SOURCES.txt` is the only file setuptools changed: before `37229646e189314cb90dbedd7e00dbc859e1fef5ff2d8653d5f939f9febb1040`, after `ddabab2e8e0e298da437f6f96c61a819fc70a2a47746fc36ac6cb33dcac753c6`. It now lists the new modules. No unrelated source was changed.

## Fresh installation

- Venv `C:/Users/ianmy/AppData/Local/Temp/hive-final-v4-20261208-0u3tp5tl/venv` (`--system-site-packages`, reusing installed PyYAML **6.0.3**), created outside the checkout.
- Installed with `pip install --no-deps --no-index <wheel>` (`PIP_NO_INDEX=1`, no pip config); not editable (no `egg-link`/`__editable__`/editable `direct_url`); `PYTHONPATH` cleared.
- Imports asserted inside this venv: `hive` and `hive.pantheon_coverage` load from `<venv>/Lib/site-packages/hive/`; no `sys.path` entry points into the checkout. Installed pantheon bytes equal the four pins and the coverage freeze.
- Note: this machine's system Python has an unrelated `D:\Repos\hive-ai\src` path (from a `.pth`) after site-packages; it is outside the checkout, and the venv copy wins the import order (asserted by the imported `__file__`).

## Exact commands

```powershell
$P = 'C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe'
$env:HIVE_RESOURCE_FIXTURE='1'; $env:HIVE_RUNTIME_PROFILE='development'; $env:PYTHONDONTWRITEBYTECODE='1'; $env:PYTHONIOENCODING='utf-8'; Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
Set-Location C:/hive-work/cmp
& $P -B build/unified-v4-20261208/final-package-20261208-045717-accepted/build_and_install.py --coverage-sha256 5deb99d44e1c8ac38d30b420ab71a6bb6895f3f32e4a1857eafea9ade6b2d0a5
# (runs: setup.py build_py --build-lib <fresh-build-lib>; tools/build_portable_wheel.py --build-lib ... --wheel-dir <wheel>;
#  python -m venv --system-site-packages <venv>; <venv>/python -m pip install --no-deps --no-index <wheel>)
Set-Location C:/Users/ianmy/AppData/Local/Temp/hive-final-v4-20261208-0u3tp5tl
$env:HIVE_COVERAGE_INVENTORY='C:/hive-work/cmp/build/unified-v4-20261208/public-evidence/implementation/cohesive-20261206/capability-inventory.json'
& 'C:/Users/ianmy/AppData/Local/Temp/hive-final-v4-20261208-0u3tp5tl/venv/Scripts/python.exe' -B C:/hive-work/cmp/build/unified-v4-20261208/final-package-20261208-045717-accepted/installed_acceptance.py
```

Scripts: `build_and_install.py` `cf06ad1e0ef62fe067e2f61234db65c5d8a0f6501d9c0b9be2e64352af03608e`, `installed_acceptance.py` `d0dcbeb2b8d641bcbd0b8765c05e9002fddb22c54795a58d1c5b4fc4fb4ee0ec`. Every installed process ran from `installed-acceptance/hostile-cwd` (outside the checkout, containing deliberately invalid unrelated `configs` files). Complete argument vectors, cwd, exit codes: `commands.json` (`098d36984725a0990615f3ffbb728af24778cdf80383ae9c66e20f9e6a87a74e`); full stdout/stderr per process: `acceptance-commands/001..046.json`; passed blocks `acceptance-progress.json`; result `acceptance-result.json` (`d1d7f8bc2f2f32150f0bb68db556b9ebbb6533270374de79c48ff8e9339875b8`); build facts `build-result.json`.

## Acceptance evidence (attempt 3, passed): 46 real installed subprocesses, zero mocks, no network/service/model

Environment: `HIVE_RESOURCE_FIXTURE=1`, `HIVE_RUNTIME_PROFILE=development`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONIOENCODING=utf-8`, no `PYTHONPATH`. All Stores are synthetic disposable Stores under the venv's temp parent; the canonical Store `C:/hive-work/demo/c5d`, private evaluator/holdout, MOM, OBS and agent memory were never touched. Expected values come only from packaged hand-written fixtures, never producer or checker output.

1. **Packaged query-only surface** from the hostile cwd: registry 21 positions / 14 places / 9 domains; interface seven controls; guide twelve acts and seven controls; three active verifiers list and describe; six `pantheon.*` operators supported. No Store directory was created.
2. **Catalog**: 338 candidates, 1 conflict, evidence hints 120/218; all `not_observed` and ineligible; verified-license query returns 0.
3. **Six pure operators** (arith, pyast, lexrank, fields, contradict, docparse) in one job `wo-180684ea9b4a001c`: submit and duplicate submit; held halt + STOP; refused run while held; explicit resume + clear STOP; three-step checkpoint (outputs preserved); completion; canonical inspect. Final: `VERIFIED`, markers `OBS`+`VER`, six accepted S05 checks, six S08 receipts gating the effects, result manifest recorded, qualification `UNKNOWN`, declared zero model calls/spend, null token measurements.
4. **Checkpoint idempotence**: exactly **6** `pantheon/verdict/` rows, **6** `pantheon/policy/` rows and **6** `pantheon.verification.issued` events (not 3+6), unchanged after two completed replays.
5. **Read-only Store**: status/list/inspect/verifier-status/guide-by-job left every file's bytes, size and mtime unchanged and created no SQLite `-wal`/`-shm`/journal sidecar.
6. **Completed replay**: two further `run`s attempted nothing, same result manifest, no new usage rows, verdicts, receipts or output changes.
7. **Wrong reference**: a deliberately wrong hand reference produced a durable `REF` (job `wo-fc4766fc215aa7b4`, markers `OBS`,`REF`) with both acceptance fields false.
8. **Trials under the repaired history authentication** (comparison `6ccfacd350567bc1c230b8e538cd871ea9b0e8c99d33494cdba4ef7fae657713`): init, integrated validate, standalone freeze, integrated run, read-only standalone inspect (Store unchanged), fixture activate, later disjoint standalone reuse (deterministic recipe replay, no model), freeze/run/reuse/activate replay with no new usage/verdict/policy rows, rollback, final inspect. Baseline exact-reference acceptance 1/2, challenger 2/2 on the two constructed public cases. Installed source manifest says `layout: installed_byte_snapshot`, `git_commit: null`, `dirty: null`; reasons `source_not_cleanly_pinned`, `controlled_fixture_only`, `independent_learning_receipt_chain_missing`; qualification `UNKNOWN`; natural learning acceptance `false`.
9. **Coverage smoke (new)**: `hive pantheon coverage` and `python -m hive.pantheon_coverage` return identical JSON: 37 HIVE rows (26 capabilities + 11 systems) all `UNKNOWN`, authority `NONE`; the six operators mapped; fixtures `executed: false`; 338 candidates, 1 conflict, 0 eligible, installation observed `null`; inventory/links `not_supplied`. With the actual public inventory (`.../public-evidence/implementation/cohesive-20261206/capability-inventory.json`, SHA-256 `3924cfff1f078aa4dac00575f54b21cce9ccfc89338d72f7e3dba28ce992c56b`): `supplied_historical_public`, 48 capabilities / 15 principles / 12 objectives / 3 extensions, digest equals the file bytes, inventory file bytes/mtime unchanged, 37 rows still all `UNKNOWN`; no Store created and the hostile cwd bytes unchanged.

## Preserved failed attempts (harness only, not product defects; none weakened a product assertion)

- Attempt 1 `acceptance-attempt1-harness-sys-path-assert.log`: my new `sys.path` assertion flagged the script's own owned directory (`sys.path[0]`) as inside the checkout; failed before any Store or CLI process. Fixed by exempting exactly that directory and asserting it holds no other importable module.
- Attempt 2 `attempt2-harness-event-key-assert/` (with its complete command logs, progress and failure traceback, and Store `installed-acceptance-attempt2-failed` beside the venv): through 18+ real processes the six-operator job passed including the 6 verdict and 6 policy-row checks; my event count queried S05 issue events by job id, but they are owner events keyed by the verdict key (`pantheon/verdict/…`). Observed in that Store: exactly 6 `pantheon.verification.issued` and 6 `pantheon.policy.issued` events, which the corrected query reproduced in attempt 3.
- The historical HOLD artifacts (`PACKAGE_FINAL.md`, `final-package-20261208-1325/`, its wheel and venv) are untouched. Nothing was bulk-cleaned.

## Runbook

`docs/PANTHEON_RUNTIME.md` (now `c91afd758b9cfc239b222a4f2a77eff655e2a18b673a403660ec143a936b4df5`) was corrected only in documentation: acceptance keys (`required_outputs` and `checks`), two-scope acceptance (mechanical `required_outputs` presence vs S05 accepted verdicts), tool drift (reported `fingerprint_current: false` vs executor `BLOCKED` refusal at dispatch, verified from source and `test_pantheon_operator_runtime.py`), job-record claim replaced by additive binding metadata, scope/limits, and a new section with the validated install, trials and coverage commands. No source, config, test or `setup.py` was edited.

## Limits (carry forward)

- Scope: `RCP01`/`RCP02` label on `RULES` topology with `site.audit`/`site.preview` and the six deterministic operators. No model recipes, RCP03+, R2/R3, hive.goal/M2, or natural-learning claims. Qualification stays `UNKNOWN` everywhere; the trial comparison, coverage report and fixtures are public synthetic engineering evidence only.
- Retained-selection review leaves three P3 limitations (spurious error after a just-admitted report closed by a concurrent decision; negative active-seconds delta if two processes shared one Store; completed/unfinished status authenticated via owner-journal trust). Multi-process concurrency and trust-boundary behaviour are not qualified; one process per Store.
- Coverage uses explicit historical inputs only (inventory dated 2026-12-06; links and registry snapshots `UNVERIFIED`); no live registry query, installation, license or runtime verification.
- The installed package reports no Git identity (`git_commit: null`, `dirty: null`); the source remains a dirty working tree and no clean-source claim is made. Acceptance is not release, publication or deployment.
- No test-count sum is claimed: this evidence is process-level installed acceptance; source test suites (including the 21-test selection recheck and the 90-test coverage run) are reported separately by their owners and were not repeated or added together here.
