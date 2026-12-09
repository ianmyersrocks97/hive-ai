# Native Blender work orders

The prototype uses the existing HIVE work-order runner, composition retrieval, Store and resource leases. `engine.blender.studio` runs a fixed Blender script to make an editable 2.5D caller studio from one approved PNG. It supports purple/amber accents, tight/wide cameras, and softbox/three-point lighting. This is native Python execution, not an exercised MCP connection or an OS sandbox.

The December 4 evidence packet is `build/engine-20261204/ENGINE_BUILD_RESULT.md`. Accepted source and previews live in the canonical `C:/hive-work/demo/c5d` Store, outside Git. The source branch is `build/prototype`; no public deployment accompanies this increment.

## Inspect the accepted results

Run from `C:/hive-work/cmp` in PowerShell:

```powershell
$env:PYTHONPATH='C:/hive-work/cmp/src'
$hivePython='C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe'
& $hivePython -m hive --store C:/hive-work/demo/c5d work inspect wo-a516e51bf652205b
& $hivePython -m hive --store C:/hive-work/demo/c5d work inspect wo-79b40baf7e094a85
& $hivePython -m hive --store C:/hive-work/demo/c5d work resources
& $hivePython -m hive --store C:/hive-work/demo/c5d supervisor status
```

A is purple/tight; B is amber/wide. Each has `scene.blend`, `preview.png` and `engine-receipt.json` under `output/workorders/JOB/step-1/attempt-1/`. Blender's independent observer reopens the saved file and verifies the packed image hash, camera, material, lights and preview dimensions. Input and output hashes are checked again after observation. Structural acceptance leaves `visual_review_pending:true`; the separately stored, image-bound coordinator visual receipts provide the accepted visual verdict for these two artifacts. A text-only local model is not a visual checker.

Copy the entire accepted attempt directory to a new working directory before interactive editing or rendering. The packed cutout travels with the `.blend`; its relative `//preview.png` render path follows the copy. Rendering directly in an accepted directory can overwrite its immutable preview and will fail its manifest verification.

## Submit another related request

The recorded commands below were exercised through the normal CLI. They are reproduction instructions, not an authorization to reopen the closed validation window. Future inference needs its own explicitly authorized finite allowance. Keep one supervisor writer or directed CLI runner active at a time.

```powershell
& $hivePython -m hive --store C:/hive-work/demo/c5d work submit --contract build/engine-20261204/artifact-a-v2.order.json --registry configs/engine-tools.example.json
& $hivePython -m hive --store C:/hive-work/demo/c5d work run --job wo-a516e51bf652205b
& $hivePython -m hive --store C:/hive-work/demo/c5d work submit --contract build/engine-20261204/artifact-b.order.json --registry configs/engine-tools.example.json
& $hivePython -m hive --store C:/hive-work/demo/c5d work run --job wo-79b40baf7e094a85
```

For a new submission use the job ID returned by that submission, a new immutable `save_as` name if the definition changes, and a new output attempt managed by HIVE. Never rerun a completed adapter body directly. The input directory must contain exactly `subject.png` and `scene-input.json`; the latter specifies schema `hive-blender-input-v1`, composition `framed-caller-studio`, the PNG SHA-256 and an integer `native_seed`. This capability does not admit in-directory research sources or arbitrary file paths.

The model chooses only `studio_softbox` or `studio_three_point`. The contract fixes `accent` and `framing`; model output cannot supply Python, commands or an unbounded scene operation. Pins cover the Python executable, adapter, scene script and Blender executable at submission. Updates to those files require a new submitted definition.

B used ordinary `work submit` with `composition.mode: replay`, the same registry and changed args. It supplied no internal recipe ID. Retrieval matched family `29d575837b81f0cdcb25e78b`, selected A's demonstrated procedure and reported `parameterized_reuse`. Keep the frozen registry identical, including resolved paths and `cwd`, or the family identity changes. The named `work reuse` interface freezes args and is not this changed-parameter path.

## Resource and service controls

The existing local profile requires 2,048 MiB of free GPU reserve plus an estimated 512 MiB request increment. HIVE serializes heavy leases; the serving LM Studio instance may expose a higher server concurrency, which is not HIVE's admission policy. Blender renders on CPU with four threads and 12 samples. The already resident GPT-OSS model was kept at its existing 32,768-token loaded context; requests used stricter input/reply limits. No model swap, unload or new weight download was performed.

The scheduled service is `HIVE-supervisor-c5d`. Use `supervisor pause`, `supervisor resume`, `supervisor stop` and `supervisor status`; use the existing scheduled task for process start/restart. Confirm its recorded process is alive before calling a restart complete. Keep the canonical Store path unchanged.

The campaign window `hive-engine-build-20261204` was closed through:

```powershell
& $hivePython -m hive --store C:/hive-work/demo/c5d work close-validation-window --authorization-id hive-engine-build-20261204 --reason 'Engine A/B and closure verified'
```

Closure retains the original grant and counters, refuses unsettled reservations and cannot be reversed by reusing the same authorization ID. Report the closed `window_end`, even when arithmetic unused tokens remain. No background inference continuation is authorized by this campaign.

## Failure and recovery

Known failures release only locks acquired by that process after Blender has been reaped. Uncertain outcomes, process timeouts and interrupts retain locks and block the job. The wrapper emits structured error evidence on stdout and stderr; `facts.outcome_unknown:true` becomes `AdapterInterrupted` and prevents an automatic next action. A 15-second internal margin leaves room before the outer process-tree timeout.

For a blocked or uncertain engine action:

1. Pause the supervisor and inspect the job, `.engine-control/body-started.json`, events, native logs and both lock records. Record the job, action, PID, generation and timestamps. `STARTED` with a dead wrapper is still uncertain.
2. Inspect the exact process identities and any Blender descendants. Do not clear locks while a matching writer might still be running. PID absence alone does not prove that output was not written.
3. Preserve the candidate and its hashes. Reopen a copy with Blender auto-execution disabled and inspect the output against the request. A successful render may already exist; never create an automatic duplicate to discover this.
4. When the outcome and absence of active writers are established, preserve the original lock bytes as evidence. Quarantine only the two exact owned lock files, after resolving each path within `C:/hive-work/demo/c5d/engine-locks` or the identified attempt directory and rechecking its generation. There is no automatic stale-lock deletion or reconciliation command in this prototype.
5. Record the reconciliation. If another execution is needed, create a separate authorized work order/output; do not erase the old action marker or candidate. Retain accepted A/B and prior recipe artifacts throughout.

Recipe rollback uses the existing `work recipe-rollback FAMILY --reason ...` command between jobs. It changes the selected procedure, not accepted files. Use `work inspect` and the immutable artifact references to recover A or B. Generic file-patch rollback is not a Blender undo implementation.

## Remaining providers and learning

`provider-readiness.json`, `training-job.json` and `inherited-lanes.json` in the evidence packet own the current continuation records. Unity's editor/project were located but no configured bridge was verified; Unreal was not verified. Inkling 2 Mini is a disabled candidate with unresolved local weights/projector/runtime/template/offload. Unsloth is not an installed or exercised provider in this increment.

Research job `wo-0deb5bee1f306fa0` now verifies the CSS-level correction using its retained source evidence. Adapter planning exports seven accepted examples from three source groups, but all groups are training groups. A held-out group, compatible owned trainable checkpoint/tokenizer/template, trainer packages and actual serving adapter selection remain missing. The preflight CLI is executable; a trainer command and a train-save-reload result are not available yet.

Native OpenGame remains separately blocked by its incomplete pinned source and dependency closure. Blender output does not satisfy OpenGame acceptance. Keep its donor immutable and use the explicit continuation in the evidence packet.

## Same-Body recovery (P02)

`engine.blender.studio` is `repeat_safe: false`, so new submissions run through the persistent Body (see
WORK_ORDER_RUNBOOK). `engine_tools._native` writes `.engine-control/<mode>-native.json` with Blender's PID and process
start token; the runner records it as the native handle. Replacing the supervisor process (the designated Mind) while
Blender renders leaves runner and Blender alive; the next supervisor instance claims a new generation, re-attaches to
the same invocation, runs the existing fresh observer and records `reattached`. Ending the scheduled task is a service
stop, not a Mind replacement. Changing `engine_tools.py` changes its registry pin: older BLOCKED jobs keep their old pin
and need a new order, never a silent re-pin.

Coordinator acceptance commands live in `build/engine-20261204/cohesive/p02-test-acceptance-helper.py`
(preflight, submit-mom, submit-probe, fault, mind-replace --kill [--restart], verify --case A|B, verify-held, reopen).
Restart the supervisor after deploying P02 source: a paused instance keeps the old modules in memory.

## Exercised P02 canonical recovery runbook

Canonical cases are recorded in `build/engine-20261204/cohesive/p02-acceptance-summary.json`. Use Python311 with explicit cwd `C:/hive-work/cmp`, `PYTHONPATH=C:/hive-work/cmp/src`, `PYTHONDONTWRITEBYTECODE=1`. The admitted helper `p02-test-acceptance-helper.py` used:

```
submit-mom
mind-replace --job wo-0ab27e440c0e0a7d --kill --restart --resume-queue --pause-after-reattach
verify --job wo-0ab27e440c0e0a7d --case A
reopen --job wo-0ab27e440c0e0a7d
submit-probe
fault --job wo-50796f748763f471
hold --job wo-50796f748763f471
restart
verify-held --job wo-50796f748763f471
resume-held --job wo-50796f748763f471
verify --job wo-50796f748763f471 --case B
reopen --job wo-50796f748763f471
```

These are receipts of completed labelled cases; do not blindly repeat fault controls on accepted jobs. The Mind replacement helper first pins the live canonical PID/start token and confirms a healthy runner/native identity, terminates only that Mind, then starts the same registered task. **Do not use Task Scheduler End/Stop or a tree kill while a Body runs**: that terminates the Body too. Ordinary restart uses cooperative stop and positively observes old-owner exit. Cancellation request, acknowledgement, native exit and resource release are separate facts. Unknown holds require proof of actual writer completion, never a dead Mind alone. Fresh observer reopen and actual image review are separate acceptance steps; append exact output hashes rather than editing earlier observer facts.

## Exercised P03 harness routes and operator recovery

P03 acceptance and exact receipts are in `build/engine-20261204/cohesive/p03-acceptance-summary.json` and `p03-route-coverage.json`. Use explicit cwd `C:/hive-work/cmp`, Python311, `PYTHONPATH=C:/hive-work/cmp/src`, and `PYTHONDONTWRITEBYTECODE=1`. Prefix these commands with `python -m hive --store C:/hive-work/demo/c5d`:

```
work harness-pending
work harness-status INVOCATION
work harness-supply INVOCATION --receipts HOST_RECEIPTS.json
work harness-reconcile RESERVATION --authority OPERATOR --evidence COMPLETION_PROOF
work disk-release RESERVATION --authority OPERATOR --evidence WRITER_EXIT_PROOF
work harness-supersede INVOCATION --authority OPERATOR --evidence OBSERVATION --native-proof NATIVE_PROOF.json
work reconcile JOB --step propose#N --redo --authority OPERATOR --evidence OBSERVATION --native-proof NATIVE_PROOF.json
```

Pending/status are read-only. For T3 routes, the authenticated parent owns delegate/read/control, records the actual provider/model and native task/thread/run/cursor receipts, then supplies them. HIVE does not create a second T3 session owner or daemon. Late callbacks remain evidence; an on-time durable result can be recovered after its deadline. Unknown usage stays unknown. Local gateway usage is authoritative; native output plus reasoning is a comparison, never added again.

Before supersede/redo, positively observe native execution and result writers stopped and resolve each matching model/disk hold through its own evidence path. A stop request, dead Mind, absent directory, parked source job, or empty hold list is insufficient. `--native-proof` takes a JSON object (or list for several invocations), schema `hive-harness-native-proof-v1`: exact invocation/task/operation/route/native request digest; native terminal state (`completed`, `interrupted`, `cancelled`), `active_run_id: null`, task/session/thread identity, last cursor or terminal receipt ref; observer and Unix time. T3 requires the provider, echoed request digest and every known task/thread identity. Local proof additionally binds the invocation directory, `writers.exited: true`, writer-exit evidence, and retained native session if present. The refusal prints the exact template. Proof is persisted and hashed; validation checks structure and binding, while the operator owns the truth of the observation. These commands stop nothing and do not implicitly release holds. `--accept` without a candidate records a diagnostic; it cannot bypass ordinary apply/check.

Local OpenCode read/edit/check passed on the pinned isolated historical input. Session `-s` resume remains unqualified. Candidate checks execute with user OS access; the post-run tree diff constrains delivered workspace changes and is not an OS sandbox. LM Studio logical resident identity and complete load configuration are captured; physical bundle-to-GGUF mapping is explicitly unverified. Preserve all native ledgers, session stores, failed candidates, forward/rollback patches and held evaluator boundaries.

For source reload, use the existing cooperative `p02-test-acceptance-helper.py restart` only after a fresh owner/start-token observation, global pause, and no healthy Body. It observes old-owner exit before starting the same registered task. Keep the boundary pause in place; never substitute a Task Scheduler End or tree kill for designated Mind replacement.
