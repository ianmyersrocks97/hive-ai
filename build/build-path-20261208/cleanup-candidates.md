# Cleanup candidates (8 Dec 2026, read-only scan, nothing deleted)

Free now: C: 27 GB (needs 69 GB for the 15% reserve, so 42 GB short). D: 127 GB (needs 140 GB, so 13 GB short).
Scan: full walk of C: and D: (54 min) except models, envs, caches, system folders. Per-worktree check: `git status` on all 102 registered worktrees.
"Clean" = no uncommitted or untracked files; removing a worktree keeps its commits in the main repo. Ignored build output (node_modules, dist) inside it goes with it.

## A. Old work trees and temp (no footage)

| # | What | Size | Drive | Call |
|---|---|---|---|---|
| 1 | `D:/myr5-work` orphan trees: 177 folders whose git dir was deleted (Sept–Oct MYR5 copies). Largest `world-expansion-1023` 52.7 GB | 184.4 GB | D: | Snapshot to private GitHub first (like `myr5-oct-worktrees`), then delete |
| 2 | `D:/myr5-work` clean worktrees: 30 (site, alarm repos) | 34.8 GB | D: | Safe now |
| 3 | `D:/myr5-work` plain copies: 52 scratch/serve/proof folders, no git | 15.1 GB | D: | Safe |
| 4 | `D:/myr5-work` worktrees with uncommitted work: coach-run-hud-1029 (18 files, 5 Dec), hand-buynow (13), lb-tv-apk (10), fuel-overload, moms-suite-simple, 5 with 1 file | 13.0 GB | D: | Keep, or snapshot then delete |
| 5 | Site copies on C: `adhd-work`, `jump-work`, `corgi-work` (3 clean worktrees + 7 serve/base copies) | 24.8 GB | C: | Safe |
| 6 | Little Boyfriend worktrees `C:/lbf-work` (9.6) + `D:/lbf-work` (3.5); keep `lb016` (live 0.16.0 base) and `site-0140` (22 uncommitted) | ~10 GB | C:+D: | Safe except those two |
| 7 | Temp test folders: `C:/t` 7.7, `C:/hive-work/tmp` 1.3, `D:/tmp` 10.4 (keeping `D:/tmp/test_runs-backup-p1b`, a Haunt evidence backup) | ~19 GB | C:+D: | Safe |
| 8 | MYR5 test evidence `D:/outputs/myr5-takeover-20261026` + `-20261027` (test SQLite DBs) | 22.7 GB | D: | Compress (audit measured ~9%), don't delete |
| 9 | Unity `Library` caches: `C:/haunt-work/native-p2/phone/Library` 6.8, `C:/AR-Party-Horror/phone/Library` 1.7 | 8.5 GB | C: | Safe; first Unity open rebuilds it (slow) |
| 10 | `D:/coach-simple`, `coach-merge`, `coach-live` (already on GitHub as `myr5-oct-worktrees`) | 4.3 GB | D: | Safe |
| 11 | Tools: `D:/Repos/modly` 18.6, `D:/Repos/MatrAIx-Persona-8B` 7.1 | 25.7 GB | D: | Your call |

Not listed (keep): HIVE stores and evidence in `C:/hive-work`, `D:/site-work/hive-v03-20261121` (HIVE site builds need its vault export), `D:/postiz` 42 GB (MOM posting tool's WSL disk), Unity Hub editor 26.6 GB, `C:/MOM-Campaign`, `C:/alarm-work/apk` + `rel-site` (alarm release bases).

## B. Non-MOM footage

| # | What | Size | Call |
|---|---|---|---|
| 12 | Test screen recordings inside old MYR5 trees | ~5 GB | Goes with 1–3 |
| 13 | `D:/MIcroMillionaire/temp_check` crop tests (3 files, 5 Oct) | 0.7 GB | Safe |

There is very little non-MOM footage on this PC.

## C. MOM Inc footage

| # | What | Size | Call |
|---|---|---|---|
| 14 | `D:/MOM Rig/social-ops/runs/2026-10-14`: one render run from Stream 01 (memes, emotion memes, affiliate ads, full cut; 113 clips over 50 MB) | 32.3 GB | Derived renders; candidate |
| 15 | `C:/Users/ianmy/Videos/VOD-Edits`: Nov long-form (`lf-*`) and longer-clip (`lc-*`) cuts; the TikTok batch was posted 27 Nov | 11.9 GB | Candidate if posted |
| 16 | `D:/MOM Rig/mom-videos/streams-to-post` (2 files, 10 Nov) | 4.2 GB | Candidate if posted |
| 17 | `D:/MIcroMillionaire/02 - Micro Millionaire/VOD Edits` + `Review/2026-08` (Aug–Oct, includes "MOM Intro") | 3.9 GB | Your call |
| 18 | Raw OBS recordings in `C:/Users/ianmy/Videos` (4, 11, 17 Nov) | 2.2 GB | Keep (originals) |

Frozen (P0-3 manifest, never deleted): `C:/dogs-work` 5.1 GB, `Approved Videos`, `Stream 01 - 2026-10-14`, the four `mom-ads*` folders, `assets`, `image-bank`, `script-corpus`, `face-candidates`, `voice-candidates`.

## Pick that reaches the reserve on both drives with no footage touched

1 (after GitHub snapshot), 2, 3, 5, 6, 7, 9, 10, 13. Frees about 240 GB on D: and 50 GB on C:.

## Outcome (Ian's picks, 8–9 Dec 2026)

Ian: 1 yes (snapshot then delete), 2 yes, 3 yes, 4 snapshot (then delete), 5 keep, 6 yes, 7 yes, 8 yes, 9 yes, 10 yes, 11 and all footage: leave.

- 1 + 4 (+3 LB trees with 1 dirty file): 190 trees snapshotted to private GitHub `ianmyersrocks97/myr5-trees-archive` (190 branches `tree/<drive>/<path>`, each tree's own .gitignore honoured, files > 50 MB listed in `_SNAPSHOT_INFO.txt`; secret scan 0 hits on 47.5k blobs). Every branch: GitHub sha == local sha == snapshot log. Live worktrees additionally checked file by file (CRLF-only differences confirmed via the repo's eol filter). Then all 190 deleted. Local bare copy: `D:/Archive/myr5-trees.git` (loose objects; can be gc'd or removed — GitHub holds it).
- 2, 3, 6, 7, 9, 10: deleted (safe_delete: links unlinked first, never followed; worktrees re-checked clean right before delete; processes checked). Kept: `lb016`, `site-0140`, LB evidence folders, `simple-e2e`, `D:/tmp` items newer than 3 days, `moms-*` (served live on :8801-8803), `test_runs-backup-p1*`, `starnet-home*`, loose plan/coordination files in `D:/myr5-work`.
- 8: `D:/outputs/myr5-takeover-20261026` + `-20261027` (22.7 GB) packed with `dedup_pack` to `D:/Archive/myr5-takeover-*` (1.6 + 1.2 GB), verified, then sources deleted. The 11 nested `.git` entries were worktree pointer files to a long-deleted repo; their exact text is kept in each pack's `index.json` `gitPointers`.
- Log: `cleanup-log.jsonl` (1,281 deleted, 90 already gone, 4 errors — 2 later retried OK; leftovers `D:/lbf-work/ascii-mosaic/site` and part of `D:/tmp/cf` are held open by another process).

Free space: C: 23 → 39 GB (8.5%; reserve needs 69, still 30 GB short because 5 was kept). D: 127 → 407 GB (43.7%; above the 15% reserve).

## Item 5 follow-up (Ian, 9 Dec 2026): plain copies deleted, checkouts kept

Every file in the 8 no-git whole-site copies was checked by content hash against the site repo `D:/MBS Pages` (as-is and LF-normalised): 0 unique files in each. Two stale localhost preview servers from the 26 Nov Coach Jump session (PID 29264 :8801 from `C:/jump-work/base`, PID 35468 :8802) were stopped by PID first. Deleted: `C:/adhd-work/{base-goon, serve-corgi1, serve-corgi2g, serve-goon, serve-web}`, `C:/jump-work/{base, serve}`, `C:/corgi-work/base` (17.8 GiB; rows in `cleanup-log.jsonl`). Kept: the 3 checkouts (`adhd-work/site-release`, `jump-work/menu`, `corgi-work/site`, all clean, branches on GitHub) and the small loose scripts/evidence. C: 46.5 -> 63.5 GB free (reserve 69, 5.5 short).
