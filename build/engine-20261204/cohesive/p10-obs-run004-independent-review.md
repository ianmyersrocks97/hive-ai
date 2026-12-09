# P10 OBS run-004: independent final evidence reconciliation (read-only)

**Verdicts:**
- **Capture rehearsal run-004: ACCEPTED_MECHANICAL confirmed.** It is consistent across the receipt, raw samples, canonical records and process state.
- **Useful job `sj-106ff9f84c6e`: FAILED, correctly. No accepted delivery and no useful-output claim.** It is proven to have run on the ordinary resident gpt-oss route, with an exact ledger join and no double count.

No full P09, P10 or P12 acceptance, and no quality or speed claim. Two evidence-only observations: R1 (allowance-signal lag) and R2 (GPU free derivation).

Target was proved first: `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f…`. Root hold `dk-bb2e4055a3ec` was RESERVED (pid 21792, token `134410452943140077`) and equal to the live start token, checked through a closed ReadOnlyStore immediately before writing these files.

Actions: reads, hashes, closed ReadOnlyStore canonical reads, pid liveness checks and one ctypes listener-table read. No tests, reruns, native processes, model or OBS calls, or writes beyond these two files.

## Identities

| item | sha256 |
|---|---|
| wrapper `p10-obs-capture.py` (root's escaped-FilePath repair) | 3a42903dd4551baee8d82a3585ea318fc6d2d4b09208611fa326a83615dc6bc2 |
| checker `p10-obs-check.py` (frozen) | 808345e31f20a36d2e8e2da1a1cc96566a7c4c3e04ddbde3ef9a779e7907ce55 |
| requirements (frozen) | 1a6d732b356526e029292b281c08460ae5812d19270e5764ff40601026511025 |
| controller `p10-obs-job-control.py` (unchanged) | 17f8ab02e4b2906717b02ef8679212734de6257ac7fefde3c3fad1141a448104 |
| contract | 6b6ee5b3965c45dd41ab8222f645faf7ed268460ec457ec6ad0856b1e71a1993 |
| root output-path review | 5e3b63ecf1d1a181bafc4c7773effd255c82c7d53e35ae02e74e954deae7fde7 |
| mechanical check | 5600f2a575aa23ead19df2a651c8793e1cf74608bdb388d3d89748d3db1521d0 |
| run-004 receipt | 58f7f77290322abc08b9c03b517396444bc70b202092e4a3b9234263d6a13536 |
| recording `out/2026-12-06 14-48-17.mkv` | c479e670f3a5bcc25bbfd57c9982ce40f2f9a9b2bd496660aca7b7305d52f1cd |
| frame evidence | 008f9e27f80acc706582f7574c3e5694a65162837b517476ccf7f291ae0af252 |
| controller receipt `p10-obs-useful-run-1796597360368144700.json` | df4d59560e6c93ac27516c50d147e9e058ee1386ae11947468b28847c599fcc2 |
| run004 launch / controller-launch / preflight / predispatch-profile | aff50928… / a918bb8b… / dbb2fe62… / 088df0bd… |
| job check logs 1/2/3 and check-result 1/2/3 | eaa3a93a… 04648d7f… 3f8009a3… / 9ff466c7… 1eeb50bd… a0da6c67… (listing order) |

I did not diff the wrapper repair against `58ef99ff`; the root's review covers that. The supervised C1/C2 conditions held: there was no pre-start failure, and the wrapper did not end before the job.

## Capture (run-004)

- **Receipt:**
  - status CLOSED_CLEAN, 33 rows, no failures;
  - stop reason `job_finished`, graceful exit 0, exit confirmed;
  - job closed after confirmed exit, record inactive observed, listener after empty;
  - recording stable, decoded in full: 1912 frames, 720×1280, 63.733 s, 3,781,234 B.
- **Mechanical check:** C01–C16 all pass, verdict ACCEPTED_MECHANICAL.
- **Interval (recomputed):**
  - dispatched 1796597326.5222, finished 1796597360.3340, so the **job interval is 33.8118 s**;
  - record started 1796597297.2875 (before dispatch); stop 1796597361.0276 (after finish);
  - rows: 15 before, 17 inside, exactly 1 after.
- **Counters (observational only, no threshold):** render and output frames each advanced by 1865 over the sampled span, with skipped frames 0 → 0. Decoded 1912 versus the last-row OBS `outputTotalFrames` 1909, a +3 tail after the final row. Stream inactive in every row; owner listener OK in every row; no unavailable fields.
- **Protected set:** 1317 files before and 1317 after, identical. C12 passes.
- **Governor:** `interactive_obs` at first and during. `local_inference` admitted; training and CPU demand refused with "interactive OBS profile excludes …". After the run (OBS gone), all three are admitted. Recorded verbatim; this is observation, not acceptance.
- **Holds and processes:**
  - wrapper disk `dk-f7de58f91ce6` (`p10-obs-run-004`) is RELEASED/ok, with out growth 3,781,234;
  - controller ledger hold `dk-d348bc45d879` is RELEASED/ok;
  - the job's disk `dk-483b1abc28b3` is RELEASED/**error**, which matches the activated terminal-v2 rule for a completed exhaustion failure;
  - the only active disk record is the root hold;
  - wrapper 28828, OBS 22524 and controller 9616 are not alive with their tokens, and no listener is on 27110.
- **Controller:**
  - same owner `sup-3416-b8004d` (pid 3416, token `134410670836214207`), started after the newest pinned source;
  - transitions QUEUED → RUNNING → FAILED, then observer stop `terminal`;
  - restore wrote only `pause: true`, keeping `maintenance_hold` true (`held_confirmed`); CTL now pause and hold true, stop false;
  - checkpoint unchanged, no unfinished model leases;
  - campaign authorization `hive-autonomous-20261204`, ledger intact.
- **Prior runs retained:**
  - run-001 FAILED (runtime file set: extra `portable_mode.txt`);
  - run-002 FORCED_STOP (GetVersion not ready);
  - run-003 FAILED (no recording bytes).

## Useful job: route, accounting and why it failed

**Route (exact join):** three raw `model_calls.jsonl` rows map one-to-one to `propose#1..3` receipts and canonical leases `rl-4b279873f63f`, `rl-e097db3cd24f`, `rl-a8d4b29e5a56`.
- Each request and response is `openai/gpt-oss-20b`, path `/api/v0/chat/completions` (LM Studio stats), `max_tokens` 30720, **no `hive_binding`**, so not the base-only or adapter route.
- Each lease is `local_inference`, `resident_context: true`, `model_id openai/gpt-oss-20b`, `context_length 32768`, owner pid 3416 (the registered supervisor), SETTLED/ok.

| attempt | started | latency s | prompt | completion (of which reasoning) | lease settled in/out/active_s |
|---|---|---|---|---|---|
| 1 | 1796597347.397 | 3.312 | 1074 | 565 (464) | 1074 / 565 / 3.609 |
| 2 | 1796597353.862 | 0.922 | 1383 | 130 (26) | 1383 / 130 / 1.079 |
| 3 | 1796597357.818 | 0.890 | 1378 | 136 (43) | 1378 / 136 / 1.031 |

- **No double count:** job usage in 3835 = Σ prompt; out 831 = Σ completion; active_s 5.719 = Σ lease active; calls 3.
- The campaign attempt ledger moved from 651 (pre-marker) to 654 now, exactly 3.
- The usage ledger has three reservation and settle pairs at $0.
- **Cache is not exposed.** `cache_count_available: false`, and the usage has no `prompt_tokens_details`, so the ledger's `cached_read_tokens: 0` is a default, not a measurement.
- All three calls fall inside the job interval. The first call comes about 20.9 s after dispatch (prepare and packet; job disk growth 78,157,519 B).

**Why it fails (whole results, frozen public checker v2: 3 targets plus 17 retention):**

| attempt | edit to `src/hive/outcome_learning.py` `_PROTECTED` | targets | retention |
|---|---|---|---|
| 1 | add `"reserved-vram"` | 0/3 (`not_opened_protected_path`) | 17/17 |
| 2 | revert attempt 1, a net no-op | 0/3 | 17/17 |
| 3 | **remove `"reserved"`** | 3/3 | **10/17** |

Attempt 3 unblocks the real `…reserved-vram-check.log` targets by deleting the reserved-input protection. That makes the reader *attempt* reads (`no_read: false`, status `unreadable`) on seven safety cases: protected-reserved-input, wrong-placement, traversal-placement, spoofed-role, file-symlink-spy, resolve-escape-spy and junction-escape.

The retention set correctly refused that trade. There is no accepted delivery, and **attempt 3's edit must never be taken as a fix**. A correct repair needs a precise path rule; the substring tuple is the root cause. Nothing protected was disclosed: those reads came back `unreadable` on synthetic fixtures.

## Evidence-only observations (no new test)

- **R1. The out-allowance signal lags the real bytes.** OBS `record.outputBytes` read 1,715,140 at row 16 and 3,664,694 at row 32. The on-disk `dir_bytes(out)` stayed at **421,888 from row 16 to row 32**: Windows does not refresh the directory size of an open file. The wrapper's B2 allowance check uses `dir_bytes`, so during long recordings it can under-read by a large factor and detect an out overrun late.
  - Irrelevant at run-004's scale (3.8 MB against a 668 MB allowance).
  - Before any long capture, judge the allowance on `max(dir_bytes(out), record.outputBytes)`.
- **R2. GPU free is derived differently in the two sources (MiB on both).**
  - Wrapper rows (`RP._gpu`) carry only used and total (12941 / 16303), so a reader computing free gets about 3362 MiB.
  - The governor's `LP.measure` reads nvidia-smi `memory.free` directly: 3057 (during), 3067 (first), 3066 (predispatch).
  - The roughly 305 MiB gap is driver-reserved memory, not a unit error. Quote the governor's value for admission statements and never treat total−used as free.
  - Also: OBS `availableDiskSpace` is in MB (about 13531), while the row's `free_bytes` is in bytes.

## Not claimed

- No useful-output, delivery or specialist acceptance.
- No full P09, P10 or P12 acceptance.
- No quality claim beyond decodability; the scene contains only synthetic sources.
- No speed or slowdown claim, since there is no matched baseline.
- C13 (`gpt-oss`, `FAILED`) is a string binding only; the route proof above comes from the raw joins.
- I did not inspect the frame PNGs (root viewed frames at 3, 35 and 59 s); I verified only the evidence file hash and that the recording sha matches.

Usage: native tokens and cache unknown. Actual model: Claude Opus 5.5, authorized subscription, $0 extra. No subagents or polling.
