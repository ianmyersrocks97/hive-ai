# Coder B2 checkpoint — 2026-11-29 (not committed)

**Files:** executable_skills.py, skill_specialist.py, maintenance.py (LF), scripts/learning_demo.py, b2_reconcile_scratch.py; tests test_learning_evidence/test_learning_demo_safety/b2_support (new) + 5 updated; B_RUNBOOK, WORKER_CONTRACT notes.

**APIs:** `local_call` = only inference path (m2_model.source_call; curator 3072/1024, planner 2048/1024, executor 4096/2048; messages stored; op key reconciled, never re-sent). `grounded_episode/failure` read Store job records + visual gate (`job.visual.state PASSED`). `data_kind`, `mark_fixture_store`, `refresh_continuation`. Ranker: real store trains real only; fixtures = demonstration_only; shadow receipts `skill/shadow/<inv>`; config validated, timeout stops. cleanup_dev refuses with active work, restores races, contained, stamp purge. Demo: new `*fixture*` store, never deletes.

**Tests:** 92 pass/1 skip (symlink privilege): B suites + test_maintenance. Old code is untracked, so "fails before" was not run; the tests target APIs/defects it lacked.

**Receipts** (build/function-first/receipts): B2_scratch_call_reconciliation — scratch 99.604 s = real 17 leases 5100 in/1111 out/98.662 s (4 urllib-bypassed: 2149/288/2.21 s) + stub 17 (11900/1530/0.592 s) + train 0.35 s; none in canonical c5d, migrate real only. B2_provenance_correction (scratch→fixture, 16→12 examples). B2_learning_demo_fixture (stub-only, 5 post-training shadow receipts). c5d cap continuation next_action → discovery hook, AWAITING_CHECK.

**Runtime lane:** fixture envelope 16384; `grant` raises only tokens_calibration. Direct `run_job(stub)` in unmarked store reads real.

**Remaining:** no live call made/tested on canonical accounting; visual jobs await acceptance; c5d ranker COLLECTING_DATA; variants unverified until discovery runs; invoice cost unknown.
