# Slice E comparison cmp-country-list-repair-E1

Tool-only (0 model requests). ENGINEERED variants are seeded mutations of two pinned sources: NOT unseen data, NOT Level A. **n is tiny.**

## Decision
- `C1-lowercase-forbidden-article`: **REJECT_NO_GAIN** (state QUARANTINED, promoted false) - does not strictly beat strongest baseline 'tool_scrub_delete' (gain +0, losses 0); tie/worse = reject, negative result kept
  - review_gate: REJECT: paired quality improvement not established; reviewer_independent requires explicit true evidence; fresh_process_reproduced requires explicit true evidence; author_id and reviewer_id required; at least 24 matched held-out tasks required

Strongest deterministic baseline: `tool_scrub_delete` (rule: most frozen-verifier passes over development+test+next_source, then fewest cells changed, then plan order)

## Results (passed/n per partition; cells changed; median procedure runtime us)

| arm | earlier_tasks | development | test | next_source |
|---|---|---|---|---|
| P0 | 1/1; 0c; 0.8 | 0/3; 0c; 0.4 | 1/4; 0c; 0.3 | 0/3; 0c; 0.3 |
| learning_off | 1/1; 0c; 0.5 | 0/3; 0c; 0.2 | 1/4; 0c; 0.1 | 0/3; 0c; 0.1 |
| tool_profile_only | 1/1; 0c; 0.1 | 0/3; 0c; 0.1 | 1/4; 0c; 0.1 | 0/3; 0c; 0.1 |
| tool_scrub_delete | 1/1; 0c; 146.7 | 3/3; 5c; 46.0 | 3/4; 5c; 44.8 | 2/3; 11c; 46.2 |
| tool_scrub_lowercase | 1/1; 0c; 26.8 | 3/3; 5c; 7.1 | 3/4; 5c; 5.2 | 2/3; 11c; 7.1 |
| C1-lowercase-forbidden-article | 1/1; 0c; 4.2 | 3/3; 5c; 4.8 | 3/4; 5c; 3.7 | 2/3; 11c; 5.6 |

## Arms
- fixed-specialist route: N/A - no model route is approved or executed (0 model requests, MODEL_ROUTE is shadow-only); the only deterministic specialist, csv_profile_v1, emits data unchanged = P0
- learning-disabled control: candidate generator with the diagnosis/learning input removed (no rule produced)
- aliases (identical outputs on every item): [["P0", "learning_off", "tool_profile_only"], ["C1-lowercase-forbidden-article", "tool_scrub_lowercase"]]
- executions de-duplicated: 39; input aliases: {}

## Partitions (frozen before any arm ran)
- `earlier_tasks` `ebb2a292044abdd4`: real-pass-0c1a9b9[REAL_PINNED]
- `development` `ab44e8aa1a636a8f`: real-fail-02b3e31[REAL_PINNED], eng-dev-1[ENGINEERED], eng-dev-2[ENGINEERED]
- `test` `44294ff439d6ade7`: eng-test-1[ENGINEERED], eng-test-2[ENGINEERED], eng-test-3[ENGINEERED], eng-test-4[ENGINEERED]
- `next_source` `73cd340e9c485fde`: eng-next-1[ENGINEERED], eng-next-2[ENGINEERED], eng-next-3[ENGINEERED]
- freeze `811e63a77b13fbd0c5f6e66d3c7f0c890b057780a6d360ae4fec9ef363e87330`

## Candidate search (regression vs P0 re-checked after every step)
- `C1-lowercase-forbidden-article` parent `fbd1e52cab94438b` hash `63f9a87596870aa4`: earlier_tasks:ok, development:ok, test:ok, next_source:ok

## Costs and uncertainty
- model requests 0, generated tokens 0, network requests 4, fetched blob bytes 8096, repo object bytes on disk 21233, total runtime 0.136s
- n=7 held-out ENGINEERED items; pass/fail outcomes; the paired bootstrap interval is degenerate-narrow and carries no population claim
- evaluator + frozen inputs unchanged by hash: True; result sha256 `c626d1c1305f502151f12526bb158be2bff8e1a818a10df8673dfa3eaf2abe2d`
- NOT PROMOTED: no automatic promotion; every candidate stays QUARANTINED
