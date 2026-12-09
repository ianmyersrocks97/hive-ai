# Phase 1 + 2 status (8 Dec 2026, evening)

Base `build/prototype` @ `33f4d0b`. Reuse gate passed first (`reuse-survey.md`). Eight Sonnet lanes built on disjoint files (`lanes/LANES.md`, one handback each in `lanes/`); Opus reviewed each, re-ran its tests, wired the CLI and fixed what review found.

## Phase 1 — runtime gate

| ID | Status | Evidence |
|---|---|---|
| P1-1 durable queue | exists (before) | `tests/test_supervisor.py` real-kill test |
| P1-2 checkpoint/resume | exists (before) | e2e-receipt-fix-20261208-1219 |
| P1-3 isolated workspace | **done** | `src/hive/task_workspace.py` (git worktree per task, protected roots from `configs/frozen_roots.json`, icacls deny), `tests/test_task_workspace.py` 7 pass incl. OS-level failing write and junction-safe destroy. Not yet called from `work_orders.run_job` — wire when Phase 3 runs the first repo-editing task. |
| P1-4 per-task budget | **done** | `src/hive/task_budget.py`; breach parks BLOCKED with `diagnosis.json`; impossible task retries 2× then parks; `tests/test_task_budget.py` |
| P1-5 independent verifier | **done** | builder lost `tests/**` in `configs/roles.yaml`; `roles.assign(model=)` refuses verifier model == builder model; `src/hive/test_freeze.py` detects any test edit; verdict from exit code only; `tests/test_verifier_separation.py` |
| P1-6 run ledger | **done** | `src/hive/run_ledger.py`, 27 §10.1 fields, one row per task (supervisor jobs + parked/terminal work orders), `hive ledger show` |
| P1-7 intervention log | **done** | `hive intervene "<what>" "<why>"`; manual supervisor start logged, `HIVE_STARTED_BY=scheduler|watchdog` logged as recovery instead |
| P1-8 auto-start + watchdog | **built, needs founder reboot** | `scripts/gate_p1.py` + `Register-HiveSupervisor.ps1 -AtStartup` (S4U, needs admin). Dry run passed: kill at task 3 → automatic restart → 5/5 VERIFIED, only the kill logged. Real reboot steps: `lanes/L5.md` "Founder steps". |
| P1-9 model rotation | **done** | `scripts/p1_9_two_model.py`, receipt `C:/hive-work/demo/p1-9/p1_9_receipt.json`: gpt-oss-20b builder (12,221 MiB peak) → governed switch → ornith-1.0-9b verifier (6,031 MiB, "PASS…"), test exit 0, peak 12.2 of 16 GiB; both together would need 17.7 GB. All lifecycle steps `sdk-exact` / `complete`. |
| P1-10 context budget | **done** | `TaskPacketCompiler.compile(role=…)` takes the cap from `roles.yaml`, records it in the ledger row. Dispatch path does not pass `role=` yet. |
| P1-11 approval classes | **done** | `src/hive/approval_classes.py` (ROUTINE + 4 classes on R0–R3), `hive work approve`, routine runs with zero prompts |
| **Gate P1** | **waiting on founder** | the reboot is the founder's action by design |

## Phase 2 — tiers and graduation

| ID | Status | Evidence |
|---|---|---|
| P2-1 `hive footprint` | **done** | `src/hive/footprint.py`; tier map added to `budgets.yaml`; reserve flag |
| P2-2 skill card + lint | **done** | `src/hive/skill_cards.py`, `hive card lint` (body cap 6,000 chars, set by us; plan gives none) |
| P2-3 `hive graduate` | **done** | `src/hive/graduate.py` §6.4 steps 1–10, resumable state file, nothing deleted before step 5, `.git` dirs archived as tar (dedup_pack skips them) |
| P2-4 `hive rehydrate` | **done** | restore + hash verify + LFS-style pointers + smoke |
| P2-5 de-index | **done** | `MemoryStore.deindex`, card-only search |
| P2-6 cache cap + LRU | **done** | `hive cache cap DIR --max-gib N [--apply]` |
| P2-7 research cap | **done 9 Dec** | `src/hive/tier_policy.py` `check_research` (parks with diagnosis), `research_to_pointers` (feeds `graduate(pointers=)`); `tests/test_tier_policy.py`; lanes/L10.md |
| P2-8 model delete-and-pointer | **done 9 Dec** | `src/hive/model_pointer.py` evict (refuses `not_managed`, outside MODELS, links) / restore (hash + size verified, time logged) / plan (largest-first); `tests/test_model_pointer.py` (W-4 chain on fakes); lanes/L11.md. CLI not wired (no real eviction needed yet). |
| P2-9 off-machine | **done for code** | private GitHub remotes (PHASE0.md) |
| P2-10 COLD cap | **done 9 Dec** | `tier_policy.enforce_cold_cap`: over cap + no off-machine dir = park and ask (founder: no external drive); never deletes |
| **Gate P2** | **PASSED 9 Dec** | `scripts/gate_p2.py` on the real tiers (HOT `D:/hive-work/tasks`, COLD `D:/Archive/hive-cold`): graduate, footprint back to baseline exactly, rehydrate identical + smoke, W-5 kill in the archive step then resume. Receipt `C:/hive-work/demo/gate-p2/gate_p2_receipt.json`, 10/10 checks. lanes/L12.md |

## 9 Dec: budgets recomputed, Phase 3 started

- `budgets.yaml` recomputed from live free space: D: 406.5 GiB free (usable 266.8 after reserve), C: 46.5 (22.5 short of its reserve). HOT and COLD moved to D: until C: has room. MODELS tier = LM Studio + D:/models only; Wan2GP, ComfyUI, hf-cache are `not_managed` (MOM pipelines). `hive footprint`: only flag is C: below reserve.
- P3-1/P3-2 Tub Flight packet (spec writer ≠ builder): `C:/hive-work/projects/tub-flight/packet` (spec, 7 screenshots, 10 black-box Playwright tests, frozen tree `1216dfd1…`), reference at site `d44fc71a` kept verifier-side in `reference/`. 10/10 pass on the reference.
- P3-3 Experiment B running: `scripts/project_run.py` (lanes/L14.md) drives HIVE's own OpenCode route on gpt-oss-20b, verdict = frozen-test exit code, checkpoint per iteration, caps 48 h / 150 invocations / 8 stalled iterations. Run `D:/hive-work/tasks/tub-flight-recreation-20261209-b1`, store `D:/hive-work/store-p3`. Started before the Gate P1 reboot run (dry run passed); the reboot run is still the founder's.

## Full suite (4,947 tests, run in two parts because one run exceeds 2 h)

- Part 1, first 3,672: 5 failures. 4 pass when re-run alone (`test_g2_acquire` ×2, `test_p_harness_percent`, `test_p_improve`: load flakes). 1 fails on the clean pre-change commit `eecc176` too (`test_learning_status::test_actual_selection_and_readonly_restart`, pre-existing).
- Part 2, remaining 83 files: 1,287 passed, 3 skipped, 0 failed (17 min).
- New-lane files and every importer of an edited module pass on their own; `test_model_lifecycle*` 61 pass after the model_dispatch fix.
- Result: no failure introduced by this build.

## Engine fix made during P1-9

The first P1-9 attempt used the legacy LM Studio CLI path; `lms load` exited 1 and HIVE latched the canonical store (`model-lifecycle/unknown`), which blocks all new resource reservations. The stock reconcile only accepted CLI phases that exited 0, so the latch could not be cleared. Fix in `src/hive/model_dispatch.py`: a failing CLI child now records its exit code, stdout and stderr; reconcile accepts a completed non-zero exit (never a timeout) when the exact idle inventory matches. Test: `test_cli_that_exits_nonzero_records_its_words_and_reconciles_by_exact_idle_inventory`. The real latch was then cleared with `hive work model-reconcile` (lease SETTLED). The legacy CLI failure cause is unknown (stderr was not kept before this fix); the SDK bridge (`HIVE_LMSTUDIO_SDK_ROOT=C:/hive-tools`) worked.

## Open decisions for the founder

1. Gate P1 reboot run (steps in `lanes/L5.md`); `-AtStartup` registration needs one elevated PowerShell.
2. A reboot during a task's unfinished side effect parks it BLOCKED by design (never re-runs an unknown effect). Gate task 4 writes its answer before it holds. Changing that needs an engine decision.
3. `wall_clock_h` and `disk_gib` per-task defaults are still null (executor default 600 s).
