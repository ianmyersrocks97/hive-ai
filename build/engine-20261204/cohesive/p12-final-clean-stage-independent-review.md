# P12 final clean source-layout stage: independent review (read-only)

**Verdict: CONFIRMED, PASS_SCOPED_FINAL_CORE_SOURCE_LAYOUT.**

This verdict covers exactly 127 core payload files at the current final bytes, installed into a fresh, isolated, offline, hash-pinned PyYAML-only venv. One real staged CLI call (`selection status`) ran with every hive module imported from the snapshot, plus a read-only canonical reader that was explicitly closed.

**Not** a hive wheel install, a full P12 runtime, a supervisor run, or the integrated suite (I did not inspect it).

No defect found. There are scope notes for any later wheel or runtime claim (S1–S3).

Target was proved first: `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f…`. Root hold `dk-bb2e4055a3ec` was RESERVED (pid 21792, token `134410452943140077`) and equal to the live start token, checked through a closed ReadOnlyStore immediately before writing these files.

Actions: file reads, hashing, a static `ast` scan of the staged source (no import), canonical reads through ReadOnlyStore, and liveness checks on two pids. No reruns, probes, models, network, or source, config or canonical writes. Evidence classes:
- **V** = independently recomputed now;
- **R** = read from retained evidence.

## Identities (V)

| item | sha256 / value |
|---|---|
| root receipt `p12-clean-stage-final-20261206T142158.json` | 5c87b0eabb3e477f00ff24067e09e0a009108b5121a7b060f1d4f8f579dc52eb |
| runner `p12-final-stage-runner-20261206T142158.py` | 4d3a7157f1ee93fbe8dfd75ae4d7c720cd2c6d72cb3451fa3bdd0079745f7023 (= receipt `runner_sha256`) |
| stage `result.json` | 5aee87e6f5e8088e1088fae6054a6e2ada1b5c9700ed69e3ff5d0592b6462950 (= receipt `result_sha256`; receipt.result deep-equals the file) |
| current MT / SV / SW (repo = manifest = snapshot) | 820196718004… / 44fac47fdd6a… / fabce357daef… |
| m2 / source_model_service / AR / AL in manifest | 31198845… / bc86d8f3… / 643ee816… / 374730b4… |
| PyYAML wheel | 9f3bfb4965eb874431221a3ff3fdcddc7e74e3b07799e0e84ca4a0f867d449bf (= lock hash) |
| bundled installer `pip-24.0-py3-none-any.whl` | ba0d021a166865d2265246961bec0152ff124de910c5cc39f1156ce3fa7c69dc |
| smoke.py | 1cc61abb3434266c3364c1006dab09056048ab0e3050f69adb1a8c44eebc503b (= `prior_smoke_sha256`; byte-identical to the preliminary helper) |
| lock | 0e6145d9…: the single line `PyYAML==6.0.3 --hash=sha256:9f3bfb49…` |
| superseded earlier receipt `…142109.json` | 481fc81b2d9d6a7ccd683e1e3e88f1c7509e0ed253784ef213e28ab2ebe76add (present and preserved; not reread) |

## Reconciliation

- **File set (V):**
  - The manifest has 127 entries: 125 under `src/hive` (every non-bytecode file, outside `__pycache__`) plus `configs/capability_types.json` and `pyproject.toml`.
  - The snapshot file set equals the manifest exactly (no extras, none missing). The **current repo file set equals the manifest** (nothing added or removed since the stage).
  - **Zero hash drift**, repo and snapshot, on all 127. The non-py payload is `console.html` (f93c9ae3…), `windows_speech.ps1` (122d0a8b…), `capability_types.json` and `pyproject.toml`, which closes the omission in the superseded 125-file stage.
- **Bytecode (V):** zero `*.pyc` files and zero `__pycache__` directories anywhere in the stage, venv included.
- **Bytes (V):**
  - stage total now = 6,449,321, equal to the DA `observed_growth`;
  - reported `logical_stage_bytes` = 6,431,692, measured before `result.json` was written; the difference of 17,629 B is `result.json`, so nothing was written afterwards;
  - payload bytes 3,106,779.
- **Environment isolation:**
  - `pyvenv.cfg` has `include-system-site-packages = false`, created `--without-pip`. Site-packages holds only `yaml`, `_yaml` and `pyyaml-6.0.3.dist-info` (V).
  - Install log (R): `--no-index`, finds links only in the stage `wheels`, installs exactly `PyYAML-6.0.3`, and the runner adds `--no-deps --no-compile --require-hashes --isolated` (V).
  - The installer ran from the bundled wheel on `sys.path` only for that one process. pip is not importable in the venv (the smoke asserts `find_spec('pip') is None`).
  - `PYTHONPATH` and `PYTHONHOME` were removed; `PIP_NO_INDEX=1`.
- **Smoke evidence (R plus the helper read):**
  - The helper asserts: isolated mode; no bytecode; a venv prefix; no system site-packages on `sys.path`; no `hive-work/cmp` path; `cli.__file__` under `snapshot/src`; **every imported `hive.*` module under `snapshot/src`**; shared-reader identity (`ReadOnlyStore.read_artifact is Store.read_artifact`); PyYAML coming from the venv; no torch or pip; ReadOnlyStore `query_only=1`, then closed.
  - `cli.main(['--store','C:/hive-work/demo/c5d','selection','status'])` exited 0. `selection_pipeline.status` uses `open_readonly` ("never creates directories, WAL or tables"). Output: 7 comparisons and `active: null`, consistent with the earlier read-only `SP.active None`.
  - Final JSON: `stage_distributions [["PyYAML","6.0.3"]]`, `torch_imported false`, `PYTHONPATH null`.
  - The printed `PASS_PRELIMINARY_SOURCE_LAYOUT_STAGE` is the historical label of the byte-identical helper. The receipt carries the final status and states this explicitly. That is correct, not relabelling.
- **Children exit and canonical release (V):**
  - Stage reservation `dk-8d1da8f4c317` (op `p12-final-stage-20261206T142158`) is **RELEASED/ok**, and its owner pid 26508 is no longer alive with that token.
  - The scratch child pid 40112 (token `134410693180715596`) is not alive. It was created suspended and assigned to a job before resume.
  - `children.jsonl` records only the `assigned` event, because `scratch_run`'s ChildJob writes no exit row. Exit is evidenced by the DA outcome: `scratch_run` releases `ok` only when rc == 0 and the job exit is confirmed. The receipt shows `exit_code 0`, and all three runs exited 0.
  - The only canonical write was that disk record.
- **Source or config drift:** none (V). Hidden staged dependency: none on the exercised path. The smoke import guard covers every loaded hive module, and the static scan finds no `hive-work/cmp` path string in any staged `.py` file.

## Scope notes (do not let these be over-claimed later)

- **S1. What is staged is the core layout, not the full runtime tree.** Only `configs/capability_types.json` is staged. Not staged: other configs (dispatch, local profile, resource, context policy, approvals), `scripts/` (for example `resource_profile.py`, which the OBS wrapper uses) and tests. Only `selection status` was exercised. Any claim about supervisor, model, OBS or console runtime from this stage would be false.
- **S2. Third-party imports (static scan, V).**
  - Top-level runtime: PyYAML only (`context_policy`, `roles`), which is pinned.
  - Lazy imports: torch, peft, transformers and safetensors in `adapter_runtime` (the worker side runs in its own soup venv by design), and PIL in the two MOM tools modules.
  - Top-level `bpy`/`mathutils` in `blender_scene.py`, a Blender-hosted script that fails to import outside Blender and was not loaded by the smoke.
  - None of these appear as optional extras in `pyproject.toml`. Disclose them for any packaging claim.
- **S3. Wheel caveat (static).** `pyproject.toml` uses `[tool.setuptools.packages.find] where=["src"]` with no package-data, no `include-package-data` and no MANIFEST. A wheel built from it would likely omit `console.html` and `windows_speech.ps1`, the same omission class the 125-file stage had. The receipt correctly sets `no_hive_wheel_packaging_claim: true`. If a wheel is ever claimed, add `[tool.setuptools.package-data] hive = ["*.html", "*.ps1"]` and verify the wheel contents.
- **Nit:** six staged sources begin with a UTF-8 BOM (checkpoint_manager, failure_triage, model_registry, storage, adapters/ollama, adapters/__init__). CPython accepts it, and it is unchanged from the repo.

## Not reviewed

The integrated 92-file suite at `C:/hive-work/p12-checks/integrated-20261206T141941` (still running; not inspected, nothing claimed). The OBS run002 or source-job state. The content of the superseded 142109 report beyond its preserved hash.

Usage: native tokens and cache unknown. Actual model: Claude Opus 5.5 (high), authorized subscription, $0 extra. No subagents, polling, reruns, network, models or writes beyond these two files.
