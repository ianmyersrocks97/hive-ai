# HIVE — Four-Hour Autonomous Engine Build & Pressure Test

**Date:** 2026-12-04  
**Audience:** HIVE coordinating agent, implementation workers, Claude reviewers  
**Execution intent:** Approximately four hours of productive local implementation, integration, live workload, fault injection, repair, and retesting.  
**Mode:** Build first, operate continuously, improve from measured failures.

## 1. Superseding execution directive

This directive supersedes conflicting development-control provisions in the previous engine execution brief (§2), amendment (§10), and any inherited child-agent instructions. Retain their technical objectives and legitimate safety requirements. Do not retain their artificial execution restrictions.

The most recent visible report identified `cmp`, branch `build/prototype`, commit `0c1dfbb`, and reported 15.19M previous development tokens plus 556K during preparation. It explicitly stated that no engine work or workers were launched in that preparation. Treat these as reported facts, not independently verified repository state or billing totals. Locate `ENGINE_BUILD_RESULT.md`, the preceding brief and amendment, and the real repository/worktree before implementing. The expected HIVE repository is `D:/Repos/hive-ai`; verify rather than assume it is the active checkout. Preserve work already completed since the screenshot.

- Remove the inherited development-token caps, 24,000 HIVE runtime-token cap (as an artificial campaign budget), 90-minute limit, and eight-dispatch limit. Preserve actual model context-window constraints and provider/platform limits. Do not replace the old caps with new arbitrary stopgaps.
- Approximately four hours is a planning target, not a hard kill timer or mandatory approval checkpoint. Aim to deliver a working integrated system and a substantive pressure-test record by that point. Report unfinished work accurately; leave a clean resumable state rather than idling, abandoning a repair, or pretending to have passed.
- Continue autonomously through ordinary coding, worker dispatch, integration, debugging, testing, and safe local experiments. Checkpoints are progress records, recovery snapshots, and evidence; they are not permission gates.
- Preserve the existing $0-extra-spend constraint: do not initiate newly billable API calls, subscriptions, model purchases, or other charges. Use available local inference and already-authorized agent capacity; if Claude or another external reviewer would incur extra charges, use an available authorized local reviewer and identify the substitution. Existing provider costs, if any, must still be tracked.
- Do not delete unrelated user files, retire production services, overwrite unrelated dirty worktrees, publish artifacts, or alter live MOM Inc deployments. Test in isolated local staging. Never grant broader credentials or bypass external safety controls.
- Read only task-relevant context. Give workers role-specific packets and retrieve source slices as needed. Use rolling summaries, evidence paths, and handoffs; do not repeatedly ingest entire repositories, chat transcripts, or agent histories.
- Record actual input/output/cache-read/cache-write token usage and costs when available; retain provider request IDs and source counters. Distinguish measured, estimated, and unavailable values. Cache accounting differs across providers: do not add cache tokens to totals that already include them. Historical totals are telemetry, not a reason to stop development.

## 2. Mission and completion standard

Build a cohesive HIVE engine capable of receiving a real task, assigning it to available specialists, operating on local files and tools, independently verifying the result, capturing usable learning, and resuming after a restart. Prove the whole loop on the user's actual workstation, not merely in mocks or a synthetic benchmark.

The unit of intelligence for this campaign is one **verified useful result plus reusable learning**: a task enters, HIVE produces an artifact or source change, objective checks verify it, memory captures a replayable lesson, and a later related task tests whether that lesson improves performance. This is an operational definition for the campaign, not a claim of human-equivalent intelligence or a proof that HIVE can indefinitely improve itself.

Use the current orchestrator, model gateway, durable store, accounting, and tool adapters as the foundation. Consolidate duplicated functionality where it is safe and useful. Do not create a parallel agent framework, second memory database, or additional permanent service merely to pass a test. Prefer capabilities already installed and working on the workstation. The hardware target is the user's RTX 5070 Ti (16 GiB VRAM class) and 64 GiB DDR4 RAM; leave headroom for existing desktop workloads and OBS if active.

## 3. Responsibilities and parallel dispatch

| Role | Responsibility | Working rule |
|---|---|---|
| Astra / available coordinating agent | Own integration, task queue, dependencies, evidence and repair prioritization | Keep the full system moving; dispatch independent work in parallel where available |
| Sol overseers / diagnostic workers | Inspect existing code, logs, dependency graph, model lifecycle and bottlenecks | Give actionable findings with file locations and reproduction steps |
| Claude Opus / equivalent authorized architecture reviewer | Resolve conflicting implementation choices, review cross-component interfaces and final integration | Reuse existing structures; do not become a routine approval gate |
| Claude reviewers / independent checkers | Reproduce failures, review code, verify artifacts and rerun relevant tests | Report PASS/PARTIAL/FAIL with evidence; use separate worker/context when possible |
| Luna / Terra / lower-tier coding workers | Implement changes, adapters, tests, telemetry, documentation and repairs | Small coherent patches; worktree isolation for competing changes |
| Nemotron / available problem solver | Diagnose stubborn failures, identify alternative implementations and evaluate regressions | Return concrete hypotheses and reproducible experiments |
| Local HIVE specialists via existing router | Execute live tasks, retrieve memory, generate candidates, exercise model switching and learning | Use real local inference where feasible; record actual backend and model identity |

These are role assignments, not instructions to invent unavailable agent identities or services. Coordinator maps them onto actually available agents. A checker may trigger another repair/retest automatically; independent final checks must not be represented as independent if the same agent performed both roles. Coordinate ownership of shared files and integrate only compatible patches. Keep useful work running when one worker or model is unavailable.

## 4. Four-hour campaign schedule

The following is a target allocation (240 minutes total), not a series of stop gates. Parallel work and shifting time between phases are encouraged. If baseline reconciliation is quick, start the actual work early. If a hard dependency fails, keep other useful branches moving while repairing it.

| Elapsed | Primary work | Target outcome |
|---|---|---|
| 00:00–00:20 (20 min) | Reconcile policy, source, live processes, hardware, model inventory; capture a baseline | Real tasks dispatched; repository identity and failure evidence recorded |
| 00:20–01:15 (55 min) | Implement missing vertical-slice components; run first genuine useful task | Integrated job → execution → verification → memory → result path |
| 01:15–02:05 (50 min) | Model lifecycle optimization, parallel specialists, persistence and learning integration | Measured switching, recoverable jobs, a real reusable lesson |
| 02:05–03:30 (85 min) | Continuous pressure testing, automatic repair and regression loops | Real work under load, reproducible failures, measured recovery and improvements |
| 03:30–04:00 (30 min) | Independent acceptance, restart, comparison and handoff | Runnable candidate, artifacts, benchmark ledger and prioritized unresolved issues |

### Phase A — Start actual execution

1. Resolve the active worktree, branch, HEAD, dirty state, relevant instructions, run commands, dependencies and installed runtime/model backends. Capture a baseline without rewriting history.
2. Find the current entry point, model gateway, scheduler, persistence, memory interfaces, verifier, operator interface, and adaptation hooks. Identify which are functional, incomplete, disconnected or duplicated.
3. Capture hardware telemetry (GPU/CPU memory, free disk space, active processes and GPU utilization) and one baseline ordinary job. Use a real task in isolated staging. Record wall clock, errors, model calls, queue time and artifacts.
4. Start the engineering and verification workers on the highest-impact missing links. Do not spend the first phase producing a research report instead of launching actual work.

### Phase B — Finish the complete functional engine

Extend the existing software in this order of dependency; run component smoke tests as you implement. Broad final acceptance comes after the components are connected.

| Component | Required behavior |
|---|---|
| Observer | Receives objective, job state, telemetry and verification results; notices stalled or failed work; selects recovery or rework; keeps provenance. Implement as testable software policy, not claims of consciousness. |
| Mind | Routes work to existing local specialists, retrieves relevant knowledge, selects tools, compares candidate answers where beneficial and proposes changes. |
| Body | Executes allowed file/tool/code operations in staging, collects output and returns structured evidence. |
| Job lifecycle | Durable job IDs, queued/running/retrying/completed/failed state, timeout handling for individual hung operations, deduplication and idempotent or explicitly recoverable side effects. |
| Verifier | Checks the artifact or task against explicit requirements with executable checks where possible; independently rejects incorrect outputs; sends failures back into repair. |
| Memory and skill capture | Stores source references, exact useful procedure, inputs, output checks and known failure cases. Later jobs can retrieve and execute the skill through the normal engine. |
| Recovery | Survives worker termination and service restart without falsely marking incomplete work complete or duplicating committed outputs. |
| Adaptation | Uses measured evidence to adjust routing or skills with versioned changes and rollback. Candidate weights/adapters, where available, remain in shadow evaluation until evidence supports promotion. |
| Idle maintenance | Executes useful low-priority local cleanup, memory compaction, skill validation and learning when resources are free; yields to real jobs; no destructive cleanup. |
| Operator integration | Exposes real queue state, worker health, resource pressure, activity, verified results and actionable failure reasons through the existing interface or CLI. |

Functional chain:

```text
Task → Observer → Mind/router → Body/tools → Artifact
             ↑                                ↓
             └── repair ← independent verifier ┘
                              ↓ pass
                    durable result + memory
                              ↓
                  related task / transfer test
```

Keep one integrated pipeline and deliver an actual artifact early. Suitable examples: an editable source change with reproducible tests, an owned MOM Inc asset transformation, or an existing local workflow with a real useful output. No production deployment is required. Do not substitute a canned demo or mock response and report it as genuine work.

### Phase C — Model lifecycle, intelligence and learning

Instrument the real installed backend before trying to optimize it. Use monotonic timestamps and explicit synchronization where relevant. Distinguish model file reads, deserialization, CPU-to-GPU transfer, initialization, context prefill, first token, generation, cleanup and actual memory reclamation. Report cold and warm measurements separately.

Run the available cases:

- Same model reused with fresh context versus retained compatible cache; different model unload/reload; alternating small specialists with a warm resident set; concurrent small-model inference when it fits. Verify whether execution is actually concurrent or serialized by the backend.
- Where supported, reuse a single base model and switch compatible LoRA/adapter deltas; compare with full model replacement. Record adapter bytes, transfer latency, activation/deactivation time, correctness, and actual VRAM behavior. Never assume arbitrary full-weight differences can be swapped cheaply or that cached KV remains valid when effective weights change.
- Evaluate existing quantized small models and specialist combinations on the same task families. Compare individual models, selective multi-model collaboration, and an incumbent. If multilingual or masked/ad-lib variants are already implemented, compare them on identical cases with equivalent evaluation; do not build a large experimental subsystem just for this campaign.
- Capture at least one useful skill from a genuine job and test it on an unseen related task. Compare memory-enabled against no-memory/previous-policy behavior, not just replay of the original example.
- If an existing local trainable specialist and tooling are functional, perform one small controlled adapter-training experiment on eligible local data, load it in shadow mode and compare on untouched held-out examples. Verify no regression before promotion. If not feasible, integrate the closest real path and clearly distinguish skill/routing updates from actual weight learning. Do not call a memory write training.

Keep an incumbent version and an auditable record of candidate changes. No arbitrary development or runtime campaign token cap is to block this work. Manage physical memory and individual-operation timeouts so that hung or oversized jobs do not take down the machine.

## 5. Live pressure-test matrix

Run these through the normal HIVE engine, not a separate toy runner. Existing unit tests and synthetic tests are useful regression checks but do not replace genuine end-to-end acceptance. Use a repeatable workload mix; add harder unseen examples as faults are repaired. Begin at ordinary load, increase offered load gradually, and measure throughput and tail latency. Do not force exhaustion of the workstation merely to produce a crash.

| ID | Pressure test | Evidence / acceptance behavior |
|---|---|---|
| P01 | Real source or artifact task | Useful local output passes explicit tests and can be reopened/executed |
| P02 | Several independent real jobs queued together | Jobs complete or return explicit failures; no silent loss or starvation |
| P03 | Sustained mixed workload: coding, retrieval, reasoning, file tools | Track completed verified jobs/hour, queue depth, wait times, throughput and errors |
| P04 | Cold/warm model load and alternating specialists | Record load/unload phases and memory reclaimed; no stale model identity |
| P05 | Shared-base adapter switching, if backend supports it | Correct adapter used on each job; compare against full reload with synchronized measurements |
| P06 | Gradual VRAM/RAM contention; active desktop workload if present | Router queues, falls back or sheds work safely; desktop remains responsive; no uncontrolled OOM loop |
| P07 | Kill one designated HIVE worker during a staging job | Job is retried/recovered or explicitly failed; no orphaned or duplicate committed output |
| P08 | Restart HIVE services while staging jobs exist | Durable job states, verified outputs and memories restored; no corrupted state |
| P09 | Hung tool, unavailable model, invalid response | Individual operation times out, is diagnosed and rerouted/repaired without halting other jobs |
| P10 | Missing or malformed source/input, conflicting file edits | Explicit error or safe repair; no invented output or unrelated overwrite |
| P11 | Inject a plausible but wrong answer/artifact | Independent verifier detects error and repair loop produces checked output or honest failure |
| P12 | Conflicting specialist answers | Selection is evidence-based; record candidates, arbitration and cost/quality relative to incumbent |
| P13 | Long context, irrelevant retrieval and repeated similar tasks | Measure useful context, duplicate retrieval, cache usage and memory growth; no blind context flooding |
| P14 | Reuse a newly learned skill on unseen related tasks | Transfer is objectively scored against previous-policy/no-memory baseline; record failures as well as gains |
| P15 | Unrelated task after learning or routing change | Detect regressions and roll back harmful candidate changes |
| P16 | Idle maintenance followed by incoming real work | Idle work yields promptly, preserves data and resumes appropriately |
| P17 | Repeated output-path request / duplicate job submission | Idempotent result or explicit versioned output; no accidental duplicate side effects |
| P18 | Repeated normal and fault-recovery cycles | Compare memory growth, resource reclamation, orphaned workers, latency drift and verified throughput |
| P19 | Operator view or CLI under load | Actual state visible; failures and retries explained; no fabricated success statuses |
| P20 | Integrated restart and unseen mixed workload | End-to-end completion receipt with independently verified artifacts and persistent learning |

Fault injection must target designated HIVE staging processes/files only. Avoid terminating OBS, system services, unrelated model sessions or production applications. Use genuine resource pressure with safe backpressure and an emergency recovery procedure, not arbitrary destructive actions.

### Continuous repair loop

```text
Dispatch real work → observe live telemetry → verify outputs
  → classify root cause → assign repair → implement in isolation
  → reproduce the failure → rerun affected regression checks
  → integrate compatible fix → increase or diversify pressure
  → record evidence → repeat
```

Prioritize data corruption, lost jobs, false success, broken recovery, repeated crashes, and verification failures above raw speed. Then address model switching, resource leaks, throughput, latency, context duplication and quality. Do not repeatedly run a failing case without a new hypothesis or corrective action. Maintain a separate set of untouched acceptance examples, and report if those examples are exposed during debugging. When fixing one area, run relevant regressions in parallel with unrelated work.

## 6. Measurement ledger and comparison

Capture baseline, candidate and final measurements using equivalent tasks and workload settings. Record sample counts, model/backend versions, hardware conditions and run identifiers. Compare medians and tail percentiles only where sufficient samples exist; otherwise report raw observations and uncertainty. Do not fabricate improvement targets as observed results.

| Metric | Baseline | Candidate | Final | Notes |
|---|---|---|---|---|
| Verified real task success rate (passed / attempted) | | | | Include failures and incomplete jobs |
| Verified completed jobs/hour | | | | Useful work, not merely responses |
| Job queue wait and end-to-end latency | | | | Median / tail where justified |
| Cold load / warm reuse / full switch / adapter switch | | | | Separate phase timings and backend support |
| First-token and generation throughput | | | | Same prompt class, comparable settings |
| Peak and post-job VRAM / RAM | | | | Include concurrent applications when active |
| Restart recovery and retry outcomes | | | | Lost / duplicate / recovered jobs |
| False acceptance and verifier rejection | | | | Correctness checks, adversarial cases |
| Reusable skills and held-out transfer score | | | | Paired comparison, no leakage |
| Training/adapter outcome, if performed | | | | Distinguish actual weight update from memory |
| Token usage and context efficiency | | | | Input, output, cache and actual cost with accounting semantics |
| Additional expenditure | | | | $0 authorized; report observed/unknown costs |

Recommended evidence record fields: timestamp, campaign/job/test ID, code commit, model and backend, workload, attempt, input/output artifact paths, verifier result, fault, repair commit, timings, resource samples, usage fields and final disposition. Use existing telemetry stores where possible; produce a portable export for the handoff.

## 7. Final acceptance and handoff

Independent checkers must run the final candidate through the real engine, including a restart, a genuine useful task not used for debugging, a related skill-transfer task, and a mixed-workload pressure test. Include all failures and unsupported cases. A passing unit-test suite alone is not sufficient. Do not mark the engine complete solely because the time target has elapsed.

Produce these Markdown handoff artifacts and supporting logs in the existing project evidence/report location (do not introduce an unnecessary competing documentation tree):

- `ENGINE_BUILD_RESULT.md` — update or preserve the prior result with a clearly distinguished new campaign section; exact state, branch/commit, changed paths, actual implemented capabilities, actual execution duration and remaining gaps.
- `HIVE_PRESSURE_TEST_RESULTS.md` — full test matrix, verdicts, measured resource/latency/correctness results, reproduction commands, baseline versus final comparisons and repair history.
- `HIVE_LEARNING_AND_MODEL_LIFECYCLE.md` — measured load/switch behavior, adapter support, routing/skill changes, held-out scores, training evidence if any, context/cache accounting and unresolved hypotheses.
- `HIVE_RESUME_HANDOFF.md` — runnable commands, current processes/queue, checkpoint locations, safe rollback, next highest-impact concrete repair tasks and unfinished work.
- Machine-readable telemetry export, genuine local output artifacts, regression logs, and source-control diffs/commits for changes within authorized scope. Do not push or deploy without preexisting authorization.

Use separate verdicts: **PASS / PARTIAL / FAIL / NOT RUN**. A capability is PASS only with direct evidence; unsupported backend operations and missing agents are not automatically failures of the whole engine, but must be identified explicitly. Separate implemented from exercised, exercised from verified, and verified from promoted. Leave the candidate in a documented operational or resumable state; do not leave runaway staging jobs or unnecessary GPU allocations.

## 8. Coordinator's immediate instruction

Start now. Reconcile the real checkout and supersede obsolete execution restrictions, then dispatch actual engineering and verification work. Build the complete integrated HIVE loop, put it under sustained pressure, repair what breaks and run it again. Use the four-hour target for productive engineering rather than four hours of preparatory analysis. Work continuously within the authorized local scope and existing spend restriction. Do not ask for routine approvals. Do not manufacture success, benchmark gains or self-learning claims.
