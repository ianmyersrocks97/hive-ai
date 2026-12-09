# P09 evaluation_candidate seam: independent focused review (read-only)

Verdict: **PASS with limitations. No blocker for the real P09 gated fixture.**
Scope: the `Model(..., evaluation_candidate={comparison, candidate})` seam only. I did not re-review the whole file, the AR lifecycle (frozen `adapter_runtime.py` 643ee816...) or private evaluator content. I did not run tests (the 274 passed / 2 skipped figure is the author's, not mine).

## Preconditions (first command, cwd `C:/hive-work/cmp`)
- git root `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`. Dirty P08/P09 tree preserved.
- Root hold `dk-bb2e4055a3ec` read through a closed `ReadOnlyStore` on `C:/hive-work/demo/c5d` before my report writes: state `RESERVED`, pid 21792, token `134410452943140077`, op `p09-coordinator-source-reports-brain`, not fixture. Live `_start_token(21792)` = `134410452943140077` (match).
- Frozen hashes, read before and after my reading (unchanged):
  - `src/hive/m2_model.py` b7d0a441911de2cd02e136b7122ed18d30ef59d72dd3ee9de985da533c9c5861
  - `tests/test_adapter_selection.py` 1ccd863c3ce5244059ec8192ad0594b04f35d3209cd28c247d28fb921c441968
  - `src/hive/adapter_runtime.py` 643ee8162fd1b31cb39d75e707b6e24e7b6089d008a159366e0256ee1dd5df15
- Python 3.11 explicit, `-B -X utf8`, no scratch, no source/config/store writes, no model calls, no pyc from me.

## Diff against recorded previous c720d7b2...
The previous copy is not on disk (git HEAD is older than both), so no byte diff. c720d7b2 is the `after` hash in `p09-root-bridge-and-presend-fixes.json` (shared RL G2 pre-send cleanup, `reserve_attempt` failure -> `ledger.release(rid)`; `UsageLedger.release` exists at `usage_ledger.py:231`). I enumerated every evaluation token in the final file instead; the seam delta is exactly:
`_evaluation_candidate` (413-418), constructor kwarg + one `_adapter_binding(physical=True)` call before `mkdir` (443-446, 475), `body()` `hive_evaluation` (515), `_adapter_binding` evaluation branches (528-536, 556), `_evaluation_binding` (580-619), `call()` ledger/result fields (794, 808, 834). Nothing else mentions evaluation.

## Traced and confirmed
1. **Gate / occupancy / CPU hold unchanged and still applies.** Evaluation always yields a non-None `hive_binding`, so `_fetch` (adapter slot requires gate `active`; `fixture` refused) and `_gated_fetch` (ticket must bind owned `occupancy_parent`, `occupancy_model == "peft:"+base_id`, CPU physical demand; no-ticket path reserves per request with `occupancy_parent` + `hold_model "peft:"+base_id`) govern every live send. The candidate's `base_id` is proven equal to the approved slot base's, so the CPU hold is for the right base.
2. **Frozen binding exact.** Candidate binding must equal the slot base binding on base_id, base_sha256, tokenizer_sha256, template_sha256, runtime_sha256 (everything except adapter id/sha); `verify_candidate` checks binding vs base/adapter records and content addresses; physical base + every candidate adapter dir re-hashed once at construction. Server echo check (`data["hive_binding"] == pin` -> `Invalidated`) is unchanged and exact.
3. **Approval.** Non-stub construction still requires `approval_problems` (pins `adapter_slot` and `adapter_scope`). Evaluation additionally needs scope in {`plumbing_fixture`, `candidate_evaluation`}, a raw `adapter_binding` is refused, hosted refused.
4. **Refusal before writing.** All resolution runs in `body()` (called at the top of `call()`) or the constructor, before `_cap`, `_reserve`, `reserve_attempt`, any `_log`, or the key use. `ReadOnlyStore` (mode=ro, query_only) is closed in the existing `finally`; `RunStates.__init__` bypass correctly avoids `CREATE TABLE`; `resume()` is read-only and chain-verifying (`KeyError`/`RunStateCorrupt`/`sqlite3.Error` -> `Refused`).
5. **Active checkpoint untouched.** Evaluation branch returns before `SP.active(s)`; nothing writes the store. Test snapshot (kv, run_events, artifacts) byte-identical.
6. **No production plumbing.** `evaluation_candidate` appears only in `m2_model.py` and the test (plus an older review JSON). The production `Model(` callers (`acquire.py:81`, `discovery.py:1009`, `m2_model.py:1037`, `adapter_runtime.py:989` stub) do not pass it; no config carries `candidate_evaluation`. Default path: `body()` and `call()` add nothing when `evaluation_candidate is None`.
7. **Evidence-class / scope rules** match `selection_pipeline` (`EVIDENCE_CLASSES = natural, controlled_fixture`): fixture comparison needs `plumbing_fixture` scope + a truly labelled, non-`CANONICAL_STORES` store (`Checkpoints.is_fixture`) + adapter scope `plumbing_fixture`; natural needs `candidate_evaluation`, an unlabelled store, adapter scope `specialist` (base-only candidates allowed in both). State must be ADMITTED or RUNNING; ACCEPTED/FAILED/others refused.
8. **Ledger/echo fields.** Request body carries `hive_evaluation` (so it is inside `request_sha256`/`request_body`); `model_calls.jsonl` rows (ok, error, cancelled) and the `call()` result carry it; ordinary calls carry nothing.
9. **Server compatibility.** Frozen `adapter_runtime.py` reads `hive_binding`, `model`, `messages`, sampling keys and `hive_fault` selectively and does not reject unknown keys, so the extra `hive_evaluation` field will not 400. Its response cache key ignores it.

## Limitations / residual risks (none blocks the fixture; wrapper should account)
1. **Weights are physically re-hashed at construction only** (disclosed). Build a fresh `Model` immediately before the gated calls; per-request checks are structural + evaluator/exposed-input pins.
2. **Approval pins slot + scope, not the comparison/candidate ids.** Any ADMITTED/RUNNING frozen comparison of the same requirement in the slot's store is evaluable by whoever constructs the Model. The wrapper must pin the exact comparison and candidate ids (and expected `frozen_ref`) in its own receipt and assert `result["hive_evaluation"]`.
3. **Pre-existing, not introduced by the seam: a `Refused` raised inside `_fetch`/`_gated_fetch` after `_reserve` and `reserve_attempt`** (gate not active, missing/mismatched `occupancy_parent`, role cap, ticket mismatch) is a `RuntimeError`, outside `call()`'s except tuple. The spend reservation stays outstanding and a campaign attempt stays counted, and no `model_calls` row is written. The G2 cleanup only covers a `reserve_attempt` failure. The wrapper should pre-validate gate, occupancy owner and token caps before `call()`, and expect no row if it still refuses.
4. **Transport retries re-send the same bytes without re-resolving** comparison state, and there is a small window between `body()` resolution and the actual send (lease/budget waits). A comparison could turn terminal in that window; the recorded evidence still names what was resolved.
5. **Identity is client-side only.** The server does not echo or verify `hive_evaluation`; only `hive_binding` is echo-verified.
6. `Refused` text for a broken evaluator dependency names its file path (never content). Candidate lineage state beyond the comparison state is not checked (author's gap 4). `stub=True` skips approval by design (test only).
7. Constructor physical check covers every candidate of the comparison, not only the requested one: conservative, fails closed on any moved sibling adapter.

## Not done
No test run, no model call, no native probe, no canonical or config write. Router no-match 0.3 / model Sonnet 0.833, actual Sonnet; Laya unavailable; $0 additional spend; native usage not exposed (unknown).
