# Prompt06 fresh Sol diagnosis

Native Codex gpt-6.1-sol /root/p06_sol_diagnosis, completed read-only. First command proved C:/hive-work/cmp, build/prototype, HEAD561aa33f0887cd6b1d135939e04327a4ba83fd87. No writes/tests/runtime controls/inference/protected inputs. Usage/cache unknown. Ruflo advice in p06-sol-routing.json is weak keyword/heuristic evidence, not qualification.

- research_tools.py:62-125 fetches authorized sources with hashes, times and excerpts; missing explicit claim-to-passage support, confidence/disagreements/open questions. text_line is rendered/stripped text, not original source line numbers.
- memory_store.py:20-86 already has four provenance kinds and immutable artifacts, but verified is caller-supplied and origin dedup merely documented. Correction history/current lookup needs grounded semantics.
- compositions.py:301-404 already connects research to action. Reused (source, question) at line372 is not freshness; require_research checks only nonempty evidence. Stale dependent replay falls back at348. These are action-boundary gaps.
- compositions.py:445-472 retains checked episodes/procedures, but procedure needs version, preconditions, typed input, dependency/check/fallback contracts. executable_skills.py:122-157,338-365 is a useful source-work precedent, not authority to relabel work-order episodes as source skills.
- task_context.py current context/merge/restart can supply the bridge; no new task table/queue/database. Preserve composition_maintenance research exclusion and all incumbents.

Recommended ownership adopted in P06_SHARED_CONTRACT.md: one Opus integrator for shared memory/composition/context/work bridges and narrow Sonnet pure reader worker. Coordinator owns real scenario/control/admission, independent check after source stabilizes.

Acceptance: new ordinary Gala dependency audit and faithful preview; actual source/capability evidence, compact current claims; independent audit and ZIP check; versioned checked procedure; changed related input after process reopen; correction via newly bound input/current context, never silent immutable-input change. Record failed reads/calls/corrections and all actual usage. Risk checks: stale resume and selection/effect race, false independent mirrors, arbitrary verified boolean, model-verdict promotion, legacy format preservation, compact uncertainty retention, idempotent correction without effect replay.

Coordinator correction after diagnosis: live Store shows historical Gala research wo-0deb5bee1f306fa0 is VERIFIED. Older report's BLOCKED wording is stale. P06 must bind new tasks; no replay of this accepted job. p06-resume.json records current canonical preservation.
