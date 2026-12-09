# P10 residency independent review

**Verdict: CHANGES_REQUIRED_BEFORE_CPU_PASS1.** The narrow descriptive CPU fixture comparison is justified by the actual original Prompt10 and revised lanes A/E. Root should repair R1-R3, preserve the frozen originals, repin the changed bytes and obtain focused review before releasing/running pass 1. The direct HTTP design does not require a new gated backend for this limited question.

This is a static review only. I executed no wrapper, tests, model, torch import, server, build or GPU work. I created no scratch, pyc, nested workers, brain access, private evaluator access, canonical writes, source/config edits or process stops. Only these two review reports are owned outputs.

## Target and authority

First shell command explicitly used Set-Location C:/hive-work/cmp and printed cwd/root/branch/HEAD: C:\hive-work\cmp; C:/hive-work/cmp; build/prototype; 561aa33f0887cd6b1d135939e04327a4ba83fd87. AGENTS.md, README.md and docs/brief.md were read. Accepted dirty P08/P09/P12 work was preserved.

- [f70b321c-e41e-47c7-862f-a51db9f388ad-f1597f8f-a1a8-4c4e-975b-89779b57368f-md.md](C:/Users/ianmy/.t3/userdata/attachments/f70b321c-e41e-47c7-862f-a51db9f388ad-f1597f8f-a1a8-4c4e-975b-89779b57368f-md.md:47): Revised Lane A permits supported resident-base adapter switching versus full reload with actual memory/effective behavior. Lane E preserves ordinary parent/side, whole-task, cache, OBS and other original obligations.
- [6e859436-9522-4682-859c-5f55f5f61324-f87a61de-df00-44a9-b051-1090ea1ec367-md.md](C:/Users/ianmy/.t3/userdata/attachments/6e859436-9522-4682-859c-5f55f5f61324-f87a61de-df00-44a9-b051-1090ea1ec367-md.md:278): Original Prompt10 requires actual shared-workstation whole-task qualification, lifecycle/resource control, concurrency, cache, justified optimization, representative OBS rehearsal and a recoverable operating profile.

The author's inability to find the revised requirement is resolved by these exact attachments. No further question to Ian is needed. A controlled fixture comparison is useful early evidence, not completion of these authorities.

This comparison cannot close full Prompt10, prove useful specialist behavior, ordinary m2_model gating, GPU/VRAM behavior, cache reuse, side concurrency, OBS coexistence, general performance improvement or production selection. Run003 stays PASS_CONTROLLED_FIXTURE_GATED, specialist stages OPEN, canonical checkpoint None.

## Must fix before CPU pass 1

### R1 ? MultiJob startup races the monitor's kill sweep (high)

Source: [p10-residency-run.py:210](C:/hive-work/cmp/build/engine-20261204/cohesive/p10-residency-run.py:210), [p10-residency-run.py:221](C:/hive-work/cmp/build/engine-20261204/cohesive/p10-residency-run.py:221).

start checks self.closed, constructs a ChildJob, starts/resumes its child, and only then appends the job to self.jobs. kill sets self.closed and iterates the jobs without synchronization. A watchdog/OBS/RAM trip between the closed check and append can complete its only kill sweep before that child is registered.

A new model-loading child can execute after yield/deadline and evade immediate monitor cancellation. Normal main-thread finally cleanup may later catch it and owner death still closes its job; neither closes the race at the claimed cancellation boundary.

Required: Make registration/start and kill/confirm lifecycle race-safe. Ensure every job is registered before it can resume a child, and that a kill racing creation either prevents that start or includes it in the kill sweep. Preserve existing ChildJob assignment-before-resume and handle-cleanup guarantees.

Focused evidence after repair: Author-owned admitted deterministic check forcing kill before start, during registration/start, and after registration; no child begins or survives after the cancellation boundary. Reviewer ran no such check.

### R2 ? Unconfirmed teardown only appends an error and execution can continue (high)

Source: [p10-residency-run.py:328](C:/hive-work/cmp/build/engine-20261204/cohesive/p10-residency-run.py:328), [p10-residency-run.py:337](C:/hive-work/cmp/build/engine-20261204/cohesive/p10-residency-run.py:337), [p10-residency-run.py:283](C:/hive-work/cmp/build/engine-20261204/cohesive/p10-residency-run.py:283).

serve_process catches stop errors or False, sets exit_confirmed/gone/errors, then returns. The next launch checks only parent PID/token liveness, not the previous exit_confirmed/errors result. If confirmation failed but the root process is gone by the next check, the next process is launched. The last process can also fail teardown without raising, allowing outcome='ok' before later qualification rejects no_overlap.

The declared 'kill and confirm before next spawn; any unconfirmed exit fails the run' contract is enforced after execution rather than at the launch boundary. Canonical close can subsequently settle ok after recovering the exit, hiding that the arm continued after an unconfirmed teardown.

Required: Propagate unconfirmed exit/stop error as RunFailure after cleanup, preserve an already-active exception, and require every prior process's successful teardown before any subsequent spawn. Let Operation.close retain unknown if final exit/resource settlement cannot be established.

Focused evidence after repair: Author-owned admitted checks for stop=False or stop exception with the direct process already gone, including the final process. No later arm/process may launch and the failure must remain in the report/qualification; reviewer did not execute them.

### R3 ? Qualification trusts derived flags/hashes and does not establish identical actual requests (medium)

Source: [p10-residency-run.py:312](C:/hive-work/cmp/build/engine-20261204/cohesive/p10-residency-run.py:312), [p10-residency-run.py:516](C:/hive-work/cmp/build/engine-20261204/cohesive/p10-residency-run.py:516), [p10-residency-run.py:528](C:/hive-work/cmp/build/engine-20261204/cohesive/p10-residency-run.py:528).

mech trusts mechanical_ok and mechanical.values instead of recomputing from stored hive_engine/cache/usage. The response binding echo is not retained. request_sha256 is recorded but never compared with the frozen expected body or the other arm; report sampling and binding_kind are not validated. equivalence compares stored content_sha256 rather than recomputing it from content. children_ok also does not bind the six child identities to each process record, and the current adapter_learning file is not rehashed by engine().

The advertised re-derivation cannot substantiate outcome equivalence and exact bindings from retained evidence. Missing echo/request evidence cannot be recovered independently after a real pass.

Required: Retain actual request and response objects/bytes (or all fields needed to reconstruct them). Rebuild expected five request bodies from frozen sequence, sampling and registry bindings; compare request digests/order and cross-arm equality. Recompute mechanical checks, content hashes and equality from retained primary fields. Cross-link process PID/token/role to assigned-child evidence, verify post-request base state, and compare both current frozen source hashes. Keep qualification explicitly same-family rather than independent certification.

Static counterexample: Starting with a valid report, change all three B retention contents (positions 1,3,5) from '2' to the same different string but retain their old hashes and summaries. B still has the same own-T0 verdict vector, and equivalence still sees equal stored hashes, so these functions can accept nonidentical output text. Similarly changing a stored physical state to UNKNOWN while leaving mechanical flags true is not caught by mech. This is a source-level derivation, not an executed mutation test.

Focused evidence after repair: Author-owned admitted checks that preserve verdicts while changing content, alter raw state/echo/sampling/request digest while leaving summaries true, or mismatch child/process identities. Each must fail its derived stage. No such check was executed by reviewer.

## Sound parts of the frozen design

- The intended 1+5 serving shape is real in source: one adapter-loaded resident server versus four base-only servers and one base-plus-adapter server. All use the existing serve worker; no label-only reload API is substituted.
- Pinned PeftEngine recomputes physical base identity and calls from_pretrained in each new process; adapter file identities are recomputed when loaded, and physical LoRA layer state is checked for adapter-loaded engines.
- Same request construction and grading functions serve both arms. Exact predictions are REFERENCE, FAIL, PASS, PASS, PASS; the incumbent marker FAIL is intentionally retained. There is no arbitrary all-pass assertion or speed threshold.
- One Operation owns CPU/disk admission; the initial empty ChildJob is explicitly closed before replacement. Existing ChildJob assigns suspended children before resume and uses kill-on-close Job Objects without breakaway.
- CPU demand matches the prior run003 estimate (5017 MiB plus configured reserve; planned threads up to four), CUDA_VISIBLE_DEVICES=-1, offline worker settings, per-request timeout 60s and lease-derived 1700s watchdog are retained.
- CLI preflight rejects wrong head/branch/source pins, nonempty out and active/unknown physical holds; Operation rejects reused disk/lease identity. No known default run001/run002 root existed at review observation.
- Operation.close confirms children, writes final report while held, settles exact active_s and releases disk. Canonical unknown paths retain lease/physical slot and uncertain disk. These are inherited source mechanics, not newly exercised by this reviewer.
- Whole-arm wall includes preparation, load, requests, listener proofs, samples and teardown; load and request times are separately retained. This is more meaningful than decoder-only speed.
- qualify does separately read canonical lease/disk records via closed ReadOnlyStore, requires SETTLED/RELEASED ok and exact active_s equality, and refuses missing/unreadable stages. This good settlement path does not resolve R3.

The five predictions are exactly **REFERENCE / FAIL / PASS / PASS / PASS**. The incumbent marker failure is expected and retained; no arbitrary all-pass assertion replaces it. Both arms build the same messages, bindings, sampling and limits in source. R3 concerns whether the saved evidence and qualification actually demonstrate those facts.

The new-backend/new-fixture-store gated proposal remains separate and unapplied. It is a plausible future path for ordinary-use qualification, not a prerequisite for this scoped direct-boundary comparison and not a new authorization to modify the accepted run003 store.

## Measurement limits, separate from blockers

- **L1 Reload proof:** Fresh pinned engine processes plus verified listener/identity and actual generation support a new logical full base load/allocation. Peak working set >= weights is only a plausibility check: unrelated allocations can satisfy it and memory mapping/working-set policy can defeat a universal lower bound. It does not attest a storage-device read, uncached load, allocation ownership, or GPU-memory reclamation. The term full checkpoint reload must be scoped to reloading this same base, not swapping a different specialist checkpoint.
- **L2 OS cache/order:** One pass A then B cannot identify an order-independent residency benefit or certify cold/warm cache state. Existing run003 or other reads may already warm the cache; each child's physical hash also warms its own loader path. A second reverse-order pass remains descriptive and does not equalize the cache. The claimed direction of bias is conditional.
- **L3 Timing granularity:** Spawn-to-ready includes interpreter/imports, full identity hashing, model load, optional adapter load and 0.1s polling. Per-request/server wall bundles adapter selection, generation and reset; there is no separate switch/reset or first-token measurement. No disk-growth or isolated peak-through-time measurement is provided. Broader Lane E measurements stay open.
- **L4 RSS:** Tree RSS is sampled at ready/before/after requests; per-process peak counters improve coverage but the sum of process lifetime peaks is not necessarily a simultaneous tree peak. Shared pages may be counted in multiple processes. Arm summary excludes ready samples when selecting its request-sample maximum. Unreadable RSS makes qualification fail rather than becoming zero.
- **L5 Shape confound:** Arm A pays one adapter load and keeps disabled LoRA wrappers on base requests; B base-only processes have no LoRA layers and thus trivially base state. This is an explicitly chosen pair of serving shapes, not a pure switch-only causal experiment.
- **L6 Usage/sensors:** Missing usage is retained but mechanically fails, so there is no silent zero token count. The no_gpu stage also requires two nvidia-smi integer observations; an unavailable GPU sensor can fail qualification even when CPU binding is proven. It must remain a missing-sensor/inconclusive result, not evidence of GPU use. GPU samples cover the first enumerated GPU only and cannot establish whole-host GPU behavior.
- **L7 Host/window:** Review-time no-live-lease readback is a point observation, not a release label or current CPU admission. The root reports OpenGame finished and owned CPU children stopped; root must still serialize its independent source work, release an explicit window, and perform fresh preflight/admission. Idle-core admission alone cannot prove every unmanaged build has finished.
- **L8 Reproduction/trust:** Real PEFT base-only path and actual 1+5 RSS/timings remain unrun for P10. Package/interpreter/engine identity is pinned in the served runtime; full dirty dependency/config provenance must be captured by root for exact reproduction. Internal callable injection seams are test facilities, not a sandbox; root should execute only reviewed CLI bytes with HIVE_RESOURCE_FIXTURE unset. Root independently reads actual results and settlement before accepting any claim.

## Retained evidence and canonical readback

Read and hashed the author results: a = 3 passed / 8 failed; b = 4 / 7; c = 5 / 6; d = 12 / 0. All remain fake-engine evidence. The latest results hash is 0a5ef83d5b9f6c3b8d9250854f8d4bf824f6eda0d3ee64c1d1bcc29dddd8329c. **I did not rerun them and claim no independent test pass.** The final tests cover sequential kill/late-start and individual field flips; they do not cover the R1 interleaving, R2 false-confirmation-with-dead-root, or R3 self-consistent stale-hash counterexample.

At epoch 1796582255.0334423, a closed executable_skills.ReadOnlyStore read showed canonical run003 lease rl-a2aae425dd4c SETTLED/ok with active_s 161.14, disk dk-d58d9a4f6314 RELEASED/ok, no live leases, lifecycle_unknown null and both checkpoints null. This confirms existing run003 settlement only. It is not a CPU-window release or a current host-idleness guarantee.

Before each review write, dk-bb2e4055a3ec was checked RESERVED, owner pid 21792/token 134410452943140077, equal to storage._start_token(21792), through ReadOnlyStore explicitly closed in finally. Exact checks are in the JSON.

Base/adapter content-addressed registry records were validated read-only. All three adapter files match their frozen SHA256 values. The model weights were stat-only (1503300328 bytes); I did not read/hash/load base weights or warm them deliberately.

## Exact source identity and reproduction

The following before/after SHA256 values are identical. The JSON records exact before and after values separately for all 21 input/dependency/authority files hashed around report creation.

| File | Before = after SHA256 |
|---|---|
| p10-residency-report.md | 92dbe0df4ed66b7d6e705f17c16a1f14019563bcee914bed4515ff07d7885db7 |
| p10-residency-requirements.json | a4899594a1d75d3844921800bd3a0893ac0178938d05b609d4ecb5f417a09fe5 |
| p10-residency-run.py | 95335638a0db7cb94128d18caa8f68112b363d7e2ecbebdca7c1b2d51dac5260 |
| p10-residency-check.py | bae57fadb54a55901682cefe1ac674ec76b0bbf0157e3cdc93dfe9f93495583f |
| p10-residency-gated-variant-proposal.json | 016774a704d7314b9233fe5eab1302b8f1689bee36c2644b5161bde7206c28bf |
| adapter_runtime.py | 643ee8162fd1b31cb39d75e707b6e24e7b6089d008a159366e0256ee1dd5df15 |
| adapter_learning.py | 374730b4dd950f74f6a0ad23a1832ca23da143cb95942b9d7523040d30055841 |

No P10 run001/run002 root existed at the review observation. Current reproducibility status: STATIC_REVIEW_ONLY, wrapper not cleared for pass1. Real PEFT execution and resulting measurements are still unverified for this new wrapper. No source/test/config/requirement edits were made; final report write/readback rechecks the frozen inputs.

Every Python observation/write used C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe -B -X utf8 with PYTHONDONTWRITEBYTECODE=1 and PYTHONPATH=C:/hive-work/cmp/src. ReadOnlyStore was the only canonical access mechanism and was explicitly closed.

Routing supplied by root: no-match 0.3 / Sonnet 0.619 heuristic. Actual reviewer: Codex gpt-6.1-sol high, bounded review with root integration; no route/brain call or nested worker. Additional spend $0; native input/output/cache counters unknown.

Root reports OpenGame finished and its owned CPU children stopped. After the three repairs and focused review, root can decide the CPU window and run fresh preflight/admission. This review neither releases that window nor runs the measurement.
