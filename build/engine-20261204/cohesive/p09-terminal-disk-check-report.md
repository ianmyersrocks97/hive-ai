# P09 terminal-source disk-hold checker: frozen before any candidate

Checkout: `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`. Accepted dirty P08/P09 overlay preserved. `src/hive/source_workflow.py` sha256 `0894096e…ed18f14` before and after. 0 source/config edits, no canonical job/hypothesis mutation, no dispatch, no model calls, GPU, downloads or installs. No nested agents.

## Deliverables (all in `build/engine-20261204/cohesive/`)
| file | sha256 |
|---|---|
| `p09-terminal-disk-check-v1.py` (frozen checker) | `be5f22bb8ad989b34cc63499b432275bb3354ae74865d40b7c27405da62f3a4a` |
| `p09-terminal-disk-acceptance-v1.json` | `98a142f8271beff8e74d6fd28fa0b5d0366103d6b59155e76b394407eed29369` |
| `p09-terminal-disk-contract-proposal.json` | `e7ae07704ca0edb19859ed5760989a8b46a54861a872f51f472d89b3cf5b36ad` |
| `p09-terminal-disk-check-report.json` (final incumbent run) | `629f6a838dbdec66239eb25bab2cdd0f1f91defdf1f715b6d197bfd5c1abfad0` |

## Scope (read from callers, `_run_claimed`, `_drive`, `_prepare`)
`_run_claimed` sets `outcome = "unknown"` once the job starts and its `except Exception` leaves it there, so `disk_admission.release` marks the hold UNCERTAIN for every non-typed exception. Two natural failures hit it:
- `RuntimeError("no verified change after N attempts")` raised by `_drive` after every step completed (sj-1d99fba7bbc6).
- A `CalledProcessError` from a completed git subprocess in `_prepare` (`git archive` / `git apply`) (sj-8f1bf11ee1ac).

Kept conservative on purpose: unclassified model/native exceptions, harness adapter exceptions, `NeedsReconciliation`, `Fenced` late writers and `TimeoutExpired`. Those all leave `outcome="unknown"`. The checker rejects blind unknown→error.

## What the checker does
It imports the given workspace's `src`, then drives the real `submit` → `run_job` → `_run_claimed` → `_drive` flow against a real throw-away git repo, real git and check subprocesses, a fixture Store and a loopback stub model (127.0.0.1 only). Verdict = the disk reservation record the flow leaves behind, not a mirrored constant.

| case | group | expected hold | incumbent |
|---|---|---|---|
| T1 model replies without usable edits ×3 | target | RELEASED/error | **FAIL** (UNCERTAIN/unknown) |
| T2 edit rejected → failed check → no-change | target | RELEASED/error | **FAIL** |
| T3 completed `git apply` failure (base patch) | target | RELEASED/error | **FAIL** (`CalledProcessError`) |
| T4 completed `git archive` failure (missing blob) | target | RELEASED/error | **FAIL** (`CalledProcessError`) |
| R1 success | retention | RELEASED/ok | pass |
| R2 PreparationRepairable | retention | RELEASED/error | pass |
| R3 model timeout → Blocked | retention | RELEASED/error | pass |
| U1 unclassified model exception | unknown | UNCERTAIN/unknown + refuses re-admission | pass |
| U2 native harness exception | unknown | same | pass |
| U3 NeedsReconciliation | unknown | same | pass |
| U4 Fenced late writer (real lease takeover) | unknown | same, newer owner's lease untouched | pass |
| U5 timed-out git subprocess | unknown | same | pass |
| I1 behaviour-evidence failure | info, not gated | observed: UNCERTAIN/unknown today | n/a |

Incumbent final run (`p09-terminal-disk-check-report.json`): target 0/4, retention 3/3, unknown 5/5, exit 1, `passed:false`, `infra:false`, `acceptance_binding = {checker_sha256_matches: true, dependency_drift: []}`, `workspace_src_unchanged_by_check: true`.

**Discrimination.** An in-memory blanket mutant (`release` maps unknown→error; no source edit) gives target 4/4, retention 3/3, unknown **0/5**, exit 1. So the checker is satisfiable for the target and rejects blanket weakening. A correct candidate must separate T1 from U1 (both `RuntimeError`) with a typed signal or recorded completion state. The contract forbids message matching.

## Freeze and immutability
Checker sha256 and 54 hashed `hive` dependency modules (everything except `source_workflow.py`) are in the acceptance. `--expect-sha256` makes the checker refuse to run if its bytes differ. `--acceptance` reports dependency drift without silently deciding it. `author_may_edit_checker: false`, `frozen_before_candidate: true`. Python 3.11.9, git 2.55.0.windows.3, stdlib only.

## Proposed contract
`p09-terminal-disk-contract-proposal.json` is PROPOSAL_ONLY and was not submitted. It is typed `hive-source-contract-v1` and `SW.contract_problems` returns `[]`.
- Base: HEAD 561aa33f plus a parent-owned fresh dirty overlay, as `base_patch` placeholders.
- `allowed_files`: `src/hive/source_workflow.py`.
- Harness: `t3-claude` / `claude-sonnet-5-5`. `max_repairs` 2, `collect_stats` true, `workdir_root` `D:/hive-jobs`.
- `limits.in` 4096. The runtime hard-caps it, so I narrowed the regions to `_run_claimed` plus a small window around the exhaustion raise. Estimated ~1948 tokens for the main text; the contract preflight remains authoritative.
- It lists a typed boundary: what releases as error, what stays unknown.

## Blockers and risks for the root
1. **Overlay placeholders.** `base_patch` path and sha256 and the overlay `assets` list must be filled by the parent from the fresh overlay.
2. **In-job execution is not qualified.** The checker ran only against `C:/hive-work/cmp`. Inside a job work tree (git archive plus overlay) it needs `src`, `configs` and the overlay modules. Prequalify the incumbent there (T FAIL, R/U PASS) before dispatch.
3. **Dependency drift.** The fresh overlay may change non-SW hive modules. The checker reports drift; whether to requalify is the root's call.
4. **Not a new natural training label.** Classification is `controlled_fixture_from_real_operational_defect`, no independent holdout.
5. **No safe-boundary blocker.** The boundary is narrow and satisfiable; nothing was weakened.

## Admission, attempts and honesty
- Root hold `dk-bb2e4055a3ec` (pid 21792, token 134410452943140077) was verified RESERVED with a matching live start token before every write to `cohesive/`. It was still RESERVED at the end. I did not touch `dk-3db07001f553` or `dk-f6999e890aa0` (both already confirmed released by root).
- Each checker run reserved its own hold before any temp/log/mkdir (scratch 128 MiB + store 16 MiB), printed its report while the hold was active, then released it. Six holds, all read back RELEASED/ok: `dk-6638966f83c6`, `dk-bbc1613fd781`, `dk-7133ddaed4e5`, `dk-e9f0e15b3c23`, `dk-564cce98446e`, `dk-b10c6a7141a6`. The scratch dirs are `C:/hive-work/p09-checks/terminal-disk-{dev1,dev2,dev3,mutant1,runA,incumbent}`.
- Attempts, kept honest:
  1. dev1: stdout discarded by mistake, exit 1, repeated as dev2.
  2. dev2: T4 fixture was wrong (deleted tree object, which surfaces as PreparationRepairable), fixed to a missing blob.
  3. dev3: all 4 target cases failed on the incumbent as intended.
  4. mutant1: blanket mutant, as above.
  5. runA: dependency hashes captured for the acceptance.
  6. incumbent: final bound run. The same checker bytes ran in every run after the fix. The checker was edited only between dev2 and dev3, before the freeze.
- Bytecode: all Python ran with `-B` and `PYTHONDONTWRITEBYTECODE=1`. Four `.pyc` under `cmp/src/hive/__pycache__` were modified 08:24–09:05, before my first run at about 10:02, so they are not mine. Whether any other `.pyc` appeared elsewhere I did not scan, so it stays unknown.
- Usage: 0 model calls and no tokens (the stub is a loopback HTTP server, not a model). GPU not used. Cost: Sonnet 5.5 on the authorized subscription, $0 extra. Router had no match (.3 / Opus .588, weak heuristic).
