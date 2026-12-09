# P08 controls independent review

PASS_SCOPED_CONTROLS_STATIC. The P08 helper retains the P07 owner fencing and honest incomplete-controller receipts, uses only the two live P08 holds, and removes graph submission. This report does not qualify integrated source or authorize a control/native run.

Target: C:/hive-work/cmp, build/prototype, HEAD 561aa33f0887cd6b1d135939e04327a4ba83fd87. Canonical metadata was inspected with read-only SQLite. Immediately before these report writes, coordinator dk-62d21e5abd16 PID 38048 token 134409963067554557 and the P08 apps owner were RESERVED and positively live through _start_token. All three old P07 holds were RELEASED. Candidate-ready proof is absent, so actual controls remain gated.

The six inherited helper tests passed in 0.89s through p08-check.py controls-review --mib 32. Wrapper exit 0; same_source=true across 118 src/hive Python files during this window. Test receipt: p08-controls-review-0bbb4a04.json; temporary admission dk-a549735d7d65 was RELEASED. Exact helper/test/wrapper/retained-control/JUnit hashes are in the JSON report. This narrow source stability window does not substitute for later integrated-source qualification.

Static checks confirmed ROOT, P08 evidence names, candidate/hash/branch guards, full 31-key baseline configuration comparison, loaded inventory check, current live admissions, 512MiB floor, pending-work refusal, same-owner transactional flag changes, unknown-owner refusal, registered-only cooperative restart, fast-terminal refusal and incomplete receipts. These live paths were read, not executed.

One nonblocking finding: pause_after_claim still records a human-readable reason saying Prompt07; its actual intent and evidence prefixes are P08.

Retained scope limits: queue guards inspect the next SW/W runnable heads and all current pending hooks, not an atomic exclusion of every queued/concurrently submitted task. Inherited supervisor graph/side-task paths remain; keep any separately authorized run within the ordinary known already-runnable workorder scope. P06 restart retains its global SV.control transitions and is not exercised by these six fixtures; no concurrent owner-replacement race guarantee is claimed. No graph bootstrap, real restart, claim timing, actual native effects or full-source integration was tested.

Requested worker model: Sol, explicitly requested by coordinator; provider-qualified ID and actual model/provider execution are not independently exposed here. Token/cache/subscription usage is unknown. Coordinator supplied both Ruflo hooks: tester keyword 0.95 and Opus heuristic 0.52/high uncertainty; explicit Sol used as advisory fallback. Advice is not qualification.

Only the two assigned review reports were authored. The admitted wrapper produced its normal test receipts, scratch and reservation metadata. No source edits, canonical control commands, model/app execution, subagents, other source tests, private evaluator or reserved-TV reads occurred.
