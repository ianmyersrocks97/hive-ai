# Independent Sol static review, round 1

Actual native Codex gpt-6.1-sol, /root/p06_final_static_review. First command proved C:/hive-work/cmp, build/prototype, HEAD561aa33f0887cd6b1d135939e04327a4ba83fd87. Read-only; no runtime, protected input, source or Store writes. Tokens/cache unknown. Before delegation Ruflo hooks_route gave keyword memory-specialist .88 (hash embedder), hooks_model_route heuristic Sonnet .583; advisory only, not qualification. User-authorized independent Sol selected.

Reviewed ff04a99beb8867b9356d034d60bdf4b13f26e201ae9c68b1a765ccd7e01e0cbd. Verdict: three blocking findings.

1. P1 memory_store._semantic_ref checked schema/status but not value/kind binding. Arbitrary value could borrow a supported claim ref; claim could certify skill. Existing test accepted unrelated value=1.
2. P1 compositions._commit_decision and dispatch_research checked source bytes but missed claim supersession and tool/procedure changes after selection.
3. P2 applicability ignored: relative source names could transfer/refresh claims across unrelated families/roots.

Coordinator took released ownership and fixed all three. Verified memory must match the registered version, kind, origin and exact assertion/record. Claims require matching family and knowledge scope; default scope is the input root, explicit composition.knowledge_scope authorizes related roots. New claim/procedure ids include scope. Source, claim head, tool/reader/schema and procedure applicability are checked at selection and again under the actual dispatch transaction. Changed research packets have distinct cached-decision identities; retries use the existing order deadline, not a new fixed retry ceiling. Focused regression and fresh independent recheck pending.

Separate existing regression false positive: tests/test_dispatch_gate.py scanned every .promote call, catching accepted P04 side-task promotion in unchanged task_control.py. Narrowed exemption to the exact AST-identified ST.promote module import/call; other checkpoint promotions/switches/writes remain guarded. Before source fixes, final-focused-9e68d64c ran 112 passed on stable ff04a99b source.
