# P09 adapter evaluation seam (frozen candidates through the gated request path) — implementation report

Repo `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87` (first command printed cwd / git root / branch / HEAD). Dirty P08/P09 tree preserved.
Root disk hold `dk-bb2e4055a3ec` verified through a closed `ReadOnlyStore` on `C:/hive-work/demo/c5d` before the first write and again at the end: RESERVED, pid 21792, token `134410452943140077` = live `_start_token(21792)`, op `p09-coordinator-source-reports-brain`.
Edited ONLY `src/hive/m2_model.py`, `tests/test_adapter_selection.py` and this report. `adapter_runtime.py` untouched (sha below equals the frozen value). No config, gate, selection, dispatch, approval, checkpoint, comparison or registry write. No real model, server, canonical request, download, spend, torch. Explicit `python.exe -B -X utf8`, `PYTHONDONTWRITEBYTECODE=1`. Spend $0 additional.

## Hashes (sha256)
| file | before | after |
|---|---|---|
| src/hive/m2_model.py | c720d7b22877f605093bd8c6d9b9b86e2173e8b1baa48ef5247cd8237abfd42d | b7d0a441911de2cd02e136b7122ed18d30ef59d72dd3ee9de985da533c9c5861 |
| tests/test_adapter_selection.py | 9138ca476e80d6f932348be8414b12f3fb592bf3291bb1383c131bb8b26f7c66 | 1ccd863c3ce5244059ec8192ad0594b04f35d3209cd28c247d28fb921c441968 |
| src/hive/adapter_runtime.py (FROZEN) | 643ee8162fd1b31cb39d75e707b6e24e7b6089d008a159366e0256ee1dd5df15 | 643ee8162fd1b31cb39d75e707b6e24e7b6089d008a159366e0256ee1dd5df15 (unchanged) |
| gates junit (`C:/hive-work/p09-checks/eval-seam-20261206-gates/junit.xml`) | | 6659e3de0b66b0a055d7f4b220add9e85ee9f5e560ef20786cc1fe4aafa1c3e2 |
No edit after the final test run; both source hashes were re-read after it.

## Exact API
`Model(out, ..., occupancy_parent=None, evaluation_candidate=None)`.
`evaluation_candidate={"comparison": <64-hex frozen comparison id>, "candidate": <64-hex candidate genome>}` — exactly those two keys, lowercase sha256, else `Refused("evaluation_candidate must be exactly …")`. Absent/`None`: every code path, request byte, record and result is unchanged (existing tests all pass).
When present:
- `_adapter_binding(physical=False)` resolves the requested candidate instead of the active checkpoint (the active checkpoint is never read or changed). The constructor calls it once with `physical=True` before creating anything (full base + every candidate adapter + evaluator pins re-hash, once per client); `body()` re-resolves on every request with `physical=False` (no weight re-hash per request).
- New `Model._evaluation_binding(s, slot, base_binding, physical)`; slot's `ReadOnlyStore` only; closed in the existing `finally`. Reuses `selection_pipeline.frozen` / `_pin_problems` / `_req_sha`, `lineage.metadata_of`, `model_registry.verify_candidate`, `Checkpoints.is_fixture`, `run_state.RunStates.resume` (chain-verified, read-only; `RunStates.__init__` is deliberately bypassed because it would `CREATE TABLE`).
- Request body gains `"hive_evaluation": {"comparison", "candidate", "frozen_ref", "evidence_class"}` next to the exact `hive_binding` (so it is in `request_sha256`/`request_body`). `model_calls.jsonl` rows carry top-level `hive_evaluation`; the `call()` result carries `hive_evaluation`. Ordinary requests get none of these keys. Server binding/echo check is unchanged and exact (`echo differs` → `Invalidated`).
- Unchanged and still applying: `_fetch` requires the active canonical gate for any live adapter-slot POST; `_gated_fetch` per-request canonical lease, `occupancy_parent`, CPU `peft:<base_id>` hold, ticket rules, G2 pre-send cleanup (`reserve_attempt`/`ledger.release`) and approval pinning of `adapter_slot` + `adapter_scope`.

## Refusal behavior (all `M.Refused`, nothing sent, nothing written)
`slot` absent or a raw `adapter_binding` present (any stub/live) · hosted backend · backend `adapter_scope` not in {`plumbing_fixture`, `candidate_evaluation`} · unknown comparison / frozen artifact not its digest · comparison not `model_adapter` kind · comparison requirement ≠ slot requirement (dict and sha) · candidate not in `spec["candidates"]` · comparison state not ADMITTED/RUNNING (ACCEPTED/FAILED/any terminal; PAUSED etc. also refused) or broken run-state chain / missing table · `controlled_fixture` comparison unless scope `plumbing_fixture` AND the slot store is actually labelled (`controlled_fixture_profile`) and not a `CANONICAL_STORES` path · `natural` comparison unless scope `candidate_evaluation` AND the store is not fixture-labelled · evidence class unknown · any frozen pin broken (evaluator file/dependencies/exposed inputs on every request; candidate records every request structurally, physically at construction) · requested candidate's meta kind/requirement differ · candidate base/tokenizer/template/runtime ≠ approved slot base+runtime · candidate adapter scope ≠ `plumbing_fixture` (fixture comparison) / `specialist` (natural comparison). Non-stub live sends: gate `disabled`/`fixture` refused by existing `_fetch`; gate `active` still needs the owned `occupancy_parent` (existing refusal, tested).

## Tests (`tests/test_adapter_selection.py`, 14 total = 5 original + 9 new; fixture bytes only, no torch)
- unselected frozen candidate resolves with active checkpoint unchanged and store snapshot (kv, run_events, artifacts) byte-identical; baseline (incumbent/base) candidate; ordinary client unchanged; RUNNING allowed.
- wrong scope (specialist/None/candidate_evaluation-with-fixture), kind, membership, unknown comparison, requirement, runtime, raw binding, bad shapes; wrong base against its own slot.
- decided (ACCEPTED via real transitions) and FAILED comparisons refused in `_adapter_binding` and `body`.
- pins: evaluator tamper refused per request and recovers when restored; physical adapter tamper refused at construction; frozen comparison artifact corruption refused per request.
- fixture marker required; marker in a canonical-path store refused (monkeypatched `CANONICAL_STORES`); natural scope positive; natural under plumbing/specialist scope, plumbing adapter in natural comparison, natural in fixture-labelled store refused.
- `call()` end to end with a stubbed transport: request/ledger/result carry the evaluation identity, exact echo kept, wrong-adapter echo → `Invalidated`, ordinary call carries nothing.
- live evaluation: gate disabled/fixture refused; gate active without owned CPU service refused before any send (transport patched to fail).

## Verification (every run under disk admission via `adapter_runtime scratch-run`, stdout and scratch inside the admitted dir)
1. `p09-eval-seam-20261206-a` (`dk-9d3294fb09bc`): 12 passed, 1 failed — my test needed `context` ≥ policy `max_tokens`. Disk released `error` (expected; kept).
2. `…-b` (`dk-c91217ed949f`): 13 passed, 1 failed — my live test body exceeded the role cap before reaching the rule under test. Released `error` (kept).
3. `…-c` (`dk-458dd3bce7f7`): `tests/test_adapter_selection.py` → **14 passed** (7.58 s). Released ok.
4. `…-gates` (`dk-2041b94ff78e`, 512 MiB): `test_adapter_selection test_physical_demand test_runtime_gates test_adapter_binding test_model_dispatch test_m2_harness test_p_model test_p_fix_model test_p_fix_model2 test_lmstudio_stats test_gateway_timing test_campaign_gateway test_p_hosted_backend test_p_fix_hosted test_p_request_extra test_resident_trial test_runtime_profile` → **274 passed, 2 skipped** in 130 s (rg over `tests` for `m2_model|adapter_slot|hive_binding|_adapter_binding|Model(` listed 42 files; the other 25 do not construct/call `Model` or were not affected by an additive kwarg and were not re-run). Released ok. Final re-read: all four scratch disks RELEASED; root hold still RESERVED/pid 21792/token match.
Scratch dirs retained (no deletion): `C:/hive-work/p09-checks/eval-seam-20261206-{a,b,c,gates}` (pytest.out.txt, junit.xml, basetemp, children.jsonl). Helper scripts `verify_hold.py`, `verify_final.py`, `run_pytest.py` live in my session scratchpad (source only).

## Gaps (not hidden)
1. Physical re-hash of base/adapter files happens at construction only; per-request resolution checks digests of the frozen/candidate artifacts and evaluator pins but not weight bytes (cost). A swap after construction is caught only by the server's own pinned sha at load plus the exact echo. A parent that wants a fresh physical check per run should build a new `Model`.
2. Adapter record scope rule is mine: fixture comparison ⇒ adapter scope `plumbing_fixture`; natural ⇒ `specialist`. Base-only candidates are allowed in both. Say so if natural evaluation of other scopes is wanted.
3. Natural evaluation is refused from any fixture-labelled store (my choice, conservative). The parent must pin `adapter_scope: "candidate_evaluation"` in the approval for natural runs; I changed no config/approval.
4. Candidate lineage state (e.g. a candidate REJECTED by another comparison) is not checked; only the comparison state is.
5. Nothing reaches a real server: the live path is proven only to refuse correctly (gate, owned service) and, with a stubbed transport, to carry identity. The parent's gated wrapper still has to prove an actual evaluation request with `occupancy_parent`.
6. ADMITTED→RUNNING is not performed here (no writes); something owned by the parent/pipeline must do it if wanted. Both states are accepted.
7. The two failed first attempts are test-authoring errors, not source failures; no retry beyond fixing the tests. No independent review done. Pre-existing `__pycache__` files in `src/hive` may carry timestamps from root runs; mine used `-B`.
