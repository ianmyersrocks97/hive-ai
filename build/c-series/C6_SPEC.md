# C6 worker spec — one connected acceptance journey through the normal console + package

Repo D:/Repos/hive-ai @ 7a1a28c (C1–C5 committed). Do NOT commit. LF. No new deps.
A FULL REGRESSION SUITE IS RUNNING right now (log build/c-series/full-suite.log). Do NOT edit or add anything under
src/hive/ or tests/ while it runs (a source-hash test fails spuriously). If you find a src defect that blocks the
journey, STOP and report it (file:line, evidence) instead of fixing it. You may add scripts/ and docs/ files and
edit scripts/export_snapshot.py, scripts/hive-operator.cmd, docs/OPERATOR_RUNBOOK.md.
Forbidden: evaluator/*, build/m2, build/c-series/c3-run, c4-run, c5-run, configs/m2_*, configs/operator_policy.json.
Read only what you need: scripts/c4_demo.py and scripts/goal_demo.py (reuse their console/API helpers),
src/hive/discovery.py + capability_registry.py + model_dispatch.py (public functions only), scripts/hive_admission.py,
scripts/export_snapshot.py, scripts/hive-operator.cmd, docs/OPERATOR_RUNBOOK.md.

## Journey: scripts/c6_acceptance.py -> build/c-series/c6-run/ (fresh scratch store, real console server, real
docker, local gpt-oss-20b for exactly the one discovery call; launch the server detached if it gets reaped)
1. Fresh authorized inputs: two snapshots (before/after) from a NEW read-only copy of a real folder not used by
   C3/C4/C5 (e.g. a subtree of D:/MOM Rig/social-ops or D:/production; delete bulk copies after snapshotting).
   Submit goal "Compare before and after inventories: what was added, removed or changed" with allow_discovery
   through the console API.
2. Contract + plan: convert/convert selected, missing step recorded as the gap.
3. Experiment opens and runs (load gpt-oss-20b first; dispatch mode for c3-proposal = shadow or active, record
   which; budget = build-prompt defaults or lower; record VRAM before/peak/after).
4. CANDIDATE_PASSED -> run `scripts/hive_admission.py admit` with the EXISTING authority key (%USERPROFILE%/
   .hive-admission; do not create a new one) -> signed admission. If no candidate qualifies, keep the evidence and
   mark step 4+ INCOMPLETE (do not fake an admission).
5. Resubmit the ORIGINAL goal -> plan [convert, convert, inventory-diff], VERIFIED, download diff.json, sha matches.
6. Restart the console server (kill + start, same store).
7. Submit a DIFFERENT, unused before/after pair (another fresh real-folder pair) WITHOUT allow_discovery.
8. Verify it runs the retained capability (mode retained_capability_execution), 0 model + 0 proposal calls, no new
   experiment, output independently verified.
9. Controls through the console/CLI: STOP during a goal (set STOP before a step -> STOPPED; clear; resubmit ->
   completes), crash recovery (kill the server mid-goal if feasible, restart -> recover() marks INTERRUPTED, resubmit
   completes; if not feasible say so), revoke inventory-diff -> goal UNRESOLVED with no execution, budget exhaustion
   (open a second experiment on a different gap shape or a fresh store with a 0-call/1-call budget -> BUDGET_EXHAUSTED
   or MODEL_UNAVAILABLE without exceeding it; label which), rollback: one real version -> rollback reports
   UNAVAILABLE clearly (cite the two-version fixture test for the working-version rollback).
10. Regression: run scripts/operator_demo.py (the two retained M2 workflows) against a fresh store -> must pass
   9/9 (or its current count); the full suite is the conductor's job (do not run it).
Write build/c-series/c6-run/summary.json with PASS/FAIL/INCOMPLETE per step, ids, receipts, usage
(calls, tokens, container runs, wall, VRAM), and unload the model at the end (`lms unload --all`).

## Package (step after the journey)
Update scripts/export_snapshot.py allowlist so the package contains everything C1–C5 need (src/hive new modules,
configs/capability_types.json, configs/admission_signers, configs/model_dispatch.json, evaluator/c3 except anything
private, scripts/hive_admission.py, docs/ADMISSION_AUTHORITY.md, build/operator bundle as before). Never include
.hive/, keys, stores, or private cases. Build build/c-series/package/HIVE_Connected_Runner_<HEAD7>.zip bound to the
exact HEAD (SNAPSHOT_MANIFEST source_commit), write its SHA-256, extract it fresh into D:/tmp/hive-c6-clean, launch
`scripts\hive-operator.cmd` from there with a temp inputs dir, check /api/operator readiness + one convert goal,
record build/c-series/package/clean_launch.json. Update docs/OPERATOR_RUNBOOK.md with the goal/discovery/admission/
dispatch commands (short).

## Report (<= 350 words): per-step result table, ids/receipts, package path + sha256 + bound commit, clean-launch
result, operator_demo result, anything INCOMPLETE and why.
