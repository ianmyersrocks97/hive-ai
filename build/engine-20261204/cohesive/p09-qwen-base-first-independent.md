# Qwen3-0.6B base-only first ordinary job: independent reconciliation

Job sj-2eb15f915929, contract sha256 5a387c8c (`p09-public-log-queued.contract.json`), group hive-outcome-check-log-protection. Reviewer: claude-opus-5-5, read-only. I am not the service author, and nobody has reviewed this report. Record: [JSON](p09-qwen-base-first-independent.json) sha256 b1841fc207fa55a06a83a8cbdbb6d2692689607fd026b97ab2077316d22a0218.

## Verdict
- **Serving: real gated CPU serving succeeded.** 3/3 HTTP 200. Request and response bindings verified 3/3. The adapter state was base before, during and after each call. Listener checks 7/7 owned. The weight check matched f47f7117. The child had CUDA_VISIBLE_DEVICES=-1 and exited 0, and closing reported exited true, outcome ok, 126.97 s. The parent lease rl-220984473320 and the 3 child leases are SETTLED. Service disk dk-cfecf7bba019 is RELEASED ok.
- **Source task: FAILED.** 0/3 replies parsed, 0 edits applied, 0 checks ran. No task-success inference is possible. Task class UNKNOWN.
- **Job disk dk-5b97cc8534d7 is UNCERTAIN/unknown** (533,940,292 B demand). This is the same `_run_claimed` path as the earlier finding. I did not clear it.

## Reconciliation
- Hashes: request and response hashes in `model_calls.jsonl` equal those in the service report 3/3, and each equals the sha256 of the logged body. The packet artifacts' messages equal the sent requests 3/3. Reply artifacts equal the raw content 3/3.
- Usage: 3 calls, 3,609 in / 286 out, all finish stop. Provider latency 94.375 s; gateway lease active 96.656 s, nested inside the parent's 126.97 s (about 12.5 s of that was model load). Cache: none. Cost $0.
- Unknowns: per-call RSS and CPU, reasoning tokens.
- RunStates: 0 run_events rows reference this job or service. The outbox steps are RECONCILED.
- Lease nesting is recorded only in the job-local service log and report. The canonical child leases have no parent field.

## The three replies
All three replies are a ```json fenced **array**, not `{"edits":[...]}`. The double quotes inside find/replace are unescaped, so the JSON is invalid with or without the wrapper. All three copied the `   34| ` line-number prefix, and none addresses the objective: "reserved" stays protected; only the quote style changes and the comment is dropped. Replies 2 and 3 are byte-identical to each other and to reply 1 minus its closing fence, because each repair packet echoed the rejected reply.

These are not the cause:
- the output limit (95-96 of 512 tokens used);
- the input limit (prompts were 1121-1245 of 2048 tokens);
- thinking (it was off);
- transport or admission.

## Prompt, template and schema handling
- The gpt-oss line "Reasoning: low" reached Qwen, because `configs/model_dispatch.json` has no `system_prefix` for this backend.
- No `response_format` was sent, and `adapter_runtime.chat` forwards only temperature, top_p, top_k, max_tokens and seed. It would ignore `response_format` and the penalties; there is no constrained decoding.

## One next change
For this backend only, accept a **line-addressed edit reply**: a header with the file and the shown line range, then the raw replacement lines. That avoids JSON escaping and anchor copying, and the existing `_unnumber` strips any copied `NN| ` prefix. Every other backend keeps its current JSON bytes. The existing file, region and syntax guards still apply, and the frozen checker v2 is still the acceptance. If cheap, make the same change for format rejections: restate the format with a one-line example instead of echoing the rejected reply.

Next order:
1. The change above, with parser unit tests. The 3 recorded replies stay rejected and preserved.
2. Root sets `system_prefix` "" for this backend.
3. One matched rerun of the same contract, measuring parse and apply rate separately from the checker outcome.
4. Only if edits then apply but checks fail, narrow the objective for this model.

No weight claim, bigger budget, extra samples or hand-corrected labels.

Holds: root dk-bb2e4055a3ec was RESERVED with a live, token-matching owner before writing. My own hold dk-64a8b47bbc52 covers these two files only and is released right after writing.
