# Final regression and coverage audit

**PASS with coverage limits.** The completed broad run at frozen **`55cf9179cffb694008ba6fd8d14b28e5c4f2d81a`** has **2564 passed, 25 skipped, zero failures, zero errors, and two warnings**, in **3765.73 seconds (1:02:45)**. JUnit contains 2589 cases and agrees with the final console summary. Its recorded XML suite time is 3765.505 seconds. The reviewer inspected the completed log/XML without rerunning tests or polling the owning execution session for an exit code.

The frozen checkout is `C:/hive-verify-55cf917`; its actual HEAD matched the recorded revision and its tracked diff was empty. The invocation used fresh isolated `C:/hive-test-final-20261204`, disabled pytest cache writes, and copied no private evaluator partitions. Active source/report checkout is `C:/hive-work/cmp`, `build/prototype`, reviewed HEAD **`b52963284ca89f695fdaeaac1fe32ed2b3251ff3`**.

| Skipped coverage | Cases |
|---|---:|
| Windows symlink privileges unavailable | 4 |
| NLTK unavailable | 1 |
| Private evaluator area absent | 5 |
| Combined Docker/evaluator prerequisites unavailable | 2 |
| Real Docker tests not opted in | 10 |
| Live network container test not opted in | 1 |
| Paid NIM smoke not opted in | 1 |
| Local-model smoke not opted in | 1 |

The two warnings concern `record_property` compatibility with JUnit's `xunit2` format, from the body/header deadline tests. Both tests passed; these warnings are test-report format notices, not runtime failures. Skips are unexercised coverage, not passes. The complete skipped node IDs and reasons are retained in `final-regression-audit.json`; no private evaluator contents were opened.

## Exact revision boundary

The broad suite covers **`55cf917` only**. Subsequent changes were inspected separately:

| Later change | Focused evidence and disposition |
|---|---|
| `46d0bcd`: two explicit UTF-8 subprocess decodes | Independent exact-diff review and Unicode path/config regression: **1 passed** (`final-integration-utf8-disposition.xml`). Coordinator additionally reported the author's 60 targeted passes. Original P2 is closed. |
| `5ce05bb`: durable winning work-order claim history | Independent review and claim/pressure safety checks: **10 passed in 1.65s** (`claim-history-review-tests.xml`). Ownership and history commit atomically; losers add no event; recovery and terminal behavior remain preserved. History timestamps retain second-resolution wall-clock semantics. |
| `f6d40dc`, `b4d5fec`, `b529632`: report tool totals, schema and cache accounting | Independent root receipt at `b529632`: **8 passed in 0.44s** (`report-zero-independent-review.json`). Reviewed diff preserves null versus known subtotal, separates read/write cache fields and preserves explicit zero. An earlier seven-test subset is separately retained, not added to this result. |

The later workload-engine source through `5ce05bb` and report tool through `b529632` have targeted coverage. **No exact-`b529632` full-suite claim is supported.** Counts from these overlapping runs must not be summed into a campaign-wide test total.

## Original failed run remains preserved

The original frozen **`7ec6064`** result remains **2454 passed, 28 failed, 24 skipped, two warnings**, in 3889.40 console seconds. Its original XML/log were not rewritten. Matching its failed node IDs against the new full XML finds **27 now passed and one now skipped**: the integration harness lacks the complete Docker/evaluator prerequisites in the isolated checkout, so it is not a demonstrated integration pass there.

Both original G2 failure cases passed in the new full run. `g2-original-failure-diagnosis.md` still correctly classifies their cause as **CAUSE_UNRESOLVED**: the original evidence establishes a missing parent path during manifest output and a separate Git setup failure without the retained stderr needed to diagnose it. The new pass is a non-reproduction. Fresh unique temporary-directory isolation is a sensible precaution, not causal proof of either original failure or its repair. No G2 production patch is justified by that trace alone.

This lane performed read-only source/revision and existing test-evidence inspection, writing only `final-regression-audit.md/json`. It ran no tests or engine/API/model/service actions and made no canonical-store, evaluator-data or private-memory access. Final document links, native-body identity and post-drain campaign claims are deferred until the coordinator announces the documents ready; this audit does not pre-approve them.

## Final provenance addendum — f541db4

The final source candidate `f541db43b2422a005de516599699081af8d9ab01` also has a separately recorded independent coordinator check: **37 passed in 14.93s**, exit 0, zero skips/failures/errors (`source-provenance-final-review/result.json`, `tests.log`, `tests.xml`; XML suite time 14.905s). This reviewer inspected those artifacts without rerunning tests. The worker's 87-pass/1-skip and 65-pass/1-skip checks overlap that coverage and are not additive.

The recorded read-only projection of the old Ornith source job retains unknown provider identity for three old calls and reports Ornith as requested only. Its original serialized input and content-addressed canonical artifact still match the recorded hashes; no historical backfill is claimed. Separate provider gateway evidence establishes actual Ornith. Missing and partial future receipt identity must retain explicit coverage, rather than inferring provider identity from a request or hardcoded label.

**The broad-suite coverage boundary remains frozen `55cf917`, not final `f541db4`.** Later UTF-8, claim history, report-tool accounting and final provenance changes have the separate targeted coverage described here. The completed broad result and unresolved original G2 cause are unchanged. Final document integrity/link checks are recorded separately in `final-document-audit.md/json`.
