# P09 line-addressed reply decoder: independent review

**PASS_SCOPED_READY_FOR_DIRECT_QWEN_RUN after root applies the exact reviewed patch and measures the final packet. No blocking defect was found for that direct, opt-in path.** The decoder is not integrated by this review, and real Qwen parse yield or task success remains unmeasured. One material limitation is that contract validation excludes an explicit harness but does not exclude a subsequently context-selected harness; keep the next run on the direct backend.

First shell action proved C:/hive-work/cmp, build/prototype, HEAD 561aa33f0887cd6b1d135939e04327a4ba83fd87. AGENTS.md was read; README/docs brief were already read in this review session. Only this new Markdown and sibling JSON are owned. No shared source/config/Store writes, test reruns, model/torch/network/native HIVE jobs, scratch probes, cleanup, delegates or private inputs were used.

## Exact integration and default behavior

| Input/result | SHA256 |
|---|---|
| source_reply_formats.py | c1b8cc5cc744ac2e31194fd544c515d28c3e97b9efbd5737cb9c5152f3993fb7 |
| test_source_reply_formats.py | f33d51ebde4702f8f07d1d59596d70e46ac8d772bab0af9adfa1d7acfab3f148 |
| current source_workflow.py / exact patch base | 5294812c641c40c703206ac8769c32cc54cacdee825597f66d6f5488c92cd04d |
| integration-on-5294812c.patch | c7fd929c92226314573f1251c077d06fd289891d00f110f467272ab99bb15962 |
| result derived in memory / retained patched scratch | fabce357daef57671f05683ed99a7841524d203648ac12182ee3b4255ac1644e |

All ten unified-diff hunks match the current base exactly. Applying them to strings in memory, preserving CRLF, produces exactly the retained patched scratch bytes above and a valid Python AST. No patch was applied or patched module executed by this reviewer. The author's seven numbered items are semantic changes, rather than the literal diff-hunk count. Its introductory statement that shared SW is still 8d9dc68c is historical; current base and the designated patch agree at 5294812c.

The patch keeps default JSON behavior: absent/null reply_format does not activate the decoder; the existing SYSTEM, _parse_edits branch and MODEL_REPLY diagnostics remain. AST comparison confirms _parse_edits, _unnumber, _locate, _plan_edits, _apply and _recon_apply are unchanged. The new module import has no runtime side effects beyond definitions/constants. Existing call sites remain compatible with the appended optional recovery parameter. The default max_repairs=2 expression is unchanged, so omission still means at most three proposal attempts.

The opt-in value must be exactly line_edit_v1. source_workflow.contract_problems first retains registered-local-backend validation, then asks m2_model._base_only_backend for the configured base_only_baseline scope. Wrong/unknown formats, non-base scope, explicit native harness and resident_context are refused. The real source gateway still supplies live backend/service/resource checks; format parsing grants no execution or apply authority.

## Decoder and apply boundary

The decoder reads the exact user message from the stored packet and intersects parsed section headers with packet.regions. A region is retained only when numbered rows equal its complete declared inclusive range. Header paths are normalized from backslash to slash, then matched exactly against those shown files; arbitrary absolute, traversal or unshown paths do not reach read_file. Each requested span must fit inside one shown section, have a valid positive inclusive range and not overlap another span of the same named file. The edit-count cap is enforced before file reads.

For each addressed span, current file line count must match the shown ?of N?, and every addressed current line must equal the text shown at that number. Missing/unreadable files become stale. This is an addressed-line check plus file length, not a hash of the entire file or a lock through apply. Changing unrelated lines while retaining length is intentionally outside that check.

Copied prefixes are stripped only when every nonblank replacement row has the expected consecutive number counted from the block start. Partial or wrong numbering is refused. Both find and replacement are refused if the existing _unnumber would reinterpret them as fully numbered content. One balanced outer code fence is accepted as layout; malformed headers, text before a header, empty block bodies and unbalanced outer fences are rejected. finish=length is rejected before parsing or reads, preventing a complete-looking prefix of a truncated reply from becoming edits.

Accepted blocks become ordinary {file, find, replace} edits. The unchanged planner remains decisive for allowlist/traversal, resolved containment, unique find, edit count, CRLF and syntax. Python syntax protection applies when the original Python was valid; already-invalid Python retains its repair path, and non-Python validity depends on normal project checks. Decoding/planning performs no source writes.

Physical path limitation: the decoder callback reads a shown path before the existing planner checks its resolved containment. Thus ?only shown filenames are read? is accurate; ?decoder independently prevents all symlink reads outside work? is not established. The retained symlink case simulates is_symlink, rather than creating a real Windows symlink. The planner still refuses a resolved path outside the work root before apply. Use the ordinary prepared job directory and do not introduce linked or externally mutated source paths for this bounded run.

Inherited anchor limitation: the format is line-addressed at decoding but is applied by the existing unique-text matcher. Repeated target text can be refused even at a unique line number. File names with whitespace and literal replacement lines beginning with @@ are not representable; numbered-looking content is deliberately refused. Trailing blank replacement lines can be trimmed by outer newline stripping. These are format limitations, not new apply permissions or a demonstrated model gain.

## Diagnostics, raw evidence and recovery

_propose saves the full source_reply artifact before decoding, and retains reply_head. Rejected opted-in replies carry a stable code and neutral summary without copying reply text. _drive uses MODEL_REPLY_FORMAT with an empty excerpt; the next packet restates the layout instead of echoing the rejected response. Default JSON failures retain their existing diagnostics. This preserves both failure evidence and a clean repair prompt.

_recon_propose now passes c to _recover_reply, so line replies are decoded with the same packet, current-file checks, edit cap and finish reason on recovery. A recovered stale/invalid reply is retained as a rejection for the normal repair flow, rather than applied. The newest matching durable row still decides; there is no fallback to an older success after its bound proof fails.

The B1 bound-recovery condition is AST-identical before and after the patch: a request containing hive_binding must have both live_service_proof=True and binding_verified=True before any recovered reply artifact/receipt is returned. source_model_service.recovered still requires an after event matching request digest, response digest, pin and verified flag, plus the response echo. Start-time/message filters, seed filtering when logged, legacy-messages-only labeling and RESERVED/UNKNOWN no-redispatch behavior are unchanged. Legacy unbound recovery remains available as before; the new line-recovery test uses such a fixture, so it alone is not proof of bound live serving. The 68 retained service cases cover the existing bound-proof refusal paths, and the guard's unchanged bytes/AST support preservation here.

Requirement/promoted-evidence/context stale checks before apply/check/delivery are untouched. The patch adds no file lock or extra line-address validation when a previously durable DONE proposal receipt is reused; normal exclusive job ownership and the existing planner remain assumptions.

## Retained evidence reconciled

The author-reported patched run has a retained JUnit XML at C:/hive-work/p09-checks/p09-linereply-int2-20261206T122749/junit.xml, SHA256 35d9c433fea1ebe1cd0cb203df13492e7bd4f3be2ca3fa88aae9f9a49a1405c3. It records 150 tests, zero failures/errors/skips: 43 decoder/integration, 68 source service, 9 source workflow, 7 resident-context, 3 P04 dispatch, 18 provenance and 2 delivery-path cases. Static matching of the 43 decoder case names to needs_patch decorators gives 34 non-integration and 9 integration cases, consistent with the author's unpatched 34-pass/9-skip report. The final unpatched directory has a child receipt but no separately inspected result XML/stdout; its exact pass result remains an author claim. No tests were rerun.

The exact retained scratch original/patched SW and decoder hashes match the current base, derived result and reviewed decoder. Six child-assignment receipts retain argv digests and suspended/assigned-before-resume evidence. They do not by themselves attest the complete test command or imported source. Current bytes, scratch bytes, JUnit and author report form consistent retained evidence, not independent execution.

All six named author disk reservations were freshly read through closed ReadOnlyStore: all RELEASED, five outcome ok and the disclosed earlier failed integration outcome error (dk-1940e3d9754e). The error is retained, not disguised as an all-pass run. Its reported LF/CRLF assertion failure was not rerun here.

For sj-2eb15f915929, the actual three model-call contents exactly equal the test's recorded literals; source_reply artifact content hashes and canonical proposal receipts agree. All three proposal receipts have edits=null, and all three apply receipts record MODEL_REPLY rejection. The job remains FAILED, with 3 calls and 3,609 input / 286 output tokens. Finishes are stop, with output counts 96/95/95 rather than a truncation at 512. The old JSON replies remain invalid under the new format; this review does not reinterpret them as successful edits. All three actual request logs carry hive_binding. The separate parent-field correction remains authoritative; no earlier incorrect ?no parent field? claim is repeated.

## Scope limit and next launch

**L1 (material, nonblocking for the direct run):** SRF.contract_problems only checks c.harness. task_context.effective_harness can later select an authorized native route from job context even when c.harness is absent; _propose then follows that harness branch before the line decoder. The patch therefore does not enforce a blanket ?line format can never be combined with any effective harness? rule. The next ordinary Qwen run must retain effective_harness=None. Broader use with context-selected harness routing needs separate handling; no such run is qualified here.

Root can apply this exact patch and proceed without another permission gate once the integrated hash is confirmed. Keep reply_format=line_edit_v1, the approved base-only Qwen backend, no effective harness and resident_context=False; measure the actual assembled packet and any repair packet under 2048/512. Keep default two repairs, normal service proof/resource settlement, the public source scope and frozen checker v2 acceptance. Do not infer packet fit from the synthetic sample or change system_prefix based on this review: the opted-in prompt already omits Reasoning: low.

This review qualifies parser/integration readiness for that supervised ordinary attempt. It does not claim Qwen will follow the new format, produce an objective-correct edit, pass acceptance, improve generally, or satisfy specialist/GPU/cache/P10 claims.

## Custody

The sibling JSON records exact before/after hashes of all inspected source, tests, patch, retained evidence and prior readbacks. Frozen AR/AL remain unchanged. Before each owned report write, dk-bb2e4055a3ec must be RESERVED with pid 21792 and token 134410452943140077 equal to fresh storage._start_token(21792); every canonical reader is explicitly closed before the write.

Actual reviewer: T3 Code / Codex harness, gpt-6.1-sol, high reasoning effort (runtime-exposed identity). Reused authorized subscription reviewer, $0 extra. Router architect .85 / Sonnet .983 / complexity .572 was advisory; no router, model service, delegate or separate model invocation was launched. Native token/cache usage is unavailable.
