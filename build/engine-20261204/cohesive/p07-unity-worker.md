# P07 Unity worker report (Claude Sonnet 5.5, requested claude-sonnet-5-5; token/cache/subscription usage unknown)

Machine-readable detail: `p07-unity-result.json`. Evidence/outputs: `C:/hive-work/p07-apps/unity/{evidence,logs,trace}`; native staged project `C:/hive-work/p07-apps/unity/stage/UnityProject`.

## Process completion (native interval over)
All owned Unity processes ended. Last launches B3/B4 exit 0, `ownedStillAliveAfter=[]` (editor, UPM, bee, ILPP, shader compilers, DataStore all gone). Shared Unity Hub (4924) and Licensing Client (33936) untouched. A `BestiaryStudio.exe` pid 10844 (D:/Bestiary-Studio/build, started 16:21:19) was NOT started by me; not stopped. Holds dk-d08a7945009f / dk-e0c585c87318 left live for coordinator.

## What was qualified
- Source (153 files, 40.28 MB) + Unity.exe hashed before/after: unchanged. Staged copy verified byte-equal before harness. Studio.unity staged sha256 29e7eca1...dfbd7 (same as original).
- Native offline compile of the real project in Unity 6000.6.8f1 (~34 s first, then cached) using copied Library/PackageCache; no downloads.
- Scene `Assets/Scenes/Studio.unity` opens, reopens, and re-saves (copy `Studio_P07_resave.unity`) with identical root/component list (Studio component present) and byte-identical sha256.
- Existing checks: StudioPart2Checks, StudioPhase2CameraChecks, StudioWorldSurfaceChecks PASS (OK markers in log). **StudioStageCompositeChecks FAILS at its final step** (reads absent external `../../assets/bestiary/locations/scene_0e2942219daa/B_Foreground_Sides.png`); earlier asserts passed. Wake: coordinator admits that one PNG under stage/assets/...
- Real behaviour: play mode on the real scene, `--program --session <empty owned dir>`, real `Studio` component (Update->SelfieUpdate) driven 840 frames over 5 phases (widescreen, ambient_listening x4 behaviours, full_face, walk pacing route -1.2..1.2, reduced_motion). Trace `trace/B3-rehearsal/trace.csv` (per-frame camera pose, framing 1.0..5.2, roll, route, gait, ambient behaviour). Eight real-component renders (raw+graded PNG, 518x920) via SelfieWorldSurface+BestiaryStageComposite.
- Reproducibility: live Studio trace depends on wall-clock dt (B3 vs B4 hashes differ). Fixed-dt replay of the same camera/world classes is bit-identical across two separate editor launches (sha 2f5dce9e...a9cd).

## Staged-only harness (separate from source)
Added: `Assets/P07Rehearsal.cs`, `Assets/Editor/P07Qualify.cs` (+ .meta); Unity-generated `Assets/Scenes/Studio_P07_resave.unity`, `Assets/Resources/BillingMode.json`. Injects fixed State + procedural art, writes a staged camera calibration JSON into the staged data dir. No original file modified. Backend worker never launched (baseUrl null, worker null, poll blocked); not full Bestiary/MOM streaming.

## Limits / honesty
OnGUI never repainted in batchmode (0 repaints), so PNGs are component-level renders, not IMGUI screen output. I looked at only 3 PNGs (0089 graded shows perspective world with side rails/floor/backdrop and the body; 0200 raw shows no world behind the zoomed body). Procedural body texture looks vertically flipped (harness art). Run B1 hung 600 s (WaitForEndOfFrame) and was killed by my script (own pid only); A1 compile error was mine. Unity wrote ~365 KB to non-admitted `C:/Users/ianmy/AppData/LocalLow/Unity/Caches`. Stage grew 329->517 MB (admitted 3 GiB). Inherited native OpenGame is not covered; one family does not close another.
