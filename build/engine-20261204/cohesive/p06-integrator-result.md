# P06 integrator result (shared research → action integration)

Worker: Claude Code in T3, actual model `claude-opus-5-5` (Opus 5.5); no nested agents. Token, cache and subscription usage is unknown. Both preceding Ruflo hooks were advisory (no-match-default .3, heuristic Sonnet .768); Opus was explicitly authorized. The first command, with explicit cwd `C:/hive-work/cmp`, proved: root `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`. HEAD is unchanged at the end, with no reset, rebind, worktree or provider change.

No canonical job, control, model inference or live web call was made. Tests ran only through `p06-check.py`. One deviation: a transient helper file was briefly written to my session scratchpad (outside the stdin rule). It was deleted immediately after one use, and no other helper or scratch file exists.

## Files (owned paths only)

| file | sha256 |
|---|---|
| src/hive/compositions.py | b17bd2d90a6a7fd09aad4822a378022800658184bf40741b103cdb2630e34d27 |
| src/hive/memory_store.py | f39ece444cee5b25fd0042b6c9159f52e5e8bf7059bf4a6271a8dec9acf7fecf |
| src/hive/task_cli.py | 4b99bacde8809c14830e0d58094fcaa7982b09de6394b9fb9329805eef5a2c07 |
| src/hive/work_orders.py (one line: dispatch binding) | 82b74f7f51500d40a01e9fea672734e216a9e5d63d3cc50709b640eba6585675 |
| tests/test_p06_memory.py (new) | bc237daac0dc68fbfd0ba7f42e6a7d5cc9ad162199aefc38eb618ce3ff46f598 |
| tests/test_p06_research_integration.py (new) | 919e10d53cde15fbb6487381b403ba7dc0cd2cbf1a0683cb2ec700ef73442208 |
| tests/test_compositions.py (2 expectations) | 33fc63df22a705454cc6935f552821730ea70788b2818fa83cdc18f90252da02 |
| docs/RESEARCH_ACTION_RUNBOOK.md (new) | 788f3e7996fd458cae6f826c51e6e4ea18af529550a70d2ef49ee5e4ae4f52bd |

The reader dependency used and tested is `src/hive/research_tools.py` `4a4647078ecf37db2a3099582e189d51a6bb5b6dd1bd2f17e8f3eb20c317b06a` (the coordinator's char-bound fix). I did not edit it or its test. task_context.py and cli.py were not changed: retrieval goes through the existing `hive task` surface.

The src/hive aggregate over 113 files is `ff04a99beb8867b9356d034d60bdf4b13f26e201ae9c68b1a765ccd7e01e0cbd`. Against p06-resume, the changed sources are exactly compositions, memory_store, research_tools (reader), task_cli and work_orders.

## What each Sol finding became

1. **Excerpt evidence had no claim versions.** Claims are now `memory/claims` heads plus immutable `hive-claim-v1` versions:
   - assertion and basis (extract or interpretation);
   - exact canonical supports from `validate_support`;
   - `support_groups` dedup (mirrors count once; independence `not_established`);
   - applicability, evidence-qualified confidence and rationale, disagreements and open questions;
   - `parent`/`supersedes` lineage.
2. **A caller's `verified` flag acted as semantic authority.** `store_verified(..., verified=True)` with provenance kind claim or skill now requires `provenance.version_ref` to a `source_supported` claim or a `checked` procedure. Status comes from the support itself: an extract found verbatim in a cited passage is `source_supported`; anything else is `working`.
3. **Repeated source/question reuse had no live revalidation.** A local source is re-hashed under the current job's input root. Same logical source plus same bytes counts as the same revision even when the root differs. HTTPS evidence is live only for evidence this job fetched under its current generation and requirement revision. Re-asking the same source and question is not freshness.
4. **Stale research replay fell through.** Changed sources are refreshed before the decision. A stale research-dependent replay is now refused (`research-dependent replay refused after refresh…`, recorded in `declined_reuse`); it no longer runs a default action. The basis is committed under the execution fence before any effect, re-hashed when that commit happens, and re-hashed again in the actual work-order tool packet (`research_basis`). A source that moves at that point refuses the effect.
5. **Procedures had no typed contract.** The VERIFIED terminal transaction (no nested transaction) writes `hive-procedure-v2` versions with:
   - procedure_id, version and parent;
   - preconditions and typed `input_parameters`;
   - `tool_identity`: registry pins, `site_tools.py` sha, reader sha, evidence/reply schema;
   - claim id → version-ref dependencies and evidence sources;
   - observer `check_refs`, with model checker refs kept separately;
   - failure conditions and fallback.

   A new version is written only when the contract changes. Each use is appended as an application with `reuse_kind`. The legacy family record keeps its old fields and gains five more. Old `skill/rec/*` incumbents and older records are untouched.

## Concrete API

The order is unchanged apart from one new optional field:

```json
"research_sources": ["gala.css", ".research/gala-mirror.css", ".research/site_tools.py", "https://www.w3.org/TR/CSS2/syndata.html"],
"composition": {"mode": "local",
  "required_sources": [{"source": "gala.css", "question": "Which font files does the CSS reference?"},
                       {"source": ".research/gala-mirror.css", "question": "Which font files does the CSS reference?"},
                       {"source": ".research/site_tools.py", "question": "Which references does the audit inspect and what does the preview package?"}]}
```

- Each required entry is an authorized source string or `{source, question<=600}`; the question defaults to the goal. It works in local and replay mode.
- Every required source is fetched (or live-revalidated) before each step's action.
- A failed required read blocks the work order and is kept in `failed_reads`. A failed optional HTTPS read leaves the dependent claim or procedure stale (also in `failed_reads`).
- Required and refresh reads are bounded only by the authorized source list. They are counted in `usage.source_reads` but are not charged to the `source_reads`/`tool_actions` recipe ceilings.
- Model-requested reads keep the old ceiling, which campaign authorization lifts (as it does for model calls) unless the order sets `limits.source_reads`.
- `require_research` semantics are unchanged.

When evidence is listed, the local proposer's action reply requires a `claims: [{claim_id|null, assertion, basis, supports:[{evidence_ref, passage_id}]}]` key in the schema. The list may be empty, and the system prompt asks for short verbatim extracts.

- A correction may only reuse a claim_id the task was shown. It is compare-and-set against the version shown (`StaleVersion` otherwise); an exact duplicate is a no-op.
- Forged or unknown supports are refused and kept in `refused_claims`.
- `validate_reply` still accepts legacy replies without `claims`.

Retrieval for a later worker works after restart through the public CLI:

```
python -m hive --store STORE task knowledge [--source gala.css] [--family F] [--text "vt323"]
python -m hive --store STORE task knowledge --ref artifacts/<sha>.json
```

Python: `hive.memory_store.retrieve(store, family=, source=, text=)`. Writers: `claim_version`, `refresh_claim`, `review_claim` and `procedure_version`; each takes `in_txn=` for use inside an existing transaction.

Job fields:

- `composition.decisions[*]`: `research_basis_ref`, `reuse_kind`, `claims_used`, `claims_written`;
- `composition.dispatch_basis`, `evidence_meta`, `refreshed_claims`, `refused_claims`, `failed_reads`, `declined_reuse`, `reuse_kind`;
- the tool packet's `research_basis`.

Reuse labels:

| Label | Meaning |
|---|---|
| `exact_replay` | Replay mode; same input manifest and source revisions |
| `parameterized_reuse` | Replay mode; different typed inputs, revalidated |
| `model_directed_adaptation` | A local model decision citing an applicable procedure |

The legacy `reuse` values are preserved.

## Scenario instructions (coordinator)

1. **v1:** submit an ordinary local work order on gala-v1 with `required_sources` as above (add the W3C URL to `research_sources`, and to `required_sources` only if a fetch failure should block). In the goal, ask for short exact extracts: font `url(...)` lines and the audit/preview tool scope.
2. After VERIFIED, read `task knowledge` and `composition.decisions[0].research_basis_ref`, and the attempt `packet_ref` packet's `research_basis`.
3. **v2:** submit a new work order on gala-v2 with the same fields.
   - Expect `refreshed_claims`: the vt323.ttf extract becomes `unsupported_at_revision`, so its procedure is stale.
   - The model's correction, with the claim_id from the shown view, writes version 3; then the procedure becomes applicable again (`model_directed_adaptation`), or reuse is declined.
   - The procedure gets version 2 (parent v1), and the v2 packet carries the new claim version and source revisions.
   - Old job and claim versions remain unchanged.
4. A replay-mode order on related unchanged inputs labels `exact_replay` or `parameterized_reuse`. A replay against a stale basis is refused after refresh.
5. Do not resubmit `wo-0deb5bee1f306fa0`. Its legacy family record (if it is in the same family) is only re-validated or declined, never replayed.

## Checks (all through the wrapper; D: scratch holds released)

- `p06-integ1-20d9c320.json`: compositions, citations and reader tests, 70 passed. Run during the edits, before the final reader fix.
- `p06-integ6-f9ace671.json`: P06 memory, P06 integration, compositions and citations, **23 passed**, same_source true. Covers:
  - fetched-before-action;
  - invalid/forged support refused;
  - mirror dedup;
  - exact vs. interpretation status;
  - caller-verified refusal;
  - compare-and-set and duplicate no-op;
  - supersession with history;
  - stale refresh and correction;
  - procedure v1 → v2;
  - exact/parameterized/model-directed labels;
  - stale replay declined;
  - dispatch-boundary change refused;
  - required read failure retained;
  - HTTPS live only within the fetching generation;
  - restart retrieval through the subprocess CLI.
- `p06-affected1-4ce85ec4.json`: 19 affected suites (work orders/claim history, task context/CLI/surface, P04/P05 dispatch/projects/static fixes, body jobs, side tasks, campaign comparison/gateway, composition maintenance, contract upgrade, maintenance, supervisor control yield, unit memory store): **212 passed, 1 skipped**, same_source true.
- `p06-affected2-*`: supervisor, engine tools, roles, goal runner, dispatch gate, gap acquisition, campaign report/review, change-impact route, unit pressure contracts. Result: see appendix.

## Limitations

- Extract status is a verbatim-membership guard, not semantic truth. Interpretations stay `working`; observer-verified uses only append `outcome_reviews`.
- Absence from re-read top passages gives `unsupported_at_revision`, which is not proof of contradiction.
- Claims are global per logical source string. Running an older-revision input refreshes the current head against that revision (history keeps both). This is visible in the stale-replay test.
- A procedure's tool identity includes the live `site_tools.py` and `research_tools.py` hashes, so a later source change makes the procedure stale by design (R4.1).
- The simulated-decision fixtures prove the mechanics only. Whether the real local model emits useful claims is the coordinator's runtime question. No accuracy or efficiency generalization is made.
- HTTPS "live within generation" is a policy: within one execution claim, no conditional GET or ETag check is made.

## Appendix: broader suite result

`p06-affected2-e2e6efb2.json`: **182 passed, 1 failed**, same_source true. The one failure is `test_dispatch_gate.py::test_no_production_code_promotes_or_switches_the_governing_checkpoint`.

- It flags `task_control.py:330`, the P04 side-question evidence `ST.promote(...)` call, because the test's regex matches any `.promote(`.
- `task_control.py` is byte-equal to the p06-resume baseline, and I did not touch it. It sits outside the P06 changes and outside my ownership.
- This is a pre-existing false positive in that static scan (side-question promotion is not checkpoint promotion). The coordinator decides whether to narrow the scan.

## Release

I release ownership of all files listed above to the coordinator. No active holds of mine remain; each wrapper hold was RELEASED.
