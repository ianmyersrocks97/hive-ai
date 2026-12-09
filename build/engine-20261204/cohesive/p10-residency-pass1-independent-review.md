# P10 pass1 independent evidence reconciliation

**PASS_SCOPED_INDEPENDENT_RECONCILIATION.** The actual supervised pass supports PASS_MATCHED_MEASUREMENT within the frozen descriptive CPU fixture scope. No discrepancy was found between primary raw evidence, exact reviewed sources, root readback and fresh canonical settlement.

First shell action proved C:/hive-work/cmp, build/prototype, HEAD 561aa33f0887cd6b1d135939e04327a4ba83fd87. The actual run was C:/hive-work/p10-residency/run-001, window p10-supervised-cpu-20261206-1859, order A resident then B full reload.

## Rederived observations

| Observation | Resident A | Full reload B |
|---|---:|---:|
| Whole-arm wall, seconds | 17.3959 | 63.5966 |
| Bundled load sum, seconds | 10.9810 | 56.6233 |
| Direct request wall sum, seconds | 5.7043 | 5.2298 |
| Teardown sum, seconds | 0.0021 | 0.0147 |
| Preparation sum, seconds | 0.1392 | 0.9260 |
| Listener proof sum, seconds | 0.3996 | 0.4733 |
| Other arm overhead, seconds | 0.1697 | 0.3295 |
| Observed sum of process lifetime peak working sets, MiB | 3674.0 | 3673.8 |
| Serve launches / requests | 1 / 5 | 5 / 5 |

Wall difference: 46.2007 s; descriptive B/A ratio: 3.6558 for this pass/order only. No speed threshold was graded. Arm walls sum to 80.9925 s; operation active time is 81.19 s with different overhead/boundaries. These intervals are not added again as extra work.

RSS is **not a true simultaneous tree peak**: these are maxima of sampled sums of individual lifetime peaks, with possible shared-page double counting. The 0.2 MiB difference supports no memory-saving claim.

I rebuilt all ten expected bodies from frozen sequence, public messages, sampling and registry bindings, then compared actual body/digest/name/order/binding kind and cross-arm request equality. Raw responses independently satisfy HTTP 200, exact echo, physical base/requested/base state, fresh prefill/no reuse, unknown cached token count, usage and string content. Summaries and hashes match raw objects.

| Step | Raw reply in both arms | Rederived verdict |
|---|---|---|
| initial-base | 2 | REFERENCE |
| base-marker | Marker: P09 Plumbing Fixture. | FAIL, expected |
| base-retention | 2 | PASS |
| adapter-marker | P09-PLUMBING-MARKER-7 | PASS |
| adapter-retention | 2 | PASS |

All five reply pairs and recomputed content hashes match. Retention means equality to the arm's T0, not a new arithmetic-correctness claim. The incumbent FAIL is explicit. Ten direct HTTP responses total 240 input / 56 output tokens; there were no gateway calls from the pinned direct path. The parent operation settled in/out 0/0; response usage is retained separately from gateway accounting.

## Identity and release

Six distinct launch PID/start-token pairs match assigned-child logs, recomputed argv digests, hashed specs, ready files and listener chains. Exact base/tokenizer/template/config/runtime/adapter identities match. A loads one adapter; four B processes are base-only and adapter-marker B loads base plus adapter. All six logs reach Loading weights: 100%. This supports new logical base loads, not uncached storage-device reads.

Post-request state is unpoisoned base, with exact request counts and disabled LoRA layers (112 on adapter-loaded servers; none on base-only servers). All six launches have positive teardown, no errors/unconfirmed predecessors and sequential non-overlapping lifetimes. The monitor records 16 samples, no failure/trip and an armed watchdog.

Fresh canonical ReadOnlyStore readback, explicitly closed in finally:

- Lease rl-4c2b5ee40a75: SETTLED/ok, owner 36388/token 134410571652430542, exact completion occupancy, active_s 81.19 and input/output 0/0.
- Disk dk-a0f5b63a849c: RELEASED/ok, same owner. Current and previous checkpoints remain None.
- Report mtime 1796583649.2037199 precedes lease settlement 1796583649.2393937 and disk release 1796583649.2621238, corroborating the pinned finalizer order. Filesystem timestamps are not cryptographic chronology.

Root's release set matches eighteen observed tree PIDs plus the operation parent. Fresh in-memory storage._start_token reads returned None for all 19. Null alone can mean unreadable; release is supported jointly by job exit records, canonical settlement and root's retained process/socket readback. Root records ports 49239, 64568, 64842, 65022, 65247 and 65423 without listeners. No new socket/native child probe was launched.

## Hash basis and scope

- Canonical JSON report digest: 9f73257be4a19a2f9e910eeb9cdfe49deb461b00d97e6d08ba1677c723b8cf6d.
- Formatted report file SHA256: 2fe9389cf7508cea45b0edeb3d27693a34a7c235a2d7f7cda1b407b7470b8c05.
- Evidence SHA256: 86c3340a25ecc1d738a9a41d9ca399c1787c136f46a000e2a920bb7a43b75d3f.
- Qualification SHA256: 5d0a35d90e11b8855804c912d07b44a04a09ada6c9528c2dafcf6bd8df6af04f.

Embedded report/qualification equal the actual objects, and root digests match their respective bases. Root's first comparison confused canonical JSON and formatted-file digests and stopped before writes; its note remains retained. No model run was repeated.

All 34 hashed input/evidence files remained unchanged. The JSON records separate before/after hashes, exact requests/results, timing/RSS derivations and canonical readback. Adapter bytes and content-addressed registry records match. Base weights were not read or loaded by this reviewer.

The scope remains one-order controlled-fixture CPU serving shapes. File-cache state/order is unmeasured; each load bundles interpreter/imports, identity hashing, model and optional adapter load. No isolated switch/reset or first-token measurement exists. RSS floor is plausibility only. There is no full Prompt10, general efficiency/latency, cache reuse, useful specialist, ordinary gated, GPU/VRAM or production-activation claim. Qualification remains same-family evidence; this separate review reconciles it without rerunning. Concurrent m2_model/source_workflow/supervisor edits are outside this frozen model binding and were not interrupted.

Only these two new reports were written. Before each write, root hold dk-bb2e4055a3ec was verified RESERVED with owner 21792/token 134410452943140077 equal to fresh storage._start_token(21792), via ReadOnlyStore(C:/hive-work/demo/c5d) explicitly closed. No tests, torch/models, wrapper/qualifier, server/build, scratch, source/config/control/canonical mutation, private evaluator, brain, nested worker or polling was used.

Python: C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe -B -X utf8; PYTHONDONTWRITEBYTECODE=1; PYTHONPATH=C:/hive-work/cmp/src. Actual reviewer: reused authorized Codex gpt-6.1-sol high. Root advisory: Ruflo weak architect 0.44 / Sonnet 0.883 heuristic, not re-queried. $0 additional spend; native usage unknown.

## Exact frozen before/after hashes

| File | Before = after SHA256 |
|---|---|
| p10-residency-requirements.json | a4899594a1d75d3844921800bd3a0893ac0178938d05b609d4ecb5f417a09fe5 |
| p10-residency-run.py | 7f334560ca8950edd393ce03f07e872382d183ba9c9aeed1014617336418c2ad |
| adapter_runtime.py | 643ee8162fd1b31cb39d75e707b6e24e7b6089d008a159366e0256ee1dd5df15 |
| adapter_learning.py | 374730b4dd950f74f6a0ad23a1832ca23da143cb95942b9d7523040d30055841 |
