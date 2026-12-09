# Build-path map (P0-1): plan items vs. code that exists

Audit date 2026-12-08. Read-only. Target `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`, 2,367 dirty entries (working tree is the accepted source). No tests were run; "evidence" cites existing test files/receipts only. Docs/plans are not counted as implementation.

Verdicts: **exists** = plan's "done when" is met by current code+evidence; **partial** = named half exists; **missing**.

Tally (50 plan items + 27 ledger fields): items exists 2 / partial 21 / missing 27; ledger fields exists 5 / partial 13 / missing 9.

Key vocabulary map: plan `queued/running/verifying/done/failed/parked` = supervisor job states `QUEUED, WAITING_RESOURCE, RUNNING, VERIFYING, COMPLETE, FAILED, STOPPED` (`src/hive/supervisor.py` TRANS) and work-order states `QUEUED, PAUSED, RUNNING, BLOCKED, VERIFIED/DELIVERED...` (`src/hive/work_orders.py`). "parked" is `BLOCKED` / `WAITING_RESOURCE` / `STOPPED`.

## Phase 0

| ID | Verdict | Where | Evidence | Missing |
|---|---|---|---|---|
| P0-1 | missing | none (this file is the first draft) | - | commit as `docs/build-path-map.md` |
| P0-2 | partial | numbers exist in receipts: `build/engine-20261204/cohesive/p12-integrated-independent-review.md`, `p09-pa-integrated-receipt.json`, `C:/hive-work/publish-loop/hive/implementation/cohesive-20261206/capability-inventory.json`, `build/campaign-5d/BASELINE_S0.md` | see objectives-reconcile.md | no single committed reconcile table; suites not re-run (by instruction) |
| P0-3 | missing | adjacent only: `scripts/export_snapshot.py`, hash-pinned manifests (`build/unified-v4-20261208/final-package-*/source-before.json`, 214 entries); git tags exist only `c5d-S0`, `c5d-h24` (HIVE's own) | - | no MOM INC tags/remote push, no asset SHA-256 manifest, no read-only set, no write-fails test |
| P0-4 | missing | - (`build/unified-v4-20261208/installed-inventory.json` is HIVE package inventory, not apps) | - | app inventory table (repo, platform, build cmd, sizes, tests) |
| P0-5 | partial | `scripts/resource_profile.py` (OBS/GPU/RAM sampler, `summarize` gives peak_vram_used_mib, min_free_vram_mib); `scripts/hive_model_probe.py`; `scripts/lmstudio_lifecycle.mjs` (capture/estimate/load/unload); `build/engine-20261204/model-residency-before/after.json`, `*-resource-summary.json`; `disk_admission.free_bytes/volume_id/tree_bytes` | engine-20261204 resource summaries (GPU 12.8 of 16.3 GiB used while resident) | per-drive total/free + SSD/HDD type, 20 largest folders, per-model load/unload time and tokens/sec table in one committed file |
| P0-6 | missing | primitive only: `disk_admission.tree_bytes` (bounded size walk) | - | measurements of Android SDK, Gradle, Node caches, Python envs |
| P0-7 | missing | - | - | off-machine copy + hash match, or recorded decision |
| P0-8 | partial | reserve half only: `configs/local_profile.json` (`gpu_reserve_mib` 2048, `ram_reserve_mib` 2048, `disk_reserve_mib` 512), read by `disk_admission.default_reserve`; `configs/campaign_limits.json`, `configs/resource_amendment.json`, `configs/runtime_profile.json` | tests/test_disk_admission.py (17 tests) | no `budgets.yaml`, no tier split (MODELS/CACHE/COLD/HOT/slack), reserve is fixed 512 MiB not 15% of drive |

## Phase 1: runtime gate

| ID | Verdict | Where | Evidence | Missing |
|---|---|---|---|---|
| P1-1 durable queue | exists | `src/hive/supervisor.py` (kv `supervisor/job/<id>`, index, CAS inside BEGIN IMMEDIATE, singleton lease, `recover`, `claim`); `src/hive/work_orders.py` (`submit`, `next_runnable`, `run_job`); SQLite `src/hive/storage.py`; CLI `hive job submit/status`, `hive work submit/run/status` | `tests/test_supervisor.py::test_real_subprocess_kill_mid_execution_then_restart` (real kill; goal executed exactly once, lease generation 2); `test_work_orders.py` | state names differ from plan; proven for one job, not five-task queue |
| P1-2 checkpoint/resume | exists | work-order `cursor`/`steps` (`work_orders.run_job`), supervisor checkpoint `executing` + `_resume_executing`; `src/hive/run_state.py` (hash-chained ADMITTED..CHECKPOINTED..VERIFYING..ACCEPTED, `run_effects`); `src/hive/task_control.py`; CLI `work pause/resume/cancel` | `build/unified-v4-20261208/e2e-receipt-fix-20261208-1219/report.json` (4/4: checkpoint, STOP, restart, resume, replay with no new effects); `tests/test_run_state.py` (10), `test_task_control.py` (15) | general effect recovery unproven (U06 partial) |
| P1-3 isolated workspace | partial | `work_orders.confined_output` (outputs cannot escape Store, reparse points refused); `src/hive/adapters/isolation.py` (Docker-only for repository test missions, pinned image digest); source-job copies `build/engine-20261204/autonomous/source-jobs/sj-*/work`; `code_mission.py` | `test_work_orders.py` (confinement), isolation tests | no per-task git worktree/container for every task; no generic "production + frozen snapshot unwritable from workspace" test |
| P1-4 budgets and parking | partial | work-order `wall_s` (1..1800) and `disk_bytes` (`work_orders.submit`), disk admission refusal parks job `BLOCKED` with reason (`work_orders._park`, `disk_admission.DiskRefused`), supervisor `max_waits`; model-call/token/USD ceilings `context_policy.py` (`preflight`, `_charge`, `request_emergency_stop`), validation windows (`work close-validation-window`) | `tests/test_work_order_disk.py`, `test_disk_recovery.py`, `test_supervisor.py` | no single per-task budget (retries + tokens + paid + disk + wall) that parks with a written diagnosis; retry is manual (`work retry`); no "impossible task parks itself" test |
| P1-5 independent verifier | partial | S05 exact artifact/reference verdict receipts + S08 policy (`pantheon_verification.py`, `pantheon_policy.py`); frozen-then-evaluated discovery (`evaluator/{g1,g2,m1,m2,c3}`, `real_holdout.py`), `scripts/hive_admission.py` re-runs evaluator in `python -I`, signed admission (`capability_registry.py`, `docs/ADMISSION_AUTHORITY.md`); `learning_skills.py` pins `tests_sha256`; `code_verifier.py`, `verifier.py` | `tests/test_m2_evaluator.py`; FINAL_RUNTIME_HANDOFF (6 active S05 verdicts) | verdict from exit codes only for deterministic checks; no builder-cannot-write-tests-dir enforcement for general builds; no verifier-model != builder-model rule or field; admission key readable by same user (documented limit) |
| P1-6 run ledger | partial | `supervisor.Supervisor._episode` (kv `supervisor/episodes`: job_id, family, outcome, calls, elapsed_s, verification_result); `usage_ledger.py` (UsageLedger/HostedLedger, token + cost per request); work-order `usage`; resource JSONL | `tests/test_usage_ledger.py`, `test_usage_semantics.py` | no one-JSONL-row-per-task with the 27 §10.1 fields (see table below) |
| P1-7 intervention log | partial | `task_control.intent` (human controls carry reason/intent id), work-order events (`workorder.control`, `workorder.parked.*`), `hive job feedback`, `operator/log` kv | `tests/test_task_control.py` | no log of external human touches (manual process restart, reboot); no time/task/what/why line format |
| P1-8 auto-start + watchdog | partial | `scripts/Register-HiveSupervisor.ps1` (Task Scheduler at logon + 10-min retry), `build/campaign-5d/ops/run-supervisor.cmd`, `hive work start`, `Supervisor.recover` + singleton takeover | `docs/function-first-20261130/scheduled-launch-recovery-20261130.json` (scheduled start/stop/new process); `docs/RUNTIME_RUNBOOK.md:12` and `ENGINE_BUILD_RESULT.md:354` both say not a host-reboot test | no host-reboot receipt |
| P1-9 model rotation | partial | `scripts/lmstudio_lifecycle.mjs` + `model_dispatch.py`, `resource_leases.py` (GPU/RAM/disk leases, 2048 MiB GPU reserve, serialized heavy leases), `slot_registry.py` | `tests/test_model_lifecycle.py` (10), `test_model_lifecycle_sdk.py`, `test_resource_leases.py` (21); `model-residency-*.json`; resident vs reload 17.4 s vs 63.6 s (P10 note) | no demonstrated two-model task inside 16 GB; peak VRAM not recorded per task (session-level summary only) |
| P1-10 context budget | partial | `context_policy.py` + `task_packet.py` `TaskPacketCompiler.compile(max_tokens=...)` (work orders use 4096), `_spill_to_memory`, `task_context.py`, `context_sources.py` | `tests/test_task_context.py`, `test_context_sources.py`; `docs/CONTEXT_GOVERNANCE_BASELINE_VS_AFTER.md` | role-specific packets + "relevant skill cards only" not proven; cap enforcement not written to a ledger field |
| P1-11 non-blocking checkpoints | partial | S08 default-deny scoped R0/R1 policy receipts; `decision_gateway.py`; `checkpoint_manager.py` (explicit approval boolean for promotion); routine E2E ran with zero prompts | e2e-receipt-fix-20261208-1219 | approval classes for destructive/external deploy/sensitive/overspend not unified; R2/R3 unverified (U08 partial) |
| **Gate P1** | missing | kill test exists for one job (`test_supervisor.py`), scoped STOP/restart E2E | - | no five-task run with kill at task 3 and reboot at task 4; no reboot receipt |

## Phase 2: tiers and graduation

| ID | Verdict | Where | Evidence | Missing |
|---|---|---|---|---|
| P2-1 `hive footprint` | missing | primitives: `disk_admission.summary`, `tree_bytes`, `free_bytes` | - | command, per-tier/project/cache/model sizes, delta |
| P2-2 skill card | partial | different artifact: executable-skill packages `learning_skills.py` (validate_package, definition_sha256, tests_sha256, tool_permissions), `executable_skills.py`, versioned recipes `compositions.py`, `skill_specialist.py` | `tests/test_learning_skills.py` (10), `test_executable_skills.py` (10) | the §6.5 card (pitfalls, commands, model, archive pointer, measured costs), size cap, lint |
| P2-3 `hive graduate` | missing | - | - | everything |
| P2-4 `hive rehydrate` | missing | - | - | everything |
| P2-5 index hygiene | missing | `memory_store.py` retrieval exists | - | de-index on archive; card-only search |
| P2-6 cache cap + LRU | partial (hygiene half) | `maintenance.cleanup_dev(apply=False default)`: reversible quarantine of unreferenced artifacts/tmp, refuses while work in flight, 7-day purge; `cleanup_unit` | `tests/` cleanup coverage in maintenance tests | no cache dirs, no cap, no LRU, no fill-to-cap test |
| P2-7 collection cap | missing | adjacent: acquisition staging size limits (`acq_stage.py`: WHEELHOUSE_TOO_LARGE), `acquire.py` budgets | - | per-project `research/` cap and pointer replacement |
| P2-8 model budget | missing | `model_registry.py` (discovery), `configs/pantheon-model-catalog.json` (metadata only) | - | delete-and-pointer, re-download + hash verify, scorecards |
| P2-9 off-machine | missing | - | - | verified push of source/LIBRARY; founder decision |
| P2-10 COLD cap policy | missing | - | - | archive tier at all |
| **Gate P2** | missing | - | - | needs P2-1..P2-4 + W-5 |

## §6.4 graduation steps

| Step | Verdict | Existing piece | Missing |
|---|---|---|---|
| 1 precondition receipt | partial | S05 verdict receipts, `review_gate.py` | automated check inside graduate |
| 2 distill + lint | partial | skill package validation (`learning_skills.validate_package`) | card format + lint |
| 3 recipe manifest | partial | `compositions.py` pins; build `source-before.json` hash manifests | toolchain sizes, pinned-deps manifest per project |
| 4 archive + pointers + manifest | missing | `scripts/export_snapshot.py` (snapshot manifest) | sorting into four columns, COLD pack, pointers |
| 5 verify archive | missing | - | re-read hashes, test-extract smoke |
| 6 de-index | missing | - | - |
| 7 evict | partial | `cleanup_dev` allow-list/quarantine rules, model unload via lifecycle bridge | HOT workspace delete, allow-list roots, "nothing deleted until step 5" |
| 8 footprint check | missing | - | baseline + 5% test |
| 9 retention probe | missing | recipe reuse across inputs works (`work reuse`, B reused A's recipe in engine build) | probe runner, graduated state |
| 10 ledger row | partial | episodes/usage rows | sizes/durations/probe fields |

## §6.6 weight pressure tests

| ID | Verdict | Note |
|---|---|---|
| W-1 | missing | disk admission waits (`WAITING_RESOURCE`/`BLOCKED`) but never graduates |
| W-2 | partial | composition retrieval picked family `29d575837b81f0cdcb25e78b` for B (ENGINE_RUNBOOK); not tested with 10+ cards |
| W-3 | missing | |
| W-4 | missing | |
| W-5 | missing | analogue: kill-mid-execution resume for work orders only |
| W-6 | missing | |
| W-7 | missing | |
| W-8 | missing | |
| W-9 | partial | `disk_admission.reserve` refuses below a fixed 512 MiB reserve and parks with wake metadata (`tests/test_disk_admission.py`, `test_work_order_disk.py`); not 15% of drive, no graduate/trim-then-proceed |

## §10.1 ledger fields vs. what exists today

| Field | Verdict | Source today |
|---|---|---|
| task_id | exists | job_id / work-order id |
| project_id | missing | |
| family | partial | `supervisor.family(ops)` (capability-op family, not skill family F1-F12) |
| run_type | missing | |
| cards_available | missing | |
| cards_used | partial | `selected_recipe`, composition retrieval record |
| builder_model | partial | model digest/slot in gateway receipts |
| verifier_model | missing | |
| start, end | partial | `created_at`, state history events |
| wall_clock_s | exists | `actual_usage.elapsed_s` / `usage.active_s` |
| compute_s | partial | `active_s` |
| interventions, intervention_reasons | missing | |
| retries | partial | attempt/retry events |
| tokens_in_local, tokens_out_local | exists | work-order `usage.input_tokens/output_tokens/cached_tokens`, `usage_ledger` |
| tokens_in_paid, tokens_out_paid, paid_cost | partial | `HostedLedger`, ContextPolicy USD ceilings (hosted disabled in local profile) |
| tests_passed, tests_total | partial | S05 verdicts / per-check receipts, not counts per task |
| disk_before, disk_peak, disk_after | missing | disk leases hold reserved bytes only |
| vram_peak | partial | `resource_profile summarize` session peak |
| outcome | exists | job state |

## Biggest gaps

Blocking Gate P1: (1) the five-task kill + reboot gate script and a host-reboot receipt (P1-8); (2) unified run ledger with §10.1 fields plus intervention log (P1-6/7), needed to prove "only human actions were the kill and reboot"; (3) verifier != builder model and builder-cannot-write-tests enforcement (P1-5); (4) generic per-task workspace with unwritable production/frozen paths and a failing-write test (P1-3); (5) one per-task budget that parks with a diagnosis (retries/tokens/paid/disk) plus a two-model-in-16-GB receipt (P1-4, P1-9).

Blocking Gate P2: (1) `budgets.yaml` and tier caps (P0-8) with `hive footprint` (P2-1); (2) `hive graduate` archive + SHA manifest + verify (steps 4-5); (3) `hive rehydrate` with pointer re-download and smoke test (P2-4); (4) skill-card format with lint and size cap, plus de-index (P2-2, P2-5); (5) resumable/rollback-safe graduation for W-5 (nothing deleted before archive verification).
