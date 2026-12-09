# P08 selection S3 null-identity repair (Opus integrator)

- Worker: Claude Opus 5.5 (`claude-opus-5-5`), Anthropic, running in the T3 Code / Claude Code harness. Native token, cache
  and subscription usage is unknown. I started no subagents, made no model calls, ran no native apps, read no private
  evaluator material, mutated nothing in canonical, and made no commits.
- First command: `C:/hive-work/cmp`, `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`.
- Hold `dk-62d21e5abd16`: RESERVED, pid 38048, start token 134409963067554557, live. I read it with sqlite `mode=ro` plus
  `query_only` before the write, and `p08-check.py` re-checked it.
- Ruflo hooks were supplied by the coordinator and are advisory only.

## Finding
`_receipt_problem` compared `rec[k] != ids.get(k)`. For an output without a valid explicit `stage_zip_sha256`,
`ids.get("stage_zip_sha256")` is `None`, so the receipt `{"stage_zip_sha256": null}` matched (`None == None`) while naming no
output identity.

## Fix (src/hive/selection_pipeline.py, `_receipt_problem` only)
Each key the receipt names from `OUTPUT_ID_FIELDS` must pass three checks, with no null, default or type fallback:
1. The key is an identity the evaluated output really has. `output_sha256` always is; `stage_zip_sha256` only when the
   output artifact has a valid top-level 64-hex field. Otherwise the result is "names … but the evaluated output has no such
   explicit identity".
2. The value is a valid lowercase 64-hex string.
3. The value equals the known identity exactly.

A null, malformed or absent-identity key refuses even when another named key is correct. All other receipt checks are
unchanged: evaluator, manifest, candidate/case, comparison and verdict.

## Hashes
| file | before | after |
|---|---|---|
| src/hive/selection_pipeline.py | d869baa20e25786ae7392914fe640503ecd42577e160782a34a83adfafa0aa31 | 0f8ff9310eb64f9b200d70504c178fb56c4641b6e7022986b3f7c92d5efcda74 |
| tests/test_selection_pipeline.py | dcef2eb5cab0878016ca654610fa28390397abc4d24a12212f04ccff7ff83912 | 465ed113206af0eb189fde8551adca0a3391291408ad49db372fcb8c226ab716 |

## Test
Command: `python -B -X utf8 build/engine-20261204/cohesive/p08-check.py selection-null --mib 32 -- tests/test_selection_pipeline.py`

| | |
|---|---|
| receipt | `p08-selection-null-1380a5d5.json` (98d3447e8f4b2c91bd1fd444e9006398570eba06f1691aab215dd322a85a6e94) |
| junit | `.xml` (a463976ad0f57dba43ada6283b05c930845cc157b2bc4d453f8efced3fe50154) |
| result | 24 passed; exit 0; `same_source: true` |
| `source_after` for selection_pipeline.py | 0f8ff931…, which equals the final bytes |
| disk lease | dk-a1d15ae859e3, RELEASED |

There were no failed runs. I did not repeat the 80-test affected guard run; the coordinator runs it once on root-stable
integrated bytes.

New regression `test_s3_null_malformed_or_absent_output_identities_refuse`, run against a generic output with no stage
identity and a generic output with a malformed stage field:
- refused for naming an identity the output does not have:
  - `{stage_zip_sha256: null}` alone;
  - `null` beside a correct `output_sha256`;
  - a 64-hex stage value when the output has no stage identity;
  - the malformed field value echoed back.
- refused as an invalid digest:
  - `output_sha256` given as null, uppercase, an int or a list;
  - a null or empty stage value beside a correct output sha on a normal output.
- refused for naming no identity: an empty identity set.
- accepted: the exact output artifact digest for both generic outputs, and output plus stage digests that both match on a
  normal output.

## Scope
I changed only the two files above and wrote this report. Docs are unchanged; the runbook already documents valid exact
digests. Source ownership is released.
