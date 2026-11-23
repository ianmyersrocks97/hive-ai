# HIVE v0.4 first live local-model demo — 22 Nov 2026

Approval: `.hive/prototype-v04-final-inputs/operator-approval.json`, created on Ian's chat approval
(24 requests / 128 tokens each / 3,072 total, myr5-hold-local digest a45646…, one worker).

| Step | Result |
|---|---|
| doctor | exit 0, model + Docker healthy |
| development data mission | VERIFIED |
| Python label mission (Docker) | COMPLETED, patch VERIFIED |
| model-backed combined mission | COMPLETED; data, python, review, report all VERIFIED |
| classification learning | REJECTED: candidate identical to P0, quality tied, did not beat fixed team; P0 unchanged |
| subsequent distinct task | FAILED check_failed: model output shape-valid but wrong; caught by independent verifier |
| STOP / resume | exit 0 |
| fresh-process replay of all four | identical statuses, counters unchanged |

Store totals (live-store): **5 requests, 73 tokens, 7 cycles** of the 24/3,072 approval. Before and after replay: 5/73/7.

Gate reading: O5 now PASS (new authorized local dispatch with receipts). O1–O10 engineering gates all have evidence;
independent review of this run still pending before relabeling the release OPERATIONAL_PROTOTYPE_DEMONSTRATED.
Not shown: beneficial learning (R1), Level A (R2), any promotion.

## Ian's decisions, 22 Nov 2026 (chat)
- Decision 2: local-model calls approved (the small proposal above).
- PR #53: merge — merged at 4be88a8.
- Decision 4: compare regimes, then take pieces — confirmed.
- Decision 10: keep HIVE's own kernel — confirmed.
- Compounding budget: "max" — read as the full approved allocation per phase; anything beyond needs a new approval file.
- Public benchmark: "yes" — choice delegated to the overseer (must be attemptable by the local model).
- Name: no answer; kept as HIVE.

## Release label (23 Nov 2026)

**OPERATIONAL_PROTOTYPE_DEMONSTRATED**: independent review `build/v04x/A_LIVEDEMO_REVIEW.md` (no FAIL items) plus owner attestation `build/v04x/A_OWNER_ATTESTATION.md` (approval sha256 `d50981bb…`).
Limits stay attached: no beneficial learning (candidate equalled P0), live schema recovery not exercised, Level A NOT_ACCEPTED, Level B UNTESTED, no promotion, the subsequent answer stays FAILED, sandbox enforcement unverified, classification items positionally confounded.
