# P09 Android qualification on the recovered emulator (sj-206f16fc3b21, sj-ad0176f5abf1)

Run 2026-12-06 17:26Z–17:31Z. Repo `C:/hive-work/cmp`, `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87` (confirmed by the first command). No source edits, tool installs, downloads, paid calls, debug/rebuilt APKs or canonical job writes. Both jobs stay AWAITING_CHECK. **No job completion is claimed.**

## Holds (ReadOnlyStore, closed explicitly, before any write)
- `dk-bb2e4055a3ec` RESERVED, pid 21792, token 134410452943140077, live token matched.
- `dk-dca3584c5877` RESERVED, pid 35900, token 134410508573242662, live token matched.
- Neither was released. This report is the only write under `cohesive/p09-android-recovered-*`.

## Device
`emulator-5554` stayed `device`. `sys.boot_completed=1`, and `system_server` stayed pid 592 from before the first command to the last (uptime 591 s at the first check, 800 s at the last, so past the 10 min mark). Load was 0.05 then 2.19. No Watchdog restart was seen and I did not reboot, kill or restart anything.

## Exact APKs
| job | path | sha256 (on disk, matches Store binding) | installed `base.apk` sha256 after `install -r` |
|---|---|---|---|
| sj-206f16fc3b21 | D:/hive-source-jobs/sj-206f16fc3b21/deliver/preview/app-debug.apk | 6f956b93…b574b9 | identical (device-side `sha256sum`) |
| sj-ad0176f5abf1 | D:/hive-source-jobs/sj-ad0176f5abf1/deliver/preview/app-debug.apk | 682d8af6…bf46 | identical |

Both installs succeeded in about 1 s with `install -r` (same debug signer `a3af5639`, versionCode 8). Before installing, the current device APK was pulled and hashed: `594922c4…275f43`, equal to the retained prior APK `C:/hive-work/p09-android/prior/com.mominc.alarm2048.base.apk`. The duplicate pull was deleted.

## Per-case results
| case | job | result | evidence |
|---|---|---|---|
| Exact APK installs over existing data with `install -r` | both | PASS | `logs/install-job1.txt`, `install-job2.txt`; versionCode 8, signer a3af5639 kept |
| Launches to the main screen, no crash, system stable | both | PASS | `shots/job1-01-launch-portrait.png` (viewed; early frame, WebView still loading), `shots/job2-01-launch-portrait.png` (viewed; full UI) |
| Portrait lock holds | both | PASS | `requestedOrientation=SCREEN_ORIENTATION_PORTRAIT`; the display stayed ROTATION_0 at 1080×2400 after a landscape request (`shots/job1-02-landscape-request.png`, viewed, still portrait) |
| Banner inset below the status bar (contract visual) | both | **UNKNOWN** | The offer banner needs the signed manifest to offer versionCode > 8. The live signed manifest offers 8 and there is no signing key. Not forced, no `modifyAPK` or probe used. Not testable from these APKs. |
| Banner tap target is its full height | both | **UNKNOWN** | Same: no banner can appear. |
| Landscape + display-cutout capture (job 1, REQUIRED) | sj-206f16fc3b21 | **UNKNOWN** | The activity is portrait-locked, so landscape cannot be shown without changing the APK or manifest. I did not add a cutout overlay because there is no banner to look at. |
| Landscape/cutout runtime probe (job 2) | sj-ad0176f5abf1 | **UNKNOWN, intentional** | The contract calls it a development override only. The portrait lock is intended. |
| Signed update banner (versionCode > 8) | both | **UNKNOWN, cannot pass** | As stated in the task. |

Patch effects (setPadding with cutout insets) were checked only by the contract's gradle check in the job record. This run did not exercise them at runtime. Retained oddity: `agent-device orientation landscape-left` failed with `adb timed out after 1ms` and changed `user_rotation` to 1 and `accelerometer_rotation` to 0 anyway. I restored both (see below).

## Restoration (verified)
- App APK: original `594922c4…275f43` reinstalled with `install -r`; device `sha256sum` matches. versionCode 8, versionName 0.8.0, DEBUGGABLE, signer `a3af5639`. `lastUpdateTime` is now **2026-12-06 09:30:02** (it was 2026-11-30 15:36:32). This cannot be reverted by an install.
- Prefs: `alarm2048v4.xml` is rewritten by the app on every launch or install (same size 25295 B, different bytes). The backup copy taken at 09:27 was written back after the test (app stopped) and read back as sha256 `5061be80…f634`, equal to the backup. `alarm2048.xml` (`4ffb5451…`) and `extra_prefs.xml` (`8be33907…`) matched before and after. The pre-test backup is of the state after the parent's boot, not of any earlier state. "Preserved" therefore means "equal to the 09:27 backup", not the 12-05 original.
- I launched the restored original once for a screenshot (`shots/original-01-relaunch.png`, viewed), which let the app rewrite the prefs, so I force-stopped it and wrote the backup bytes back again (final read-back hashes above). The app is stopped and the launcher is in front.
- Other data (`app_webview`, `files`, `no_backup`) was not compared byte for byte. A full pre-test tar is at `backup/data-before.tar` (sha256 `af45565a…478250a`). `cache/` was not backed up (it holds an 18 MB `update/` dir) and was not touched deliberately.
- Device settings: `user_rotation` 0 and `accelerometer_rotation` 1, as found.
- agent-device sessions were closed; the emulator is left running for the parent.

## Resources and counts
- About 28 native calls (adb, `agent-device` CLI, python hold check), about 5 minutes of elapsed time. All commands ran in the repo or the admitted directories; no `.pyc` files were created.
- `C:/hive-work/p09-android` is 44.7 MB, of which this run added about 10 MB (`recovered-checks/`: backups 4.4 MB, 4 screenshots, 3 install logs), inside the 64 MiB hold.
- $0 added spend, no model or paid API calls. Native subscription tokens unknown.
- No instability seen; nothing needs the parent except the final stop, after the last writer.
