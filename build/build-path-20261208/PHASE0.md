# Phase 0 — Freeze and baseline (Build Path rev 2, 2026-12-08)

Read-only pass. No code, git, model or file changes outside this folder. Source: `C:/hive-work/cmp`, `build/prototype` @ `561aa33` + 2,367 uncommitted entries (the accepted v4 runtime overlay).

| ID | Status | Output |
|---|---|---|
| P0-1 map plan onto code | done | `build-path-map.md`: 50 plan items → 2 exist (P1-1 queue, P1-2 checkpoint/resume), 21 partial, 27 missing. Ledger fields: 5 exist, 13 partial, 9 missing. The whole graduate / rehydrate / footprint system is missing. |
| P0-2 reconcile numbers | done from receipts, suites not re-run | `objectives-reconcile.md`: 1,779 and 280 both match but are different scopes and must not be added; 48 capabilities match; 7/12 matches (A1–A3, B1–B4; A4 failed; C1–C4 blocked), last measured 28 Nov. |
| P0-3 freeze MOM INC | done (see Founder answers) | Freeze = MOM Inc only. Code: every MOM Inc repo now has a private GitHub remote with matching refs. Media originals: SHA-256 manifest `freeze-manifest-mom.jsonl`, 3,761 files / 13.54 GiB, 0 errors (12 MOM Rig original folders + C:/dogs-work; verify with `python scripts/freeze_manifest.py --verify <file>`). No read-only flag: live MOM pipelines share those folders; the write-fails guard moves to P1-3 (HIVE denies writes to frozen roots). |
| P0-4 app inventory | done | `app-inventory.md`. **Endless Corgi is a web game (PWA), not an APK.** No shipped APK contains it (checked adhd-0.2.0 and moms-2048-reminder-0.8.0 on live main `d44fc71a`). Tub Flight = `arcade/tub-flight` in the site repo, shown as "Nitro Fuel". |
| P0-5 machine baseline | done except model timing | `machine-baseline.json`. C: NVMe 460 GiB, 29.5 free (6.4%). D: SATA HDD 931 GiB, 5.1 free (0.5%). RAM 64 GiB (17.5 free). GPU RTX 5070 Ti 16 GiB, 12.9 GiB already in use by another process, so model load/unload/tok/s timing was skipped. |
| P0-6 toolchain sizes | done | Android SDK `D:/Tools/Android` 23.4 GiB; Gradle 1.0; pnpm store 1.7; Docker WSL disk 13.5; JDK 0.3; Python envs `D:/envs` ≥4.5 (capped scan). Models: Wan2GP 56.4, LM Studio 38.3, `D:/models` 19.8, `D:/hf-cache` 19.7, ComfyUI 13.1. |
| P0-7 off-machine copy | done for code | Private GitHub for all code (list below), push verified by `git ls-remote` ref match. No external drive. Footage has no off-machine copy by founder choice (not MOM Inc = not protected; source ideas live on his phone). |
| P0-8 budgets.yaml | done, BLOCKED | `budgets.yaml`. Usable space after the 15% reserve is −39.6 GiB on C: and −134.6 GiB on D:, so every tier cap is 0 and W-9 would refuse every project. |

## Biggest space findings

1. **`D:\.git` ≈ 144 GiB** (5 Dec audit; 178k loose objects, 0 packs). `D:\` is a git repo whose only content is the empty root commit `f8bf8ba` (kept on purpose for scheduled tasks) plus two T3 checkpoint refs from 27 Nov. T3 checkpoints of the D:\ project snapshot the whole drive, and `D:\.gitignore` excludes almost nothing. 528 `tmp_obj_*` files (1.2 GiB) are half-written objects from writes that ran out of disk. Reclaim = drop the two 27 Nov checkpoint refs + prune, **and** ignore heavy folders so it does not refill. Measure again before deleting.
2. Re-downloadable models ≈ 147 GiB (Wan2GP, LM Studio, D:/models, hf-cache, ComfyUI). Plan §6.2 turns models out of rotation into pointer + scorecard, but MOM media pipelines use some of them.
3. `D:\myr5-work` 265 GiB and `D:\External Tools` 156 GiB (5 Dec audit) — old worktrees and tools; needs a per-folder review.
4. Three no-git whole-site copies on C: (`corgi-work/base`, `jump-work/base`, `adhd-work/base-goon`, ~7 GiB) — delete only after a diff against site main shows nothing unique.

## Founder answers (Ian, 8 Dec 2026, evening)

1. **`D:\.git`**: go, on condition that no Haunt ("horror hunt") work is lost. Checked: both 27 Nov checkpoints (and every ref and reflog) point at the empty tree `4b825dc`, and there is no index, so the 176,168 loose objects (120.2 GiB + 1.2 GiB `tmp_obj` garbage, measured 8 Dec 16:51) were unreachable. `*` added to `D:/.git/info/exclude`, so T3 checkpoints of `D:\` are now empty (checkpoint at 17:15 confirmed empty tree). `git prune --expire=1.hour.ago` ran 114 min: `D:\.git` now 53 loose objects / 11 KiB, D: free 5.1 → 127 GB (13.6%; reserve needs 139.7, so 12.7 GB short). C: 27 GB free (needs ~42 GB more). The two empty refs were left in place (0 bytes, harmless).
2. **Off-machine copy**: code goes to private GitHub. Footage gets no copy; he is "not attached to any of the footage", except MOM Inc.
3. **HIVE in git**: yes. Committed `eecc176` on `build/prototype`, tag `v4-accepted-20261208` (matches `final-package-20261208-051816-coverage-fixed` source manifest 214/214; 17 differ only by line endings). Private remote `github.com/ianmyersrocks97/hive-ai`, 16 branches + 3 tags.
4. **Endless Corgi**: any app is fine ("one's a camera, one has gyroscopic action"). Keep Endless Corgi (he has the PWA installed), wrapped as an APK by HIVE, as the long-build project.
5. **Budget**: paid spend unlimited, gated: before any code is written, a reuse survey must show we copied as much existing code (ours + OSS) as possible. Phase 1+2 survey: `reuse-survey.md`.
6. **Freeze list**: MOM Inc only. Other footage is not protected (can be cleaned when space is needed).

Private GitHub repos made 8 Dec (all refs pushed, ref counts match local): `hive-ai`, `ar-party-horror` (+ `backup/wip-20261208` snapshot of 384 uncommitted entries, files ≤1 MB plus the game-decisions PDF; 9 GB of room scans/video stay local; release `p2-v8-32e0a10` APK), `little-boyfriend-live`, `mom-alarm-2048`, `bestiary-studio`, `hexgenie-city`, `our-tune`, `myr5-simple`, `ghost-trail`, `myr5-group-test`, `myr5-e2e`, `jarvis-mine`, `myr5-oct-worktrees` (snapshots of the orphan D:/coach-simple, coach-merge, coach-live MYR5 trees, whose git dir was lost). Not pushed: `hexgenie-city`, `ghost-trail` (contain `.github/workflows`; the gh token lacks `workflow` scope; founder runs `gh auth refresh -h github.com -s workflow`).

## Gate P0

Not passed: P0-3 and P0-7 wait on founder input, and P0-8 shows the reserve is breached on both drives. Phase 1 code work can start in parallel (it does not need disk), but no Phase 3+ project can run until free space is above the reserve.
