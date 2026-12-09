# Final scope reconciliation — W00-A / W01-A

**Scope-reviewed, not accepted.** This report reconciles HIVE U01–U27 and the first-work-order (W00-A/W01-A) deliverables against the current checkout. It is a fresh-context, read-only review. **Package is HOLD**: `PACKAGE_FINAL.md` marks `final-package-20261208-1325` as historical, not final, because independent selection review found retained-report authentication/effort gaps; 42 fresh installed CLI processes passed the happy path but do not resolve those findings. **Selection is open/failing** (`SELECTION_RECHECK.md` P1/P2/P2-fixture). The parent is repairing bounded findings; source bridge/SP will change. Missing V2/UA/T17–T18 does **not** block this wave (see item 7). The FWBO website is a separate contract.

## Snapshot
- Repo: `C:/hive-work/cmp`
- HEAD: `561aa33f0887cd6b1d135939e04327a4ba83fd87`
- Branch: `build/prototype`
- Dirty entries: **2362** (honestly `dirty:true`; not clean release evidence)
- Inventory recovered at `build/unified-v4-20261208/public-evidence/implementation/cohesive-20261206/capability-inventory.json` (99144 B, sha256 `3924cfff…`). It is **absent** at the repo-root `public-evidence/...` path.

## Tally (canonical enums)
`implemented_verified` 0 · `partial` 21 · `planned` 3 · `blocked` 0 · `unknown` 3 · total 27.

No row qualifies as `implemented_verified`: qualification needs grants/calibrated acceptance/real holdouts, which are out of scope here. The tally matches the prior reconciliation, but two bases change materially (U02, U14/U15) — see *Changed conclusions*.

## §9 U01–U27 disposition
| U | Theme | Status | Evidence in current source | Residual requirement |
|---|---|---|---|---|
| U01 | Bootstrap (budget/provider/index/merge/topology) | partial | `dispatch_gate.py`, `usage_ledger.py`, `governor.py` | no source index / topology record |
| U02 | Identity and object model | partial | `configs/slots.yaml`; `slot_registry.py`; **alias table now exists** (`legacy_seat_aliases` + `invert_aliases`, T51) | full object model; store-wide record-ID→slot mapping + unmapped list |
| U03 | Task contract / taxonomy / decomposition | partial | `pantheon_contracts.validate_task_contract`; `configs/pantheon-capabilities.yaml` | decomposition unverified |
| U04 | Recipe identity / fingerprints / requalification | partial | `qualification_fingerprint`/`run_fingerprint`; `selection_pipeline.freeze/frozen`; `pantheon_runtime._fingerprints` | requalification unverified |
| U05 | Zero-model operators first-class | partial | `pantheon_operators.py` (6); bridge `pantheon_operator_adapter.py`; e2e pantheon-runtime 4/4 passed | not qualified; capabilities stay model_unsupported |
| U06 | Durable effects / revisions / recovery | partial | `task_control.py`; `work_orders.py`; prototype T17 PASS(test) | recovery-by-design unproven |
| U07 | Dependency order | planned | structural/schedule only (SPEC §7.1) | no proof by design |
| U08 | Permissions / egress / sandbox / risk | partial | `capability_registry.py`; loopback discovery; Docker probe (part) | full sandbox/egress unverified |
| U09 | Global halt / safe mode | unknown | **audited**: only per-run `pantheon_runtime.halt/resume`; no global switch in `dispatch_gate`/`governor`/`task_control` | global safe-mode not located; do not invent |
| U10 | Resource admission / protected / night | partial | `resource_leases.py` present | admission policy end-to-end unverified |
| U11 | Telemetry / budgets / context economics | partial | `usage_ledger.py`; report cites T19 PASS | T50 / real budgets unverified |
| U12 | Evidence markers / claims / dream boundary | partial | immutable `learning_records.py`; read-only `learning_status.py` | MOM anchor claims/auth gated (forbidden) |
| U13 | Verifier registry / calibration / independence | partial | `pantheon_verification.py` + `configs/pantheon-verifiers.yaml`, `verify_sig` | calibration/independence unverified |
| U14 | Selection / switching / exploration | partial | `pantheon_selection_bridge.py` + tests; `selection_pipeline` full API | **SELECTION_RECHECK P1/P2**: retained reports not re-authenticated at evaluate/activate (7 independent failures) |
| U15 | Baselines / trial / promotion integrity | partial | `learning_records` receipts/episodes; `compositions.py`; selection bridge | same retained-report auth gap blocks promotion integrity |
| U16 | Capability coverage / product eval | partial | inventory recovered (48/15/12); projection emits 26 C + 11 SYS rows (all UNKNOWN/NONE) | **no inventory↔catalog↔registry coverage join**; product eval gated |
| U17 | Catalog / acquisition / retirement | partial | `pantheon_catalog` (338 models, `evaluate_fit→eligible:false`); `capability_registry` revocations/rollback/duplicate | no coverage join; acquisition/retirement unexecuted |
| U18 | Compositions and aggregation | partial | `compositions.py` improve/rollback/choose/… + reuse_kind | aggregation unverified |
| U19 | Memory lifecycle / forgetting / provenance | unknown | `memory_store.py` present (modified) | behavior unproven |
| U20 | Observer loop / compounding / research | partial | `learning_status` read-only projection; `compositions.improve` | no measured effect |
| U21 | Shell / world feed / onboarding | planned | spec source only; guide states no onboarding | not started |
| U22 | Release / installer / Windows ops / repro | partial | `setup.py` build_py + `hive.resources.config_path`; installed journey done | wheel stale; final packaging pending |
| U23 | Self-change policy / adaptation | partial | no-promotion pipes (`pantheon_policy`, selection revert) | adaptation loop unverified |
| U24 | Retention / removal / MOM protection | planned | DEC-28 referenced only | real MOM anchor/auth out of scope |
| U25 | Weight foundry / adapter runtime | partial | `model_registry.py` adapter verify; catalog `installation:not_observed` | foundry/real load unverified |
| U26 | Portability / devices / runtime delegation | partial | `task_packet.py` portable render | second-device adapter absent |
| U27 | Sensing / multimodal | unknown | `src/hive/sensing/{adapter,episode,schema}.py` present | behavior unread |

## First-work-order (W00-A/W01-A) deliverable coverage
| # | Deliverable | Status | Evidence / gap |
|---|---|---|---|
| 1 | Source revision and dirty state | done | HEAD/branch/2362 dirty above |
| 2 | §9 table + supporting receipt; §7.5 confirmed/corrected | partial | this report + `NEXT_RUNTIME_WAVE.md`; evidence is source+tests, not calibrated receipts |
| 3 | Alias table seat/role/record→slot; unmapped listed | partial | `slot_registry.legacy_seat_aliases`+`invert_aliases` round-trip tested (T51); no store-wide record-ID mapping report / unmapped list |
| 4 | Collision report for ambiguous short IDs | partial | collision rejection implemented+tested at registry (`test_namespace_collisions_cannot_join`, `test_namespaced_slot_collisions_are_rejected_before_submission`); no generated code/log/receipt report |
| 5 | Coverage rows for 26 capabilities + 11 system areas (readiness + verifier/NONE) | partial | `pantheon_projection._registry`/`_empty_status` emits 26 C + 11 SYS rows, all `UNKNOWN`/`NONE`; no inventory/catalog join, no measured rows |
| 6 | Operator/verifier/fixture inventory; real machine topology; measured OBS margin | partial | operators/verifiers/fixtures + catalog `_machine_snapshot`/`_gpu_snapshot`; **measured OBS margin not found** → unknown |
| 7 | T17–T33 from V2, or AX01–AX15 take T19–T33 | confirmed rule | SPEC §8: T17–T18 need V2 (not supplied → open); T19–T33 fall back to AX01–AX15. V2 absence does not block this wave |
| 8 | First worktree assignments (W02, W02-A, fixture owners) | not found | no assignment artifact in build dir |

## §7.5 already-published rows (confirmed / corrected)
- Obj02 recovery/lost-ack → U06/T01: source present, not re-verified here → **partial**.
- Obj04 side tasks/control → W10/T02: `harness_bridge.py` present → **partial**.
- Obj05 portable context → W11/AX14 (first half): `task_packet.py` → **partial**.
- Obj06 research→action claim supersession → U20 part → **partial**.
- Obj09 fixture-level train/export/gated serve → W13/T15 fixture level → **partial**.
- Obj10 CPU residency + OBS capture → U10 part; `resource_leases.py` present, **measured OBS margin absent** → **partial/unknown**.
- Obj11 controlled candidate, no promotion → U23 part → **partial**.
- A0–A6 (records/fixtures/lineage/query-only projection) → U12/U15/W07c part → **partial**.
- Docker boundary probe, 5 hostile classes → U08 part; not re-verified this read → **partial**.

## Changed conclusions vs NEXT_RUNTIME_WAVE (with hashes)
1. **U02 basis corrected.** Prior: "alias table / full object model not shown". The alias table now **exists and is tested**: `slot_registry.legacy_seat_aliases` + `invert_aliases`, `tests/test_slot_registry.py:156-163` (T51 round-trip). U02 stays `partial`; the closed gap is the alias table, the open gap is the full object model + store-wide mapping report. `slot_registry.py` sha256 `b540727b…`.
2. **U14/U15 evidence updated (still partial, now with a concrete defect).** The selection bridge is implemented and tested (`src/hive/pantheon_selection_bridge.py`, sha256 `6f4ff022…`; `tests/test_pantheon_selection_bridge.py`, sha256 `1488545d…`), but `SELECTION_RECHECK.md` (sha256 `c608d401…`) reports **P1** (retained reports not re-authenticated at `_case_verdict`/`evaluate`/`activate`; output_ref/evaluator.sha256/check_refs substitutions all yield SELECTED) and **P2** (retained effort replaceable with +1000s). Existing suites 48 passed / 1 failed; independent 3 passed / 7 failed. So the bridge is not "not driven by real runs" anymore — it is driven, but promotion integrity is **defective**.
3. **U09 audit completed, still unknown.** No global halt/safe mode in `dispatch_gate`/`governor`/`task_control`; only per-run `pantheon_runtime.halt/resume`. Do not invent a switch.
4. **U16/U17/U25 evidence sharpened.** Inventory recovered and validated at 48/15/12; catalog has **338** model ids; `evaluate_fit` returns `eligible:false`, `installation:not_observed`. Projection produces 26 C + 11 SYS rows but **no coverage join** (see Job C).

## Job C — catalog ↔ inventory ↔ capability-registry reconciliation: **genuinely missing and useful**
- **What exists:** `pantheon_projection.py` (sha256 `b906f1c7…`) validates the inventory shape (`capability_rows`==48, ids A01–F48, `principle_rows`==15, `objective_rows`==12) and projects 26 C + 11 SYS rows as `UNKNOWN`/`NONE`. `pantheon_catalog.py` (sha256 `ecb814fa…`) holds 338 models with `evaluate_fit`/`read_installed_inventory`/`write_public_export`. `capability_registry.py` (sha256 `4ab48752…`) holds `find_duplicate`/`eligible_discovered`/`rollback_target`/`record_revocation`/`revocations`.
- **What is absent:** no function or test joins the 48-row inventory IDs to the 338 catalog model ids and the registry's revocation/rollback state. `PROJECTION.md` states the 48 inventory IDs (A01–F48) are **not** mapped to `hive:cap:C01–C26` and must not infer readiness; no generated coverage/retirement artifact exists. Grep found no coverage-join test (`test_pantheon_catalog.py` only does offline import/inventory read/export).
- **Smallest concrete reusable job (grant-free, read-only):** add a pure `coverage_rows()`/`reconcile()` in `pantheon_catalog.py` that joins (a) inventory `capability_rows` by ID, (b) catalog model ids, (c) `capability_registry.eligible_discovered/revocations`, emitting honest `not_observed` and **refusing** to mark eligible/installed from metadata; add `tests/test_pantheon_catalog_coverage.py`. Reuse `read_installed_inventory`/`evaluate_fit`, `find_duplicate`/`eligible_discovered`/`rollback_target`/`record_revocation`/`revocations`, and the inventory JSON. No new scheduler/Store, no network/model.
- **Cannot establish:** installation, weight load, or product qualification (needs grants + calibrated acceptance; private evaluator inputs forbidden).

## Pending / not in this report
- **Packaging: HOLD (historical, not final).** `PACKAGE_FINAL.md` (7621 B) preserves wheel `final-package-20261208-1325/wheel/hive_local-0.4.0.dev1-py3-none-any.whl`, sha256 `36877037…`; 179 packaged files / 183 ZIP RECORD entries checked; catalog 338 candidates, 1 conflict, evidence hints 120/218 all `not_observed`/ineligible; six operators executed in one job (`wo-fa9d40afd3f63ffa`); 42 fresh installed CLI processes passed the happy path. It is held because the repair supersedes the wheel: a corrected frozen source, new build directory, new wheel, and fresh installed acceptance are required before sign-off. No equivalence to repaired source is claimed.
- **Independent selection acceptance: OPEN / FAILING.** `SELECTION_RECHECK.md` (sha256 `c608d401…`) reports **P1** (retained report `output_ref`/`evaluator.sha256`/`check_refs` substitutions pass evaluate + fixture activation), **P2** (retained `effort.wall_s` inflation accepted), and **P2-fixture** (isolated installed-layout test omits a transitive `theme-packs` resource). Existing suites 48 passed / 1 failed; independent 3 passed / 7 failed. Not accepted.
- **Missing inputs:** V2 (T17–T18) and UA are not supplied; T19–T33 use the AX01–AX15 fallback (SPEC §8) so they do not block this wave. FWBO website is separate.
- **Hashes in this report are as-of-read.** `selection_pipeline.py` (`0eeff180…`) and `pantheon_selection_bridge.py` (`6f4ff022…`) are expected to change under the repair; re-hash before binding any promotion evidence.

## Actionable remaining jobs (smallest-first, grant-free unless noted)
1. **Repair selection retained-report integrity (P1/P2)** — owner `selection_pipeline.py` / `pantheon_selection_bridge.py`; re-authenticate each retained report against its own frozen arm/case/output/evaluator/check at `evaluate` and `activate`, and revalidate retained effort against canonical cumulative job totals. Keep historical reports immutable; return UNKNOWN/INCONCLUSIVE or refuse on mismatch. Then re-run the 7 independent cases and the existing suite.
2. **Fix P2-fixture installed-layout gap** — include the omitted transitive `theme-packs` resource in the isolated installed-layout test; re-run.
3. **Job C coverage join (U16/U17/U25)** — add pure `coverage_rows()`/`reconcile()` in `pantheon_catalog.py` joining inventory `capability_rows` (48) + 338 catalog model ids + `capability_registry.eligible_discovered/revocations`; emit honest `not_observed`; refuse eligibility/installation from metadata; add `tests/test_pantheon_catalog_coverage.py`. No scheduler/Store.
4. **Re-freeze packaging after repair (U22)** — new build dir + new wheel + fresh installed acceptance (re-run the 42-process happy path) against the repaired source; update wheel/source hashes. Do not reuse the historical wheel.
5. **W01-A artifacts still missing** — store-wide record-ID→slot mapping + unmapped list (item 3); generated collision report over code/logs/receipts (item 4); first worktree assignments for W02/W02-A/fixture owners (item 8).
6. **Gated (need grants/real env, not grant-free):** measured OBS margin (item 6); U13 calibration, U16 product eval, U25 real foundry/load, U20 measured compounding; T17–T18 from V2.
7. **U09** — global halt/safe mode remains `unknown`; audit confirmed no global switch. Propose a switch only after a decision, do not invent one.

## Source hashes (bind conclusions)
```
561aa33f0887cd6b1d135939e04327a4ba83fd87  HEAD
b906f1c7f3d980e32cf0b01b9838f43aac699dc557403679233b6b385e5405e5  src/hive/pantheon_projection.py
ecb814fa5ea36f10311e4997db99bf8d3a616e1f8ff800697a7994ea8af9e5fe  src/hive/pantheon_catalog.py
4ab487522a7bc6fd6679b23bc8ed99cd0d86334ad7eefdb61389be28f0f16214  src/hive/capability_registry.py
b540727bd8c4121f0f478ac4d814957c2fb15e3e9941e312ff2f76db17ec86fe  src/hive/slot_registry.py
602062b4c9e4d0900e88f5a832f04c131a9765f209f2586166e2f6d402035d2a  src/hive/pantheon_contracts.py
0eeff180442afbc1c73cf53dd4bf24a02b5c7cf43acc028cb443393fb8b2c6a9  src/hive/selection_pipeline.py
6f4ff0221290d27543751775ff48c8fc5b4c12b848e7476561f842606b2a02eb  src/hive/pantheon_selection_bridge.py
1488545d696792384493e90245d6bc589a19e7d201ce28491cdb8dbb47a4bc69  tests/test_pantheon_selection_bridge.py
8401c851e78fe9c2f0777a074035a4a2d07b47c8a02f10c1d9e9819411b03782  src/hive/pantheon_runtime.py
47725be7d83b7a8b789eae3fa1b7436610a8bb46e64b3f559a8da0d19bbd325c  src/hive/work_orders.py
ade80c5f04ef597633ce105c6a8bb1adab3b283d20b880dcedceeff287c2c9d1  src/hive/pantheon_operators.py
cd65f589e6d15401f42e888f8780eac4f0e82066a875b2cd680caff0171178fd  src/hive/pantheon_verification.py
6c732294e7251de84e8c24b80a3f5879b0a4ccb0578cb72cb204244c3016ec48  configs/pantheon-model-catalog.json
97757a95443e49ae9a7f4a34ef0c690c91f3b48c6ecd50453fa392a3909ac6b4  configs/pantheon-capabilities.yaml
3924cfff1f078aa4dac00575f54b21cce9ccfc89338d72f7e3dba28ce992c56b  build/unified-v4-20261208/public-evidence/implementation/cohesive-20261206/capability-inventory.json
c608d401ec6bac3651e49549423b643ce1ea822b1579009b059b8671dd333912  build/unified-v4-20261208/SELECTION_RECHECK.md
e9c713c7f71ee5c9a9f2ccb4a0139b3d3091a29e660a4d1468cf06031d24d21a  build/unified-v4-20261208/e2e-receipt-fix-20261208-1219/report.json
```

## Limits
Read-only review; no Store, tests, runtimes, network/model, commits, cleanup, publication, canonical `c5d`, or private/MOM/OBS/evaluator/agent memories. Module/unit tests alone do not qualify a U row. Current evidence binds to a dirty worktree snapshot, not a commit. This is scope reconciliation, not acceptance.
