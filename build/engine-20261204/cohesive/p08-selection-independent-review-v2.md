# P08 selection independent review v2

BLOCKED_SCOPED_SELECTION_STATIC for selection_pipeline.py d869baa20e25786ae7392914fe640503ecd42577e160782a34a83adfafa0aa31. S1, S2 and S4 are resolved in scoped static review; S3 remains blocked by the null identity gap. No freeze/runtime authorization.

- S1 ? RESOLVED_SCOPED_STATIC: exposed_inputs must be intact Store artifact refs in declared case refs and can be used only for controlled_fixture + same_source_mechanism. They stay in transitive case lineage and independent_dataset_holdout remains false. Only exact exposed refs are subtracted from candidate-source overlap. hidden_refs and their non-P0 ancestry cannot be exposed; hidden and undeclared source overlap still refuses. Exposed pin bytes reverify at ingest/evaluate/activate. Honest planned clip/recipe/source-group descriptor refs can be shared by candidates/cases under this controlled scope without claiming independent data.

- S2 ? RESOLVED_SCOPED_STATIC: freeze bounds min_groups by evaluation component count. evaluate scores and winner threshold use frozen component, not descriptive group label; component_groups retains declared labels. Related/renamed variants no longer count as extra independent groups.

- S3 ? PARTIALLY_RESOLVED_BLOCKING: Arbitrary metadata hash scanning is removed. Natural receipt fields now bind evaluator, candidate, case, optional comparison/verdict, manifest when declared, and exact artifact or top-level stage identity. However absent-stage/null receipt is still accepted; see S3-null below.

- S4 ? RESOLVED_SCOPED_STATIC: Declared dependencies require verified main path and path/role/lowercase64hex pins. Freeze resolves paths, hashes all declared files, rejects duplicates/mismatched supplied manifest, and computes content-only dependency manifest. _pin_problems rehashes entrypoint/dependencies and exposed artifacts at ingest/evaluate/activate; changed or moved bytes cause refusal/inconclusive. Actual dependency closure completeness remains caller/evaluator responsibility, as documented.

## Residual S3-null

ids always contains exact output_sha256, but contains stage_zip_sha256 only if the output has a valid top-level stage hash. named is based only on receipt key presence. If output metadata has no valid stage hash and a natural receipt provides stage_zip_sha256:null (without output_sha256), named is nonempty and rec[k] != ids.get(k) evaluates None != None, which is false. With correct evaluator/candidate/case fields, the function returns None: no output digest is bound. register_candidate permits such output artifacts.

Natural qualifying evidence may satisfy the repaired receipt gate while naming no evaluated output identity, so S3 is not fully closed. This is not waived for the intended controlled fixture lane.

Required: Reject every named output-identity key absent from ids; require each supplied identity to be a lowercase64hex string before exact equality. Preserve fail-closed behavior for null/empty/malformed stage fields, whether or not an exact artifact field also appears.

Regression needed (not run): Output without stage hash plus receipt stage_zip_sha256:null is refused. Also cover missing/null/invalid output stage field and empty/nonhex receipt identity; exact output artifact digest still passes.

Source lines 270?282; generic output artifacts without stage hashes are accepted by candidate registration. Current S3 fixtures have valid stage hashes and miss this case. The coordinator has assigned the residual repair to the sole integrator.

Retained p08-selection-repair-42bb83c3 receipt verifies 80 passed/1 skipped, exit0, same_source=true and exact reviewed selection hash. No tests were repeated. Exact source/test/docs/receipt hashes are in JSON. Runbook is docs-only and was updated after tests.

Declared evaluator closure remains caller responsibility: pin the actual code/cases/config/exporter and mapping dependencies. No private contents were read. Same-source exposed artifact refs must preserve actual clip/recipe/group ancestry; this remains one controlled mechanism component and cannot feed production promotion. Writer authentication remains external evaluator-role authority.

Read-only canonical SQLite and _start_token verified coordinator dk-62d21e5abd16, PID38048, token134409963067554557 immediately before these report writes. Requested Sol independent reviewer; actual provider/model and token/cache/subscription usage unknown. Supplied advisory hooks: default0.3; Opus0.498/uncertainty0.742.

Only assigned v2 reports were authored. No source changes, new tests, delegates, canonical/control/native/model activity, private evaluator/held-TV reads or integrated-source approval.
