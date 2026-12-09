"""Write the human handoff from validated current receipts."""
import importlib.util
import json
from pathlib import Path
import shutil
import sys
from datetime import datetime, timezone

ROOT=Path('C:/hive-work/cmp')
BASE=ROOT/'build/engine-20261204'
sys.path.insert(0,str(ROOT/'src'))
from hive.storage import Store

def read(name):
    return json.loads((BASE/name).read_text(encoding='utf-8-sig'))

def save_text(name,text):
    path=BASE/name
    if path.exists() and not (BASE/'history'/name).exists():
        shutil.copy2(path,BASE/'history'/name)
    path.write_text(text,encoding='utf-8')

budget=read('current-state-and-budget.json')
acceptance=read('artifact-acceptance.json')
footprint=read('consolidation-effect.json')
resources=read('resource-summary.json')
artifacts=acceptance['artifacts']
a,b=artifacts.values()
revision=budget['source']['head']
tokens=budget['development']['latest_snapshot']['total_token_usage']
research=read('inherited-lanes.json')['research']
store=Store('C:/hive-work/demo/c5d')
try:
    receipt_refs={name:store.put_artifact(read(name)) for name in ('artifact-acceptance.json','training-job.json','provider-readiness.json','inherited-lanes.json')}
    # Persist blocked continuation records without making them runnable jobs.
    training=store.get('composition/adapter_task')
    if training:
        training['job_spec_ref']=receipt_refs['training-job.json']
        training['precise_holdout_blocker']='All three groups are train; an untouched held-out group is missing.'
        store.set('composition/adapter_task',training)
    store.set('composition/provider_task/native-opengame',{'state':'BLOCKED','owner':'HIVE OpenGame dependency lane',
        'spec_ref':receipt_refs['provider-readiness.json'],'automatic_dispatch':False})
    store.set('composition/engine_campaign/hive-engine-build-20261204',{'status':'IMPLEMENTED_AND_EXERCISED',
        'source_revision':revision,'refs':receipt_refs,'validation_window_closed':True})
finally:
    store.close()
(BASE/'canonical-handoff-refs.json').write_text(json.dumps(receipt_refs,indent=2)+'\n',encoding='utf-8')

report=f'''# HIVE native Blender engine result — 4 December 2026

**The chosen engine milestone E1–E7 is complete.** Ordinary HIVE requests produced editable A and B, the saved files were reopened by Blender, the coordinator visually accepted the actual previews, and B reused A's procedure after a real HIVE restart. This is an editable 2.5D Prompt Emperor scene template using the existing cutout, with camera, lights, accent material and packed image. It is not a rig, animation, weight-learning result or production promotion.

Integrated local revision: **`{revision}`**, branch `build/prototype`, checkout `C:/hive-work/cmp`. Parent: `0c1dfbb2bfc9b15e79e1c46c6935912c4233cfcf`. Canonical Store: `C:/hive-work/demo/c5d`. Tracked source is clean after the scoped commit; preexisting untracked history and this local evidence packet are retained. The earlier [published composition checkpoint](https://mominc.online/hive/notes/COMPOSITION/) remains historical; this increment was not pushed or published.

## Accepted artifacts

| Result | Editable source | Preview | Outcome |
| --- | --- | --- | --- |
| A: purple, tight | [scene.blend]({Path(a['native']).as_posix()}) | [720 × 1280 PNG]({Path(a['preview']).as_posix()}) | Full crown and face visible, shoulders/upper chest framed; no waist or legs. |
| B: amber, wide | [scene.blend]({Path(b['native']).as_posix()}) | [720 × 1280 PNG]({Path(b['preview']).as_posix()}) | Full character, feet, sceptre, stage and surrounding background visible. |

A job `{a['job_id']}`; B job `{b['job_id']}`. Both are `VERIFIED`, and their bound visual verdicts are `ACCEPTED`. The observer checked saved native state in a fresh Blender process, including material, camera, light type/energy/placement, geometry, packed image hash, render settings and output dimensions. The accepted manifests and original cutout hash were checked again after B and at handoff; all match.

| Identity | A SHA-256 | B SHA-256 |
| --- | --- | --- |
| Native scene | `{a['hashes']['scene.blend']}` | `{b['hashes']['scene.blend']}` |
| Preview | `{a['hashes']['preview.png']}` | `{b['hashes']['preview.png']}` |

Visual evidence: [A review](artifact-a-v2-visual-review.json), [B review](artifact-b-visual-review.json). Actual PNG pixel content reached the image-capable Codex coordinator through `view_image`. The exact provider model identifier was not exposed by that tool. This was development review, separate from the text-only resident HIVE model. Immutable runtime receipts still say `visual_review_pending:true`; the separate hash-bound visual receipts resolve acceptance for these specific images. No general automated local vision capability is claimed.

## Execution and retained procedure

1. A entered through `work submit` with the normal registry and `composition.mode: local`. The resident GPT-OSS model chose `studio_softbox` from two authorized lighting actions. Purple/tight args came from the validated request. After native execution, the model received actual structural observation facts and returned a completion verdict. Final A used two calls and 1,322 tokens.
2. The existing Store retained recipe, episode and demonstrated procedure `{a['composition']['retained_update']}`. Capabilities, pinned executables/scripts, input lineage, action, args and observations are linked by those immutable records.
3. The scheduled HIVE supervisor was actually restarted to PID **32104**, and accepted A remained recoverable. See [restart receipt](supervisor-restarted.stdout.json) and [post-restart inspection](artifact-a-after-restart.stdout.json).
4. An ordinary related submission changed args to amber/wide and supplied **no internal recipe ID**. Retrieval matched family `{a['composition']['family']}` and selected A's procedure. B reports **`parameterized_reuse`**, zero model calls and zero inference tokens. Frozen registries, including paths, pins and `cwd`, were verified identical. This uses composition retrieval; the named `work reuse` interface still freezes args.
5. B's fresh native observation and separate visual review passed. A, the approved cutout, and previous recipe versions remain unchanged. [Acceptance record](artifact-acceptance.json) maps every E1–E7 criterion to evidence; [canonical handoff refs](canonical-handoff-refs.json) locates the persisted packet.

## Commands and recovery

The exact executed argv, cwd, environment, timing and return code are in the `*-submit.command.json`, `*-run.command.json`, `*-inspect.command.json` and supervisor receipts. The source [runbook](../../docs/ENGINE_RUNBOOK.md) covers reproduction, lock reconciliation, immutable output handling and recipe rollback.

```powershell
Set-Location 'C:/hive-work/cmp'
$env:PYTHONPATH='C:/hive-work/cmp/src'
$hivePython='C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe'
& $hivePython -m hive --store C:/hive-work/demo/c5d work inspect {a['job_id']}
& $hivePython -m hive --store C:/hive-work/demo/c5d work inspect {b['job_id']}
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
| Research correction | IMPLEMENTED_AND_EXERCISED | Existing job `{research['job_id']}` resumed retained source and accepted the `styles` correction. |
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

The RTX 5070 Ti reports 16,303 MiB and system RAM 65,438 MiB. Across {resources['observed_samples']} resource samples spanning all four real engine runs, observed peak total GPU allocation was **12,824 MiB**, minimum free GPU **3,479 MiB**, and minimum available RAM **8,314 MiB**. This includes the resident model, desktop and OBS; isolated model peaks and sub-sample transients are unknown. The existing gate now reserves 2,048 MiB plus a 512 MiB request estimate. Blender used CPU, four threads and 12 samples.

Representative OBS `Bestiary Studio Part 2` / `Bestiary Calls` preview stayed at 30fps with zero new skipped render frames during sampled runs. Recording and streaming were inactive, so encoding coexistence is unverified. Final A/B body wall times were **19.375s / 14.829s**, including native setup; isolated render timing is unknown. A's two warm model calls took **7.040s / 7.065s**. Cold load and unload timing were not measured. The existing loaded model context remained **32,768**, with HIVE requests capped at 4,096 input and 1,024 reply tokens; no claim is made that the resident context was reduced to 8,192. [Resource receipt](resource-summary.json).

Runtime use was **6,744/24,000 tokens**: 6,071 input + 673 output, nine actual model requests, plus one zero-token pre-dispatch refusal in the settled call count. Engine attempts including superseded runs used 3,967; the research correction used 2,777. Final A/B alone used 1,322/0. Amortized engine cost including rework was 1,983.5 tokens per final native artifact. New model active time was 67.563s. Cached runtime input was not exposed separately.

The explicit authorization replaced development-token caps and retained the finite time/dispatch/spend limits. At the ledger snapshot, active elapsed time was **{budget['active_elapsed_s']/60:.1f} minutes** including an estimated three initial preparation minutes; waiting for Ian's authorization was excluded. Deadline: **19:11 UTC**. Five productive worker assignments plus two rejected launcher attempts total a conservative **7/8 attempts**, maximum three agents concurrently. Additional metered spend: **$0**; subscription invoice allocation unknown.

The current coordinator's provider snapshot reports **{tokens['input_tokens']:,} input**, **{tokens['cached_input_tokens']:,} cached input (subset)**, **{tokens['output_tokens']:,} output**, **{tokens['total_tokens']:,} total**. It includes pre-approval work and excludes worker totals and later handoff calls. Earlier project/coordinator history is preserved, not reset. These are partial provider counts, not a whole-project cost audit. Exact worker token totals, retrieved-byte accounting and per-call context enforcement are unavailable. The host did not enforce the requested 8,000-input/500-token-summary caps during context replay/compaction; packet compliance is not claimed. Cached share is recorded separately and is not an exact repeated-input metric.

The window closed at **18:13:37 UTC**, retaining **17,256 unused tokens** and every historical counter. No live or unknown leases remain, and usage stayed unchanged after service restoration. Supervisor PID **36860** is alive, scheduled task enabled, pause/stop false. OBS was originally closed; its original `Untitled` collection / `Full shot` program was restored. File → Exit closed the window; an owned process lingered during websocket shutdown and was terminated only after checking PID, executable and creation time. No other application was stopped. Resident LM Studio was retained. See [closure](validation-window-closed.stdout.json), [service](supervisor-restored.stdout.json), [OBS restoration](obs-restored.json) and [OBS closure](obs-closed.json).

## Inherited continuations and consolidation

The old research source remains immutable: `gala.css`, SHA-256 `78b4a317385870d79c3c1493b04b1d9dcbb7b087c71c02a3136b2cb9d763c6ca`, retrieved 04:39:55 UTC. The model corrected `page` to `styles`, and the fixed observer accepted CSS URL coverage. [The audit]({Path(research['artifact']).as_posix()}) includes font URLs even though there are no background-image URLs. Missing files are missing from the scoped copied fragment; this is not proof of missing files on the live website. The retained procedure links source evidence to the demonstrated correction.

Training now has **seven qualified examples from three source groups**, with three excluded examples. Every persisted group is `train`; an untouched held-out group is missing. The serving GGUF is not an exact trainable checkpoint. The selected Python lacks torch, transformers, peft and safetensors; tokenizer/template, target modules, output format, actual LM Studio adapter selection and cache identity are unresolved. [Training specification](training-job.json) preserves a maximum 30 steps / 600 seconds and an explicit output path. Its `work adapter-plan` preflight is executable and the prerequisite queue is persisted. **There is no runnable trainer command or weight-update result yet**; these are explicit missing implementation/prerequisites, not a trained adapter. Owner: HIVE training prerequisite lane.

OpenGame donor `nexu-io/opengame` is pinned to `04d426f094d2a77374c3f3307514343dc63d6c9b` but only partially retained. Node v24.19.0 meets its declared >=22.18.0 requirement. `node --experimental-strip-types mcp.ts` failed with `ERR_MODULE_NOT_FOUND` for `shared/inline-video-result.js`; `@modelcontextprotocol/server@2.4.0` and a lockfile are also absent. [Its continuation](provider-readiness.json) gives exact argv/cwd, a separate pinned source-recovery path, capacity precondition and expected outputs. Owner: HIVE OpenGame dependency lane; blocked record retained in the canonical Store with automatic dispatch disabled. No native OpenGame project or capture was produced.

This increment reuses canonical queue, supervisor, provider dispatch, Store, recipes and resource accounting. It adds **{footprint['new_provider_code_and_registry_bytes']:,} bytes** of provider code/registry and **{footprint['source_config_test_doc_delta_bytes']:,} net bytes** across all owned code/config/tests/runbook versus the parent. Added external dependencies/model bytes: **0**; claimed reclaimed disk: **0**. Existing original storage and the wider consolidation ledger remain intact. This is a necessary capability addition, not a new size-reduction claim or completion of the wider consolidation roadmap. [Measured footprint](consolidation-effect.json).
'''
save_text('ENGINE_BUILD_RESULT.md',report)
save_text('CHECKPOINT.md',f'''# HIVE engine checkpoint

Local source `{revision}` on `build/prototype`; no publication. Native Blender milestone E1–E7 complete: A `{a['job_id']}` purple/tight and B `{b['job_id']}` amber/wide accepted, with native/preview hashes, fresh reopen observations and actual coordinator image review. B retrieved A's procedure after supervisor restart with zero model calls. Both output manifests and the original cutout remain intact.

Read `ENGINE_BUILD_RESULT.md`, `artifact-acceptance.json`, `canonical-handoff-refs.json` and `docs/ENGINE_RUNBOOK.md`. Independent Claude recheck passed. Research job `{research['job_id']}` is now VERIFIED. Training remains blocked on heldout/base/trainer/serving compatibility; native OpenGame remains blocked on incomplete source/dependencies. Exact continuations are in `training-job.json` and `provider-readiness.json` and referenced in the canonical Store.

Runtime 6744/24000 tokens; window closed 18:13:37 UTC with no live/unknown leases. Supervisor PID36860 alive, scheduled task enabled, control normal; original OBS collection restored and owned instance stopped. Existing model remains resident. Five productive assignments, two rejected launch attempts, conservative7/8; USD0 additional metered spend. Development caps were explicitly replaced by Ian; partial provider telemetry and context-enforcement limitations are retained. No campaign background continuation.
''')
print(json.dumps({'report':str(BASE/'ENGINE_BUILD_RESULT.md'),'revision':revision,'canonical_refs':receipt_refs},indent=2))
