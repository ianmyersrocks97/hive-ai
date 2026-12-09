# P06 context author result (scoped Claude Sonnet)

Target proven first: `C:/hive-work/cmp`, git root `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87` (dirty baseline kept; nothing reset). P01 `dk-fed42464c8e7` confirmed RESERVED with live owner (pid 36392, token match) by read-only canonical query before the first write.

Provider/model: Claude Sonnet 5.5 (`claude-sonnet-5-5`) through Claude Code in T3 Code. No local or hosted model inference, no web, no nested agents, no LM Studio/SDK call by me. Token and cache usage: not observable from inside the session, so UNKNOWN. Ruflo hook routing text (coder 60%) was advice only and was not acted on.

## What changed (owned files only)
`src/hive/resource_leases.py`
- `TICKET_BINDING`: the one tuple of lease fields a ticket must carry; `validate_ticket` now loops it (adds `resident_context`, `resident_capture_ref`).
- `reserve_context(store_root, operation_key, input_tokens, output_tokens, timeout_s, *, model_id, invocation_id, sdk_root=None, capture_dir=None)`: refuses fixture/background; idempotent on the operation key before any capture; captures the live resident with `_harness_snapshot` outside the Store lock (30 s freshness); inside the admission transaction requires an active non-fixture campaign authorization, then binds model / actual context / parallel / config sha / identity sha / capture artifact ref / invocation, requires input+output <= captured context. Category stays `local_inference`, discriminator `resident_context: True`, occupancy `until_completion` via the existing `hold_model`. Proof fields keep the logical-vs-physical scope (`resident_proof_scope`, `resident_physical_binding`, normally `unverified`).
- `reserve(..., _context=None)`: private; the legacy 4096/2048 cap is skipped only when `_context` is supplied and it validates inside the transaction. Every other call keeps the caps.
- `validate_ticket`: for a context lease also requires a complete canonical lease (rl-, non-fixture, local_inference, until_completion, model matches occupancy model, in+out <= context) and the SAME campaign authorization still active (revocation after reserve stops dispatch).

`src/hive/m2_model.py`
- `ticket()` now copies every `RL.TICKET_BINDING` key present on the lease (previously it dropped identity sha and invocation id that `validate_ticket` already compared: the Sol trap).
- `Model._gated_fetch`: a body over the legacy caps is refused first unless the ticket claims `resident_context is True`; that claim is then validated against the canonical lease before anything is sent. Context tickets also require request model == ticket model and input+output <= ticket context. Input/schema/output/timeout still must fit the ticket reservation.
- `source_call(..., resident_context=False, sdk_root=None, capture_dir=None)`: opt-in only for real foreground local `local_inference` (no stub, resident trial, background, fixture, other category); implies the existing until-completion error handling; `in_limit` is the caller's allowance (PromptTooLarge if the assembled prompt exceeds it). After all no-send guards it creates `capture_dir` (default `out_dir/resident-capture`) only if it resolves inside `out_dir` (checked before and after mkdir), takes the SDK root from `sdk_root`, then `HIVE_LMSTUDIO_SDK_ROOT`, then `configs/local_profile.json` `lmstudio_sdk_root`, and reserves through `reserve_context`. Other callers unchanged.

`tests/test_p06_resident_context.py`: 46 focused tests (isolated tmp canonical store, injected snapshot and transport seams; no model, no real canonical store).

## Verification (only through `p06-check.py`, 64/128 MiB D: scratch)
- `p06-ctx1-86de6699.json` exit 1, same_source=True, measured 1683773 B of 67108864 B, disk lease dk-d4f1e1848e01
- `p06-ctx2-2c047deb.json` exit 0, same_source=True, measured 1668353 B of 67108864 B, disk lease dk-793e2cfb2b6c
- `p06-ctxfinal-8d249eee.json` exit 1, same_source=True, measured 10353723 B of 134217728 B, disk lease dk-ad563d0f74ee
- `p06-ctxreg-8ec98dd9.json` exit 1, same_source=True, measured 7909504 B of 134217728 B, disk lease dk-b869765fe170

Final run `ctxfinal`: 299 passed, 2 failed (both retained below). Covered: new file 46/46 (legacy caps, full-context success with exact snapshot binding, over-context/wrong model/incomplete capture/stale capture/capture failure, forged/foreign/stale/reused tickets, wrong actual model/schema/output/timeout/prompt, revocation before the transaction and after reservation, zero pre-send settlement freeing the slot, unknown occupancy surviving expiry, owner death and idle inventory until the original owner's positive settle). Existing suites run: resource_leases, resident_trial, side_resources, side_tasks, body_jobs, harness_resident_capture, harness_proxy, gateway_timing, campaign_gateway, decision_gateway, source_workflow.

## Failures retained
1. `tests/test_gateway_timing.py::test_gateway_total_includes_reservation_and_settlement`: `AttributeError: 'Model' object has no attribute 'pol'` at the `requested_model` line of `source_call`. That line and the test are unchanged vs HEAD (the test's fake Model has no `pol`); not caused by this change, not fixed here (test is outside my ownership).
2. `tests/test_campaign_gateway.py::test_composition_context_and_stop_still_apply`: DID NOT RAISE. It asserts the old early ROLE_IN cap in coordinator-owned `compositions.py` for an authorized campaign; the coordinator's integration (`resident_context` at compositions.py ~267-305) now removes that cap on purpose. Coordinator should update that test.
Earlier author runs also failed 4 of my own new tests (`ctx1`): a fake that shadowed `M.Model`, a ticket-copy assertion that assumed `resident_trial_id` always present, and a stale-capture test hooked before the capture instead of after. All were test bugs; fixed, `ctx2` 46/46.

## Deviation to record
My first source writes used Python `read_text`/`write_text` on Windows, which rewrote both files with CRLF. I detected it from the whole-file git diff, reconstructed the pre-edit `m2_model.py` by reversing my edits (sha `564b9e81...` reproduced exactly as LF, so it was pure LF) and restored LF. For `resource_leases.py` the reversal did not reproduce baseline sha `25f58a70...` in either pure LF or CRLF, so its original line endings were possibly mixed and cannot be proven; it is now pure LF (diff vs HEAD is small and sane). Coordinator: treat resource_leases.py's EOL as unverified against the old aggregate.

## Final state
sha256: `src/hive/resource_leases.py` 899c07dcace1c558f742946d6be5c52b57c8991260537bc4c3da523980d216a3
`src/hive/m2_model.py` 2bc8df78ce1a431d377f7781b26953251e4b7b9f2d48497baf8ee10eb9811c2f
`tests/test_p06_resident_context.py` 4bd64e5cd8c5ff5b812049f71a4adb1e5b27d0f5cfd5febfa098aec17a948325

Baseline before my edits: resource_leases.py `25f58a703c8f439f16dd1db4e77bfafe308e63a6f7c7a064513afd72ef0821d7`, m2_model.py `564b9e81bae97591aba04fa0cb40db0d966eda96cda2f08a66e3fa979b977514`. compositions.py and every other source file were not touched. No canonical Store mutation, no runtime/control/modelconfig change, no cleanup or deletion. Check scratch lives under `D:/hive-work/p06-checks/p06-ctx*` (released leases).

## Ownership release
I release `src/hive/resource_leases.py`, `src/hive/m2_model.py`, `tests/test_p06_resident_context.py` and `cohesive/p06-context-author-result.md` to the coordinator. I will make no further edits to them. The coordinator keeps P01 `dk-fed42464c8e7` and the job/control steps.
