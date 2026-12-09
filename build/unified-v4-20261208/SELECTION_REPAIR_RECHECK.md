# Independent recheck of bounded selection-history repair — 8 December 2026

**Scoped acceptance (final source below): ACCEPT for the bounded selection-history repair, with one P3 and two unproven P3 notes.** Not whole-runtime qualification, not wheel/package acceptance, not natural learning.

On the **final** source: **21 passed, 0 failed** in 282.64s (original 10 independent + parent 5 history + my 4 new + `test_fake_receipt_or_caller_verdict_never_accepts` + corrected isolated installed-layout test).
On the **intermediate** source: 14 passed (original 10 + parent 4 history), and my own race test **failed**, confirming a real P2 (below). That failure is preserved as evidence, not weakened; the final source fixes it.

## Target, scope, provenance

Workspace `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87` (dirty working tree, as declared). Read AGENTS.md, README.md, docs/brief.md, SELECTION_RECHECK.md, the bridge and pipeline source, `storage.py` (Store/project_job/record_evidence), the relevant `work_orders.py` usage accounting, the parent history tests, and my own prior independent tests.

Provenance, recorded honestly: the parent's Ruflo consultation was advisory (tester 95%, heuristic Opus 63%). I am the cheaper authorized **Claude Sonnet 5.5** (`claude-sonnet-5-5`) reviewer, executed in the Claude Code harness. I made no router, model, inference, network, service, download or API call and started no nested agents. Python `C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe`, with `HIVE_RESOURCE_FIXTURE=1 HIVE_RUNTIME_PROFILE=development PYTHONPATH=C:/hive-work/cmp/src PYTHONDONTWRITEBYTECODE=1`, `-B -p no:cacheprovider`. All Stores were synthetic disposable pytest `tmp_path` Stores or `tempfile` probe Stores. No Git mutation, no canonical c5d, no live MOM/OBS/private evaluator.

Files owned/written: `tests/test_pantheon_selection_history_recheck.py` and this report (plus a scratchpad probe script outside the repository). No production or existing-test edits. `tests/test_pantheon_selection_recheck.py` is unchanged (856ef489…).

Helper audit before execution: conftest autouse fixture only creates a temporary campaign ledger; `initialized`/`completed`/`evidence_counts` are the existing local helpers; jobs run pinned local deterministic operators and S05; no fixture Git, loopback, or model path. My races use a second `Store(root)` connection on the same temp Store inside a monkeypatched `put_artifact` (the exact gap between ingest's unlocked reads and `BEGIN IMMEDIATE`); nothing opens a socket.

## Source/hash record

| File | Prior frozen | FINAL (verified before and after the final run) |
|---|---|---|
| `src/hive/pantheon_selection_bridge.py` | `ccb8bae1501c8f6447946025ded8d5938c785a6768746d7dc7eb0267a7fb39d1` | `18fa1c7182851b417cad5c225b8d25b5ae08c0871dba5ef362544e4fb5a0c258` |
| `src/hive/selection_pipeline.py` | `8d1310076a1335430269f5eedf3ab54e023fa2dafcea7ed10577d91349709772` | `db33926faeb7661a27ae2a33c95c0be52d2753db8140f5617636302e9bb8e802` |
| `tests/test_pantheon_selection_history.py` | `de306c0d…` | `3325f00bcf554cf2bfdcafe7921faac1f312b5accecf9f0b18ab9e2df4d4dcfa` (5th test added) |
| `tests/test_pantheon_selection_bridge.py` | `bff4f8d0…` | unchanged |
| `src/hive/pantheon_verification.py` / `configs/pantheon-verifiers.yaml` | `cd65f589…` / `67c7fbd0…` | unchanged |
| `src/hive/work_orders.py` | `47725be7…` | unchanged |
| `tests/test_pantheon_selection_recheck.py` | `856ef489973c4e9482fc6ecf2dc90671bc1b22121cf68af8cb706a6d987b10e8` | unchanged |
| `tests/test_pantheon_selection_history_recheck.py` (mine) | — | `cbbd08b81f18b87a3f68484538da71f2c29a9a1f9ed9471ffd425b52fdbc42a4` |

Timing caveat: the source changed during my review. My first race failure (below) and the 14-pass run were on the **prior** source. One intermediate run (4 passed + the race failure, 107.01s) printed the final hashes only *after* it ran; its failing result shows the process imported pre-patch code, so I do not count it as final-source evidence. All final-source claims rest on the single 282.64s run below, with hashes confirmed identical before and after it.

## Findings

### P2 (confirmed on the prior source, fixed on the final source) — report admitted after the comparison run was closed

`SP.ingest` read `RunStates.resume` before taking the writer lock and did not recheck the run state inside it. Reproducer (`test_concurrent_decision_cannot_be_followed_by_a_late_report`): a second connection calls `SP.decide` between ingest's unlocked reads and `BEGIN IMMEDIATE`. On the prior source:

- the report event and the outcomes-index row were both committed after the run was ACCEPTED/terminal (events=1, index=1);
- ingest then raised `IllegalTransition ... is ACCEPTED (terminal, immutable)` from the post-commit `rs.transition(...RUNNING)` — a non-`ValueError` error **after** a durable commit;
- the persisted decision no longer reproduced: persisted attempts 0, current evaluation attempts 1, `reproduces: False` (probe output).

Impact was bounded: the persisted decision was INCONCLUSIVE, so no activation or selection flip was reachable (a SELECTED run has every case terminal, and activation/reuse require decision reproduction). It was an evidence-closed invariant violation and a wedge for that closed trial.

Final source: ingest now reads the latest `run_events.to_state` inside the writer transaction and requires ADMITTED/RUNNING (`selection_pipeline.py:391-392`, message `comparison evidence closed during report admission`). My test and the parent's deterministic equivalent (`test_comparison_closed_before_admission_lock_refuses_late_report`) both pass; both assert no report event, no index row, and no execution effect.

### P3 — residual error-after-commit window (low)

The `ADMITTED -> RUNNING` transition stays outside the lock. If `decide` closes the run in the instant between COMMIT and that transition, ingest can still raise `IllegalTransition` although the report was legitimately admitted *before* closure and `decide` evaluates it. This is spurious-error only; the report is valid and authenticated, and a retry correctly reports "evidence closed". Not reproduced deterministically; noting it because the repair deliberately kept the transition outside to avoid a nested transaction. Optional hardening: treat a terminal state after a durable admission as success.

### P3 (unproven, reasoning only) — non-monotonic active seconds can wedge a case

`work_orders.py:888-924,1074` charges a `reserve` into `usage.active_s` at dispatch and subtracts it after the attempt. If an UNFINISHED report were ever admitted while an attempt is outstanding (for example, a second process running `B.run` concurrently), a later report's delta could be negative, and `delta >= 0` would then refuse it forever. This path needs concurrent `B.run` processes on one Store. I did not reproduce it and did not claim it. Fail-closed, not a correctness-of-selection issue.

### P3 — only the lock-time re-read pins the status of historical COMPLETED/UNFINISHED observations

`validate_report_history` authenticates FAILED_INFRA against the historical job state, but COMPLETED/UNFINISHED are authenticated at admission and then via the current check/receipt (`_case_verdict` → `validate_check`). Forging a status needs a forged event in the owner journal, which the stated threat model (no journal rewriting) excludes. No bypass found via the retained index or immutable artifacts.

## Assessment against the requested questions (final source)

- **Admission atomic/current under lock:** yes. History, run state, report/source/cost state and the append of event+index are inside one `BEGIN IMMEDIATE`. Verified: injected competing same-attempt writer → `report history changed during admission`, exactly one event, one index row, no open transaction (`test_competing_same_attempt_writer_is_detected_under_the_lock`); closed run → refused (above); parent injection after event write rolls back journal and index together.
- **Truncate/reorder/duplicate/borrow:** index must equal the ordered owner admission refs. Parent drop/duplicate/reorder tests pass: evaluation INCONCLUSIVE, costs null, no_gain null, activate/run refuse, no effect counts change. My borrowed-from-another-trial test passes (foreign-comparison report indexed in a different Store → `validate_report_history` ValueError, INCONCLUSIVE, null wall_s).
- **Cost deltas / source drift / check bindings:** the original substitution tests (output_ref, evaluator, effort +1000s, check_refs) and rebound-activation tests (3) pass. Costs are recomputed from the historical job total at observation seq-1; the delta rounding path matches (`pantheon_runtime.py:704` also rounds to 3 places), so I found no spurious valid-history rejections. Source drift is covered by `_assignments → _bound → _source` hashing, not separately mutated (no production edits permitted).
- **Valid pause/restart/replay and legacy:** STOP/held pause → restart → replay passes with exact deltas; `test_fake_receipt_or_caller_verdict_never_accepts` (the parent's previously failing author case, now permitting repeated zero-cost observations of a completed job while retaining attempt order and exact cumulative delta) passes. Legacy selection path is gated on `recipe_case_refs`; the only visible legacy-wide change is the nonfinite-effort refusal.
- **Query-only reads byte-preserving:** `test_query_only_reads_preserve_every_store_byte_even_for_invalid_history` hashes every file under the Store (including sqlite, WAL/SHM and artifacts) before/after `B.inspect` and `SP.status`, for both a valid history and a tampered (reordered) index. Unchanged in both cases.
- **Current-vs-historical status confusion:** none found. Old UNFINISHED observations stay historical after completion; `run` skips only on the latest report's status; evaluation uses the highest attempt per key.

## Commands and exact results

Intermediate source (prior hashes):

```powershell
python -B -m pytest -p no:cacheprovider -q --tb=short -rA tests/test_pantheon_selection_recheck.py tests/test_pantheon_selection_history.py
```
**14 passed in 172.54s.**

```powershell
python -B -m pytest -p no:cacheprovider -q --tb=short tests/test_pantheon_selection_history_recheck.py -k "decision or competing or borrowed"
```
**2 passed, 1 failed in 12.48s** (the failure is the P2 above; the 4th, byte-preservation case, was deselected).

Intermediate-to-final transition (mixed, informational only): `tests/test_pantheon_selection_history_recheck.py` plus the isolated installed-layout test: 4 passed, 1 failed (the same P2 race) in 107.01s.

Final source:

```powershell
python -B -m pytest -p no:cacheprovider -q --tb=short -rA tests/test_pantheon_selection_recheck.py tests/test_pantheon_selection_history.py tests/test_pantheon_selection_history_recheck.py "tests/test_pantheon_selection_bridge.py::test_fake_receipt_or_caller_verdict_never_accepts" "tests/test_pantheon_selection_bridge.py::test_isolated_installed_layout_runs_standalone_and_integrated_cli"
```
**21 passed in 282.64s (0:04:42), 0 failed, no skip/xfail.** Composition: 10 original independent + 5 parent history + 4 mine + 1 author case + 1 corrected isolated installed layout (theme-packs copy now present, so the earlier P2 fixture gap is closed).

No full disk suite, broad regression, or repeat of the parent's 53-test run was done, per instruction.

## Limits

This accepts only the bounded retained-selection-history repair on the stated public synthetic engineering fixture (zero models, zero spend, fixed deterministic tools). Real wheel packaging remains on separate HOLD; the isolated installed-layout pass is a relocated-copy test, not package acceptance. No natural learning acceptance, independent dataset holdout, capability qualification (UNKNOWN), production activation, deployment, or concurrency/multi-process qualification is established. Source remains `dirty:true`.

Reviewer-owned files are released to the parent. No edits or workers remain pending.
