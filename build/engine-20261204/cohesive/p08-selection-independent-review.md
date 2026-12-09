# P08 selection independent review

BLOCKED_SCOPED_SELECTION_STATIC. Four concrete gaps prevent this review from unblocking comparison freeze. Source matches the integrator hashes; no private evaluator files or answers were read.

## S1: Honest exposed task-input lineage cannot freeze the planned same-clip mechanism comparison

src/hive/selection_pipeline.py lines 130, 131, 132, 134, 136, 139, 140. same_source_mechanism only skips the cross-split conflict refusal. Candidate source_refs and their ancestors are still intersected against every case component ref in both modes. There is no API distinction for exposed task input versus hidden oracle/answer lineage. A candidate declaring sourceclip/recipe/group X and any evaluator interaction case declaring X necessarily raises source-split leakage, even for evidence_class controlled_fixture.

The coordinator cannot honestly freeze the assigned comparison on one exposed clip using this API. Dropping known clip/recipe/group ancestry would evade the gate and is unacceptable.

Required: Add an explicit controlled_fixture exposed-task-input scope/partition with immutable pins, keep one source component and independent_dataset_holdout=false, preserve strict natural/hidden-answer candidate leakage checks, or keep this viewer mechanism comparison separate and freeze direct methods only on private independent inputs.

Regression needed (not run): Same public clip declared by both candidates and interaction cases is permitted only under explicit controlled fixture exposed-input scope; omitted/overlapping hidden oracle ancestry and natural reuse still refuse.

## S2: Related evaluation variants can count as multiple independent groups

src/hive/selection_pipeline.py lines 131, 152, 324, 328, 342, 345. freeze computes transitive component and stores it per case, but evaluate.group_scores aggregates by c[group] and winner min_groups counts those strings. Two evaluation cases with group g1 and g2 but a shared ref/ancestor have one component, no cross-split conflict, and are still two wins for min_groups=2.

Renaming related copies/parameter variants can satisfy an independent-group threshold without additional source independence. This violates the shared transitive grouping contract even though evaluation-retention split leakage is correctly rejected in strict mode.

Required: Count independent evaluation evidence by the computed component, or fail closed when one component has conflicting declared group IDs; retain original group labels as descriptive data.

Regression needed (not run): Evaluation siblings sharing an input ref or ancestor cannot meet min_groups=2; genuinely disconnected components can.

## S3: A common input or requirement hash can substitute for the evaluated output identity

src/hive/selection_pipeline.py lines 192, 199, 204, 205, 242, 246. _receipt_problem builds acceptable bindings from every 64-hex substring anywhere in the evaluated output artifact, then accepts any such substring in receipt JSON. For output metadata {source_clip_sha256:S, output_zip_sha256:A}, a receipt containing frozen evaluator E and shared source S but a foreign output B passes the binding check. Candidate output_ref membership and check wrapper fields do not fix this: the reused receipt itself need not identify output A.

Distinct candidates or case outputs sharing a clip, requirement, tool or configuration digest can reuse foreign evidence and qualify a natural PASS/FAIL check for an output never checked.

Required: Bind structured receipt fields to the exact frozen output artifact digest or an explicit frozen candidate output-manifest/ZIP identity, with unambiguous candidate/case scope where applicable. Do not derive eligible output identities by scanning arbitrary metadata hashes. Preserve external writer-role assignment as an explicit separate trust boundary.

Regression needed (not run): Receipt containing only shared source/requirement hash plus evaluator hash is refused; exact registered output/stage identity passes; receipt for another candidate/output/case cannot be relabelled through a new check wrapper.

## S4: Evaluator dependency pins are neither verified nor rechecked

src/hive/selection_pipeline.py lines 113, 114, 115, 116, 226, 227, 302, 303, 304, 305. The evaluator descriptor requires identity/version/sha256 and optionally verifies only evaluator.path. No dependency manifest/pin validation is implemented at freeze, ingest or evaluate. Even if an evaluator descriptor carries dependency pins, they are only copied into the frozen artifact and never enforced. Changing an imported checker module, case/config file or other dependency leaves the main path hash unchanged and is not detected.

The planned evaluator with 11 frozen code/case/config dependencies cannot obtain immutable evaluator identity from this API alone. One unchanged entrypoint can run materially changed evaluation logic/assignments. Optional path plus a caller-supplied aggregate sha also has no local verification by itself.

Required: Freeze and verify the declared dependency manifest at freeze/ingest/evaluate, including missing/moved/tampered dependencies, or explicitly bind evidence from a self-verifying runner whose immutable receipt attests the exact frozen manifest. Do not read private answers during repair/review.

Regression needed (not run): Mutating an imported dependency or declared case/config pin while preserving entrypoint bytes prevents ingest and yields inconclusive/refusal on evaluate; intact declared dependencies pass.

## Checks and limits

Candidate metadata is immutable, typed and non-executable, with requirement hash, output identities, separate method lineage, source refs, applicability/preconditions, predictions and compatible predecessor. Output artifacts must be registered before freeze; this is intentional, not a review defect.

Frozen comparison binds candidate IDs, requirement, incumbent, evaluator triple, declared cases/splits/components, operating conditions, retention contract and output type. Strict eval-retention transitive source leakage, candidate author/evaluator overlap, candidate output membership and cross-check tuple mismatches are refused.

Unchosen/missing/UNKNOWN/UNFINISHED/FAILED_INFRA outcomes remain unknown; evaluate requires complete assigned outcomes and does not invent alternative success. Contiguous attempts, exact duplicate contents, retained failures and aggregate reported calls/wall time with unknown-effort coverage are implemented. Omitted real executions still require coordinator capture; an API cannot infer attempts never submitted.

Wrong-majority fixture ignores author checks; correlated independence keys do not outvote contrary independent checks. Code/media require whole_result/integrated_recheck, research requires source reconciliation, scalar units must match, label rules require calibrated eligible metadata. Authenticated writer identity and true checker independence remain coordinator role-assignment responsibilities.

same_source_mechanism labels independent_dataset_holdout=false and blocks non-fixture activation. It does not currently solve exposed input partitioning (S1), and it is not dataset holdout or route-fit evidence.

incumbent_route_decision invokes and times actual executor._decision in the supplied context. It does not replace routing with model_choice, fit a route model or relax existing eligibility.

Production activate records existing review_gate verdict and promoted=false; no production promote call is added. Fixture promotion requires labelled isolated store, fixture-labelled typed selection policy and refuses canonical c5d. Compatible predecessor and stale-current revert checks are present; unchanged production review_gate source is outside this lane ownership.

CLI selection status uses SQLite mode=ro through open_readonly without Store initialization; outcomes/readiness delegate with absent-module fallback. SQLite may touch WAL shared-memory metadata, as worker limitation states.

Retained receipt p08-integrator-final-ee5c9782.json verifies 76 passed/1 skipped, exit 0, same_source=true and matching selection bytes. No passed tests were repeated. The four findings are static guard/data-flow defects; proposed regressions have not run. Exact hashes and P07 manifest comparison are in the JSON report.

Immediately before report writes, read-only canonical SQLite plus _start_token verified coordinator reservation dk-62d21e5abd16 RESERVED, PID 38048, token 134409963067554557.

Requested worker: explicit Sol independent-review fallback; actual provider/model and native token/cache/subscription usage are unknown. Supplied Ruflo hooks: default/no-match 0.3 and heuristic Sonnet 0.709. Advisory routing is not qualification.

Only these two assigned reports were authored. No source edits, canonical/native/control runs, delegates, new tests or private-case reads. This is not a full-source or runtime verdict.
