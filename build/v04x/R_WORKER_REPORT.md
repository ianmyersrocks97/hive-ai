# R worker report: at-most-once model dispatch (BC_REVIEW defect 3)

Base 1c23b74 (uncommitted working tree). Zero real inference.

**Files**
- `src/hive/orchestrator.py` (+10, in `run_one` after the pinned-identity check, before reservation): for `local_*` routes, if `runs.resume(job)["effects_unknown"]` holds a `*:model_dispatch`, finish the job `BLOCKED` (`failure_category` GOVERNANCE, reason `NEEDS_RECONCILIATION: ...`, `needs_reconciliation: [effect ids]`), set `stop_reason`, return `passed: False`. No reservation, no dispatch. `_settle` then maps it to run state FAILED (terminal).
- `tests/_amo_worker.py` (new): subprocess worker, fake Ollama transport counts calls in a file; mode `die` = `os._exit(3)` after the request left.
- `tests/test_dispatch_at_most_once.py` (new, 2 tests): (1) kill after transport, restart: call count stays 1, job BLOCKED/FAILED, unknown effect kept visible; (2) a resolved earlier `blocked:` dispatch (pre-transport abort, RETRY_READY -> QUEUED) still dispatches exactly once under g2.
- `tests/test_prototype_learning.py` (+1): recovery wins comparison, then fails subsequent: `executed_subsequent_procedure == labels_json_recovery_v1`, `selected_procedure_for_future == baseline_v1`, status REJECTED, reason recorded. Stubbed mission runner (no model).

**Fails-on-old proof**: stashed the orchestrator change; crash test fails `assert 2 == 1` (second request reached the model). Learning test mutation (report `executed_subsequent_procedure` := selected) fails; source restored.

**Counts**: narrow 3/3 new green; full suite **769 passed, 3 skipped** (766+3), 32:04.

**Operator resolve path**: none added (no existing `resume`/`review` flag for it). Resolution = re-enqueue the task as a new job (new logical request, explicit operator act). The unknown effect stays listed in `resume()`; `no_unknown_effects` checks in the OODA driver are unaffected.

**Defects left**
- A dispatch that was *receipted* but whose output was lost before the job finished (crash between `effect_receipt` and `store.finish`) is not refused: the receipt stores only a digest, so nothing can be replayed, and the same job id legitimately re-dispatches on STOP resume for code missions. Needs a persisted raw output (or a per-job "result consumed" marker) to close; not done.
- Guard covers local routes only (the only ones wrapped in effects).
- `.hive/agent-budget.json` was CRLF; checkpoint append rewrote it LF (gitignored).

Checkpoint appended to `.hive/agent-budget.json`. Est. tokens ~140k (incl. cache reads). Conductor commits.
