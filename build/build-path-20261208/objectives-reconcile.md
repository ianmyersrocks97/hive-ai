# Objectives and number reconcile (P0-2), from receipts only

## Identity
- Branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`.
- `git status --porcelain | wc -l` = **2,367** (FINAL_RUNTIME_HANDOFF.md observed 2,366; concurrent work). Working tree is the accepted source; HEAD alone does not identify it.
- No suites were re-run (disk/time constraint, per instructions).

## Carried-forward numbers

| Plan number | Receipt | Verdict |
|---|---|---|
| 1,779 tests passed | `build/engine-20261204/cohesive/p12-integrated-independent-review.md` and `.json`: "1,779 passed, 6 skipped, 8 deselected, 2 warnings in 748.15s", exit 0, 92 public files, 224 frozen hashes. Also `p09-p12-capability-delta-final.md`, public copy `build/unified-v4-20261208/public-evidence/updates/HIVE_Cohesive_Results_2026-12-06.md` | **match**, with caveat: affected-scope suite (92 files), 6 skips (symlink privilege), not the full suite |
| 280 tests passed | `build/engine-20261204/cohesive/p09-pa-integrated-receipt.json` (landed PA tree: 216 portable + 64 existing affected tests); `HIVE_Pantheon_Integration_2026-12-06.md:32` | **match**, with caveat: different source cutoff; that receipt also records a FAILED initial smoke-harness error (fixed by a separate corrected smoke). Both public docs say "do not sum": 1,779 + 280 is not one total |
| Newer counts (not in plan) | FINAL_RUNTIME_HANDOFF.md: core 182 passed (CORE_FINAL_RECHECK), E2E 4/4, selection repair 21, catalog 150, coverage repair 218, installed wheel 48 processes. Last full-suite number: 2056 passed / 0 failed / 7 skipped on S0 (`build/campaign-5d/BASELINE_S0.md`) | overlapping scopes; also not additive |
| 7 of 12 prototype objectives accepted | `build/prototype-final/PROTOTYPE_FINAL_REPORT.md` lines 94-99; `build/campaign-5d/BASELINE_S0.md:8`; `CAMPAIGN.json` (`7/12`); public `CURRENT_STATUS.json` PROTOFINAL "7 of 12 real goals accepted" | **match**, but note there are two different "twelve" lists (below); the 7/12 is the real-goals list, dated 27-28 Nov, not re-measured since |
| 48 capabilities | `C:/hive-work/publish-loop/hive/implementation/cohesive-20261206/capability-inventory.json`: `capability_rows` = 48, `principle_rows` 15, `objective_rows` 12, 3 conditional extensions. Public CURRENT_STATUS: "All 48 capabilities, 15 principles and 12 objectives retained" | **match** as a historical count; FINAL_RUNTIME_HANDOFF says all 48 associations are UNMAPPED to the new coverage view (26 capabilities + 11 system areas, all UNKNOWN/NONE) |

## List A: the 12 real goals (source of "7 of 12")

| Goal | What | Status | Evidence |
|---|---|---|---|
| A1 (2633d9b) | site link/reference check | accepted | `build/prototype-final/p5/A1.json`; report line 94 |
| A2 (0b3854a) | site link/reference check | accepted | `p5/A2.json`; line 95 |
| A3 (e3fcce6) | site link/reference check, new process | accepted | `p5/A3.json`; line 96 |
| A4 (fd6d09b, unseen) | site link/reference check | **open** (STEP_FAILED: learned `site.ref-extract` fails independent check) | `p5/A4.json`; `campaign-5d/a4/`; two local repair attempts both REJECTED (`campaign-5d/S1_EXTRACT_ATTEMPTS.md`) |
| B1-B4 | release diffs | accepted (4/4, 0 model calls) | `p5/B1-B4.json`; line 98 |
| C1-C4 | image asset matching | **open** (not run: `image.asset-match` never admitted; no candidate passed contract 2.0.0) | `campaign-5d/image/FAILURE_INVENTORY.md`; report line 99 |

Rerun in the c5d supervisor on 28 Nov: A1-A3, B1-B4 COMPLETE, A4 FAILED again (BASELINE_S0.md). No later receipt of a better score was found under build/.

## List B: the 12 numbered objectives (capability-inventory.json `objective_rows`)

Baseline cells accepted = 01-07 (also 7); none claims whole-objective completion now.

| # | Objective | Baseline | Current scoped status / evidence |
|---|---|---|---|
| 01 | baseline, storage, task | ACCEPTED_SCOPED | retained; source 49a6bbd, 122 affected checks + 2 CLI journeys |
| 02 | persistent recovery | ACCEPTED_SCOPED | same-Body/lost-ack recovery, `p02-acceptance-s...` in cohesive/ (see open note) |
| 03 | useful source/harnesses | ACCEPTED_SCOPED | Claude/OpenCode/Codex scopes; newer Qwen and OBS-overlapped GPT jobs failed |
| 04 | side tasks/control | ACCEPTED_SCOPED | `p04-acceptance-summary.json`; native T3 `/side` open |
| 05 | portable current context | ACCEPTED_SCOPED | `p05-acceptance-summary.json` |
| 06 | research to action | ACCEPTED_SCOPED | `p06` receipts |
| 07 | application families | ACCEPTED_SCOPED | `p07-acceptance-summary.json`; Android device/OpenGame limits |
| 08 | learning/arbitration | READY_NEXT | later ledger: ACCEPTED_SCOPED; ranker COLLECTING_DATA |
| 09 | trained specialist | DEPENDS | OPEN: fixture only, no useful specialist |
| 10 | workstation serving | DISCOVERY | partial: one CPU residency pass, one OBS capture |
| 11 | own improvement | DEPENDS | partial: controlled candidate SELECTED_AWAITING_ACTIVATION, no promotion |
| 12 | consolidation/release | DISCOVERY | OPEN: zero installed reclaim, wheel/full-runtime packaging |

## OPEN objectives about execution or recovery (join Phase 1 backlog)

1. **A4 STEP_FAILED**: execution of a real goal on an unseen release fails its independent check; both bounded local repairs rejected (A4 repro + 9 gained but 2 regressions).
2. **C1-C4 blocked**: image workflow cannot execute (no admitted matcher).
3. **Objective 02 persistent recovery**: accepted only scoped to the same healthy Blender Body; "other native effect families and topologies still need their own qualification" (inventory gap text); U06 general effect recovery unproven.
4. **Host-reboot recovery and continuous multi-hour stability**: not established (`ENGINE_BUILD_RESULT.md:354`, `docs/RUNTIME_RUNBOOK.md:12`).
5. **U09** safe drain / last-known-good / no-night semantics unverified; **U10** protected-workload and OBS margin unmeasured; **U22** clean release/second-device operation unproven.
6. Three selection P3 limits (spurious error after a legitimate commit, negative active-time deltas under concurrent runners, trusted-journal dependence) and no concurrent-process qualification.
7. Objective 11 (unattended recurrence/strict loader) and 12 (wheel/full-runtime packaging) also open but not execution/recovery strictly.
