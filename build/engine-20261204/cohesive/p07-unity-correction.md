# P07 Unity harness correction (Claude Sonnet 5.5, claude-sonnet-5-5 subscription; no API spend; usage unknown)

Status: **PREPARED, NOT LAUNCHED.** No Unity process was started in this pass. Details/hashes: `p07-unity-correction.json`.
Preflight done: cwd/root/branch/HEAD proof (C:/hive-work/cmp, build/prototype, 561aa33f...); holds dk-e0c585c87318 (pid 27980) and dk-d08a7945009f (pid 33036) read as RESERVED/live before any write.

## Cause (read-only diagnosis of old B3 raw renders)
Harness art bug, **not** a Studio or compositor bug. `Body()` in the staged `P07Rehearsal.cs` authored the avatar top-down (`fy=y/800`) but `Texture2D` row 0 is the bottom, so head/eyes/mouth were low and the torso high. Measured on old `trace/B3-rehearsal/render/*_raw.png` (mean row from top): 0089 skin 0.65 vs torso 0.33, eyes 0.68 vs mouth 0.59 (inverted); 0200 eye_px=0 mouth_px=0; 0540 eye_px=0. `Studio` aims the phone at `face_anchor.y=.35` measured from the TOP, which on inverted art lands on torso/background, explaining 0200 (no face), 0330/0449 (lower face/eyes) and 0540 (eyes lost). The existing StudioStageCompositeChecks "compositor flipped source top-left" assertion passes, so the compositor is upright; sky/ground/background/side textures were authored bottom-origin and render correctly.

## Staged-only corrections (D: source untouched; old files archived in `evidence/harness-history/`)
- `Body()` now uses `fy = 1 - (y+.5)/800` (top-down). 
- Each snapshot is probed on the RAW composite: eye/mouth/skin/torso pixel counts and mean rows, `upright`, `eyes_visible`, `mouth_visible`, plus `capture_utc`, sim time, ambient behaviour, framing -> `snapshots.json` (timestamp at generation, not file mtime).
- Snapshots: fixed frames 89/539/689/780/839 plus each ambient behaviour once **settled**. Product behaviour is not masked: HighShelf/LowShelf deliberately pitch the phone ±28° and FaceZoom uses the default safe rect with a .92 overfill; those frames will be reported as measured.
- `driver.json` gets utc_start/utc_end; `scene-and-checks.json` gets generatedUtc and per-check utc.
- Public PNG copied read-only to the stage counterpart `stage/assets/bestiary/locations/scene_0e2942219daa/B_Foreground_Sides.png`: 41,708 B, source and dest sha256 both `d8e371e73d79c1262ab129781d48e992f99e817a3a63e775a5fada60708b94e5` (checked before and after the copy). Whether StudioStageCompositeChecks then passes is **unknown until a launch**.
- New `run-unity2.ps1` (old script kept): ownership by (PID|CreationDate) token with parent-chain creation ordering, never ancestry alone; Stop only on a still-matching editor token; alive-check by token; refuses to reuse a label dir/log; records LocalLow\Unity growth.

## Corrections to earlier claims
A1 `ownedStillAliveAfter` python3356/conhost26004 were pre-existing 09:33 MOM-video PIDs (reused ancestry), untouched. My earlier "all owned processes ended" and the B1 timeout kill are process-list observations, not start-token-verified; they should not be promoted without review. BestiaryStudio 10844 external, untouched, no private data read. Unity Hub/Licensing untouched. The ~365 KB write under LocalLow\Unity\Caches stays a deviation.

## Not done / waiting
Cannot verify the fix visually until Unity runs. Wake conditions: root's explicit native-slot steer (Android running, OBS next) AND the 8 MiB LocalLow\Unity\Caches hold reserved. Then: re-verify holds, run C1 (`SceneAndChecks`) and C2 (`PlayRehearsal`, optional C3 for the fixed-dt replay hash 2f5dce9e...), then report token-verified process exit. Limits unchanged: OnGUI repaints 0 (component-level compositor imagery, no full UI/HUD claim), procedural art, real `Studio.SelfieUpdate` on the unchanged original `Studio.unity`, OpenGame separate.
