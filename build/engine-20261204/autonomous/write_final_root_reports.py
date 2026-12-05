"""Write final campaign summary/handoff while preserving the earlier native report bytes."""
from pathlib import Path
import hashlib

ROOT = Path(__file__).resolve().parent.parent
engine = ROOT / 'ENGINE_BUILD_RESULT.md'
marker = b'<!-- autonomous-campaign-end -->'
tail = engine.read_bytes().split(marker, 1)[1]
separator = b'\r\n\r\n' if tail.startswith(b'\r\n\r\n') else b'\n\n'
native = tail[len(separator):]
native_hash = 'e331da00b0bea3dd021a884bfdbbadfb52d24474072be905ceec848148e26f8a'
assert hashlib.sha256(native).hexdigest() == native_hash

summary = '''# HIVE autonomous build and pressure-test result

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

'''
engine.write_bytes(summary.encode('utf-8') + marker + b'\n\n' + native)
assert hashlib.sha256(engine.read_bytes().split(marker+b'\n\n',1)[1]).hexdigest() == native_hash

handoff = '''# HIVE autonomous campaign resume handoff

**Final source candidate is operational locally.** Runtime checkpoint: 2026-12-05 about 00:20 UTC, after the provenance fix, exact GPT restoration, real supervisor restart and independently verified ordinary smoke. The campaign began about 2026-12-04 20:47 UTC; final evidence assembly followed the runtime check. No source was pushed or deployed and no live MOM application changed. Added expenditure: **$0**.

## Target and current ownership

- Checkout `C:/hive-work/cmp`, branch `build/prototype`; canonical Store `C:/hive-work/demo/c5d`. Do not reset this store, counters or evidence history, or import isolated test stores.
- Original baseline `e6c19f1a42b60c3a7423d91f0c09c69f838139cf`; final tested source candidate **`f541db43b2422a005de516599699081af8d9ab01`**. A subsequent documentation/evidence commit packages these results.
- Registered service `HIVE-supervisor-c5d` is enabled. At the final check PID **33352**, start token **134409035614835182**, was alive and matched the canonical owner. Its existing launcher is `build/campaign-5d/ops/run-supervisor.cmd`; it sets `PYTHONPATH=C:/hive-work/cmp/src` and `HIVE_REAL_DOCKER=1`.
- Only `openai/gpt-oss-20b` is loaded. Full original model configuration equality was verified, including context 32768 and four parallel slots. Do not infer equality from those two fields alone.
- The point-in-time [operational snapshot](autonomous/operational-snapshots/final-after-provenance-smoke/snapshot.json) found zero runnable work/source backlog, zero unsettled leases, no lifecycle-unknown latch and the explicit resident trial disabled. Global history contains 242 VERIFIED / 17 BLOCKED work orders and 5 DELIVERED / 12 FAILED / 2 AWAITING_CHECK source jobs; those are whole-store counts, not campaign-only totals.
- Old source jobs `sj-206f16fc3b21` and `sj-ad0176f5abf1` still require Android visual evidence. They are not runnable backlog and must not be marked accepted by this campaign.
- Authority `hive-autonomous-20261204` keeps four hours advisory and removes inherited aggregate local campaign ceilings. Per-operation deadlines, context limits, physical headroom, stop controls and paid-provider refusal remain. No new permanent service/database was created.

`D:/Repos/hive-ai` was not the active checkout. Historical publication statements in the preserved native-engine report apply to that older milestone. This campaign explicitly authorized local staging only.

## Read actual state before continuing

```powershell
Set-Location 'C:/hive-work/cmp'
$env:PYTHONPATH='C:/hive-work/cmp/src'
$hivePython='C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe'
& $hivePython -m hive --store C:/hive-work/demo/c5d supervisor status
& $hivePython -m hive --store C:/hive-work/demo/c5d work status
& $hivePython -m hive --store C:/hive-work/demo/c5d work resources
& 'C:/Users/ianmy/.lmstudio/bin/lms.exe' ps --json
Get-ScheduledTask -TaskName 'HIVE-supervisor-c5d'
```

For one work order use `work inspect <job-id>`. Keep work-order VERIFIED, source DELIVERED, BLOCKED, FAILED and AWAITING_CHECK separate. A source delivery still needs its recorded outcome/check evidence. PID alone is not ownership; compare the process start token. Never use `os.kill(pid, 0)` on Windows.

## Completed runs and evidence

| Evidence | Final result |
|---|---|
| [85-minute sustained run](autonomous/sustained-pressure-20261204-v2/sustain/sustained-85m-02/independent-final-review.md) | 85/85 VERIFIED, 85 ZIPs / 672 exact members. 38 unique source hashes, 47 repeated-content jobs; 64 replay + 21 local/research. Arrival window ended 00:02:07 UTC. Harness PID 37680 exited; do not restart the same run ID. |
| [Ten-minute burst audit](autonomous/sustained-pressure-20261204-v2/sustain/sustained-burst10m-01/independent-validation.json) | 100/100 VERIFIED after ~63.5 s drain; 100 ZIPs / 689 exact members. 38 unique source hashes, 62 repeated-content jobs. Shared load and restarts prevent isolated-capacity conclusions. |
| [Final ordinary smoke](autonomous/post-restore-smoke/independent-result.md) | `wo-6bea3b514d93b166` VERIFIED through new supervisor ownership. Seven GPT calls; initial CSS-coverage rejection retained, retry passed; exact bytes and cleared lease independently checked. Repeated P03 input, not unseen. |
| [Frozen broad regression](autonomous/final-regression-audit.md) | `55cf917`: 2564 passed / 25 skipped / 0 failures / 0 errors / 2 warnings, 3765.73 s, wrapper exit 0. Child PID 4400 and descendants absent at final observation. Frozen checkout `C:/hive-verify-55cf917`, unique basetemp `C:/hive-test-final-20261204`; fixtures retained. |
| [Final provenance checks](autonomous/source-provenance-final-review/result.json) | `f541db4`: independent 37 passed /14.93 s; actual historical Ornith projection stays provider-unknown from old receipts. No historical mutation. Earlier UTF-8, claim-history and accounting changes have separate targeted evidence; no exact-final-HEAD full suite claim. |
| [Final source comparison](autonomous/maintenance-ornith-escalation/independent-result.md) | Ornith `sj-a2f73d47a37b` FAILED after 3 calls. Only backend changed from frozen GPT contract. Two behavior failures then truncation; not an arbitration success. Gateway IDs prove Ornith; historical episode's wrong GPT label remains preserved. |
| [Original acceptance](autonomous/independent-acceptance/RESULT.md), [repeats](autonomous/final-acceptance-repeat/RESULT.md), [Blender](independent-blender-regression.md) | Original four cases and four repeats independently passed; accepted native artifacts reopened unchanged. Repeat B-memory cites an older procedure, not repeat A. |

The full original `7ec6064` regression remains 2454 passed /28 failed /24 skipped. The replacement has 27 former failures passing and 1 prerequisite skip. The original G2 missing-directory/Git failures remain CAUSE_UNRESOLVED; a clean rerun is non-reproduction, not a diagnosed fix. No private evaluator data was copied to isolated test checkouts.

Campaign source outcomes are 12 jobs: 3 DELIVERED, 9 FAILED; their 29 calls / 39,133 input tokens / 16,609 output tokens / 159.246 active seconds are separate from work orders and supplemental gateway diagnostics. Use the final machine-readable export linked from [pressure results](HIVE_PRESSURE_TEST_RESULTS.md) for the deduplicated campaign aggregate and missing-counter counts. Do not add gateway tokens again or turn canonical nulls into zero.

The [source manifest](autonomous/source-change-manifest-final.json) and [portable patch](autonomous/source-changes-e6c19f1-to-f541db4.patch) cover 16 commits / 55 paths from the baseline; reverse-apply check passed without mutation. Test and evidence counts overlap and are not additive unique-test totals.

## Controlled pause, restart and rollback

Use the existing supervisor controls and allow its active bounded unit to finish. Do not kill a stale PID, delete a lock, force-clear an uncertain lease or reset accounting.

```powershell
Disable-ScheduledTask -TaskName 'HIVE-supervisor-c5d'
& $hivePython -m hive --store C:/hive-work/demo/c5d supervisor pause
& $hivePython -m hive --store C:/hive-work/demo/c5d supervisor stop
& $hivePython -m hive --store C:/hive-work/demo/c5d supervisor status
# Once the old owner has actually exited and outstanding work is reconciled:
& $hivePython -m hive --store C:/hive-work/demo/c5d supervisor resume
Enable-ScheduledTask -TaskName 'HIVE-supervisor-c5d'
Start-ScheduledTask -TaskName 'HIVE-supervisor-c5d'
```

Recheck new owner/start token, heartbeat, exact model config and ordinary work after restarting. The final planned pause measured 947.871 s from stop request to new-owner observation; it includes comparison, model restoration, attribution repair and tests, not exit latency. The old owner's exit was first observed 62.216 s after request, an upper bound. An earlier bounded unavailable-model maintenance unit produced a 100.413 s stop; pause/stop is cooperative between units. See [restart receipt](autonomous/maintenance-ornith-escalation/resumed.json).

Delivered source jobs include pinned-base `change.patch`, `rollback.patch`, manifests and checker evidence. Check the exact base and local edits before applying any patch; model comparison outputs are not automatic replacements for integrated code. To roll back runtime code, prepare a separate checkout at a known revision and run relevant checks before changing the registered launcher. Do not reset this evidence checkout or rewind the canonical Store. Baseline e6c19f1 removes the campaign repairs. Recipe rollback uses `work recipe-rollback <family> --reason <text>` and preserves history; the campaign already exercised rollback to its incumbent.

Disk headroom was measured, not cleaned by deleting user files. At the sustained window's lowest sample C: had 1,589 MiB free; keep watching actual headroom before new large runs. GPU/RAM admission remains enforced. No extra staging worker/harness or small resident model is needed for continuation.

## Prioritized continuation and capability limits

1. For additional maintenance-source research, use the frozen failed contracts, checker and counterexamples to change the hypothesis. Do not blindly repeat either three-attempt GPT/Ornith failure. Correct final Python syntax is necessary but did not satisfy behavior.
2. Test longer uninterrupted offered workload and host-reboot recovery if needed. The completed 85-minute stream, overlapping burst and bounded restarts do not establish multi-hour stability, long-term drift or universal orphan cleanup. Recheck working acceptance artifacts before promotion.
3. Automatic candidate arbitration remains NOT RUN: existing routing is advisory and no valid conflicting answer was produced. A new arbiter should have actual independent candidate/check evidence, not role labels on redundant calls.
4. Weight training and compatible shared-base LoRA switching remain NOT RUN because the inspected install lacks an exercised path. The trainable ranker has two grounded labels, one group and no checkpoint; do not relax readiness or fabricate labels. Current demonstrated learning is reusable procedure memory and bounded recipe adaptation/rollback.
5. Android visual checks, general vision, OBS stress, native lifecycle subphase timing, GPU-kernel overlap and KV/cache effectiveness remain outside established evidence. No additional unused complete top-level acceptance case existed in the authorized snapshot; [unseen-case inventory](autonomous/final-unseen-acceptance/README.md) records the boundary.

New source episodes now use saved request/provider identities with coverage counts. Legacy missing identities are unknown, and the final old Ornith episode remains mislabeled historically; use its independent gateway result when analyzing it. Do not silently backfill history or treat provider identity as GPU-weight attestation.

The four final reports, immutable artifacts, source commits, raw exports and independent checks form the handoff. Continue from this exact local candidate and state, with failures and unavailable measurements intact.
'''
(ROOT / 'HIVE_RESUME_HANDOFF.md').write_text(handoff, encoding='utf-8')
print('Wrote final root reports; preserved native body: ' + native_hash)
