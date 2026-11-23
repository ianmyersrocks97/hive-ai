# Experiment exp-failpath-02b3e31 - REJECT

- Source: https://github.com/datasets/country-list @ `02b3e31c3eeb355933ae351d1e7c7cdd0e0e9b84` `data.csv`
- Frozen sha256 `07f1554a1c284ba927309ec02d5bdd1c3f14d30122b7c2c7c6c2813b94a76293`; blob `b8adfe384e6944a213afbd5c40a1ee2f64f801e4`
- Network calls: **1** (attempts 1); model dispatches: **0**
- Consumption unchanged: **True**; OODA chain ok: True (tail `dd1f99e188dfeb3c`)
- Receipt artifact: `artifacts/85fd6e10d37afac4b558e076607d23a316298e04f247ad63f3cf4a75e38a0f01.json`

## Diagnosis
- class `VERIFICATION_FAILED` (verification): ["1 cells match forbidden style \\((The|A|An)\\) (e.g. 'Bahamas (The)')"]
- retry: not retryable: terminal result
- proposed repair (NOT applied): {"cells_changed": 1, "note": "Data-only proposal. Not applied, not compared against baselines, not promoted; needs slice E review.", "preview_passes_frozen_checks": true, "rule": "lowercase matches of \\((The|A|An)\\)", "status": "PROPOSED_QUARANTINED_NOT_APPLIED"}

## Artifacts
- preflight_ref: `artifacts/e1e6345248c5c7f399205bac63f7d16dd9786552a822a909f73f4ae7e8c71290.json`
- observation_ref: `artifacts/3502a6b0961e8c5df984ffd9037d06656a5383f6e67afa5a687c12a5c0bdae3b.json`
- orientation_ref: `artifacts/f7a806c3f8defa93b6bc5a7d83fab0a232b29337b86a60563908282fb0a1d191.json`
- decision_ref: `artifacts/f11a74ed201de040139ffcc5aaaa799caa6ef24b4c4741faaa591af5ed7cf603.json`
- act_ref: `artifacts/57b8ee0baa564ce397ffef46695ae8b91efce022b696b0136b842f9158b476b1.json`
- verification_ref: `artifacts/e6498e86de869cd7f100b63bfc4cd10c787ab86e0c6a231332e52fce84086251.json`
- diagnosis_ref: `artifacts/71327c7368036bd460e592ebd5016bd5bbba920af659d5c4911bb9a9c49814f7.json`
