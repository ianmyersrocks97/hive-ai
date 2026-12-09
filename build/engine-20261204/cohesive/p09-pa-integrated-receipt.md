# PA source integration — scoped engineering pass

The master integrated 12 runtime modules and 11 tests locally on `build/prototype` at `561aa33f0887cd6b1d135939e04327a4ba83fd87`. All 466 prior source/config/script/test/pyproject files are byte-identical. The new 489-file manifest is `p09-pa-integrated-source-manifest.json` (5de29dfdc336861bd3dfcb4a8050cc1c1b300d874f9781d76dead2ac53bef171).

**Validation:** 216 portable tests passed in a clean stage, followed by exact guarded reversal of both patches. The landed tree passed **280 tests** (216 portable + 64 existing integration tests), with no failures or skips. A fresh query-only process read all seven canonical comparisons; learning/checkpoint/control state was unchanged. All seven correctly return `unverified: source_manifest_binding_missing`, with no learning claim. The existing supervisor stayed paused and held, without a restart or checkpoint change.

The frozen independent review covers the unchanged runtime modules. Root found and fixed one test portability defect: the authority scan now reads the imported module files rather than a workspace-only `overlay` directory. Its assertions are unchanged. The original delivered patch and test are retained, as are the failed first stage, root harness import-inventory refusal, and initial smoke-harness refusal. The historical 280-pass run receipt remains FAILED for its separate smoke step; the later smoke receipt completes the evidence instead of relabelling it.

Evidence:
- Clean stage: `C:\hive-work\p09-checks\pa-root-stage-1796603377839470600\receipt.json` (SHA256 `33166998435e5e6e9c5d47466fa5b9ff2d2a30c8cd225b92dad8180f782dca64`).
- Landed tests: `C:\hive-work\p09-checks\pa-root-land-1796603531870009400\receipt.json` (SHA256 `ae115f981f0f3cb371ec0b6c37bbe8fa2810bbeb75e5f2198447ce149905f6f3`).
- Corrected fresh smoke: `C:\hive-work\p09-checks\pa-root-status-1796603774838553800\receipt.json` (SHA256 `4552c20af15614c61ab23a43e393d75e40590c32407f756df01a0dd0f4b7c281`).
- Full integration and closure readback: `p09-pa-integrated-receipt.json` (SHA256 `5226ae5e43e74f1d7c0631c09fb1061439883a6e618e8e43b69914251ba0bd62`).
- Frozen independent review: `C:\hive-work\amendment-20261206-bde864c5\receipts\pa09\FOLLOWUP_REVIEW.json`.

The six owner deliverables remain frozen in the amendment workspace. The registry retains 57 source records covering all **38 agenda IDs**. Twelve objectives, 48 capability rows and 15 principle dispositions retain their prior baseline. OBS run004 remains mechanically accepted and its useful source output remains rejected. The 1,779-test P12 result and clean source-layout stage remain historical evidence for their original bytes; they were not relabelled or broadly repeated.

| Package | Integrated scope | Still open |
|---|---|---|
| A0 | Parent pins and existing authority preserved | Recovery acceptance T-A0-01/02 |
| A1 | Record/preregistration, fixture and candidate-skill APIs | Physical incumbent, trusted registry wiring, measured B0–B3 and restart/reuse |
| A2 | Delta memory and collapse fixtures | Measured later-task learning and retention |
| A3 | Metadata/backend preflight | Physical binding, compatibility execution and G7 eligible data |
| A4 | Prediction/selector/mock-instrument fixtures | Curriculum, successive halving and measured yield |
| A5 | Receipt-qualified descendant lineage | Real descendants and L2 comparison |
| A6 | Research registry and query-only status reader | Production view wiring, hidden-result custody API and complete real bindings |

PA remains **OPEN/unmeasured**, with zero candidate evaluations. X3 v2 proves its five hostile fixture cases only; ledger-ordered commitments, strict output-flood containment, a trusted result interface and physical incumbent binding remain prerequisites. No hidden checker corpus or fixture Store was imported into c5d. A3/G7 and X4 real kill/rollback smoke remain open. Root's direct-child evidence includes kill-on-close containment; independent descendant enumeration and attributable allocation are unknown.

All five integration operation holds and all five PA holds are RELEASED, with recorded owners gone. The master hold is retained only through final handoff writes; the final canonical `resources/disk/dk-bb2e4055a3ec` record and `p09-pa-resource-closure.json` govern its subsequent closure. All 372 existing pyc files under src/scripts/tests are unchanged during this integration; historical writer attribution remains unknown.

Rollback is source-only: first check all 23 landed hashes against the new manifest, reverse `pa-root-portability.patch` with `--check`, then reverse the frozen `pa-additive.patch` with `--check`. Never reverse over changed later work. No canonical pointer rollback is needed for these inert additions. Next work follows the frozen `NEXT_ACTIONS.md`: custody and baseline prerequisites before any measured comparison.
