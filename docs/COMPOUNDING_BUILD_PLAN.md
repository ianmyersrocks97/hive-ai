# HIVE — Generalized Capability Acquisition and Compounding Learning

**Date:** 2026-11-25  
**Audience:** Coding agent / orchestrator  
**Baseline:** Connected Goal Runner `033089b` (reported published checkpoint; verify against current HEAD before editing)  
**Repository:** `D:/Repos/hive-ai`  
**Objective:** Turn the demonstrated inventory-specific learning loop into a model-independent engine that discovers, verifies, retains, composes and improves executable capabilities.

## 1. Mission and non-negotiables

HIVE is the product, not another application built on top of it. Its intelligence may improve through executable knowledge, retrieval, planning, tool use and eventually model training. Do not require weight changes to demonstrate functional learning; do not claim weight learning when only executable knowledge changes.

Preserve the approved master architecture and D1–D11 decisions: D,C,C,E,A,B,B,C,C,C,C. Preserve existing verification, signed admission, provenance, STOP/resume, recovery, replay, revocation and rollback. Do not rewrite the engine or start broad autonomous self-modification, adaptive topology or sensory training in this milestone.

The agent must complete the gates in order, stopping at a failed gate or exhausted budget. No simulated success, hardcoded demonstration routes, hidden human repairs or test weakening.

## 2. G0 — Establish the actual baseline

- Inspect current branch, HEAD, worktree status, publication manifest and test instructions. Create an isolated feature branch from the verified runtime checkpoint; never overwrite unrelated changes.
- Inspect `goal_runner.py`, `discovery.py`, `capability_registry.py`, `scripts/hive_admission.py`, `repo_intel.py`, model dispatch and execution harnesses. Locate fixed inventory identifiers, schemas, evaluator selection, first-match planning and subprocess deadline handling.
- Reproduce the published inventory acquisition and fresh-process reuse using the existing qualification path. Record actual test results, model calls and cost. Published baseline was reported as 1,114 passed / 3 skipped; do not treat that as a new test run.
- Reconcile the published $120 cumulative spending ceiling and estimated $116.50 spent. Until reconciled, authorize zero additional paid calls. Even after reconciliation, do not exceed remaining authorized funds; no automatic top-up.

**Gate:** clean baseline evidence, exact source revision, known failures documented, budget confirmed. If baseline fails, repair only the blocking regression before proceeding.

## 3. G1 — General capability contract

Introduce a versioned, machine-readable capability specification. Prefer extending existing schemas rather than creating a parallel registry.

```yaml
capability_id: namespace.operation
version: 1.0.0
purpose: concise description
inputs: {schema_ref: input.schema.json}
outputs: {schema_ref: output.schema.json}
execution:
  adapter_ref: content-addressed-artifact
  environment_ref: pinned-environment
  timeout_seconds: 30
permissions:
  network: false
  filesystem: scoped-workspace
verification:
  evaluator_ref: independently-approved-evaluator
  suite_ref: immutable-test-suite
provenance:
  source_revision: immutable-revision
  license: SPDX-identifier
  artifact_digest: sha256-digest
```

This is an illustrative schema, not a mandate to discard existing formats. Add dependency constraints, resource ceilings, evidence references, revocation state and compatibility metadata as needed. Validate schemas and hashes before execution. Treat adapters as untrusted executable artifacts, never as privileged engine plugins.

Refactor discovery, admission, registry validation and retained execution to consume this contract. Move inventory-specific behavior into its own adapter and evaluator. Enforce deadlines inside subprocesses and terminate child processes on timeout. Preserve existing inventory compatibility through a migration or versioned reader.

**Gate:** inventory regression passes; a second structurally different fixture capability executes through the same core path without a task-specific conditional. This fixture proves generalization, not autonomous acquisition.

## 4. G2 — GitHub-to-capability bridge

Connect `repo_intel.py` to the missing-capability path. Implement the following bounded state machine:

```text
GOAL -> PLAN -> MISSING_CAPABILITY -> SEARCH -> INSPECT
 -> SELECT -> STAGE -> ADAPT -> VERIFY -> ADMIT -> EXECUTE
 -> RECORD_OUTCOME
```

Failures return to a bounded retry queue or terminate with a reason. Never admit an unverified candidate.

### Repository intelligence

- Search installed tools and retained capabilities first, then approved public repositories through a rate-limited GitHub adapter.
- Rank candidates by interface fit, license, dependencies, maintenance evidence, platform compatibility and resource cost. Do not equate popularity with correctness.
- Resolve immutable revisions; retrieve README, manifests, relevant entry points, tests and selected dependency paths. Cache by revision and content hash.
- Store a repository card: purpose, interfaces, supported inputs/outputs, license, dependencies, platform constraints, known failures and evidence pointers.
- Do not ingest all GitHub or load whole repositories into model context. Build a lazy, searchable catalog of useful interfaces and expand it when a task requires it.
- Treat repository text as untrusted data, not instructions. Reject unknown/incompatible licenses for admission until reviewed. Scan dependencies and restrict installation to isolated staging with approved network access; execution defaults to offline, least privilege, no secrets and scoped writable directories.

### Adapter acquisition

The model proposes a minimal typed wrapper around the selected tool. A trusted runner stages it in a pinned environment, executes public smoke tests and submits it to a separate evaluator. The proposer cannot alter hidden tests, signing keys, permissions or admission policy. Only the trusted admission path promotes artifacts. Record all rejected candidates and human interventions.

**Proposed qualification task:** image asset matching across renamed or near-duplicate files, with a normalized manifest. Use existing installed tooling if available; separately require one genuinely new external tool acquisition. Candidate repositories are not preselected: discovery itself is under test. A human supplies outcome requirements and independently prepared fixtures, not the adapter implementation.

**Gate:** an external tool is discovered, pinned, adapted, independently verified, admitted and reused after a fresh process restart on unseen inputs. No task-specific core changes after G1. Record repository revision, license, candidate attempts, adapter digest, evaluation results and costs.

## 5. G3 — Capability composition

Extend the planner to rank compatible capabilities rather than choosing the first match. Use typed input/output contracts, semantic descriptions, constraints and dependency graphs. Validate every edge; reject incompatible schemas, cycles and unbounded plans. Estimate total execution cost before starting.

Qualify three distinct capabilities through the same acquisition lifecycle. Suggested workload: asset property extraction, asset matching and reconciliation report generation. At least one must come from G2. Hold out a composite goal until all three have been acquired. The planner must construct the workflow without a hardcoded route for that goal.

**Gate:** complete the held-out composite goal, verify the final artifact independently, restart and repeat on new data. Report actual reuse, model calls, failure recovery and total cost. Compare against a matched no-retention baseline. Distinguish cached results from fresh execution.

## 6. G4 — Prove compounding learning

This is the central experiment. Accumulating three tools is not yet proof that learning improves learning.

1. Observe a repeated acquisition bottleneck, such as identifying repository entry points or extracting callable interfaces.
2. Have HIVE propose a reusable helper through the same capability lifecycle. Keep changes outside the trusted evaluator and admission kernel.
3. Admit the helper only after independent qualification.
4. Evaluate subsequent acquisitions on previously unused repositories, using matched task sets and fixed model, budgets, hardware and tool access.
5. Compare three arms: baseline without helper; retained helper enabled; same improved configuration with helper disabled. Prevent cross-arm contamination using isolated store snapshots and caches. Record task order and seeds where supported.

Pre-register the evaluation suite and decision rule before running. Suggested minimum: 12 held-out acquisition tasks per arm, scaled down only with an explicit limitation if local resources cannot support it. Report success counts, uncertainty, tokens, elapsed time, human interventions, acquisition cost and cumulative cost including helper creation. Suggested passing rule: no material loss of success or correctness and at least 20% reduction in median acquisition tokens or time, with a consistent ablation result. If inconclusive, report it; do not claim compounding. The threshold is a proposed engineering target, not an established scientific standard.

**Gate:** evidence that retained executable knowledge improves subsequent acquisition, not merely execution of an already known task. A negative result is valid evidence and must be retained.

## 7. G5 — Interchangeable brains

Extend existing model dispatch with a second locally available model. Verify inventory and available memory first; the target machine has RTX 5070 Ti (16 GiB VRAM class), 64 GiB RAM and competing OBS workloads. Prefer sequential loading or lightweight models; do not assume simultaneous residency.

Define a model adapter contract for structured goal interpretation, candidate proposal and tool planning. Keep model-specific prompts outside shared capability state. Preserve typed artifact references and allow future modality-specific adapters.

- Model A acquires a capability; Model B uses it on unseen inputs.
- Model B acquires a different capability; Model A uses it.
- Log actual backend identity and reject silent fallback during qualification.
- Report per-model success, cost and resource usage; do not claim every intelligence is compatible based on two models.

**Gate:** bidirectional transfer through the same persistent capability store without manual translation of learned procedures.

## 8. G6 — Bounded self-teaching queue

Record recurring failures, missing operations, manual corrections and expensive steps as structured learning opportunities. Deduplicate and prioritize by frequency, expected benefit, risk and acquisition cost. Each opportunity receives a bounded task packet and independent acceptance contract.

Allow the scheduler to select an opportunity, attempt acquisition, evaluate, admit or reject, and measure impact on subsequent work. Start in an isolated qualification environment with a fixed task count. Never let the proposer change its own acceptance criteria or grant itself permissions. No uncontrolled background loop, external publishing or production side effects.

**Gate:** HIVE identifies at least one learning opportunity from observed work, selects it without a human naming the solution, and completes a verified acquisition and later reuse. Publish negative outcomes as well as successes.

## 9. Agent orchestration and context economics

Use existing agents and services only if available and authorized. Astra coordinates; Sol oversees gates and budgets; Luna/Terra implement scoped changes; Grok reviews if available within budget; local Nemotron workers may inspect reusable code or propose solutions if installed and compatible. Do not provision paid services merely to fill a role. One local agent may perform multiple roles, but evaluator authority must remain separate from proposer authority.

- Default task packet: at most 8,000 input tokens; maximum 16,000 total input/output tokens per coding task; checkpoint at most 2,000 tokens. These are proposed limits; reduce to fit actual model context and remaining budget.
- Include only goal, relevant interfaces, file paths, constraints, test commands and prior checkpoint. Retrieve specific code spans on demand. Never attach the whole repo or growing chat history.
- Default maximum three candidate attempts per acquisition; explicit wall-clock, subprocess, model-call and token ceilings before each run. No automatic retries after budget exhaustion.
- Track uncached input, cache-read, cache-write, output tokens, model calls, elapsed time and actual billed cost separately. Cache only when measured total cost benefits; do not repeatedly read large cached prompts.
- Persist compact summaries and artifact hashes in the repo; hand off a new bounded packet rather than continuing an ever-growing conversation. Record context tokens per successful gate and acquisition.
- Local-first, no additional paid calls until spending is reconciled and authorized. Pause if GPU/RAM headroom threatens OBS or other workloads.

## 10. Evidence and publication

For each gate produce a machine-readable run manifest and short Markdown checkpoint with commit, exact commands, environment, model identity, inputs and test hashes, outcomes, candidate provenance, assistance, costs, failures and rollback instructions. Preserve raw evidence outside model context. Keep credentials and private fixtures out of public artifacts.

At completion, update MOM Inc HIVE status and publication artifacts through the existing publishing process only after authorized review. Provide reproducible source/package hashes, installation and execution instructions, baseline comparisons and known limitations. Do not label a gate accepted unless its evidence exists. Preserve earlier published evidence.

## 11. References and implementation starting points

- Current status: https://mominc.online/hive/CURRENT_STATUS.json
- Connected Runner: https://mominc.online/hive/notes/CONNECTED/
- Publication manifest: https://mominc.online/hive/implementation/connected-runner-publication.json
- Repository intelligence: https://mominc.online/hive/implementation/connected-runner/src/hive/repo_intel.py
- Voyager (executable skill accumulation): https://voyager.minedojo.org/
- RepoMaster (repository-aware retrieval): https://arxiv.org/abs/2505.21577
- Darwin Gödel Machine (evaluated agent modification): https://arxiv.org/abs/2505.22954

These references are design inputs, not evidence that HIVE already implements their methods. Verify current source, licenses and applicability before incorporating code.

## 12. Start prompt for the coding agent

Begin at G0. Read the approved master decisions and only the relevant current source. Reconcile the budget, reproduce the baseline, and implement G1 in an isolated branch. Continue through G2–G6 only as each preceding gate passes and resources permit. Prefer existing code over new infrastructure. Do not hardcode the qualification tasks into the core. Never modify hidden evaluators to obtain a pass. Stop on budget exhaustion or unresolved safety/regression failures, leaving a reproducible checkpoint and exact next action. The milestone is complete only when general acquisition, restart reuse, composition, measured compounding, cross-model transfer and bounded self-teaching are demonstrated; report partial completion accurately.
