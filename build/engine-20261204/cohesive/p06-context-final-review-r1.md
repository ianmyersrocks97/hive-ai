# Prompt06 resident-context independent review r1

Native reviewer /root/p06_context_final_review, actual Codex gpt-6.1-sol; read-only, token/cache usage unknown. First command proved C:/hive-work/cmp, build/prototype, HEAD 561aa33f0887cd6b1d135939e04327a4ba83fd87. Both hooks in p06-context-final-review-routing.json preceded dispatch; advice was default/heuristic, not qualification.

Verdict: CHANGES_REQUIRED on source 91d8ec62b24a088b57fa653273841bcff639ff6a48dac07717ab4ffb90ff4286.

1. P1: Recreating m2_model.ticket(lease) resets its in-memory used flag while canonical lease remains RESERVED. The new ticket test itself dispatched twice. Atomically claim canonical dispatch immediately before transport and reject a previously claimed lease. Retain uncertain occupancy.
2. P2: Resident capture and setup can exhaust composition's absolute deadline, but the HTTP request still receives its original timeout. Pass the absolute deadline through capture/setup and re-evaluate remaining time at transport; refuse and settle zero if no request was sent.

Scoped inspection otherwise supports nonfixture authorization, complete messages/schema capacity, model/config/identity/invocation binding, canonical ticket comparison and revocation, legacy caps, conservative occupancy and honest logical/physical proof scope. No runtime identity or retry evidence was examined. Coordinator fixes and recheck required before the actual retry.
