# MOM INC app inventory (P0-4, read-only)

Date: 2026-12-08. Method: file listings, `git -C` facts, Gradle/package/Unity files read as text, sizes from tracked files (git repos) or file walks (no-git snapshots). No builds, installs, network, git writes or deletes. "not run" = no build was executed.

Size columns: source = sum of tracked file sizes (git) or non-asset file sizes (no-git walk). Asset = png jpg webp gif mp3 m4a wav ogg mp4 webm glb gltf fbx. Rebuildable = node_modules, Library, build, .gradle, dist, .kotlin, Temp, obj, listed separately in the last column. Sizes are MB (1 MB = 1048576 bytes).

## A. Standalone apps and projects

| App | Repo / path (branch, HEAD, remote) | Platform | Build command | Built artifact | Source MB | Asset MB | Rebuildable MB | Tests |
|---|---|---|---|---|---|---|---|---|
| Endless Corgi (Corgi Endless) | site repo `D:/MBS Pages` origin/main `d44fc71a` apps/corgi (+ tools/check_corgi_endless.test.mjs); the C:/corgi-work/base snapshot was deleted 9 Dec. Site copy: D:/site-work/lbf-0130/apps/corgi (lbf-0.13.0, 9010be81, origin github MomInc-MBS/mominc-mbs.github.io) | PWA, not APK (apps.json `"type": "pwa"`) | none (static files). Packaging script: `tools/build_releases.mjs` (not run) | none found. No corgi APK in corgi-work/download or the site download folder. ADHD APK 0.2.0 (60 entries) contains no corgi files | 0.2 (site apps/corgi) | 0.2 | none | y: `node --test tools/check_corgi_endless.test.mjs` (file in corgi-work base; command follows AGENTS.md style, not run) |
| MOM Little Boyfriend APK (lb016) | C:/lbf-work/lb016 (w/lb016, 579d6d1, remote none) | APK (Gradle, versionName 0.16.0) | `gradlew.bat assembleRelease` (unsigned) or `gradlew.bat assembleDebug` (docs/BUILD.md). not run | dist/moms-little-boyfriend-live-0.16.0.apk, 2026-11-25, 96.8 MB | 176.7 | 168.8 | app/build 383.2; dist 92.3; .gradle 1.1 | y: `gradlew.bat testDebugUnitTest` (app/src/test). not run |
| Little Boyfriend Live repo | D:/Repos/little-boyfriend-live (w/memory-universe, c7d77f9, remote none) | APK (Gradle, same layout as lb016) | `gradlew assembleDebug` (inferred from lb016 docs, not verified in this repo). not run | dist/LittleBoyfriendLIVE-0.7.0 / 0.8.0 / 0.9.0-debug.apk, all 2026-11-24 (newest 0.9.0, 94.3 MB) | 71.7 | 65.1 | dist 529.7; app/build 411.9; .gradle 2.1 | not checked |
| Little Boyfriend PWA | D:/site-work/lbf-0130/little-boyfriend/app (also games/lilboyfriend stub) | PWA (static) | none. not run | none | 7.1 | 6.7 | none | not checked |
| MOM 2048 Reminder (alarm) APK | C:/alarm-work/apk (w/crt-apk, a51cd52, remote none) | APK (Gradle, versionName 0.7.0, com.mominc.alarm2048) | `gradlew.bat --no-daemon testDebugUnitTest assembleDebug` (docs/BUILD.md). not run | apk-0.8.0/moms-2048-reminder-0.8.0.apk, 2026-11-26, 18.5 MB; dist/moms-2048-reminder-0.7.0.apk, 2026-11-26, 18.5 MB | 15.1 | 13.6 | app/build 57.8; dist 52.3; .gradle 1.0 | y: `gradlew.bat testDebugUnitTest` plus `node test/board.test.mjs`. not run |
| MOM alarm art (web) | C:/alarm-work/art (w/mom3-art, 3d58142a, remote github) | web (static) | none. not run | none | 12.9 (8,991 tracked files) | 10.3 | none | n/a |
| ADHD APK | No separate ADHD source found. Snapshot C:/adhd-work/base-goon deleted 9 Dec (contents all in `D:/MBS Pages`); release checkout C:/adhd-work/site-release (w/adhd-release) | APK | not found (probably the alarm Gradle tree; unverified). not run | C:/corgi-work/base/download/alarm/adhd-0.2.0.apk, 2026-11-26, 9.3 MB; C:/adhd-work/mom-alarm-2048-0.1.0.apk, 2026-11-25, 8.9 MB | not separated (whole-site snapshot 2,180.0 incl. assets) | 526.6 (snapshot) | hive build dirs only, about 8 MB total | not checked |
| MOM Coach Jump | site repo `D:/MBS Pages` apps/jump; checkout C:/jump-work/menu (w/jump-menu); the C:/jump-work/base snapshot was deleted 9 Dec. Site copy: D:/site-work/lbf-0130/apps/jump; arcade/pyramid-jump | PWA (static) | none (sync helper `tools/sync_pyramid_jump.py`, not run) | none | 0.2 (site apps/jump) + 0.1 (arcade/pyramid-jump) | 0.2 | none | y: `tools/check_pyramid_jump_apps.test.mjs` (not run) |
| HAUNT P2 native (Unity) | C:/haunt-work/native-p2 (native/p2-recovery, d5ce628, remote none) | APK via Unity 2022.3.62f3 | `build-p2.cmd`: `Unity.exe -batchmode -quit -projectPath phone -buildTarget Android -executeMethod HorrorApkBuild.BuildP2`. not run | builds/haunt-p2-v8-32e0a10.apk, 2026-11-24, 36.8 MB (plus three other v8 APKs, same date) | 2.5 | 0.0 | host/node_modules 65.9; host/dist 0.7 | host/test folder present; command not verified |
| AR-Party-Horror (Unity repo) | C:/AR-Party-Horror (build/haunt-full-roster-20261121, a5c0a74, remote none) | Unity (phone/ProjectSettings) | Unity CLI as above; setup via `Check Haunt Setup.cmd`. not run | builds/android/haunt-p2-v8-32e0a10.apk, 2026-11-24, 36.8 MB; haunt-v5*.apk in same folder | 0.1 tracked (phone/ mostly untracked; phone non-cache walk 0.8). Whole repo not measured (timed out) | 0.0 | no Library/ in checkout | test_tsc.bat, test_benchmark_runner.py. not run |
| MYR5 web app (coach-app) | D:/Repos/coach-app (codex/material-redesign, f1b6b5d, github MomInc-MBS/coach-app) | web (Vite, package `myr5-coach`) | `npm run build` = `node scripts/build.mjs`. not run | dist/client/index.html is dated 2026-09-27 (stale, not current) | 330.0 (303.2 of it assets) | 303.2 | node_modules 634.1; dist 210.7 | y: `npm test` = `node --test tests/*.test.mjs`. not run |
| Dogs anchors (Swag Sniffer / Cortisol Corgi media) | C:/dogs-work (no git) | media and asset workspace, not a deployable app | none | none | 5,684.6 incl. assets (non-asset part about 90) | 5,594.7 | none | y: anchors-e2e/test_anchors.py. not run |

## B. Site-hosted folders (D:/site-work/lbf-0130, lbf-0.13.0 @ 9010be81, origin github MomInc-MBS/mominc-mbs.github.io)

Platform for all rows: web, static. Build: none. Built artifact: none. The worktree is one of 14 site worktrees; this one has the full tree. Its branch is older than main.

| Hosted folder | Name / role | Source MB | Asset MB | Rebuildable MB | Tests |
|---|---|---|---|---|---|
| apps/corgi | MOM's: Corgi Endless (PWA) | 0.2 | 0.2 | none | see A |
| apps/fuel | MOM's: Nitro Fuel (PWA wrapper; plays arcade/tub-flight) | 0.2 | 0.2 | none | not checked |
| apps/jump | MOM's: Coach Jump (PWA) | 0.2 | 0.2 | none | see A |
| apps/hand | MOM's: Hand Customizer (PWA) | 0.4 | 0.4 | none | not checked |
| apps/misinformation | MOM's: Misinformation Machine | 0.1 | 0.1 | none | not checked |
| arcade/tub-flight | Tub Flight engine (game.mjs, index.html, style.css, 4 files) | 0.0 | 0.0 | none | not checked |
| arcade/pyramid-jump | Pyramid Jump engine (9 files) | 0.1 | 0.0 | none | not checked |
| games/armie, games/corgi, games/djscratch, games/fuel, games/girlfriend, games/goon, games/lilboyfriend, games/sag | game entry stubs, 1 tracked file each (index.html) | 0.0 each | 0.0 each | none | not checked |
| little-boyfriend/app | Little Boyfriend PWA | 7.1 | 6.7 | none | not checked |
| gala | Gala (32 files) | 1.7 | 1.4 | none | not checked |
| handborne | Handborne (222 files) | 280.3 | 107.7 | none | not checked |
| haunt | Haunt inspection pages (25 files; includes tests/) | 0.0 | 0.0 | none | haunt/tests present |
| hive | HIVE (6,208 files) | 332.3 | 1.4 | about 8 (hive/implementation/*/build) | not checked |

School Hunt, 2048 and Corgi Workday were not mapped to a folder by name. Not verified.

## C. Tub Flight

Found. Live in the site repo at `arcade/tub-flight` (`game.mjs`, `index.html`, `style.css`, 4 tracked files). It is mounted by apps.json entry `id: "fuel"`, shown to users as "MOM's: Nitro Fuel" (`apps/fuel`). Copies also sit in the no-git snapshots: C:/corgi-work/base/arcade/tub-flight, C:/jump-work/base/arcade/tub-flight, C:/adhd-work/base-goon/arcade/tub-flight.

## D. Notes

- Endless Corgi is not an APK. It is a PWA. No corgi APK exists in any checked location.
- Three no-git snapshots (corgi-work/base, jump-work/base, adhd-work/base-goon) are whole-site copies of about 2.2 to 2.4 GB each. They are not per-app repos.
- The HAUNT Unity checkout (AR-Party-Horror/phone) is thin: about 0.8 MB, with no Library/. Its APKs are the only build evidence.
- Artifact presence is a proxy only. Nothing was built to confirm any build works.
- Apps found: 12 standalone rows (A) plus 13 site-hosted rows (B, grouped), counting games/ stubs as one row.

## E. Heaviest by total size (source + assets + rebuildable)

1. C:/dogs-work, about 5,685 MB (asset 5,595 MB). Media workspace, not an app.
2. C:/corgi-work/base, 2,424 MB. Whole-site snapshot copy.
3. C:/jump-work/base, 2,424 MB. Whole-site snapshot copy.

Largest real app repo: D:/Repos/coach-app, about 1,175 MB (330 source + 634 node_modules + 211 dist).
