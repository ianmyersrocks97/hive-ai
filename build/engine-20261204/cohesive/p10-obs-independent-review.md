# P10 OBS capture rehearsal: independent pre-run review (read-only)

**Verdict: NOT READY TO LAUNCH. Two launch blockers (B1, B2), both small, and one important fix (I1).** Everything else is a precondition or a scope limit. The parts I checked look sound: the frozen requirements pin, the isolation design, the PID/token generation guard, the WM_CLOSE positive stop with flush readback, the truthful (read-only) governor observation, and checks C01–C16, which add no thresholds.

Nothing was executed. No OBS, model, browser, GPU, capture, native probe or test. My only actions were file reads and hashing, plus two closed ReadOnlyStore reads of the root hold.

Target was proved first: `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f…`. Pins verified:
- requirements `1a6d732b…`
- wrapper `82928438…`
- checker `808345e3…`
- contract `6b6ee5b3…`
- fake `a6a55775…`, tests `c6af8551…`, measure `cd4ec73a…`, plan `50e64275…`

Root hold `resources/disk/dk-bb2e4055a3ec` was RESERVED (pid 21792, token `134410452943140077`) with a matching live token, checked immediately before writing these files.

Read: `p10-obs-prep-report.md` (first), the whole wrapper, the checker C01–C16 and its verdict logic, plan coefficients, the requirements stop rule and disk text, the test allowance case, and the reused `storage._alive`/`_start_token`, `DA.KINDS`, `AR.ChildJob`, `experiment_compare._new_job`.

## Launch blockers

**B1. Wrapper death leaves an unowned, recording OBS (lifecycle ownership).** Evidence class: static.
- **Gap:** `Host.spawn` is a plain `subprocess.Popen`, with no kill-on-close Job Object. Stop, the allowance check and the root-death check all live in the wrapper's own loop. If the wrapper dies, OBS keeps recording into `out/` with nothing stopping it and no allowance enforced. Ways it can die:
  - a harness or background-task timeout (a run lasts copy time + T + finish decode, which exceeds a 30-minute default);
  - TaskStop, a crash, or the console closing.
- **Effect:** port 27110 stays held. The reservation turns UNCERTAIN, which is correct accounting, but the real writer keeps growing, and by the no-name-kill rule nobody may stop it. Any OBS descendants are also untracked.
- **Smallest fix:** keep the existing hidden-window `startupinfo` and `cwd`.
  1. Create OBS with `CREATE_SUSPENDED`.
  2. `assign, close = hive.experiment_compare._new_job()`; refuse if it is None.
  3. If `assign(p)` fails, kill it so it never ran, then refuse.
  4. `adapter_runtime._resume_process(p)`.
  5. Keep `close` on `Capture`, and call it in `_exit_owned` after the graceful exit is confirmed, or as the last resort. Wrapper death then means OBS death; the abrupt kill leaves an unfinalized mkv, and the run is failed and UNCERTAIN anyway.
- `AR.ChildJob` itself is not a drop-in: it uses BELOW_NORMAL priority, NO_WINDOW, merged output and no `cwd`, and it would bias OBS render and encode timing.
- **Gating:** add one fake test (wrapper process killed, owned child gone) and one mutant (no job, so it survives).

**B2. The allowance compares recording plus other bytes against the run-only demand, so every real capture stops after about 1.2 MB.** Evidence class: static, by arithmetic.
- **Gap:** `row()` sets `dynamic_run_bytes = Σ dir_bytes(out, tmp, native, evidence, control)`, which **includes `out/`**. `run()` stops with `RECORDING_ALLOWANCE_REACHED` when `dynamic_run_bytes >= demands.run`. But the plan sizes `run = floor(1113/interval·T) + config_logs + 1` with **no recording bytes**: 1,225,096 B for a 1800 s lease.
- **Effect:** even at the lower P07 static reference (8814 B/s) plus about 556 B/s of rows, the stop fires about 130 s into recording. The ordinary job continues unrecorded, and the run is never ACCEPTED.
- **Why tests missed it:** every test used `run=5_000_000`, and the allowance test lowers only `out`.
- **Smallest fix:** stop when `out_bytes >= demands.out or (dynamic_run_bytes - out_bytes) >= demands.run`, or simply exclude `out` from `dynamic_run_bytes`. This matches the requirements: recording against `out`, other growth against `run`. No threshold changes.
- **Gating:** add a test where out exceeds the run demand but stays under the out demand, so there is no stop. The current code fails that test.

## Important

**I1. An exception inside `stop()` can release the reservation as `error` while OBS is alive.** Evidence class: static.
- **Path:**
  1. `_launch` spawns OBS, then raises `Refusal` when the new start token is unreadable. `ident` is still None.
  2. In `run()`'s finally, `stop()` skips the websocket because `obs` is None, then `_exit_owned` dereferences `self.ident["token"]` and raises a `TypeError`.
  3. `release()` still runs with `exit_confirmed=True` and status FAILED, so the outcome is **`error` while the owned process lives**.
- The same applies to any other exception that escapes `stop()` before exit is proven.
- **Fix:** in `run()`, if `stop()` raises and `self.proc is not None and self.proc.poll() is None`, set `exit_confirmed = False`, giving `unknown`/UNCERTAIN. With B1 in place, closing the job also ends the process. The owned Popen handle cannot refer to a reused pid, so handle-based termination is safe even without a token.

## Verified (static) without finding a defect

- **Ownership:**
  - order: named mutex, then a refusal if any prior live owner or any obs64.exe exists (never kills), then DA reserve, then `mkdir(exist_ok=False)`, then `session.json`;
  - `owner.json` (pid, token, generation) is written before any websocket request;
  - every request through `Guard` re-reads `owner.json` and requires alive plus the exact token;
  - listener ownership via GetExtendedTcpTable must be exactly `{owned pid}`;
  - termination only via the owned handle, after a token check; no name-based kill.
- **Types:** `_start_token` returns `str`, and the CLI tokens are `str`, so the `alive` comparisons are sound. `_alive` uses the exit code and treats an inaccessible process as alive, which is conservative. `DA.KINDS` includes `build`.
- **Stop and flush:**
  - StopRecord ack, then GetRecordStatus inactive (20 s bound, inherited), then the websocket closes;
  - WM_CLOSE goes to every top-level window of the pid, including hidden ones, with a 20 s wait; `terminate()` is only the forced fallback, which makes the run FORCED_STOP and not accepted;
  - the output path must be inside `out/`; the size is stable across the hash; ffprobe sees one 720×1280 stream; full ffmpeg decode;
  - settlement: CLOSED_CLEAN gives `ok`, a confirmed exit gives `error`, otherwise `unknown`.
- **Isolation:** the runtime is copied from P07 `portable` minus `config/`, and file-set equality plus per-file sha are checked against the binding. Also `portable_mode.txt` plus `--portable`, an own config, TEMP redirected into the run root, and C04 checks argv and text leaks. C12 compares the AppData OBS, P07 config, P07 artifact and cohesive p07 hashes as before == after == now, and reports a change as UNATTRIBUTED.
- **Interval:** `job-finished.json` is read before the row, so exactly one further row follows a marker that was present at read time. A marker that lands mid-iteration gives two post rows, which C07 accepts (it requires ≥ 1). C07 requires record start < dispatch, rows before, inside and after, and stop > finish. Precedence: abort, root death, OBS exit and allowance all come before `job_finished`.
- **Governor:** observation only. `LP.measure` and `LP.check` are recorded verbatim at first, during (once inside the interval) and after. They are never bypassed or stubbed, and C16 checks only that they are present.
- **Checker:** the verdict is FAILED or INCOMPLETE_CHECK or ACCEPTED_MECHANICAL, with FORCED_STOP or UNCONFIRMED_EXIT surfaced. C14 requires RELEASED; outcome `ok` is checked only when the status is CLOSED_CLEAN, and the demands are matched by directory name. No pass band or threshold appears anywhere.

## Preconditions for the root (procedure, not code)

1. **Stdout:** do not redirect to a file inside the run root. The shell creates it first, so `run_root_absent_or_empty` and `mkdir(exist_ok=False)` refuse, despite the wrapper docstring. `receipt.json` in the run root is authoritative; capture stdout via the harness or a path under the root's own reservation.
2. **`--root-pid`/`--root-token`** are optional in the CLI but required by intent. Pass a long-lived coordinator process (for example the hold owner 21792 and its token), never a launching shell. A transient pid causes an immediate `root_process_gone`; an omitted pid gives no root-death stop.
3. **Wrapper lifetime:** run it detached, with a harness timeout greater than copy time + T + finish/decode. With B1 fixed, an early kill becomes a safe failed run.
4. **Interval attribution:** before writing `job-started.json`:
   - the target job must be the only runnable item: no other QUEUED, PAUSED or lease-expired job, no side tasks, no due operational cycle;
   - `maintenance_hold` stays true; only `pause` is released.

   Write `job-finished.json`, or `abort.json`, at **any parked state too** (BLOCKED, WAITING, NEEDS_RECONCILIATION), because only terminal states end the job. Otherwise capture runs until the out allowance is reached.
5. **No obs64.exe on the desktop.** Ian's own or MOM OBS must be closed; the wrapper refuses and never closes it. Don't start OBS during the window: C12 would report UNATTRIBUTED, and a second instance may show a dialog.
6. **Governor during the window:** with our OBS running, the governor is expected to report `interactive_obs`. `local_training` and CPU-demand admission, which includes the P09 base-only CPU route and adapter fixtures, are refused. Schedule none of them in the window. That is a truthful observation, not a failure.
7. C: needs about 0.54 GB (runtime copy) plus the out and run demands. About 19 GB was free at preparation.

## Scope limits (state them; do not fix now)

- Unverified on real OBS:
  - the kind ids and settings names;
  - websocket shapes (`GetStats`, `StopRecord.outputPath`);
  - scroll motion;
  - WM_CLOSE behaviour with `--minimize-to-tray`;
  - muxer flush timing;
  - a firewall prompt for the new exe path.

  Kind discovery refuses closed (`CAPTURE_SOURCE_UNAVAILABLE`) with no substitute.
- The recording rate is a proxy. The sampler's load is recorded, not subtracted. There is no slowdown or benefit claim, no NVENC claim, and no matched no-OBS baseline.
- **C13 is a string check** (`gpt-oss` in `model_identity`). Useful-task acceptance must come from the root's independent join of the canonical calls/leases with the unchanged public-log checker v2 result; the C13 marker alone proves nothing.
- The websocket secret persists in the retained run-root portable config. It is local and the process is gone, but redact it if the run root is ever shared.
- C15 checks only obs64.exe, the listener and owner files. After B1, OBS descendants are covered by the job close.

## Recommendation

The author fixes B1, B2 and I1 in the wrapper only, adds the three fake tests and mutants named above, and re-pins the wrapper sha. The requirements stay frozen: B2 aligns the code with the frozen disk text. Root then re-reviews only that diff and launches under preconditions 1–7.

Usage: native tokens and cache unknown. Actual model: Claude Opus 5.5 (independent reviewer role reused), authorized subscription, $0 extra, no fresh API spend. No nested agents, polling, private inputs, or source/config/canonical writes.
