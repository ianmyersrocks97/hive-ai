# P09 terminal-disk: incumbent qualified inside the fresh overlay worktree

Checkout `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`. Root hold `dk-bb2e4055a3ec` (pid 21792, token 134410452943140077) verified RESERVED with a live start token before the build, before each write batch and at the end. `src/hive`, `tests`, `configs`, `scripts` untouched. Frozen checker and acceptance bytes unchanged. Parent `source_workflow.py` is still `0894096e4a614d52add2c1e64b7c4f9d7ba7b8e9b149c213fec421c47ed18f14`. No candidate, no OL/job registration, no canonical job mutation, no model call, no GPU, no nested agents.

**Result: QUALIFIED.** The incumbent run inside the real `SW._prepare` worktree gave T1–T4 FAIL, R1–R3 and U1–U5 PASS, I1 observational, infra false, dependency drift `[]`. Details are in `p09-terminal-overlay-qualification.json`.

## Final hashes (all in `build/engine-20261204/cohesive/`)
| file | sha256 |
|---|---|
| `p09-terminal-disk.contract.json` (final typed contract) | `d3406c1ff6dc1fb86cb0e707381d74aef68ff1da6963410149ee193643e40785` |
| `p09-terminal-source-base.patch` (3,163,877 B, 144 files) | `2f5739d6be16e7c086babbe858331770c2e214d6be770cde550b89c1a4c3c7d2` |
| `p09-terminal-source-manifest.json` | `aaa3fcfc2c0ba1f6a071eb20ae58b27c608484509bc93b08f8393d8fa176132b` |
| `p09-terminal-source-assets/**` (55 untracked files) | per-file sha256 in the manifest and in the contract's assets |
| `p09-terminal-overlay-qualification.json` | `ab2191a4e0f4706e37da15dd5c859f00d62809ea9a4d706150c79a51298c09a4` |
| frozen checker `p09-terminal-disk-check-v1.py` | `be5f22bb8ad989b34cc63499b432275bb3354ae74865d40b7c27405da62f3a4a` |
| frozen `p09-terminal-disk-acceptance-v1.json` | `98a142f8271beff8e74d6fd28fa0b5d0366103d6b59155e76b394407eed29369` |
| snapshot aggregate (sorted `path\0sha\n`, 458 files) | `82ddfbbd21d90bdca4dc8a3fb97d131163078f38da58ab0408478c1caec23a18` |

## How the overlay was built
- **Pinned set.** Every file under `src/`, `configs/`, `scripts/`, `tests/` in the parent working tree, byte-exact, excluding `__pycache__`, `.pytest_cache` and `*.pyc`: 458 files. The manifest labels each file: 259 tracked_identical, 144 tracked_modified, 55 untracked_assets, 0 tracked_deleted. Nothing is included from `.git`, build outputs, or any held or private evaluator, reserved TV or P08 media.
- **Tracked-modified files.** The pristine tree comes from the real `SW._prepare` git-archive extraction, under the system `core.autocrlf=true` that previously broke r1 and r2. The patch is `git diff --no-index --no-prefix --binary` under `core.autocrlf=false` from those archive bytes to the parent bytes. It is applied by the real `_prepare` with `-c core.autocrlf=false`. It is not a generic dirty `git diff`. Actual per-file line endings differ between archive and parent in 129 of the 144 files, and those hunks keep the real bytes.
- **Untracked files.** Immutable copies in `p09-terminal-source-assets/**`, each pinned by sha256 in the contract. The checker asset stays first and points at the frozen checker in place.
- **Attempts.** `terminal-overlay-build-1` failed at `git apply --check` (double `a/a`, `b/b` path prefix). It wrote no owned outputs and is retained. `terminal-overlay-build-2` produced the outputs. `terminal-overlay-qual-1` is the qualification. Nothing was deleted.

## Qualification evidence
- `contract_problems == []`. `allowed_files` is only `src/hive/source_workflow.py`. Harness `t3-claude` / `claude-sonnet-5-5`, `max_repairs` 2, `collect_stats` true, `workdir_root` `D:/hive-jobs`.
- **Real prepare.** `SW._prepare` ran with the completed contract on a short root, `C:/hive-work/p09-checks/terminal-overlay-qual-1/job/work` (path length 56). No manual change followed. All 458 pinned files match the manifest and the live parent byte for byte, including `source_workflow.py` and all 54 frozen dependency modules. The extra-file and missing-file lists are empty. The `.hive-checks/check_terminal_disk.py` asset equals the frozen checker.
- **Packet.** `SW._packet` assembled a source packet of 2,470 estimated tokens against the 4,096 runtime input cap (limits `4096/2048`), with no model call. Its two regions are `source_workflow.py` lines 733–782 (`_run_claimed`) and 869–873 (the exhaustion raise).
- **Checker in the worktree.** It ran with the contract argv plus `--acceptance` and exited 1. Target 0/4, retention 3/3, unknown 5/5. Every target failure is an UNCERTAIN hold. `infra` is false. Binding is `{checker_sha256_matches: true, dependency_drift: []}`. The work tree is unchanged by the run and so is the parent.
- **Resources.** C: 22.8 GB free, D: 6.3 GB free. CPU was 42–80% with the OpenGame build running, so the checker ran at below-normal priority.

## Admission
Own holds, all read back: build-1 `dk-e643ab160146` RELEASED/error (failed attempt), build-2 `dk-82349837c0c8` RELEASED/ok, qual-1 `dk-90e260f0558c` RELEASED/ok. Each was reserved before any scratch creation and released after its output was produced. The root hold covered only the listed cohesive outputs.

## Runnable registration data (root registers via ordinary OL/supervisor; not submitted here)
- Contract: `C:\hive-work\cmp\build\engine-20261204\cohesive\p09-terminal-disk.contract.json`, sha256 `d3406c1f…0785`. Schema `hive-source-contract-v1`, source_group `hive-source-terminal-disk-release`.
- Base: `C:\hive-work\cmp` @ `561aa33f0887cd6b1d135939e04327a4ba83fd87` with `base_patch` (sha256 `2f5739d6…c7d2`) plus 56 assets (the checker plus 55 untracked files).
- Scoring: run the frozen checker (sha256 `be5f22bb…`) with the contract's check argv. Expect incumbent T1–T4 FAIL and a candidate that passes all gated cases. If the checker or a dependency hash moves, requalify.
- Caveats: the overlay snapshot is a point-in-time copy (aggregate above). If the parent `src/hive`, `tests`, `configs` or `scripts` change before dispatch, rebuild or requalify. The qualification ran the checker in a fixture-store worktree and did not dispatch any native author.
- Usage: 0 model calls. Ruflo no-match .3 / Sonnet .830 heuristic, same Sonnet subscription, $0 extra. Bytecode: all runs used `-B` and `PYTHONDONTWRITEBYTECODE=1`. I did not scan for stray `.pyc` elsewhere, so that stays unknown.
