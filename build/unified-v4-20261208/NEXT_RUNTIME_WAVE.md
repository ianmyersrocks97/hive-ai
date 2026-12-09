# Next Runtime Wave — U-row reconciliation and bounded jobs

Scoped research deliverable. No production, config, test, release, network, model, or Store change was made. This file is the only write.

## 0. Basis and snapshot caveat

- Workspace `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`.
- Dirty shared checkout (2347 entries; all of `build/unified-v4-20261208/` untracked). It is **not** a coherent baseline; hashes below pin what this document was written against.
- Concurrent integration is active (`pantheon_runtime.py`, `work_orders.py`, new `pantheon_operator_adapter.py`, `pantheon_policy.py`). Facts below reflect the files at the hashes listed; re-hash before acting.
- Spec SHA-256(12): Spec `5370f1e25375`, CG `f8e132e06bb8`, V3 `fed88e67f5a1`, TS `130516df786d`, WA `86927c41113e`.
- Evidence basis is source read + surface mapping + build reports. No capability is qualified, no calibrated acceptance was run, and no claim here is `implemented_verified`.

## 1. Source fingerprints (what conclusions rest on)

| File | Bytes | SHA-256 (full) |
|---|---|---|
| `src/hive/selection_pipeline.py` | 42134 | `edc68936a60f9c4dea60feee56bc5a45238a3d4400a90084843a1471675a3e00` |
| `src/hive/compositions.py` | 73741 | `93c362842445dd5d6676fd6842b46709981568c190b1396cccbb0529109b9eef` |
| `src/hive/work_orders.py` | 73820 | `401b0bbf69ce019a244332286fab4c27b48f5005f50a9d43d1ea9d3fa7f1d34a` |
| `src/hive/pantheon_runtime.py` | 42643 | `17d497e034b529031fc3756854f7f2f90def523540345a5253b2277794e098e6` |
| `src/hive/pantheon_contracts.py` | 37161 | `602062b4c9e4d0900e88f5a832f04c131a9765f209f2586166e2f6d402035d2a` |
| `src/hive/slot_registry.py` | 31853 | `b540727bd8c4121f0f478ac4d814957c2fb15e3e9941e312ff2f76db17ec86fe` |
| `src/hive/pantheon_operators.py` | 48519 | `ade80c5f04ef597633ce105c6a8bb1adab3b283d20b880dcedceeff287c2c9d1` |
| `src/hive/pantheon_operator_adapter.py` | 12679 | `20441e6d2298875addba38365f0187d77efc57951e15fe2759fffca56647815e` |
| `src/hive/pantheon_policy.py` | 10741 | `d54fc1367161460a9d15cbe2a9dd72cfa5b803f5e4517fcdbd09ade59a76f045` |
| `src/hive/pantheon_verification.py` | 25836 | `1a1a3dda5ebe5f088a17b55fef3e3275847004b5f31ccb7fd3f27d861147b044` (**changed** vs VERIFICATION.md `95adbf4f…`) |
| `src/hive/pantheon_projection.py` | 22411 | `b906f1c7f3d980e32cf0b01b9838f43aac699dc557403679233b6b385e5405e5` |
| `src/hive/pantheon_catalog.py` | 23808 | `3bd7a7257035292dbe1964caa7845a9befddc636a63840b64aad8491c24a2a98` |
| `src/hive/pantheon_cli.py` | 14193 | `69274ab4c11421d0290cb3435dd7607aa5f231f82b976609b4c60d5234368bec` |
| `src/hive/task_control.py` | 23377 | `eb8cb9a174ff7df612a48549a8ea5544d8c885e496e64681f58ba7499bf03688` |
| `src/hive/learning_records.py` | 32383 | `ca6d4b629daca16a8d08a88085ca8b051d0b01552b7e0eca1107b7027c6d837d` |
| `src/hive/learning_status.py` | 16847 | `43a6d4bcf6d2255da1781014915bdcca99c0bc397735b906ac23b272772b2772` |
| `src/hive/task_packet.py` | 17233 | `23c9c8ea34f83a1104aa486128532ecdace54a516fc70281d42957e1ef8baafc` |
| `src/hive/capability_registry.py` | 15438 | `4ab487522a7bc6fd6679b23bc8ed99cd0d86334ad7eefdb61389be28f0f16214` |
| `src/hive/model_registry.py` | 14548 | `7ef7bb9c27e54c77a489ca98a2d930c16c018c25f080ec72187ce7ca5563171a` |
| `src/hive/resource_leases.py` | 101483 | `ad80a38b0fb108f1582f06e33c09b4aa91ef7fee1016c1a47a9dc70815e5a993` |
| `configs/slots.yaml` | 22245 | `b77cfc4787360f38c9a6478fef4fe044d8c30faf5ac0fc5b020a759aafdd61c1` |
| `configs/pantheon-capabilities.yaml` | 7530 | `97757a95443e49ae9a7f4a34ef0c690c91f3b48c6ecd50453fa392a3909ac6b4` |
| `configs/pantheon-verifiers.yaml` | 7473 | `18bc19a510a4511c0213abae70fcb5c009032f190803eb3427f9c630bc15db74` |
| `configs/pantheon-model-catalog.json` | 392069 | `91e50e59aec26c08c8bb4b37bf8881b0118977ba67584e808875bb8f4fd87850` |

Notes:
- `adapters.py` **does not exist**. The operator bridge is `pantheon_operator_adapter.py` (new, concurrent). Do not look for `adapters.py`/old `operator_adapter.py`.
- No test files exist yet for `pantheon_operator_adapter.py` or `pantheon_policy.py` (test list has `test_pantheon_operators.py`, `test_pantheon_runtime.py`, etc., but not these two). New tests are a real dependency.
- `public-evidence/implementation/cohesive-20261206/capability-inventory.json` (99144 B) and `.../CURRENT_STATUS.json` exist — the "missing inventory" input is recovered, but product qualification is not.

## 2. U01–U27 reconciliation (canonical enums)

Canonical: `implemented_verified | partial | planned | blocked | unknown`.
No row reaches `implemented_verified`: module tests are not row-level verification, and no capability has passed calibrated acceptance or a real held-out measurement. Tallies: **partial 21**, **planned 3**, **blocked 0**, **unknown 3**.

| U | Theme | Canonical | Basis (scoped evidence) | Not proven |
|---|---|---|---|---|
| U01 | Bootstrap (budget/provider/index/merge/topology) | partial | `dispatch_gate.py`, `usage_ledger.py`, `governor.py` present; routing/prior-summary/decide surfaces | no source index / topology record |
| U02 | Identity and object model | partial | `configs/slots.yaml` now exists; `slot_registry.py` + `test_slot_registry.py` | alias table / full object model not shown |
| U03 | Task contract, taxonomy, decomposition | partial | `pantheon_contracts.validate_task_contract`; `configs/pantheon-capabilities.yaml` | decomposition unverified |
| U04 | Recipe identity / fingerprints / requalification | partial | `pantheon_contracts.qualification_fingerprint`/`run_fingerprint`; `selection_pipeline.freeze/frozen`; `pantheon_runtime._fingerprints` | end-to-end requalification on real cases unrun |
| U05 | Zero-model operators first-class | partial | `pantheon_operators.py` (6 operators), `pantheon_operator_adapter.py`, `test_pantheon_operators.py` | adapter untested; not wired/qualified; capabilities UNKNOWN |
| U06 | Durable effects / revisions / recovery | partial | `task_control.py` facade; `work_orders.py`; reports cite prototype T17 PASS(test) | recovery by design unproven |
| U07 | Dependency order | planned | structural/schedule only per SPEC 7.1 | no proof by design |
| U08 | Permissions / egress / sandbox / risk | partial | `capability_registry.py`, loopback model discovery, Docker probe (part) | full sandbox/egress unverified |
| U09 | Global halt / safe mode | unknown | per-run `pantheon_runtime.halt/resume`; no global switch located in `dispatch_gate`/`governor`/`task_control` | global safe-mode unlocated |
| U10 | Resource admission / protected / night | partial | `resource_leases.py` (101 KB) present | admission policy end-to-end unverified |
| U11 | Telemetry / budgets / context economics | partial | `usage_ledger.py`; report cites T19 PASS, T50 unverified | T50 / real budgets unverified |
| U12 | Evidence markers / claims / dream boundary | partial | immutable `learning_records.py`; read-only `learning_status.py` | MOM anchor claims/auth gated |
| U13 | Verifier registry / calibration / independence | partial | `pantheon_verification.py` + `configs/pantheon-verifiers.yaml`, `verify_sig` | calibration/independence unverified; hash changed |
| U14 | Selection / switching / exploration | partial | `selection_pipeline.py` `register_candidate/freeze/make_check/ingest/evaluate/decide/activate/revert` | not driven by fingerprinted real runs |
| U15 | Baselines / trial / promotion integrity | partial | `learning_records.py` receipts/episodes; `compositions.py` | no real trial/promotion run |
| U16 | Capability coverage / product eval | partial | inventory recovered in `public-evidence/.../capability-inventory.json`; catalog metadata | product qualification needs grants + calibrated acceptance |
| U17 | Catalog / acquisition / retirement | partial | `capability_registry.py` `append/versions/record_revocation/revocations/rollback_target/find_duplicate` (admit via signed append); `pantheon_catalog.py` | acquisition/retirement unexecuted |
| U18 | Compositions and aggregation | partial | `compositions.py` `improve/rollback/choose/dispatch_research/observe/terminal`, reuse kinds | aggregation unverified |
| U19 | Memory lifecycle / forgetting / provenance | unknown | `memory_store.py` present (modified); behavior not read | behavior unproven |
| U20 | Observer loop / compounding / research | partial | `learning_status.project_status/status_from_root` read-only projection; `compositions.improve` | no measured effect |
| U21 | Shell / world feed / onboarding | planned | spec source only; guide states no onboarding | not started |
| U22 | Release / installer / Windows ops / repro | partial | `setup.py` build_py copies configs; packaged-config loader `hive.resources.config_path`; installed journey done | wheel stale (rebuild after freeze) |
| U23 | Self-change policy / adaptation | partial | no-promotion pipes (`pantheon_policy`, selection revert) | adaptation loop unverified |
| U24 | Retention / removal / MOM protection | planned | DEC-28 referenced only | real MOM anchor/auth out of scope |
| U25 | Weight foundry / adapter runtime | partial | `model_registry.py` `adapter_record/verify_*`; Ollama discovery; catalog metadata `installation:not_observed` | foundry/real load unverified |
| U26 | Portability / devices / runtime delegation | partial | `task_packet.py` `portable_problems/render_portable_text` | second-device adapter absent |
| U27 | Sensing / multimodal | unknown | `src/hive/sensing/{adapter,episode,schema}.py` present | behavior unread |

Disposition deltas vs INTAKE: U02 `planned→partial` (slots.yaml + slot_registry now present); U05 `planned→partial` (operators + adapter); U16 `blocked→partial` (inventory recovered, product eval still gated).

## 3. Reusable surfaces — do not rebuild

- Execution authority: `work_orders.py` (`manifest/tool_snapshot/current_snapshot/expand_tools/submit/inspect/next_runnable`) + `task_control.py` (`projection/pending/bind_surface/intent`). One Store owner; do not add a parallel scheduler or Store.
- Fingerprints / slot binding: `pantheon_runtime._fingerprints` (`PC.qualification_fingerprint` + `PC.run_fingerprint`, scope carries `tool_identity`), `execution_binding`, `inspect_bound`, `_mapping`, `support`; `pantheon_contracts.validate_recipe/qualification_fingerprint/run_fingerprint`; `slot_registry.py` topology/slot gating.
- Selection/promotion/rollback: `selection_pipeline.register_candidate/freeze/frozen/make_check/ingest/evaluate/decide/activate/revert/active/open_readonly`; `compositions.improve/_evaluate_challenger/rollback/choose/dispatch_research/observe/terminal` + `reuse_kind` (untried / parameterized_reuse / candidate_procedure_reuse / model_assisted_reuse).
- Learning evidence + read-only status: `learning_records.py` (put_record/get_record/put_guarded/restore_from/eligibility) and `learning_status.project_status/status_from_root`.
- Operators: `pantheon_operators.run_operator/list_tools/tool_metadata`; bridge `pantheon_operator_adapter.run/verify/operator_source/registry_document/ensure_registry`.
- Policy/effects: `pantheon_policy.gate/issue/evaluate/read_receipt/authority/limits`.
- Verification: `pantheon_verification` + `configs/pantheon-verifiers.yaml`; acceptance frozen in `pantheon_runtime._plan`.
- Catalog/registry: `pantheon_catalog` (metadata, `evaluate_fit→eligible:false`); `capability_registry` revocations/rollback/duplicate.
- Portability/packaging: `task_packet`; `setup.py` build_py + `hive.resources.config_path`.

Consequence: the U04/U14/U15/U18/U20 gap is **wiring**, not new machinery. The missing piece is a thin adapter that feeds a runtime execution binding (recipe + `qualification_fingerprint`/`run_fingerprint` + `_mapping`) into `selection_pipeline` as a candidate vs the active incumbent, records the outcome through the existing `compositions`/`learning_records` reuse path, and exposes it via `learning_status`. Anything that spawns its own scheduler, Store, or learning promoter violates SPEC §7.5.

## 4. Proposed bounded jobs

### Job A — Zero-model operator execution through the canonical path (finish concurrent work)
- Owner files: `pantheon_operator_adapter.py`, `pantheon_policy.py`, `pantheon_runtime.py`, `work_orders.py` (concurrent worker owns these).
- Reuse: `pantheon_operators.run_operator/list_tools`, `work_orders.tool_snapshot/current_snapshot/expand_tools/submit`, `_plan`/`_effects`/`_fingerprints`, `pantheon_policy.gate/issue`.
- Dependencies: `configs/pantheon-capabilities.yaml`, `configs/pantheon-verifiers.yaml`; test harness now absent for adapter/policy.
- Tests (new): operator adapter under canonical runner; S08 receipt issued-before-effect and `gate.ready` true only with current authenticated receipt; bound S05 acceptance; refusal paths (stale/unavailable tool, missing payload).
- Can establish: R0/R1 zero-model operator runs with real fingerprints + bound acceptance + S08 receipts, no model, no network.
- Cannot establish: any capability qualification; model recipes stay `model_unsupported`.

### Job B — Bridge runtime fingerprints/slot bindings into selection → promotion → rollback → reuse measurement (core gap)
- New file (thin, no scheduler): e.g. `src/hive/pantheon_selection_bridge.py`; touches `selection_pipeline.py` only through its public API. Do **not** edit `compositions.py` internals unless a public hook is missing.
- Reuse: `pantheon_runtime.support/execution_binding/_fingerprints/_mapping`; `pantheon_contracts.qualification_fingerprint/run_fingerprint`; `selection_pipeline.register_candidate/freeze/make_check/ingest/evaluate/decide/activate/revert`; `compositions.improve/rollback` + `reuse_kind`; `learning_records.put_record`; `learning_status.project_status`.
- Behavior: candidate = new recipe (fingerprinted); incumbent = active recipe; freeze the requirement with the qualification fingerprint + `_mapping`; evaluate on a frozen zero-model case set; decide/activate/revert through existing pipeline; record honest reuse_kind; expose read-only status.
- Dependencies: Job A (fingerprints must be real, receipts present). A later-unseen case set that is **independent of the frozen cases** (zero-model operator cases are grant-free; model cases need grants).
- Tests (new): candidate-vs-incumbent decision by fingerprint; revert restores prior active; reuse_kind never fabricated (`model_assisted_reuse` only with real model evidence); status is read-only and cannot claim overall readiness.
- Can establish: the requested connection — fingerprinted runtime executions drive selection/promotion/rollback with measured reuse on zero-model cases.
- Cannot establish: calibrated acceptance, model-assisted reuse, or any `implemented_verified` row (needs grants/holdouts).

### Job C — Catalog ↔ inventory ↔ capability-registry reconciliation (U16/U17/U25)
- Owner files: `pantheon_catalog.py`, `capability_registry.py`, `configs/pantheon-model-catalog.json`, `configs/pantheon-capabilities.yaml`.
- Reuse: catalog `evaluate_fit` (currently `eligible:false`, `installation:not_observed`); `capability_registry.find_duplicate/eligible_discovered/rollback_target/record_revocation/revocations`; `public-evidence/.../capability-inventory.json`.
- Tests (new): inventory↔catalog coverage join; duplicate detection; revocation/rollback target selection; explicit refusal to mark anything eligible or "installed" from metadata alone.
- Can establish: coverage/retirement bookkeeping over 338 model ids + recovered inventory, with honest `not_observed`.
- Cannot establish: installation, weight load, or product qualification (needs model grants + calibrated acceptance; private evaluator inputs forbidden).

### Job D — Freeze sources and refresh packaging/repro (U22)
- Owner files: `setup.py` (packaging owner), `tools/build_portable_wheel.py`, `tests/test_pantheon_packaging.py`.
- Reuse: `hive.resources.config_path` packaged-config loader; `hive pantheon verifier list|describe|status|verify`.
- Dependencies: run **after** A/B/C sources freeze (current wheel is stale).
- Tests: `python setup.py --quiet build_py --build-lib build/unified-v4-20261208/build-lib`; `python tools/build_portable_wheel.py`; disposable-venv install; config resolves from `hive/_data/`; verifier CLI journies.
- Can establish: reproducible build/install with pinned hashes.
- Cannot establish: any capability qualification (it only ships what exists).

## 5. Prerequisites and non-jobs (do not schedule as implementation)

- **Model grants required**: U13 calibration/independence, U16 product eval, U25 real foundry/weight load, U20 measured compounding, and the model-assisted half of Job B. Only the zero-model slice is grant-free.
- **Calibrated acceptance / real holdouts required**: any move toward `implemented_verified`; forbidden to touch private evaluator/holdout inputs.
- **Second device / adapter required**: U26 runtime delegation (no second-device adapter present).
- **Global safe mode**: U09 is `unknown` — first a read-only audit of `dispatch_gate`/`governor`/`task_control` to confirm no global halt before proposing a switch; do not invent one preemptively.
- **MOM constraints**: U12/U24 real MOM anchors and auth are out of scope/forbidden; keep MOM's private memory separate.
- **Never**: parallel scheduler/Store, learning self-promoter, network/model inference/download/load, commits, cleanup, publication, canonical Store `C:/hive-work/demo/c5d`, nested agents, character/agent memories.

## 6. Open risks

1. Concurrent changes to `pantheon_verification.py` (`95adbf…→1a1a3d…`) and the untested `pantheon_operator_adapter.py`/`pantheon_policy.py` can invalidate Job A/B assumptions; re-hash and re-run before binding.
2. Dirty checkout means "current" hashes are not a commit; any promotion evidence must bind to an exact snapshot (SPEC requires commit or immutable dirty-worktree snapshot).
3. `learning_status` describes one comparison and cannot establish overall readiness; no report may upgrade a U row on module tests alone.
