# Build Path Phase 1 + 2 lanes (8 Dec 2026)

Conductor: Opus (integrates, wires CLI, runs the full suite, commits). Builders: one Sonnet per lane.
Plan: `docs/build-path/HIVE_Build_Path_2026-12-08.md` §5 (Phase 1), §6 (Phase 2), §10.1 (ledger fields).
Gap audit: `build/build-path-20261208/build-path-map.md`. Reuse survey: `build/build-path-20261208/reuse-survey.md`.

## Rules for every lane

1. **Reuse gate (founder rule).** Before writing code, read your gap's table in reuse-survey.md and use what it lists ("copy"/"adapt"). Write new code only for what it says is missing. Your handback lists what you reused (file:function) and what you wrote new, and why it was new.
2. **Own only your files** (table below). Do not edit any other file. If you need a change in a file you do not own, describe it in your handback; the conductor makes it. Nobody edits `src/hive/cli.py`; expose a plain function and the conductor wires the CLI.
3. Repo `C:/hive-work/cmp`, branch `build/prototype`. **No git commits, no branch changes, no stash, no reset.** Other lanes are editing other files in the same checkout at the same time.
4. Tests: run ONLY your own test file(s) plus the existing test files that import modules you edited. Never the full suite. Command:
   `cd C:/hive-work/cmp && PYTHONPATH=src python -m pytest <files> -q -p no:cacheprovider --basetemp C:/hive-work/tmp/<lane>`
   (`PYTHONPATH=src` is required: the installed `hive` package points at an old checkout. Keep `--basetemp` short; long paths hit MAX_PATH.)
5. Write files with LF line endings. Python stdlib only; no new dependencies, no pip/npm installs, no clones (both drives are nearly full).
6. Never open `C:/hive-work/eval-private`, any `*-evaluator-private` folder, or any `*private*` folder. Never start models, LM Studio, the HIVE supervisor service or Docker. Never `taskkill /IM python.exe` (kills unrelated services); only kill PIDs your own test spawned.
7. Each lane leaves one test that fails if its "done when" breaks.
8. Hard stop: about 90 minutes or ~200 tool calls. Then write the handback with what you have.
9. Handback: `build/build-path-20261208/lanes/<lane>.md` with: files changed, reused vs new, test command + result (pass/fail counts), CLI functions for the conductor to wire, open issues. Final reply: the handback path + 5 lines max.

## Lanes and file ownership

| Lane | Plan items | Owns (create or edit) |
|---|---|---|
| L1 ledger | P1-6 run ledger (27 §10.1 fields, one JSONL row per task), P1-7 intervention log, P1-10 cap logged | new `src/hive/run_ledger.py`, `tests/test_run_ledger.py`; edit `src/hive/supervisor.py` (row on terminal state, restart detection), `src/hive/task_packet.py` (role arg + applied cap) |
| L2 budget | P1-4 per-task budget parks with written diagnosis, P1-11 approval classes | new `src/hive/task_budget.py`, `src/hive/approval_classes.py`, `tests/test_task_budget.py`, `tests/test_approval_classes.py`; edit `src/hive/work_orders.py` |
| L3 verifier | P1-5 tests frozen+hashed, builder cannot write tests, verifier model ≠ builder model, verdict from exit codes | new `src/hive/test_freeze.py`, `tests/test_verifier_separation.py`; edit `src/hive/roles.py`, `configs/roles.yaml` |
| L4 workspace | P1-3 per-task git worktree, production + frozen roots unwritable, failing-write test | new `src/hive/task_workspace.py`, `configs/frozen_roots.json`, `tests/test_task_workspace.py` |
| L5 gate | P1-8 Gate P1 driver (5 tasks, kill at 3, reboot at 4) + reboot receipt + AtStartup trigger | new `scripts/gate_p1.py`, `tests/test_gate_p1.py`; edit `scripts/Register-HiveSupervisor.ps1` |
| L7 footprint | P2-1 `hive footprint`, P2-6 cache cap + LRU | new `src/hive/footprint.py`, `tests/test_footprint.py` |
| L8 cards | P2-2 skill card format + lint + size cap, P2-5 de-index + card-only search | new `src/hive/skill_cards.py`, `tests/test_skill_cards.py`; edit `src/hive/memory_store.py` |
| L9 graduate | P2-3 / §6.4 `hive graduate`, P2-4 `hive rehydrate`, pointer format, resumable, nothing deleted before verify | new `src/hive/graduate.py`, `src/hive/dedup_pack.py` (copied from `C:/Archive/dedup_pack.py`), `tests/test_graduate.py` |

P1-9 (two models in 16 GB) is a measurement, not code; it waits for a free GPU. P2-7/P2-8/P2-10 follow after L7–L9 land.
