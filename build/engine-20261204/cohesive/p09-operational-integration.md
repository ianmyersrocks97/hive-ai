# P09 lane F — runtime-owned operational source-improvement loop (integration report)

Source `C:/hive-work/cmp` · branch `build/prototype` · HEAD `561aa33` · accepted dirty P08 sources untouched. No model call, install, download, publication, live MOM change,
private-brain read or held-evaluator read. Canonical Store was written only by disk_admission reservation records (3 runs, each released); no hypothesis was registered there.

## What exists
| Path | Role | sha256 |
|---|---|---|
| `src/hive/operational_learning.py` (new, 486 lines) | register / units / run_unit / tick / attach_comparison / status / CLI | `3a9630b28dfeb885246322a284eb14710c0a742cf34e0f36399eb5d497985234` |
| `tests/test_operational_learning.py` (new, 18 tests) | focused receipt below | `da24e418cdf902296f59aa9268783d4eff8ef750f961834c9d17b980e38c4094` |
| `src/hive/maintenance.py` (+19 lines) | the ONLY scheduler hook (below) | `fdc1b75e8606d1968c1f4a41f8ee42361f14c2d5af17ce3945a5b84aee97d34d` |
| `cohesive/p09-operational-run-tests.py` | admitted focused-test runner (reserve → run → release) | `54f12b53a4c072d3803954bd53f7843280bb11906dfcd67071a80db2df08f56d` |

Not edited: source_workflow, selection_pipeline, supervisor, composition_maintenance, registries, other tests, evaluators, canonical Store contents.

## Exact scheduler hook
Actual path: `supervisor._maintenance` → (`composition_maintenance.run_cycle`, unchanged) → `maintenance.run_cycle` → `learning_unit(tiers=(1,2))` → `_skill_units`.
- `maintenance._skill_units`: appends `operational_learning.units(store_root)` (guarded by `find_spec`; any read error becomes a visible `oplearn_unavailable` unit, never fatal to the other units).
- `maintenance.learning_unit`: one branch for `kind.startswith("oplearn_")` → `OL.run_unit`; yield → `None` (the existing "queue asked us to yield" contract); did_work returns like any unit, so one cycle = one unit and `learning_status` shows `READY: oplearn_submit <hid>` automatically.
Units: `oplearn_submit` (tier 1, need 0/0/30 s, category maintenance → existing `RL.eligible` gate), `oplearn_watch`, `oplearn_evaluate` (tier 1, pure reads), `oplearn_observe` (tier 2).

## Loop (all deterministic, one canonical Store, no new queue/daemon/ceiling)
1. **observe** — failed source jobs not owned by a hypothesis are grouped by a generic signature (state, blocker kind, failed step, exception class, zero-attempts). New signature → one record + one diagnosis (cheapest layer: `code` when it failed before any proposal/in the harness, else `procedure`). Same signature again → count only, never re-diagnosed.
2. **register** (operator, explicit, immutable) — `register(store, family, defect, evidence{job_id, expect{...}}, contract, acceptance, expected_effect, author, supersedes=None)`. The runtime reads the *actual retained job* (state, attempts, blocker kind, failed step, exception class, reason) and refuses unless it shows the claimed expectation; the digest stored is of the actual record, not operator text. Contract must pass `source_workflow.contract_problems`; held-evaluator-looking paths, an evaluator equal to the author/candidate model, and an acceptance checker the job may edit are refused. id = sha of the committed fields (tamper-evident). Identical input is idempotent; a second hypothesis in a family must `supersedes` the head and cite evidence the family has not used (`NO_NEW_EVIDENCE` otherwise); predecessor is marked `SUPERSEDED`, never rewritten.
3. **submit** (maintenance, low priority) — verifies the record + evidence again, claims `SUBMITTING` (with the predicted job id) in one txn, re-checks foreground, then `source_workflow.submit(..., intent_id="oplearn:<hid>")` inside `RL.background_work()`; `SUBMITTED`. A job with that exact contract that existed before the claim is never adopted (`OWNERSHIP_CONFLICT`).
4. **watch** — when the job is terminal: not DELIVERED → `CANDIDATE_FAILED` (job evidence retained); DELIVERED → delivery refs recorded with `author_receipts.certify_acceptance=False`; if the delivered change touches the registered acceptance checker → `CANDIDATE_FAILED`.
5. **attach_comparison(store, hid, comparison_id)** (independent evaluator/parent) — refuses unless the frozen comparison's evaluator identity+sha equal the registration, the evaluator is not the author/any producer, requirement matches, exactly one candidate carries the job's exact `evidence_ref`/`manifest_ref` (in `candidate_ref`, `output_refs` or `source_refs`), and a different incumbent exists.
6. **evaluate** — `selection_pipeline.evaluate` (pure read) only when the outcome list/run state changed. Result: unknown outcomes → stays `AWAITING_EVALUATION`; selected → `SELECTED_AWAITING_ACTIVATION`; keep-incumbent/other winner → `NONPROMOTED`; inconclusive without unknowns → `NONPROMOTED_INCONCLUSIVE`. Always `promoted: False`; evidence class and `independent_dataset_holdout` are copied into the result artifact. The runtime never calls `decide` or `activate` (tests fail if it does). Dataset suitability and the 12/4/4/3/6 ranker thresholds are not touched.
7. **next evidence** — each state carries `next` (who does what); a failed/nonpromoted head accepts a successor with new evidence, preserving all history.

## Parent integration (example, generic — nothing job-specific is in the runtime)
```python
import hive.operational_learning as OL
r = OL.register("C:/hive-work/demo/c5d", family="source-prepare-longpath", defect="<public statement>",
    evidence={"job_id": "sj-1ac6d27be306", "expect": {"state": "FAILED", "failed_step": "prepare", "attempts": 0, "reason_class": "FileNotFoundError"}},
    contract=FROZEN_SOURCE_CONTRACT,                       # hive-source-contract-v1, immutable
    acceptance={"evaluator_identity": "<independent>", "evaluator_sha256": "<64 hex>", "requirement": {"id": "...", "revision": "..."}, "evaluator_path": "<optional>"},
    expected_effect={"statement": "...", "measure": "..."}, author="<hypothesis author>")
# the supervisor's idle maintenance now owns it: submit -> (ordinary source job) -> watch.  Standalone: OL.tick(store) ; OL.status(store)
# after delivery: freeze a selection_pipeline comparison whose candidate carries status['delivery'] refs, then
OL.attach_comparison(store, r["hid"], comparison_id); # ingest independent outcomes; OL.tick re-evaluates only on change
# parent decides activation: SP.decide(...) / SP.activate(...) with the production review gate
```
Read-only check against the canonical Store (no writes): `_observed` on `sj-1ac6d27be306` → state FAILED, failed_step `prepare`, attempts 0, reason_class `FileNotFoundError`, signature `2c18512e242a6574`, diagnosis layer `code`; the Store has 14 failed source jobs in two signatures (13 / 1). The first `oplearn_observe` unit will write those observation records once.

## Test receipt (focused only; no full suite)
- Runner: reservation `dk-220c8e91fc8b` / `dk-d52e2cc07161` (scratch `C:/hive-work/p09-checks/operational-<stamp>` 256 MiB + 16 MiB canonical record growth, observe_growth off), TEMP/TMP/TMPDIR/basetemp redirected, `-B`, no pytest cache; each released (`RELEASED`).
- Failure preserved: `operational-20261206T075658/pytest.log` (sha256 `87fa5229…77fc`) — first run, 2 passed / 1 failed. Cause: my test spy counted the fixture's own `SW.submit`; test corrected, not runtime.
- Passing: `operational-20261206T075716` (mine, 18 passed, 6.12 s) and `operational-20261206T075734` (mine + `test_learning_maintenance.py` + `test_composition_maintenance.py`, **31 passed, 9.31 s**; log sha256 `eab3ba56…28b8`, junit `99bc123a…dfea`). Slowest: 0.77 s.
- Covered: duplicate evidence (idempotent register, `NO_NEW_EVIDENCE`, observe coalescing with diagnosis called once, no resubmit/re-evaluate), registration tamper (record altered → never submitted) and changed retained evidence, 4-thread concurrent submit → one job, interruption between claim and submit (+ job created by the dead process) resumes once, foreground / supervisor pause / resource-gate skips with no write, claim-then-foreground yield, runnable candidate makes standalone cycle yield, real maintenance hook (`learning_unit`, `learning_status`, broken-record unit), failed candidate retention + successor preserving history + no new-evidence refusal, self-receipts non-certifying + checker-edit rejection, evaluator separation / exact artifacts / incumbent / frozen-evaluator checks, AWAITING_EVALUATION without promotion claim, selected-awaiting-activation and keep-incumbent nonpromotion, runtime never calls `SP.decide`/`SP.activate`.
- Bytecode: no `.pyc` for the new module found in src/tests/cohesive.

## Limitations / what the parent must still prove
- **Cadence gap (not fixed — supervisor.py is not mine):** `Supervisor._due` counts only supervisor episodes (`supervisor/episodes`) and composition episodes. A finished source job does not bump them, so idle maintenance may not wake after the candidate finishes. Either extend `_due` to include `bool(operational_learning.units(root))`, or call `supervisor.idle(store)` / `OL.tick(store)`.
- Tests write source-job records directly; no real model, repository or supervisor-driven source job was run. The parent must register the real hypothesis and show the runtime trace (submit → job → watch → comparison → result); this module being developer-authored is not itself autonomous improvement.
- `attach_comparison` and the independent comparison itself are manual/independent by design; activation is not wired (`SP.decide/activate`, review gate remain the parent's). No `record_activation` linkage was added.
- Evidence must be a retained *source job* record; other defect kinds (duplicate load, usage, memory pointer) need a similar `_observed` extractor.
- `HELD_MARKERS` (`holdout`, `evaluation-reservation`, `reserved`, `evaluator-private`) is a conservative path filter, not proof of non-exposure.
- The first `oplearn_observe` on the canonical Store records all 14 historical failed jobs in one unit (idempotent afterwards).
