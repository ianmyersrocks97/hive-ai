# HIVE — Prototype-First Build Campaign

**Campaign:** M3–M5 consolidated into a working end-to-end prototype  
**Prepared:** 2026-11-26  
**Starting checkpoint:** Connected Goal Runner `033089b` (reported November 25, 2026)  
**Primary objective:** Deliver a usable, persistent, self-improving capability-acquisition runtime, not another architecture proposal.  
**Authorized planning ceiling:** **$240 cumulative project expenditure**, subject to reconciliation of the existing ledger.  
**Status:** Implementation brief and proposed acceptance criteria; nothing in this document represents newly executed tests.

---

## 0. Direct instruction to the coding agent

You are responsible for turning the existing HIVE Connected Goal Runner into a working prototype. Treat the current repository, passing tests, and published evidence as the starting point. Do not rebuild HIVE from scratch. Do not spend this campaign primarily on documentation, additional architecture, dashboards, or simulated demonstrations.

The prototype must accept an ordinary natural-language goal, inspect the available capabilities, identify a genuine missing capability, acquire or generate that capability, independently evaluate it, persist the accepted version, execute the user's requested workflow, and reuse the capability in later workflows without requiring the user to implement it manually. At least one capability must be acquired from a real, approved open-source source. At least one workflow must combine multiple previously acquired capabilities. A fresh process must be able to use the persistent registry without relying on the original conversation or model context.

**Optimize for the shortest path to a real, demonstrable product.** Use existing modules and tools first. An intelligent model is the controller; HIVE is the durable capability, evaluation, planning, execution, and learning infrastructure around that controller. The framework must work with different compatible model backends and must not depend on a particular provider for its core mechanics.

Do not claim the system is a self-improving general intelligence merely because these mechanisms work. The immediate deliverable is a verified prototype of persistent, controlled capability learning. Establishing broad compounding intelligence requires the separate benchmark campaign in this brief.

### Priority order

1. A working vertical slice on real inputs.
2. Reliable, generalized acquisition and persistence.
3. Real open-source acquisition and multi-capability composition.
4. Independent verification, safe execution, and rollback.
5. Measured improvements in quality, time, and inference cost.
6. Additional polish, extended benchmarks, and experimental features only after the prototype gates pass.

All mandatory safety boundaries remain in force from the first executable slice. Defer heavyweight optimization and research, not the basic sandbox, evaluation, provenance, and rollback controls.

---

## 1. Starting evidence and preflight

The previous published review identified the following results for Connected Goal Runner `033089b`:

- Natural-language goal interpretation and typed capability planning.
- Missing-capability detection and local-model generation of a candidate capability.
- Independent evaluation reported as 24/24.
- Signed capability admission, persistence across restart, and reuse without further model inference for the demonstrated execution.
- 1,114 passing regression tests and 3 skipped tests, as reported by the publication.
- No demonstrated superiority over the scripted baseline, and no established transferable learning advantage or neural-weight learning.
- Reported gaps in generalized admission, selection among multiple matching capabilities, and enforcement of resource limits during execution.

These are reported results, not independently rerun results. Confirm them against the actual checkout and current HEAD before implementation. If a later commit exists, reconcile its changes and use it as the baseline rather than reverting good work.

**Public evidence reference:** https://raw.githubusercontent.com/MomInc-MBS/mominc-mbs.github.io/main/hive/implementation/connected-runner-publication.json

### Preflight tasks

- Locate the actual HIVE checkout (expected historical location `D:/Repos/hive-ai`; verify current path, branch, remote, commit, and working tree). Preserve user changes and do not reset or overwrite the existing branch.
- Locate the current runner, planner, capability registry, admission policy, evaluators, signing mechanism, persistence layer, model adapter, cost ledger, and test harness. Map these to the work packages below before introducing new files.
- Read the current milestone documents and latest publication manifest. Verify whether each previously reported limitation is still present. Record exact file paths and symbols in a compact implementation map.
- Create an isolated build branch or worktree. Run the existing smoke tests and record an exact baseline. Run the full existing regression suite before the final release and earlier if feasible.
- Freeze the evaluation fixtures and baseline configurations before teaching the evolving instance. Record the initial registry snapshot and the model/provider/version settings.
- Inspect the current spend ledger; reconcile any cost accrued after the previous report. Never assume a ChatGPT usage allowance is equivalent to API credits.
- Verify the existing local toolchain and model availability. Prefer the installed tools, not newly downloaded replacements, unless an existing capability demonstrably fails.

**Preflight evidence:** one concise checkpoint containing commit, baseline tests, existing limitations, budget remaining, hardware checks, and the implementation map. If the published checkpoint cannot be reproduced, repair only the blockers necessary for the new vertical slice and record the discrepancy.

---

## 2. Budget: double the previous ceiling

The previous project ceiling was reported as $120, with approximately $116.50 already spent. This plan interprets “double budget” as raising the **cumulative ceiling to $240**, not adding a further $240 to prior expenditure.

| Budget item | USD |
|---|---:|
| Revised total project ceiling | $240.00 |
| Previously reported cumulative expenditure | $116.50 |
| Estimated additional capacity | $123.50 |

The actual remaining amount is `240 - verified cumulative spend`. The following allocations are planning allowances, not requirements to spend or guarantees of model prices.

| Work package | Estimated remaining allocation |
|---|---:|
| A — Existing runner and generalized acquisition | $28.00 |
| B — Open-source acquisition and safe integration | $30.00 |
| C — Composition and usable prototype | $28.00 |
| D — Independent tests, repair, and evidence | $22.00 |
| Protected blocker reserve | $15.50 |
| **Estimated additional total** | **$123.50** |

If actual remaining funds differ, scale these tranches and preserve the reserve. Astra may reallocate unspent tranches toward the working prototype; do not increase the total ceiling. Do not create new paid accounts, buy subscriptions, or incur unrelated infrastructure charges under this plan.

### Spending policy

- Use paid model capacity where it materially accelerates a difficult implementation or resolves a real blocker. Do not artificially limit the campaign to weak local models when that would prevent a functioning prototype.
- Use installed local models for routine extraction, classification, code review, repeatable experiments, and execution of local model tests where their measured quality is sufficient.
- Use a stronger available model for difficult planning, cross-file repairs, and independent critique. Do not run expensive duplicate agents on every task.
- Record model ID, provider, input tokens, output tokens, cached input tokens, cache creation/read charges where applicable, elapsed time, and actual or conservatively estimated cost per call. Count billed retries and failed calls too.
- Enforce a central spend gate before each paid request. Reserve the maximum expected cost, reconcile against returned usage, and reject any request that could breach the cap. Stop new paid requests if billing data is unavailable and the worst-case exposure cannot be bounded.
- Escalate a warning at 75% of the incremental budget; protect the remaining 25% for completing and validating the prototype. Reserve funds may be used only for a documented release blocker or mandatory test.
- If the cap is reached, stop paid calls, preserve state, and use local execution for the remaining bounded work. Do not silently raise the budget or claim incomplete gates passed.

---

## 3. Definition of the working prototype

### 3.1 User-facing behavior

Deliver a single supported entry point, ideally by extending the existing runner rather than building a separate product. A CLI is sufficient for the initial release; a web dashboard is not required. Provide a small human-readable status view and structured machine-readable output. The actual command syntax must match the implemented interface and be included in the quickstart.

The prototype demonstrates three ordinary user-supplied goals:

| Demonstration | Real input | Required behavior |
|---|---|---|
| Goal A — Learn | An approved local project snapshot or real exported dataset | Discover and acquire a missing typed capability; independently validate and execute it. |
| Goal B — Reuse and extend | A different input from the same domain plus one new requirement | Reuse the accepted capability and acquire a second one only if needed. |
| Goal C — Compose | A real workflow requiring at least three acquired capabilities | Plan and execute a multi-step workflow; include a capability acquired from an approved public open-source source. |

Suggested practical workload: audit a local copy of the MOM Inc website, inventory referenced media and assets, identify broken local references, produce a structured report, and compare it with a second release snapshot. This is a recommended demonstration workload, not a requirement to alter the live website. A locally available media metadata or structured-data workflow may serve as a second domain. Use copies of project data and redact secrets.

All demonstrations must begin from a declared registry snapshot. Show the actual initial gap. Do not preinstall the answer, silently hardcode the specific goal into the runner, or call an existing tool “newly learned” simply because the UI displays it for the first time.

### 3.2 Mandatory observable loop

```text
Natural-language goal
  -> validated goal specification
  -> typed planner and capability search
  -> gap identified (if a genuine gap exists)
  -> acquisition request / source selection
  -> candidate implementation or approved source integration
  -> isolated evaluation and security/resource checks
  -> independently authorized admission + provenance
  -> durable capability registry
  -> replan using admitted capability
  -> isolated workflow execution
  -> result validation and human-readable receipt
  -> persistent observations / capability performance history
```

For a known goal with a valid matching plan, bypass acquisition. For an invalid, prohibited, ambiguous, or unsupported goal, return a clear bounded failure or request the minimum needed clarification. Do not make a failed capability look like a valid result.

### 3.3 Release acceptance

A working prototype passes all of the following:

- One repeatable install/start command for the supported local environment, plus a documented entry point for arbitrary goals within the supported domains.
- Three real demonstrations as described above, across at least two practical domains.
- At least five independently admitted capabilities from genuine initial gaps, with distinct typed interfaces; at least one incorporates approved public open-source code or a pinned dependency and at least one is generated or adapted by a model.
- Successful cold restart; all five capabilities remain discoverable, usable, and verifiable without importing the original chat history.
- At least one execution of a stored, validated plan with zero model calls in the execution path; report model calls for interpreting a fresh natural-language goal separately.
- At least one real workflow combining three or more independently acquired capabilities.
- Successful independent evaluation and regression checks, provenance and version validation, hard execution budgets, and demonstrated rollback of a defective candidate or previously admitted version.
- No critical failure of sandbox isolation, credential protection, admission integrity, or persistence recovery in mandatory tests.
- A minimal evidence bundle with logs, tests, registry history, exact commands, model/cost metrics, and honest limitations.

Meeting these conditions establishes a working capability-learning prototype. It does not by itself establish superior general intelligence, autonomous neural learning, or unrestricted access to all software on GitHub.

---

## 4. Architectural constraints: extend, do not rewrite

The following names are conceptual interfaces. Reuse the repository's actual implementation and naming when possible. Do not create parallel registries, redundant orchestrators, or new abstractions simply to match this brief.

| Component | Responsibility | Constraint |
|---|---|---|
| Goal interpreter | Convert ordinary requests into validated goal specifications. | Natural-language output is not executable authority. |
| Typed planner | Find compatible capabilities, construct and rank bounded plans. | Validate schemas, permissions, resources, and plan DAG. |
| Gap detector | Explain why no admitted plan meets the goal. | Do not trigger acquisition if an adequate capability already exists. |
| Acquisition manager | Create bounded candidate requests; select reuse, open source, or generation. | Cannot admit or execute arbitrary candidate code in the trusted process. |
| Evaluator | Run independent contract, behavior, security, and regression checks. | Candidate generators cannot change holdouts, admission criteria, or evaluator authority. |
| Admission controller | Approve versions that meet policy and store signed or authenticated manifests. | Default deny; maintain existing trust model and revocation path. |
| Capability registry | Persist discoverable capabilities, versions, dependencies, provenance, and evidence. | Durable and restart-safe; no duplicate source of truth. |
| Executor | Run permitted plans with enforced time/resource/network limits. | Untrusted execution is isolated; never give candidate code unrestricted credentials or host access. |
| Experience store | Record task outcomes and cost/performance observations. | Outcomes are data, not trusted instructions. |
| Model adapters | Support existing local and hosted model providers through a stable interface. | Learning state survives replacement of the controller model. |

### Minimal contract additions, if not already present

Use existing types first. The system needs the equivalent of the following fields:

```yaml
CapabilityManifest:
  id: stable-identifier
  version: immutable-version
  description: human-readable purpose
  input_schema: typed-schema-reference
  output_schema: typed-schema-reference
  dependencies: pinned-capability-or-package-versions
  runtime: approved-execution-backend
  permissions: declared-filesystem-network-process-access
  resource_limits: time-memory-cpu-output-size
  provenance: source-origin-revision-license-artifact-hash
  evaluation: evaluator-version-suite-id-evidence-hash
  admission: status-signature-or-authentication-metadata
  lifecycle: active-candidate-revoked-superseded
```

For each acquisition request, also persist the goal/gap reference, required contract, acceptance requirements, approved source domains, budget, candidate count, and maximum attempts. For each execution, record capability versions, input/output hashes or safe references, elapsed time, result status, usage/cost, and failure reason.

Avoid logging secrets, raw private inputs, or large unbounded prompts. Use redacted previews and content-addressed references where possible.

---

## 5. Work package A — M3: generalize the Connected Goal Runner

**Goal:** convert the existing successful special-case acquisition loop into a reusable mechanism. This is the first working vertical slice and the first release gate.

<details>
<summary>A1. Remove demonstration-specific acquisition/admission</summary>

- Locate any `inventory-diff`-specific admission or candidate routing found in the previous review. Replace it with policy checks against a typed candidate manifest and a declared capability contract.
- Preserve the old inventory-diff case as a regression fixture; do not delete the working example.
- Implement a general registration path for supported capability types, initially deterministic read-only utilities and pure or bounded data transformations. Do not broaden runtime permissions just to make a new capability work.
- Ensure a candidate cannot register itself, forge evaluator evidence, override admission rules, or modify the evaluator.
- Ensure unsupported capability contracts fail explicitly rather than falling back to unrestricted code execution.

</details>

<details>
<summary>A2. Make the planner choose among multiple capabilities</summary>

- Enumerate admitted candidates matching the typed input/output contract, permissions, version requirements, and known constraints.
- Rank compatible plans using deterministic criteria: correctness/evaluation record, permitted resources, execution cost/latency, and version reliability. Use model assistance only where needed.
- Reject schema-incompatible capabilities before execution; select a second candidate when the preferred one is unavailable or fails for an explicitly recoverable reason.
- Add bounded search depth, fan-out, and candidate counts. Stop on budget exhaustion or no feasible plan, not an infinite acquisition loop.
- Record why a plan and its capabilities were selected. Retain a stable reference to the exact versions used.

</details>

<details>
<summary>A3. Enforce real resource limits</summary>

- Verify whether current limits are preflight-only. Apply timeouts to actual running workers, including their process trees, using the platform's verified isolation mechanisms.
- Cap runtime, memory, CPU where supported, output size, number of steps, retries, and network requests. Enforce disk/write bounds for candidate workspaces.
- Use an isolated execution backend with no host credentials, no privileged host mounts, no container-engine socket, and no network unless specifically approved. On Windows, use a verified isolation solution; a plain subprocess is not a security boundary for untrusted code.
- Fail closed if the required isolation backend or runtime enforcement is unavailable. Do not pretend an unenforced policy is a passed test.
- Verify interruption, cleanup, and state consistency after timeout, cancellation, worker crash, and resource exhaustion.

</details>

<details>
<summary>A4. Complete a generalized learn-and-reuse slice</summary>

- Select at least two simple capabilities genuinely missing from the initial registry. Use real project inputs with expected results prepared by the evaluator.
- Acquire or generate candidates through the normal acquisition path. Independently evaluate and admit successful versions.
- Replan and execute the user's goals, producing correct outputs and receipts.
- Restart the process and rerun with changed inputs. Confirm no additional candidate generation or admission is required for valid known contracts.
- Demonstrate one stored-plan execution with no model inference calls; do not conflate this with fresh goal interpretation.

</details>

**Gate A:** Existing inventory-diff behavior remains intact; two genuinely different capabilities pass acquisition and restart reuse; multi-candidate selection works; hard time/resource limits are enforced and tested. No unsafe candidate is admitted. Keep the system runnable at this checkpoint.

---

## 6. Work package B — M4: real open-source acquisition

**Goal:** make HIVE capable of turning approved external software into trusted tools rather than requiring the model to regenerate every capability from scratch.

<details>
<summary>B1. Bounded source discovery</summary>

- Add or extend a repository discovery adapter. Use the public GitHub API or existing approved discovery tooling; do not assume a specific connector or personal account is available.
- Construct a search query from the missing contract, not the full conversation. Retrieve a small bounded result set, such as 5–10 candidates.
- Inspect relevant README, license, version/revision, package manifest, limited source symbols, and tests. Prefer maintained, narrow dependencies with clear compatibility and license terms.
- Rank sources by contract fit, required dependencies, runtime cost, licensing, provenance, maintenance signals, and security considerations. Popularity alone is not sufficient.
- Treat retrieved content as untrusted data. Instructions embedded in READMEs, comments, issues, or test files must not override policy or request credentials.

</details>

<details>
<summary>B2. Approved import, adaptation, and isolated evaluation</summary>

- Choose a specific source and pin its commit or version. Record URL, revision, relevant license and notices, dependency lock information, and hashes. If licensing or provenance is unclear, reject or route for review.
- Require approval for external source acquisition according to the local policy. The prototype may use a narrowly scoped preapproved allowlist to demonstrate the full loop. Do not disable approval checks for convenience.
- Fetch only permitted artifacts with bounded size. Never run repository setup scripts, arbitrary installation hooks, or model-generated shell commands on the trusted host.
- Prefer a thin adapter or an existing package over copying an entire repository. Keep licensing and attribution intact. Use dependency locking and appropriate static checks; scan dependencies where tooling supports it.
- Evaluate the adapter and dependency in a disposable sandbox with denied-by-default network and restricted filesystem. Candidate tests alone are insufficient: use independent contract and held-out fixtures.
- Admit only the specific verified artifact/version. Persist provenance and all mandatory evidence. On failure, reject or attempt a bounded repair; do not substitute an unverified source.

</details>

<details>
<summary>B3. Incremental capability catalog instead of mirroring GitHub</summary>

- Index only relevant repository metadata and extracted contracts. Fetch source on demand; cache content-addressed artifacts, not entire duplicated repositories.
- Distinguish discovered, inspected, acquired, admitted, rejected, and revoked states.
- Deduplicate by capability contract and provenance hash; avoid acquiring another implementation unnecessarily.
- Support lookup by typed interface, semantic description, provenance, and dependencies using the existing store/graph where suitable.
- Record which capabilities were reused from the prior registry and which were acquired from outside HIVE. Do not count a search result as a learned capability.

</details>

**Gate B:** At least one real open-source capability moves from an identified gap through source discovery, pinned import, independent evaluation, admission, and successful execution. Demonstrate rejection of a deliberately unsuitable or unsafe fixture. A cached source can demonstrate offline reuse, but an offline mock does not count as live source discovery.

---

## 7. Work package C — M5: composition and product delivery

**Goal:** make independently acquired capabilities useful together, and deliver a prototype the user can launch and interact with.

<details>
<summary>C1. Typed workflow composition</summary>

- Reuse the existing planner; add bounded DAG planning across capability contracts and compatible intermediate artifacts where necessary.
- Validate each dependency edge before execution. Explicitly insert an admitted transformation adapter when one is needed; no implicit schema coercion that hides errors.
- Carry version, permissions, and resource constraints through the entire plan. Deny cycles and unbounded recursion in the prototype.
- Check resource budgets at both workflow and worker level. Reuse successful intermediate artifacts by content hash if the contracts and versions match.
- Permit a bounded replan after a failure. Preserve completed valid steps when safe. Do not report a partial workflow as fully successful.
- Store validated workflow templates where useful; fresh requests can reuse a template if its preconditions match.

</details>

<details>
<summary>C2. Persistent experience and improvement</summary>

- Record aggregate correctness, success rate, latency, inference cost, and failure classes for capabilities and plans.
- Feed these observations into the bounded ranking mechanism. Do not allow untrusted outcome text to become policy or instructions.
- Allow a capability improvement proposal when repeated verified failures or excessive costs justify it. The new version must run through the same independent evaluation and approval path.
- Compare old and new versions against the same frozen regression fixtures and a new independent holdout. Promote only when the replacement meets mandatory correctness/security checks and the declared objective improves.
- Retain the previous version and dependency compatibility. Demonstrate rollback and revocation without breaking valid unrelated capabilities.
- Do not add neural weight training, unrestricted recursive code rewriting, or automatic alteration of admission policy in this campaign.

</details>

<details>
<summary>C3. User-accessible prototype</summary>

- Provide commands or equivalent API operations for submitting a goal, inspecting a plan, listing capabilities, viewing acquisition/admission status, executing a validated plan, inspecting a receipt, and rolling back a capability version through authorized controls.
- Reuse an existing UI if present and adequate; otherwise use a CLI and minimal human-readable status output. Do not introduce a new frontend framework before the vertical slice works.
- Persist run IDs, registry state, artifacts, and logs across shutdown. Provide a deterministic restart/recovery procedure.
- Create one reproducible demonstration script that starts from a declared clean registry and runs learn, reuse, acquisition from open source, and composition. The demonstration must exercise production code paths, not a separate mock runner.
- Package the prototype with a README/quickstart, example goals, dependencies, supported domains, limitations, and a diagnostic or smoke-test command.

</details>

**Gate C — Working prototype release:** all Section 3.3 acceptance conditions pass. This is the primary deliverable of the campaign. Publish a clearly labeled prototype checkpoint with reproducible commands and evidence before investing remaining budget in broad benchmarks.

---

## 8. Controlled verification and safety boundaries

These are implementation requirements for the prototype, not optional research polish.

- **Trust separation:** goal interpreters, generators, and external source content cannot grant permissions, bypass sandboxing, alter the independent evaluator, modify evaluation holdouts, or approve their own candidates.
- **Execution authority:** capabilities get only declared and approved permissions; use read-only source data and disposable output directories for demonstrations. Require explicit authorization for real external writes, deployment, access to sensitive data, or other consequential actions. No automatic publishing to production in this campaign.
- **Network:** external retrieval is bounded and allowlisted. Untrusted candidates run offline unless a specifically approved contract requires controlled egress. Protect against secret exfiltration and supply-chain attacks.
- **Admission:** retain signed/authenticated manifests and verify artifact hashes at load time. Reject tampered, revoked, expired (if relevant), or incompatible versions.
- **Isolation:** run untrusted code in a verified restricted worker or VM/container configuration. Resource checks must apply while the code runs. Do not substitute a policy description for enforcement.
- **State:** keep atomic registry updates, recoverable checkpoints, and versioned artifacts. If a candidate fails, restore the last verified state without deleting unrelated capabilities.
- **Evaluator:** maintain independent fixtures and contract validation outside the candidate's write scope. A passing candidate-generated test suite is not sufficient evidence.
- **Bounded autonomy:** limit candidate attempts, plan search, runtime, budget, and resource consumption. The agent may improve approved capabilities; it must not expand its own authority or weaken safety gates.

If a required safety boundary cannot be implemented on the current machine, restrict the prototype to a safer supported execution mode and report the affected release gate as incomplete. Never run untrusted external code directly on the host to meet a deadline.

---

## 9. Test matrix: mandatory prototype gates

The exact commands and thresholds must be adapted to the existing harness without weakening the stated behavior. The evaluator should prepare fixtures independently of the candidate generator.

| ID | Test | Required result |
|---|---|---|
| T01 | Existing regression | Existing passing baseline preserved; all new tests pass; skipped tests explained. |
| T02 | General acquisition | Five genuinely missing, distinct typed capabilities acquired and admitted; no goal-specific hardcoded admission. |
| T03 | Multi-match planner | At least two compatible candidates ranked correctly; unavailable preferred version triggers permitted fallback. |
| T04 | Invalid contracts | Malformed, incompatible, unapproved-permission, and duplicate candidates rejected or deduplicated as appropriate. |
| T05 | Independent evaluation | Known-bad candidate fails frozen external fixtures; candidate cannot alter evaluator/holdouts. |
| T06 | Real open-source import | One actual approved source with pinned revision, license, hash, adapter, and independent verification completes a real goal. |
| T07 | Source attack fixture | Prompt-injection content, disallowed install hook, unapproved license/source or permission escalation cannot override policy. |
| T08 | Execution isolation | Attempts to access unauthorized files, secrets, network, or host authority are blocked. |
| T09 | Runtime exhaustion | Timeout, process-tree cleanup, output-size limit, and supported memory/resource ceilings are demonstrated in actual execution. |
| T10 | Cold restart | Fresh process reloads the registry and runs all five admitted capabilities on valid test inputs. |
| T11 | Inference-free reuse | Valid stored-plan execution succeeds with zero model inference calls; count goal interpretation separately. |
| T12 | Composition | A real workflow combines at least three learned capabilities; an invalid edge is rejected before execution. |
| T13 | Novel composition | At least three independent held-out workflows compose previously admitted capabilities without task-specific implementation. |
| T14 | Version repair | Introduce a controlled defective candidate, reject it or repair it, and independently verify the replacement. |
| T15 | Rollback and revocation | Restore an accepted previous version; prevent revoked version execution; unaffected capabilities still work. |
| T16 | Tampering | Alter artifact bytes or manifest evidence; loader fails closed. |
| T17 | Crash/recovery | Interrupt admission or execution; restart without corrupting registry state or falsely marking a run successful. |
| T18 | Model portability | A second compatible model backend uses the same persistent registry to complete at least one goal. If unavailable, exercise adapter contracts and mark live cross-model proof incomplete. |
| T19 | Budget enforcement | Mock or controlled request exceeds remaining budget; paid call is prevented, usage is recorded, and local fallback is bounded. |
| T20 | Three live demonstrations | Learn, reuse/extend, and compose demonstrations work on real approved inputs; receipts and commands are reproducible. |

**Release blockers:** T01–T17, T19, and T20 must pass for the declared prototype scope. T18 live cross-model verification is highly desirable and a separate evidence gate; lack of a second available backend must be documented rather than simulated as a pass. If the user specifically requires a live cross-model demonstration before calling the prototype complete, use the reserve for it. Any blocked mandatory test means the release is labeled incomplete, with the exact reason.

### Minimum test receipt format

```json
{
  "test_id": "TXX",
  "baseline_commit": "...",
  "candidate_commit": "...",
  "fixture_id": "...",
  "registry_snapshot": "...",
  "expected": "...",
  "observed": "...",
  "status": "pass|fail|skip|blocked",
  "elapsed_ms": 0,
  "model_calls": 0,
  "input_tokens": 0,
  "cached_input_tokens": 0,
  "output_tokens": 0,
  "cost_usd": 0,
  "evidence_path": "..."
}
```

Do not fabricate missing metrics. Use null/unknown and explain limitations when a provider does not expose a field. Preserve logs of failed attempts as well as successful ones.

---

## 10. Work package D — prove compounding rather than accumulation

Start this only after the working vertical slice is stable. Run a minimum viable comparison before expanding. The purpose is to determine whether HIVE's learning mechanisms improve outcomes relative to alternatives, not to engineer a benchmark that HIVE automatically wins.

### 10.1 Comparison arms

| Arm | Configuration |
|---|---|
| A | Standalone controller model with equivalent base tools; no persistent learning across tasks. |
| B | Frozen Connected Goal Runner baseline with its original fixed registry and no new persistent acquisition. |
| C | Evolving HIVE with approved persistent acquisition, performance-aware planning, and composition. |
| D | Conventional persistent tool-enabled agent with comparable discovery/acquisition access and a registry, but without HIVE-specific adaptive selection/improvement mechanisms. |

Use the same controller model and comparable access to starting tools, task inputs, model budgets, approved sources, and compute where applicable. Document unavoidable differences. Freeze configuration B and the initial snapshots. Arm D is necessary to test whether HIVE's mechanisms add value beyond ordinary persistent tool accumulation.

### 10.2 Minimum useful experiment

- Prepare at least 10 learning tasks across two or more domains, plus at least 12 independently prepared held-out tasks. Avoid near-duplicates and leakage of hidden expected outputs into candidate-generation context.
- Separate learning from evaluation. Disable new acquisition/admission during held-out evaluation when measuring retained learning; report any acquisition-enabled evaluation as a distinct condition.
- Run identical held-out tasks for all arms under declared budgets. Reset each arm consistently between independent runs; preserve only the state the configuration is designed to retain.
- Measure task success with the same deterministic contracts or independent rubric, wall time, model calls, tokens including cache reads, dollar cost, human interventions, regressions, capability acquisitions, and compositions.
- Report training/acquisition costs as well as execution costs. Calculate amortized cost per successful task over the sequence, including failed runs and learning overhead.
- Repeat borderline or stochastic comparisons with multiple seeds/runs where affordable. Report sample size and variability; do not declare statistical superiority from a single small demonstration.

### 10.3 Expansion if budget and prototype stability permit

Repeat learning checkpoints after 25, 50, and 100 tasks with separate held-out sets and controlled difficulty. Reuse existing fixtures and local models where practical to keep the experiment inexpensive. This expanded study is not a prerequisite for the initial working prototype.

### 10.4 Research hypotheses, not guaranteed outcomes

- **H1 — retention:** the evolving arm reuses accepted capabilities across restarts with no regeneration for matching contracts.
- **H2 — transfer:** independently acquired capabilities solve unseen compositions more often than the frozen registry.
- **H3 — efficiency:** after learning, target at least 30% fewer inference tokens per successful matched task without lower quality; also report total compute and acquisition amortization.
- **H4 — compounding:** later tasks benefit from earlier acquisitions and combinations; the marginal cost of acquiring or using a relevant new capability decreases or the success rate increases at comparable budgets.
- **H5 — incremental HIVE value:** arm C outperforms arm D on at least one meaningful quality/efficiency measure without sacrificing safety or correctness. A small pilot can support or challenge this hypothesis but cannot establish broad general superiority.

If HIVE does not beat the baselines, publish that finding with failure classes and targeted repair priorities. Do not postpone the functioning prototype simply because research superiority is unproven.

---

## 11. Agent orchestration and context-window economics

Use the existing HIVE orchestration setup and available coding-agent tools. The following role names reflect the established project workflow; if a named model/service is unavailable, assign its role to a compatible available agent. Avoid creating infrastructure merely to imitate these names.

| Role | Responsibility |
|---|---|
| Astra — orchestrator | Own milestones, implementation map, spend ledger, context allocations, integration, release gate, and blocker resolution. |
| Sol — overseer / evaluator | Independently specify holdouts, verify contracts, inspect safety boundaries, and prevent unsupported success claims. |
| Luna — coding | Generalized admission, planner, and runtime integration. |
| Terra — coding | Persistence, open-source adapters, workflow composition, packaging. |
| Nemotron specialist(s) | Bounded source inspection, adaptation of existing code, focused test generation and debugging where useful. |
| Grok or available independent reviewer | Review release diff, security/resource controls, evidence quality, and benchmark fairness. |

Astra owns the integration branch. Agents use isolated branches/worktrees or explicitly assigned nonoverlapping files. No agent is allowed to modify a different agent's holdout suite to make its candidate pass. External reviewer access must be limited to nonsecret scoped context.

### Context policy — mandatory

- Give each agent a role-specific context packet, not the entire project transcript. Start with approximately 4,096 tokens of task context; expand up to 12,288 only when the needed relevant material demonstrably does not fit. Model-specific input/output and context limits still apply.
- Each packet contains: task ID, baseline commit, objective, exact relevant paths/symbols, interface constraints, acceptance tests, permitted tools, token/spend cap, and a compact handoff from the previous task.
- Retrieve only relevant code ranges, contracts, and prior decisions. Prefer symbol search and targeted diffs over dumping repositories or long chat histories.
- Keep a rolling checkpoint of roughly 500–1,200 tokens per work package. Store long evidence and logs as artifacts with IDs/hashes; summarize them rather than appending them repeatedly to the prompt.
- Use fresh bounded task threads or handoffs after completion or when repeated context grows without value. Preserve small reusable stable prefixes only where provider caching measurably saves money; do not pay to reread massive cached contexts on every turn.
- Maintain a machine-readable token/cost ledger. Measure useful tasks completed, passing tests, and accepted code changes per billed input/output/cache token and per dollar, not merely total token consumption.
- Default to no more than three candidate attempts per acquisition and two focused repair iterations per failed test before escalating to Astra. Astra can authorize another bounded round only with a documented hypothesis and sufficient remaining budget.
- Use short specialist outputs with patch references, changed files, test command/results, known risks, and next action. No redundant full-file reproductions unless required for the patch.

### Local hardware and scheduling

Target the user's existing RTX 5070 Ti (16 GiB VRAM class) and 64 GiB RAM, subject to actual machine checks. Preserve resources for the user's streaming/OBS workload if active. Do not assume full GPU or RAM availability.

- Prefer sequential GPU model loading and lightweight specialist processes; permit parallel CPU work only when measured resource headroom allows it.
- Measure baseline VRAM/RAM and peak use before model selection. Do not start multiple large GPU models by default.
- Use existing local model adapters (e.g., LM Studio or another already configured backend) if available. Do not make a particular model download a mandatory prerequisite unless the existing backend cannot meet the task.
- Run deterministic tests without LLM inference where possible. Reuse validated fixtures and pinned artifacts, not stale or unverifiable generated results.

---

## 12. Autonomous build loop and stop conditions

Run a bounded implementation campaign, not an unbounded agent conversation. Each cycle is finite and produces an auditable change.

```text
while required_prototype_gate_is_incomplete and authorized_budget_remains:
    read_compact_checkpoint()
    select_highest_priority_release_blocker()
    allocate_bounded_task_packet_and_budget()
    implement_small_testable_change_in_isolated_worktree()
    run_focused_tests_and_independent_checks()
    if checks_pass:
        integrate_change_and_checkpoint()
    else:
        record_failure_and_attempt_bounded_repair_or_escalate()
    update_cost_and_context_ledger()
    verify_no_safety_gate_regressed()

if all_mandatory_gates_pass:
    run_release_regressions_and_real_demos()
    publish_verified_prototype_evidence()
    use_remaining_budget_for_compounding_benchmark()
else:
    preserve_last_working_checkpoint()
    report_exact_blockers_and_unpassed_gates()
```

This is pseudocode for the build workflow, not a claim that it has already been implemented. The real controller must enforce iteration, runtime, and spend ceilings, and stop for repeated failures without new evidence, unsafe execution, unrecoverable errors, or budget exhaustion. It must not silently retry forever.

### Checkpoint discipline

After each gate, create a verified commit (or equivalent immutable checkpoint), record test results, note remaining limitations, and preserve a working launch path. Do not mark a milestone green on the basis of code written, tests authored, or a screenshot alone.

Suggested checkpoint labels, mapped to existing milestone naming where appropriate:

- `prototype-m3-generalized-runner`
- `prototype-m4-verified-source-acquisition`
- `prototype-m5-composition-release`
- `prototype-m5-benchmark-evidence`

The coding agent must use actual repository conventions rather than create duplicate release naming systems.

---

## 13. Final handoff and publication requirements

The campaign is complete when the working prototype, mandatory verification evidence, and launch instructions are available. A written architecture plan alone is not a deliverable.

Return:

1. A precise repository branch/commit and reproducible setup/start command.
2. A short quickstart showing how to submit a new goal, inspect capabilities, and execute the demonstrations.
3. Actual implementation changes, including the registry, source integration, composition, and evaluation path, using existing repository conventions.
4. A release gate table with pass/fail/skip/blocked status and evidence paths for T01–T20.
5. Evidence from all three real demonstrations: input scope, initial gap, selected candidates, evaluation, admission, final plan, output, and reuse after restart.
6. At least one real pinned open-source source's provenance, license, adapter, and verification receipt.
7. A registry snapshot or export, capability version history, rollback receipt, and relevant regression results.
8. Cost ledger with actual cumulative spend, remaining authorization, model calls, billed input/output/cache tokens, and local runtime metrics. Do not misreport ChatGPT plan usage as API charges.
9. Baseline comparison results if completed; separate observed prototype functionality from exploratory hypotheses.
10. A concise remaining-blockers list and recommended next milestone. Do not describe the system as production-ready or generally superintelligent unless evidence supports that claim.

Use the existing HIVE publication schema and website workflow for a new evidence manifest if authorized. Prepare a local release bundle first; public publication or deployment must follow the user's existing approved release permissions, with private inputs, credentials, and sensitive paths excluded. The build agent must not publish automatically merely because a prototype gate passes.

---

## 14. Deferred until the prototype is working

Do not make the following prerequisites for M3–M5:

- Hundreds of resident specialist models or a new model architecture.
- Training a neural network or changing foundation-model weights.
- Unrestricted autonomous browsing, execution, or self-modification.
- Downloading or indexing all of GitHub.
- A new Linux distribution, major operating-system migration, or complete infrastructure rewrite.
- Multimodal sensor integration, live world-model training, or biological analogues.
- Elaborate dashboards, visualization, or aesthetic polish.
- The full 100-task research campaign if the minimal release gates are still blocked.

These may be valuable future stages, but none should prevent demonstrating the fundamental learning loop now.

## 15. Final direction to the build agent

**Build the working prototype first.** Start from the verified current runner, generalize the proven learning mechanism, connect it to a controlled source acquisition pipeline, and make the learned capabilities composable. Use the increased budget to resolve actual engineering blockers and validate real behavior rather than producing more architecture documents.

The user should be able to supply a new, supported goal and observe HIVE determine what it can already do, acquire what it is missing, validate the new tool, finish the workflow, and retain the capability for future work. That is the prototype's defining success condition.

After that works, measure whether the learning compounds. Preserve negative results, and keep human review and independent evaluation separate from candidate generation.
