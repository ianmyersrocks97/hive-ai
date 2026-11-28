# Sealed real image holdout: spent, FAIL (28 Nov 2026, c5d)

- Candidate: `build/campaign-5d/image/candidate.py`, sha256 `0a3cf6a4ade8f9220899d22f07b9eebda410f7107a98d5aee28a4f9908ead345` (EXTERNAL_DEVELOPER, WO-04). It was frozen before the holdout ran.
- Gates passed before the holdout (campaign store `C:/hive-work/demo/c5d`, experiment `d-d13f1a103d4ba1b59c0f`):
  - CANDIDATE_PASSED: public dev 11/11 and generated hidden 24/24.
  - V-04 real development labels: 6/6 exact.
- Holdout: `evaluator/g2/real_holdout.py`, approval `1cb5a483…` (owner-approved, 47 pictures in 3 cases), container image `sha256:c3b522d2…`, contract limits.
- **Result: FAIL, 1 of 3 cases.** Receipt sha256 `417fd1a556009b827adf07a00333b2737222549430904bdacbe5ba7152c794cb` is kept in the c5d store under `real_holdout/receipt/image.asset-match/<candidate sha>`.
- The holdout is now consumed. The global `OPENINGS.jsonl` refuses any reopening for this capability and approval from any store.
- Consequences:
  - The candidate is not admitted, and `image.asset-match` v1 stays revoked.
  - Workflow C remains BLOCKED. The product gate for five capabilities and three workflows is unmet.
  - Per plan 5.2 and 7.1, this result must not feed back into a candidate. A repaired candidate needs a genuinely fresh, owner-approved sealed set under a new contract approval pin.
