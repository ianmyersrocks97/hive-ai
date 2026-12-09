# Phase 0 — Freeze and baseline (Build Path rev 2, 2026-12-08)

Read-only pass. No code, git, model or file changes outside this folder. Source: `C:/hive-work/cmp`, `build/prototype` @ `561aa33` + 2,367 uncommitted entries (the accepted v4 runtime overlay).

| ID | Status | Output |
|---|---|---|
| P0-1 map plan onto code | done | `build-path-map.md`: 50 plan items → 2 exist (P1-1 queue, P1-2 checkpoint/resume), 21 partial, 27 missing. Ledger fields: 5 exist, 13 partial, 9 missing. The whole graduate / rehydrate / footprint system is missing. |
| P0-2 reconcile numbers | done from receipts, suites not re-run | `objectives-reconcile.md`: 1,779 and 280 both match but are different scopes and must not be added; 48 capabilities match; 7/12 matches (A1–A3, B1–B4; A4 failed; C1–C4 blocked), last measured 28 Nov. |
| P0-3 freeze MOM INC | not started | Needs: which footage/asset folders count as originals, and a private remote (HIVE repo has none). |
| P0-4 app inventory | done | `app-inventory.md`. **Endless Corgi is a web game (PWA), not an APK.** No shipped APK contains it (checked adhd-0.2.0 and moms-2048-reminder-0.8.0 on live main `d44fc71a`). Tub Flight = `arcade/tub-flight` in the site repo, shown as "Nitro Fuel". |
| P0-5 machine baseline | done except model timing | `machine-baseline.json`. C: NVMe 460 GiB, 29.5 free (6.4%). D: SATA HDD 931 GiB, 5.1 free (0.5%). RAM 64 GiB (17.5 free). GPU RTX 5070 Ti 16 GiB, 12.9 GiB already in use by another process, so model load/unload/tok/s timing was skipped. |
| P0-6 toolchain sizes | done | Android SDK `D:/Tools/Android` 23.4 GiB; Gradle 1.0; pnpm store 1.7; Docker WSL disk 13.5; JDK 0.3; Python envs `D:/envs` ≥4.5 (capped scan). Models: Wan2GP 56.4, LM Studio 38.3, `D:/models` 19.8, `D:/hf-cache` 19.7, ComfyUI 13.1. |
| P0-7 off-machine copy | needs founder decision | §12 option A / B / C. |
| P0-8 budgets.yaml | done, BLOCKED | `budgets.yaml`. Usable space after the 15% reserve is −39.6 GiB on C: and −134.6 GiB on D:, so every tier cap is 0 and W-9 would refuse every project. |

## Biggest space findings

1. **`D:\.git` ≈ 144 GiB** (5 Dec audit; 178k loose objects, 0 packs). `D:\` is a git repo whose only content is the empty root commit `f8bf8ba` (kept on purpose for scheduled tasks) plus two T3 checkpoint refs from 27 Nov. T3 checkpoints of the D:\ project snapshot the whole drive, and `D:\.gitignore` excludes almost nothing. 528 `tmp_obj_*` files (1.2 GiB) are half-written objects from writes that ran out of disk. Reclaim = drop the two 27 Nov checkpoint refs + prune, **and** ignore heavy folders so it does not refill. Measure again before deleting.
2. Re-downloadable models ≈ 147 GiB (Wan2GP, LM Studio, D:/models, hf-cache, ComfyUI). Plan §6.2 turns models out of rotation into pointer + scorecard, but MOM media pipelines use some of them.
3. `D:\myr5-work` 265 GiB and `D:\External Tools` 156 GiB (5 Dec audit) — old worktrees and tools; needs a per-folder review.
4. Three no-git whole-site copies on C: (`corgi-work/base`, `jump-work/base`, `adhd-work/base-goon`, ~7 GiB) — delete only after a diff against site main shows nothing unique.

## Gate P0

Not passed: P0-3 and P0-7 wait on founder input, and P0-8 shows the reserve is breached on both drives. Phase 1 code work can start in parallel (it does not need disk), but no Phase 3+ project can run until free space is above the reserve.
