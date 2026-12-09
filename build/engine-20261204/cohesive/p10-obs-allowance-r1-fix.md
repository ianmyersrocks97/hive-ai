# P10 OBS wrapper: allowance R1 (live OBS byte counter)

**FIXED_FAKE_VALIDATED, future runs only. Real OBS, models and captures not run; run-004's evidence, receipt and ACCEPTED_MECHANICAL label are unchanged and not relabelled; no rerun.** First command proved `C:/hive-work/cmp`, `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`; root hold `dk-bb2e4055a3ec` (pid 21792, token 134410452943140077) re-proved fresh through a closed ReadOnlyStore before every write group (`p10-obs-allowance-r1-scratch/logs/01-hold-proofs.log`). Changed: `p10-obs-capture.py`, `p10-obs-tests.py`, this report and byte-identical before copies. Fake, requirements `1a6d732b...`, checker `808345e3...`, src/configs/core and runs 001-004 untouched; the PA coordinator's files untouched. Route: reused Sonnet 5.5 subscription, $0 extra, native usage unknown.

## The defect (from the run-004 independent review, R1)

Observed in run-004: the on-disk size of the open recording stayed `421888` while OBS's `GetRecordStatus.outputBytes` advanced `1715140 -> 3664694` (Windows does not refresh a directory size for a file that is still open). The out-allowance guard read only `row.disk.out_bytes` (the directory size), so on a long recording it could notice an overrun far too late. Irrelevant at run-004's scale (3.8 MB against 668 MB); real for a long capture.

## The fix

The out allowance now compares the LARGER of the observed disk size and a VALID current OBS counter (`out_bytes_effective`). Rows keep the frozen `out_bytes` (disk) unchanged and gain `out_bytes_obs`, `out_bytes_effective` and `out_bytes_source` (`disk`, `obs`, or `disk_only_obs_unavailable`). A counter that is absent, not a number, a bool, NaN/inf, negative or fractional is NOT valid: it is recorded as `out_bytes_obs: null` with `unavailable.outputBytes` giving the reason (never a measured zero, never carried forward, never used), and the row is judged by the disk measurement alone, so no existing refusal is loosened. `dynamic_run_bytes` keeps its own allowance and excludes `out/`; demands, stop sequence, ownership and unknown/UNCERTAIN semantics are unchanged. When the allowance stops a run the receipt gains `allowance_trigger` (row, both allowances, disk/obs/effective bytes, source, run bytes); otherwise it is `null`.

```diff
@@ -83,6 +83,19 @@
     return str(p).replace("\\", "\\\\")
 
 
+def native_out_bytes(rec):
+    """R1: the OBS GetRecordStatus.outputBytes counter as a measurement, or (None, reason) when it is absent or not a valid current counter. Windows does not refresh the directory size of a file that
+    is still open (run-004: 421888 on disk while OBS reported 1715140 -> 3664694), so this counter is the live signal. A missing or invalid value is NEVER turned into zero or into a guess."""
+    if rec is None:
+        return None, "GetRecordStatus unavailable"
+    v = rec.get("outputBytes")
+    if v is None:
+        return None, "outputBytes absent from GetRecordStatus"
+    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v in (float("inf"), float("-inf")) or v < 0 or (isinstance(v, float) and not v.is_integer()):
+        return None, f"outputBytes is not a valid byte counter: {v!r}"
+    return int(v), None
+
+
 def dir_bytes(p):
     """Bytes of a tree by scandir, never following links; 0 when absent."""
     total, stack = 0, [str(p)]
@@ -328,6 +341,7 @@
         self.status, self.exit_confirmed, self.mutex, self.stop_facts, self.start_facts, self.job = "NOT_STARTED", True, None, {}, {}, {}
         self.out_path = None
         self.job_close = None
+        self.allowance_trigger = None
 
     # ------------------------------------------------------------ requirements pin, preflight
     def req_sha(self):
@@ -596,7 +610,13 @@
         except Exception as e:
             r["ram"], r["unavailable"]["ram"] = None, repr(e)
         r["ws"] = {"obs": h.proc_ws(self.ident["pid"]), "watch": {str(p): (h.proc_ws(p) if h.alive(p, t) else None) for p, t in c.watch}}
-        r["disk"] = {"out_bytes": dir_bytes(c.out), "dynamic_run_bytes": sum(dir_bytes(d) for d in (c.tmp, c.native, c.evidence, c.control)),  # B2: EXCLUDES out/ (the recording is judged against the out allowance, everything else against the run allowance)
+        disk_out = dir_bytes(c.out)
+        obs_out, why = native_out_bytes(rec)
+        if why:
+            r["unavailable"]["outputBytes"] = why  # reported honestly: not a measured zero, not carried forward; the disk measurement alone judges this row
+        r["disk"] = {"out_bytes": disk_out, "out_bytes_obs": obs_out, "out_bytes_effective": disk_out if obs_out is None else max(disk_out, obs_out),
+                     "out_bytes_source": "disk_only_obs_unavailable" if obs_out is None else ("obs" if obs_out > disk_out else "disk"),
+                     "dynamic_run_bytes": sum(dir_bytes(d) for d in (c.tmp, c.native, c.evidence, c.control)),  # B2: EXCLUDES out/ (the recording is judged against the out allowance, everything else against the run allowance)
                      "free_bytes": shutil.disk_usage(c.run).free}
         r["owner_listener_ok"] = h.listener_pids(c.port) == {self.ident["pid"]}
         self.rows.append(r)
@@ -732,6 +752,7 @@
                                 "changed": sorted(k for k in set(before) & set(after) if before[k] != after[k]), "classification_if_changed": "UNATTRIBUTED: writer identity is not established by this wrapper"}
         except Exception as e:
             self.failures.append(f"finish-protected: {type(e).__name__}: {str(e)[:300]}")
+        rec["allowance_trigger"] = self.allowance_trigger
         try:
             rec["wrapper"] = {"cpu_self_s_start": self.start_facts.get("cpu_self_s_start"), "cpu_self_s_end": h.self_cpu_s(), "ws_start": self.start_facts.get("wrapper_ws_start"), "ws_end": h.proc_ws(os.getpid())}
         except Exception as e:
@@ -782,8 +803,9 @@
                     reason = "root_process_gone"
                 elif self.proc.poll() is not None:
                     reason = "owned_obs_exited"
-                elif row["disk"]["out_bytes"] >= int(c.demands["out"]) or row["disk"]["dynamic_run_bytes"] >= int(c.demands["run"]):
+                elif row["disk"]["out_bytes_effective"] >= int(c.demands["out"]) or row["disk"]["dynamic_run_bytes"] >= int(c.demands["run"]):  # R1: larger of the disk size and the valid OBS counter
                     reason = "RECORDING_ALLOWANCE_REACHED"
+                    self.allowance_trigger = {"row": row["n"], "out_allowance": int(c.demands["out"]), "run_allowance": int(c.demands["run"]), **{k: row["disk"][k] for k in ("out_bytes", "out_bytes_obs", "out_bytes_effective", "out_bytes_source", "dynamic_run_bytes")}}
                 elif job_done:
                     reason = "job_finished"
                 else:
```

## Hashes

| File | SHA256 |
|---|---|
| p10-obs-capture.py (fixed) | 458fc8d7ff16c25bc88c9789556d89cf1c7bfa0bc2716b4031ce5a596df42fd0 |
| p10-obs-tests.py (+13 R1 tests, 84 total) | 106a35c1f4f0477a8cd1f1e8fbf22caad5bddba1270836c56ad763f5035a70bb |
| byte-identical before copies: `p10-obs-allowance-r1-capture.before-3a42903d.py.txt` / `p10-obs-allowance-r1-tests.before-fa282fde.py.txt` | 3a42903dd4551baee8d82a3585ea318fc6d2d4b09208611fa326a83615dc6bc2 / fa282fde6a1224c274a717b2bf50ba68fb2387922f8144de3505e1365c05939d |
| unchanged: fake / checker / requirements / run004 review json | e00907c209634859655d5970386a5afb59d1d4c705ddd72b0501b2f91c4fedbb / 808345e31f20a36d2e8e2da1a1cc96566a7c4c3e04ddbde3ef9a779e7907ce55 / 1a6d732b356526e029292b281c08460ae5812d19270e5764ff40601026511025 / c1f0bfc32acf7a2b2dd4ac49e4d060beccd4e62f7f1ac27894c454e1dbc81edd |

The fake was not changed: the stale directory size is injected by patching the wrapper's `dir_bytes` for `out/` only, and invalid counters by wrapping `Guard.request` after the run is ready (the start sequence needs the real counter). Diffs retained: `logs/40-capture.diff`, `logs/41-tests.diff`.

## Tests (own DA scratch `C:/hive-work/p10-obs-allowance-r1-scratch`; fake only; targeted)

Run: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=C:/hive-work/cmp/src C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe -B -X utf8 -W error::DeprecationWarning -m pytest -p no:cacheprovider --basetemp=<admitted scratch>/pt -q -k allowance_r1 build/engine-20261204/cohesive/p10-obs-tests.py` (13 passed, `logs/10-targeted-a.log`).

- stale disk below, native above: the recording stops with RECORDING_ALLOWANCE_REACHED, `allowance_trigger.source == "obs"` (disk 421888 < 1,000,000 <= obs), frozen `out_bytes` still the disk value, owned process gone, reservation `error`.
- disk above, native below: still stops, source `disk`.
- both below: CLOSED_CLEAN, `job_finished`, effective always equals the max of the two, `allowance_trigger` null.
- absent or invalid native counter (`missing`, `negative`, `string`, `bool`, `fraction`, `huge_string`, `null`) with a valid counter that WOULD have stopped the run: the run continues on the disk measurement; rows report `out_bytes_obs: null`, `out_bytes_effective` equal to the disk value (not zero), source `disk_only_obs_unavailable`, and a reason in `unavailable.outputBytes`.
- unavailable counter does not loosen the disk refusal (`missing`, `string` with disk above: still stops, source `disk_only_obs_unavailable`).
- a native counter above the SEPARATE run allowance does not trip it.

Discrimination (`logs/20-*.log`): the historical 3a42903d wrapper fails all 13 (it has no effective counter or trigger); a guard that uses only the disk size fails the stale-disk test; obs-only fails 2 (disk-above, both-below); accepting a bool as a counter fails 1; treating an invalid counter as zero fails 6. Adjacent regression, `-k "b2 or full_lifecycle or abort_root_death or a_failed_sample"`: 7 passed (`logs/12-adjacent-regression.log`). The rest of the suite was not re-run.

## Evidence, failures and holds

Two patch attempts of mine failed before any write (asserted anchors: a receipt-hunk indentation and a non-unique `self.job_close = None`); the file stayed byte-identical until the third attempt. All 8 own reservations RELEASED/ok (`logs/30-canonical-readback.log`); root hold RESERVED. Scratch, logs and mutants retained, nothing cleaned.

## Limits

Validated only against the fake and injected counters; real OBS's `outputBytes` behavior is as observed in run-004 (monotonic, advancing while the disk size is stale). The effective byte count is still an allowance guard, not a measurement of file size: it can briefly lead the disk size. Checker C08 and the other checks are unchanged and do not read the new row fields.
