# P10 OBS capture rehearsal: prepared for independent pre-run review

**PREPARED_UNRUN. No real obs64.exe, browser, model, LM Studio, desktop capture or job was started.** All validation is against a fake obs-websocket process inside the separately admitted scratch `C:/hive-work/p10-obs-prep`. First command proved `C:/hive-work/cmp`, `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`. Before every write group the root hold `dk-bb2e4055a3ec` (pid 21792, token 134410452943140077) was re-proved fresh through a closed ReadOnlyStore (`logs/01-hold-proofs.log`). No src/tests/config/script edit; frozen AR/AL unchanged. Canonical got only my own 21 disk reservations (all RELEASED/ok, `logs/50-canonical-readback.log`). The P07 wrapper was not run or imported; P07/AppData OBS and accepted artifacts untouched (a real read-only preflight hashed 1317 protected files and wrote nothing). Actual route: reused Sonnet 5.5 subscription, $0 added (router: memory-task .49 weak, model .721 / complexity .462).

## Files (all new `cohesive/p10-obs-*`)

| File | SHA256 |
|---|---|
| p10-obs-requirements.json (FROZEN before any wrapper code or measurement) | 1a6d732b356526e029292b281c08460ae5812d19270e5764ff40601026511025 |
| p10-obs-capture.py (wrapper: plan / preflight / run; `Capture` seam) | 82928438009e1f75a809ea62d78b414ff600488970205ea078addeb34facb8cf |
| p10-obs-check.py (independent mechanical checker C01-C16 + observations) | 808345e31f20a36d2e8e2da1a1cc96566a7c4c3e04ddbde3ef9a779e7907ce55 |
| p10-obs-fake.py (fake obs-websocket, validation only) | a6a557755b028b72ffa1bf0caf9d3f628a38f28c3d578131ef95f1b5ea3ec43a |
| p10-obs-tests.py (36 tests) | c6af85514212c8e77804d0279a645e16e7cb0c0a0dcb7ef6cb580d109e03917d |
| p10-obs-measure.py (disk-plan measurements) | cd4ec73a7bada36de0a7c741da66ad7b7d31db30d0504e06024b05791962a77d |
| p10-obs-plan.json (coefficients, measurements, pins) | 50e64275b8f9f3273eb18f328d75be3b5706b96417ab969e3e3ff63fcb63efd8 |

The requirements were amended twice BEFORE any wrapper code existed (owner/session wording; the inherited CONNECT_DEADLINE_S also bounds the wait for first recorded bytes); the hash above is the final frozen one and the wrapper and checker refuse to run unless it is passed as `--expect-requirements-sha256`. Pre-existing context files read only: `p10-obs-public-log.contract.json` (6b6ee5b3...) and `p10-obs-useful-task-preparation.json` (1ca37ea5...); the wrapper never reads them.

## What is frozen (summary of the requirements)

One owned portable OBS (own copy of the P07 runtime WITHOUT its config, every file sha256-verified against `source-binding-v2.json`: 2398 files, 542086083 bytes, exe `e7906667...`), isolated config, port 27110, profile P10 identical to the P07-qualified x264/mkv/720x1280/30 profile, OBS-owned sources only (color + text with the built-in scroll filter + a per-sample sequence text; no desktop/window/camera/browser/image/media), no streaming. `session.json` (wrapper pid+token) first, `owner.json` (OBS pid+token) right after the spawn and before any websocket effect; every request re-verifies the generation; the only process ever signalled is the owned Popen handle; no name-based kill. Stdout/stderr of obs64 go to files inside the run root. Sampling every 2 s (carried default) records OBS stats, record status, websocket latency, nvidia-smi (VRAM, util, encoder stats), host RAM, OBS and root-named watched-pid working sets, out/run bytes and free disk, with unavailable fields written null with a reason. The capture duration is governed only by the ordinary job's own timeout: root writes `control/job-started.json` / `job-finished.json`; one further row follows the finish marker; abort file, root death, unexpected OBS exit or the reservation allowance each trigger the same positive stop and make the run not accepted. Inherited constants (P07): CONNECT_DEADLINE_S 35, SHUTDOWN_GRACE_S 20 (liveness bounds only). Non-claims: no slowdown/benefit claim (no matched no-OBS baseline), no NVENC claim, no CPU-Qwen/training claim (the governor yields to OBS and is only observed), no quality claim beyond decodability, no performance threshold or pass band anywhere.

## Exact acceptance (executed by `p10-obs-check.py`; verdict ACCEPTED_MECHANICAL only if all pass, INCOMPLETE_CHECK if one could not run)

C01 requirements pinned; C02 session then owner recorded first; C03 runtime exact vs binding; C04 config isolated (no P07/AppData path); C05 scene exactly the three allowed items and no capture-family kind; C06 stream false in every row; C07 interval covered (record start < dispatch, record stop > finish, rows before/inside/after); C08 samples honest (sequential, increasing wall, counters not decreasing, nulls explained); C09 positive stop (ack, record inactive, graceful, process gone, no listener); C10 output flushed (stable size, one 720x1280 video stream, full ffmpeg decode, frames counted); C11 outputs bound; C12 protected sets unchanged (AppData OBS, P07 config, P07 artifacts, cohesive p07-*; a change is reported UNATTRIBUTED); C13 job bound (ids, order, terminal state, checker record, model identity string contains gpt-oss); C14 reservation RELEASED with outcome matching the run class and demands equal to the plan; C15 (--live) no obs64.exe, nothing on 27110, no live owner file; C16 governor observations (first / during / after) recorded verbatim. Descriptive observations (no thresholds): frame deltas by window, decoded frames next to OBS output frames, render/encode figures, websocket and start/stop latencies, disk, RAM, VRAM, encoder stats, watched working sets, sampler load, governor outcomes vs predictions.

## Exact commands for root (nothing here is run by me)

```
PY=C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe   # always: -B -X utf8, PYTHONDONTWRITEBYTECODE=1, PYTHONPATH=C:/hive-work/cmp/src
W=C:/hive-work/cmp/build/engine-20261204/cohesive/p10-obs-capture.py
REQ=1a6d732b356526e029292b281c08460ae5812d19270e5764ff40601026511025
# 1 demands from the plan (T from the real job lease; example 1800 s -> portable 542297235, out 668725017, run 1225096, T 1822)
$PY -B -X utf8 $W plan --job-timeout-s <job lease s> --interval-s 2
# 2 read-only preflight (writes nothing; already run once for real: ok, 1317 protected files)
$PY -B -X utf8 $W preflight --run-root C:/hive-work/p10-obs/run-001 --expect-requirements-sha256 $REQ
# 3 root's own hold proof, then start the long-lived session (it is the reservation owner; keep it alive until it prints its result)
$PY -B -X utf8 $W run --run-root C:/hive-work/p10-obs/run-001 --store C:/hive-work/demo/c5d --op-key p10-obs-run-001 \
   --demand-portable-bytes <N> --demand-out-bytes <N> --demand-run-bytes <N> --expect-requirements-sha256 $REQ --interval-s 2 \
   --root-pid <root pid> --root-token <root start token> [--watch-pid <model server pid>:<start token> ...]   > C:/hive-work/p10-obs/run-001.wrapper.json
# 4 wait for C:/hive-work/p10-obs/run-001/control/ready.json; THEN write control/job-started.json {"job_id","dispatched_wall": time.time()} immediately before releasing pause/maintenance_hold / dispatching the registered job;
#   at ANY terminal state (including the job's own timeout) write control/job-finished.json {"job_id","terminal_state","finished_wall","checker":<native checker record verbatim>,"model_identity":"openai/gpt-oss-20b ...","notes"}
# 5 after the wrapper exits: independent check
$PY -B -X utf8 build/engine-20261204/cohesive/p10-obs-check.py --run-root C:/hive-work/p10-obs/run-001 --expect-requirements-sha256 $REQ --store C:/hive-work/demo/c5d --live --expect-demands <portable>,<out>,<run>
```
No patch to any shared file is needed or proposed. The wrapper does not touch pause/maintenance_hold or the supervisor: dispatch, the job lease, the governor and the incumbent are root's. The useful task (public-log reserved-vram collector, resident openai/gpt-oss-20b, resident_context, collect_stats, in 2048 / out 30720) fits: the whole registered-supervisor task, checks included, lies between job-started and job-finished; `model_identity` should say gpt-oss; carry the independent-public-log-check-v2 result in `checker`.

## Measured incremental disk plan (installed runtime and tools, no OBS launch; `p10-obs-plan.json`, `logs/30-measure.log`)

| Quantity | Measured | Source |
|---|---|---|
| runtime copy | 542086083 bytes, 2398 files (re-summed now = binding) | installed P07 runtime |
| generated config + logs | 211152 bytes, 22 files (4 logs 68307) | installed runtime after its prior launches |
| sample row | max 1113, mean 1109.6 bytes | real row schema, real nvidia-smi/RAM readers |
| recording proxy (ffmpeg x264 crf23 veryfast 720x1280x30, NOT OBS) | scene-like 12796.3 B/s; testsrc2 367027.6 B/s; noise extreme 9751496.8 B/s (reported, not used) | installed ffmpeg 9.0 |
| real OBS static reference | 71975 B / 8.166 s = 8814 B/s | P07 recording (lower reference) |

Formula (no margin): portable = runtime + config_logs; out = ceil(367028 * T) + 1; run = floor(1113 / interval * T) + config_logs + 1; T = job lease + interval + 20. Example 1800 s lease: T 1822, **out 668725017**, run 1225096, portable 542297235. Real recording bytes are unmeasured (no OBS); if they approach the reserved out allowance the wrapper stops the capture (RECORDING_ALLOWANCE_REACHED) and the run is not accepted. The runtime copy is a real copy (no link): C: had about 19 GB free at preparation.

## Fake validation evidence (`logs/`, scratch retained, nothing cleaned)

36 tests pass (`14-tests-e.log`, 70.6 s) on the final bytes. Real code paths: the wrapper lifecycle with a real fake-OBS subprocess, real start tokens, the OS mutex, real GetExtendedTcpTable (IPv4 and IPv6 listener ownership), fixture disk accounting (reservation RELEASED/ok, UNCERTAIN/unknown for an unconfirmed exit), the installed ffprobe/ffmpeg on a tiny synthetic mkv, and the real checker (ACCEPTED_MECHANICAL on the clean run; each of 12 tamperings of retained evidence fails its matching check). Covered refusals/failures: pin mismatch, five preflight blockers, foreign OBS, second session, runtime mismatch/extra file, missing kind, extra capture source, listener not owned, stale generation (owned process still stopped, nothing else touched), forced stop, unconfirmed exit, abort file, root death, allowance, KeyboardInterrupt, a failed sample request (isolated in its row), secret never in evidence, native stdout inside the run root, exactly one row after the finish marker. Also real and read-only: the governor read path, a real preflight, the plan CLI.

Mutation checks of the wrapper (all `logs/20-mut-*.log`): forced-counts-clean, no-owner-check, release-always-ok, no-stop-on-failure, no-final-row, runtime-unverified, gate/root-death ignored, allowance ignored were each caught; `ignore-foreign-obs` and `listener-not-checked` first SURVIVED (`*.first-survived.log`: a redundant double guard, and no test with a foreign listener), tests were added and both are now caught (36 total).

## Failure attempts and disclosed gaps in my own process

1. First fake run: 23 of 35 failed. Real bugs found and fixed: `GetProcessTimes` needs FILETIME args; an exception in `finish()` escaped `run()` (now contained, fallback receipt); process liveness via a readable start token is wrong while any handle is held (an exited process still reads) so wrapper and checker now use exit-code aliveness plus token; FORCED_STOP outranked UNCONFIRMED_EXIT (reversed); an IPv4 port-offset error in the listener table was found by layout review before it ran. Pre-fix copies retained in scratch (`p10-obs-*.before-fix*.py`).
2. A 10-mutant loop exceeded the 600 s foreground limit and continued in the background; it completed (all logs retained).
3. Small scratch writes occurred outside a live reservation: the initial `mkdir`/log appends under `p10-obs-prep/logs` (hold-proof log, frozen-hash log) and one test-file tweak after the group-9 proof. Everything else in scratch ran inside a reservation owned by the writing process.

## Known gaps (not demonstrable without a real OBS)

OBS 32.x input and filter kind ids (`color_source_v3`, `text_gdiplus_v3`, `scroll_filter`), their settings names, the websocket response shapes (`GetStats` incl. availableDiskSpace, `StopRecord.outputPath`), that the scroll filter really moves the text, WM_CLOSE reaching a hidden `--minimize-to-tray` window, muxer-flush timing, obs64's real stdout/stderr and Windows firewall behavior are unverified; kind discovery refuses closed (CAPTURE_SOURCE_UNAVAILABLE) with no substitute source. Real recording bytes and real OBS render/encode cost are unmeasured (proxy only). `check` shares only OS/ffprobe primitives with the wrapper, and C13's model identity is a string check; whether the job really ran on gpt-oss is root's and the reviewer's reading of the job record. C12 can fail for an unattributed writer (as in P07 with the Bestiary player). Copying and hashing 542 MB twice delays `ready.json` by the copy time. The wrapper session must stay alive for the whole run or its reservation turns UNCERTAIN. Preflight cannot see OBS processes of other sessions beyond `tasklist`; ports use the owning-pid table. The sampler's own load is a confound recorded, not subtracted.

## Review checklist for the pre-run reviewer

Confirm the requirements hash and that it predates the wrapper; read `Capture.start/stop/_exit_owned/finish/run` for ownership, positive stop and settlement; check no name-based kill and no bypass of the governor; confirm the sources are OBS-owned only; check the disk formula and that the root hold covers the cohesive outputs but the run root needs root's own reservation; and decide whether the inherited 20 s/35 s liveness bounds and the 2 s sampling interval are acceptable.
