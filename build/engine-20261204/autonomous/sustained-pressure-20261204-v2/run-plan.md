# Sustained HIVE pressure harness — run plan (prepared, not executed)

This plan covers P03/P16/P18 preparation for the 4 December 2026 HIVE pressure campaign. The executable is `scripts/hive_sustained_pressure.py`; it uses existing `work_orders`, `supervisor`, `source_workflow`, and local resource-profile entry points on canonical store `C:/hive-work/demo/c5d`. It does not start or stop the supervisor, change a model, call `W.run_job`, create another scheduler/store, or dispatch by default. The parent controls execution and model residency.

## P03 sustained window

The current prepared inventory contains 38 eligible leaf directories with `index.html` under `D:/HIVE-operator-inputs/mom-site/0b3854a`. Inventory is path metadata only; no source bytes are copied or hashed during `prepare`. The source-root catch-all and pages at `haunt` or `arcade` are excluded because recursive snapshots there could include protected descendants. The walk prunes `haunt/architecture`, `haunt/mechanics`, and `arcade/tub-flight`; snapshots are taken only for selected leaf pages. Each existing site snapshot remains bounded by 128 MiB and 4096 files. Repeated inputs disclose identical source hashes and first ordinal.

The corrected run uses an 85-minute observation window (`5100 s`), one arrival every 75 seconds, and one additional real submission after each four baseline arrivals. This is about 68 baseline plus 17 burst submissions if submit calls do not take substantial time. Later arrivals cycle through the 38 source directories; records distinguish unique content from repeat submissions. Save names include the run ID and ordinal. The failed `sustained-85m-01` attempt is preserved independently; its monitor failure does not count as a sustained workload observation.

Every fourth order requests local composition with research on `index.html`, `require_research`, and `collect_stats`; other orders request replay. Both use normal `site.audit` and `site.preview` capabilities, with no pinned action. The operator supplies the registered local backend. The harness submits through the normal work-order API to the supervisor that must already be running. It samples work/source queues and leases every five seconds by default, resource headroom every thirty seconds, and queue state after each arrival group. It records canonical job histories, attempts, usage, verifier observations, and artifact hashes. Dead PID leases are reported as candidates, not declared orphan processes.

Parent-controlled invocation after confirming the incumbent backend and running supervisor:

```powershell
python scripts/hive_sustained_pressure.py sustain `
  --out build/engine-20261204/autonomous/sustained-pressure-20261204-v2 `
  --store C:/hive-work/demo/c5d `
  --run-id sustained-85m-02 `
  --duration-s 5100 --arrival-interval-s 75 --burst-every 4 --burst-size 1 `
  --backend openai/gpt-oss-20b --execute
```

At window close, the harness stops submitting and leaves queued/in-flight work untouched. Run `refresh` with the same output and run ID after the normal supervisor drains to capture final receipts. A paused/stopping supervisor or noncanonical store is rejected. The harness does not claim that the window alone exercised scheduled idle maintenance: normal automatic maintenance is due after eight new episodes or four hours since the prior cycle.

## P16 idle cycle and incoming work

`idle-yield` invokes the existing `SV.idle` one-cycle API. It requires the supervisor to be stopped/absent, queues empty, and no active leases; it will not alter supervisor control. It watches the canonical numbered maintenance record and submits one ordinary source work order while the record is `MAINTENANCE`. It records a yield only if the maintenance record actually becomes `YIELDED` after that submission. If it observes completion first, the work is submitted afterward and explicitly not called a yield. The parent controls any later supervisor start/restart and can use `refresh-idle` after that to inspect the real job.

## Evidence boundary

Only an offline path inventory has run. The fresh `prepared.json` has `execution_started: false`; no source snapshot, HIVE job submission, idle cycle, model call, or service action was made by this harness. P03/P16/P18 remain unmeasured until parent-controlled live receipts exist. P18 needs the full sustained run and post-window receipts before any resource or stability conclusion.
