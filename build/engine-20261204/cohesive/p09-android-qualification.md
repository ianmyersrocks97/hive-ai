# P09 lane D — Android qualification of sj-206f16fc3b21 and sj-ad0176f5abf1

Result: **BLOCKED / UNQUALIFIED. Both jobs remain AWAITING_CHECK.** No receipt is proposed. The exact APKs were never installed or launched, and no screenshot was taken or viewed.
Run 2026-12-06 ~16:00Z–17:00Z. Repo `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87` (dirty P08/P09 files as accepted). No repository or app source was changed. No job, outcome, model or service was touched.

## Bindings (read via `ReadOnlyStore('C:/hive-work/demo/c5d')`, closed explicitly)
| | sj-206f16fc3b21 | sj-ad0176f5abf1 |
|---|---|---|
| state | AWAITING_CHECK (reclassified from DELIVERED/VERIFIED 2026-11-29) | AWAITING_CHECK |
| contract_ref | artifacts/206f16fc…c81.json | artifacts/ad0176f5…cc8.json |
| evidence_ref | artifacts/c84b02ab…d19.json | artifacts/fba29f65…dae.json |
| repo / base | D:/Repos/mom-alarm-2048 @ 80eaa4bbc7e6e5b63879d9b60452b4d6eaced2a4 | same |
| base_patch | sj-10b4b5a5cc5b change.patch sha 8ff0c269…380 | same |
| change.patch sha256 | f933bc09…2bf (hash re-verified on disk) | 929acbe5…56c (re-verified) |
| delivered APK | D:/hive-source-jobs/sj-206f16fc3b21/deliver/preview/app-debug.apk, 18182491 B, sha256 6f956b93a76998147fc374f456571efbf1b816314cb2290e7cf1e1f512b574b9 (re-verified; matches Store binding) | …/sj-ad0176f5abf1/deliver/preview/app-debug.apk, 18182491 B, sha256 682d8af6ceb671587516dd0bf7c61b5754ff50f7ec80804171ba647a3b2bf46b (re-verified; matches Store binding AND the briefing) |
| check log | gradle PASS exit 0, 46.55 s, log sha 8d5e7494…fd0 | gradle PASS exit 0, 63.36 s, log sha 43ce7e8e…002 |
| patch effect | cutout inset as a local `val cutout`, `setPadding(24+cutout.left, 20+statusBar, 24+cutout.right, 20)` | same padding via two inline `getInsets(displayCutout()).left/.right`; top/bottom unchanged |
| contract visual | REQUIRED: landscape + cutout emulator capture, banner below status bar, tap target full height | REQUIRED: emulator banner inset + tap check. **Portrait lock kept; landscape/cutout is a development override, not a shipped phone defect.** Contract says so explicitly. |

Both APKs (aapt2 dump badging): `com.mominc.alarm2048` versionCode 8 / versionName 0.8.0, targetSdk 37, debuggable. Source manifest has `screenOrientation="portrait"` on the main activity.

## Banner trigger: exact blocker (independent of the emulator fault)
- The offer banner is drawn only from `ReleaseUpdater.onOffer`, which fires after `ReleaseLogic.verify(manifest, sig)` (ECDSA P-256, pinned public key) and `select(...)` returns an entry with `versionCode > installed` (8).
- The live manifest `https://mominc.online/apps/releases.json` (GET only, read-only) offers `com.mominc.alarm2048` versionCode **8**. Equal to the delivered APKs' versionCode 8, so no offer is made.
- Forcing an offer would need a manifest signed with the private key (not available and not to be used), a changed or rebuilt APK, or a temporary `showBanner` call. The brief forbids altering the APK and calling a debug build equivalent. The `checkUpdate`/`applyUpdate` JS bridge only reaches the same updater.
- So with the exact APKs and supported input the banner cannot be triggered on any device. Even a healthy emulator would give only a launch smoke and a portrait-lock check, not the banner/tap result. Next step for the parent: a decision on an authorized trigger (signed test manifest or a separately labelled debug probe build).

## Emulator state and what happened (retained failures)
Device: emulator-5554 `MYR5_Pixel_API35`, Android 15, 1080×2400@420, 4 GB guest RAM, headless, PID 37444 (`emulator.exe`) / 22272 (`qemu`). The Device panel was opened with `device_open`; the agent-device CLI was never used because no install succeeded.

Observed before any change (~16:00Z): guest up 5 d 19 h, guest load average 14–18, `mCurrentFocus = Application Not Responding: system`. The host log showed an earlier Watchdog kill of system_server on 12-05 10:17.

Prior install inventory (preserved; nothing replaced):
- `com.mominc.alarm2048` 0.8.0 / vc 8, DEBUGGABLE, signer a3af5639, codePath `/data/app/~~nIzpJ1rD8BbkL5gmJXGJSw==/com.mominc.alarm2048-UZBmas5zM89nBM2PUYwgbg==`, lastUpdateTime 2026-11-30 15:36:32. Pulled base.apk (18182491 B) sha256 `594922c47c73512c5ed7356e99fbd920bcf16ebc0a84ec238086cca886275f43`. It is **not** either delivered APK. The same size is coincidental.
- `com.mominc.hive.bannerprobe` vc 0, pulled base.apk sha256 `aef1ea66…b85` (12691 B). Untouched.
- App data (run-as, read-only listing): `shared_prefs/alarm2048v4.xml` 25295 B dated 2026-12-05 10:35, plus other prefs and WebView data. Listing in `C:/hive-work/p09-android/logs/prior-data-inventory.txt`. Also an `update-8.apk` in the cache.
- Backups in `C:/hive-work/p09-android/prior/`.

Native invocations (all `adb -s emulator-5554`, all with the prior install intact afterwards):
| UTC | command | result |
|---|---|---|
| 16:04:27 | `install -r` job 1 APK (26 s) | `cmd: Failure calling service package: Broken pipe` — system_server died during the install |
| 16:08:24 | same (0.7 s) | `Can't find service: package` |
| 16:12:52 | same (1.4 s) | NPE `StorageManager.getVolumes()` null — system server partly booted |
| 16:13:43 | same (65 s) | NPE `PackageManagerInternal.freeStorage` null |
| 16:32:16 | `adb reboot` (guest-only, my decision after ~28 min of observed restarts) | device **offline** for the rest of the run (≥26 min, `adb reconnect offline` did not help) |

system_server was killed by the Watchdog ("Blocked in handler on main thread" 62–85 s) at 08:08:43, 08:15:03, 08:19:51, 08:25:22, 08:30:50 local (= +8 h → UTC 16:08–16:30), a roughly 5-minute crash cycle after each boot. Logs: `logs/watchdog-kills.txt`, `logs/logcat-after-restart.txt`. Host cores/disk were not saturated (qemu ≈ 2 of 16 cores; disk latency < 1 ms; free host RAM ~11–12 GB). The guest is memory-tight (4 GB, swap used).

Causation: the first restart coincided with my first install attempt, but the device was already ANR-ing and had a prior Watchdog kill, so it was not proven to be caused by the install. The `adb reboot` is my action and is what left the device offline, whether or not the boot loop would have recovered on its own.

## Declared limits and deviations
- No UI interaction, no `agent-device` command, **no screenshot taken or viewed**, no banner, portrait interaction or landscape check performed.
- I read the emulator console auth token while trying to query the console. It was echoed once in the tool output (partially truncated). It is local-only for emulator-5554; consider rotating by restarting the emulator. I did not use it successfully.
- Restoration: no install ever succeeded, so the prior app version, signer, lastUpdateTime and data are as found (verified at 16:12 and 16:14Z, after the restarts but before the reboot). **After the reboot nothing could be re-verified: the device is offline.** The prior APK is backed up for a `-r` restore if ever needed.

## Resource accounting
- Hold `dk-bb2e4055a3ec` (coordinator, pid 21792, token 134410452943140077): RESERVED and token matched immediately before this write. This report is the only write under `build/engine-20261204/cohesive/p09-android-*`.
- My holds on the canonical Store: `dk-18469bc874f5` (op `p09-android-qualify-two-jobs`) — the wrapper was killed by the 30-minute background limit, so it is an **UNCERTAIN, owner-dead hold, left unreleased on purpose** (the emulator, a native writer under the AVD on D:, is still running). `dk-57b4231bf8aa` (op `…-two-jobs-b`) — released by wrapper with outcome `unknown`, so it is also UNCERTAIN and needs `confirm_released` with proof the emulator writer stopped. Demands for each: C:/hive-work/p09-android 128 MiB, C:/Users/ianmy/.agent-device 32 MiB, C:/Users/ianmy/.t3/userdata 64 MiB, D:/Tools/Android/avd/MYR5_Pixel_API35.avd 384 MiB.
- Scratch `C:/hive-work/p09-android` holds prior APK backups (~18 MB) and logs (~18.7 MB, mostly one logcat dump). Nothing was cleaned.

## Exact next blocker for the parent
1. Emulator emulator-5554 is `offline` after my guest reboot. Recovery means restarting the emulator process (PIDs 37444/22272) with the same command line (`-avd MYR5_Pixel_API35 -no-audio -no-window -no-metrics -gpu auto -no-boot-anim -port 5554 -camera-back/front imagefile:…`). I did not do it because it is a larger device-ownership action than authorized. The boot-loop cause (guest memory/Watchdog) also needs a decision, for example more guest RAM or a cold boot.
2. Banner trigger decision (see above). Without it the contract's REQUIRED visual check cannot be met even on a healthy device.
3. Confirm/release the two UNCERTAIN disk holds after the emulator writer is shown stopped or settled.
