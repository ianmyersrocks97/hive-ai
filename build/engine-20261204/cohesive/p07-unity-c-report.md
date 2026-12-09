# P07 Unity corrected C runs (Claude Sonnet 5.5, claude-sonnet-5-5 subscription; no API spend; token/cache usage unknown)

Machine-readable: `p07-unity-c-result.json`. Prior prep: `p07-unity-correction.md/json`. Evidence: `C:/hive-work/p07-apps/unity/{evidence,logs,trace}` (all older A/B logs and renders preserved).

## Preflight (before first launch, ~00:42Z)
cwd C:/hive-work/cmp, root same, branch build/prototype, HEAD 561aa33f... . Canonical holds RESERVED + live process token matched: dk-d08a7945009f (pid 33036, tok 134409880670936559), dk-e0c585c87318 (27980, ...873934074911), dk-71f06ae5f641 (40640, ...909426799050; 8 MiB AppData/LocalLow/Unity/Caches). Baseline snapshot sha 7bc3d78b...acd16e flags inspected: gpt_original_full_config_equal true, obs_running false, GPU free ~3 GiB. No Unity editor running.

## Runs (UTC; run-unity2.ps1 token tracking)
| label | method | editor token (pid\|created) | exit | launch -> end | s |
|---|---|---|---|---|---|
| C1-scene-checks | SceneAndChecks | 38664\|00:42:42.17 | **1** | 00:42:42 -> 00:43:10 | 28 |
| C1b-scene-checks | SceneAndChecks | 3284\|00:43:44.33 | 0 | 00:43:44 -> 00:44:07 | 24 |
| C2-rehearsal | PlayRehearsal | 38448\|00:44:22.32 | 0 | 00:44:22 -> 00:45:08 | 46 |
| C3-rehearsal | PlayRehearsal | 36104\|00:45:19.51 | 0 | 00:45:19 -> 00:46:07 | 48 |

C1 failed to compile: my own harness edit (a `//` comment swallowed the rest of the one-line `Body()`); no scene work ran; its log/dir are kept; fixed and rerun as C1b. No run hit timeout; no process was killed.

## Process / token proof
Each run tracked owned processes as PID|CreationDate tokens (created after launch, parent chain ordered by creation time to the editor token). Owned tokens seen: C1 16, C1b 26, C2 21, C3 21; `ownedStillAliveByToken` is empty for all four. Final scan (00:47:32Z): no Unity editor / UPM / bee / ILPP / shader-compiler process. Remaining Unity-named processes are NOT mine and untouched: Unity Hub (4924), Licensing Client (33936), external BestiaryStudio 20172 (created 00:34:36Z, MOM campaign) with its UnityCrashHandler64 25264 (parent token 20172). Earlier A/B ownership claims remain observations only.

## Results
- Original source unchanged: 153 selected files + Unity.exe re-hashed at 00:47:25Z, no change/missing; scene sha 29e7eca1...dfbd7 equal after open/reopen/resave (resave copy identical). Staged PNG dest == D: source (d8e371e7...b94e5).
- Existing checks (C1b): StudioPart2Checks, StudioPhase2CameraChecks, StudioWorldSurfaceChecks **and StudioStageCompositeChecks all pass** (OK markers in log; the earlier external-PNG failure is resolved by the staged copy). Per-check UTC in `scene-and-checks.json`.
- Rehearsal (real Studio.SelfieUpdate on unchanged Studio.unity, `--program --session` empty owned dir, no worker): 840 frames, status ok, OnGUI repaints 0, utc_start/end recorded. Fixed-dt replay sha identical across C2, C3 and earlier B3/B4: 2f5dce9e...a9cd. Live traces still differ run to run (wall-clock dt).
- Per-snapshot raw-composite probes (`snapshots.json`, capture_utc at generation, 9 snapshots x 2 runs): all upright, eyes and mouth visible (eyes row ~0.40 above mouth row ~0.49 in framing-1 frames; torso below head). Settled ambient behaviours captured: Pacing, LowShelf, HighShelf, FaceZoom.
- I viewed 3 PNGs (C2 0089 raw, FaceZoom raw, 0689 graded): upright avatar, readable world rails/backdrop/floor, no inversion. **Measured product-formula behaviour, not tuned:** FaceZoom/full_face reach framing ~5.2 and the eyes touch the left/right frame edges (default face_safe_rect with .92 overfill vs this procedural face). Graded frames are heavily grained/vignetted by default footage filter settings. Coordinator/Sol must inspect the rest independently.

## Budgets
LocalLow\Unity: 308,574 B before C -> 316,766 after (peak transient 629,774 during failed C1), within the 8 MiB hold; Local\Unity, Roaming\Unity and ProgramData\Unity unchanged (146,936,343 / unchanged / 0). Unity staging root 539.7 MB -> 564.6 MB (3 GiB admitted). Scratch tmp ~0.8 MB. C: free ~24.7 GB at baseline. Prior unadmitted 365 KB cache write remains a deviation. D:/Bestiary-Studio read-only; no private brain, model, device or HIVE-core/canonical control touched.

## Limits
Component-level compositor imagery from the real SelfieWorldSurface/ProjectSelfie/BestiaryStageComposite with procedural (non-Bestiary) art; OnGUI never repaints in the batchmode editor, so no full UI/HUD claim; not Bestiary/MOM streaming; inherited native OpenGame separate.

## Release
Native Unity interval is over (last owned token gone 00:46:07Z). I release ownership of `C:/hive-work/p07-apps/unity`, its stage harness/evidence/trace, scratch `p07-scratch/unity`, `p07-apps/tmp/unity-p07`, and the report files to the coordinator. All four disk holds (dk-d08a7945009f, dk-e0c585c87318, dk-71f06ae5f641 and the coordinator's own) left live; I did not release or alter any.
