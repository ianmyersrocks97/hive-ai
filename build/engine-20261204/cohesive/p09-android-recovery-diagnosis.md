# P09 Android emulator recovery diagnosis (read-only)

Run 2026-12-06 ~17:00-17:20Z. Repo `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87` (matches expected). Nothing was launched, signalled, installed, closed, opened, rebooted or edited. The only writes are this file and its `.json` under hold `dk-bb2e4055a3ec`, which was verified RESERVED with pid 21792 live and start token `134410452943140077` (read through a closed `ReadOnlyStore('C:/hive-work/demo/c5d')`, and re-checked by process start time just before writing). The emulator console auth token was never read or echoed (existence of the file was only tested).

## 1. Premise correction: the device is not offline, the guest is still crash-looping
- `device_list` (read-only): host `local`, android available, one device `emulator-5554` "MYR5_Pixel_API35", `booted:true`. Nothing is open in the Device panel for this thread.
- `adb devices -l` at 17:04Z: `emulator-5554 device` (transport_id 10). So the earlier `offline` has cleared at the adb layer.
- Read-only guest probes at 17:04Z (adb shell getprop/cat only): `sys.boot_completed` empty, uptime 1808 s (~30 min, i.e. the guest did reboot after the 16:32Z `adb reboot`), load average 6.12, `pidof system_server` empty, `dumpsys package` -> `Can't find service: package`, zygote PID 400 preloading classes at 09:04:58 guest-local (a freshly restarted zygote, i.e. system_server died again), `ServiceManagerCppClient: Waited one second for activity`, `Unable to set property ctl.interface_start aidl/activity`. MemAvailable 3.46 GB of 4.01 GB, no swap configured.
- Conclusion: the guest is in the same ~5 minute Watchdog kill/restart cycle recorded in `p09-android/logs/watchdog-kills.txt`. It is online for adb but Android is not usable (no package service), so no install is possible and `device_list.booted:true` only means "adb state = device".
- Root cause of the Watchdog kills is still unproven (guest RAM 4096 MB, 5 d 19 h uptime before the first fault, 13.2 GB data overlay). Not diagnosed further to avoid touching the device.

## 2. Process tree (fresh pid / start tokens, FILETIME ticks as `Process.StartTime.ToFileTime()`)
| role | pid | parent | start token | UTC start |
|---|---|---|---|---|
| T3 Code (Beta) running expo-device-hub `cli.mjs --port 49255 --host 127.0.0.1 --hide-sidebar --hide-boot-device --platform android` | 28292 | 2532 | 134401198661776268 | 2026-11-25T22:37:46Z |
| `emulator.exe` launcher | 37444 | 28292 | 134405541362803076 | 2026-11-30T23:15:36Z |
| `qemu-system-x86_64-headless.exe` (owns console/adb ports 5554/5555) | 22272 | 37444 | 134405541363059455 | 2026-11-30T23:15:36Z |
| adb server | 12812 | 21996 | 134401116026814806 | 2026-11-25T20:20:02Z |
| hold owner `dk-bb2e4055a3ec` (python) | 21792 | 37592 | 134410452943140077 | 2026-12-06T15:41:34Z |

Note: values from `Get-CimInstance` differ from `Process.StartTime` only in the last digits (rounding); use the `Process.StartTime.ToFileTime()` form, which is the one that equals the Store token for 21792.

Exact current command (identical for launcher and qemu; no extra args, no `-wipe-data`, no snapshot flags):
`D:\Tools\Android\emulator\emulator.exe -avd MYR5_Pixel_API35 -no-audio -no-window -no-metrics -gpu auto -no-boot-anim -port 5554 -camera-back imagefile:C:\Users\ianmy\.cache\serve-emu\camera\emulator-5554-back.png -camera-front imagefile:C:\Users\ianmy\.cache\serve-emu\camera\emulator-5554-front.png`
(qemu variant uses `...\emulator\qemu\windows-x86_64\qemu-system-x86_64-headless.exe` with the same arguments.) Emulator package revision 37.2.13 (`D:\Tools\Android\emulator\source.properties`).

## 3. Authority: how the existing T3 lifecycle stops and starts it (primary installed source)
Source: `C:/Users/ianmy/.t3/tools/expo-device-hub/0.22.1/node_modules/expo-device-hub/dist/server/index.mjs` (hub 0.22.1, also `device_list` reports hub required/installed/running 0.22.1; agent-device 0.21.36).
- **Spawn** (`spawnEmulator`, ~L9364): `spawn(emulatorPath, buildEmulatorArgs(opts), {detached:true, stdio:"ignore"})`. Args (`buildEmulatorArgs`, ~L9340): `-avd <name> -no-audio -no-window -no-metrics -gpu auto -no-boot-anim -port <port>` + `cameraFeeds.launchArgs(serial)` (the two `-camera-*` imagefile args seen above) + optional `EXPO_DEVICE_HUB_EMULATOR_EXTRA_ARGS` from the hub's environment. This is byte-for-byte the live command, which proves the current emulator was started by this hub path (parent 28292).
- **Stop** (`shutdownAndroidHubDevice`, ~L10759): `adb -s <serial> emu kill` (`runAdbEmuKill`, ~L9782) then `waitForAdbOffline(serial, 30000 ms)`; failure text is `<serial> did not exit within 30s of the shutdown`. `adb emu` talks to the emulator console on port 5554 owned by qemu pid 22272 (verified listening), not to the guest's adbd, so it does not need a healthy or online guest. Console reply string in the qemu binary: `killing emulator, bye bye`.
- **Start** (`bootAndroidHubDevice`, ~L10857): `freeEmulatorPort()` takes the lowest even port in 5554..5682 not present in `adb devices`; seeds camera placeholders; spawns; then waits only for `waitForAdbOnline(serial, 180000 ms)` where "online" is `device.booted` from the adb device list. It never waits for `sys.boot_completed`.
- **HTTP routes** `/api/devices/shutdown` and `/api/devices/boot` (~L12511) call these functions and `refreshDeviceList()`. The hub runs with `--platform android` only; there is no single-device policy that would refuse the action.
- **Tool metadata** (`ToolSearch`): `device_list{hostId?}` read-only; `device_close{hostId,deviceId,shutdown?=false}` "Remove a device from this thread's Device panel. `shutdown=true` also turns it off"; `device_open{hostId,deviceId,platform?}` "Boots it if needed and shows it in the user's Device panel". I could not locate the T3 app code that maps `device_close(shutdown=true)` to `/api/devices/shutdown` (not in `app.asar` by string). Treat that mapping as inferred from the tool description plus the hub route, not proven.
- Not authorized and not needed: killing PIDs, `adb reboot`, `adb emu kill` by hand. The correct non-destructive authority is the T3 tool `device_close(shutdown=true)` -> hub -> `emu kill`.

## 4. Does shutdown save a 4 GiB RAM snapshot? (evidence and honest limit)
Facts on disk (`D:\Tools\Android\avd\MYR5_Pixel_API35.avd`):
- `quickbootChoice.ini`: `saveOnExit = true`. `config.ini`: `fastboot.forceFastBoot=yes`, `forceColdBoot=no`, `firstboot.saveToLocalSnapshot=yes`, `hw.ramSize=4096`, `hw.cpu.ncore=4`.
- `snapshots/default_boot/ram.img` = 4,295,032,832 B (4 GiB + 64 KiB), saved 2026-11-30 12:24:52. `ram.img.dirty` = 1 byte `0x31` ("1"), written 2026-11-30 15:15:36 (this emulator session's start). `snapshot.pb` 15:15:49, `snapshot.trace` = `load_succeeded`, `bootcompleted.ini` 15:15:49. So the current session loaded `default_boot` at 15:15 and its RAM is file-backed by `ram.img`, marked dirty.
- Disk: `userdata-qemu.img.qcow2` 13,200,850,944 B (last write 12/3 16:02), `cache.img.qcow2` 83 MB, `encryptionkey.img.qcow2` 3 MB, `snapshots/default_boot/textures.bin` 38 MB, `tmpAdbCmds` 155 MB. Data partition is on D: with 7.61 GiB free there.

What the qemu binary says (strings, `qemu-system-x86_64-headless.exe` 37.2.13): `Saving state on exit with session uptime %d ms`, `Not saving state: emulator hasn't finished booting.`, `Not saving state: emulator ran for just %d ms (<%d ms)`, `Not saving state: RAM not mapped as shared`, `Not saving state: current state does not support snapshotting. Reason: %s`, `Emulator failed to start. Deleting quickboot snapshot and performing a cold boot.`, `-no-snapshot-save`, `fastboot.forceColdBoot`.

Interpretation (partly inference, not proven by a run):
- `emu kill` on this AVD takes the save-on-exit path because `saveOnExit=true`. It will save only if the emulator considers itself booted. The guest never reaches `sys.boot_completed` now, so the "hasn't finished booting" guard may skip the save. But `bootcompleted.ini` exists from 15:15:49 and the guard may be a one-time latch for the process, so a save of the sick mid-boot guest cannot be ruled out.
- If it saves: RAM is already mapped from `ram.img` (4 GiB file exists), so the write is mostly in place, plus a qcow2 internal snapshot replacement in the userdata overlay and `textures.bin`. Expect roughly 0 to 4.3 GiB of growth on D worst case, and the old good `default_boot` would be overwritten by a broken-guest state (not deleted by us, but replaced). A later quickboot of that broken state would likely loop again.
- If it does not save: `ram.img.dirty` stays `1`, `default_boot` stays the 11/30 12:24 snapshot. A quickboot load of that older snapshot would be a stale restore that restores disk state from 12:24 as well (Quickboot snapshots carry RAM and disk), i.e. it could revert the 15:36 v0.8.0 install and the 12-05 `alarm2048v4.xml`. I did not verify whether the emulator rejects a snapshot whose `ram.img.dirty` is 1 (no readable string for it), so this is a real risk, not a certainty.
- Either way the safe target is a **cold boot of the existing userdata overlay**, not a quickboot load. The supported hub path cannot pass `-no-snapshot-load` (extra args come only from the hub process environment, which I cannot and must not change). Options are in section 6.
- Separately, the emulator itself can delete the quickboot snapshot on a failed start (string above). That is outside the root's control and conflicts with "no snapshot deletion" only if the emulator chooses it; flag it as residual risk and verify `snapshots/default_boot` after the restart.

## 5. Native write destinations and conservative admission
Volumes (Store volume ids from the hold records): C: `2321877076`, D: `889102292`. Free now: C: ~19.1 GiB, D: ~7.61 GiB. Disk admission rule (`src/hive/disk_admission.py`): admit iff need <= free - held - reserve, reserve = 512 MiB per volume, ACTIVE holds = RESERVED or UNCERTAIN.
Current holds on D from the p09 lane: `dk-18469bc874f5` (state in Store is still `RESERVED`, owner pid 33196 now dead -> effectively UNCERTAIN) and `dk-57b4231bf8aa` (`UNCERTAIN`, outcome `unknown`, released_at 1796576433.4) each 402,653,184 B on D, so 768 MiB held. D available for a new admission = 7.61 GiB - 0.75 GiB - 0.5 GiB ~ **6.3 GiB**. I did not confirm or release either hold; they stay UNCERTAIN until the native writer has exited (qemu 22272 is still live).

Native destinations for the recovery (root should reserve these under a new operation key):
| path | volume | why | suggested bytes |
|---|---|---|---|
| `D:\Tools\Android\avd\MYR5_Pixel_API35.avd` | D | stop-time snapshot save (`ram.img` in place, qcow2 internal snapshot, `textures.bin`, `snapshot.pb`) and cold-boot writes to `userdata-qemu.img.qcow2`, `cache.img.qcow2`, `*.ini`, `tmpAdbCmds` | **5 GiB** with `observe_growth=true` (4 GiB RAM-file worst case + ~1 GiB qcow2/ART/dex). Needs D free >= ~6.4 GiB after existing holds; fits now with ~1.3 GiB margin, no larger. |
| `D:\Tools\Android\emulator`, `D:\Tools\Android\platform-tools` | D | emulator/adb logs, locks | 64 MiB |
| `C:\Users\ianmy\.android` (modem-nv-ram-5554, emu-last-feature-flags, emu-update-last-check) | C | emulator writes at start/stop | 32 MiB |
| `C:\Users\ianmy\.cache\serve-emu\camera` | C | camera placeholder PNGs re-seeded at boot (17 KB each) | 8 MiB |
| `C:\Users\ianmy\.t3\userdata` | C | T3/hub logs and device panel state | 64 MiB |
| `C:\Users\ianmy\.agent-device` | C | agent-device state | 32 MiB |
| `C:\hive-work\p09-android` | C | recovery logs only (keep small, no more logcat dumps) | 64 MiB |
No `%TEMP%\android-ianmy` dir exists now (absent). The AVD files above are on D:, which is the scarce volume; C: has ample room.

## 6. Exact supported, non-wiping restart plan (for root, under its own new admission)
Preconditions (re-check at execution): same HEAD; owner pid/tokens in section 2 still match (any mismatch -> stop and re-diagnose); no other consumer of emulator-5554 or the adb server; holds `dk-18469bc874f5` / `dk-57b4231bf8aa` untouched until step 6; D free >= admission need; take a note of `ls -l` for AVD files before and after.
1. Reserve disk (section 5). Do not use `-wipe-data`, do not delete anything under `snapshots/`.
2. Decide the boot mode, because the hub cannot pass flags. Recommended: before step 3 make a small reversible edit of `config.ini` only if root authorizes it, `fastboot.forceColdBoot=yes` (keep a copy of the file and restore the original afterwards). Without it, the hub's `device_open` runs the same command and the emulator picks quickboot (`forceFastBoot=yes`) and may load the stale/sick `default_boot`. If root does not want any config edit, accept the quickboot risk and run the verification in step 5.
3. Stop: `device_close(hostId="local", deviceId="emulator-5554", shutdown=true)`. Expected: hub -> `adb -s emulator-5554 emu kill`, then waits up to 30 s for adb to drop the device. Do **not** retry, `taskkill`, `adb reboot` or kill by image name. If the hub reports the 30 s timeout, keep polling (read-only) for pid 22272 and pid 37444 to disappear with their tokens, for up to a bounded time, because a snapshot save of up to 4 GiB on a nearly full disk can exceed 30 s. If they are still alive after the bound, stop and ask; a hard kill would leave `ram.img.dirty=1` and risks the qcow2 repair path (`Could not repair dirty image` is a string in the binary).
4. Confirm stopped: `adb devices` must no longer list `emulator-5554` (otherwise `freeEmulatorPort` picks 5556 and the camera/camera-port arguments no longer match); qemu and launcher gone; AVD files and sizes recorded; `D:\Tools\Android\avd\MYR5_Pixel_API35.avd\hardware-qemu.ini.lock`/`multiinstance.lock` released.
5. Start: `device_list`, then `device_open(hostId="local", deviceId=<id for MYR5_Pixel_API35>)` (hub uses `name || id` as the AVD name, so an AVD-name id works; the exact id after shutdown is not known until `device_list` is called then). Expected fresh process: parent = T3 Code (Beta) pid 28292, command identical to section 2 including `-port 5554`, new pids/tokens recorded.
6. Verify on the real path before declaring recovered (the hub's "online" is only adb): `getprop sys.boot_completed` = 1, `pidof system_server` stable for >10 minutes (past the ~5 minute Watchdog cycle), `pm path com.mominc.alarm2048` and `dumpsys package` show versionCode 8 / 0.8.0, signer a3af5639, lastUpdateTime 2026-11-30 15:36:32 (preserved), `run-as com.mominc.alarm2048 ls -l shared_prefs/alarm2048v4.xml` = 25295 B dated 2026-12-05 10:35, `com.mominc.hive.bannerprobe` still present. Re-hash the pulled `base.apk` against `594922c4...5f43` if a check is needed.
7. Only after the writer is shown stopped (steps 3-4) and the new run is settled, root may `confirm_released` the two UNCERTAIN holds; revert `config.ini` if step 2 was used.
8. If the guest loops again on a cold boot: that is the unproven guest memory/Watchdog fault, not the restart procedure. Next options for root (each needs its own approval, none done): raise `hw.ramSize` in `config.ini` (this also makes `default_boot` incompatible and forces a cold boot, `hardware.ini` differs), or free D: space; do not wipe.

## 7. Real limitations
- No process or device was operated; "will not save" / "will save" for `emu kill` and the stale-snapshot-revert behaviour are inferences from emulator strings and Quickboot design, not observed here.
- Cannot back up app data now: `package` service is dead so `run-as` fails, and `ram.img` (4 GiB) + qcow2 (13.2 GB) cannot be copied onto D: (7.6 GiB free) and are poor candidates for C:. Only the prior APK and a prefs listing are backed up in `p09-android/prior`. If a stale snapshot restore or a failed cold boot loses the 12-05 prefs, there is no copy of them.
- The T3 tool-to-route mapping for `device_close(shutdown=true)` was not found in the T3 bundle; the hub side is verified.
- Even a healthy device does not unblock P09: the banner trigger blocker (valid signed manifest with versionCode > 8 unavailable; live manifest = 8) stands and is unchanged. No trigger workaround and nothing needed from Ian now.
- Both p09 holds remain unconfirmed/unreleased on purpose. `dk-18469bc874f5` is `RESERVED` in the Store with a dead owner (reads as UNCERTAIN by rule).
