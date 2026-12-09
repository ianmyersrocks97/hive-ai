# Reuse survey for Build Path Phase 1 and Phase 2

Date 2026-12-08. Read-only research (about 45 tool calls). Nothing was installed, cloned, run or started. The only file written is this one. `eval-private` and `*private*` folders were not opened.
Repo: `C:/hive-work/cmp`, `build/prototype` @ `eecc176` (matches `origin/build/prototype` on the private GitHub remote).
GitHub facts come from `gh api` on 2026-12-08 (stars, SPDX license, last push). "Not file-checked" means I read the repo README or tree but not the exact code.

Fit key: **copy** = use as-is. **adapt** = take it and change it. **ref** = read it for the design, write our own.

## P1-gate: five-task run, kill at task 3, host reboot at task 4, reboot receipt (P1-8)

| Candidate | Where | License | Fit | Still missing after reuse |
|---|---|---|---|---|
| Real-kill test of a running supervisor, then restart | `tests/test_supervisor.py::test_real_subprocess_kill_mid_execution_then_restart` (sitecustomize hook; asserts the goal runs once and the lease generation goes to 2) | own | adapt (use its fixtures to make a five-job driver) | The five-job driver itself |
| Kill only the worker we spawned (PID + start-token check, `--ack-kill-owned-worker` flag) | `scripts/hive_recovery_pressure.py`, `hive.storage._start_token` | own | copy the kill step | Calling it at task 3 of 5 |
| Recovery and singleton takeover | `supervisor.Supervisor.recover`, `claim`, lease generation; `scripts/restart_demo.py` | own | copy | None for process kill |
| Auto-start entry | `scripts/Register-HiveSupervisor.ps1` (Task Scheduler: at logon, then a 10-minute retry), `build/campaign-5d/ops/run-supervisor.cmd` | own | copy | The trigger is AtLogOn. A reboot only restarts it if the PC auto-logs-in. Add an `AtStartup` trigger (needs admin) or enable auto-logon, or the reboot test will stall at the lock screen. |
| Reboot receipt | Windows itself: `Get-CimInstance Win32_OperatingSystem` `LastBootUpTime` before and after, Task Scheduler last-run time, supervisor lease generation | OS | copy (a 10-line script) | The receipt writer |
| WinSW, a Windows service wrapper (14.5k stars, last push 2026-12-01) | github.com/winsw/winsw | MIT | ref (fallback if Task Scheduler is unreliable; runs at boot with no logon) | Not needed unless the scheduler path fails |
| Haunt campaign runner (SQLite queue with claim, heartbeat, recover, audit) | `C:/AR-Party-Horror/ops/haunt-build/campaign.py` | own | ref only (HIVE's supervisor already does this better) | |
| Temporal (25k stars) / DBOS (1.7k stars) durable execution | github.com/temporalio/temporal, github.com/dbos-inc/dbos-transact-py | MIT / MIT | ref only (heavy, server or Postgres needed; HIVE already has a durable queue) | |

Verdict: reuse is high. The only new code is a small orchestration script (submit 5 tasks, kill at 3, `shutdown /r`, verify after boot) plus the reboot trigger fix.

## P1-6 / P1-7: run ledger (27 fields, one JSONL row per task) and intervention log

| Candidate | Where | License | Fit | Still missing after reuse |
|---|---|---|---|---|
| Hash-chained JSONL ledger with Windows file lock, `append`, `verify_chain`, `totals`, reserve/release | `src/hive/usage_ledger.py`: `UsageLedger.append/record/verify_chain`, `_win_lock` | own | **copy the writer**, subclass for the new row shape | Row builder |
| Per-job episode record (job_id, family, outcome, calls, elapsed_s, verification_result) | `supervisor.Supervisor._episode` | own | adapt as one input to the row | project_id, run_type, cards_*, verifier_model, disk_*, vram_peak, tests_passed/total |
| Hash-chained run states (ADMITTED..ACCEPTED) | `src/hive/run_state.py` | own | ref (source for start/end/retries) | |
| Work-order usage (in/out/cached tokens, active_s) | `work_orders.run_job` `usage` | own | copy as source | |
| Human-touch events | `task_control.intent` (human controls carry reason and intent id), `workorder.control` events | own | adapt: the intervention log reads these | Touches made outside HIVE (manual restart, reboot) need a one-line entry command |
| Session VRAM and GPU sampler | `scripts/resource_profile.py::sample/summarize` | own | copy for `vram_peak`, `disk_*` | Call it at task start and end |
| Haunt ledger audit | `C:/AR-Party-Horror/ops/haunt-build/campaign.py::audit`, `record` | own | ref only | |
| Inspect AI eval logs (3.5k stars, MIT, pushed 2026-12-09) | github.com/UKGovernmentBEIS/inspect_ai (not file-checked) | MIT | ref only (field naming) | |

Verdict: a new `ledger_row(task)` function (about 60 lines, joining existing sources) and a `hive intervene "<what>" "<why>"` command that appends time/task/what/why. Everything under them already exists.

## P1-5: verifier model differs from builder; builder cannot write the tests dir

| Candidate | Where | License | Fit | Still missing after reuse |
|---|---|---|---|---|
| Role registry, fail-closed. `check(role, tool, path)` denies paths outside the role's globs; `assign()` already bars one identity from holding both builder and verifier on a task | `src/hive/roles.py::RoleRegistry.check/assign`, `configs/roles.yaml` | own | **adapt**. In `roles.yaml` the builder currently allows `tests/**`. Removing it is a config change. | The model-differs rule: add a check in `assign()` or at dispatch that the builder and verifier model ids differ, and write both to the ledger. It is only tool-level (a builder that shells out is not stopped). |
| Verifier independence checks | `pantheon_verification.py:152` ("same verifier is not independent"), `review_gate.py` (`reviewer_independent`) | own | ref (copy the pattern) | |
| Re-run evaluator in `python -I`; pinned `tests_sha256` | `scripts/hive_admission.py`, `learning_skills.py` | own | copy for tamper detection | |
| OS-level write deny (`denyWrite`, Windows backend: dedicated `srt-sandbox` user, ACEs on the tree) | github.com/anthropics/sandbox-runtime, `src/sandbox/windows-sandbox-utils.ts`, `sandbox-config.ts` (7.5k stars, pushed 2026-12-02) | Apache-2.0 | adapt (see P1-3) | Needs an admin step to create the local user. Node tool. |
| Docker `:ro` mounts | `src/hive/adapters/isolation.py::DockerIsolation` | own | copy | Docker is only wired for repository test missions |

## P1-3: per-task workspace; production and frozen paths unwritable; failing-write test

| Candidate | Where | License | Fit | Still missing after reuse |
|---|---|---|---|---|
| `git worktree add` (the cmp repo itself and `C:/hive-work/c5d-w06`, `cmp-fix` are worktrees made by hand) | stock git | GPL-2 tool, no code copied | copy the command | A wrapper that makes one per task and removes it |
| Confined outputs, reparse points refused | `work_orders.confined_output` | own | copy | |
| Staged isolated tree; named read-only files | `harness_bridge.py::read_only_files`, staged workspace; `code_mission.py` | own | adapt (they stage a copy, not a worktree) | |
| Docker isolation with pinned image digest | `adapters/isolation.py` | own | copy | Not for every task type |
| **sandbox-runtime** (Windows ACE backend, `allowWrite`/`denyWrite`) | github.com/anthropics/sandbox-runtime | Apache-2.0 | **adapt**, best open-source fit for "production + frozen snapshot unwritable" on native Windows | Admin to create `srt-sandbox` user. Node. Cannot guarantee it works with our PowerShell/Python workers. Try it before relying on it. |
| worktrunk, a git-worktree CLI for parallel agents (13k stars, pushed 2026-12-08) | github.com/max-sixty/worktrunk | MIT OR Apache-2.0 | ref (or call as a CLI) | We can do the same with 3 `git worktree` calls |
| vibe-kanban `crates/worktree-manager` (29k stars, pushed 2026-12-05) | github.com/BloopAI/vibe-kanban | Apache-2.0 | ref only (Rust, tied to its app) | |
| claude-squad (9k stars) | github.com/smtg-ai/claude-squad | **AGPL-3.0** | **do not copy** | |
| git-worktree-runner | github.com/coderabbitai/git-worktree-runner | Apache-2.0 | skip (archived) | |
| Fallback with no new tools | `icacls <path> /deny <user>:(W,D)` on production and snapshot dirs; `attrib +R` is too weak | OS | copy | The failing-write test is about 15 lines of `pytest` |

Verdict: write a thin `task_workspace.create/destroy` (git worktree + deny ACLs or sandbox-runtime) plus the failing-write test. No existing library does the whole job.

## P1-4 / P1-9: one per-task budget that parks with a diagnosis; two models in 16 GB with per-task peak VRAM

| Candidate | Where | License | Fit | Still missing after reuse |
|---|---|---|---|---|
| Token/USD ceilings, preflight, per-task reset, emergency stop, remaining budget | `src/hive/context_policy.py::ContextPolicy.preflight/_charge/reset_task_budget/remaining_budget/request_emergency_stop` | own | **copy** (extend with retries, disk, wall clock) | One `TaskBudget` object that reads all five limits |
| Defaults to fill in | `build/build-path-20261208/budgets.yaml` `per_task_defaults` (retries 2, paid 0; wall_clock and disk null) | own | copy | Founder sets wall clock and disk |
| Parking with a written reason | `work_orders._park(s, jid, owner, state, reason)`, `DiskRefused` path, supervisor `max_waits` | own | **copy**. Pass the diagnosis text as `reason`. | A function that builds the diagnosis (which limit, what was tried, next step) and an "impossible task parks itself" test |
| Wall and disk limits at submit | `work_orders.submit` (`wall_s` 1..1800, `disk_bytes`), `disk_admission.reserve` | own | copy | |
| Retries | `hive work retry` (manual) | own | adapt (count attempts in `history`) | Auto-retry counter that parks at the cap |
| GPU/RAM/disk leases (2048 MiB GPU reserve) | `resource_leases.py`, `slot_registry.py` | own | copy | |
| Model load/unload and residency | `scripts/lmstudio_lifecycle.mjs`, `model_dispatch.py`, `tests/test_model_lifecycle*.py` | own | copy | A two-model receipt (a measurement, not new code) |
| Peak VRAM | `scripts/resource_profile.py::_gpu/sample/summarize` (`peak_vram_used_mib`) | own | **adapt**: call per task | |
| pynvml per-process VRAM (277 stars, BSD-3, last push 2025-09) | github.com/gpuopenanalytics/pynvml | BSD-3-Clause | ref only. On Windows (WDDM) per-process figures are often unavailable (not verified here), so take whole-GPU delta per task as HIVE already does. | |
| AgentBudget (110 stars, pushed 2026-10-01): hard dollar cap per session, circuit breaker, ledger | github.com/AgentBudget/agentbudget, `agentbudget/budget.py`, `circuit_breaker.py` | Apache-2.0 | ref only (HIVE's policy is more complete and local-first) | |
| llama-swap, model swapping proxy with TTL and groups (6.4k stars, pushed 2026-12-08) | github.com/mostlygeek/llama-swap, `config.example.yaml` | MIT | ref (only if we leave LM Studio) | |
| LM Studio CLI `lms ls/ps/load/unload --json` (5.5k stars) | github.com/lmstudio-ai/lms | MIT | copy as the loader | HIVE already wraps the SDK |

## P1-10 / P1-11: role-specific context packets; unified approval classes

| Candidate | Where | License | Fit | Still missing after reuse |
|---|---|---|---|---|
| Task packet compiler with token cap, spill to memory | `task_packet.TaskPacketCompiler.compile(max_tokens=...)`, `_spill_to_memory` | own | copy | A `role` argument that picks sources |
| Per-role token limits and tool/path grants | `configs/roles.yaml` (`max_input_tokens`, `allowed_tools`) | own | **adapt**: pass the role's cap into `compile` | Write the cap that was applied into the ledger |
| Instruction/skill source resolution | `context_sources.resolve_instructions`, `task_context.configure`, `configs/agent_context_policy.yaml` | own | copy | "Relevant skill cards only" filter (depends on P2-2) |
| Default-deny scoped R0..R3 policy | `pantheon_policy.py`, `decision_gateway.py`, `checkpoint_manager.py` (explicit approval boolean), `task_control` | own | **adapt**: map R-levels onto the four classes (destructive / external deploy / sensitive / overspend) | The enum, one function `approval_class(action)`, and R2/R3 proof |
| OpenAI Codex approval modes (137k stars) | github.com/openai/codex | Apache-2.0 | ref only | |
| OPA (12.6k) / Cedar (1.9k) policy engines | github.com/open-policy-agent/opa, github.com/cedar-policy/cedar | Apache-2.0 | ref only; overkill for four classes | |

## P2-1: `hive footprint` (per tier, project, cache, model sizes, plus delta)

| Candidate | Where | License | Fit | Still missing after reuse |
|---|---|---|---|---|
| Bounded size walk, free space, volume id | `disk_admission.tree_bytes/free_bytes/volume_id/summary` | own | **copy** | The CLI and the tier map |
| Tier names, caps, current sizes (MODELS/CACHE/COLD/HOT/SLACK, measured weights) | `build/build-path-20261208/budgets.yaml`, `machine-baseline.json`, `app-inventory.md` | own | copy as config | Note: both drives are below the 15% reserve, so every cap computes to 0 until space is freed |
| Hugging Face cache scan with size per repo/revision and last-accessed (`hf_cache` is 19.7 GiB) | `huggingface_hub/utils/_cache_manager.py::scan_cache_dir`, `HFCacheInfo` (4.1k stars, pushed 2026-12-08) | Apache-2.0 | adapt (use `scan_cache_dir` if the package is already installed; otherwise re-implement the walk with `tree_bytes`) | |
| LM Studio model list with sizes | `lms ls --json` | MIT | copy | |
| Delta | previous snapshot JSON (compare two dicts) | | | a ~20-line diff |

## P2-2 / P2-5: skill card format, lint, size cap; de-index on archive; card-only search

| Candidate | Where | License | Fit | Still missing after reuse |
|---|---|---|---|---|
| Skill validator: frontmatter parse, name <= 64, description <= 1024, compatibility <= 500 | github.com/agentskills/agentskills, `skills-ref/src/skills_ref/validator.py`, `parser.py` (28k stars, pushed 2026-11-04) | Apache-2.0 | **adapt** (or call `skills-ref validate`) | Our §6.5 fields (pitfalls, commands, model, archive pointer, measured costs), body-size cap |
| Ian's own skill catalog tooling: `metadata`, `concise`, `trim`, `missing_links`, `route` | `D:/Tools/studio-brain/catalog.py` | own | **adapt** (link check and description trimming) | |
| Skill package validation, hash pins | `learning_skills.validate_package`, `definition_sha256`, `tests_sha256` | own | adapt (different artifact: executable skills, not the card) | |
| Composition recipes and retrieval | `compositions.py`, `skill_specialist.py`, `executable_skills.get_skill` | own | copy for retrieval | |
| De-index | `memory_store.py` has retrieval, but a grep for delete/remove/index/archive found no delete-by-key function | own | | A `deindex(card_id)` and a "search cards only" filter. Genuinely new, small. |

## P2-3 / §6.4 `hive graduate`: archive, SHA-256 manifest, verify, pointers, evict; resumable; nothing deleted before verified

| Candidate | Where | License | Fit | Still missing after reuse |
|---|---|---|---|---|
| **Dedup pack/verify/restore tool, 112 lines. `pack SRC OUT`, `verify SRC OUT` (every blob re-hashed, every source file matches the index), `restore OUT DEST [PREFIX]`, junctions recorded not followed. Used on 25 Nov: 29.2 GB, 321k files, sha256-verified.** | `C:/Archive/dedup_pack.py` (plus `finish_october_archive.py`) | own | **copy as-is** for steps 4 and 5 | Writing pointers; resume after interruption (I did not check whether a re-run of `pack` resumes) |
| Delete-only-after-verified pattern with dry-run, selftest, JSONL log | `D:/MOM Rig/mom-station/pipeline/scripts/sweep_posted_longforms.py::eligible/sweep/_selftest` | own | adapt for step 7 (evict) | |
| Quarantine-then-purge, allow-list roots, refuses while work is in flight | `maintenance.cleanup_dev(apply=False default)`, `_active_work`, `_referenced`, `_inside` | own | **copy** for step 7 | HOT workspace delete; hard rule "nothing deleted until step 5 passes" |
| File manifest with hashes | `scripts/export_snapshot.py::export_snapshot`; `model_registry.sha256_file/file_entries`; `acq_stage.tar_sha256`; `build/unified-v4-20261208/final-package-*/source-before.json` | own | copy | Sorting files into the four columns |
| Precondition receipt | `review_gate.py`, S05 verdict receipts | own | adapt (step 1) | Automated check inside graduate |
| Pointer file format: 3 lines `version`, `oid sha256:<hex>`, `size` | Git LFS spec, `docs/spec.md` in github.com/git-lfs/git-lfs (14.7k stars) | MIT (SPDX shows NOASSERTION; check the LICENSE file before copying text) | **copy the format** (idea, not code) | |
| restic (37.8k stars, pushed 2026-12-08): `backup`, `check --read-data`, `restore`, `forget --prune`, content-defined dedup, repo can be on D: or remote | github.com/restic/restic | BSD-2-Clause | alternative to dedup_pack if we want a maintained binary. One exe, no install of a runtime. Not installed here. | Pointers, graduation steps, resume is built in |
| Kopia (15k stars) | github.com/kopia/kopia | Apache-2.0 | alternative to restic | Same |
| DVC (16k stars): `.dvc` pointer files, `dvc pull` | github.com/treeverse/dvc, `dvc/repo/pull.py`, `gc.py` | Apache-2.0 | ref only. Uses MD5 by default, and the plan wants SHA-256. | |
| rclone `copy/check` (61k stars, MIT): push COLD to Drive/S3 | github.com/rclone/rclone | MIT | ref for P2-10 (Drive is full per 24 Nov notes) | |

Verdict: steps 4, 5, 7 are mostly copy. Steps 1, 3, 6, 8, 9, 10 and the resumable state file are the new orchestration. About 150–250 lines of glue, not an archive engine.

## P2-4 `hive rehydrate`: pointer re-download, hash verify, smoke test

| Candidate | Where | License | Fit | Still missing after reuse |
|---|---|---|---|---|
| Restore from the pack, with optional prefix | `C:/Archive/dedup_pack.py::restore` + `verify` | own | **copy** | |
| Verify a model/base against a recorded hash | `model_registry.py::verify_base/verify_adapter_dir/sha256_file` | own | copy | |
| Verified download by etag sha256 and resume | `huggingface_hub/file_download.py` (etag is a sha256 for LFS files; `expected_size`, resume) | Apache-2.0 | ref (use `hf_hub_download` if the package is present) | |
| Model fetch by name | `ollama pull` (digest-checked), LM Studio download | MIT (ollama) | ref | Pointer = model id + revision + sha256 stored on disk |
| Smoke test | each project's existing test command (`tests/`, `code_verifier.py`, `code_mission.py`) | own | adapt | Which command per project goes in the recipe manifest |

## P2-6 / P2-7 / P2-8 / P2-10: cache cap and LRU; research cap; model delete-and-pointer; COLD tier policy

| Candidate | Where | License | Fit | Still missing after reuse |
|---|---|---|---|---|
| Cache cap with LRU (a database cache, `size_limit` and `'least-recently-used'`) | github.com/grantjenks/python-diskcache, `diskcache/core.py` (2.9k stars, last push 2024-08, so stale) | Apache-2.0 (LICENSE file; API shows NOASSERTION) | ref only. It evicts its own SQLite store, not arbitrary directories like Gradle/pnpm. | Our own cap: sort by atime, delete until under the cap, about 30 lines using `tree_bytes` and the `cleanup_dev` rules |
| HF cache LRU-style delete (`last_accessed`, `delete_revisions(...).execute()`, reports freed size) | `huggingface_hub/utils/_cache_manager.py` | Apache-2.0 | **copy/adapt** for the `hf_cache` (19.7 GiB) | |
| Reversible quarantine of unreferenced artifacts and temp files, 7-day purge | `maintenance.cleanup_dev`, `cleanup_unit` | own | copy | Cache dirs, cap, fill-to-cap test |
| Research size limits and staging refusal | `acq_stage.py` (`WHEELHOUSE_TOO_LARGE`), `acquire.py` budgets | own | adapt | Per-project `research/` cap and pointer replacement (reuse the LFS-style pointer above) |
| Model inventory and removal | `lms ls --json`; `model_registry.py::discover`; `configs/pantheon-model-catalog.json` | MIT / own | adapt | Delete-and-pointer, re-download + hash verify (see P2-4), scorecards |
| COLD policy | `budgets.yaml` `split_pct` (COLD 20%); rclone/restic as the destination | | | A founder decision (where COLD lives; D: is a nearly full HDD) |
| Open-source `du` tools (dust, dua, gdu) | not checked | | skip | `tree_bytes` already does the job |

## P2-9: verified off-machine push of source

| Candidate | Where | License | Fit | Still missing after reuse |
|---|---|---|---|---|
| Private GitHub remote with matching hash | `origin = https://github.com/ianmyersrocks97/hive-ai.git` (private). Checked 8 Dec: `git rev-parse build/prototype` = `git ls-remote origin refs/heads/build/prototype` = `eecc1764013d065d16c315196038ae483842ef23`. | stock git, `gh` | **copy: already met for committed source** | A tiny script that runs this comparison for each repo/branch and writes a receipt. LIBRARY and assets (large files) are not covered: use restic/rclone or Git LFS for those. A founder decision for what counts as "off-machine" remains. |

---

## Ranked: copy now

1. `C:/Archive/dedup_pack.py` for graduate steps 4–5 and rehydrate restore (own code, already verified on 29 GB).
2. `usage_ledger.UsageLedger` as the writer for the 27-field ledger and the intervention log (P1-6/7).
3. `context_policy` + `work_orders._park` + `budgets.yaml` defaults as the one per-task budget (P1-4). Only the glue object is new.
4. `roles.py` / `roles.yaml`: drop `tests/**` from the builder and add the model-differs check (P1-5).
5. `hive_recovery_pressure.py` kill step + `test_supervisor.py` real-kill test + `Register-HiveSupervisor.ps1` for the P1 gate script.
6. `disk_admission.tree_bytes/free_bytes` + `budgets.yaml` for `hive footprint`; `huggingface_hub` `scan_cache_dir` for the model cache if the package is present.
7. `agentskills/skills-ref` validator (Apache-2.0) + `studio-brain/catalog.py` for card lint.
8. `maintenance.cleanup_dev` rules + `sweep_posted_longforms.py` pattern for evict (step 7).
9. Git LFS pointer format for pointers (P2-3, P2-7, P2-8).
10. P2-9 `git ls-remote` hash match (already true for `eecc176`).

## Where nothing reusable exists (only these justify new code)

- Five-task kill + reboot driver script and the reboot receipt (the pieces exist; the driver does not). The reboot also needs the AtStartup/auto-logon fix.
- Generic per-task workspace with production and frozen paths made unwritable, plus the failing-write test. Best open-source candidate is sandbox-runtime (needs admin and a trial); the fallback is `git worktree` + `icacls /deny`.
- The `TaskBudget` object and the written diagnosis builder.
- `approval_class()` enum over the existing R0–R3 policy.
- `hive graduate` orchestration (steps 1, 3, 6, 8, 9, 10) with a resumable state file, and `hive rehydrate` pointer-to-recipe logic.
- De-index / card-only search in `memory_store`.
- Cache LRU for arbitrary directories (small).

## Cautions

- AGPL: claude-squad. Do not copy.
- Both drives are below the 15% reserve (`budgets.yaml` status `blocked_reserve_breached`). P2 pressure tests (W-1, W-9, W-5) cannot run honestly until space is freed.
- sandbox-runtime on Windows creates a local user and WFP network filters (admin required). That is an external, hard-to-reverse system change, so it needs Ian's go.
- Not verified: whether `dedup_pack.py pack` resumes after an interruption; whether pynvml returns per-process VRAM on this Windows driver; WinSW fit.
