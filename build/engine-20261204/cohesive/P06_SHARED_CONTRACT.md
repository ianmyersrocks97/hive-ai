# Prompt06 shared integration contract

Requirement hive-cohesive-20261204-r1. Authoritative common directive and exact Prompt06 in source-plans.json; master R3.1/R3.4, R4.1/R4.2, R5.1, C22/F44. Target C:/hive-work/cmp, build/prototype, HEAD 561aa33f0887cd6b1d135939e04327a4ba83fd87. Accepted dirty P05 source aggregate a9b6fdbb7a421aff8f31d24a544487be0786bc33bdf7275d789364b8c1cf44cb is the base; never reset. Preserve all twelve objectives and 48/15 dispositions.

## Ownership before edits

- Claude Opus integrator exclusively owns src/hive/compositions.py, memory_store.py, task_context.py, narrowly necessary work_orders.py/task_cli.py/cli.py, tests/test_p06_research_integration.py, tests/test_p06_memory.py, necessary existing composition/memory/context tests, and docs/RESEARCH_ACTION_RUNBOOK.md. One owner for shared schema, Store writes, dispatch/capture and public retrieval. Do not edit reader-owned files below.
- Claude Sonnet exclusively owns src/hive/research_tools.py and new tests/test_research_evidence.py. Pure source reading, envelope normalization and support grouping/validation only. No Store writes, task/control changes, or integration edits.
- Coordinator owns cohesive scripts/reports, source-plan/protocol interpretation, canonical scenario/controls and the four campaign reports. Independent checkers are read-only after candidate stabilizes. No nested delegates.

## Reader interface agreed for integration

After Sonnet completion/release, coordinator owns the narrow reader P2 locator-bound repair and its regression. Opus retains all assigned integration files. Original author report and review stay immutable evidence; final hashes/checks supersede their candidate hashes.

Keep read_source(source, input_root, question, timeout=15) and every existing return field compatible. Add schema-versioned fetched-evidence identity: canonical source origin, resolved local path or final URL, raw content hash/bytes, rendered-text hash and retrieval time; explicit passage ids/digests and rendered-text locator semantics. Retrieved text remains data, never executable authority. Preserve failed fetches in the calling task; never label snippets/model recollection as fetched support.

The Sonnet worker provides these pure helpers in research_tools.py:

- normalize_evidence(record) -> normalized dict, accepting legacy genuine read_source records; reject invalid/missing fetched provenance, source hashes, dates or passages rather than invent evidence. Preserve original fields and mark legacy locator limitations.
- validate_support(evidence_by_ref, supports) -> list of canonical support mappings. evidence_by_ref maps immutable Store ref to a fetched record. Each requested support is {evidence_ref, passage_id}; resolve a real passage and retain its exact digest, origin, source hash and locator. Missing/forged refs or ids refuse. This validates support membership, not semantic truth of arbitrary prose.
- support_groups(evidence_by_ref) -> list of groups {group_id, evidence_refs, origins, content_sha256}. Union same canonical origin OR identical raw/rendered content; aliases/mirrors cannot increase the group count. Distinct groups are not automatically proven independent sources. Keep the API deterministic; no index or database.

Integrator may add justified fields to claims/procedures without changing these helper signatures. Communicate necessary contract changes to coordinator before changing an interface.

## Memory/action invariants

Use existing Store artifacts, transactions/events, MemoryStore indexes and canonical workorder/source jobs. No new database/table/queue/daemon/research engine. Working hypotheses, observed episodes, supported claims and checked procedures remain distinct. Claim versions contain assertion, exact support mappings, applicability/dependency identity, evidence-qualified confidence/rationale, disagreements/open questions and supersession lineage. Unsupported interpretations remain working/unverified; a caller's boolean or valid citation alone cannot certify arbitrary text. Exact source extracts may be retained as source-supported claims; model interpretation needs explicit qualification and independent outcome review. Do not infer semantic truth from membership validation.

Corrections create immutable successor versions and current lookup without destroying history. Repeated/mirrored fetched content is one support group. Use transaction-safe compare-and-set/idempotent writes; no nested transaction helper in existing terminal transaction. Re-read current records under the authority fence. Compact retrieval returns current claims/procedures plus expandable exact refs and uncertainty, after Store/process restart.

Research-dependent selection/action must revalidate relevant source and tool/schema/applicability identity at its actual dispatch boundary. Same source/question is not sufficient freshness. Missing, changed or unqualified evidence must refresh or block the affected action; stale replay must not silently fall through. Failed reads/old decisions/usage remain evidence. Current context revisions and task fences stay authoritative. A correction does not replay accepted effects. Immutable work-order inputs are never edited in place; use separately bound related input/current context where authorized.

Extend existing successful work-order procedures, preserving old Blender/Coach/Gala incumbents. New versions need stable identity/version/parent, preconditions, typed input parameters, tool/dependency/schema identities, source episode/claim refs, independently accepted check refs, failure conditions and fallback. Canonical VERIFIED plus real accepted observer output grounds capture; model agreement cannot substitute. Record exact replay, parameterized reuse and model-directed adaptation separately. Keep automatic comparison exclusions for research unless separately justified. No model-weight learning or generic accuracy/efficiency claim.

Ordinary research objective chooses a supported scoped next action under existing authorization, carries claims and acceptance into ordinary work-order/source execution, and receives an independent check. Research evidence and implementation/observer evidence must remain separately attributable. Coordinator will bind a fresh task and changed related input for correction and reuse; old research job wo-0deb5bee1f306fa0 is currently VERIFIED (older checkpoint's BLOCKED wording is stale), so it must not be replayed as unfinished.

## Resource, verification and preservation

Live coordinator hold dk-fed42464c8e7 (p06-coordinator-admission.json) covers small source/test/docs/report/config writes, canonical metadata, and brain notes/service cache. Each child's FIRST command must explicitly run in C:/hive-work/cmp and prove git root/branch/HEAD. T3 parent D metadata needs no rebind/worktree/provider change. Use stdin scripts; no undeclared scratch/helper destinations. Disable bytecode. Tests ONLY via python -X utf8 -B build/engine-20261204/cohesive/p06-check.py LABEL --mib N -- TESTS; wrapper reserves unique D:/hive-work/p06-checks scratch before execution. Native runtime/scenario outputs need separate P01 admission with unchanged 512 MiB floor. No real inference, canonical job run or controls from implementation workers.

Preserve P02/P03/P04/P05 artifacts/effects, original/P02 A/B, historical 3 DELIVERED/9 FAILED cohort, Android AWAITING_CHECK and full loaded-model configuration. Held source evaluator and reserved TV inputs stay unopened. No publication/push/live MOM change/model swap/broad cleanup/unrelated interruption. Local staging/$0 extra spend. T3 owns its native sessions; no authenticated HIVE-callable delegate endpoint or second owner. Record actual provider/model; unknown token/cache/subscription usage stays unknown.
