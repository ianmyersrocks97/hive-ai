# Independent integration review — 4 December 2026

Assessment: **PASS for the reviewed integration repairs; PARTIAL for the full
campaign acceptance.** All four findings below were repaired and passed the
independent regressions. This reviewer did not author the engine repairs.
Source-workload acceptance, model measurements and the wider pressure matrix
remain the coordinator's ongoing work.

Lifecycle architecture follow-up: **PARTIAL** until switching uses the recorded
load configuration and a bounded, verified restore path. No actual lifecycle
mutation was executed by this reviewer.

Authorship update: this agent subsequently implemented the SDK lifecycle path
below at the coordinator's request. That change is **not independently reviewed
by its author**; Terra is the assigned independent reviewer. Earlier independent
findings and executed evidence retain their original scope.

SDK implementation checkpoint: `model_dispatch.lifecycle(...,
sdk_root='C:/hive-tools')` or environment `HIVE_LMSTUDIO_SDK_ROOT` selects the
pinned bridge. `cold-reload` automatically captures the complete current config
and refuses caller overrides. `load`/`switch` accept `target_config` with explicit
`contextLength`, `maxParallelPredictions`, GPU and cache settings. Estimation and
loading use the same supplied object; new-model resolved defaults are recorded.
Cold reload and original restoration require strict full deep equality.

One known-outcome restoration is allowed under the same lease and deadline.
Unknown children/server requests retain the latch without another load. SDK
and legacy CLI reconciliation now both require a durable successful server/CLI
acknowledgement in addition to child proof and exact idle inventory. Reaped
wrappers plus empty inventory are insufficient. SDK latch ownership persists
between phases and across known-outcome restoration.

Implementation validation: **48 focused tests passed in 16.56s**, including
legacy lifecycle, exact SDK configuration/restoration, pending server
reconciliation, loaded-probe redirect refusal, dispatch and previous independent
integration regressions. `git diff --check` and bridge syntax checks passed.
The new bridge's actual **read-only capture and estimate** both matched the
saved GPT20B configuration exactly; mutation behavior was only tested with
offline fakes. Evidence: `sdk-lifecycle-tests.xml`.

Target: `C:/hive-work/cmp`, branch `build/prototype`, base
`e6c19f1a42b60c3a7423d91f0c09c69f838139cf`, including the concurrent uncommitted
repairs. Original canonical store remains `C:/hive-work/demo/c5d`. No inference,
live lifecycle operation, paid API, publication, or live-store mutation was
performed by this reviewer. All test accounting was in temporary stores.

## Findings and repair verification

1. **[P1, repaired] Require process-tree guard proof even when the direct child is reaped.**
   `src/hive/model_dispatch.py`, `reconcile_lifecycle`, the
   `if not child.get("reaped")` branch. If lifecycle Popen succeeds but attaching
   its process-tree guard fails, cleanup can kill/reap the direct child while an
   already-created descendant survives. The receipt then has `guarded:false`,
   `reaped:true`. Reconciliation currently skips all guard checks for that record
   and clears admission after idle inventory. **Executed FAIL**:
   `test_crashed_owner_cannot_clear_unproven_or_live_child[phases3]` accepts the
   synthetic unguarded/reaped record instead of refusing it. Repair now checks
   guard proof for every mutation phase, including a reaped direct child.
   **Independent retest PASS.** The fixture tests admission decisions without
   launching a real orphan process.

2. **[P2, repaired during review] Apply the total local request deadline while reading headers.**
   `src/hive/m2_model.py`, `_local_response`, `_NO_REDIRECT.open` before the
   remaining-time loop. The new reader bounds body dripping, but urllib parses
   response headers before that loop. A slow response can keep resetting socket
   inactivity timeouts during header parsing. **Executed FAIL**:
   `test_local_dispatch_total_deadline_is_not_reset_by_response_chunks[headers]`:
   a real loopback server drips headers in five-byte chunks every 40ms; a 100ms
   request only raises after approximately 344ms, beyond the asserted 300ms
   tolerance. The parent then added a socket-shutdown deadline covering header
   and body reads: **both regressions now PASS**. The old unbounded socket-read
   behavior predates this campaign; the header gap affected the initial repair's
   entire-response deadline claim and is retained here as repair provenance.

3. **[P2, repaired] Exclude work-order action routes from a no-memory comparison.**
   `src/hive/compositions.py`, `attach`'s `use_memory` filtering, and
   `src/hive/work_orders.py`, `run_job`'s `ROUTES` retrieval. The new
   `use_memory:false` omits composition procedures and active recipes, but a
   replay still receives the successful action sequence from work-order memory.
   **Executed FAIL**:
   `test_no_memory_replay_does_not_inherit_work_order_action_route`: after a
   successful audit learned `styles` following a `page` rejection, a no-memory
   replay has `retrieved:[]` yet selects `styles` immediately. It should begin
   from its explicit/default action or reject this unsupported comparison mode.
   Work-order route retrieval now respects `use_memory:false`.
   **Independent retest PASS:** no-memory replay starts with `page`.

4. **[P2, repaired] Report the lifecycle latch in scheduler eligibility.**
   `src/hive/resource_leases.py`, `_check` before the active-campaign early
   return. `status` includes `lifecycle_unknown` and `reserve` refuses it, but
   `eligible` currently returns `(True, None)`. Source-workflow and maintenance
   schedulers call this eligibility interface before selecting/preparing work.
   **Executed FAIL**: `test_scheduler_eligibility_reports_lifecycle_latch` puts
   an unresolved-load latch in the isolated store and receives eligible=true.
   The repaired eligibility gate returns false and an actionable lifecycle
   reason. **Independent retest PASS.**

## Verified repairs and regression evidence

- **PASS:** a lifecycle owner with a live PID/start token cannot be reconciled
  merely because inventory looks idle. The original code lacked this check;
  the parent repaired it during review.
- **PASS:** missing mutation evidence, a pre-spawn `child:null` receipt, and a
  dead owner with a still-live guarded child retain the durable latch.
- **PASS:** even a reaped guarded child cannot reconcile while backend inventory
  is busy. Exact idle inventory then permits settlement and latch clearance.
- **PASS:** a postdispatch unexpected model ID becomes `DispatchedError`, keeps
  the conservative charge and dispatching state, and cannot replay the request.
- **PASS:** a cached prompt of 100 total input tokens with 70 cached tokens
  records 30 fresh + 70 cached + 20 output exactly once; reopening the Store and
  reusing a saved decision causes no additional request or counters.
- **PASS:** an injected exception inside the terminal VERIFIED transaction
  rolls back successful action-route and saved-workflow evidence.
- **PASS:** existing authorization tests preserve the ledger/history while
  lifting only authorized aggregate local gates; paid categories, role/context
  limits, explicit task limits, resource admission, and duplicate operation keys
  remain checked.

Independent repair acceptance: **13 passed in 4.20s**. The network deadline
regression now measures `_local_response` itself separately from SQLite reserve
and settlement. The 100ms header and body requests each terminated in 125ms;
the whole gateway took 156ms and 234ms respectively. The unchanged transport
assertion is `<300ms`. A combined-run whole-gateway time of 344ms did not itself
demonstrate a transport failure because it also included database contention.
Final independent regression group: **92 passed in 37.50s**, with explicit
checkout `PYTHONPATH`, including the added earlier-phase-unguarded/later-phase-
guarded lifecycle case. It covers the independent integration file, lifecycle,
campaign authorization/gateway/recovery, profiles, compositions and work orders.
No warnings or failures. JUnit evidence is `independent-review-latest.xml`.

Executed broad command (source changed concurrently):

```powershell
python -m pytest tests/test_campaign_integration_review.py tests/test_campaign_authorization.py tests/test_campaign_gateway.py tests/test_campaign_recovery.py tests/test_model_lifecycle.py tests/test_local_profile.py tests/test_runtime_profile.py tests/test_work_orders.py tests/test_compositions.py tests/test_resource_leases.py tests/test_model_dispatch.py tests/test_usage_ledger.py tests/test_decision_gateway.py tests/test_m2_harness.py -q --basetemp C:/hive-work/reviewall
```

Result: **206 passed, 1 failed in 107.73s**. That one failure was the existing
fresh-process composition-reuse test importing `hive.work_orders` without the
checkout on the subprocess path. Rerun with
`$env:PYTHONPATH='C:/hive-work/cmp/src'` passed in 1.71s. The broad run collected
the earlier nine-test review file; later header, guard-failure and no-memory
regressions were executed separately and are not hidden in the 206 pass count.

Owned review artifact: `tests/test_campaign_integration_review.py`. No production
implementation files were edited by this reviewer.

## Scope and claim limits

### Lifecycle headroom and restoration review

The original CLI preflight estimated GPT20B at 14.01 GiB (14346.24 MiB).
Adding the unchanged 2048 MiB desktop reserve and 512 MiB request increment gives
16906.24 MiB, exceeding the measured 16303 MiB physical GPU by 603.24 MiB even
before desktop use. The lifecycle originally checked free memory only after
unloading the working source, so a predictable refusal could strand it empty.
The coordinator added a physical-capacity refusal before unload. New independent
`test_lifecycle_impossible_estimate_refuses_before_unload` **PASS** proves no
mutation is attempted for this impossible estimate, using an isolated store.
The latest complete reviewer-owned test file passes **15/15 in 4.49s**.

The current 32768-context/4-parallel REST snapshot is not a complete restoration
recipe. CLI forces full GPU placement, and its public flags do not cover every
KV-cache, batch and engine setting. LM Studio documents estimates as dependent
on selected load parameters and describes conservative estimates as possible;
this does not establish that the observed difference is purely a margin or
that ignoring it is safe. [Official CLI](https://lmstudio.ai/docs/cli/local-models/load),
[official estimate explanation](https://lmstudio.ai/blog/lmstudio-v0.3.27).

The coordinator explicitly authorized a small isolated SDK dependency setup.
No usable installed SDK or cached tarball was found; only registry metadata was
cached. Installed official `@lmstudio/sdk@2.1.0` with exact version,
package-lock, `--ignore-scripts --no-audit --no-fund` under `C:/hive-tools`
(12 packages; no models or services installed). Package provenance is the npm
registry tarball `https://registry.npmjs.org/@lmstudio/sdk/-/sdk-2.1.0.tgz`;
lock SHA-256 `e51e54d90d555d297306f6a031dff9186fa4df7d9837210452936a2e6d96a114`.

Read-only `createDynamicHandle('openai/gpt-oss-20b').getLoadConfig()` captured
the full reported configuration at 2026-12-04T21:30:25.508Z to
`C:/hive-tools/gpt20b-load-config.json`, SHA-256
`c305d2ac331265998cbf9309e5d5568485a6822075ada6f3f082d57bb50e109c`.
The supported dynamic handle does not load a missing model; `.model(id)` can
autoload and was not used. [Official SDK handle source](https://github.com/lmstudio-ai/lmstudio-js/blob/main/packages/lms-client/src/modelShared/ModelNamespace.ts),
[official configuration-read source](https://github.com/lmstudio-ai/lmstudio-js/blob/main/packages/lms-client/src/llm/LLMDynamicHandle.ts).

Actual reported settings include full GPU ratio 1, CPU-expert ratio off,
`useUnifiedKvCache:true`, FP16 K/V (`llamaKCacheQuantizationType:false` and
`llamaVCacheQuantizationType:false`), context 32768, parallel 4, eval batch 2048,
physical batch 512, Flash Attention true, GPU KV offload true, mmap and memory
pinning enabled. The actual backend process arguments corroborated full layer
offload, unified KV, f16 K/V and batches; no credentials from those arguments
are included here. Runtime path identifies llama.cpp CUDA12 AVX2 2.83.0.

`estimateResourcesUsage` with this exact captured configuration returned
13321699647.246365 bytes GPU/total, or **12704.5628 MiB**. With unchanged
reserves: **15264.5628 MiB**, leaving 1038.4372 MiB beneath physical capacity.
The estimate reports high confidence and `passesGuardrails:true`; it is still an
estimate, not an actual unload/reload measurement. Saved read-only result:
`C:/hive-tools/gpt20b-exact-config-estimate.json`. The difference from CLI proves
the estimates used materially different effective input/configuration behavior.
Unified KV is a plausible contributor, not an isolated proven cause. Final
read-only `lms ps --json` still showed the original GPT20B idle at 32768/4.

Minimal safe strategy: estimate and load using the **same full configuration**
and pinned SDK/runtime/model identity. Save that restoration recipe before
unload; reject an impossible target or restore footprint beforehand. Retain the
existing GPU/RAM reserves and remeasure after unload. Hold one canonical lease
and durable lifecycle ownership across target load, verification and at most
one bounded original-model restoration. If the target fails or headroom is
insufficient with verified empty/known inventory, restore the original full
configuration and verify identity, configuration and idle state; report
`failed_restored`. If mutation outcome or inventory is unknown, preserve the
latch and do not blindly load another model. This state machine is an
architecture recommendation, not a claim it is implemented or executed.

### Independent read-only verification of actual campaign artifacts

The canonical SQLite database was opened with URI `mode=ro`, without invoking
Store or engine status commands that can reconcile state.

- Mixed ordinary job `wo-3b1b8e337ec0b4e4` is VERIFIED with four real
  `openai/gpt-oss-20b` calls. Requested and response model IDs match, provider
  request IDs and monotonic latencies are retained, and all four canonical
  leases are SETTLED/ok. Prompt counts sum to 1955 and completion counts to 294
  (2249 total). All 12 request/raw/reply artifact hashes were checked.
- Both accepted mixed ordinary output manifests match their current files.
  The preview ZIP passes its integrity check and every ZIP entry is byte-equal
  to the authorized source input. The separate preview job's manifests also
  match, and the injected insufficient-coverage audit remains BLOCKED with a
  REJECTED observer result.
- Recovery report `recovery-pressure-01/report.json` agrees with current jobs:
  killed worker job `wo-9d3b9eecc373e469` is BLOCKED after exactly one unsafe
  adapter attempt; its partial candidate remains. Hung adapter job
  `wo-b1e033b90f9b02ae` is BLOCKED after one interrupted attempt. Follow-up
  `wo-71c28a21ae3c0cbf` is VERIFIED and its output manifest matches disk.
- Recorded worker PIDs 33688, 30736, 36536 and 11068 no longer exist. No current
  processes have those parent PIDs or a Python `hive_recovery_pressure.py`
  adapter/worker command line. This proves no observable remaining worker or
  adapter at inspection time, not continuous historical process-tree tracing.

Evidence limitations found during inspection: mixed-01's original serialized
summary, `ordinary.job.json` and execution marker were captured while the
ordinary job was RUNNING under the supervisor; the current read-only database
and output checks establish its later completion. Final exported acceptance
evidence should be refreshed. Its campaign manifest also retained a no-model
usage expectation even though local composition was requested. Actual endpoint
usage lacks cached-input details: the engine's recorded zero cache tokens is a
default, not measured proof of zero cache hits. Cache-read breakdown is
**unavailable** for those calls.

The first actual source job's deep-path extraction failed; it is not accepted
source-task evidence. The coordinator is rerunning the same objective from a
shorter staging path.

Code review covered `resource_leases.py`, `model_dispatch.py`, `local_profile.py`,
`m2_model.py`, `compositions.py`, `work_orders.py`, relevant call sites and new
tests. Tests exercise the actual SQLite transaction/accounting interfaces;
lifecycle inventory and model decisions in reviewer-authored tests are explicitly
simulated. The reviewer's only network exercise is a temporary loopback HTTP test
server without inference. Existing real campaign receipts were inspected read-only.

This review does not prove real LM Studio cancellation, live orphan termination,
GPU reclamation, cold/warm phase latency, concurrent specialists, adapter/weight
training, learning gain, physical desktop responsiveness, or the entire pressure
matrix. Backend phase detail and prefill/first-token timings remain explicitly
unavailable in the current receipts. A procedure-memory write is not model
training. The full repository suite was not run by this reviewer.

Routing provenance supplied by the coordinator: Ruflo heuristically recommended
Sonnet; this independent review used the authorized native Codex Sol equivalent,
with no additional workers or paid APIs.
