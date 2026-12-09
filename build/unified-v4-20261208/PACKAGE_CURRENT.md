# Package — CURRENT (coverage-fixed) — 8 December 2026

`PACKAGE_ACCEPTED.md` and `PACKAGE_FINAL.md` are unchanged historical records. The wheel in `PACKAGE_ACCEPTED.md` (`5843ccac…8cad`) is **historical**: it predates the coverage detachment fix (F1, `COVERAGE_FINAL_RECHECK.md`). This file records the current wheel.

**Verdict: the rebuilt wheel installs offline into a fresh external venv; its installed CLI/modules pass the 46-process acceptance unchanged plus two added processes for the installed F1 probe.** Engineering-package acceptance on public synthetic fixtures only — not capability qualification (all `UNKNOWN`), natural-learning acceptance, production activation, multi-process qualification or publication.

## Target and pins (dirty tree; no clean-Git claim)

Workspace `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87` (read-only `rev-parse`).

| File | SHA-256 | vs previously accepted |
|---|---|---|
| `pantheon_selection_bridge.py` | `18fa1c7182851b417cad5c225b8d25b5ae08c0871dba5ef362544e4fb5a0c258` | unchanged |
| `selection_pipeline.py` | `db33926faeb7661a27ae2a33c95c0be52d2753db8140f5617636302e9bb8e802` | unchanged |
| `pantheon_verification.py` | `cd65f589e6d15401f42e888f8780eac4f0e82066a875b2cd680caff0171178fd` | unchanged |
| `work_orders.py` | `47725be7d83b7a8b789eae3fa1b7436610a8bb46e64b3f559a8da0d19bbd325c` | unchanged |
| `pantheon_cli.py` | `9152af16f738b986647c5e47c49574e99f4ec3133fa34c57203d8f4ba4bf579c` | unchanged |
| **`pantheon_coverage.py`** | **`7727dee2f0c5de51726fb505729640a1434f40dfd52ca46d66853a33937b890a`** | was `5deb99d4…d0a5`; one line `tools = copy.deepcopy(O.list_tools())` |

214-entry manifest (all of `src/hive`, `configs`, `setup.py`, `pyproject.toml`, `tools/build_portable_wheel.py`): identical to the accepted manifest except `pantheon_coverage.py` (asserted by the script, not assumed); identical before build, after install and after all processes (`source-before.json` = `source-after.json`).

## The wheel

- Directory `C:/hive-work/cmp/build/unified-v4-20261208/final-package-20261208-051816-coverage-fixed/`
- Wheel `…/final-package-20261208-051816-coverage-fixed/wheel/hive_local-0.4.0.dev1-py3-none-any.whl`
- **SHA-256 `57a2eab03f77f337292a2d8d3204285ac997db450f52bf74b8febc745f0aa36c`**, version `0.4.0.dev1`.
- `fresh-build-lib` and `wheel/` asserted nonexistent and under the owned directory before building. Existing `setup.py`/`tools/build_portable_wheel.py` needed no fix.
- Checks: 184 ZIP entries = 184 RECORD rows, every hash and length verified; 180 packaged Python/ps1/config files byte-equal frozen source; wheel `hive/*.py` set equals the source set; 23 resource files + 6 top-level configs byte-equal. **Against the previously accepted wheel: same 184 names; only `hive/pantheon_coverage.py` and `dist-info/RECORD` differ; replacing `tools = O.list_tools()` with the deepcopy form in the old module reproduces the new module bytes exactly.**
- `src/hive_local.egg-info`: no change this build (`egg_info_changes: {}`).
- Previously preserved untouched (hash-asserted before and after): accepted wheel `5843ccac…8cad` and its venv `…-0u3tp5tl` (module hash unchanged; used only for a read-only `-B` negative control), stale wheel `368770375d9d…5d69`, stale venv, all old reports/dirs.

## Fresh installation

Venv `C:/Users/ianmy/AppData/Local/Temp/hive-final-v4-20261208-ix_gs0ci/venv` (`--system-site-packages`, PyYAML **6.0.3**), outside the checkout; `pip install --no-deps --no-index <wheel>`, not editable (no egg-link/`__editable__`/editable `direct_url`), `PYTHONPATH` cleared. `hive` and `hive.pantheon_coverage` load from the venv site-packages; no `sys.path` entry is in the checkout. Installed pantheon bytes equal the four pins and the new coverage hash.

## Commands

```powershell
$P='C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe'
$env:HIVE_RESOURCE_FIXTURE='1'; $env:HIVE_RUNTIME_PROFILE='development'; $env:PYTHONDONTWRITEBYTECODE='1'; $env:PYTHONIOENCODING='utf-8'; $env:PYTHONPATH=$null
Set-Location C:/hive-work/cmp
& $P -B build/unified-v4-20261208/final-package-20261208-051816-coverage-fixed/build_and_install.py --coverage-sha256 7727dee2f0c5de51726fb505729640a1434f40dfd52ca46d66853a33937b890a
Set-Location C:/Users/ianmy/AppData/Local/Temp/hive-final-v4-20261208-ix_gs0ci
$env:HIVE_COVERAGE_INVENTORY='C:/hive-work/cmp/build/unified-v4-20261208/public-evidence/implementation/cohesive-20261206/capability-inventory.json'
& 'C:/Users/ianmy/AppData/Local/Temp/hive-final-v4-20261208-ix_gs0ci/venv/Scripts/python.exe' -B C:/hive-work/cmp/build/unified-v4-20261208/final-package-20261208-051816-coverage-fixed/installed_acceptance.py
```

Scripts (copies of the accepted ones with minimal owned changes; originals not overwritten): `build_and_install.py` `719cbfa239e3b825a65590c1767000fd73dd7417cad40c7c165cd9ca01034243`, `installed_acceptance.py` `cd91b46030e82f79e6ea0f2a02fb907d1f912e3ef17087a8d3e6a02f8455f437`. Changes: directory suffix `-coverage-fixed`; preservation asserts for the accepted wheel/venv; manifest-diff and wheel-vs-accepted assertions; new acceptance checks 7–8 below. Inventory `capability-inventory.json` `3924cfff1f078aa4dac00575f54b21cce9ccfc89338d72f7e3dba28ce992c56b` (read-only, bytes/mtime asserted unchanged).

## Installed acceptance — passed first attempt (no failed attempts this run)

`acceptance-result.json` (`0aa1ae710971869ff2be1c7c303caf293fe308add456f86843acd1477bc165e3`): `passed: true`, **48 real installed subprocesses** (the 46 of the accepted package plus 2 for the F1 probe), 8 check blocks, source before = after, no `PYTHONPATH`; every process ran from `installed-acceptance/hostile-cwd` outside the checkout, all return codes 0. Full argv/cwd/exit codes `commands.json` (`c13614c137f4d33c9d41eea59df91f85b74b523b673ff0f5fac33b321a93db0c`), per-process stdout/stderr `acceptance-commands/001–048.json`.

1–6. Unchanged package path: packaged registry/interface/guide/verifier surface; catalog 338/1/0 eligible; six operators submit/duplicate/halt+STOP/refused run/resume/3-step checkpoint/complete/replay (exactly 6 S05 verdicts, 6 S08 policy rows, 6 issue events; read-only queries leave bytes/sizes/mtimes unchanged, no `-wal`/`-shm`); wrong hand reference → durable `REF`; trials init/validate/freeze/run/read-only inspect/fixture activate/disjoint reuse/rollback (UNKNOWN, `natural_learning_acceptance: false`, `installed_byte_snapshot`); coverage smoke (CLI = module, 37 rows all UNKNOWN/NONE, six operators mapped, fixtures `executed: false`, no Store created, public inventory 3924cfff… digest-equal and file unchanged).
7. **Installed coverage JSON (default and with the public inventory) is semantically equal to the previously accepted wheel's recorded output.**
8. **Installed F1 probe**: identity process (modules from venv, none from checkout) then `DETACH` → `{"registry_unchanged": true, "second_report_unchanged": true}`.

The 46-process count is installed-process evidence only; it is not added to any source pytest total.

## Runbook

`docs/PANTHEON_RUNTIME.md` (now `27a90128ea4e61e20f6aa147bdb6d13fb35869ae45acd15a34c481abe4b0ed7d`): only the "Installed use" opening line changed, to name the current wheel path/hash and mark `PACKAGE_ACCEPTED.md` historical. No other semantics touched.

## Limits (carry forward)

- Qualification stays `UNKNOWN` everywhere; coverage snapshot/links `UNVERIFIED`; inventory is the dated 2026-12-06 historical public file; no live registry, installation, license or runtime verification.
- Scope: `RCP01`/`RCP02` label on `RULES` with `site.audit`/`site.preview` and the six deterministic operators. No natural-learning, model recipes, RCP03+, R2/R3, concurrent-process qualification. Three existing P3 selection limits unchanged (spurious error after a just-admitted report closed by a concurrent decision; negative active-seconds delta if two processes share one Store; completed/unfinished status via owner-journal trust). One process per Store.
- Installed package reports `git_commit: null`, `dirty: null`; source remains a dirty tree; no clean-source, release, publication or deployment claim. `O.list_tools()` stays shallow in frozen core; only coverage's use is fixed.
- No test-count sum is claimed, and no claim of zero coding cost.

## Coordinator handoff check

After the independent release, the coordinator rehashed the current wheel and
all 214 manifest entries, confirmed identical before/after source manifests,
48 expected zero exit codes and `acceptance-result.json`'s passed result, and
confirmed the wheel delta contains only the coverage module and RECORD.

The coordinator then clarified the runbook's PowerShell install block: the
`<wheel>.whl` placeholder is now the explicit current wheel path in `$wheel`,
and the temporary venv directory uses a new GUID. These documentation-only
edits change no package or tested runtime bytes. The current runbook SHA-256 is
`4395fbf20e70af7690214d7db6e6973f59644f99f7690fb72d5a3dcbaeea9f9a`;
the earlier runbook hash above identifies the independent review's snapshot.
