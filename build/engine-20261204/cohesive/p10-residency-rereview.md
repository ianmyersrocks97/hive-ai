# P10 residency R1-R3 re-review

**PASS_R1_R3_READY_FOR_SUPERVISED_FRESH_CPU_PASS1.** All three prior findings are closed on the repaired wrapper. No remaining R1-R3 blocker was found. Root may release a supervised fresh direct-boundary CPU pass 1 after fresh preflight/admission. **The CPU window has not been released and no pass was run by this review.**

This is a focused static re-review of R1-R3, not a broader re-audit or acceptance of a measured result. No tests, probes, model, torch, native worker, server or build were executed. Only these two new review files were written.

## Target and source

First shell command explicitly Set-Location C:/hive-work/cmp and printed cwd/root/branch/HEAD: C:\hive-work\cmp; C:/hive-work/cmp; build/prototype; 561aa33f0887cd6b1d135939e04327a4ba83fd87. Accepted dirty sources remain preserved.

The fixed wrapper SHA256 is **7f334560ca8950edd393ce03f07e872382d183ba9c9aeed1014617336418c2ad**; the fixed check SHA256 is **22e729fd7f38f8eb1b33c1a32bfdbba2ef6ecfab7c6f1025414da65d463f4f7f**. The originals remain byte-identical to the earlier reviewed files. Requirements, adapter_runtime and adapter_learning retain their original frozen hashes.

## R1 ? CLOSED

Source: [p10-residency-run.py:219](C:/hive-work/cmp/build/engine-20261204/cohesive/p10-residency-run.py:219), [p10-residency-run.py:233](C:/hive-work/cmp/build/engine-20261204/cohesive/p10-residency-run.py:233), [p10-residency-check.py:369](C:/hive-work/cmp/build/engine-20261204/cohesive/p10-residency-check.py:369).

One lifecycle lock covers closed check, registration and ChildJob.start. The job enters jobs before child creation/resume. _sweep_set marks closed before waiting for that lock, then captures the registry after any in-flight start completes. Consequently a start already past its check is included in the sweep; later starts refuse. Existing ChildJob assignment-before-resume and kill-on-close ownership remain inherited and unchanged.

Kill before start, kill while start is held before child creation, late second start after closed, failed assignment and a sweep racing sequential starts are represented in the retained check source. The specific original missed-registration interleaving is closed. In-flight start is serialized before cancellation completes, not interrupted at an arbitrary point inside native creation.

Author-run check_multijob_kill_races passes on repaired bytes and fails on original bytes. No reviewer probe executed. Kill initiates child-tree termination; positive exit confirmation remains required for release. No new guarantee of OS-call preemption is claimed.

## R2 ? CLOSED

Source: [p10-residency-run.py:319](C:/hive-work/cmp/build/engine-20261204/cohesive/p10-residency-run.py:319), [p10-residency-run.py:370](C:/hive-work/cmp/build/engine-20261204/cohesive/p10-residency-run.py:370), [p10-residency-run.py:488](C:/hive-work/cmp/build/engine-20261204/cohesive/p10-residency-run.py:488), [p10-residency-check.py:310](C:/hive-work/cmp/build/engine-20261204/cohesive/p10-residency-check.py:310).

Before spawning, all prior rows must have exit_confirmed True, gone True and no errors, in addition to the live-process check. A false stop, stop exception or unproven disappearance is retained as a teardown error and raises RunFailure when no earlier exception is active. An earlier mechanical exception is preserved with teardown_errors copied into report.failure. The same contract covers the final child, so it cannot reach outcome ok after failed teardown.

Retained tests really kill the tree then return False/raise, covering a dead direct PID after failed confirmation in resident, middle reload and final reload positions; prespawn checks reject incomplete/errored prior rows. This addresses the original false-negative liveness workaround rather than merely checking that a live PID blocks.

Author-run check_unconfirmed_teardown_variants, check_prespawn_requires_positive_teardown and updated live-child check pass on repaired bytes. Original variants fail, including RunFailure not raised. Reviewer ran no tests. The frozen Operation still governs final error/unknown settlement.

## R3 ? CLOSED

Source: [p10-residency-run.py:281](C:/hive-work/cmp/build/engine-20261204/cohesive/p10-residency-run.py:281), [p10-residency-run.py:546](C:/hive-work/cmp/build/engine-20261204/cohesive/p10-residency-run.py:546), [p10-residency-run.py:585](C:/hive-work/cmp/build/engine-20261204/cohesive/p10-residency-run.py:585), [p10-residency-run.py:600](C:/hive-work/cmp/build/engine-20261204/cohesive/p10-residency-run.py:600), [p10-residency-run.py:619](C:/hive-work/cmp/build/engine-20261204/cohesive/p10-residency-run.py:619), [p10-residency-check.py:464](C:/hive-work/cmp/build/engine-20261204/cohesive/p10-residency-check.py:464).

Requests and complete parsed response objects are retained. expected_requests reconstructs five bodies from frozen sequence/sampling and registry bindings. Qualification compares bodies, digests, ordering, binding kind and report sampling in both arms; verifies summaries against raw response fields; recomputes mechanical checks and exact binding echo; and compares actual raw content strings and recomputed hashes between arms. Process PID/start token/role/argv evidence, serve spec, ready PID and listener owner token/port/ready PID are cross-linked. Post-request base state, request count and disabled/no LoRA layers are checked. engine() hashes both current AR and AL against frozen pins.

The original equal-own-T0/stale-content-hash counterexample now fails from raw content inequality even when all stored summaries and comparison are rewritten consistently. UNKNOWN physical state, altered/missing echo, changed request sampling with a re-stamped digest, changed prompt/binding, mismatched child identities and current AL hash drift have explicit retained mutation checks and a direct rejecting path in source.

New requests_match_frozen_sequence_and_pins and children_bound_to_process_rows stages only strengthen the unchanged requirements; no relaxed acceptance or all-pass prediction was introduced. Same-family qualification remains explicitly non-independent. Original-wrapper negative runs encounter missing request/response schema before some later mutation assertions, so 9/6 is not proof that every individual R3 mutation was executed against the original.

## Retained evidence, not reviewer execution

Read and hashed final author results: **15 pass / 0 fail**, pinned to the repaired wrapper and final check hashes above. The same final check file against retained original wrapper 95335638... reports **9 pass / 6 fail**. First repair run a is also 15/0, with earlier check hash 12847fa4...; final run b is the final-byte receipt.

The original-wrapper failures include the missing-registration race, unconfirmed teardown accepted, old pre-spawn contract, and missing raw request/response schema. Some old-wrapper checks stop at schema errors; this negative run does not establish that every later R3 mutation was reached against the original. The repaired mutation source and its final passing receipt directly cover the meaningful counterexamples named above.

| Retained author result | SHA256 |
|---|---|
| [p10-residency-check-fixes-20261206-a](C:/hive-work/p10-checks/p10-residency-check-fixes-20261206-a/results.json) | 43dfba2ba3f8bc8e6180a4c3c0ec0a94b735d7c7463074c335f54a79bb52dcdd |
| [p10-residency-check-fixes-20261206-orig](C:/hive-work/p10-checks/p10-residency-check-fixes-20261206-orig/results.json) | 47cba40eaf65c0906008255ec4147174228a00bf394920f301ef27a612f567ec |
| [p10-residency-check-fixes-20261206-b](C:/hive-work/p10-checks/p10-residency-check-fixes-20261206-b/results.json) | da562fca138befeab87dfcf958dcf6596c3231955eef14bb1e1fbc290d066f26 |

Canonical disk readback through explicitly closed ReadOnlyStore confirms repair run a dk-52fd225e79ff RELEASED/ok, original run dk-d9aa29c6467d RELEASED/error, and final run b dk-72238d845ca2 RELEASED/ok. No canonical records were changed.

The retained final fake happy-pass report contains raw request/response and process-binding fields, one five-request process plus five one-request processes, positive teardown rows without errors and the expected REFERENCE / FAIL / PASS / PASS / PASS vector in both arms. Its SHA256 is 983538d8f4f82fd3862cdf6fbb441c6a71be84797496949e3d7b9f3ae78d708b. This is author fake-engine evidence, not real PEFT or a new independent pass.

## Scope and release conditions

- Descriptive controlled-fixture CPU serving-shape comparison only; one resident adapter-loaded process versus five fresh processes reloading this same base.
- RSS threshold is plausibility only, not proof of uncached disk IO, allocation ownership or VRAM reclamation. Peak summaries are sums of per-process lifetime peaks at sample times, not simultaneous tree peaks.
- File-cache state and A/B order remain confounded and unobserved; no order-independent/general performance gain follows from a single pass.
- No full Prompt10, useful specialist, GPU/overlap, native cache, ordinary m2 gating or production-selection claim; the direct path is sufficient for this narrow experiment and no new gated backend is required.
- No new real PEFT measurements exist. Base-only/adapter behavior, actual RSS, loader termination and timing need the supervised real pass. Qualification is same-family derivation, not an independent result check.
- Expected verdicts stay REFERENCE, FAIL, PASS, PASS, PASS; the incumbent marker FAIL stays explicit.
- Original run003 scope and previous review/history remain preserved. Missing GPU sensor is explicitly inconclusive, not evidence of GPU use.

Root has not released the CPU window. Once released, fresh preflight must pass on this exact wrapper and unchanged requirements, with fresh admission and no stale output/reused lease. Root should independently read the actual real-pass raw evidence and canonical settled lease/released disk before accepting any result. No new gated backend is needed for this limited direct-boundary question.

## Hash preservation and write authority

The following before/after values are identical for this re-review. The JSON records separate before and after hashes for all 14 inputs/evidence files read and hashed, including the previous review and retained final fake report.

| File | Before = after SHA256 |
|---|---|
| p10-residency-run.py | 7f334560ca8950edd393ce03f07e872382d183ba9c9aeed1014617336418c2ad |
| p10-residency-check.py | 22e729fd7f38f8eb1b33c1a32bfdbba2ef6ecfab7c6f1025414da65d463f4f7f |
| p10-residency-run.original-95335638.py.txt | 95335638a0db7cb94128d18caa8f68112b363d7e2ecbebdca7c1b2d51dac5260 |
| p10-residency-check.original-bae57fad.py.txt | bae57fadb54a55901682cefe1ac674ec76b0bbf0157e3cdc93dfe9f93495583f |
| p10-residency-requirements.json | a4899594a1d75d3844921800bd3a0893ac0178938d05b609d4ecb5f417a09fe5 |
| adapter_runtime.py | 643ee8162fd1b31cb39d75e707b6e24e7b6089d008a159366e0256ee1dd5df15 |
| adapter_learning.py | 374730b4dd950f74f6a0ad23a1832ca23da143cb95942b9d7523040d30055841 |

Immediately before each report write, root hold dk-bb2e4055a3ec was verified RESERVED with pid 21792/token 134410452943140077 equal to live storage._start_token(21792), using executable_skills.ReadOnlyStore explicitly closed in finally. Run001/run002 were absent at the readback observation. Exact hold timestamps and source hashes are in JSON.

Python observations and writes used C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe -B -X utf8, PYTHONDONTWRITEBYTECODE=1 and PYTHONPATH=C:/hive-work/cmp/src. No shared source/config/canonical mutation, new scratch, nested delegate, polling or private/brain access occurred.

Routing supplied by root: no-match 0.3 / Sonnet 0.947 heuristic. Actual reviewer: reused Codex gpt-6.1-sol high, prior reviewer on the bounded subscription route; $0 additional spend, native token/cache usage unknown.
