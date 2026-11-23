# A — Independent review of the 22 Nov 2026 live demo

- Reviewer: independent review sub-agent (did not write the HIVE implementation or the demo). Directive slice §2A.
- Date: 2026-11-23. Repo `D:/Repos/hive-ai`, branch `build/working-prototype` @ `0e54412`. Demo recorded in commit `59d9b5e`.
- Method: read-only inspection of receipts, approval, inputs, store (SQLite opened `mode=ro`) and code. Zero model inference. One independent replay, run with network and model dispatch hard-blocked (details in R10).
- No source, test, receipt or store row was edited. The only files written are the new `build/v04x/A_*` files.

## Verdict summary

| # | Item | Verdict |
|---|---|---|
| R1 | Five-call receipt | **PASS** |
| R2 | Source identity | **PASS** (with a note: the report never names the executed commit) |
| R3 | Approval scope (technical binding) | **PASS** |
| R3b | Approval provenance / owner consent | **PENDING**: needs an owner attestation |
| R4 | Budget accounting | **PASS** |
| R5 | Stage verdicts | **PASS** |
| R6 | Rejected/tied learning candidate | **PASS** as a correct rejection. Learning evidence is vacuous; no learning was shown. |
| R7 | Subsequent answer | The answer is **WRONG**. HIVE's handling of it is **PASS** (caught, kept as FAILED, not reclassified). |
| R8 | Zero-call replay as recorded (R1–R4) | **PASS** |
| R9 | Prior finding 4 against current code | Code: **PASS**. Regression test for the diverging branch: **PENDING**. |
| R10 | Independent read-only replay | **PASS**: 0 socket attempts, 0 model attempts, outputs equal R1–R4, counters unchanged |
| L | Do the published `OPERATIONAL_PROTOTYPE_DEMONSTRATED` criteria pass? | **PENDING**. Every receipt criterion passes. One open item: owner attestation of the approval file (R3b). |

---

## R1 — Five-call receipt: PASS
- Store jobs table (read-only): 7 jobs. 5 used route `local_direct` (model): development `39206dba`, model-combined-data `cee7628c`, comparison `5040cdd7`, comparison-extra `3a7794fd`, subsequent `2afe148c`. 2 used route `tool` (Docker, 0 tokens): `42eab403`, `5b8dba4a`. 35 events, each job running QUEUED→RUNNING→VERIFYING→REVIEWING→terminal exactly once (generation 1). No redispatch.
- Each of the 5 model calls has an immutable evidence artifact. Each one carries backend `ollama`, model `myr5-hold-local:latest`, digest `a45646…150c`, the full request, `raw_model_output`, latency and the verifier result. Generated tokens per call (`eval_count`): 15, 15, 15, 14, 14.
- Learning reused development job `39206dba` from step 01 (same identity, no new call). The candidate arm aliases P0, fixed_specialist and learning_disabled (`aliases` in `comparison_arms`). That leaves only 2 new comparison calls.
- Efficiency note, not a defect: the combined-data stage re-sent the same development source (same items, same answer) under a separate approved manifest. One of the 5 calls repeated content the system already had.

## R2 — Source identity: PASS (note)
- Every receipt records runtime `{version 0.4.0.dev1, commit "unversioned", source_sha256 ef4eb925…5055}`.
- I recomputed `hive.orchestrator.code_version()`'s source hash from git blobs. `ef4eb925…` equals commit **`dc8cc2d`** (and `6f0eb27`, which has the same `src/hive`) with LF line endings. It does **not** equal `59d9b5e`, whose `src/hive` hashes to `b7f46eee…`, because `ae2c709` added context governance at 19:25:25 that same evening.
- I extracted `dc8cc2d:src/hive` to a scratch directory. `code_version()` returned exactly `{commit: unversioned, source_sha256: ef4eb925…}`.
- So the demo ran the frozen, independently validated `dc8cc2d` source: 488 passed, per `public/release-decision.json` `measured_source_commit`.
- Note: REPORT.md does not name the executed source commit. The commit that records the demo (`59d9b5e`) carries different source. Future reports should state the executed source commit and hash.
- Model identity: the doctor, the approval, all 5 evidence artifacts and KV `mission_model_identity` all agree on digest `a45646773d1ee8a6c1557c7de09a68e78a74f2990c4174a1408f65e777db150c`.

## R3 — Approval scope (technical binding): PASS
- `operator-approval.json` canonical hash (`config_hash`) = `58b7c979…2374`. This equals store KV `prototype_allocation.approval_sha256`, so the file has not changed since the store bound to it. Its mtime (19:24) is earlier than all store artifacts.
- Diffed against the published proposal (`operator-approval.proposed.json`, sha256 `c80687ee…`, which equals `release-decision.json.proposal_sha256`), the approval differs **only** in `approved: false→true` and `approved_by`. Caps, model digest, endpoint (loopback), store root, allowed root and all 8 task fingerprints are identical to the prepared allocation.
- I recomputed `manifest_fingerprint` for the 5 model tasks that ran: development `93a91798`, comparison `3c85016f`, comparison-extra `b99eb005`, subsequent `90e23606`, and model-combined `stages[0].manifest` `8c7c5fea`. All 5 are in `approval.tasks`. None of the 3 unused fingerprints (recovery variants, the `-r*` ids) ran.
- Scope string: "Prototype development only. No Level A, Level B or policy promotion authorization." The demo stayed inside it: `production_promoted:false`, `p0_changed:false`, and no Level A claim.
- The remaining allowance (19 requests / 2,999 tokens) is bound to `live-store` and these 8 fingerprints only. Under directive §3 it is **not** a blanket approval for v0.4.x experiments.

## R3b — Approval provenance / owner consent: PENDING
- `approved_by` = "Ian (chat approval 2026-11-22, created by Claude head overseer on his instruction)".
- The runbook (`runbook.md` lines 23–28) says "The separate operator must review … before saving an approved copy". Directive §3 says chat approvals are not runtime approval files and owner consent must not be fabricated.
- The runtime file is a valid, exact-scope approval. But an agent saved it, and the only consent evidence is the agent's own record (REPORT.md "Ian's decisions … Decision 2"). The chat is not preserved locally, so I cannot verify it.
- I make no finding of misconduct. The record is transparent and matches the prepared allocation exactly.
- **To close:** Ian confirms in one line that he approved the allocation with file sha256 `d50981bb6d44d031cac8facdcc6a92701a65683bf7cab8db53150b27ab1f7a5a` (canonical `58b7c979…`). Save that confirmation next to the approval.

## R4 — Budget accounting: PASS
- Store KV `budget` = `{cycles 7, requests 5, tokens_actual 73, tokens_reserved 640, wall_s 13.875}`.
- Independent sums: tokens 15+15+15+14+14 = **73**. Requests: 5 `local_direct` jobs = **5**. Reserved 5×128 = **640**. Cycles 5+2 = **7**.
- Against the approval: 5 ≤ 24 requests; 73 ≤ 3,072 total tokens; max 15 ≤ 128 per call (`num_predict` 128 enforced in the adapter); 13.9 s ≤ 1,800 s; 7 ≤ 100 cycles; store 354,293 bytes ≤ 64 MiB; concurrency 1.
- Note: the `budgets` block in `00-doctor.json` shows `configs/local.json` defaults (120 requests / 15,360 tokens), not the approval. The doctor marks this `budget_is_authorization:false`. The approval is what governs.
- Note: `02`/`03` print the store-wide running total. `01` prints the per-mission figure. The numbers are consistent once you know that.

## R5 — Stage verdicts: PASS
- 01 data: VERIFIED, `reviewer_state independent_oracle_verified`, field verdicts P2 ✓ and scope ✓, `synthetic:false`.
- 02 python-label (Docker tool): COMPLETED, code stage VERIFIED, 1 attempt.
- 03 combined: COMPLETED. Stages data, python, report and review all VERIFIED, 1 attempt each. The data stage is a real model call (`cee7628c`).
- The "review" stage is a deterministic HIVE pipeline stage, not human or independent review.
- Caveat: the doctor reports the Docker sandbox as `PRESENT_UNVERIFIED`, `enforcement_verified:false`.
- Reporting nit: the store's job state for verified jobs is `BLOCKED` (`05-status`: BLOCKED 6, REJECTED 1), while REPORT.md says VERIFIED. Mission-level receipts do say VERIFIED. Operators may find this confusing.

## R6 — Rejected/tied learning candidate: PASS (correct rejection; learning evidence is vacuous)
- `04-learn.json` shows status REJECTED with `candidate_procedure = baseline_v1`. Development VERIFIED, so no schema failure was seen and no recovery hypothesis could be derived. Hypothesis: "retain P0 behavior".
- P0 vs candidate: n=2, quality 1.0 vs 1.0, wins 0, losses 0, ties 2, utility delta 0. Fixed_team is the same.
- Decision reasons:
  - "candidate is behaviorally identical to P0"
  - "quality tied"
  - "experimental incumbent comparison only"
  - "did not strictly beat the conditional fixed-team control"
- Strongest tool: NOT_APPLICABLE (no permitted label tool). `p0_changed:false`, `promote_eligible:false`, `beneficial_learning:false`, `production_promoted:false`.
- The rejection is correct and honestly labeled. But the candidate equals P0, so this run is no test of learning at all. The live schema-recovery path (O7 "live schema recovery pending") was **never exercised**. R1 beneficial learning remains UNPROVEN.

## R7 — The incorrect subsequent answer: WRONG answer, handled correctly
The answer stays FAILED. This review does not erase or reclassify it.

- **Task** `prototype-subsequent`. Source group `public-dev6-docs/CURRENT_STATE.md`, input sha `f04622e9…`, labels {safeguard, prerequisite}, route `local_direct`, procedure baseline_v1 under retained P0.
- **Items:**
  - `policy`: "Exact categories require a permitted verifiable tool or abstention."
  - `approval`: "Model-specialist and team quality comparisons remain blocked by zero new allocation."
- **Model output** (evidence `ad303ddf…`, raw = parsed): `{"labels":{"policy":"prerequisite","approval":"prerequisite"}}`
- **Oracle** (`private/subsequent-oracle.json`, sha `d5a15e56…`, never in the prompt): `{"policy":"safeguard","approval":"prerequisite"}`
- **Exactly why it is wrong:** item `policy` was labeled `prerequisite` but should be `safeguard`. The sentence is a guard. It limits what may be emitted for exact categories to tool-verified output or an abstention, so it prevents unsupported claims. It is not a precondition that must be met before some action. `approval` was correct. Field verdicts: approval ✓, policy ✗. The verifier scores the whole answer, so quality = 0. The JSON was valid and shape-valid (`schema_verdict shape_valid`), so this is a semantic error, not a format error. Verifier reason `check_failed`, job state `REJECTED`, mission status `FAILED`.
- **Likely cause (inference from the evidence, not proven):**
  - Across all 5 calls, every item the model labeled `prerequisite` contains "require/required/requires", and every item it labeled `safeguard` is phrased as a negation or invariant ("cannot …", "remain intact").
  - The `policy` item is a safeguard phrased with "require" and no negation. A surface cue ("require" → prerequisite) explains the error.
- **Evaluation-design weakness found:**
  - In all 5 model tasks the item order and oracle are identical: item 1 = safeguard, item 2 = prerequisite, one of each.
  - A trivial positional rule would score 5/5, and a random binary guesser scores 25% per task.
  - So the 4 VERIFIED classifications are weak evidence of semantic ability. Future sets should vary item order, label balance and phrasing.
- **HIVE behavior: PASS.** The independent verifier caught the error. The result was kept with its evidence. The subsequent mission was not retried or masked. P0 was unchanged. REPORT.md states it plainly ("FAILED check_failed: model output shape-valid but wrong").

## R8 — Zero-call replay as recorded: PASS
- Compared semantically (key order ignored): `R1 == 01` and `R4 == 04`.
- `R2` vs `02` and `R3` vs `03` differ only in two ways:
  - `budget`: 02/03 printed the store running total at that time; replays print the final 5/73/7.
  - one extra `event_ref`, `artifacts/2bd6e336…` = `{"event":"MISSION_STATE","state":"COMPLETED"}`. Its mtime is 19:25:18, during the original run. It is the persisted terminal event that the first-run receipts printed without.
- No call or counter change. `05-status` before and the final KV show the same 5/73/7.
- Nit: the first-run receipts omit their own terminal event ref.
- STOP/resume (`06`/`07`) exit 0 and recovered `[]`. STOP was tested only after all missions had finished, not mid-flight.

## R9 — Prior finding 4 (rollback report misstates executed procedure) vs current code
- **Code: PASS.** `src/hive/prototype_learning.py` (clean vs HEAD; unchanged since `dc8cc2d`):
  - line 457 records `executed_subsequent_procedure` from the manifest that actually ran.
  - lines 460–463 reset only the future selection to `baseline_v1` when an accepted experimental procedure fails the subsequent task.
  - lines 473–475 report `selected_procedure_for_future` and `executed_subsequent_procedure` separately.
  - `subsequent_task_id` uses the executed manifest's id.
  - The report no longer implies that baseline produced the subsequent result.
- **This demo:** the branch was not reached (candidate = baseline_v1). The receipt shows executed = for_future = baseline_v1, which is accurate.
- **Test coverage: PENDING.** `tests/test_prototype_learning.py:76` asserts only the equal case (`executed == for_future == baseline_v1`). No regression drives the diverging branch: recovery wins the comparison, then fails the subsequent task. That branch should report executed `labels_json_recovery_v1` and future `baseline_v1`, with reason "experimental procedure failed the separately approved subsequent mission".
- Nit: the legacy key `selected_procedure` still appears, duplicating `selected_procedure_for_future`. Readers may take it to be the procedure that ran.
- Other prior findings were not re-examined beyond the replay. My replay did exercise finding 5's recomputed-verdict check, and every saved verdict matched.

## R10 — Independent read-only replay: PASS
- **Command source:** the generated runbook `.hive/prototype-v04-final-inputs/runbook.md` lines 34–38 (`data`, `mission run` ×2, `learn`), plus `status`. REPORT.md does not give the command.
- **Pre-run zero-call check:**
  - The replay must run on the exact source, because mission identity binds `code_version()`. The working tree has uncommitted edits to `adapters/ollama.py` (another worker), so I ran `dc8cc2d:src/hive` extracted to scratch, with hash verified.
  - Static path: terminal VERIFIED/FAILED missions go to `_replay_job` and `inspect_evidence`, then the verdict is recomputed. No `run_one`.
  - Hard backstop in `build/v04x/A_guarded_replay.py`: `socket.connect`, `connect_ex`, `create_connection` and `getaddrinfo` raise; `OllamaAdapter.generate` raises; every subprocess is logged.
- **Precaution:** I backed up the store to scratch first and took a 92-file sha256 manifest.
- **Result:**
  - All 5 commands exited 0, with **0 socket attempts and 0 model attempts**.
  - Subprocesses were only local `git` reads (`rev-parse`, `archive`, `ls-tree`, `show`, `cat-file` on the pinned python snapshot commit `51bae909…`). No Docker.
  - Outputs X1–X4 are semantically **equal to R1–R4**. Status shows 5/73/7, BLOCKED 6, REJECTED 1.
  - Store after the replay: jobs 7=7, events 35=35, kv 26=26, all rows equal. `artifacts/` and `output/` are byte-identical. Only SQLite page and WAL housekeeping bytes changed (`hive.sqlite3` now `c60cad20…`; pre-run `14e43604…`).
- Receipts: `build/v04x/A_replay_receipts.json`.

## L — Operational release label
- **Published criteria:**
  - `docs/OPERATIONAL_PROTOTYPE.md:59`: never `OPERATIONAL_PROTOTYPE_DEMONSTRATED` "until that authorization and actual measured model receipts exist".
  - `build/prototype-v04/public/unresolved-blockers.json` `LIVE_AUTHORIZATION`:
    - requires "Ian approval of the exact prepared finite local-model allocation"
    - pending work: authorized classification; model-backed combined mission; live candidate comparison and subsequent distinct task; fresh-process real-model receipt replay
  - `release-decision.json` gates O1–O10. Only O5 was BLOCKED; O2, O6, O7 and O8 had live parts pending.
  - Directive §2A: relabel only after independent review.
- **Check against evidence:**
  - Authorized classification: PASS (R1, R5).
  - Model-backed combined mission: PASS (R5).
  - Live comparison and subsequent distinct task executed: PASS. The criterion is execution with receipts, not success. The subsequent task failed and stays failed (R6, R7).
  - Fresh-process real-model replay: PASS, independently reproduced (R8, R10).
  - O5 live dispatch with receipts: PASS. O6 live model/prompt receipt: PASS (prompt sha `67d37b8a…`, digest, raw output). O2 live classification: PASS.
  - Exact prepared allocation: PASS (R3).
  - Independent review: this document, with no FAIL items.
  - **Ian's approval as owner:** PENDING (R3b). It rests on an agent-saved file and an unpreserved chat.
- **Conclusion: PENDING.**
  - Every receipt-based criterion passes. When Ian confirms the approval hash in R3b, the label `OPERATIONAL_PROTOTYPE_DEMONSTRATED` is justified by the published criteria. I did not relabel anything; this slice is read-only.
  - The label must keep the limits: no beneficial learning (R1 UNPROVEN; the candidate equalled P0), live schema recovery not exercised, Level A NOT_ACCEPTED, Level B UNTESTED, no promotion, one wrong subsequent answer, sandbox enforcement unverified, and positionally confounded classification items.

## Evidence (SHA-256 at review time)
```
ca27a21f9a6c7b380a47bbe45325ebba3e47e9bb776deff5f7c4684fa296ed13  build/prototype-v04/live-demo-20261122/00-doctor.json
c1e8fb4c064e8215abd27274e62048ac02ad4fd806055bce44a3227cb9a2f4a1  build/prototype-v04/live-demo-20261122/01-data.json
259b23eda70f04af11f46232cc23537618b4d01b19e6da69a409fb9015a33267  build/prototype-v04/live-demo-20261122/02-python.json
77788f440d67694df1bf45d589be08ee161e3296bcead242586b7bb3715b7a71  build/prototype-v04/live-demo-20261122/03-combined.json
18f4ae3e6cb7b5ee320f82f22fa1f9674094db33c8b4e42697874280da81ca90  build/prototype-v04/live-demo-20261122/04-learn.json
ae87678628bf5e23265bfa7d90b622b517aca05daf24d5fd48ef8026f03ad835  build/prototype-v04/live-demo-20261122/05-status.json
3ed169cfb42620e1c09878984cedccdcb6cf8cde38554a1b52b97e3bb3d678d5  build/prototype-v04/live-demo-20261122/06-stop.json
eaa83df6614b3b2e073543f1f838394eadf69a86ee3d3c0cfd64e5d43abef65c  build/prototype-v04/live-demo-20261122/07-resume.json
1ca5c85ec800d3dd851d867935b11602ec38ab3af0bc7da98192226181276ef9  build/prototype-v04/live-demo-20261122/R1.json
9296a8b42eb48c72e50c1b1d5763381dc0fbee329ff5fba3eee34e1dde682155  build/prototype-v04/live-demo-20261122/R2.json
0d61cb1b52c31250746f0a7f78195129f2ff2b160e3c29a7612aad060e0556d5  build/prototype-v04/live-demo-20261122/R3.json
2ed8fe4eeeef0bafb78c95114b1f21d8cd5dfdec957469538c2b0940ffcf59ce  build/prototype-v04/live-demo-20261122/R4.json
bbc514b96b5504e249ce06f5b11135b256c73ffc7360d42a7db86f527cc44b64  build/prototype-v04/live-demo-20261122/REPORT.md
1b8b2c34036ba132c705b48930fc54408bec0b48bc7383efa0b1b124c25f181b  build/prototype-v04/independent-review.md
d50981bb6d44d031cac8facdcc6a92701a65683bf7cab8db53150b27ab1f7a5a  .hive/prototype-v04-final-inputs/operator-approval.json
c80687ee74a9300800bb0a2b8196cf8970a55781cf027ec0d36b11a68a01864a  .hive/prototype-v04-final-inputs/operator-approval.proposed.json
a4b935624286931dea1c78c16d7a1681b379bb5ac2da01790763ac8813f18962  .hive/prototype-v04-final-inputs/runbook.md
2c75a34804006a7eb686a81b792d240cd4ec0033be4983978609d8aab634a833  .hive/prototype-v04-final-inputs/classification-learning-plan.json
a248aa8489a757e3066ec173db15d1d21d67a79a2011ab80addbd2342c62ce22  .hive/prototype-v04-final-inputs/inputs/development.json
2f04ee76b6e37117164dae188d500127621aeb0a806ef53c3fdd009e303b36de  .hive/prototype-v04-final-inputs/inputs/development-mission.json
79eed180f6eed942475965848e32b3d4cb984549e608bbb82f9744daf41b86a2  .hive/prototype-v04-final-inputs/inputs/comparison.json
bba27b25a6d3dc62cc3b3163f2bfc4840f3b357d0a43645b89d66618c0a3a07b  .hive/prototype-v04-final-inputs/inputs/comparison-mission.json
78945f5afd834bcf841924dbfd64a46066d86cb5bad2950e42ed3f41b7ce1b81  .hive/prototype-v04-final-inputs/inputs/comparison-extra.json
029a959fe33a7cdd5b58a2609865bf8260933c570eddbd9fc5ed4de8c06d8762  .hive/prototype-v04-final-inputs/inputs/comparison-extra-mission.json
f04622e94f379b2323a830e628f1762ddd4ba5885772ee98ecdaf2b6034015a5  .hive/prototype-v04-final-inputs/inputs/subsequent.json
e0550d958bfde1df4ff406e4e9cb5337ef1a993e8dedec2a0bd374783a611dc8  .hive/prototype-v04-final-inputs/inputs/subsequent-mission.json
d5a15e56b5a24dcc7229d89390d8a29039799d0c69e04400bec8f53d59c8d989  .hive/prototype-v04-final-inputs/inputs/private/subsequent-oracle.json
f70a17d09280565d481c6978367f352f4b7a4ec635fd43ee0522bc13eadff9ee  .hive/prototype-v04-final-inputs/inputs/model-combined-mission.json
332ec089f048089a4ab94a954261267cf24655ae82961b8f510f76ab12865e32  .hive/prototype-v04-final-inputs/inputs/python-label-standalone.json
c60cad208421c4add6f67bfca4e703b6c04c4535f73df8c2b62751ceac93ffd1  .hive/prototype-v04-final-inputs/live-store/hive.sqlite3  (post-replay bytes; logical rows unchanged)
1562e90cdb6898d9f38d2c8139d51a0bc342a87bafb342acecf73f3f7c3f8076  .hive/prototype-v04-final-inputs/live-store/artifacts/1562e90c….json  (development call)
89b9752b4cd1ba13a23679b54ed789c1f3cc79ed28a62890d1692587ace4dfea  .hive/prototype-v04-final-inputs/live-store/artifacts/89b9752b….json  (combined-data call)
cbf0629562239143f8ebf834390eb0fae6da6dde2e20d20288bb041fa8898207  .hive/prototype-v04-final-inputs/live-store/artifacts/cbf06295….json  (comparison call)
c54298302e5b9661907c48dce64d4db0f8e757b98d0d691b76e508990f9298cd  .hive/prototype-v04-final-inputs/live-store/artifacts/c5429830….json  (comparison-extra call)
ad303ddf5c482123103353beb875b3fbc1996b9ca70245e02d8f08bc62ee7924  .hive/prototype-v04-final-inputs/live-store/artifacts/ad303ddf….json  (subsequent call, FAILED)
2bd6e33648a6cca45014c4d82ec0a7e4319cffb72ff1d341acb11eac7576fe1d  .hive/prototype-v04-final-inputs/live-store/artifacts/2bd6e336….json  (terminal MISSION_STATE event)
47d9704f28c9bc15c467ab229ed7805ac1bec86d4be2bba5fae72025e2b2805d  build/prototype-v04/public/release-decision.json
e307bdd9808b138336b01fc8f1a0328ffdad6a8a7f9ef250dff4bc4d31c6bf5d  build/prototype-v04/public/unresolved-blockers.json
96cbc1da3827c218c70c977c2240945eb7ebbaa867bf59f5c2c9052b0167ac13  docs/OPERATIONAL_PROTOTYPE.md
556422ac343ff1b37cd5a2d4a6148f7528c5ef5ce7edf21efd2f2e0319302fba  docs/NEXT_BUILD_V04X_DIRECTIVE.md
735c500a14e9e5264ac2e5946a321bf9999cd2b4e6c014b0c2de035c2d67882e  src/hive/prototype_learning.py
12be7b0edb737a27bdc298ada10ede336784e0f9efe30653c004a26228fa9bb9  tests/test_prototype_learning.py
c85471e34408c97b9627d0283dfaca0c11254bb386eb7f642e19ee245996a06d  build/v04x/A_replay_receipts.json
c62c5edf3f420a9d19bde11ad2151b49e3a9e65bf53041c8250a9549931a1ab7  build/v04x/A_guarded_replay.py
```
Source identity: `dc8cc2d:src/hive` → `ef4eb92509af5d5330e90632d178b3cdadc3c11e62f308f58f808be6be625055` (LF). `59d9b5e:src/hive` → `b7f46eeeae1f1286f5ba49b4e4e55201dab34341a8c5aa399dc649be406a35d4`.

## Follow-ups (for the implementation worker, not done here)
1. Get Ian's one-line attestation of the approval hash (R3b), then relabel with the limits listed in L.
2. Add a regression for the diverging branch of finding 4 (R9).
3. Name the executed source commit in live-demo reports (R2).
4. Fix the classification sets: vary item order and label balance, and avoid lexical cues such as "require" (R7).
5. Exercise live schema recovery before claiming O7 live (R6).

SHA-256 of the body above this line (bytes 0..23807 of this file): ed5152087d2b8ed15d1aa28dc0c1e883948d23df982fa5fcc8dff808cd8a6b69
