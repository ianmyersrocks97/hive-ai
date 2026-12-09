# Learning lane runbook (coder B) — 2026-11-29

Store: any HIVE Store (c5d = C:/hive-work/demo/c5d). Everything is kv + content-addressed artifacts + the one job queue; no new database.

## APIs (src/hive/executable_skills.py)
- `capture_episode(root, ep)` VERIFIED + every check PASS + provenance -> skill v1 (generalised: check specs/limits from `provenance.contract_ref`, applicability, declines, prerequisites, rollback, provenance). Same skill -> `EVIDENCE_ADDED`.
- `retrieve_skills(root, contract, limit=3)` -> list of READY skills (max 3, max 3 prerequisites each); `retrieve_report` adds declines/reasons. `[]` = decline -> normal executor. Accepts the source contract as is.
- `execute_skill(root, skill_id, contract)` builds a source contract from CURRENT parameters (never replays a patch), `source_workflow.submit` + `run_job`, persists the invocation before dispatch, then `capture_episode`/`record_failure`. Needs regions in the contract (else NEEDS_INPUT -> normal executor).
- `record_failure(root, ep)`: TIMEOUT/PREPARATION/TOOL/CHECKER/MODEL = infrastructure (no improvement); CHECK_FAILED/WRONG_OUTPUT(+check ran)/PARTIAL/DECLINED = one bounded `skill_improvement` job (queue `enqueue_once`).
- `run_improvement` (lease reserve/settle, local gpt-oss delta <=4 ops, deterministic-diagnostic fallback) -> CANDIDATE version beside the active one. `verify_candidate` re-runs the motivating + <=3 earlier verified contracts; `promote_candidate` only after VERIFIED and unchanged checks; `rollback_skill`.
- `open_capability_continuation(root, exp_id)`: keeps a near-miss capability candidate (extractor d-ad51df7f…), hash-verifies it, builds single-hunk-revert variants, ranks suspects with the local model under a lease. Never promotes.

## Ranker (src/hive/skill_specialist.py)
`export_dataset`, `readiness`, `train` (lease category local_training, logistic regression, saved checkpoint + fresh-process reload check), `shadow_decide` (beside the deterministic prior, prior stays authoritative), `shadow_report`, `status`, `add_bootstrap_examples` (explicit `kind: bootstrap` only), `record_decline_outcome`. Not enough data -> `COLLECTING_DATA` + `desired_work`.

## Maintenance (src/hive/maintenance.py)
`run_cycle` = at most ONE unit then checkpoint/yield: ACTIVE yield -> promote / resume improvement / verify candidate / cap continuation -> consolidate episodes + capability acquire + ranked repair -> train ranker -> cleanup. Gate = `resource_leases.eligible`; retired caps (4/day, 2/incumbent, 6 attempts) kept as history in `maintenance/amendment/B6-leases`; an incumbent is re-attempted only with a NEW failure episode.
`learning_status(root)` (deterministic, read-only): READY / ACTIVE / NEEDS_INPUT / NO_NEW_EVIDENCE / LOCAL_RESOURCE_LIMIT / PAID_RESERVE_PROTECTED / AWAITING_CHECK + next action.
`cleanup_dev(root, apply)` quarantines (reversible, purged after 7 d) unreferenced orphan artifacts >48 h, stale *.tmp, image tars no record names; dry run writes nothing.

## Checks
`python -m pytest tests/test_executable_skills.py tests/test_skill_specialist.py tests/test_learning_maintenance.py tests/test_skills_integration.py -q` then the older maintenance suites (`test_maintenance`, `test_gap_acquisition`, `test_contract_upgrade`, `test_change_impact_route`, `test_improve_qualification`).
Demo (scratch store, loopback stub editor model): `python scripts/learning_demo.py` -> build/function-first/receipts/B_learning_demo.json.

## Limits
Verification of a capability variant needs the sandboxed discovery evaluator with a candidate body as base (shared `discovery.open_improvement` hook not edited here). Demo data is a scratch fixture, not campaign evidence. Invoice cost of this lane is unknown.

## B2 corrections (2026-11-29)
- **One inference path:** `executable_skills.local_call(root, op_key, messages, role, timeout_s)` -> `m2_model.source_call` (gateway, weights/loaded checks, attempt logs, the single lease). Roles: curator 3072/1024, training_planner 2048/1024, executor 4096/2048 tokens; the assembled messages are counted, stored (`skill/call/<op>` + messages artifact) and never truncated (over limit -> `TOO_LARGE`, nothing sent). Same op key never re-dispatches: settled -> stored result; unfinished -> reconciled (dead owner: full reservation settled `unknown`); live -> `INFLIGHT`. No urllib remains. `ES.LOCAL_STUB_ENDPOINT` (demo/tests) makes every call a labelled stub on fixture accounting.
- **Evidence:** every record has `data_kind` real|fixture|stub|synthetic|bootstrap. `grounded_episode/grounded_failure(root, job_id)` read the Store's own source job (DELIVERED/VERIFIED, passed checks + behaviour, readable delivery evidence, visual gate); `capture_episode`, `execute_skill`, `verify_candidate`, dataset labels and promotion trust only that, never a caller dict. Only explicitly fixture/synthetic data may lack a job. `promote_candidate` needs a grounded verification (`allow_synthetic=True` is the test escape).
- **Visual gate:** a contract with required visual evidence is `AWAITING_CHECK` (not captured, not labelled, not promoted) until `job.visual = {state: PASSED, passed: true, receipt_ref}` exists.
- **Ranker:** a real store trains on `real` examples only; a `mark_fixture_store` store may train on everything but reports `evidence_class: demonstration_only` and `heldout_gain_reportable: false`. A decline is a negative only for a grounded mismatch (disjoint extensions, or a decline learned from a grounded failure); normal-executor success is context, not proof. `execute_skill` writes a shadow receipt (`skill/shadow/<inv>`) for every invocation once a checkpoint exists; `shadow_report` joins them to labels by data kind. Training config is validated finite/bounded and stops at `max_seconds` (nothing saved, lease settled `timeout`).
- **Cleanup:** refuses while supervisor/source work or leases are live; re-snapshots under the write lock, restores anything referenced after the move, resolves every path inside the store, never follows symlinks, purges by stamp name only. `refresh_continuation(root, exp)` moves an old capability continuation to the supported `discovery.open_improvement(..., continuation={experiment_id, candidate_ref})` next action.
- **Demo:** `python scripts/learning_demo.py` makes a NEW uniquely named `*fixture*` store (never deletes, refuses populated/campaign paths), stub model only, fixture accounting.
- **Checks:** add `tests/test_learning_evidence.py tests/test_learning_demo_safety.py` to the list above.
