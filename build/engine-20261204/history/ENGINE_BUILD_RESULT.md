# HIVE engine build result ? budget checkpoint

Status: **BLOCKED before implementation**. Recorded 2026-12-04T15:25:20.664745+00:00.

The attached execution prompt section 2 and amendment section 10 preserve the inherited development cap and require stopping on exhausted or unestablished allowance. Recovered provider telemetry establishes exhaustion; the previous unknown entries are historical, not proof of remaining authority. No new runtime inference, worker, engine operation, installation, model download, service restart, source change or publication was performed.

## Confirmed target and preserved work

- Source: `C:/hive-work/cmp`, branch `build/prototype`, full commit `0c1dfbb2bfc9b15e79e1c46c6935912c4233cfcf`; tracked files clean at snapshot. Existing untracked history preserved.
- Canonical Store: `C:/hive-work/demo/c5d`; scheduled launcher documented as `HIVE-supervisor-c5d`. Current service health was not probed.
- Published checkpoint locator: https://mominc.online/hive/notes/COMPOSITION/ (historical receipt; not fetched in this run).
- Prior independent staging: `C:/Users/ianmy/AppData/Local/MOM-Consolidation-20261203`. Read its coordinator ledger, spend record and live-drift receipt; do not port its older core over current composition code.
- Existing owners: `src/hive/work_orders.py` (queue/tools/callbacks); `compositions.py` (model decisions, observations and recipes); `composition_maintenance.py` (maintenance/training prerequisites); `resource_leases.py` (resource reservations); `site_tools.py` (current built-in tools). Reuse these interfaces after authority is settled.

## Recovered development usage

Previous composition coordinator alone reports **15,189,543 total tokens**: 15,079,559 input, including 14,710,912 cached input, plus 109,984 output. Even excluding cached input would leave 478,631; that is not the counting rule authorized by the prompt. Workers and older work are excluded from this partial reconstruction.

Current preparation snapshot reports **556,138 total tokens**: 551,458 input, including 455,808 cached input, plus 4,680 output. Later closure calls are not included. Thus the new 60,000-token envelope was also exceeded while reading and reconciling context before these counts were discovered. Compliance cannot be claimed or repaired by resetting the ledger.

Counts come from the latest cumulative `event_msg.token_count` in the two provider log paths saved in `current-state-and-budget.json`. Cumulative events were not summed. Cached input is counted once within input; reasoning is not added again to output. These are provider-reported usage records, not billed charges. Earlier ledgers' statement that telemetry was unavailable is superseded for these two sessions only.

The coordinator could not enforce the requested 8,000-token live-input cap: harness context plus repeated input exceeded it. Merely opening another worker would not solve the budget conflict. New worker dispatches and HIVE runtime calls both remain zero. Historical runtime usage remains 22,960/24,000 with the old window expired; no new runtime window was opened.

## Artifacts and remaining work

A/B and visual acceptance: **NOT_STARTED**. Engine provider: **BLOCKED** at allowance; no compatibility or rendering verdict. Inkling, image delivery, engine recipe and changed-parameter restart: **NOT_STARTED**. Research correction, training and native OpenGame: **BLOCKED**, preserving existing pending tasks. Additional consolidation: **NOT_STARTED**; no new size-reduction claim.

Prior evidence is carried forward only in its original scope: 149 passing tests, recipe restart/reuse, and two canonical MOM consumers are historical receipts in `docs/composition-20261203/`. No tests were rerun because runtime source was unchanged.

The exact historical research continuation is job `wo-0deb5bee1f306fa0` (Gala CSS correction). Its failure was insufficient remaining reservation, not a missing general source list. Training has four qualified examples/two input groups and queued base/data/trainer/serving prerequisites. Native OpenGame remains separate from the already verified HTML replay. No prerequisite is marked resolved by this accounting work.

## Existing commands and exact resumption boundary

The existing launch command is:

```powershell
Set-Location C:/hive-work/cmp
$env:PYTHONPATH = 'C:/hive-work/cmp/src'
python -m hive --store C:/hive-work/demo/c5d work resources
python -m hive --store C:/hive-work/demo/c5d work status
# Only after a valid engine contract and allowance exist:
# scripts/hive-work.cmd <engine-contract.json> C:/hive-work/demo/c5d
```

No engine contract exists yet; the final command is explicitly a template, not an exercised result. The next necessary action is explicit authority revising both development-token ceilings or the counting basis. Preserve the original 90-minute deadline unless Ian explicitly changes it; this checkpoint does not restart time. After that, inspect installed engine/project identity, choose the shortest compatible native route, add it to the existing work-order provider contract, and execute A then restart/retrieve/B. Preserve the $0 additional-spend rule and 24,000 runtime-token cap.
