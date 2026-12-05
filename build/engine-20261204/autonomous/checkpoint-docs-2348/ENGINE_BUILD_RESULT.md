# HIVE autonomous build and pressure-test campaign

**Checkpoint: 2026-12-04 23:19 UTC. Operational local candidate; final validation is still running.** This section covers the newly authorized approximately four-hour campaign. The earlier native Blender report is preserved verbatim below and describes a separate milestone. Its old time, dispatch and campaign-token limits were superseded by the attached directive, not reinstated here.

## Exact candidate and execution state

Active checkout is `C:/hive-work/cmp`, branch `build/prototype`, canonical Store `C:/hive-work/demo/c5d`. The starting integrated revision was `e6c19f1a42b60c3a7423d91f0c09c69f838139cf`; current runtime revision is `5ce05bb04357a78ab68a04905d814949c6afb729`. `D:/Repos/hive-ai` was not the active checkout. Changes are local commits; there was no push, deployment or live MOM change.

Engineering began about **20:47 UTC on 4 December**; final duration will be recorded after verification. The existing `HIVE-supervisor-c5d` scheduled service is enabled and operational, now PID `33260`, with the registered original store and launcher. One GPT-OSS20B model remains loaded with its exact original configuration after the measured model lifecycle experiments. The 85-minute offered-workload window and a frozen full-suite run are still active. See [current handoff](HIVE_RESUME_HANDOFF.md) for commands, process identity, evidence and remaining work.

The single existing queue, gateway, immutable artifact store, model dispatch and accounting authority were extended. Campaign authority `hive-autonomous-20261204` removes inherited aggregate local campaign caps and treats four hours as a planning target. Actual context capacity, operation deadlines, physical resource admission, the emergency stop and paid-provider refusal remain enforced. Added expenditure is **$0**; subscription invoice allocation and unavailable cache counters are not invented.

## Implemented and directly exercised

| Area | Result and direct evidence |
| --- | --- |
| Durable work and recovery | Real queued work runs through the existing observer/router/tool/verifier pipeline. Winning claims now persist an atomic RUNNING history event with owner/start-token evidence. Designated worker termination and hung-tool cases ended explicitly BLOCKED, and a following ordinary job verified. Old completed records were not backfilled. |
| Verification and source repair | Real local models produced staged source patches with forward/rollback and executable-check evidence. Failed source attempts remain FAILED. The new Python final-batch guard rejected an observed indentation-breaking edit before writes; it preserves syntax, not behavioral correctness. |
| Memory and transfer | A genuine Coach-source procedure transferred to two related sources held out from that bounded transfer experiment: both memory arms needed two attempts versus three for controls, with exact output bytes checked. The separate first A/B acceptance demonstrated retained citation after restart. This is reusable procedure memory, not weight training. |
| Model dispatch and lifecycle | Full loaded configurations and registered on-disk weight-file identities are verified; this is not GPU-resident byte attestation. Guarded native SDK operations retain requested residents, enforce physical headroom, track uncertainty and settle usage. Five measured lifecycle operations completed with content-addressed acknowledgments; the original GPT configuration was restored. |
| Small resident models | An explicitly enabled two-model experiment produced eight successful diagnostics, including three parallel pairs. Native state samples show overlapping generation; GPU kernel overlap and KV-cache reuse were not observable. The trial was disabled afterward. |
| Maintenance | Pause/stop/arriving work yields between safe units. Exact yielded/interrupted records are archived before cadence-slot reuse. Real incoming work verified, and the preserved yielded cycle later resumed and completed; completion does not imply successful learning. |
| Operator visibility | Actual queue, blocker, resource and source-job state is exposed through the existing CLI. Eight additional status/resource requests under shared load all returned valid JSON. This is CLI evidence, not an interactive UI usability test. |

Source changes are concentrated in `src/hive/{model_dispatch,resource_leases,m2_model,work_orders,compositions,source_workflow,supervisor,maintenance,discovery,local_profile,cli}.py`, `configs/model_dispatch.json`, and bounded campaign scripts/tests. The 12 local commits and 53 changed paths are exported in the [source change manifest](autonomous/source-change-manifest.json), with a portable binary-safe patch whose read-only reverse applicability check passed against the exact source revision. Measurement scripts submit ordinary contracts and observe the same service; they are not a second execution engine or permanent service.

## Verification already completed

- The ten-minute burst submitted **100 distinct jobs** across **38 source contents**, with 62 repeated-content requests. All 100 reached VERIFIED after draining. Independent checks rehashed all inputs and output archives, tested CRC and exact member bytes: **689 archive members, zero mismatches**. Created-to-terminal latency was median 28 s, nearest-rank p95 69 s, maximum 75 s (whole-second record precision). It overlapped the longer workload and a planned restart, so it is not an isolated throughput comparison.
- Original acceptance A, B-memory, B-control and C, held out from this campaign's debugging, all passed the frozen independent oracle. Four final-candidate repeats also passed after the 38.418-second controlled pause/restart. Repeat B-memory used an older verified procedure, not repeat A's new procedure; no repeat A-to-B transfer or causal speed benefit is claimed. See [original acceptance](autonomous/independent-acceptance/RESULT.md) and [repeat acceptance](autonomous/final-acceptance-repeat/RESULT.md).
- Earlier accepted Blender A/B files were reopened in fresh Blender processes without changing the immutable artifacts: [independent regression](independent-blender-regression.md).
- Independent integration review ran **115 focused boundary tests**, then separately verified the UTF-8 correction and ten claim-history/safe-process checks. These test scopes overlap other worker runs and must not be added into a unique total: [review and dispositions](autonomous/final-integration-review.md).
- The first frozen broad run at `7ec6064` finished **2,454 passed, 28 failed, 24 skipped**. Dated campaign fixtures, backend expectations, PID-reuse assumptions and evaluator-data prerequisites were repaired with focused evidence. Two temporary filesystem/Git failures remain unexplained despite a 16-test focused pass. The replacement full run at `55cf917` remains in progress; later UTF-8 and claim-history commits have separate targeted coverage, not exact-HEAD full-suite coverage.

## Failures, limits and unfinished validation

The first sustained harness exited early after an unsafe Windows `os.kill(pid, 0)` liveness probe. Its failure was retained and the harness now uses the existing Windows-safe process/start-token helpers. The corrected 85-minute run remains active. Two planned supervisor pauses occurred during offered load and will be included in the final measurements. Old work-order histories cannot supply canonical queue-wait measurements; only new post-restart claims can.

Three maintenance-source model attempts failed the unchanged behavioral checker, including one counterexample-guided attempt. The syntax guard prevented invalid Python on the later attempts but did not solve their behavior. Readiness coding failures and the truncated Qwen source attempt remain in the ledger. Failed model patches were not applied automatically to the parent checkout.

Shared-base LoRA switching and model-weight training were **NOT RUN**: the inspected installation has no exercised compatible train/serve path. The existing trainable ranker has two grounded labels from one source group and no checkpoint; readiness was not weakened to manufacture training. Conflicting-specialist arbitration was NOT RUN: the existing model route is advisory, and role labels on redundant candidate repairs would not establish an actual conflict or automated arbitration. Desktop/OBS stress, general local vision, Android visual acceptance, GPU kernel concurrency and unreported cache behavior are not established. Two older source deliveries still await Android visual evidence.

The final verdict will use the completed pressure window, all failures, final regression output and a fresh operational snapshot. It will not equate elapsed time, model responses, a memory write or a passing mock test with verified useful work. Supporting reports: [pressure matrix](HIVE_PRESSURE_TEST_RESULTS.md), [learning and lifecycle](HIVE_LEARNING_AND_MODEL_LIFECYCLE.md), and [resume handoff](HIVE_RESUME_HANDOFF.md).

---

## Preserved preceding native-engine milestone

The remainder is the previous report, preserved byte-for-byte. Its SHA-256 is `e331da00b0bea3dd021a884bfdbbadfb52d24474072be905ceec848148e26f8a` and its statements apply to its earlier checkpoint.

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
