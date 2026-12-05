# Sustained HIVE pressure harness — run plan (prepared, not executed)

This plan is for P03, P16, and P18 in the 4 December 2026 HIVE pressure campaign. The executable is [hive_sustained_pressure.py](../../scripts/hive_sustained_pressure.py); it uses the existing `work_orders`, `supervisor`, `source_workflow`, and local resource-profile entry points on canonical store `C:/hive-work/demo/c5d`. It does not start or stop a supervisor, change a model, call `W.run_job`, create another scheduler/store, or dispatch by default. Root controls the actual sustained window and model residency.

`prepare` inventoried 41 eligible owned directories containing `index.html` under `D:/HIVE-operator-inputs/mom-site/0b3854a`. It explicitly did not descend into `haunt/architecture`, `haunt/mechanics`, or `arcade/tub-flight`; it also excludes the source-root catch-all page. Source bytes are snapshotted only when a scheduled job first uses that directory, with the existing site-tool limits of 128 MiB and 4096 files per source. Repeat submissions disclose identical source hashes and their first ordinal; they are not counted as novel source inputs. All work-order names include the unique run ID and ordinal.

## Sustained workload shape

The prepared default is an 85-minute observation window (`5100 s`) with one ordinary arrival every 75 seconds and a burst of two additional independent submissions after every 12 baseline arrivals. If the window completes without a long submit delay, this yields about 68 baseline arrivals plus 10 burst arrivals (about 78 total). The source inventory has 41 directories; later uses cycle through that inventory and carry `repeated_source_content`/`repeat_of_ordinal` metadata. The report will separately count submissions, unique job IDs, unique source hashes, and verified outputs.

Every fourth job is a real local-composition task with `site.audit`, `site.preview`, `research_sources: ["index.html"]`, `require_research: true`, and `collect_stats: true`. Other jobs use the existing replay composition for the same two verifiable capabilities. No action is pinned in the contract, so routing remains open to the real composition logic; the site observer/verifier decides acceptance. The parent chooses the already-resident registered backend when starting the run. Jobs are staggered, not sent as cloned simultaneous work. Burst arrivals are small and occur only after the initial ordinary-rate phase.

During the window the harness samples canonical work-order and source-workflow queue states every five seconds by default, resource headroom every thirty seconds, plus samples after each arrival group. It records supervisor status, per-job active lease PID liveness, and dead-PID lease candidates. It does not claim to detect unrelated orphan processes without a HIVE job lease. At window close it stops submitting and leaves running/queued work untouched; a later `refresh` reads the final work-order receipts after the parent-controlled supervisor finishes them. Queue-wait and run durations are derived from canonical job-history timestamps, while `events.jsonl` provides harness arrival/poll timestamps. All per-job attempts, observations, canonical usage, and artifact SHA-256 values are saved.

Example parent-controlled preparation and execution:

```powershell
$env:PYTHONPATH = 'C:/hive-work/cmp/src'
python scripts/hive_sustained_pressure.py prepare `
  --out build/engine-20261204/autonomous/sustained-pressure-20261204 `
  --run-id p03-p16-p18-20261204
python scripts/hive_sustained_pressure.py sustain `
  --out build/engine-20261204/autonomous/sustained-pressure-20261204 `
  --store C:/hive-work/demo/c5d `
  --run-id sustained-85m-01 `
  --duration-s 5100 --arrival-interval-s 75 --burst-every 12 --burst-size 2 `
  --backend openai/gpt-oss-20b --execute
python scripts/hive_sustained_pressure.py refresh `
  --out build/engine-20261204/autonomous/sustained-pressure-20261204 `
  --store C:/hive-work/demo/c5d --run-id sustained-85m-01
```

Do not launch `sustain` until the parent confirms the normal supervisor is already alive, the chosen model is the planned incumbent, and current queue/resource headroom is suitable. The harness refuses to start a supervisor itself. A paused/stopping supervisor or non-canonical store also causes a preflight refusal.

## P16 idle maintenance and incoming work

The separate `idle-yield` action exercises the same production `SV.idle` single-cycle path. It requires a stopped/absent supervisor and empty queues because `SV.idle` correctly refuses while another supervisor owns the store. The harness watches the canonical numbered `supervisor/maintenance/N` record and submits one real-source replay work order immediately if it observes the cycle in `MAINTENANCE`. It records a yield only when the resulting cycle is actually `YIELDED` and the submission occurred while the cycle was active. If the maintenance cycle finishes before the first active-state observation, it submits after completion and labels that result as “after cycle,” never as a yield. It does not start/restart the service or run the queued job; the parent-controlled supervisor can drain it afterward and `refresh-idle` captures final status.

Normal automatic maintenance is due after eight new episodes or four hours since the previous cycle. The 85-minute pressure window alone does not imply an automatic scheduled maintenance run; P16 is an explicit one-cycle exercise of the existing idle path, not a change to cadence. The idle operation may perform a real eligible maintenance unit, so the parent decides when to invoke it relative to model use.

```powershell
python scripts/hive_sustained_pressure.py idle-yield `
  --out build/engine-20261204/autonomous/idle-yield-20261204 `
  --store C:/hive-work/demo/c5d --source-rel compare/myr5-vs-zombies-run `
  --run-id p16-idle-arrival-01 --execute
# After the parent resumes/starts the existing supervisor and the queued job settles:
python scripts/hive_sustained_pressure.py refresh-idle `
  --out build/engine-20261204/autonomous/idle-yield-20261204 `
  --store C:/hive-work/demo/c5d --run-id post-supervisor-resume-01
```

## Evidence boundary

Only the prepare/inventory step has run so far; it read owned path metadata and wrote `prepared.json`. No HIVE job was submitted, no idle cycle was run, and no live model call or service action was made by this harness. The P03/P16/P18 checklist remains pending until parent-controlled live receipts exist. P18 conclusions require comparing resource/lease observations across the full sustained window and post-window refresh; the prepared design alone is not evidence of throughput, restart recovery, or memory stability.
