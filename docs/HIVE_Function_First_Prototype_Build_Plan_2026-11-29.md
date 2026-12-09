# HIVE — Function-First Prototype Build Plan

**Date:** 29 November 2026  
**Purpose:** Implementation handoff for completing the local work-and-learning system before broad testing.  
**Source:** [HIVE: Failure Analysis and Three Directions Forward, 28 November 2026](https://chatgpt.com/library?file_id=libfile_fde3_f-8b6d6b473b748191bb6fd468d86bfe5d_08dd7e10f8d081918b684a802f5b489c&account_id=personal). References to “the analysis” below mean this supplied document.  
**Expected working checkout:** `D:/Repos/hive-ai`; confirm its current location, branch and state before editing.  
**Status:** Build specification. The Windows checkout and current campaign ledger were not inspected to write this plan.

## 1. Build decision

**Finish one complete HIVE system that performs useful work, retains executable experience, survives restart, uses that experience again, and schedules its own bounded improvement. Then evaluate how well it works.**

The development order is:

1. Connect intake, local execution, ordinary output checking and artifact delivery.
2. Connect completed work to executable skill capture and retrieval.
3. Complete persistence, recovery and local reuse.
4. Connect failures and partial successes to focused adaptation.
5. Make sleep, cleanup and resource scheduling perform actual work.
6. Connect one small trainable specialist from episode export through checkpoint loading.
7. Finish the launch, submission and status workflow.
8. Run formal acceptance, transfer and improvement evaluations after the integrated system functions.

This changes the earlier test-heavy sequencing. Days 1–4 target implementation and integration. Day 5 targets verification **only when the functional milestone is complete**. If integration remains unfinished, finish it before starting benchmark campaigns.

Basic build/startup checks and each job’s ordinary output checker operate during construction. They prevent broken artifacts from becoming trusted experience. Broad regressions, repeated benchmark campaigns, frozen-versus-adaptive comparisons, stress tests and hardware-profile claims follow integration.

### How the three directions fit together

| Direction from the analysis | Role in this build |
| --- | --- |
| Useful work becomes reusable skills | Main development path. Every major component connects to a real MOM deliverable. |
| Repair the existing learning loop | Supplies complete packets, reliable feedback, partial-candidate retention and focused continuation. |
| Train small specialists | Adds a working parameter-learning route using trustworthy episodes from actual work. Begin with one narrow routing decision. |

Reuse the current orchestrator, model gateway, store, accounting and tool adapters wherever they already work. Extend their interfaces. A replacement framework, second memory database or new agent hierarchy is outside this build.

## 2. Define “fully functioning” before implementation

The prototype must complete the following bounded operating cycle. These are functional requirements, not claims that HIVE has already improved its general intelligence.

| Required capability | Concrete output that establishes the connection |
| --- | --- |
| One supported useful work family | A MOM source-editing job produces a real patch, build/preview and completion record through HIVE. |
| Reliable preparation | Required files and assets are available; the exact packet sent to the model is readable, complete and within its context limit. |
| Executable memory | The completed procedure becomes a versioned skill with an entry point, applicability conditions and evidence. |
| Local reuse | A related development job selects and executes the retained skill through the same local workflow. |
| Persistent operation | Jobs, skill versions, artifacts, reservations and counters survive a fresh process. |
| Ordinary recovery | An interrupted or failed step resumes or takes a documented fallback without losing state or repeating completed side effects. |
| Autonomous adaptation | HIVE produces a bounded candidate change from a useful failure or partial success and records its outcome. |
| Working sleep and cleanup | An idle cycle processes a real eligible work item, checkpoints it, and preserves active knowledge and recovery evidence. |
| Parameter-learning route | One small specialist trains on development examples, saves actual parameter changes, reloads in a fresh worker and returns a routing decision. |
| Usable operation | A single documented launch path, job-submission path and status view operate the system. |

**The first supported work family is bounded MOM interface/layout maintenance using available source and assets.** Complete the whole learning mechanism on that work. Additional Android, image, audio and video tools can subsequently use the same job/skill interfaces.

The preferred opening job, if still outstanding and its source/assets are available, is the reminder/alarm interface change: display the full existing Mom bust above the first alarm, then collapse it to the intended strip during scrolling. A suitable related development job is connecting the menu arrows and the correct scroll container. If those changes are already finished, choose another outstanding, bounded MOM menu/layout request.

Select from existing work; do not invent a replacement project. Record the chosen job and its expected behavior in the initial checkpoint. The missing-font repair is unsuitable until its actual asset dependency is resolved. The analysis identifies that dependency as a delivery blocker. [Source: analysis, §§2 and 4.]

### Required artifact package

Each completed source-editing job produces:

- The exact source revision and patch or commit.
- A runnable local preview or installable output appropriate to the project.
- The job’s ordinary build/behavior result and visual evidence when the change is visual.
- A short description of what changed, how to run it and the remaining limitations.
- The episode and retained-skill identifiers.
- A recoverable previous version.

The user submits the job once. HIVE coordinates the steps; the user should not assemble worker outputs or reconstruct context.

## 3. Changes to make from the failure analysis

| Observed problem in the analysis | Required implementation change |
| --- | --- |
| Truncated prompts and unreadable test inputs | Validate packet structure, content completeness and token count before dispatch. Split an oversized task; never silently clip it. |
| A promising extractor repair fixed behavior but introduced regressions | Keep its patch and behavior profile. Continue with a narrow repair of the remaining failures when resources permit. |
| Resolver feedback included faulty link reports | Correct document-base handling, including `<base href>`, using a conforming resolver and independently grounded expected behavior. Repair the checker before using its output as a learning label. Separate checker failures from product failures. |
| Image candidates passed synthetic cases and failed real inputs | Declare whether the contract is exact duplication, a transformed copy of the same asset, or semantic similarity. Use representative real assets for that contract. Keep this adapter off the main path unless the chosen job needs it. |
| Change-impact discovery exhausted its budget before inference | Bound discovery to the job’s repository, files and dependency neighborhood. Reconcile the queued run before issuing another. |
| Sleep had no eligible learning work | Replace both restrictive attempt policies, implement an eligible-work queue and show why an item is blocked. |
| Developer-written capability was confused with learned capability | Record whether each change was engineered, teacher-assisted, locally reused, autonomously adapted or parameter-trained. |
| Infrastructure advanced while no practical site repair finished | Make an inspectable MOM artifact the first delivery milestone. |

These are translations of the analysis into build work, not new findings from a repository inspection. [Source: analysis, §§2–6.]

## 4. Implementation sequence

### B0 — Reconcile the starting state and apply the policy change

**Target:** First 60–90 minutes. This is a bounded startup task.

Inspect the actual branch, working-tree changes, active model endpoints, existing store, command entry points, scheduler, ledger and the nearest available MOM source tree. Preserve existing user changes. Use targeted searches and entry-point reads; do not feed a whole repository inventory into an agent.

Resolve the queued change-impact experiment to one actual state: completed with receipts, still running, failed, or never dispatched. Reuse its result where relevant. Do not issue a duplicate merely because the new session cannot see the old context.

Record:

- Current commit and active incumbent/skill versions.
- Available local models and tool integrations.
- Source/assets for the selected first job.
- Authorized campaign ceiling, settled spending, outstanding reservations and protected verification reserve.
- The next concrete implementation task and any real access blocker.

**Apply a versioned scheduling amendment through the existing amendment mechanism.** This user-requested plan replaces the four-model-experiments-per-day cap and the inherited two-improvement-attempts-per-incumbent cap for this prototype campaign. Replace them with the resource leases in §7. Retain their historical counters as accounting records.

Update the actual scheduler and eligibility checks, not just a configuration comment. Establish the finite local-resource allocation in §7 before retiring the attempt caps. Keep the same campaign identity and all cumulative spending. Other authority, correctness, data-access and total-budget limits remain applicable. If an external control prevents the amendment, record the exact blocker; do not bypass it with copied stores or renamed targets.

**Completion receipt:** A starting-state checkpoint, a recorded policy version, the nominated real job and a queue containing the next build step.

### B1 — Make preparation and tool execution dependable

**Depends on:** B0.

Connect the existing intake path to a task contract containing the requested behavior, source revision, available assets, allowed tools, expected artifact and normal success checks.

Build each model packet from the current contract, relevant source regions and the last useful diagnostic. Include complete functions or coherent file sections where required. Mark omissions explicitly. Store the full packet and its content hash outside the model conversation.

Before dispatch, check that referenced files exist, required assets are readable, examples preserve their structure, and the assembled input plus output reservation fits the configured context. A preparation failure creates a repairable preparation work item; it does not masquerade as a substantive model failure.

Bound discovery in this order:

1. Explicit files named by the job.
2. Their imports, callers and related assets.
3. A bounded repository search with a recorded stopping condition.

Use the existing gateway and installed local executor. Role labels may initially share a model. Separate contexts and interfaces matter immediately; multiple resident language models are unnecessary for this connection.

Implement structured tool results with exit status, artifact references, a short diagnostic and a full-log pointer. Do not inject full build logs into every subsequent model call.

**Completion receipt:** HIVE submits a complete packet to the local worker, runs a real project command and records its result under the original job.

### B2 — Complete one real deliverable through HIVE

**Depends on:** B1.

Wire the complete job path: plan the bounded change, edit source in an isolated working area, run the project’s existing build, inspect the relevant behavior, create the patch and preview, then report the result.

Keep the existing result checker in the operational path. If it reports an issue, give the executor the relevant failure excerpt and source, then continue under the same job. The checker itself must have a grounded contract; an unreliable link checker cannot certify a repair.

For a menu/layout change, use the project’s existing preview and capture method. Inspect the requested expanded/collapsed or navigation states. Avoid installing an unrelated visual testing framework just to finish this first job.

A qualified developer or already authorized teacher can supply a missing bootstrap step during development. Execute the resulting procedure through HIVE and record the assistance. Paid assistance is charged to the existing development budget. Ordinary runtime work must continue to use the local profile; a local-model error must not trigger an unrecorded hosted fallback.

**Completion receipt:** One requested job produces the artifact package in §2. It is visibly inspectable without manually combining agent outputs.

### B3 — Turn the completed procedure into executable memory

**Depends on:** B2.

Capture a compact skill from the successful episode. A narrative summary alone is insufficient.

Each skill needs:

- Purpose, applicability and explicit decline conditions.
- Typed or validated inputs and outputs.
- An executable entry point or a precise tool-action procedure.
- Required tool/dependency versions and source-revision constraints.
- Ordinary success checks and their evidence references.
- A concise worked example, a relevant failure and the recovery action.
- Provenance, resource use, parent version and rollback pointer.

Register it in the current store. Keep large traces and assets in referenced files. Begin retrieval with metadata and applicability filters; use existing search only where needed. Retrieve at most three plausible skills, then validate prerequisites before choosing one.

Generalize the procedure only as far as its evidence supports. Parameterize project paths and the specific change request; preserve actual constraints. A skill that merely reproduces the first saved patch is not a reusable editing procedure.

Run a related development job through retrieval and execution. If the skill does not apply, return a clear decline and route to the existing executor. Capture the reason so later routing can improve.

**Completion receipt:** The first job creates a versioned executable skill, and another development job actually invokes it.

### B4 — Finish persistence, recovery and local reuse

**Depends on:** B3.

Persist job transitions, step identities, active skill/model versions, tool receipts, artifact references, resource reservations and checkpoints in the existing durable store.

Use an operation key for each step. Before resuming an interrupted step, reconcile its receipt and the artifact it may already have produced. Retry only when doing so is safe. Mark outcomes that cannot be determined as requiring reconciliation rather than assuming failure and duplicating the action.

A fresh worker receives a short checkpoint and exact version pointers. It does not receive the preceding conversation. Completed steps remain completed, and previously spent tokens and money remain spent.

Exercise one restart while a real development job is in progress, then submit a related job after restart. These are integration demonstrations of the persistence connection; extensive recovery testing comes later.

Provide ordinary handling for missing files, a model timeout, a tool error and an oversized packet. Each state needs a concrete next action or a precise blocked reason. Avoid a generic “try again” loop.

**Completion receipt:** HIVE resumes the original job after restart and loads the retained skill for another local invocation, with continuous accounting.

### B5 — Connect adaptation and useful continuation

**Depends on:** B3–B4.

Generate improvement work from concrete episodes: a required behavior failed, a skill declined a related task, a retrieval choice missed a relevant procedure, or a partial candidate exposed a specific remaining problem.

Store candidates separately from the active version. Each candidate records its parent, proposed delta, achieved behaviors, remaining failures, diagnostic evidence, resource use and next proposed action.

Preserve useful partial work. For the extractor candidate identified in the analysis, retain the successful behavior and focus a continuation on the remaining regressions once the current code and receipts are recovered. Do not regenerate the entire solution from the original broad prompt.

Make one bounded change per adaptation attempt: a procedure step, retrieval rule, prompt section, applicability rule or implementation region. Run the task’s relevant normal checks and record the result. Candidate generation, candidate retention and incumbent replacement are separate operations.

During construction, new candidates run in an isolated development workflow. Existing qualified versions continue to serve ordinary work. Promotion uses the existing non-regression requirements; a deferred formal evaluation leaves the candidate available for development rather than silently making it the new default.

Separate checker repair from the candidate being judged. Changing the success criterion must have its own version and grounded evidence. A candidate cannot become successful merely by editing its own scoring rule.

**Completion receipt:** A real episode creates an improvement job; HIVE generates and retains a bounded candidate and a specific continuation or promotion decision.

### B6 — Make awake, sleep and cleanup cycles functional

**Depends on:** B4–B5.

Use one persistent queue with explicit priorities:

1. Active user work and recovery.
2. Learning directly relevant to blocked user work.
3. Skill consolidation and promising partial candidates.
4. Specialist training and bounded rehearsal.
5. Cleanup and deferred research.

Keep interactive work responsive. Background inference and training yield at safe boundaries when user work or the configured streaming profile needs the GPU. Default to one heavy GPU worker; add concurrency only after measuring the actual system.

A sleep cycle selects eligible work, reserves resources, loads a compact packet, performs one bounded unit and checkpoints the outcome. It then continues, switches branch or records why no work is eligible. The scheduler itself is deterministic; idle status checks must not repeatedly wake a paid model.

Implement these useful sleep jobs:

- Consolidate a completed episode into an executable skill.
- Diagnose one retained failure and prepare a focused repair packet.
- Rehearse an existing procedure on development material.
- Train the eligible narrow specialist.
- Research a specific unresolved problem when the current task calls for external evidence.
- Compact duplicate records and expire unreferenced temporary material.

Generated rehearsal is labeled synthetic development material. It does not become trusted evidence merely because another model agrees with it. Cleanup retains current versions, rollback versions, active job dependencies and provenance. Contradictory or unsupported memory is marked and withheld from trusted retrieval; it is not silently rewritten into fact.

Status must expose `READY`, `ACTIVE`, `NEEDS_INPUT`, `NO_NEW_EVIDENCE`, `LOCAL_RESOURCE_LIMIT`, `PAID_RESERVE_PROTECTED` or `AWAITING_CHECK`, together with the next action or eligibility time.

**Completion receipt:** One idle cycle performs an actual consolidation or adaptation job, saves its result and resumes ordinary operation. A bounded cleanup operation also runs and records what was compacted or expired, with active and rollback references preserved. Use disposable development records to exercise cleanup if no real records are eligible yet.

### B7 — Connect one genuinely trainable specialist

**Depends on:** B3 and trustworthy episode records. Data collection starts with B2.

Start with **skill applicability ranking**: given the job contract and candidate-skill metadata, estimate which procedure applies or whether the system should decline and use its normal executor.

Use a small supervised classifier or ranker supported by the installed stack. This supplies an actual parameter update without requiring a new large-model training framework. The base language model may remain frozen; report that explicitly.

Implement the entire route:

1. Export verified development episodes with task/source group identifiers.
2. Produce applicability labels from actual skill execution and grounded checks, including justified declines. Record timeouts, missing assets, faulty checkers and tool failures separately; they do not automatically make a skill inapplicable. Unexecuted candidates remain unknown rather than becoming negative labels.
3. Separate related files/tasks into groups so later evaluation can hold out whole groups.
4. Save a versioned dataset manifest, feature schema and deterministic baseline.
5. Train the small model with explicit resource and step limits.
6. Save its parameters, training configuration, data version and previous checkpoint.
7. Reload the candidate in a fresh process.
8. Run development decisions through it in shadow mode, alongside the existing routing decision.

The router remains able to use the prior deterministic or frozen policy. Confidence thresholds and applicability checks govern fallback. Formal evaluation later decides whether the trained specialist becomes the default.

Use existing trustworthy episodes if available; otherwise collect them while finishing the selected development jobs. Developer-supplied examples are allowed as explicitly labeled bootstrap material. Unsupported model judgments and weak synthetic examples must not be relabeled as verified experience.

A small training run proves that the route functions, not that generalization has improved. Record a real parameter change and changed inference behavior where it occurs; a changed checkpoint timestamp is insufficient.

If there is insufficient usable data, keep the operational task loop running and report `COLLECTING_DATA`. The overall build then reads **“core workflow complete; specialist training not yet exercised.”** Do not report the full milestone until training, saving and reloading have actually run. Route the next useful development jobs toward the missing coverage instead of blocking all work.

**Completion receipt:** Versioned development data, trained parameter artifact, fresh-process load receipt and recorded shadow decisions.

### B8 — Finish the operator workflow and integrated demonstration

**Depends on:** B1–B7.

Expose the existing CLI or interface as one documented workflow. It must provide these operations; map them to current commands rather than assuming these names already exist:

| Operation | Required behavior |
| --- | --- |
| Start/resume | Load configuration and durable state; launch required local services or show one precise prerequisite. |
| Submit | Accept the task, repository/input references and resource profile. |
| Status | Show current step, model, artifact, retained changes, blocker and remaining resources. |
| Inspect result | Open or locate the patch, preview, evidence and episode. |
| Pause/resume | Checkpoint safely and preserve reservations and counters. |
| Run idle work | Process an eligible consolidation, adaptation or training item. |
| Roll back | Restore the previous qualified skill/model version and record why. |

Provide an unattended runner using the operating system’s existing scheduling/service mechanism. It resumes from the durable queue after interruption. It must never resubmit the same completed job because a heartbeat or conversation disappeared.

Run the integrated development sequence once: submit useful work, deliver the artifact, retain the procedure, restart, reuse it, produce a bounded adaptation, run an idle cycle and load the trained specialist.

**Completion receipt:** A function-complete checkpoint referencing all ten capabilities in §2. The supported local profile actually launches and executes the sequence; displaying an unmet prerequisite is a blocked state, not completion. If a capability is missing, name it and keep implementation active.

## 5. Minimal shared records

Extend existing records instead of creating parallel stores. Field names below are requirements to map into current schemas.

| Record | Required information |
| --- | --- |
| Job | Stable job/root-job/campaign IDs, policy version, objective, source revision, inputs, artifact contract, state and resource profile. |
| Packet | Role, complete content manifest, content hash, token count, source versions, omissions and diagnostic pointers. |
| Step | Stable operation key, worker lease, started/completed state, tool receipt, artifacts and resume action. |
| Episode | Job and source group, actions, actual outcome evidence, cost, provenance and failure classification. |
| Skill | Version, parent, applicability, input/output interface, entry point, dependencies, checks, evidence and rollback. |
| Candidate | Parent version, delta, partial successes, remaining failures, development-only status and continuation decision. |
| Specialist | Dataset/version/groups, feature schema, parameters, training configuration, load receipt and activation status. |
| Ledger | Settled usage, outstanding reservations, remaining limits and charges linked to every relevant job/step. |

Use small structured records for control and versioned files for large content. A checkpoint references both. Atomic commits and receipt reconciliation must prevent a crash from recording an artifact as delivered without its corresponding state.

## 6. Context, handoffs and token cost

These limits apply to the actual assembled input, including system instructions, retrieved material, tool results and supplied history.

| Role or record | Hard input limit | Hard output limit |
| --- | ---: | ---: |
| Router / applicability worker | 1,536 tokens | 512 tokens |
| Local executor / repair worker | 4,096 tokens | 2,048 tokens |
| Reviewer / skill curator | 3,072 tokens | 1,024 tokens |
| Training-job planner | 2,048 tokens | 1,024 tokens |
| Paid implementation worker, if used | 8,192 tokens | 4,096 tokens |
| Handoff/checkpoint summary | 512 tokens total | — |

Reduce limits if the serving configuration needs a smaller combined input/output reservation. Include an overhead margin and count with the actual model’s tokenizer where available. Token caps apply before dispatch. Oversized input is decomposed or selectively retrieved; it is never silently truncated.

The master plan stays outside worker prompts. Each worker receives only its role-specific task packet. Full logs, repository listings, earlier conversations and unrelated research stay in referenced storage.

Checkpoint every completed attempt, artifact delivery, significant state transition and before worker replacement. Refresh context at task boundaries or before the input limit, rather than accumulating conversation until it fails.

### Required handoff contents

```text
Campaign ID / policy version:
Job ID / source and artifact versions:
Required outcome:
Last checked result:
Remaining problem:
Next concrete action:
Ledger pointer / outstanding reservations / lease remaining:
```

A new worker inherits the same job, campaign, candidates and resource limits. Handoffs do not renew budgets or authorize new tools.

Measure:

- Uncached, cached and output tokens, with their actual paid charges where applicable.
- Billed input tokens per delivered task and per retained useful change.
- Repeated-context share, using stable hashes of packet sections.
- Retrieved excerpts actually cited or used by the worker.
- Attempts, preparation failures and interventions per completed job.
- Paid calls producing neither an artifact nor a new actionable diagnosis.

Set targets after the first real task supplies a baseline. During this build, success means eliminating unnecessary whole-history reloads and recording enough data to compare efficiency later.

## 7. Spending, local leases and continuation

### Preserve the existing money boundary

Use the live campaign ledger. The historical $100.40 checkpoint is not the current balance. [Source: analysis, §§1–2 and context/cost rules.] If the ledger confirms the earlier session's $500 campaign authorization, that remains the ceiling for that campaign, not a new allowance.

```text
paid_available =
    authorized_campaign_ceiling
    - settled_paid_spending
    - outstanding_paid_reservations

paid_development_available =
    max(0, paid_available - protected_unspent_verification_reserve)
```

Avoid double-counting any verification reservation already included in outstanding reservations. Reconcile this with the existing ledger representation before dispatch.

Track paid implementation, paid teacher assistance, local inference, local training and verification as separate categories inside the same cumulative ledger. Local inference consumes time, tokens, RAM/VRAM and power even when it creates no API charge.

Reserve the maximum configured charge before a paid call; settle actual usage afterward. Use configured current rates. Missing cost information or unreconciled reservations blocks paid dispatch, while eligible local work may continue.

Use the available development portion as a planning allocation: 50% delivery and skill capture, 25% persistence and adaptation, 15% scheduler and specialist integration, 10% integration fixes. Reallocate explicitly within the same authorized amount when a real blocker requires it. Preserve the existing verification reserve.

### Replace attempt quotas with resource leases

Give each active local branch a **30-minute work lease**, with a hard token reservation drawn from a finite campaign local-resource envelope. Carry forward existing numeric local-resource limits during calibration. If none exist, first record a single calibration allocation capped at 15 minutes of active compute and 32,768 total input/output tokens, subject to any existing tighter resource limits. This allocation cannot renew itself.

Calibrate the campaign envelope using observed gateway throughput and permitted GPU duty time during the opening job. Persist numeric token and active-compute ceilings before renewing a lease or enabling adaptive/background dispatch. Calibration usage counts against the resulting envelope; it is not a separate free allowance.

Every model call must fit the remaining lease reservation. Bound model, tool and training timeouts by the remaining lease time and resource reservation. At expiry, checkpoint or cancel safely and reconcile actual usage. A lease bounds a work unit; it is not a fresh campaign allowance. Renewals require remaining campaign resources and inherit all elapsed usage and historical attempts.

At each completed attempt or lease boundary:

| Decision | Use when |
| --- | --- |
| Continue | A useful behavior was added, a concrete failure was removed, or a new actionable diagnosis emerged. |
| Narrow | Useful behavior exists but a small remaining regression needs focused work. |
| Change approach | The normalized failure repeats without new evidence; change the packet, decomposition or selected procedure. |
| Park and switch | Inputs are missing, resources are exhausted or no useful next action is available. |

Two unchanged attempts trigger reconsideration, not automatic permanent abandonment. Give promising partial candidates priority over identical retries. Reserve 20% of the local experimentation envelope for focused continuation and recovery; this is an allocation within the total, not extra capacity.

At campaign exhaustion, checkpoint and park. Midnight, sleep/wake, context refresh, new process IDs, copied targets and renamed jobs cannot reset resource counters.

## 8. Five-day execution order

Use relative days from the actual start. The table describes sequencing targets.

| Day | Main work | Required milestone |
| --- | --- | --- |
| 1 | B0–B2: current-state reconciliation, policy amendment, packet repair, local execution and delivery. | An inspectable MOM artifact produced through HIVE. |
| 2 | B3: executable skill capture, versioning, applicability and retrieval; begin episode collection for B7. | Another development job invokes the retained procedure. |
| 3 | B4–B5: persistence, recovery, local reuse, candidate retention and adaptation. | Restart continuity and a HIVE-generated adaptation candidate. |
| 4 | B6–B8: idle work, cleanup, resource scheduling, specialist training/load and operator integration. | Every function-complete requirement has an actual receipt. |
| 5 | Finish outstanding integration first; then run the focused evaluation below. | Working prototype, bounded capability report and exact remaining gaps. |

### Parallel work without multiplying context cost

Use three bounded lanes only where current tooling and budget support them:

- **Primary builder:** owns the real task path and integrations.
- **Persistence worker:** implements state/receipt/accounting connections after interfaces are agreed.
- **Learning worker:** implements skill capture and the narrow training route from the shared records.

One owner integrates shared interfaces. Give each lane its own files or isolated worktree and compact task packet. Integrate working increments, not large divergent rewrites.

Use event-triggered review at a concrete handoff. Do not run permanent paid overseers that repeatedly reload the master plan or narrate idle local jobs.

### If delivery is slipping

Focus the next work unit on the earliest missing connection in §2. Freeze unrelated UI polish, model hunting, image-matcher acquisition, multi-model tournaments, new databases and generic research. Keep the agreed complete prototype scope; report a partial milestone honestly rather than redefining it as finished.

The separate 8 GiB whole-system target remains a later measured resource profile. Build first on the available RTX 5070 Ti / 64 GiB machine, reserving capacity for other active applications. Report system RAM, VRAM, offload and swap separately when evaluating that profile.

## 9. Testing after the functional milestone

Start this phase only after the full integration receipt exists. Freeze that build so the comparisons refer to a known version.

| Evaluation | Question to answer | Evidence |
| --- | --- | --- |
| Useful work | Does a submitted real task produce the requested behavior and runnable artifact? | Source revision, preview/build and task-specific behavior evidence. |
| Restart and recovery | Are jobs, skills and accounting preserved without duplicated completed effects? | Before/after state and operation receipts. |
| Local transfer | Does the retained skill help on a genuinely new related task without the teacher? | Fresh task group, selected skill, artifact and resource usage. |
| Adaptation | Does HIVE’s candidate retain prior supported behavior and resolve the new need? | Parent/candidate comparison and fresh cases. |
| Specialist | Does the trained router help downstream work compared with its simple baseline? | Held-out source/task groups, routing decisions and task outcomes. |
| Persistence under use | Does unattended operation keep producing eligible work within its limits? | Bounded run log, recovery events and full ledger reconciliation. |

Compare retained versus frozen/reset skill conditions using disposable evaluation snapshots and matched models, tools, calls and resource envelopes. Both runs remain charged to the same campaign; evaluation snapshots never reset accounting. Remove hosted helpers during local-transfer evaluation.

Development examples, screenshots, traces and failure cases already exposed to workers cannot become untouched final evidence. Maintain the separation from collection onward. If an evaluation case is opened for debugging, reclassify it as development material and use fresh evidence for a later independent claim.

Run the focused acceptance pass first. Broaden testing only to resolve a concrete failure or satisfy an existing required gate. A failing check returns one bounded repair job to the implemented queue.

Report these statuses separately:

- **Function complete:** all required mechanisms operate.
- **Task accepted:** the specific user artifact meets its contract.
- **Learning demonstrated:** retained experience improves fresh work under the matched comparison.
- **Parameter-learning gain demonstrated:** the trained specialist improves useful downstream outcomes.
- **Compounding:** requires later evidence that accumulated experience improves subsequent learning; this build does not assume it.

## 10. Required final handoff

Deliver one Markdown checkpoint with links or exact local paths to:

1. Current repository commit and launch/submission instructions.
2. The useful MOM artifact and its behavior evidence.
3. Executable skill versions and provenance.
4. Restart/resume receipts.
5. The adaptation candidate and its actual status.
6. Sleep/cleanup work completed and any blocked reasons.
7. Dataset manifest, trained checkpoint and fresh-load receipt.
8. Settled spending, reservations, local tokens/time and human/teacher involvement.
9. Formal evaluation results, if the functional milestone was reached in time.
10. The single next missing connection or highest-value follow-up.

Do not present passing infrastructure checks as a delivered app, a skill catalog as autonomous learning, or a trained file as demonstrated intelligence gain. Each claim needs the corresponding artifact or receipt.

## 11. Copy-ready implementation directive

```text
Implement HIVE_Function_First_Prototype_Build_Plan_2026-11-29.md in the existing
HIVE checkout. Prioritize a complete operating system before broad testing.

Outcome:
One submitted MOM source-editing job produces a real artifact through local
execution. HIVE saves its executable procedure, survives restart, retrieves
and uses the procedure on related development work, creates a bounded
adaptation, processes useful idle work, and trains/saves/reloads one small
skill-applicability specialist.

Begin:
Inspect the current checkout, queued change-impact receipts, model gateway,
store and live ledger. Limit startup discovery to the information needed for
the first useful job. Preserve existing work and reuse functioning components.

Sequence:
B0 reconciliation/policy -> B1 preparation/tools -> B2 useful delivery ->
B3 executable memory -> B4 persistence/recovery -> B5 adaptation ->
B6 idle work/cleanup -> B7 specialist training/load -> B8 operator integration.
Collect training episodes from B2 onward and overlap independent work.

Policy:
Apply a versioned amendment replacing both the four-experiments/day cap and
the two-attempts/incumbent cap with finite resource leases. Keep the same
campaign and historical counters. Preserve total authorized money and the
existing protected verification reserve. A new worker or target never
renews allowances. Do not infer current funds from an old screenshot.

Implementation behavior:
Finish the real task path before adding unrelated infrastructure. Preserve
useful partial candidates and target their remaining failures. Keep ordinary
artifact checks working. Compile/startup and direct integration checks are
appropriate during construction. Benchmark campaigns, broad regressions,
matched learning comparisons and soak testing start after function-complete.

Local operation:
Use installed tools/models and the existing gateway. Runtime inference is
local. Record any authorized development assistance and its actual cost.
Implement the narrow trained specialist in shadow mode with a prior-policy
fallback; activation follows evaluation.

Context:
Hard runtime input maximum 4,096 tokens and output maximum 2,048 tokens;
use the smaller role limits in the plan. Paid implementation packets max
8,192 input / 4,096 output tokens. Handoffs max 512 tokens. Include all
supplied context in the count. Never silently truncate. Keep full logs and
this master plan outside worker prompts. Retrieve only relevant records.
Checkpoint every completed attempt and inherit all resource reservations.

Completion:
Produce the ten functional receipts before declaring the complete milestone.
If training awaits data, keep useful work running and name that missing
connection. When the milestone is complete, run the focused acceptance and
fresh-transfer evaluation. Report what operates and what improved separately.

Handoff:
Return Markdown with the artifact, exact versions, current state, costs,
remaining blocker and next action. Continue across context refreshes until
the defined outcome is finished or a real access/resource limit prevents it.
```

