# P10 OBS wrapper: allowance R1b follow-up (unavailable live counter must stop, not continue)

**FIXED_FAKE_VALIDATED, future runs only. No real OBS, model, capture or rerun; run-004 evidence unchanged. The initial R1 report and the 458fc8d7 wrapper stay as history.** First command proved `C:/hive-work/cmp`, `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`; root hold `dk-bb2e4055a3ec` (pid 21792, token 134410452943140077) re-proved fresh through a closed ReadOnlyStore before every write group (`p10-obs-allowance-r1b-scratch/logs/01-hold-proofs.log`). Changed: `p10-obs-capture.py`, `p10-obs-tests.py`, this report and byte-identical before copies. Fake, requirements `1a6d732b...`, checker `808345e3...`, src/configs/core/PA files and runs 001-004 untouched. Route: reused Sonnet 5.5 subscription, $0 extra, native usage unknown.

## Why (root's concrete counter-example)

The R1 test I wrote for an invalid counter asserted CLOSED_CLEAN for: 4 MB/s into a 1 MB out allowance, stale 421888 on disk, native counter unavailable. That accepted a known over-allowance run, because R1's disk-only fallback treated a directory size that is now OBSERVED to go stale (run-004: 421888 vs OBS 1715140 -> 3664694) as a verified bound. It is not.

## The delta (one new branch in the `run()` loop plus its receipt field)

When a live row has no valid current `GetRecordStatus.outputBytes` (absent, bool, string, negative, fractional, NaN, +/-inf, null, or no RecordStatus at all), the wrapper now stops the owned recording through the existing stop/cleanup and returns the explicit reason `OUT_BYTES_UNAVAILABLE`, with a `measurement unavailable: ...` failure and a receipt `measurement_unavailable` record (row, reason, disk bytes, out allowance, whether the job-finished marker had been seen). Status is FAILED, never CLOSED_CLEAN. The null+reason row reporting from R1 is preserved (`out_bytes_obs: null`, `unavailable.outputBytes`, effective = the disk value, never zero). No new quota, timer or threshold; same demands; the reservation settles from the confirmed owned exit (`error`; `unknown` only if the exit is unconfirmed).

Precedence in the loop is: abort file, root death, owned exit, real out/run over-allowance (RECORDING_ALLOWANCE_REACHED, including a disk over-allowance when the counter is also invalid), THEN `OUT_BYTES_UNAVAILABLE`, THEN `job_finished`. So an end-of-job final row with an invalid counter is also a visible failure, not an acceptance. `GetStats` failures keep their old behavior (the row is recorded and the run continues).

```diff
@@ -342,6 +342,7 @@
         self.out_path = None
         self.job_close = None
         self.allowance_trigger = None
+        self.measurement_unavailable = None
 
     # ------------------------------------------------------------ requirements pin, preflight
     def req_sha(self):
@@ -753,6 +754,7 @@
         except Exception as e:
             self.failures.append(f"finish-protected: {type(e).__name__}: {str(e)[:300]}")
         rec["allowance_trigger"] = self.allowance_trigger
+        rec["measurement_unavailable"] = self.measurement_unavailable
         try:
             rec["wrapper"] = {"cpu_self_s_start": self.start_facts.get("cpu_self_s_start"), "cpu_self_s_end": h.self_cpu_s(), "ws_start": self.start_facts.get("wrapper_ws_start"), "ws_end": h.proc_ws(os.getpid())}
         except Exception as e:
@@ -806,6 +808,14 @@
                 elif row["disk"]["out_bytes_effective"] >= int(c.demands["out"]) or row["disk"]["dynamic_run_bytes"] >= int(c.demands["run"]):  # R1: larger of the disk size and the valid OBS counter
                     reason = "RECORDING_ALLOWANCE_REACHED"
                     self.allowance_trigger = {"row": row["n"], "out_allowance": int(c.demands["out"]), "run_allowance": int(c.demands["run"]), **{k: row["disk"][k] for k in ("out_bytes", "out_bytes_obs", "out_bytes_effective", "out_bytes_source", "dynamic_run_bytes")}}
+                elif row["disk"]["out_bytes_obs"] is None:
+                    # R1b: a live row without a valid current GetRecordStatus.outputBytes cannot be bounded: the directory size is observed to go stale while the open recording grows
+                    # (run-004: 421888 on disk vs 1715140 -> 3664694 from OBS), so disk-only is not a verified bound. Same positive stop and cleanup as every other stop; no new quota or timer.
+                    # It ranks AFTER abort/root death/owned exit and after a real over-allowance refusal, and BEFORE job_finished: an end-of-job final row with an invalid counter is not accepted either.
+                    why = row["unavailable"].get("outputBytes", "no valid current outputBytes")
+                    reason = "OUT_BYTES_UNAVAILABLE"
+                    self.measurement_unavailable = {"row": row["n"], "reason": why, "out_bytes_disk": row["disk"]["out_bytes"], "out_allowance": int(c.demands["out"]), "job_finished_marker_seen": bool(job_done)}
+                    self.failures.append(f"measurement unavailable: {why} (row {row['n']}); the out allowance cannot be verified from the directory size alone")
                 elif job_done:
                     reason = "job_finished"
                 else:
```

## Hashes

| File | SHA256 |
|---|---|
| p10-obs-capture.py (fixed) | 54c517d4b8aa2d7eb1a216b1929e834f40c9d525e94d7ff163f746808a7a6f69 |
| p10-obs-tests.py (84 -> 94 tests) | aa86d95461c9732f2c85cafd5af08c1fbfc66e66fb694c38fa43aff8dddef088 |
| byte-identical before copies: `p10-obs-allowance-r1b-capture.before-458fc8d7.py.txt` / `...tests.before-106a35c1.py.txt` | 458fc8d7ff16c25bc88c9789556d89cf1c7bfa0bc2716b4031ce5a596df42fd0 / 106a35c1f4f0477a8cd1f1e8fbf22caad5bddba1270836c56ad763f5035a70bb |
| history kept: initial R1 report / its wrapper before copy | 8e24a3c8b5baf44419bf53c5c2980de850de45847e41095b70660a50509aaaeb / 3a42903dd4551baee8d82a3585ea318fc6d2d4b09208611fa326a83615dc6bc2 |
| unchanged: fake / checker / requirements | e00907c209634859655d5970386a5afb59d1d4c705ddd72b0501b2f91c4fedbb / 808345e31f20a36d2e8e2da1a1cc96566a7c4c3e04ddbde3ef9a779e7907ce55 / 1a6d732b356526e029292b281c08460ae5812d19270e5764ff40601026511025 |

Diffs retained: `logs/40-capture.diff`, `logs/41-tests.diff`.

## Tests (own DA scratch `C:/hive-work/p10-obs-allowance-r1b-scratch`; fake only; targeted)

Run: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=C:/hive-work/cmp/src C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe -B -X utf8 -W error::DeprecationWarning -m pytest -p no:cacheprovider --basetemp=<admitted scratch>/pt -q -k allowance_r1 build/engine-20261204/cohesive/p10-obs-tests.py` (23 passed, `logs/10-targeted-a.log`).

- Replaced: the 7 tests that expected a clean continuation with an unavailable counter.
- New `test_allowance_r1b_a_live_row_without_a_valid_native_counter_stops_...` x 11 modes (missing, negative, string, bool, fraction, huge_string, null, nan, inf, neg_inf, and a one-shot failing GetRecordStatus so the row has no RecordStatus): the supplied 4 MB/s / 1 MB / stale-disk scenario now ends FAILED with `OUT_BYTES_UNAVAILABLE`, an explicit failure, `measurement_unavailable` in the receipt, null+reason row evidence, a graceful owned exit with nothing listening, reservation RELEASED/`error`, and the unchanged checker returns FAILED.
- `test_allowance_r1b_an_end_of_job_final_sample_with_an_invalid_counter_is_not_accepted` x 4 (missing, string, nan, fail_once, only after job-finished): FAILED, not ACCEPTED_MECHANICAL.
- `test_allowance_r1b_abort_and_root_death_keep_their_precedence_over_the_unavailable_counter` x 2: `abort_file` / `root_process_gone` win and the new branch is not reached.
- Kept and still passing: the real disk over-allowance refusal with an invalid counter (RECORDING_ALLOWANCE_REACHED, source `disk_only_obs_unavailable`), stale-disk-below/native-above stop, disk-above stop, both-below clean finish, native counter not tripping the run allowance.

Discrimination (`logs/20-*.log`): the 458fc8d7 wrapper fails 15 of the 23; mutants: new branch ignored at end of job fails 4, ranking above the real over-allowance fails 2, no explicit failure message fails 11, a missing RecordStatus not stopped fails 2. Adjacent regression (`b2`, `full_lifecycle`, `abort_root_death`, `a_failed_sample`, `marker_real_run`, `ready_transient_not_ready`, `outpath_fixed`): 10 passed (`logs/12-adjacent-regression.log`). The rest of the suite was not re-run.

## Unknown scope and limits

- Not tested: the owned-exit precedence in the same loop. `row()` raises a refusal (reason `error:Refusal`) before the loop's `owned_obs_exited` check when the owned process is already dead, so that branch is unreachable with an unavailable counter; its order is unchanged by this patch.
- A single missed counter now ends the capture (by design, no retry or tolerance was added, per "no new quota/timer/threshold"); real OBS has produced a valid counter on every run-004 row, but a real transient GetRecordStatus failure would now fail the run rather than risk an unbounded recording.
- The effective count is an allowance guard, not a file-size measurement. Validated only against the fake and injected data.

## Evidence and holds

All 8 own reservations RELEASED/ok (`logs/30-canonical-readback.log`); root hold RESERVED; scratch, logs and mutants retained, nothing cleaned.
