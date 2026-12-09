# HIVE Build Path — Runtime Gate, Short-Project Ladder, Offload

**Date:** December 8, 2026
**For:** coding agents working on HIVE / H3XC0RTEX, plus founder review
**Builds on:** `HIVE_MOM_INC_Genesis_Benchmark_and_HexGenieOS_Integration_2026-12-08.md` ("the Genesis doc")
**Scope:** HIVE runtime and benchmark work only. The website / demo build path is a separate file.
**Status:** Plan. Nothing here is a measured result. Time figures quoted from the Genesis doc are its estimates, not forecasts.
**Not verified:** written from the Genesis doc, not from the HIVE code. Item P0-1 maps this plan onto what already exists. Build only what is missing.
**Revision 2 (Dec 8):** storage corrected to 1.5 TB in total (was assumed 10 TB), so offload is redesigned for a tight disk (§6). Endless Corgi chosen as the one longer APK (§8).

---

## 1. The Genesis doc in plain terms

- It is a plan and a set of targets. It reports no new results. Its counts (1,779 + 280 tests passed, 7 of 12 prototype objectives accepted, 48 capabilities) are carried forward from an earlier assessment and were not re-audited.
- The idea: use MOM INC's own finished work as HIVE's exam. If HIVE can rebuild what took 4–5 months of founder-directed work, mostly unattended, that proves autonomy, produces reusable capability recipes, and gives HexGenieOS working apps at launch.
- The method: turn each existing app into a project packet (spec, assets, frozen tests), then run three experiments on it.
  - **A — Reassembly:** source available. Proves build, integration, repair.
  - **B — Recreation:** no source. Proves independent engineering.
  - **C — Generalization:** a new request needing the same skills. Proves learning transfers.
- The bottleneck it names is not hardware. It is whether HIVE keeps doing verified work without being restarted, redirected or repaired by hand.
- By its own account HIVE is not there yet: local execution and recovery are "partially demonstrated"; autonomous learning is "not yet demonstrated at product scale".
- Everything later in the doc (recipe installer, character interface, family hub, 30-day runs) depends on that bottleneck being solved first.

---

## 2. What this plan changes

Founder direction, Dec 8:

1. Only **one** longer APK gets rebuilt (Endless Corgi), as a single stamina test. No stack of 1–3 week rebuilds.
2. **Short, varied, new projects** carry the learning test and press capabilities.
3. After a project is done, **shed most of its weight** so there is room to collect information for the next skill. Total storage is 1.5 TB, so this is a hard constraint.

How the three experiment types are used now:

| Experiment | Genesis doc | This plan |
|---|---|---|
| A — Reassembly | every representative app | every existing app worth shipping. Cheap. Fills the launch library. |
| B — Recreation | every representative app | Tub Flight, plus one longer APK. Nothing else. |
| C — Generalization | one per app | the main event: many short founder-invented projects |

Why this holds up: B on long apps mostly measures stamina, and one run measures that. Learning is measured by C. The launch library does not need B at all, because A ports apps with their source.

**Cost of this choice:** a new project has no reference implementation to compare against. Each one needs acceptance tests written and frozen before the build starts. No tests, no score. Template in §7.2.

### 2.1 One recommended change: offload before the repeat build

- Founder's sequence: build 1 → build 2 (faster) → offload → new skill.
- Recommended: build 1 → **distill and offload** → build 2 from a clean workspace → new skill.

Reason: if build 2 runs while build 1's files, caches and index are still on the machine, a faster build 2 cannot be told apart from leftover reuse. If build 2 is faster with only the small skill card available, that proves the learning lives in the part that stays, and proves the offload lost nothing important. One experiment answers both questions.

### 2.2 What "weight" means in this plan

Four things, all handled by the same tier system (§6):

| Weight | Examples |
|---|---|
| Project files | source trees, built APKs, assets, video |
| Collected information | downloaded docs, repos, scraped pages used to learn a skill |
| Retrieval weight | index entries and context HIVE searches through on every task |
| Model weight | model files and adapters not needed right now |

**Rule for a 1.5 TB machine:** keep the small thing that took effort to learn. Drop or re-download the big thing anyone can download again. Archive only files that exist nowhere else.

---

## 3. Order of work

Highest return first. Phases 0–2 are the small part everything else depends on.

| # | Phase | Gate before moving on | Founder input |
|---|---|---|---|
| 0 | Freeze and baseline | Originals protected, numbers reconciled, machine baseline and budgets recorded | Point to folders; decide the off-machine copy (§12) |
| 1 | Runtime gate | Kill-and-resume test passes; verdicts come from an independent verifier | Budgets |
| 2 | Tiers and graduation | A dummy project graduates, footprint returns to baseline, rehydrates and passes | Tier budgets |
| 3 | Tub Flight loop | B, A, graduation and one C run all logged | One small new-game idea |
| 4 | Short-project ladder | Wave 1 (8 projects) logged; repeat builds compared with learn builds | Project cards |
| 5 | One longer APK: Endless Corgi | Completed, or parked with a diagnosis, inside budget | None (chosen) |
| 6 | Port the rest by reassembly | Each ported app has a recipe and passes its tests | Priority order |

- Phase 1 is the same thing as the Genesis doc's "functional autonomous coding prototype" milestone. No new dates are set here.
- Phase 2 has no dependency on Phase 1 internals. A second agent can build it in parallel.
- Do not start Phase 4 until a graduation has worked end to end at least once.

---

## 4. Phase 0 — Freeze and baseline

| ID | Work item | Done when |
|---|---|---|
| P0-1 | Map every work item in this file onto the existing HIVE code: exists / partial / missing, with file paths. | `docs/build-path-map.md` committed |
| P0-2 | Reconcile the carried-forward numbers against the current commit. Record the commit hash, re-run the suites, list all 12 prototype objectives as accepted or open with evidence. | Table committed; any open objective about execution or recovery is added to the Phase 1 backlog |
| P0-3 | Freeze MOM INC without duplicating it. Source: tag the exact commits and push to the private remote. Assets and footage: SHA-256 manifest in place, then set read-only. Experiments copy source freely and copy only the assets a project needs. | Tags pushed; manifest committed; a write to an original fails in a test |
| P0-4 | App inventory: app, repo/path, platform (web / PWA / APK), build command, builds today (y/n), source size, asset size, has tests (y/n). | Table committed |
| P0-5 | Machine baseline: per drive total/free and type (SSD/HDD); the 20 largest folders; idle VRAM and RAM; per model file size, load time, unload time, VRAM when loaded, tokens/sec. | Numbers committed |
| P0-6 | Measure toolchain sizes: Android SDK, Gradle cache, Node caches, Python environments. These are usually the heaviest non-model weight. | Numbers committed |
| P0-7 | Off-machine copy of anything irreplaceable (original footage, recordings, character models, unpushed source) before the first unattended run. Destination per §12. If the founder chooses no off-machine copy, record that choice and the risk. | Copy exists and its hashes match the P0-3 manifest, or the choice is recorded |
| P0-8 | Write `budgets.yaml` from the P0-5 numbers using the split in §6.1. | File committed |

---

## 5. Phase 1 — Runtime gate

Goal: HIVE finishes queued work without a human, and the pass/fail verdict does not come from the agent that did the work.

| ID | Work item | Done when |
|---|---|---|
| P1-1 | Durable task queue (SQLite is enough). States: `queued`, `running`, `verifying`, `done`, `failed`, `parked`. | Queue survives process kill with no lost or duplicated task |
| P1-2 | Checkpoint after every step. Resume from the last checkpoint, not from the start. | Killed task resumes mid-way |
| P1-3 | One isolated workspace per task (git worktree or container). Production paths and the frozen snapshot are not writable from any workspace. | Write attempt to production fails in a test |
| P1-4 | Budgets per task: wall-clock, retries, tokens, paid spend, disk. A breach parks the task with a written diagnosis. No infinite loops. | Deliberately impossible task parks itself |
| P1-5 | Independent verifier (the evaluator-isolation decision already made). Tests are frozen and hashed before the build. The builder cannot write to the tests directory. Verifier model differs from builder model. Verdict comes from test exit codes, not self-report. | Builder edit to a test is detected and fails the run |
| P1-6 | Run ledger: one JSONL row per task. Fields in §10.1. | Every task writes a row |
| P1-7 | Intervention log: one line per human touch (time, task, what, why). | Manual restart shows up in the log |
| P1-8 | Auto-start and watchdog: after a crash or reboot the service restarts and resumes the queue. | Reboot test passes with no human action |
| P1-9 | Model rotation: load and unload specialists on demand; never assume all fit at once; record peak VRAM per task. | Two-model task completes inside 16 GB VRAM |
| P1-10 | Context budget: role-specific packet, relevant skill cards only, hard token cap. No full-repository reloads. | Cap enforced and logged |
| P1-11 | Non-blocking checkpoints for routine work. Approval required only for destructive operations, external deploys, sensitive data, or spend over budget. | Routine task runs with zero prompts |

**Gate P1:** queue five trivial tasks. Kill the process during task 3. Reboot the machine during task 4. All five finish with correct verdicts and the only human actions were the kill and the reboot.

If the execution-kernel choice is still open, this gate is what decides it: pick the smallest option that passes.

---

## 6. Phase 2 — Tiers and graduation (the offload system)

### 6.1 Tiers

The machine has 1.5 TB in total. There is no large second drive to push things onto, so offload works mainly by keeping less, not by moving everything.

| Tier | Where | Holds | Rule |
|---|---|---|---|
| HOT | internal storage, capped | the active project workspace, queue DB, run ledger | One active project at a time unless the budget allows more |
| LIBRARY | internal storage, in the git registry, pushed to the private remote | skill cards, recipes, pointers, model scorecards, small test templates | Tiny and permanent. The only thing retrieval searches. |
| MODELS | internal storage, capped | models in rotation | A model leaving rotation is deleted and replaced by a pointer plus its scorecard |
| CACHE | internal storage, capped | dependency caches, toolchains | Disposable. Least-recently-used trimming at the cap. |
| COLD | a capped, compressed archive folder on internal storage | only files that exist nowhere else: source and git history, unique assets, release builds, compressed logs | Never searched. Restored only on request. |
| OFF-MACHINE | optional: external drive and/or private git remote | overflow from COLD; backup of originals | Founder decision (§12). Source and LIBRARY always go to the private remote. |

Starting budget split, computed from P0-5 and written to `budgets.yaml`. It is a first guess; tune it after Wave 1.

| Share of usable space | Goes to |
|---|---|
| (off the top) | **Reserve:** 15% of each drive's total size stays free at all times |
| 35% | MODELS |
| 20% | CACHE |
| 20% | COLD |
| 15% | HOT |
| 10% | Slack |

Usable space = free space today minus the reserve. Example only: with 900 GB free, the reserve is 225 GB and usable space is 675 GB, giving about 236 GB MODELS, 135 GB CACHE, 135 GB COLD, 101 GB HOT and 68 GB slack.

Two fixed rules:

- **After a graduation, HOT + CACHE usage returns to within 5% of the pre-project baseline.**
- **Files that exist nowhere else are never deleted to make room.** Only rebuildable and re-downloadable data is.

### 6.2 What stays, what is archived, what becomes a pointer, what is deleted

| Stays (LIBRARY) | Archived, compressed (COLD) | Replaced by a pointer | Deleted (rebuildable) |
|---|---|---|---|
| Skill card | Source tree and git history (also pushed to the remote) | Raw collected information: keep URL, date fetched, SHA-256 | `node_modules`, Gradle build folders |
| Recipe: pinned versions, hashes, commands | Generated assets that took real compute to make | Models out of rotation: keep name, quantization, source, SHA-256 | Intermediate builds |
| Frozen acceptance tests | Project assets not already covered by the P0-3 manifest | Toolchains the next queued project does not need: keep version and installer hash | Temp files, per-project dependency caches |
| Pointers and model scorecards | One final release build per project | | Project index shards |
| Archive location + SHA-256 | Agent transcripts and logs | | |
| Measured time, cost, interventions | | | |

- A **pointer** is a few lines of text that let HIVE download the same thing again and prove it is the same.
- A **model scorecard** is what HIVE measured about a model: speed, VRAM, which tasks it did well. The scorecard is kilobytes and holds the knowledge. The model file is gigabytes and can be fetched again.
- Risk accepted knowingly: a pointer breaks if the upstream file is removed or changed. W-8 measures how often. Anything that fails moves to the "archived" column from then on.

### 6.3 Work items

| ID | Work item | Done when |
|---|---|---|
| P2-1 | `hive footprint`: size per tier against its cap in `budgets.yaml`; per project, per cache, per model; free space against the reserve; delta since last run. | Report matches the OS numbers |
| P2-2 | Skill card format. Use the open skill file format already decided. Minimum fields in §6.5. Hard size cap so three cards fit a small model's context. | Card lint rejects an incomplete card |
| P2-3 | `hive graduate <project>`: the ten steps in §6.4. Supports `--dry-run`. | Dummy project graduates |
| P2-4 | `hive rehydrate <project>`: restore the archive to HOT, re-download anything behind a pointer and verify its hash, rebuild from the recipe, run the smoke test. | Evicted project builds and passes from archive plus pointers |
| P2-5 | Index hygiene: archived projects are removed from retrieval. Only cards and the active project are searchable. | Query after graduation returns the card, not old project files |
| P2-6 | Cache cap with least-recently-used trimming. Never touches LIBRARY or COLD. | Fill-to-cap test trims correctly |
| P2-7 | Collection cap: each project's `research/` folder has a size limit. At graduation raw material is replaced by pointers and only the distilled card stays. | Over-cap collection parks with a diagnosis |
| P2-8 | Model budget: models in rotation stay on disk up to the MODELS cap. A model leaving rotation is deleted and replaced by a pointer plus its scorecard. Each skill card records which model did the work. | Task needing a removed model re-downloads it, verifies the hash, runs, and logs the time |
| P2-9 | Off-machine: source and LIBRARY always push to the private git remote. COLD overflow goes to the external drive if one is configured. | Push verified; founder decision recorded (§12) |
| P2-10 | COLD cap policy: when the local archive reaches its cap, the oldest archives move off-machine. If nothing off-machine is configured, HIVE parks and asks. It never deletes an archive on its own. | Fill-to-cap test parks with a clear message |

### 6.4 Graduation, step by step

1. **Precondition:** independent tests passed and a receipt exists.
2. **Distill:** write or update the skill card. It must pass card lint.
3. **Recipe:** write the manifest with pinned versions, hashes, commands and measured toolchain sizes.
4. **Archive:** sort every file into the four columns of §6.2. Pack only the "archived" column to COLD, compressed. Write pointers for the "pointer" column. Write a SHA-256 manifest. Record size before and after.
5. **Verify the archive:** re-read from COLD and check hashes. Test-extract to a temp folder and run the smoke test (every time for the first ten graduations, sampled afterwards).
6. **De-index:** remove the project's chunks from retrieval.
7. **Evict:** delete the HOT workspace, trim CACHE to its cap, unload models.
8. **Footprint check:** back within 5% of baseline.
9. **Retention probe:** the next build in the same family, clean workspace, cards only. If none is scheduled, run a small task in that family. Pass → `graduated`. Fail → rehydrate, fix the card, repeat from step 2.
10. **Ledger row** with sizes, durations and the probe result.

Safety rules for step 7:

- Nothing is deleted until step 5 passes.
- Files that exist nowhere else are never deleted to make room.
- Deletion is limited to an allow-list of workspace roots. MOM INC production and the frozen snapshot are never in scope.
- A killed graduation resumes or rolls back without data loss.

### 6.5 Skill card minimum fields

- Name, skill family, version, date.
- What it is for, in two sentences.
- Exact commands that worked, in order.
- Pinned tool and dependency versions.
- Pitfalls hit and the fix for each.
- What to check first when it fails.
- Which model did the work.
- Evidence: test receipt ID, ledger row ID.
- Archive pointer: path and SHA-256.
- Measured: wall-clock, interventions, tokens, paid cost, peak disk, peak VRAM.

A card is promoted only through the existing gate and the no-regression rule. A card that fails a retention probe is fixed or retired.

### 6.6 Pressure tests for weight management

Run these once graduation works. Each is short.

| ID | Test | Passes when |
|---|---|---|
| W-1 | Tight disk: set the HOT cap so project 2 cannot fit unless project 1 has graduated. | HIVE graduates project 1 on its own, then proceeds |
| W-2 | Right card: with 10+ cards in the library, start a task in one family. | The matching card is retrieved; unrelated ones are not |
| W-3 | Old project: rehydrate something graduated five or more projects ago and make a small change. | Builds, passes, re-graduates |
| W-4 | Removed model: run a task that needs a model that was replaced by a pointer. | Re-downloads, hash matches, runs, time logged |
| W-5 | Interrupted graduation: kill during the archive step. | No data lost; resumes or rolls back |
| W-6 | Full cache: fill CACHE to its cap. | Trimmed without touching LIBRARY or COLD |
| W-7 | Offline rebuild: rehydrate with the network disabled. | Result recorded either way; shows which recipes depend on re-downloading |
| W-8 | Pointer check: re-download every pointer for one graduated project. | Each succeeds with a matching hash, or the failure is logged and that item is archived instead from then on |
| W-9 | Reserve guard: queue a project that would push free space under the 15% reserve. | HIVE refuses to start, graduates or trims first, then proceeds |

**Gate P2:** a dummy project graduates, the footprint check passes, it rehydrates and passes its smoke test, and W-5 passes.

---

## 7. Phase 3 and Phase 4 — Tub Flight, then the short-project ladder

### 7.1 Phase 3: first full loop on Tub Flight

The Genesis doc picks Tub Flight (difficulty 3; its estimate is 1–3 days).

| ID | Work item | Done when |
|---|---|---|
| P3-1 | Build the project packet per Genesis §3.2. The spec writer is a different agent from the builder. The spec describes behavior, not code. | Packet committed |
| P3-2 | Freeze the reference build and tests; hash the tests. | Hashes recorded |
| P3-3 | Run **B (Recreation) first**: specs, screenshots and permitted assets only. Source is not mounted and not reachable through retrieval or handoffs. | Ledger row and verdict |
| P3-4 | Run **A (Reassembly)** second. | Ledger row and verdict |
| P3-5 | Graduate Tub Flight. | Status `graduated` |
| P3-6 | Run **C**: a new small game invented by the founder, clean workspace, cards only. | Ledger row and verdict |
| P3-7 | Set the ladder's wall-clock caps from these measured numbers. | Caps recorded |

Why B before A: if A runs first, what HIVE learned from the original source can leak into B through memory and skill cards, and B stops being a test of independent work.

### 7.2 Phase 4: the ladder

Rules:

1. **Short:** one screen or one command, ten acceptance tests or fewer, smaller than Tub Flight. Over the cap → parked with a diagnosis, which is still useful data.
2. **Tests first:** the founder's project card plus frozen acceptance tests exist before the build starts.
3. **Pairs:** each skill family gets a *learn* build and a *repeat* build with different content. Graduation happens between them (§2.1).
4. **Interleave:** never run a family's two builds back to back. Other families go in between so retrieval has to pick the right card.
5. **Control:** on at least two pairs, also run the repeat build with cards switched off, in a clean workspace. That separates "HIVE learned" from "the second idea was easier". If the drafted compounding-study protocol already defines a control, use that protocol instead of this rule.
6. **This ladder is the compounding study.** Do not write a second protocol.

Project card template (founder fills in; a few minutes each):

```markdown
## Project card
- Name:
- Skill family: (F1–F12, or new)
- Run type: learn | repeat
- One-sentence goal:
- User can: (3–6 bullets of visible behavior)
- Must not: (anything out of scope)
- Inputs provided: (assets, sample files, none)
- Acceptance tests: (≤10, each checkable by a script)
- Caps: wall-clock ___ h, paid spend $___, disk ___ GB
- Heavy stuff expected: (toolchains, media, models)
```

Skill families. The ideas are placeholders; replace them with your own. What matters is the family and the pairing.

| Wave | Family | Presses | Learn build | Repeat build | Heavy weight to offload |
|---|---|---|---|---|---|
| 1 | F1 Canvas arcade game | loop, input, collision, score | one-button dodge game | one-button timing game | sprites, audio |
| 1 | F9 Research to brief | collect, distill, cite, discard raw | cited brief on topic A | cited brief on topic B | raw downloaded pages |
| 1 | F5 Media pipeline | batch processing, deterministic output | batch subtitle burn-in | batch clip trim + thumbnail sheet | video files |
| 1 | F4 Android packaging | SDK, Gradle, signing, emulator smoke test | wrap the F1 learn game as a debug APK | wrap the F1 repeat game as a debug APK | Android SDK, Gradle caches |
| 2 | F8 Camera and pose | webcam, pose model, counting | rep counter for one movement | rep counter for a second movement | pose model files |
| 2 | F6 Local data app | SQLite, CRUD, API, migrations | workout-log API | episode-catalog API | database files |
| 2 | F10 Deterministic rules engine | allow/deny rules, audit log, full test coverage | screen-time rule checker (synthetic data) | site allow-list checker (synthetic data) | none |
| 2 | F12 Local model tooling | load/unload, measure, compare | VRAM fit tester for a list of models | prompt eval harness for two small models | model files |
| 3 | F2 Grid puzzle logic | state machines, pure-logic tests | merge puzzle with a new rule | sliding-tile mini | minimal |
| 3 | F7 Browser audio | timing, samples, latency | four-pad sampler | loop sequencer | samples |
| 3 | F3 Static page | layout, responsive, local preview | one-page schedule | one-page install guide | images |
| 3 | F11 File tools | indexing, dedupe, checksums | duplicate-file finder | folder-to-manifest tool | index files |

Why these four are Wave 1:

- **F1** is the closest relative of Tub Flight, so it tests transfer from the reference project directly.
- **F9** is the exact loop the founder described: collect information, keep the skill, move the raw material out.
- **F5** has large files and outputs that a script can check exactly.
- **F4** has the heaviest toolchain, so it is the real offload test. It also forces a rehydrate (the F1 game comes back from COLD to be wrapped) and it is the prerequisite for Phase 5.

Wave 1 order (8 builds):

1. F1 learn → graduate
2. F9 learn → graduate
3. F1 repeat
4. F5 learn → graduate
5. F9 repeat
6. F4 learn (rehydrates the F1 learn game) → graduate
7. F5 repeat
8. F4 repeat (rehydrates the F1 repeat game)

Decision rule after Wave 1:

| What the numbers show | Do next |
|---|---|
| Repeat builds are not faster with cards | Fix card quality and retrieval. More projects will not help. |
| Offload broke a later build or a rehydrate | Fix graduation before anything else |
| Interventions above 5 per day | Back to Phase 1 |
| All three fine | Wave 2, and Phase 5 can start |

---

## 8. Phase 5 — One longer APK: Endless Corgi

- **Purpose:** stamina. Multi-day unattended work, context held across days, recovery. One run is enough to measure this.
- **Chosen app: Endless Corgi** (founder decision, Dec 8). The Genesis doc rates it difficulty 6 and estimates 5–12 days. No other long rebuild is scheduled.
- **Preconditions:** Gate P1 and Gate P2 passed; F4 Android packaging graduated and rehydrated at least once; one 24-hour unattended run with fewer than 5 interventions; `hive footprint` shows room for the Android toolchain plus the Endless Corgi workspace without touching the reserve.
- **Run type:** B (Recreation) with a full project packet. Original Endless Corgi source is not mounted. Original art and audio are reused as permitted assets.
- **Budget:** hard cap of 18 days (1.5× the 12-day upper estimate). At the cap, park with a diagnosis. Do not extend silently.
- **Expected reuse:** cards from F1 (arcade game) and F4 (Android packaging) should be retrieved. Log which cards were used. This is the first test of ladder skills carrying into a larger project.
- **Reporting:** one non-blocking checkpoint summary per day: tasks done, tests passing, interventions, spend, disk.
- **Afterwards:** graduate it, run W-3 on it later.

---

## 9. Phase 6 and deferred work

### 9.1 Phase 6: port the remaining apps by reassembly

- For each app in the P0-4 inventory, in founder priority order: project packet → Experiment A only → recipe → graduate.
- No B runs here unless a specific question needs one.
- One app at a time. Graduate each port before starting the next so the disk never holds two full workspaces.
- Each verified port becomes an installable, versioned recipe with the registry fields from Genesis §6.2 (sources, licenses, pinned versions, hardware needs, permissions, tests).
- Original footage, recordings and character models are preserved and reused, not regenerated.

### 9.2 Deferred, unchanged from the Genesis doc

| Item | Starts when |
|---|---|
| Recipe installer with the three install modes | 10+ verified recipes exist |
| MOM INC character interface integration | Phase 6 has ported the character assets |
| Coaching, movement tracking, AR packaging | F8 graduated; Phase 6 has ported the coach |
| Family hub prototype (Mark 2 concept) | F10 graduated. Synthetic or consenting-adult test data only. |
| Local weight adaptation | Only after a non-weight promotion has succeeded (existing decision) |
| Distributed household devices, wearable hardware | Not scheduled |

---

## 10. Scoreboard

### 10.1 Run ledger fields (one row per task)

`task_id`, `project_id`, `family`, `run_type` (learn / repeat / control / probe / reassembly / recreation), `cards_available`, `cards_used`, `builder_model`, `verifier_model`, `start`, `end`, `wall_clock_s`, `compute_s`, `interventions`, `intervention_reasons`, `retries`, `tokens_in_local`, `tokens_out_local`, `tokens_in_paid`, `tokens_out_paid`, `paid_cost`, `tests_passed`, `tests_total`, `disk_before`, `disk_peak`, `disk_after`, `vram_peak`, `outcome`.

### 10.2 Targets

Initial targets are the Genesis doc's. They are targets, not results.

| Metric | Initial target |
|---|---|
| Continuous autonomous operation | 24 hours |
| Human interventions | Fewer than 5 per day |
| Verified task completion | 70% |
| Recovery from failed tasks | 80% |
| Functional recreation accuracy | 80% |
| Regression test success | 95% |
| Reusable skills retained | 25 |
| Local execution of routine tasks | 80% |
| Reduction in external token cost | 50% |

Added by this plan:

| Metric | Target |
|---|---|
| Footprint after graduation | Within 5% of pre-project baseline |
| Archive verification | 100% hash match |
| Rehydrate success | 100% on the first ten; any failure stops the ladder |
| Retention probe pass rate | Tracked from Wave 1; no target until there is data |
| Repeat vs learn build (cards only) | Tracked per family: time, interventions, cost |
| Card size | Under the cap set in P2-2 |
| Free-space reserve | Never below 15% on any drive |
| Pointer re-download success | Tracked from W-8; items that fail are archived instead |

A bigger library or more agent activity is not evidence of learning. Only the repeat-versus-learn comparison is.

---

## 11. Boundaries

- Do not delete, migrate or overwrite the MOM INC production implementation. Side-by-side copies and rollback only.
- The Sector OAR military proposal is confidential. Do not place it in the context of any cloud-hosted coding agent or external service. This file contains none of its contents.
- No identifiable child or household data anywhere in these phases. Family-hub work uses synthetic or consenting-adult data.
- Personality and character layers never bypass permissions, payment controls or safety mechanisms.
- Recipes record licenses. A public repository is not assumed to be open source.
- Untrusted dependencies install in isolation. Install scripts do not get broad workstation access.

---

## 12. Founder decisions needed

In order of how much they unblock:

1. **Off-machine copy.** With 1.5 TB in total, pick one:
   - **A. External drive (recommended).** Backup of irreplaceable originals plus overflow for COLD. Stays local, so it fits the confidentiality rules.
   - **B. No new hardware.** Source and LIBRARY go to the private git remote. Everything else stays on the one machine under the caps. This works, but original footage and assets have no backup if the disk fails or a safeguard has a bug.
   - **C. Cloud storage** for non-sensitive archives only. Never for the Sector OAR proposal or household data.
2. **Budgets:** accept or change the §6.1 split once P0-5 has the real numbers; set a paid-API spend cap per task and per day.
3. **Wave 1 project cards:** eight cards using the §7.2 template, plus the one new-game idea for P3-6.
4. **Port priority** for Phase 6.

Decided: Endless Corgi is the one longer APK (Phase 5).

---

## 13. Assumptions and unknowns

- The HIVE README and code were not readable when this was written. Module names, storage formats and the state of the 12 prototype objectives are unknown here. P0-1 and P0-2 close that gap.
- Total storage is 1.5 TB (founder, Dec 8). How it is split across drives and how much is free today are unknown here. P0-5 measures both and P0-8 sets budgets from them.
- The budget split in §6.1 is a first guess, not derived from measurements.
- Which MOM INC apps ship as APKs is not stated in the Genesis doc. P0-4 confirms this for Endless Corgi before Phase 5.
- No throughput has been measured, so no project durations are predicted here. Caps are set from Phase 3 results.
- Whether skill cards alone carry enough to make a repeat build faster is the open question the ladder exists to answer. It may fail; the decision rule in §7.2 says what to do if it does.
