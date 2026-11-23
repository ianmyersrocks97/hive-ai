# Slice E worker report (candidate comparison)

**Decision: candidate `C1-lowercase-forbidden-article` = REJECT_NO_GAIN. State QUARANTINED, promoted=false.** Negative result preserved in `build/v04x/E_run/`. No gain invented.

**Reproduce:** `python -m hive --store build/v04x/E_run/store ooda compare --plan experiments/v04x/country-list-compare.json --out build/v04x/E_run` (writes receipt.json, REPORT.md, candidates.json, partitions.frozen.json). A fresh-process rerun replays from the store and gives the same `result_sha256` (`c626d1c1…2abe2d`).

**Arms**
- P0: incumbent, unchanged (observe, csv_profile_v1, frozen verifier, no repair). It reproduces the driver verdicts on both real sources.
- Deterministic baselines, preregistered: `tool_profile_only`, `tool_scrub_delete`, `tool_scrub_lowercase`. The strongest-baseline rule is frozen in the plan: most passes, then fewest cells changed, then plan order. That selects `tool_scrub_delete`.
- Fixed-specialist route: **N/A**. No model route is approved or executed, and the only deterministic specialist emits data unchanged, which equals P0.
- Learning-off control: the candidate generator with the diagnosis input removed, which produces no rule.
- Candidate C1: the driver's repair, lowercasing matches of the forbidden article pattern. Parent hash is the P0 descriptor; provenance is the failpath diagnosis hash.
- De-duplication: P0, learning_off and tool_profile_only produce identical outputs and are recorded as one alias group. C1 and tool_scrub_lowercase are another alias group. 39 identical executions were skipped.

**Partitions** (written to `partitions.frozen.json` before any arm ran; freeze `811e63a7…363e87330`)

| Partition | Hash | Contents |
|---|---|---|
| earlier_tasks | `ebb2a292…` | real pass commit 0c1a9b9 |
| development | `ab44e8aa…` | real failpath commit 02b3e31 + 2 ENGINEERED |
| test | `44294ff4…` | 4 ENGINEERED |
| next_source | `73cd340e…` | 3 ENGINEERED |

ENGINEERED items are seeded mutations of the two pinned commits. They are labelled ENGINEERED, not unseen and not Level A. Held-out inputs may not duplicate earlier/development inputs.

**Results (passed/n)**

| Arm | earlier | dev | test | next |
|---|---|---|---|---|
| P0 | 1/1 | 0/3 | 1/4 | 0/3 |
| tool_scrub_delete | 1/1 | 3/3 | 3/4 | 2/3 |
| tool_scrub_lowercase | 1/1 | 3/3 | 3/4 | 2/3 |
| C1 | 1/1 | 3/3 | 3/4 | 2/3 |

- Held-out passes: C1 5, strongest baseline 5, P0 1, learning_off 1 (n=7). Paired delta vs strongest = 0.
- The two failures in each repairing arm are the seeded duplicate-key items, which no repair can fix.
- Regression vs P0 was re-checked after every step: none.
- Observed fact: C1's repaired output for the real failpath source has sha256 `800c26a2…`. That equals the pinned later commit's bytes, so the repair reproduces the upstream fix exactly. It is also exactly why a plain regex tool ties it.
- Costs: 0 model requests and 0 generated tokens. 4 network requests, 8,096 blob bytes, 21,233 repo object bytes on disk. Procedure runtime is microseconds; total run about 7 s.
- Uncertainty: n=7 held-out pass/fail items. The paired bootstrap interval is degenerate [0, 0] and supports no population claim.
- `review_gate`: REJECT. No improvement over baseline, n<24, and no independent reviewer or fresh-process reproduction evidence.

**Integrity**
- Candidates are data run by a fixed interpreter, so they cannot write to the evaluator.
- Hashes of experiment_verify.py, experiment_tool.py, the compare module, metric_engine.py, review_gate.py, the plan and manifests are identical before and after.
- `experiment_verify.py` and `experiment_tool.py` have no diff.
- No Level A files were touched or run.

**A6:** Evidence present. The candidate was independently compared against P0 and the strongest applicable baseline, then rejected/quarantined with no promotion. A6 still needs the independent reviewer's confirmation. `fresh_process_reproduced` is recorded as not established in the gate evidence; the rerun I did supports it but does not attest it.

**Files:**
- New: `src/hive/experiment_compare.py`, `tests/test_experiment_compare.py`, `experiments/v04x/country-list-compare.json`, `build/v04x/E_run/*` (the store is git-ignored).
- Edited: `src/hive/cli.py` (`ooda compare`), `.gitignore` (E_run store).
- Appended: a checkpoint in `.hive/agent-budget.json`.

**Tests:** `pytest tests/test_experiment_compare.py` gives 9 passed. They cover:
- tied candidate rejected;
- regression rejected at the test step, with next_source never evaluated;
- regression on an earlier task stops at the first step;
- crashing candidate fails closed;
- weak-baseline win stays QUARANTINE and is never promoted;
- freeze, labelling and disjointness checks;
- deterministic mutations;
- zero-network replay.

The full suite was not run.

**Est. tokens:** about 0.35M including cache reads; price unknown.
