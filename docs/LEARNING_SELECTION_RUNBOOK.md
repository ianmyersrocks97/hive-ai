# Learning / selection runbook (Prompt08)

`src/hive/selection_pipeline.py` is a thin typed adapter over existing mechanisms: lineage genomes, `RunStates`,
immutable Store artifacts and `Checkpoints`. It adds no queue, runtime, database or policy authority.

## Current readiness (unchanged)
2 grounded real labels (1 positive, 1 negative), 1 group, no checkpoint = `COLLECTING_DATA`. No real route fit or route
promotion is supported. The production `review_gate` stays as it was: 24 matched held-out tasks, independent reviewer,
positive CI and the other required flags. New candidate labels or data never imply model-weight training.

## Lifecycle
1. **Register candidates** with `register_candidate(store, kind, requirement, candidate_ref, output_refs, method_lineage,
   source_refs, applicability, predictions, author, predecessor=None)`. `kind` is `procedure`, `route_policy` or
   `artifact_method`. Every ref must already be an intact Store artifact. A candidate is a NON-executable genome:
   operator `candidate_metadata` with `executable: False`, and its body is `{"metadata": ...}`. Any interpreter that compiles
   genome `text` fails closed on it. `register()` still refuses every class except `data_rule`, and accepts
   `generated`/`code` only with container isolation.
2. **Freeze before outcomes** with `freeze(store, requirement, candidates, incumbent, evaluator={identity, version, sha256,
   path?, dependencies?}, cases=[{case_id, group, split: evaluation|retention, refs, hidden_refs?}], operating_conditions,
   retention={holder, case_ids}, output_type: code|media|research|scalar|label, author, evidence_class: natural|controlled_fixture,
   retention_mode: independent|same_source_mechanism, unit, direction, label_rule, min_groups, independent_checkers,
   exposed_inputs=())`. The result is a comparison id, which is the sha256 of the frozen spec artifact.
   - **Evaluator dependency pins.** `dependencies=[{path, role: code|case|config|data, sha256}]` pins every imported module,
     case file and config file the entrypoint relies on. Dependencies need a verified entrypoint `path`. Freeze resolves the
     paths, checks each file's bytes and stores a content-only `manifest_sha256` = sha256 of canonical JSON
     `{"entrypoint": sha256, "dependencies": sorted [[role, sha256], ...]}`. A caller-supplied `manifest_sha256` must equal it,
     and is refused when no dependencies are given. Entrypoint and dependency bytes are re-hashed at `ingest` (refusal),
     `evaluate` (INCONCLUSIVE) and `activate` (refusal), which catches changed, missing or moved files. Only bytes are hashed;
     contents are never parsed, stored or returned. Undeclared imports cannot be detected: the declared manifest is the
     contract.
   - **Components, not group names.** Group labels are descriptive only. Group scores and `min_groups` count the frozen
     transitive components (shared refs, shared group label or shared non-P0 lineage ancestry), so renamed related copies or
     parameter variants count once. Freeze refuses a `min_groups` larger than the number of evaluation components.
     `evaluate` reports `component_groups`.
   - `independent` (the default) applies the strict transitive split. `lineage.split_conflicts` places cases that share any ref
     or non-P0 lineage ancestor in one component, and a component that spans evaluation and retention is refused.
   - `same_source_mechanism` is for deliberate same-source mechanism retention, such as interactions on one clip. It is
     labelled `independent_dataset_holdout: false` and keeps the conflicting components on record. It can never feed a
     production activation.
   - A candidate whose `source_refs` (or their lineage) touch any case lineage (refs or `hidden_refs`) is refused as leakage
     in both modes.
   - **Exposed task inputs** (`exposed_inputs=[<Store artifact ref>, ...]`) are allowed only with
     `evidence_class="controlled_fixture"` and `retention_mode="same_source_mechanism"`. They cover the public clip or recipe
     that both the candidates and the cases legitimately know.
     - Each pin must be an intact Store artifact listed in some case's `refs`. It is re-verified at ingest, evaluate and
       activate.
     - A pin can never be in any case's `hidden_refs` (oracle or expected-answer lineage, including its ancestors).
     - Only those exact refs are exempt from candidate-source leakage. They stay in case lineage, so the cases remain one
       honest component and `independent_dataset_holdout` is false.
     - Undeclared shared refs and hidden-oracle overlap still refuse, and so does natural reuse. Omitting ancestry is never
       the answer.
3. **Evidence.** The independent evaluator writes check artifacts with `make_check(...)`, then the coordinator calls
   `ingest(store, cid, report)`. The report binds `comparison`, `frozen_ref`, `candidate`, `case_id`, `attempt` (contiguous
   from 1), the exact `evaluator` triple, `status` (COMPLETED|UNKNOWN|UNFINISHED|FAILED_INFRA), `output_ref`, `check_refs` and
   `effort`. `ingest` refuses a report in any of these cases:
   - it is stale or foreign;
   - its candidate or case was not frozen;
   - the evaluator was swapped, or its code was tampered with or moved;
   - an attempt is missing, or an attempt was resubmitted with different content;
   - its `output_ref` is not one of the candidate's frozen `output_refs`;
   - a check is bound to another candidate, case, output or evaluator;
   - artifacts are blended (check `output_type` differs from the frozen one) or units are incompatible.
   - For **natural** evidence, every qualifying check must also cite at least one intact **structured** external receipt (a
     JSON object Store artifact). A checker name plus `PASS` certifies nothing, and no hash is ever found by scanning text.
     | receipt key | rule |
     |---|---|
     | `candidate`, `case_id` | required; must equal the check's (they can never be relabelled) |
     | `evaluator_sha256` | required; must equal the frozen evaluator sha256 |
     | `output_sha256` | the exact `output_ref` artifact digest (preferred) |
     | `stage_zip_sha256` | must equal the output artifact's explicit top-level `stage_zip_sha256` field |
     | `evaluator_manifest_sha256` | required when dependencies are pinned; must equal the frozen `manifest_sha256` |
     | `comparison`, `verdict` | optional; must match the check's when present |

     At least one of `output_sha256` and `stage_zip_sha256` is required, and every one named must match. Other keys, such as
     `run_receipt_sha256`, are allowed and ignored. Shared source, requirement or tool digests identify no output and do not
     qualify. A receipt naming another candidate, case, output or comparison is refused, even inside a fresh check wrapper.

   Failed, unknown and unfinished attempts are retained, and their effort is counted.
4. **Decide.** `evaluate` is a pure read; `decide` persists the result.
   - Only checks from frozen checkers that are not the candidate's author count. Repeated checks that share an
     `independence_key` count once, and disagreeing keys make the case CONTESTED (unknown).
   - Code/media need `whole_result` or `integrated_recheck` (with an intact `integrated_ref`). Research needs
     `source_reconciliation` with intact source refs. Scalar needs the frozen unit and direction. Labels need a calibrated
     eligible rule.
   - Any unknown assigned outcome, a tie, too few independent groups (`min_groups`), or a retention regression against the
     incumbent gives `INCONCLUSIVE`, and nothing is activated.
   - `SELECTED` or `KEEP_INCUMBENT` writes the winner as ACCEPTED and the losers as REJECTED in lineage. All records stay.
5. **Activate / revert.**
   - `activate(store, cid, fixture=True)` works only in a store that `Checkpoints(store).mark_fixture(label)` has labelled. That
     can never be `C:/hive-work/demo/c5d` or a store with a real checkpoint. It uses `Checkpoints.promote_fixture` plus the
     typed compatibility check.
   - Outside fixtures, `activate` only saves the checkpoint and records the unchanged `review_gate` verdict
     (`promoted: false`). Switching the governing checkpoint stays owner-only.
   - `revert(store, target, expected_current)` calls `Checkpoints.rollback_compatible`. It refuses a stale request, a different
     requirement/kind/fixture label, or a target that is not the active policy's predecessor. Both the active policy and the
     incumbent survive a restart.

## Coordinator usage (natural procedure scenario, generic)
```python
from hive.storage import Store
from hive import selection_pipeline as SP
s = Store(STORE)                                   # admitted store; never the canonical store for fixtures
req = {"id": "<requirement id>", "revision": "<rev>"}
http = SP.register_candidate(s, kind="procedure", requirement=req, candidate_ref=s.put_artifact(METHOD_HTTP),
        output_refs=[s.put_artifact(o) for o in HTTP_OUTPUTS], method_lineage=[...], source_refs=[...],
        applicability={"preconditions": ["server answers Range with 206"]}, predictions=[{"claim": "..."}], author="<worker id>")
blob = SP.register_candidate(..., applicability={"preconditions": ["size <= bound", "memory available"]}, ...)
cid = SP.freeze(s, requirement=req, candidates=[http, blob], incumbent=None, evaluator=EVAL, cases=CASES,
        operating_conditions=OPS, retention={"holder": EVAL["identity"], "case_ids": RET}, output_type="media",
        author="<coordinator id>", retention_mode="same_source_mechanism")   # if eval+retention share the clip
# EVAL may carry pinned dependencies: {"identity", "version", "sha256", "path": ENTRY,
#   "dependencies": [{"path": P, "role": "code"|"case"|"config"|"data", "sha256": H}, ...]}
manifest = SP.frozen(s, cid)[0]["evaluator"].get("manifest_sha256")      # give this to the evaluator runner
receipt = {"candidate": http, "case_id": "e1", "evaluator_sha256": EVAL["sha256"],
           "output_sha256": OUT[len("artifacts/"):-len(".json")], "verdict": "PASS",
           "evaluator_manifest_sha256": manifest, "run_receipt_sha256": RUN}  # written by the independent evaluator
ck = SP.make_check(s, comparison=cid, candidate=http, case_id="e1", output_ref=OUT, evaluator_sha256=EVAL["sha256"],
        checker=EVAL["identity"], independence_key="<checker method>", scope="whole_result", output_type="media",
        verdict="PASS", receipt_refs=[s.put_artifact(receipt)])
SP.ingest(s, cid, {"comparison": cid, "frozen_ref": SP.frozen(s, cid)[1], "candidate": http, "case_id": "e1", "attempt": 1,
        "evaluator": {k: EVAL[k] for k in ("identity", "version", "sha256")}, "status": "COMPLETED", "output_ref": OUT,
        "check_refs": [ck], "effort": {"calls": 1, "wall_s": 12.3}})
print(SP.decide(s, cid))

# Controlled fixture on one exposed public clip (mechanism comparison; never natural or dataset-holdout evidence)
clip = s.put_artifact({"public_clip_sha256": CLIP_SHA})                    # immutable pin
cases = [{"case_id": "e1", "group": "clip", "split": "evaluation", "refs": [clip], "hidden_refs": [ORACLE_REF]}, ...]
cid_fx = SP.freeze(s, ..., cases=cases, evidence_class="controlled_fixture",
        retention_mode="same_source_mechanism", exposed_inputs=[clip])     # candidates may list clip in source_refs
```
Read-only CLI: `hive --store S selection status [--comparison CID]`, `selection outcomes --task T ...` and
`selection readiness`. The last two delegate to `outcome_learning.collect` and `readiness_snapshot`, and report
`available: false` if that module is absent.

## Route incumbent
`incumbent_route_decision(executor, task, requested_route, policy)` times the real `Executor._decision`
(`_route_checks` + `governor.decide`) inside the caller's execution context. It is instrumentation only.
`model_choice` is source-model proposer ranking and is not used as the general incumbent.

## Limitations
- `same_source_mechanism` covers retention of the mechanism only. It is never dataset holdout or route-fit evidence.
- The receipt binding checks structured fields (candidate, case, evaluator, exact output or stage identity, and the manifest
  when pinned). It cannot prove who wrote the receipt; evaluator independence comes from the coordinator's role assignment.
- Dependency pins cover only the declared files. Imports or files the manifest leaves out are not detected.
- Exposed task inputs are controlled-fixture mechanism evidence only. They never support activation outside a labelled
  fixture store.
- There is no route ranker fit. Production promotion is never done by this adapter.
