# P08 selection integration repair: S1–S4 (Opus integrator)

- Worker: Claude Opus 5.5 (`claude-opus-5-5`), Anthropic, running in the T3 Code / Claude Code harness. Native token, cache
  and subscription usage is unknown. I started no subagents, ran no models, native apps or evaluators, mutated nothing in
  canonical, wrote nothing to the brain, and made no commits.
- Checkout: `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`, proven by the
  first command.
- Hold `dk-62d21e5abd16` was RESERVED, pid 38048, start token 134409963067554557, and live. I checked it read-only
  (`mode=ro` plus `query_only`) before source writes and again before this report; `p08-check.py` also checked it.
- Inputs read: P08_SHARED_CONTRACT.md, p08-integration-worker.md, p08-selection-independent-review.json/.md,
  LEARNING_SELECTION_RUNBOOK.md and p08-coordinator-admission.json. I read no private evaluator code, cases or answers.
- Ruflo hooks were supplied by the coordinator: keyword no-match 0.3, heuristic Opus 0.5687 with uncertainty 0.4849. They
  are advisory only.

## Files
| file | before (reviewed) | after |
|---|---|---|
| src/hive/selection_pipeline.py | a3a2a30d…c229c | d869baa20e25786ae7392914fe640503ecd42577e160782a34a83adfafa0aa31 |
| tests/test_selection_pipeline.py | c0612da2…758d | dcef2eb5cab0878016ca654610fa28390397abc4d24a12212f04ccff7ff83912 |
| docs/LEARNING_SELECTION_RUNBOOK.md | 979f0257…b035 | 25a8f6c57743c20880df5d7ca8b867c3497df2f95cbfe31877f8cda636576ed1 |
| src/hive/lineage.py | 650d0ffc…13c3 | unchanged |
| src/hive/checkpoint_manager.py | 4d25676a…6477 | unchanged |
| tests/test_lineage.py | dcff4a93…0091 | unchanged |

All files are LF, as before. I did not touch cli.py, review_gate, the ranker thresholds, `Executor._decision`,
outcome_learning, executable_skills, skill_specialist, or any coordinator or evaluator files.

## Repairs and exact API changes

### S1: exposed task-input partition
New keyword: `freeze(..., exposed_inputs=())`. New optional per-case key: `hidden_refs`.
- `exposed_inputs` is a list of intact Store artifact refs (immutable pins). It is allowed only with
  `evidence_class="controlled_fixture"` and `retention_mode="same_source_mechanism"`; natural evidence and other modes are
  refused.
- Every pin must appear in some case's `refs`. A pin may not overlap any case's `hidden_refs` or their non-P0 ancestors.
- The pins stay in case lineage: `split_conflicts` still unions them, giving one honest component, and
  `independent_dataset_holdout` stays false. Only those exact refs are subtracted from candidate-source leakage.
- `hidden_refs` join the case lineage, so candidate overlap with them, including through sibling lineage, still refuses.
- Pins are recorded in the spec as `exposed_task_inputs`. They are re-verified at ingest (refusal), evaluate (INCONCLUSIVE)
  and activate (refusal).

### S2: transitive components
- `evaluate.group_scores` and the `min_groups` winner rule are now keyed by the frozen `component`, not by `group`.
- `evaluate` adds `component_groups`: the descriptive labels for each component.
- `freeze` refuses `min_groups` larger than the number of evaluation components.

### S3: structured receipts
`_receipt_problem` no longer scans text for 64-hex strings. A natural receipt artifact must be a JSON object with these keys:

| key | rule |
|---|---|
| `candidate`, `case_id` | required; must equal the check's |
| `evaluator_sha256` | required; must equal the frozen evaluator sha256 |
| `output_sha256` | exact output artifact digest (preferred) |
| `stage_zip_sha256` | must equal the output artifact's explicit top-level `stage_zip_sha256` |
| `evaluator_manifest_sha256` | required when dependencies are pinned; must equal the frozen value |
| `comparison`, `verdict` | optional; must match the check when present |

At least one of `output_sha256` and `stage_zip_sha256` is required, and every one named must match. Extra keys (for example
`run_receipt_sha256`) are ignored. Missing or invalid receipts still refuse at ingest, and are ignored as UNKNOWN in
evaluate.

### S4: evaluator dependency pins
New evaluator key: `dependencies=[{path, role: code|case|config|data, sha256}]`.
- It requires a verified entrypoint `path`. Freeze hashes the bytes, stores resolved paths and computes the content-only
  `manifest_sha256` = sha256(`_json({"entrypoint": sha256, "dependencies": sorted [[role, sha256], ...]})`).
- A caller-supplied `manifest_sha256` must match that value, and is refused if no dependencies are given. Duplicate paths
  are refused.
- New `_pin_problems(store, spec)` re-hashes the entrypoint and dependencies and checks the exposed pins. It runs in
  `ingest` (refusal "frozen pins no longer verify: …"), `evaluate` (reasons, giving INCONCLUSIVE) and `activate` (refusal).
- It catches changed, missing and moved files. Contents are never parsed or recorded; the spec stores only path, role and
  sha256.

## Call examples (for coordinator binding)
```python
EVAL = {"identity": "evaluator-x", "version": "1", "sha256": ENTRY_SHA, "path": ENTRY,
        "dependencies": [{"path": LIB, "role": "code", "sha256": LIB_SHA}, {"path": CASES, "role": "case", "sha256": CASES_SHA}]}
cid = SP.freeze(s, ..., evaluator=EVAL, ...)
manifest = SP.frozen(s, cid)[0]["evaluator"]["manifest_sha256"]      # hand to the independent evaluator
receipt = s.put_artifact({"candidate": CAND, "case_id": "e1", "evaluator_sha256": ENTRY_SHA,
                          "output_sha256": OUT_REF[len("artifacts/"):-len(".json")], "verdict": "PASS",
                          "evaluator_manifest_sha256": manifest, "run_receipt_sha256": RUN})
ck = SP.make_check(s, comparison=cid, candidate=CAND, case_id="e1", output_ref=OUT_REF, evaluator_sha256=ENTRY_SHA,
                   checker="evaluator-x", independence_key="k", scope="whole_result", output_type="media",
                   verdict="PASS", receipt_refs=[receipt])
# controlled fixture on one exposed clip
clip = s.put_artifact({"public_clip_sha256": CLIP_SHA})
cases = [{"case_id": "e1", "group": "clip", "split": "evaluation", "refs": [clip], "hidden_refs": [ORACLE]}, ...]
SP.freeze(s, ..., cases=cases, evidence_class="controlled_fixture", retention_mode="same_source_mechanism",
          exposed_inputs=[clip])
```

## Tests
Run through the admitted wrapper:
`python -B -X utf8 build/engine-20261204/cohesive/p08-check.py selection-repair --mib 64 -- tests/test_selection_pipeline.py
tests/test_lineage.py tests/test_dispatch_gate.py tests/test_console.py`

| | |
|---|---|
| receipt | `p08-selection-repair-42bb83c3.json` (sha256 9abd40842387c5b513830c08f9fabe81cc1b3d1a0e785fb066163ef5efd667f1) |
| junit | `.xml` (52d277ae3b2593e57678ef10024e24bc0a3634dbb56f684c7d2a49163bfded29) |
| result | 80 passed, 1 skipped; exit 0; `same_source: true` |
| `source_after` for selection_pipeline.py | d869baa2…, which equals the final bytes |
| disk lease | dk-68952c1998b8, RELEASED; 3.75 MB measured of 64 MiB declared |

The previous receipt `p08-integrator-final-ee5c9782` had 76 passed and 1 skipped. The 4 new tests all pass, and every
pre-existing test also still passes. The test helpers now emit structured receipts with the same semantics as before.
I ran the suite once, with no repeated broad runs, and overwrote no prior receipts.

New regressions:
- `test_s1_exposed_task_inputs_are_an_explicit_pinned_fixture_partition`:
  - the shared clip freezes only under explicit controlled_fixture, same-source and exposed scope, as one component with
    the ancestry kept;
  - refused: no declaration, natural reuse, natural or independent mode with exposed inputs, an oracle declared exposed, an
    undeclared exposed ref, a non-intact pin;
  - refused as leakage: a candidate built from a hidden oracle, from a sibling of the hidden lineage, or from an undeclared
    shared recipe;
  - a pin tampered after freeze gives an ingest refusal and an INCONCLUSIVE evaluation.
- `test_s2_min_groups_counts_transitive_components_not_group_names`:
  - min_groups=2 is refused for renamed copies that share a ref and for sibling variants that share an ancestor;
  - renamed copies yield one group score;
  - disconnected components meet min_groups=2, and one win plus one tie gives INCONCLUSIVE.
- `test_s3_receipts_bind_structured_output_identity_not_shared_hashes`:
  - refused: a receipt carrying only a shared source or requirement hash; shared hashes placed in output fields; a foreign
    candidate's output or stage; candidate b's genuine receipt relabelled into a check for candidate a; a wrong
    candidate, case or comparison; a verdict mismatch; a wrong evaluator;
  - accepted: an exact `output_sha256` (with extra keys present) and an exact explicit `stage_zip_sha256`.
- `test_s4_evaluator_dependency_pins_verified_at_freeze_ingest_evaluate_activate`:
  - freeze refuses: a wrong sha, a missing file, a bad role, a duplicate path, dependencies without a path, an
    unverifiable manifest, a mismatched manifest;
  - a receipt without the manifest attestation is refused;
  - an imported module changed while the entrypoint bytes stay the same gives an ingest refusal and an INCONCLUSIVE
    evaluation;
  - a moved case file is refused, and restoring the exact bytes passes again;
  - fixture activation is refused while a dependency is changed (no checkpoint switch) and succeeds after restore.

## Preserved
- Production `activate` still records the existing review_gate verdict with `promoted: false`. No production `.promote(`
  call was added (grep found none in selection_pipeline.py), and test_dispatch_gate passed.
- Fixture promotion still requires a labelled isolated store, and canonical c5d is still refused as a fixture.
- The review_gate and ranker thresholds and the `Executor._decision` incumbent wrapper are unchanged.
- Failed, unknown and unfinished attempts are retained; candidate metadata stays non-executable; strict independent mode
  is the default and unchanged.
- The P01–P07 accepted effects are untouched. Only the three files listed above changed.

## Limitations
- Dependency pins cover only declared files. Undeclared imports are not discovered, because that would require parsing
  private evaluator code.
- Receipts are bound by content. Who authored a receipt remains the coordinator's evaluator-role trust boundary.
- Spec fields were added (`exposed_task_inputs`, per-case `hidden_refs`, and evaluator `dependencies`/`manifest_sha256`), so
  comparison ids differ from earlier freezes. No canonical comparisons existed.
- The test file hash is not part of the wrapper's `src/hive` source manifest, so it is recorded above. The runbook was
  edited after the test run; it is docs only.
- No real route fit, comparison outcome or promotion is claimed. Readiness is still COLLECTING_DATA.
- Source ownership is released with this report.
