# HIVE autonomous campaign resume handoff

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
