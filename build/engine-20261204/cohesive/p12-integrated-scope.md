# P12 proposed integrated regression / clean staging inventory

**Read-only inventory; no implementation, collection, tests or probes run.** Target proved first: `C:/hive-work/cmp`, `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`. Accepted dirty overlay preserved. Only this report and its JSON companion are owned.

This is a **proposed scope, not the final freeze**. Parent's live Qwen source job remains running. Await restrictive maintenance/supervisor integration, then root freezes the final overlay and runs the broad scope **once**. Observed source identities: SW `fabce357`, AR `643ee816`, AL `374730b4`; MT `7576d1eb`, SV `86c4ec68`; new decoder `c1b8cc5c` and upstream learning `db9649e4`. Full hashes and static test inventory are in JSON. If those change during integration, refresh the final manifest; this inventory does not authorize execution.

## Exact broad scope and admitted runner

JSON `groups` / `test_inventory[].path` is the exact **92-file** public integrated scope: foundations/resources/gates (25), source/binding/model (25), learning/maintenance (13), workflows/task/harness/tool surfaces (29). It covers current decoder and upstream learning, maintenance scope, canonical task surfaces, adapter binding and shared artifact consumers?not just the prior 23-file route check. There are 227 Python test files repository-wide and 1,289 static test function definitions within the proposed scope before deselection and parameter expansion. **Neither number is a pytest collection result; passed now = 0.** TS e2e, private evaluator/oracle and unrelated legacy native suites are outside this scope.

Six exact deselections in JSON remove pinned-environment identity, installed Blender registry pins, old external C3 receipt, two native speech tests and the optional P07 build sample. Their fixture-based neighboring tests remain included. Before running, verify the final restrictive patch is applied: `test_maintenance_scope.py` currently skips all cases on an unpatched tree; those skips cannot qualify it.

Use the supported module entrypoint `adapter_runtime.py:1024` `scratch_run`: canonical disk admission, redirected TEMP/TMP/TMPDIR, offline/CUDA-disabled child environment, kill-on-close Job Object, release only after descendants exit; uncertain exit retains its hold. The older `p09-operational-run-tests.py` admits 256 MiB but has no equivalent child confinement and a fixed 1,500-second timeout.

**Future command, only after parent integrates/settles and independently admits the run.** Confirm configured `resource_leases.canonical_root()` is `C:/hive-work/demo/c5d` by reading its config. The reporting reservation is not test admission. Keep scratch, JUnit and release receipts; no automatic whole-suite retry or xdist.

```powershell
Set-Location 'C:/hive-work/cmp'
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONPATH='C:/hive-work/cmp/src'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
$env:HIVE_RESOURCE_FIXTURE=''
$env:HIVE_LIVE_MODEL='0'
$env:HIVE_LIVE_NET='0'
$env:HIVE_REAL_DOCKER='0'
$Py311='C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe'
$Scope=Get-Content 'build/engine-20261204/cohesive/p12-integrated-scope.json' -Raw | ConvertFrom-Json
$Run='C:/hive-work/p12-checks/integrated-'+(Get-Date -Format 'yyyyMMddTHHmmssffff')
if (Test-Path -LiteralPath $Run) { throw 'Refuse reused scratch/basetemp' }
$Tests=@($Scope.test_inventory | ForEach-Object { $_.path })
$Excluded=@($Scope.deselect | ForEach-Object { '--deselect='+$_ })
& $Py311 -B -X utf8 -m hive.adapter_runtime scratch-run --op ('p12-integrated-'+(Split-Path $Run -Leaf)) --path $Run --mib 512 -- $Py311 -B -X utf8 -m pytest @Tests @Excluded -q -p no:cacheprovider --basetemp ($Run+'/pytest') --junitxml ($Run+'/junit.xml') --durations=20
if ($LASTEXITCODE -ne 0) { throw 'Integrated regression failed; retain scratch and receipts' }
```

## Disk planning from receipts

| Retained receipt | Executed cases then | Observed scratch growth |
|---|---:|---:|
| `p09-integrated-affected-214.json` | 214; 0 failures/errors | 10,509,674 B (10.02 MiB) |
| `p09-base-route-regression-corrections.json`, later run | 54; 0 failures/errors | 2,091,801 B (2.00 MiB) |
| Same report, earlier failed run retained | not a clean verdict | 2,096,176 B |

Those imply roughly 39?49 kB/case on their own scopes. Parameter expansion and repository-copy fixtures make a direct static-function extrapolation uncertain. Plan **64?256 MiB incremental temp**, request **512 MiB temp + 16 MiB canonical reservation-record allowance**, with the existing **512 MiB volume reserve floor** separate. Actual canonical growth is null/unknown in receipts, not zero. No temp or staging writes were performed. A fresh staging venv/install needs a separate measured admission; no installed footprint or model/cache reclamation is claimed.

## Historical qualification stays historical

The earlier base-route receipt is **519 passed / 2 skipped / 4 failed, 525 cases in 23 files**. Its three stale-runtime-pin failures and campaign fake issue were subsequently corrected: `p09-base-route-regression-corrections.json` records **54 targeted cases, zero failures/errors, 17.733 s**. That is retained evidence, not a broad result on today's bytes.

The three historical tests are:
- `test_requirements_are_frozen_declarations_and_pin_the_four_frozen_sources`
- `test_preflight_passes_when_every_pin_gate_approval_and_hold_is_in_order`
- `test_an_uncertain_disk_hold_of_another_job_does_not_block_but_is_reported`

Current code already makes the smallest honest repair: the first hashes retained `p09-run003-frozen-source` bytes; `pf_env` redirects wrapper `W.CMP` to that snapshot. **Keep original requirements, frozen pins, run003 verdict and receipts unchanged. No re-pin or retirement is needed.** Local tamper-test monkeypatches test refusals; they do not revise qualification. Current functionality is separately exercised by current source workflow/model-service/reply-format/recovery, binding, selection and lifecycle tests. A future real qualification of new bytes needs its own frozen candidate/requirements, never a rewritten run003 history.

The campaign fake now marks `_source_dispatch_started=True` and consumes the ticket; assertions retain UNKNOWN physical occupancy/full reserved charge and zero settled calls. Do not label those four earlier failures current known failures without executing the integrated suite.

## Actual shared-reader result

The diagnosis is superseded by the actual `p12-artifact-reader-integration.json` and `p12-reader-opengame-independent-review.md`: `ReadOnlyStore.read_artifact = Store.read_artifact` is present. It removes **477 source bytes**, zero installed bytes; 268 static attribute calls in 43 files are reachability inventory, not observed traffic. Real entry paths include readonly outcome grounding/ranker and ordinary/evaluation Model binding via checkpoint/selection/lineage. Current proposed tests cover those consumers.

Retained edge checks: 28 passed / 2 Windows symlink privilege skips, affected pytest 33 passed. Count correction: **20 evidence entries, 18 ok and 2 protected logs unopened; 16 artifact occurrences = 14 unique artifacts independently read**. Do not call that 20 unique verified artifacts. Nothing was rerun here; no new latency, memory, installed footprint or native inference claim.

## Clean staging is separate from source tests

`pyproject.toml`: Python >=3.11; runtime dependencies **[]**; setuptools>=68 build backend; test extra pytest>=8 and jsonschema>=4.26,<5. Actual CLI startup unconditionally imports **PyYAML** through `context_policy.py:20` (`roles.py:11` also uses it). Smallest dependency repair: declare PyYAML as runtime-required. No edit made here.

Other actual source imports are capability-specific: torch/transformers/peft/safetensors in native adapter runtime; bpy/mathutils inside Blender; PIL for MOM sprite/capture, with sprite requiring Pillow 12.3.0. Native PEFT uses a fixed external Python environment and pinned Qwen snapshot. LM Studio lifecycle requires Node and optional SDK exactly 2.1.0. MOM capture depends on the frozen external provider, Node, FFmpeg/FFprobe, Playwright and browser; engine tools name Blender and canonical engine locks. None is supplied by the empty project dependency list. The JSON records import locations and external boundaries.

Source regression additionally requires pytest/jsonschema/PyYAML, Git, Node for offline injected JS clients, and repository configs/scripts/docs/public historical fixtures. Passing it cannot prove a wheel-only runtime install. Setuptools package discovery alone does not stage repository config: CLI parser always reads `configs/capability_types.json`. Retain the explicit source/config layout below, or separately repair packaging of those resources.

**Future runnable staged smoke** (not run): source/config copy only, fresh CPython311 venv without system site packages, PyYAML installed explicitly, isolated `-I` import from stage, shared-reader identity, explicitly closed readonly canonical Store, current CLI `selection status`. No canonical data copied, daemon, model, donor service, or inference. Run after parent's live-job boundary and staging admission. Retain resolved dependency versions/hashes; the unpinned install below is not a reproducible lock or whole-product qualification.

```powershell
# Later, ONLY under an independently admitted staging output path.
# Preparation copies source/config bytes, never canonical data; this block is not run by this inventory.
$Py311='C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe'
$Stage='C:/hive-work/p12-stage-'+(Get-Date -Format 'yyyyMMddTHHmmssffff')
if (Test-Path -LiteralPath $Stage) { throw 'Refuse reused stage' }
$env:PYTHONDONTWRITEBYTECODE='1'
New-Item -ItemType Directory -Path ($Stage+'/src'),($Stage+'/configs') | Out-Null
Copy-Item -LiteralPath 'C:/hive-work/cmp/src/hive' -Destination ($Stage+'/src') -Recurse -Exclude '__pycache__','*.pyc'
Copy-Item -LiteralPath 'C:/hive-work/cmp/configs/capability_types.json' -Destination ($Stage+'/configs')
& $Py311 -B -X utf8 -m venv ($Stage+'/venv')
if ($LASTEXITCODE -ne 0) { throw 'venv failed' }
$StagePy=$Stage+'/venv/Scripts/python.exe'
& $StagePy -B -X utf8 -m pip --disable-pip-version-check --no-cache-dir install --no-compile PyYAML
if ($LASTEXITCODE -ne 0) { throw 'PyYAML install failed' }
Set-Location $Stage
$env:PYTHONPATH=$Stage+'/src'
$Smoke="import pathlib,sys; sys.path.insert(0,sys.argv[1]); from hive import cli,executable_skills as E,storage; assert pathlib.Path(cli.__file__).resolve().is_relative_to(pathlib.Path(sys.argv[1]).resolve()); assert E.ReadOnlyStore.read_artifact is storage.Store.read_artifact; s=E.ReadOnlyStore('C:/hive-work/demo/c5d'); exec('try:\n assert s.db.execute(\'PRAGMA query_only\').fetchone()[0] == 1\n print(\'staged shared reader/query_only: OK\')\nfinally:\n s.close()'); raise SystemExit(cli.main(['--store','C:/hive-work/demo/c5d','selection','status']))"
& $StagePy -B -X utf8 -I -c $Smoke ($Stage+'/src')
if ($LASTEXITCODE -ne 0) { throw 'staged smoke failed' }
```

## Automatic-run exclusions and limits

- Native speech tests auto-enable when calibration WAVs exist; they invoke the Windows recognizer without a live opt-in. Deselected.
- External identity/Blender/C3/P07 sample checks are non-hermetic; deselected. For C3 portability, the smallest future repair is to retain identical public fixture bytes/hash under test fixtures and update only the path, preserving its historical verdict.
- MOM sprite/capture tests are outside this scope: donor files are mandatory, sprite writes a tempfile under its provider and launches a worker.
- Do not replace the explicit list with `pytest tests`: legacy Docker availability checks can execute during collection; real Docker tests may auto-enable; private generator/evaluator suites remain excluded.
- `test_p_model.py`'s live Qwen smoke is outside scope and sends a real request when opted in. Clear inherited live flags.
- Included adapter lifecycle/process tests launch harmless children, loopback fake servers and host sampling. They are **not read-only**; run only later inside the admitted runner. Offline Node tests inject fake clients; they do not require a running LM Studio service.

Only required owner/disk readback is permitted now, through explicitly closed ReadOnlyStore and `storage._start_token` immediately before the two exclusive report writes. No brain, model, nested worker, cleanup, held evaluator/reserved TV or P08 private oracle contents were read. Initial Git/file-name inventory incidentally listed private directory names; no private contents or subsequent traversal. Router: tester .95 / Sonnet .874, complexity .402; actual reused Codex gpt-6.1-sol high, $0 extra, native usage unknown.
