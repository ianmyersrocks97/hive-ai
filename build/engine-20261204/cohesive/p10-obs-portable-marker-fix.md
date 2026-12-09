# P10 OBS wrapper: portable_mode.txt marker fix

**FIXED_TARGETED_VALIDATED. Not run against OBS; run-001 never touched; no automatic rerun.** First command proved `C:/hive-work/cmp`, `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`; root hold `dk-bb2e4055a3ec` (pid 21792, token 134410452943140077) re-proved fresh through a closed ReadOnlyStore before each write group (`p10-obs-marker-fix-scratch/logs/01-hold-proofs.log`). Wrapper and tests only; requirements `1a6d732b356526e029292b281c08460ae5812d19270e5764ff40601026511025`, checker (`808345e3...`, C03 already excludes the marker), fake, plan, source/core/config/P07/AppData and frozen AR/AL unchanged. Route: reused Sonnet 5.5 subscription, $0 extra, no nested worker.

## Defect

The real P07 portable runtime has a zero-byte `portable_mode.txt` that the immutable binding does not list. Historical `58ef99ff` compared the whole source file set to the binding, so actual run-001 refused with `extra ['portable_mode.txt']` before any OBS spawn (the right fail-closed outcome, wrong strictness).

## Hashes

| File | SHA256 |
|---|---|
| p10-obs-capture.py (fixed) | 41044b28c417a6c1df1c0c98e019e10dfb9a6bff8ca651b0b3f7e3dffc7134f1 |
| p10-obs-capture.before-58ef99ff.py.txt (exact historical copy) | 58ef99ffec9df5fba2314ab670dbdeab13cb4f90d441b7b7e63eb815c3aeb9bd |
| p10-obs-tests.py (fixed; before: bca398e478168e9777dcd69704fa574e0fe48d346ee3c36c8a03cdf53fc53000, kept in scratch backups) | 5a15bec9436c4e1ad550b435ed5ebc6130f4430e210ad98ea92ec571de10974a |
| fake / checker / requirements (unchanged) | 376357289531c61338c1a15e9dbef444bbc6c4555e75bb7701df99d69147c3a3 / 808345e31f20a36d2e8e2da1a1cc96566a7c4c3e04ddbde3ef9a779e7907ce55 / 1a6d732b356526e029292b281c08460ae5812d19270e5764ff40601026511025 |

## Exact wrapper diff (`logs/40-capture.diff`; tests diff `logs/41-tests.diff`)

```diff
@@ -38,6 +38,7 @@
 PORT, MUTEX = 27110, "Local\\HIVE_P10_OBS_portable"
 CONNECT_DEADLINE_S, SHUTDOWN_GRACE_S = 35, 20  # inherited from the P07-qualified launch()/close_owned(); liveness bounds, not capture budgets
 SCHEMA = "hive-p10-obs-receipt-v1"
+MARKER = "portable_mode.txt"  # the generated OBS portable sentinel: not a bound runtime member; the wrapper writes its own empty one
 SEQ, BG, SCROLL = "P10 sequence", "P10 background", "P10 scroll"
 EXPECTED_ITEMS = {BG, SCROLL, SEQ}
 KIND_CANDIDATES = {"color": ["color_source_v3", "color_source_v2", "color_source"], "text": ["text_gdiplus_v3", "text_gdiplus_v2"]}
@@ -324,6 +325,11 @@
         chk("no_obs_process", not procs, procs)
         chk("port_free", not self.h.listener_pids(c.port), sorted(self.h.listener_pids(c.port)))
         chk("runtime_source_present", (c.runtime_src / c.exe_rel).is_file() and c.binding.is_file())
+        try:  # the same file-set rule the copy applies, read-only and without copying: a mismatch is visible BEFORE any run root or reservation exists
+            binding, have = self._runtime_source_set()
+            chk("runtime_source_set_matches_binding", have == set(binding), {"extra": sorted(have - set(binding))[:3], "missing": sorted(set(binding) - have)[:3]})
+        except Exception as e:
+            chk("runtime_source_set_matches_binding", False, f"{type(e).__name__}: {str(e)[:200]}")
         stale = [str(p) for p in c.run.parent.glob("*/owner.json") if json.loads(p.read_bytes()).get("token") and self.h.alive(json.loads(p.read_bytes())["pid"], json.loads(p.read_bytes())["token"])]
         chk("no_live_stale_owner", not stale, stale)
         base = self.protected()
@@ -339,10 +345,21 @@
                    {"path": str(c.run), "bytes": int(d["run"]), "kind": "temp", "observe_growth": False}]
         self.res = DA.reserve(c.store, c.op_key, demands)
 
-    def _copy_runtime(self):
+    def _runtime_source_set(self):
+        """Read-only (no copy, no hashing): -> (binding files, source member set). ONLY the exact root `portable_mode.txt` is recognised as the generated portable sentinel and left out of the
+        member set; if present it must be a regular, non-symlink, zero-byte file (anything else refuses). Every other extra or missing file stays a refusal in the caller; config/ is never a member."""
         c = self.cfg
         binding = json.loads(c.binding.read_bytes())["files"]
-        have = {p.relative_to(c.runtime_src).as_posix() for p in c.runtime_src.rglob("*") if p.is_file() and not p.relative_to(c.runtime_src).as_posix().startswith("config/")}
+        m = c.runtime_src / MARKER
+        if m.exists() or m.is_symlink():
+            if m.is_symlink() or not m.is_file() or m.stat().st_size != 0:
+                raise Refusal(f"runtime source {MARKER} must be a regular, non-symlink, zero-byte file (the generated portable sentinel); found something else")
+        have = {p.relative_to(c.runtime_src).as_posix() for p in c.runtime_src.rglob("*") if p.is_file() and not p.relative_to(c.runtime_src).as_posix().startswith("config/")} - {MARKER}
+        return binding, have
+
+    def _copy_runtime(self):
+        c = self.cfg
+        binding, have = self._runtime_source_set()
         if have != set(binding):
             raise Refusal(f"runtime source file set differs from the binding: extra {sorted(have - set(binding))[:3]} missing {sorted(set(binding) - have)[:3]}")
         bad, total = [], 0
@@ -353,7 +370,7 @@
             if sha(dst) != meta["sha256"]:
                 bad.append(rel)
             total += dst.stat().st_size
-        (c.portable / "portable_mode.txt").write_text("", encoding="utf-8")
+        (c.portable / MARKER).write_text("", encoding="utf-8")  # the wrapper's OWN empty marker; the source marker is never copied or touched
         facts = {"files": len(binding), "bytes": total, "mismatches": bad, "exe_sha256": sha(c.exe)}
         dump(c.evidence / "runtime-verify.json", facts)
         if bad:
```

Rule: only the exact root `portable_mode.txt` is the generated sentinel; if present it must be a regular, non-symlink, zero-byte file (otherwise refused), and only that one name is left out of the member set. The copy still copies exactly the binding members, still writes the wrapper's OWN empty marker, never copies or touches the source marker, and every other extra, missing member or bound-byte mismatch still refuses. Preflight now runs the same read-only check (`runtime_source_set_matches_binding`, no copy, no hashing) so a mismatch shows before any run root or reservation exists. One old test changed accordingly: an extra file is now refused earlier by preflight (`NOT_STARTED`, no reservation) instead of by the copy.

## Tests (targeted; 15 selected tests pass, `logs/13-targeted-d.log`; no full fake cycle repeated)

Command: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=C:/hive-work/cmp/src C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe -B -X utf8 -W error::DeprecationWarning -m pytest -p no:cacheprovider --basetemp=<admitted scratch>/pt -q -k "marker or runtime_copy or preflight_refuses" build/engine-20261204/cohesive/p10-obs-tests.py`

- `test_marker_real_source_zero_byte_marker_is_recognised_copy_succeeds_and_source_is_untouched`: a fake runtime with the real-shape marker passes preflight without creating a run root, the copy yields exactly binding members plus the wrapper's own zero-byte marker, no config, and the source tree is hash- and mtime-identical.
- `test_marker_that_is_not_a_regular_zero_byte_file_is_refused_by_preflight_and_by_the_copy[nonempty|directory|symlink]` (the symlink case uses a real link when permitted, otherwise a regular file reported as a link): refused by both, nothing copied.
- `test_marker_excuses_nothing_else_only_the_exact_root_name_is_the_sentinel[data/extra.bin|sub/portable_mode.txt|portable_mode.txt.old]`: other extras (including a non-root file with the same name) keep refusing, nothing copied.
- `test_marker_present_does_not_hide_a_missing_member_or_a_bound_byte_mismatch`.
- `test_marker_real_run_with_a_source_marker_passes_the_runtime_copy_stage_end_to_end` (one short fake run: CLOSED_CLEAN, runtime mismatches empty, source untouched, unchanged checker ACCEPTED_MECHANICAL).
- plus the existing `test_runtime_copy_that_differs_from_the_binding_is_refused_before_launch` and the five `test_preflight_refuses_each_blocker_and_writes_nothing` cases.

Discrimination (`logs/20-*.log`, `20-summary.log`): the historical `58ef99ff` wrapper fails 10 of the 15 (it refuses the real-shape marker); mutants fail the matching tests: no exclusion 3, no marker validation 3, any-basename excused 1, blind preflight check 5.

## Read-only closure against the REAL source runtime (`logs/30-real-source-readonly-closure.log`)

Binding 2398 files; source members excluding the marker 2398, equal, no extra, no missing; marker is a regular non-symlink zero-byte file. A real preflight for a fresh `C:/hive-work/p10-obs/run-002` returns ok with all seven checks true, including the new one, and run-002 was not created (only run-001 exists in `C:/hive-work/p10-obs`).

## Evidence and disclosures

11 own reservations (scratch `C:/hive-work/p10-obs-marker-fix-scratch`), all RELEASED/ok (`logs/31-canonical-readback.log`); root hold RESERVED. Three targeted runs failed before the final one, all my test defects (first: the old extra-file test expected the copy-time message but preflight now refuses first; second: it asserted no reservations in a store shared by two rigs; both fixed, logs `10-12`). The full test file and mutation suite were not re-run (the preflight change adds one read-only check on every `run()` path, exercised by the end-to-end test above and the preflight cases; root may re-run the whole file). Real OBS behavior remains unverified as before.
