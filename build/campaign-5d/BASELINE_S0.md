# S0 baseline (c5d), reconciled 28 Nov 2026

- S0 = tag `c5d-S0` at 9d87fef (code ee175b5), branch build/prototype. Store `C:/hive-work/demo/proto1` (sqlite sha256 14d93242…), with 4 valid capabilities (site.ref-check, site.release-diff, site.ref-extract, site.ref-resolve; image.asset-match v1 revoked).
- **Full suite on S0:** 2056 passed, 0 failed, 7 skipped (1:45:17, real Docker). It ran in worktree C:/hive-work/g1run with the shared .hive junction, basetemp D:/tmp/fs2. Log: `suite-S0b.log` (untracked).
  - It matches the recorded 2055/1/7 on 94558c2, plus the test fixed in ee175b5.
  - The skips are all opt-in or environment: symlinks are unavailable (2), nltk is not installed, plus live-network, live-NIM and live-model opt-ins.
- **First attempt (`suite-S0.log`) is void.** D: ran out of space (ENOSPC), giving 226 setup errors and 1 failure, all `No space left on device`. Cleanup is in `ops/cleanup-1.log`.
- **Original 12 goals on S0** (recorded, not rerun here): 7/12. A1–A3 and B1–B4 VERIFIED, A4 STEP_FAILED, C1–C4 blocked.
- **Rerun in the c5d supervisor** (store copy of S0, 28 Nov 10:19Z): A1–A3 and B1–B4 COMPLETE, A4 FAILED on the same ref-extract independent check.
