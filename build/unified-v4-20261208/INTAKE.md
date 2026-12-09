# HIVE v4 - Consolidated Intake

**Artifact:** hive-v4-consolidated-intake (v1)  
**Generated (UTC):** 2026-12-08T10:16:25Z  
**Snapshot:** concurrent git snapshot - **NOT a coherent baseline** (50 modified tracked, 2259 untracked)  
**Workspace / branch / HEAD:** `C:/hive-work/cmp` / `build/prototype` / `561aa33f0887cd6b1d135939e04327a4ba83fd87`  
**Provider / model:** opencode / `deepseek-v4.1-flash-free` (free tier selected explicitly; no additional paid API spend)  
**Historical target only:** `https://mominc.online/hive/` - **not** authorization to publish or write.  
**Outputs owned by this intake:** `build/unified-v4-20261208/intake.json`, `build/unified-v4-20261208/INTAKE.md`.

> Every artifact below is **in-progress, not accepted**. No physical topology, OBS margin, or learning effect is measured or claimed.

## 1. Source presence (SHA-resolved)

### Present and SHA-verified
| Doc | SHA-256 (12) | Bytes | Notes |
|---|---|---|---|
| Unified Spec v4 | `5370f1e25375` | 61142 | Full SPEC; sections 0-10 read |
| Handoff Critique & Gap Amendment (CG) | `f8e132e06bb8` | 34926 | X01-X37, AX01-AX15 |
| Orchestrator Amendment **v3** | `fed88e67f5a1` | 65691 | H1 reads "Task-completion engine, evidence markers and starter Trials"; appends T34+ |
| Theme Slot Spec (TS) | `130516df786d` | 23856 | slots/positions source |
| Anatomy / Website Amendment (WA) | `86927c41113e` | 81634 | H3XC0RTEX display half |

Other packet docs present (not filed section 0.2 SHAs): Orchestrator Handoff `6800625d` (54820 B, Card K/B + lanes L0-L11), Build Plan (B) `b50c2a13` (72953 B), Onboarding (O) `4b790fc0` (39418 B), Equations (E) `08b87a97` (15455 B), Website/Demo Build Path `f86c3288` (40188 B), Intelligence Repository `b56268a7` (40560 B), Emergent Swarm `00757239` (27727 B), Hardware Research `0d636383` (56814 B), Competitive Acquisition `a8f91b65` (18457 B).

### Declared but ABSENT
| Doc | Expected SHA | Impact |
|---|---|---|
| **UA** Unified Architecture & Gap Audit | `9e31b839...` | T01-T16 already adopted by SPEC section 8; UA gap refs unavailable |
| **V2** Orchestrator Handoff v2 | `e29307a5...9f01` (per V3) | **T17-T18 have no filed definition**; fallback AX map applies; pull V2 in W01 |
| **FWBO** Final Website Build Order | unknown | Website display order (WEB section) unavailable |

> The packet "Orchestrator Handoff" is `6800625d`, **not** filed V2 `e29307a5`. It carries Card K/B and L0-L11 but must be treated as an earlier/substitute handoff, not V2.

## 2. Snapshot inventory and hashes

- Manifest: `C:/Users/ianmy/AppData/Local/Temp/opencode/hive-v4-hashes-20261208.txt`
- src/hive 266 files / 8,419,621 B; configs 32 / 54,751 B; schemas 3 / 19,534 B; pyproject 1 / 522 B
- **Total 302 files; COMBINED_SHA256 `7f8ec1c8aaab507700acdba810bebae835e21efd64e0a66846b4c190cc2457a6`**

### Reusable modules (inspected surface)
| Module | Bytes | SHA-256 (12) | Surface supports |
|---|---|---|---|
| task_control.py | 23377 | `eb8cb9a174ff` | U03/U06/U12 partial - facade only, runs nothing |
| learning_records.py | 32383 | `ca6d4b629dac` | U12/U15/U20 partial - immutable schema-v2 |
| learning_status.py | 16847 | `43a6d4bcf6d2` | U11/U12/U20 partial - read-only projection |
| capability_registry.py | 15438 | `4ab487522a7b` | U08/U13/U17 partial - signed admissions, not inventory |
| model_registry.py | 14548 | `7ef7bb9c27e5` | U08/U25 partial - loopback Ollama discovery |
| compositions.py | 73741 | `93c362842445` | U04/U15/U18 partial - versioned recipes |
| selection_pipeline.py | 40078 | `b66e5ea23df1` | U14/U23 partial - typed adapter, no promotion |

Existence-only (unread): `dispatch_gate.py`, `usage_ledger.py`, `governor.py`, `memory_store.py`, `sensing/`, `adapters/`, `scripts/hive_admission.py`.

### Absent / blocked
- `slots.yaml` (root and src/hive) - **absent**; no seat/slot alias table in `src/hive` -> U02 spec-only.
- `capability-inventory.json` (checkout docs/build/implementation/src/configs) - **absent** -> U16 blocked; public 48-row inventory exists only in website repo.
- The 48-row public inventory `hive/implementation/cohesive-20261206/capability-inventory.json` was **not re-fetched** (network forbidden).

## 3. Operator inputs - STALE evidence, not current state

`D:/HIVE-operator-inputs` (SHA-256 captured): BOM-docs-inventory.csv, configs-inventory.csv, DERIVED-defect-configs-inventory.csv, docs-inventory.csv, evaluator-inventory.csv, notes.txt ("not a supported input"), scripts-inventory.json, src-hive-inventory.csv.

Drift proof (same names, older generations):
- capability_registry.py **9698 B** (stale) vs **15438 B** (current)
- model_registry.py **1585 B** (stale) vs **14548 B** (current)
- docs-inventory lists a different docs tree (ADAPTIVE_V02.md, M1_PROTOCOL.md, brief.md 3815 B) than checkout `docs/`.

Private evaluator: `c3/m1/m2` fixtures + oracles exist; **contents NOT read** (existence only).

## 4. Namespace collisions

| # | Name | Type | Evidence |
|---|---|---|---|
| C1 | V2 handoff | SHA/identity mismatch | Filed V2 `e29307a5` vs packet `6800625d` |
| C2 | V3 file vs heading | title/hash mismatch | H1 = "Task-completion engine..." |
| C3 | T17/T18/T19 | test-ID collision | Prototype receipts vs v4 reservation; V3: "append to T01-T33; do not renumber" |
| C4 | capability/model registry | module version drift | 9698->15438 B; 1585->14548 B |
| C5 | capability-inventory.json | absent vs public | Only in website repo |
| C6 | docs tree | filename/lineage | Different doc set than checkout |
| C7 | duplicate attachments | duplication | V3 x2 (`fed88e67`); Intelligence Repository x2 (`b56268a7`) |

## 5. Tests and AX fallback

- **T01-T16:** UA section 8 adopted.
- **T17-T18:** V2-only; filed V2 absent -> **MISSING INPUT**, pull in W01. Prototype receipts (T17 PASS test, T18 PARTIAL, T19 PASS test+live) are *different definitions* (collision C3).
- **T19-T33:** V2; if unobtained, fallback **AX01->T19 ... AX15->T33** in order.
- **T34-T53:** appended by V3; no renumbering (T43 parallel integration, T50 context economics, ...).

Fallback map: AX01->T19, AX02->T20, AX03->T21, AX04->T22, AX05->T23, AX06->T24, AX07->T25, AX08->T26, AX09->T27, AX10->T28, AX11->T29, AX12->T30, AX13->T31, AX14->T32, AX15->T33.

## 6. U01-U27 dispositions (SPEC section 9)

Counts: implemented_partial 18 - planned_spec_only 4 - schedule_only 1 - blocked_missing_input 1 - present_unverified 2 - unknown 1.

| ID | Theme | Disposition | Key evidence / gap |
|---|---|---|---|
| U01 | Bootstrap (budget/provider/index/merge/topology) | implemented_partial | dispatch_gate/usage_ledger present; no source index/topology record |
| U02 | Identity and object model | planned_spec_only | no slots.yaml; no alias table |
| U03 | Task contract, taxonomy, decomposition | implemented_partial | structured-task-v1.json; decomposition unverified |
| U04 | Recipe identity/fingerprints/requalification | implemented_partial | compositions + selection frozen specs |
| U05 | Zero-model operators first-class | planned_spec_only | none found |
| U06 | Durable effects/revisions/recovery | implemented_partial | task_control facade; prototype T17 PASS(test) |
| U07 | Dependency order | schedule_only | SPEC 7.1; no proof by design |
| U08 | Permissions/egress/sandbox/risk | implemented_partial | cap registry + loopback models + Docker probe (part) |
| U09 | Global halt/safe mode | unknown | not located (maybe governor.py) |
| U10 | Resource admission/protected/night | implemented_partial | Objective 10 in part |
| U11 | Telemetry/budgets/context economics | implemented_partial | T19 PASS; T50 unverified |
| U12 | Evidence markers/claims/dream boundary | implemented_partial | immutable records + read-only status; PA A0-A6 part |
| U13 | Verifier registry/calibration/independence | implemented_partial | verify_sig; private c3/m1/m2 exist; calibrator unverified |
| U14 | Selection/switching/exploration | implemented_partial | selection_pipeline |
| U15 | Baselines/trial/promotion integrity | implemented_partial | learning_records receipts + compositions |
| U16 | Capability coverage/product eval | blocked_missing_input | no capability-inventory.json |
| U17 | Catalog/acquisition/retirement | implemented_partial | registry admit/revoke/rollback + revocations config |
| U18 | Compositions and aggregation | implemented_partial | compositions.py |
| U19 | Memory lifecycle/forgetting/provenance invalidation | present_unverified | memory_store.py present; behavior unread |
| U20 | Observer loop/compounding/research | implemented_partial | read-only projection; Objective 06 part; no measured effect |
| U21 | Shell/world feed/onboarding | planned_spec_only | source doc only |
| U22 | Release/installer/Windows ops/repro | implemented_partial | pyproject + receipts; packaging unverified |
| U23 | Self-change policy/adaptation | implemented_partial | no-promotion; Objective 11 part |
| U24 | Retention/removal/MOM protection | planned_spec_only | DEC-28 referenced only |
| U25 | Weight foundry/adapter runtime | implemented_partial | Ollama discovery; Objective 09 fixture level; foundry unverified |
| U26 | Portability/devices/runtime delegation | implemented_partial | Objective 05 first half AX14 |
| U27 | Sensing/multimodal | present_unverified | sensing/ present; behavior unread |

## 7. Public projection contract (SPEC section 10)

Files: `hive/CURRENT_STATUS.json` (schema_version 1), `hive/CURRENT_RELEASE.json`, per-release `capability-inventory.json` (`hive-public-capability-inventory-v1`, 48 rows), new `hive/CURRENT_PROJECTION.json` (`hive-public-projection-v1`). Until W07c the website carries a seed: registry filled, every status `UNKNOWN`.

- Markers: OBS, VER, MEM, INF, HYP, SIM, DRM, DIS, UNK, REF
- Readiness: UNKNOWN, NOT_DISCOVERED, DISCOVERED, AVAILABLE, SMOKE_PASSED, TRIAL_READY, QUALIFIED_SCOPED, INCONCLUSIVE, BLOCKED, REJECTED, REVOKED
- ID forms: `slot:position:S01`, `slot:place:P01` (MEETING/Home), `slot:domain:D01` (MEDIA)
- Positions S01-S18 captured from SPEC 4.1; S19-S21 not observed (verify in W02).

## 8. Next actions (for the executor of this intake)

1. Obtain filed V2 (`e29307a5`) -> settle T17-T18 and retire fallback map; confirm whether packet `6800625d` is superseded v1.
2. Obtain UA (`9e31b839`) and FWBO for complete gap crosswalk + website display order.
3. Recover `capability-inventory.json` into the checkout to unblock U16 (do not fetch from network in this sub-agent).
4. Produce a real W00 topology record (no inferred machines/devices/OBS margin).
5. Keep MOM/character private brains out of scope; do not read evaluator-private `c3/m1/m2` contents.

**Constraints honoured:** no Store/evaluator/holdout/memory reads, no network or model calls, no runtime start, no nested agents, no broad drive scan, no git mutation.
