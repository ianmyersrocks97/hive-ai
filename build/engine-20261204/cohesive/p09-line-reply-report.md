# P09 opt-in line-addressed edit reply (cheap fix from the real Qwen run)

Status: decoder + tests written and verified; integration is a PATCH for root, not applied. No shared file edited (`source_workflow.py` still `8d9dc68c…`, m2 `31198845…`, AR `643ee816…`, AL `374730b4…` unchanged). No model, torch, server, GPU, native job or rerun. Target confirmed first: `C:/hive-work/cmp`, `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`. I read `p09-qwen-base-first-independent.md` and the three raw replies in `C:/hive-jobs/sj-2eb15f915929/model/model_calls.jsonl` (all three: fenced JSON array, unescaped quotes, copied `   34| ` prefix; 95 of 512 output tokens).

## New bytes (mine)

| file | sha256 | bytes |
|---|---|---|
| src/hive/source_reply_formats.py | c1b8cc5cc744ac2e31194fd544c515d28c3e97b9efbd5737cb9c5152f3993fb7 | 9989 |
| tests/test_source_reply_formats.py | f33d51ebde4702f8f07d1d59596d70e46ac8d772bab0af9adfa1d7acfab3f148 | 20475 |
| cohesive/p09-line-reply-integration-on-5294812c.patch (USE THIS) | c7fd929c92226314573f1251c077d06fd289891d00f110f467272ab99bb15962 | 9444 |
| cohesive/p09-line-reply-integration.patch (against 8d9dc68c, superseded) | 0422b2da9e41c8a7f71a8e11bf360ff89b97a7e29278f2d0fa4c7640d567a990 | 9444 |

## Format (contract opt-in `reply_format: "line_edit_v1"`)

```
@@ <allowed file> <first shown line>-<last shown line>
<replacement lines, raw, no line numbers>
```
One or more blocks. No JSON, no escaping, no anchor copying. The system prompt for this format deliberately omits the gpt-oss `Reasoning: low` line, so the empty `system_prefix` config change is not needed for this path (it stays a root proposal for the default path). Prompt size: +59 estimated tokens versus the default system prompt (171 -> 230); the real packet must still be measured by root before launch at the 2048/512 limits.

`decode_reply` only converts to the EXISTING `{file, find, replace}` shape; `_plan_edits` then applies every existing guard unchanged. No new apply authority and no second apply implementation. Decoder checks (each a stable code, message holds only integers/codes, never reply text):
- file must be one the packet showed (exact match after `\`->`/`; `../x`, absolute, `C:/`, `sub/../m.py` all `unshown_file`); only shown files are ever read;
- the whole inclusive range must lie inside ONE shown section parsed from the exact user message the model saw (cross-checked against the packet's own `regions`; a section whose rows are not exactly its stated range is dropped): `out_of_region`, `bad_range`;
- stale guard: the shown lines and the shown "of N" must equal the current file or `stale`;
- `overlap` (same file), `too_many_edits` (contract `limits.max_edits`), `empty_replacement`, `bad_header`, `text_before_header`, `no_edit_blocks`, `fence` (one balanced ``` pair is layout; unbalanced is rejected), `cut_off` (`finish == "length"` is never decoded, so a half-written last block cannot become an edit);
- copied `NN| ` prefix: stripped only when EVERY non-blank line carries it and each number is the next displayed number counted from the block's first line (same prefix shape as `_NUM`; I mirrored the regex rather than importing `_unnumber`, whose heuristic is not that validation); partial or wrong numbers are `numbered_prefix`;
- `numbered_content`: if the source find or the replacement would itself look numbered, the existing plan's `_unnumber` would strip it, so it is refused.
The three recorded replies decode to `text_before_header` / `fence` / `fence` (nothing is read, nothing reinterpreted) and stay rejected on the JSON path too.

## Integration patch for root (relative to compat `p09-terminal-v2-parent-source_workflow.py`, sha 5294812c…)

Seven small hunks, verified: `git apply --check` clean on the compat source; tests below run on the patched result (sha256 `fabce357daef57671f05683ed99a7841524d203648ac12182ee3b4255ac1644e`, CRLF preserved). The compat anchors matched exactly once each, so no adaptation was needed; if root's final SW differs, re-find these anchors:
1. import `from . import source_reply_formats as SRF` (after the `resource_leases` import);
2. `contract_problems`: when `reply_format` is present, `bad += SRF.contract_problems(c, m2_model._base_only_backend(c.get("backend")))` (wrong backend, unknown value, harness, resident_context all refused; absent key = unchanged);
3. `_packet`: `system = SRF.system_prompt() if SRF.active(c) else SYSTEM`, used in `msgs` and the packet txt; a `MODEL_REPLY_FORMAT` diagnostic is rendered by `SRF.restatement(diag)` (one neutral layout restatement, never the rejected reply) instead of the LAST DIAGNOSTIC section;
4. `_propose`: opted-in contracts decode with `SRF.decode_reply(content, pkt, read work file, max_edits, finish)`; a rejection sets `rc["edits"]=None`, `rc["diagnostic"]=<code: summary>`, `rc["format_rejection"]=<code>`; default contracts take the untouched `_parse_edits` line;
5. `_drive`: a `format_rejection` becomes diag kind `MODEL_REPLY_FORMAT` with empty excerpt (default kind/excerpt unchanged);
6. `_recover_reply(..., c=None)` decodes the same way (so a recovered line reply is not lost as "no edits") and carries `format_rejection`;
7. `_recon_propose` passes `c` to `_recover_reply`.
The B1 recovery gate (bound rows need live proof) and everything else in `_propose`/`_recover_reply` are untouched. Raw failure evidence is preserved: the full reply stays in the `source_reply` artifact and `reply_head`.

## Checks (own DA each, scratch runner, Python311 `-B -X utf8`, no cacheprovider; all RELEASED: dk-4802a1f9e780, dk-900910f5a254, dk-1940e3d9754e, dk-7fe5fdaf81fa, dk-a55bc00c0214, dk-f9cedebd05c3)

- Unpatched real tree, final test bytes (`p09-linereply-final-20261206T122852`): **34 passed, 9 skipped** (decoder/contract unit checks; the 9 integration tests skip without the patch).
- Patched scratch copy built on the compat source (`p09-linereply-patch2-20261206T122742`, run `p09-linereply-int2-20261206T122749`): new file plus my service tests plus `test_source_workflow`, `test_source_resident_context`, `test_p04_source_dispatch`, `test_source_provenance`, `test_source_delivery_paths`: **150 passed, 0 skipped**. Covers: default JSON contracts keep the exact `SW.SYSTEM`, parse and diagnostics and a line reply under a default contract is just a bad JSON reply; wrong backend/format/route refusals at `contract_problems` and `submit`; opted-in packet uses the line prompt and stays inside the 2048/512 limits (est <= 2048 on the sample, limits recorded); a valid reply flows through the unchanged `_plan_edits` to exact new text (CRLF checkout handled); existing guards still decide: repeated source text (exactly-once), syntax breakage, max edits, traversal/unshown file, symlink (simulated `is_symlink`, a real symlink needs Windows privilege); all three recorded replies rejected with raw content preserved byte for byte; the next packet restates the layout without echoing and without LAST DIAGNOSTIC; truncated replies rejected; recovered line replies decoded, recorded reply rejected, stale refused.
- Earlier attempts kept: `p09-linereply-int-20261206T122651` (41 passed, 1 failed, 1 skipped: my test compared LF text to the CRLF checkout and skipped the symlink case; test fixed, no source change), `p09-linereply-patch-20261206T122636` (first patch against 8d9dc68c).

## Limits and notes for the independent review

1. A single-line or multi-line target whose text also appears elsewhere in the file is rejected by the existing exactly-once guard (not worked around; no new apply logic). Deleting lines is not supported (empty replacement is refused).
2. The decoder reads region files from the job work dir with the same `read_bytes` the apply uses; a symlink there is still refused by the plan before any write.
3. A fresh real run's parse yield on Qwen is unmeasured; this only removes the escaping/anchor burden. Acceptance stays the frozen checker v2. The line-edit prompt text is a first draft.
4. Real packet must be measured by root: only a synthetic sample was measured here. `system_prefix` and backend config were not touched.
5. Usage: native tokens/cache unknown. Actual model Claude Sonnet 5.5 (high), authorized subscription, $0 extra. No nested agents, polling, `.pyc` cleanup or deletion.
