# Fresh Prompt05 Sol diagnosis

Actual native agent /root/p05_sol_diagnosis, provider codex/model gpt-6.1-sol, effort requested high; usage unknown. First command verified C:/hive-work/cmp, build/prototype, HEAD561aa33f0887cd6b1d135939e04327a4ba83fd87. Read-only, no tests/writes/model calls/controls/private evaluator reads. Both route hooks in p05-sol-route.json are advisory weak/default and heuristic, not qualification.

Accepted implementation contract is P05_SHARED_CONTRACT.md. Key observed seams:

- TaskPacket v1 lacks revision/cursor/instruction identity, whitespace-flattens text, can silently drop protected policy and claims dedup it does not perform. New portable path must not inherit arbitrary6000 cap.
- P04 dispatch carries only last3 amendments/four evidence entries; basis revision+attachment count misses equal-count replacement and current instruction/source changes.
- evidence-only events do not update job.event_cursor; compaction must bind actual event head, paginate over1000 events, preserve compatible suffix growth exactly once and keep amendments outside summary.
- Pinned source _prepare intentionally archives commit, not dirty tree. Separate explicit current evidence roots from pinned edit/check baseline.
- Bridge current identity currently checks only requirement/operation/invocation; returned request hashes do not prove live current context. Persist complete stale callback payload, not just reasons/digest.
- T3 brief omits packet text; make exact recorded packet ref/digest mandatory. Immutable contract harness equality prevents a two-route task without revision-bound authorized route selection.
- No project-reference removal surface exists; add metadata-only view with no source/artifact deletion or competing task authority.
- harness_proxy.usage_summary turns absent cache-read into0; normalize field coverage separately. Preserve current inclusive OpenAI input/cache and output/reasoning semantics, gateway authority, unknown T3 usage, conservative reservations.

Ownership agreed: one Opus canonical integration owner, Sonnet pure context_sources module/test, Sonnet existing usage ledger/proxy/tests; coordinator reports/admission/runtime. The meaningful scenario is one unfinished accepted-ZIP inspector source task with a real useful partial/check-incomplete first worker then corrected/current second route; predeclare output files. Preserve original operations/effects as lineage, let a new proposal have its normal new operation/invocation. New-session portability is distinct from native session/cache transfer. A05 conditional unnecessary for chosen T3 host-callback profile; other ACP requirements remain unexercised.
