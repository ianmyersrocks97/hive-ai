# P10 OBS wrapper: recording output path serialization (run-003 "bad output path")

**FIXED_FAKE_VALIDATED. Real OBS not run; run-001..003 and the run-003 closure untouched; no submit/advance; no runtime/model/GPU/network use.** First command proved `C:/hive-work/cmp`, `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`; root hold `dk-bb2e4055a3ec` (pid 21792, token 134410452943140077) re-proved fresh through a closed ReadOnlyStore before every write group (`p10-obs-output-path-fix-scratch/logs/01-hold-proofs.log`). Changed: `p10-obs-capture.py`, `p10-obs-tests.py`, this report and exact before copies. Requirements `1a6d732b...`, checker `808345e3...`, fake `e00907c2...` and core unchanged. The readiness (d00947ab) and marker fixes are preserved. Route: reused Sonnet 5.5 subscription, $0 extra.

## OBSERVED (read from retained bytes)

- run-003 `basic.ini` line as OBS left it: `FilePath=C:\\hive-work\\p10-obs\run-003\\out` (cat -A: ordinary text). Every separator is doubled EXCEPT the one before `run-003`, which is a single backslash.
- run-003 OBS log `2026-12-06 14-34-19.txt`, 14:34:22.308: `Recording stopped because of bad output path`. GetVersion was ready on the first attempt and the three source/filter kinds read back (root's report and receipt).
- The historical wrapper (d00947ab, line 420) wrote `FilePath=` + `str(c.out.resolve())`, i.e. single backslashes.
- P07's resaved profile (`FilePath=C:\\hive-work\\p07-apps\\obs\\qualification-1796517592036200600`) and the user's own AppData profile (`FilePath=C:\\Users\\ianmy\\Videos`) both carry doubled backslashes: that is the form OBS writes. P07's tool had written `str(path)` too (single backslashes) and recorded fine because no separator there is followed by r, n or t.

## INFERRED (not run against real OBS)

- OBS's config parser reads a single backslash as an escape introducer: `\r` became a carriage return, so the parsed path was `C:\hive-work\p10-obs<CR>un-003\out`, which is the "bad output path". The re-saved line is exactly what that reading predicts (CR written back as the two characters backslash-r, other backslashes doubled), and a test now reproduces that observed resave byte for byte from the model. Unknown escapes (`\h`, `\p`) are preserved, which also matches the resave.
- The doubled form is read back correctly: OBS writes and re-reads it itself in every session of the P07 and AppData profiles. It was not fed to a real OBS start by me.
- Not `Path.as_posix`: P07's actual code convention was `str(path)` (single backslashes), not forward slashes, and forward slashes appear nowhere in the observed OBS output. Doubled backslashes are the one serialization with observed OBS provenance, and they are safe for any component (run-004, `new`, `tmp`).

## The fix (wrapper, 2 hunks)

```diff
@@ -76,6 +76,13 @@
         os.fsync(f.fileno())
 
 
+def ini_path(p):
+    """A Windows path as an OBS .ini value, in OBS's OWN on-disk form: every backslash doubled (what OBS itself writes and re-reads: the P07 resaved profile and the AppData profile both show
+    two backslashes per separator). A single backslash starts an escape in OBS's config parser: in run-003 the path .../p10-obs/run-003/out (single backslashes) became CARRIAGE RETURN + "un-003"
+    ("Recording stopped because of bad output path"). Doubling is safe for every component, including ones that start with r, n or t."""
+    return str(p).replace("\\", "\\\\")
+
+
 def dir_bytes(p):
     """Bytes of a tree by scandir, never following links; 0 when absent."""
     total, stack = 0, [str(p)]
@@ -417,7 +424,7 @@
         (c.cfgdir / "global.ini").write_text("[General]\nEnableAutoUpdates=false\nBrowserHWAccel=false\nLastVersion=537001986\n", encoding="utf-8")
         (c.cfgdir / "user.ini").write_text("[General]\nFirstRun=true\nConfirmOnExit=false\nWarnedAboutClosingDocks=true\n[Basic]\nProfile=P10\nProfileDir=P10\nSceneCollection=P10\nSceneCollectionFile=P10\nConfigOnNewProfile=false\n", encoding="utf-8")
         (c.cfgdir / "basic/profiles/P10/basic.ini").write_text(
-            "[General]\nName=P10\n[Output]\nMode=Simple\n[SimpleOutput]\nFilePath=" + str(c.out.resolve()) + "\nRecFormat2=mkv\nRecQuality=Small\nRecEncoder=x264\nStreamEncoder=x264\nVBitrate=2500\nABitrate=128\nUseAdvanced=false\nRecRB=false\n"
+            "[General]\nName=P10\n[Output]\nMode=Simple\n[SimpleOutput]\nFilePath=" + ini_path(c.out.resolve()) + "\nRecFormat2=mkv\nRecQuality=Small\nRecEncoder=x264\nStreamEncoder=x264\nVBitrate=2500\nABitrate=128\nUseAdvanced=false\nRecRB=false\n"
             "[Video]\nBaseCX=720\nBaseCY=1280\nOutputCX=720\nOutputCY=1280\nFPSType=0\nFPSCommon=30\nColorFormat=NV12\nColorSpace=709\nColorRange=Partial\n[Audio]\nSampleRate=48000\nChannelSetup=Stereo\n", encoding="utf-8")
         scene = dict(name="P10", sources=[dict(name="P10", id="scene", settings=dict(items=[]))], groups=[], scene_order=[dict(name="P10")], current_scene="P10", current_program_scene="P10",
                      current_transition="Fade", transition_duration=0, transitions=[], quick_transitions=[], saved_projectors=[], preview_locked=False, modules={}, version=2)
```

`ini_path()` doubles every backslash; `basic.ini` `FilePath` uses it. Nothing else in the config carries a path (user.ini, global.ini, scene JSON and the websocket config have none).

## Hashes

| File | SHA256 |
|---|---|
| p10-obs-capture.py (fixed) | 3a42903dd4551baee8d82a3585ea318fc6d2d4b09208611fa326a83615dc6bc2 |
| p10-obs-tests.py (+8 outpath tests, 71 total) | fa282fde6a1224c274a717b2bf50ba68fb2387922f8144de3505e1365c05939d |
| exact before copies (beside artifacts, `.txt`): capture d00947ab / tests 6fd2be88 | d00947abcbe2ce30ec8558b461ef9ccdbd455c55de4af26ce4542d7806e6bf2e / 6fd2be88b69b8a501935eb018b9d0ec4966e30c11cc9b7eca6451afbad6fa52c |
| unchanged: fake / checker / requirements | e00907c209634859655d5970386a5afb59d1d4c705ddd72b0501b2f91c4fedbb / 808345e31f20a36d2e8e2da1a1cc96566a7c4c3e04ddbde3ef9a779e7907ce55 / 1a6d732b356526e029292b281c08460ae5812d19270e5764ff40601026511025 |

Diffs retained: `logs/40-capture.diff`, `logs/41-tests.diff`.

## Tests (own DA scratch `C:/hive-work/p10-obs-output-path-fix-scratch`, `-B`, no cache; targeted only)

Run: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=C:/hive-work/cmp/src C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe -B -X utf8 -W error::DeprecationWarning -m pytest -p no:cacheprovider --basetemp=<admitted scratch>/pt -q -k outpath build/engine-20261204/cohesive/p10-obs-tests.py` (8 passed, `logs/10-targeted-a.log`).

- `test_outpath_model_reproduces_both_observations_run003_resave_and_the_p07_good_case`: the parser model turns the historical run-003 line into a carriage-return path, re-escapes it to the exact observed bytes, and leaves P07's good path unchanged (so the model agrees with both observations).
- `test_outpath_written_by_the_wrapper_round_trips_through_the_obs_parser_for_escape_bearing_paths[run-003|run-004|n-1|t-1|x-1]`: the wrapper's real `basic.ini` parses back to exactly `c.out.resolve()`, no control characters, no lone backslash, and equals the doubled form.
- `test_outpath_historical_single_backslash_serialization_is_detected_as_corrupt_by_the_same_check`: the d00947ab form is corrupted by the model and differs from what the wrapper now writes.
- `test_outpath_fixed_config_still_runs_end_to_end_for_a_run003_shaped_root`: one fake run, CLOSED_CLEAN, recording inside `out/`, decodes and is stable.

Discrimination (`logs/20-*.log`): the historical d00947ab wrapper fails 6 of the 8; mutants `ini_path` = identity fails 6, tripled backslashes fails 5. The fake and the end-to-end run read `FilePath` raw (the fake does not emulate OBS's parser and I may not edit it), so only the parser-model tests can catch this class of defect; they are a model, not real OBS.

## Evidence, failures and holds

My first test block was corrupted by backslash handling in my shell (escape sequences in the heredoc were halved), so the expected `RUN003_RESAVED` constant and some docstrings were wrong before any run; I rewrote the block with explicit `chr(92)` constants and the 8 tests then passed. The wrapper's first patch also failed on a pattern mismatch (asserted before writing, nothing changed) and was redone with explicit backslash characters. All 5 own reservations RELEASED/ok (`logs/30-canonical-readback.log`); root hold RESERVED. Scratch, logs and mutants are retained, nothing cleaned.

## Limits

Real OBS has not read the doubled form from this wrapper yet; the first real proof is root's run-004 (recording active, `start_record_to_first_bytes_ms` set, a file in `out/`). The model in the tests is an inference from two observations; it covers `\\`, `\r`, `\n`, `\t` only.
