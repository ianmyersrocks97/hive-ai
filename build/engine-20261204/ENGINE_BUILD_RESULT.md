# HIVE autonomous build and pressure-test result

## Cohesive Prompt 01 continuation — 5 December 2026, 02:27 UTC

**Prompt 01 is accepted within the recorded scope.** Source commit `49a6bbd0a59d136cda1dd595bb712ec212596021` adds disk admission to source work, ordered tools and existing dataset/checkpoint/export paths. Reservations use the existing accounting Store, retain uncertain occupancy, and wake blocked work against current headroom. The coordinator fixed the independent reviews' reproduced defects, including normal tool retries, resource-wait release and hidden-input estimation. [Review resolution](cohesive/P01_REVIEW_RESOLUTION.md) separates the original review verdicts from final coordinator acceptance; [disk policy](cohesive/DISK_POLICY.md) records coverage and remaining limits.

The final source passed **122 focused tests and two separate-process CLI e2e journeys**. The existing registered supervisor restarted cooperatively and executed canonical smoke `wo-b0c8616a0d8e0ce4`: VERIFIED, both archive members byte-exact, zero model calls, disk reservation RELEASED. At the [final snapshot](autonomous/operational-snapshots/cohesive-p01-final-20261205/snapshot.json), PID 35824/start token 134409112312125661 matched the canonical owner; the full original GPT configuration was unchanged and no resource holds remained unsettled. Accepted Blender A/B manifests were preserved byte-for-byte. See the [source manifest](cohesive/p01-source-manifest.json), [focused results](cohesive/p01-final-focused.xml), [e2e results](cohesive/e2e-p01-final/report.json), [live smoke](cohesive/p01-live-smoke.json) and [preservation checks](cohesive/p01-preservation-and-cli.json).

Baseline, all 48 capability/15 principle dispositions, bound useful task, unused private evaluation reservation and scoped footprint are saved in the [prompt ledger](cohesive/PROMPT_LEDGER.md). R1/R2, healthy-Body recovery, actual model-weight training and the full campaign are still open. The known resident-trial `TimedOut.pol` baseline failure and historical G2 cause remain open; no exact-49a6bbd broad-suite pass is claimed. This remains local staging with no added billable API route, publication or live MOM change. The coordinator halted at Prompt 01 for a fresh context; [Prompts 02/03 packets](cohesive/NEXT_PROMPT_PACKETS.md) are ready, with no implementation worker active.

## Historical campaign result — before cohesive Prompt 01

**Operational local candidate, with explicit capability limits.** The completed pressure windows produced **185 distinct verified audit/preview jobs**, independently checked against their frozen inputs. The isolated broad regression passed **2,564 tests with 25 skipped** at its recorded revision. A final ordinary local-model job also passed after the source-provenance repair, exact GPT restoration and real service restart. No push, publication, deployment or live MOM change occurred; added expenditure was **$0**.

## Exact candidate and running state

The active checkout is `C:/hive-work/cmp`, branch `build/prototype`, with canonical Store `C:/hive-work/demo/c5d`. Baseline was `e6c19f1a42b60c3a7423d91f0c09c69f838139cf`; final source candidate is **`f541db43b2422a005de516599699081af8d9ab01`**. `D:/Repos/hive-ai` was not the active checkout. The following documentation/evidence commit does not change this tested source candidate.

Engineering began about **20:47 UTC on 4 December 2026**. The [final operational snapshot](autonomous/operational-snapshots/final-after-provenance-smoke/snapshot.json), captured about **00:20 UTC on 5 December**, found the original `HIVE-supervisor-c5d` task enabled, supervisor PID `33352` alive with matching start token `134409035614835182`, no runnable backlog, zero unsettled resource leases, no lifecycle-unknown latch, and the resident trial disabled. Only `openai/gpt-oss-20b` remained loaded, with its full original configuration equal to the saved baseline. These are point-in-time checks, not guarantees about future operation. The evidence assembly and independent document audit followed this runtime checkpoint.

The existing queue, gateway, artifact store and accounting authority remain the integrated runtime. Campaign authority `hive-autonomous-20261204` supersedes inherited aggregate local campaign caps; four hours is advisory. Actual context capacity, operation deadlines, physical admission, emergency stop and paid-provider refusal remain enforced. Available subscription workers were identified as their actual models; no newly billable provider was initiated and unavailable billing/cache counters were not invented.

## Implemented and exercised

| Area | Verdict and evidence |
|---|---|
| Durable task loop and recovery | **PASS for the exercised local paths.** Normal queued work routes through existing composition/tools/verifiers. Winning claims persist atomic RUNNING history with process/start-token ownership. Killed-worker and hung-tool injections remain explicitly BLOCKED; the following ordinary job verified. Old histories were not backfilled. |
| Source changes and verification | **PARTIAL.** The campaign source cohort contains 12 jobs: 3 DELIVERED and 9 FAILED. Delivered GPU-profile patches have executable and forward/rollback evidence. Failed readiness and maintenance patches remain failed. The final-batch Python guard rejects invalid syntax before writing, but cannot prove behavior. |
| Memory and transfer | **PASS for bounded procedure reuse; no weight-learning claim.** A genuine Coach procedure transferred to two related sources held out from that experiment: memory arms took two attempts versus three in each control, with exact artifacts checked. Original acceptance also demonstrated a retained citation after restart. Tiny sample timing does not establish broad efficiency. |
| Model lifecycle | **PASS for exercised guarded switches/restoration.** Seven measured lifecycle operations completed. Full model configurations and registered disk-weight identity are checked; GPU-resident bytes and native file/deserialization/transfer phases were not observable. The final GPT configuration is exactly restored. |
| Resident small specialists | **PARTIAL.** Eight diagnostics succeeded across serial checks and three concurrent pairs. Native state samples showed both models generating; GPU-kernel concurrency and KV-cache reuse were not measured. The explicit trial is now disabled. |
| Maintenance and interruption | **PARTIAL.** Real incoming work yielded maintenance in 0.078 s. The exact earlier yielded record was retained and that cadence slot resumed/completed; its interrupted improvement and awaiting visual check are not learning successes. Pause/stop acts between bounded units. |
| Source provenance and accounting | **PASS for new receipt-based attribution and tested reports.** Requested model, provider-reported model and provider request IDs persist across normal, invalid, truncated and recovered proposals. Missing/partial identity stays unknown. Historical episodes are preserved. Report schema 4 distinguishes complete totals, known-only subtotals, missing counts and explicit zero. |
| Operator interface | **PASS for tested CLI paths.** Ten under-load status/resource requests returned valid JSON in 0.281–0.359 s. Queue, blocker and health evidence is available through existing CLI/API; no graphical usability claim is made. |

The [final source manifest](autonomous/source-change-manifest-final.json) identifies **16 local source/report-tool commits and 55 changed paths** from the baseline. Its 494,759-byte [binary-safe patch](autonomous/source-changes-e6c19f1-to-f541db4.patch) passed a read-only reverse applicability check against the exact candidate. Measurement scripts submit ordinary contracts and observe the same service; they add no permanent execution engine.

## Completed validation

The [final deduplicated campaign ledger](autonomous/campaign-report-final-20-47.json) contains **254 jobs: 229 VERIFIED work orders, 3 DELIVERED source jobs, 13 BLOCKED work orders and 9 FAILED source jobs**. Its known-only usage subtotal is 393 model calls, 268,361 input tokens and 57,867 output tokens; six job counters remain unavailable, so complete totals are null. Supplemental gateway measurements are not added again. A separate read-only check matched the exact canonical ID/state set.

- **85-minute offered workload:** 85/85 VERIFIED; 64 replay and 21 local/research jobs, 38 distinct source hashes and 47 repeated-content submissions. Independent inspection checked 85 ZIPs and **672 exact members**. There were 129 model calls, 86,690 input tokens, 10,875 output tokens and 166.074 active seconds. Created-to-terminal latency was median 4 s, nearest-rank p95 36 s, maximum 88 s. The 48 jobs with new claim events support separate queue/run timing; older jobs do not. See [independent final review](autonomous/sustained-pressure-20261204-v2/sustain/sustained-85m-02/independent-final-review.md).
- **Separate ten-minute burst:** 100/100 VERIFIED after drain, 38 distinct source hashes and 62 repeated-content submissions; **689 exact archive members** passed. Created-to-terminal latency was median 28 s, p95 69 s, maximum 75 s. The last terminal completion was about 63.5 s after the arrival window. The windows overlapped each other, repairs and two planned restarts; 185 is a count of distinct jobs, not novel inputs or isolated capacity.
- **Acceptance and regression of working artifacts:** Original A, B-memory, B-control and C passed a frozen independent oracle; four post-restart repeats also passed. Repeat B-memory cited an older verified procedure, not repeat A. These repeats are not unseen cases. Earlier Blender A/B were reopened unchanged in fresh Blender processes. See [original acceptance](autonomous/independent-acceptance/RESULT.md), [repeat acceptance](autonomous/final-acceptance-repeat/RESULT.md), and [Blender regression](independent-blender-regression.md).
- **Final service smoke:** `wo-6bea3b514d93b166` was claimed by the restarted service and VERIFIED. Its initial audit missed CSS coverage; the retry passed. All seven provider receipts identify GPT and reconcile to 4,516 input / 500 output tokens, 5.204 active seconds. Input/definition hashes, both manifests and four ZIP members passed independent exact-byte/CRC checks. It reuses a frozen P03 input with only `save_as` changed. See [independent smoke result](autonomous/post-restore-smoke/independent-result.md).
- **Broad tests:** Frozen `55cf9179cffb694008ba6fd8d14b28e5c4f2d81a` completed **2,564 passed, 25 skipped, zero failures/errors, two report-format warnings**, in 3,765.73 s. The original `7ec6064` run remains 2,454 passed / 28 failed / 24 skipped. Of its 28 failures, the new run has 27 passes and one prerequisite skip. Both unexplained G2 filesystem/Git failures did not reproduce; their cause remains unresolved. See [regression audit](autonomous/final-regression-audit.md).
- **Later revision coverage:** UTF-8 capture, atomic claim history and report accounting have separate independent checks. The final provenance change passed the coordinator's **37 tests in 14.93 s**, plus a read-only projection of the actual old Ornith job that preserved original bytes and reported missing identity honestly. Worker runs overlap this scope. **There is no exact-f541db4 full-suite claim.** See [provenance check](autonomous/source-provenance-final-review/result.json) and [integration review](autonomous/final-integration-review.md).

## Retained failures and limits

The original sustained harness failed because `os.kill(pid, 0)` is unsafe as a liveness probe on Windows. The repaired harness uses existing Windows-safe process/start-token helpers; the failed run and interrupted source recovery remain recorded. The original broad-test failures, rejected source proposals and wrong-artifact attempts were not erased.

The final backend-only Ornith maintenance repair also **FAILED**, after three calls: 4,736 input / 4,190 output tokens, 35.781 active seconds and 49.391 s run wall. Two edits failed the unchanged behavioral checker; the third reply truncated before JSON closed. It did not produce a valid conflicting answer or establish specialist superiority. Its old episode incorrectly labels the model GPT; gateway evidence proves Ornith. Commit `f541db4` fixes new attribution without rewriting that old episode. See [independent comparison](autonomous/maintenance-ornith-escalation/independent-result.md).

The final planned pause was **947.871 s from stop request to observation of the new owner**. It includes the Ornith comparison, GPT restoration, attribution repair and focused verification. It is not process exit latency. An earlier stop waited 100.413 s for a bounded unavailable-model maintenance unit; cooperative maintenance is not instant cancellation. The final run leaves no active harness or extra resident model.

Shared-base LoRA switching and model-weight training are **NOT RUN**: the inspected setup has no exercised compatible trainer/adapter serving path. The trainable ranker has two grounded labels from one group and no checkpoint. Automatic conflicting-specialist arbitration is **NOT RUN**; model routing is advisory and no valid competing candidates were produced. Readiness thresholds were not loosened to manufacture results.

Continuous multi-hour workload stability, long-term drift, host-reboot recovery, general vision, unattended Android visual acceptance and OBS-under-load operation are not established. Two old source jobs remain AWAITING_CHECK for Android visual evidence. Unknown cache/usage values remain unavailable, not zero; lifecycle uncertainty is never interpreted as proof of HTTP cancellation.

The [pressure matrix](HIVE_PRESSURE_TEST_RESULTS.md), [learning/lifecycle report](HIVE_LEARNING_AND_MODEL_LIFECYCLE.md) and [resume handoff](HIVE_RESUME_HANDOFF.md) retain per-case PASS / PARTIAL / FAIL / NOT RUN dispositions, telemetry exports and continuation priorities. The candidate is operational locally; this is not a production promotion.

---

## Preserved preceding native-engine milestone

The remainder is the preceding report, preserved byte-for-byte (SHA-256 `e331da00b0bea3dd021a884bfdbbadfb52d24474072be905ceec848148e26f8a`). Its statements apply to that earlier checkpoint, including its historical publication links and prior limits.

<!-- autonomous-campaign-end -->

# HIVE native Blender engine result — 4 December 2026

**The chosen engine milestone E1–E7 is complete.** Ordinary HIVE requests produced editable A and B, the saved files were reopened by Blender, the coordinator visually accepted the actual previews, and B reused A's procedure after a real HIVE restart. This is an editable 2.5D Prompt Emperor scene template using the existing cutout, with camera, lights, accent material and packed image. It is not a rig, animation, weight-learning result or production promotion.

Integrated local revision: **`e6c19f1a42b60c3a7423d91f0c09c69f838139cf`**, branch `build/prototype`, checkout `C:/hive-work/cmp`. Parent: `0c1dfbb2bfc9b15e79e1c46c6935912c4233cfcf`. Canonical Store: `C:/hive-work/demo/c5d`. Tracked source is clean after the scoped commit; preexisting untracked history and this local evidence packet are retained. The earlier [published composition checkpoint](https://mominc.online/hive/notes/COMPOSITION/) remains historical; this increment was not pushed or published.

## Accepted artifacts

| Result | Editable source | Preview | Outcome |
| --- | --- | --- | --- |
| A: purple, tight | [scene.blend](C:/hive-work/demo/c5d/output/workorders/wo-a516e51bf652205b/step-1/attempt-1/scene.blend) | [720 × 1280 PNG](C:/hive-work/demo/c5d/output/workorders/wo-a516e51bf652205b/step-1/attempt-1/preview.png) | Full crown and face visible, shoulders/upper chest framed; no waist or legs. |
| B: amber, wide | [scene.blend](C:/hive-work/demo/c5d/output/workorders/wo-79b40baf7e094a85/step-1/attempt-1/scene.blend) | [720 × 1280 PNG](C:/hive-work/demo/c5d/output/workorders/wo-79b40baf7e094a85/step-1/attempt-1/preview.png) | Full character, feet, sceptre, stage and surrounding background visible. |

A job `wo-a516e51bf652205b`; B job `wo-79b40baf7e094a85`. Both are `VERIFIED`, and their bound visual verdicts are `ACCEPTED`. The observer checked saved native state in a fresh Blender process, including material, camera, light type/energy/placement, geometry, packed image hash, render settings and output dimensions. The accepted manifests and original cutout hash were checked again after B and at handoff; all match.

| Identity | A SHA-256 | B SHA-256 |
| --- | --- | --- |
| Native scene | `b1e3d78065867c8b3dbc9e4fc6cf3b92de3b1c8609b48b194c49a4f08bfaa9f5` | `25c139eb0380b4c67b0bfc8733d0f380c6432c0a1c361bfba07ab96053496938` |
| Preview | `9d8349e0c08b25a539b75ff67f27fe77ce2ff8925e8d846ed7084bac93c36f31` | `78d1c5a9522bb5022cd9cb18e664b4a20c49487aca71020397509931c66feda7` |

Visual evidence: [A review](artifact-a-v2-visual-review.json), [B review](artifact-b-visual-review.json). Actual PNG pixel content reached the image-capable Codex coordinator through `view_image`. The exact provider model identifier was not exposed by that tool. This was development review, separate from the text-only resident HIVE model. Immutable runtime receipts still say `visual_review_pending:true`; the separate hash-bound visual receipts resolve acceptance for these specific images. No general automated local vision capability is claimed.

## Execution and retained procedure

1. A entered through `work submit` with the normal registry and `composition.mode: local`. The resident GPT-OSS model chose `studio_softbox` from two authorized lighting actions. Purple/tight args came from the validated request. After native execution, the model received actual structural observation facts and returned a completion verdict. Final A used two calls and 1,322 tokens.
2. The existing Store retained recipe, episode and demonstrated procedure `artifacts/437f9eb6f2378777571f9fae259a6055c1c828dae6655d744fc0b1d06da43903.json`. Capabilities, pinned executables/scripts, input lineage, action, args and observations are linked by those immutable records.
3. The scheduled HIVE supervisor was actually restarted to PID **32104**, and accepted A remained recoverable. See [restart receipt](supervisor-restarted.stdout.json) and [post-restart inspection](artifact-a-after-restart.stdout.json).
4. An ordinary related submission changed args to amber/wide and supplied **no internal recipe ID**. Retrieval matched family `29d575837b81f0cdcb25e78b` and selected A's procedure. B reports **`parameterized_reuse`**, zero model calls and zero inference tokens. Frozen registries, including paths, pins and `cwd`, were verified identical. This uses composition retrieval; the named `work reuse` interface still freezes args.
5. B's fresh native observation and separate visual review passed. A, the approved cutout, and previous recipe versions remain unchanged. [Acceptance record](artifact-acceptance.json) maps every E1–E7 criterion to evidence; [canonical handoff refs](canonical-handoff-refs.json) locates the persisted packet.

## Commands and recovery

The exact executed argv, cwd, environment, timing and return code are in the `*-submit.command.json`, `*-run.command.json`, `*-inspect.command.json` and supervisor receipts. The source [runbook](../../docs/ENGINE_RUNBOOK.md) covers reproduction, lock reconciliation, immutable output handling and recipe rollback.

```powershell
Set-Location 'C:/hive-work/cmp'
$env:PYTHONPATH='C:/hive-work/cmp/src'
$hivePython='C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe'
& $hivePython -m hive --store C:/hive-work/demo/c5d work inspect wo-a516e51bf652205b
& $hivePython -m hive --store C:/hive-work/demo/c5d work inspect wo-79b40baf7e094a85
& $hivePython -m hive --store C:/hive-work/demo/c5d work resources
& $hivePython -m hive --store C:/hive-work/demo/c5d supervisor status
```

Historical submit commands used `--contract build/engine-20261204/artifact-a-v2.order.json` and `artifact-b.order.json`, both with `--registry configs/engine-tools.example.json`; each was followed by `work run --job` using its returned ID. The validation window is now closed. These receipts do not authorize another inference campaign. For editing, copy an entire accepted attempt directory first: its relative `//preview.png` render destination follows the copy. Directly rendering into an accepted directory would invalidate its immutable preview.

The adapter accepts fixed scene operations and exact enums, not model-written commands. Source and output locks serialize writers. Known errors release owned locks; uncertain outcomes keep them and become `AdapterInterrupted`/BLOCKED, without trying the next action. Output hashes are checked after fresh observation. Process-tree cleanup, a 15-second internal timeout margin and isolated Blender user/temp folders bound execution. This is trusted native code, **not an OS filesystem sandbox**. Long-job editor-native cancellation/progress is unavailable; wrapper cancellation, action markers and inspection provide reconciliation. The prototype lock root is the canonical c5d Store; it is not yet a configurable multi-store engine service.

## Provider and component status

| Component | Status | Evidence or limit |
| --- | --- | --- |
| Native Blender creation/reopen | IMPLEMENTED_AND_EXERCISED | Blender 4.5.10 LTS, build `6dc0b208d1b5`; real canonical A/B jobs. |
| Model decision and retained procedural reuse | IMPLEMENTED_AND_EXERCISED | Resident GPT-OSS chose lighting; B retrieved A after restart. |
| Coordinator visual acceptance | IMPLEMENTED_AND_EXERCISED | Actual PNG content, findings and native/preview hashes recorded. |
| Resource admission and early window closure | IMPLEMENTED_AND_EXERCISED | Existing canonical leases, no reset, closed with zero outstanding reservations. |
| Unknown-outcome recovery code | IMPLEMENTED_NOT_EXERCISED on a live timeout | Focused unit tests and independent code review passed; no artificial live failure was induced. |
| Research correction | IMPLEMENTED_AND_EXERCISED | Existing job `wo-0deb5bee1f306fa0` resumed retained source and accepted the `styles` correction. |
| Inkling candidate profile | IMPLEMENTED_NOT_EXERCISED | Disabled `thinkingmachines/Inkling-2-Mini` profile; local inference/training readiness BLOCKED. |
| Unity | BLOCKED | Editor/project 6000.6.8f1 located; configured compatible bridge not verified. |
| Unreal / Unsloth / official Blender MCP | NOT_STARTED | No exercised integration; existing native/LM Studio route retained. |
| Adapter weight update | BLOCKED | Exact trainable base, held-out data, trainer and serving selection missing. No parameters updated. |
| Native OpenGame | BLOCKED | Partial pinned source and dependency closure; actual native entry-point probe failed. |

The Blender executable and scene script hashes are in each engine receipt. The model file is GPT-OSS 20B MXFP4, 12,109,565,632 bytes, SHA-256 `65d06d31a3977d553cb3af137b5c26b5f1e9297a6aaa29ae7caa98788cde53ab`; endpoint `localhost:1234/v1`. LM Studio lists selected installed runtime `llama.cpp-win-x86_64-nvidia-cuda12-avx2@2.83.0`; the residency response does not establish the loaded runtime's exact Git build. No model download, swap or reload occurred. Inkling's upstream revision is `fcd43a4241eb71e9f56f5f4d4bb125438cc613d9`; local quantization, projector, runtime, template and offload remain unverified. [Provider receipt](provider-readiness.json) retains primary-source URLs and local consequences.

## Validation, corrections and preserved failures

The independent Claude Opus 5.5 review initially found two blockers: known failures leaked locks, and nonzero exits discarded unknown-outcome evidence. One focused repair fixed both, the relative render path, observer hash checks and timeout handling. The [independent recheck](independent-review-2.json) passed with no blockers. It was a separate Claude Max subscription session; the reviewer inspected code and receipts and did not claim to execute tests.

Current evidence includes 45 initial affected checks, 22 provider/dispatch checks, 31 final adapter/work-order checks reported by the implementation worker, and 20 window-closure checks. These scopes overlap and must not be added as a unique test count. XML receipts exist for 45/22/20; the 31 result is worker tool evidence, not an independent execution by the reviewer. [Two Tester Army CLI journeys](e2e/report.json) passed after the core changes, exercising persistence/recovery/reuse/rollback with fixtures. Actual native engine acceptance comes from A/B, not mocks. The historical 149-test result was not rerun. [Verification summary](verification-summary.json) records coverage and limits.

Preserved prior real runs: `wo-84e9610e90cd7d03` had too-loose framing and was superseded after visual inspection; `wo-60061e0b8bfbb6f9` produced a structurally accepted native result but hit an immutable workflow-name collision. A new workflow name produced final A without overwriting history. Their inference costs remain charged. A day-cap pre-dispatch refusal used zero tokens and remains recorded. Manual Blender fixtures are labeled development work and excluded from the runtime demonstration.

## Resource and budget result

The RTX 5070 Ti reports 16,303 MiB and system RAM 65,438 MiB. Across 101 resource samples spanning all four real engine runs, observed peak total GPU allocation was **12,824 MiB**, minimum free GPU **3,479 MiB**, and minimum available RAM **8,314 MiB**. This includes the resident model, desktop and OBS; isolated model peaks and sub-sample transients are unknown. The existing gate now reserves 2,048 MiB plus a 512 MiB request estimate. Blender used CPU, four threads and 12 samples.

Representative OBS `Bestiary Studio Part 2` / `Bestiary Calls` preview stayed at 30fps with zero new skipped render frames during sampled runs. Recording and streaming were inactive, so encoding coexistence is unverified. Final A/B body wall times were **19.375s / 14.829s**, including native setup; isolated render timing is unknown. A's two warm model calls took **7.040s / 7.065s**. Cold load and unload timing were not measured. The existing loaded model context remained **32,768**, with HIVE requests capped at 4,096 input and 1,024 reply tokens; no claim is made that the resident context was reduced to 8,192. [Resource receipt](resource-summary.json).

Runtime use was **6,744/24,000 tokens**: 6,071 input + 673 output, nine actual model requests, plus one zero-token pre-dispatch refusal in the settled call count. Engine attempts including superseded runs used 3,967; the research correction used 2,777. Final A/B alone used 1,322/0. Amortized engine cost including rework was 1,983.5 tokens per final native artifact. New model active time was 67.563s. Cached runtime input was not exposed separately.

The explicit authorization replaced development-token caps and retained the finite time/dispatch/spend limits. At the ledger snapshot, active elapsed time was **51.0 minutes** including an estimated three initial preparation minutes; waiting for Ian's authorization was excluded. Deadline: **19:11 UTC**. Five productive worker assignments plus two rejected launcher attempts total a conservative **7/8 attempts**, maximum three agents concurrently. Additional metered spend: **$0**; subscription invoice allocation unknown.

The current coordinator's provider snapshot reports **14,675,335 input**, **14,040,832 cached input (subset)**, **80,786 output**, **14,756,121 total**. It includes pre-approval work and excludes worker totals and later handoff calls. Earlier project/coordinator history is preserved, not reset. These are partial provider counts, not a whole-project cost audit. Exact worker token totals, retrieved-byte accounting and per-call context enforcement are unavailable. The host did not enforce the requested 8,000-input/500-token-summary caps during context replay/compaction; packet compliance is not claimed. Cached share is recorded separately and is not an exact repeated-input metric.

The window closed at **18:13:37 UTC**, retaining **17,256 unused tokens** and every historical counter. No live or unknown leases remain, and usage stayed unchanged after service restoration. Supervisor PID **36860** is alive, scheduled task enabled, pause/stop false. OBS was originally closed; its original `Untitled` collection / `Full shot` program was restored. File → Exit closed the window; an owned process lingered during websocket shutdown and was terminated only after checking PID, executable and creation time. No other application was stopped. Resident LM Studio was retained. See [closure](validation-window-closed.stdout.json), [service](supervisor-restored.stdout.json), [OBS restoration](obs-restored.json) and [OBS closure](obs-closed.json).

## Inherited continuations and consolidation

The old research source remains immutable: `gala.css`, SHA-256 `78b4a317385870d79c3c1493b04b1d9dcbb7b087c71c02a3136b2cb9d763c6ca`, retrieved 04:39:55 UTC. The model corrected `page` to `styles`, and the fixed observer accepted CSS URL coverage. [The audit](C:/hive-work/demo/c5d/output/workorders/wo-0deb5bee1f306fa0/step-1/attempt-2/audit.md) includes font URLs even though there are no background-image URLs. Missing files are missing from the scoped copied fragment; this is not proof of missing files on the live website. The retained procedure links source evidence to the demonstrated correction.

Training now has **seven qualified examples from three source groups**, with three excluded examples. Every persisted group is `train`; an untouched held-out group is missing. The serving GGUF is not an exact trainable checkpoint. The selected Python lacks torch, transformers, peft and safetensors; tokenizer/template, target modules, output format, actual LM Studio adapter selection and cache identity are unresolved. [Training specification](training-job.json) preserves a maximum 30 steps / 600 seconds and an explicit output path. Its `work adapter-plan` preflight is executable and the prerequisite queue is persisted. **There is no runnable trainer command or weight-update result yet**; these are explicit missing implementation/prerequisites, not a trained adapter. Owner: HIVE training prerequisite lane.

OpenGame donor `nexu-io/opengame` is pinned to `04d426f094d2a77374c3f3307514343dc63d6c9b` but only partially retained. Node v24.19.0 meets its declared >=22.18.0 requirement. `node --experimental-strip-types mcp.ts` failed with `ERR_MODULE_NOT_FOUND` for `shared/inline-video-result.js`; `@modelcontextprotocol/server@2.4.0` and a lockfile are also absent. [Its continuation](provider-readiness.json) gives exact argv/cwd, a separate pinned source-recovery path, capacity precondition and expected outputs. Owner: HIVE OpenGame dependency lane; blocked record retained in the canonical Store with automatic dispatch disabled. No native OpenGame project or capture was produced.

This increment reuses canonical queue, supervisor, provider dispatch, Store, recipes and resource accounting. It adds **34,545 bytes** of provider code/registry and **63,088 net bytes** across all owned code/config/tests/runbook versus the parent. Added external dependencies/model bytes: **0**; claimed reclaimed disk: **0**. Existing original storage and the wider consolidation ledger remain intact. This is a necessary capability addition, not a new size-reduction claim or completion of the wider consolidation roadmap. [Measured footprint](consolidation-effect.json).
