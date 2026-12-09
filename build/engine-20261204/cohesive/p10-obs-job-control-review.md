# P10 OBS job-control helper: independent review (read-only)

**Verdict: `submit` is acceptable. `advance` is NOT READY for the first dispatch: one blocker (B1) and one important fix (I1) are small and must go in first.** The rest are bounded fixes or disclosures. No useful-output claim is made by the helper itself, which is correct.

Target proved first: `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`. Helper sha `a57359cc…dacb4` (92 lines) matches the brief; contract sha `6b6ee5b3…1993` matches. Root hold `dk-bb2e4055a3ec` was RESERVED, pid 21792, token `134410452943140077`, with a live matching start token, through a closed ReadOnlyStore immediately before each of the two report writes. Nothing was executed: no tests, model, OBS or Store mutation, and I changed no helper or source. Read: the helper, `p09-runtime.py` (`checked`, `observed`, `flags`, `no_foreign_work`, `advance`), the wrapper's marker/session/ready/owner interface and the checker's use of the markers, `source_workflow` (`submit`, `_hydrate`, `next_runnable`, `_park`), `supervisor._step`, `workflow_graph.advance`, `side_tasks.runnable`, `m2_model.reserve_attempt/campaign_*`, `disk_admission.reserve/_admission`, and `body_jobs.identity_state`. Probes were read-only reads of the canonical store (evidence class below: **R** = read-only probe of live data, **S** = static).

## Blocker

**B1. `advance` never leaves its loop when the job parks in `PREPARATION_REPAIRABLE` (S, plus R for the state names).** The reused p09 loop treats only `BLOCKED`, `NEEDS_RECONCILIATION`, `AWAITING_CHECK` and `PAUSED` as parked (`p09-runtime.py:131`). `source_workflow._run_claimed` also parks in `PREPARATION_REPAIRABLE` (`PreparationRepairable`: missing region anchor, asset or packet over the input limit, which is not a terminal state and is never picked by `next_runnable`). In that state `parked` and `watched` are both false, so `while True` spins at 0.1 s with `pause=False`, no `job-finished.json` is written, and OBS keeps recording until the wrapper's own allowance. This is the "parked path" the interval must cover, and a preparation refusal is plausible on the first real run (staged asset plus 5 regions at 2048 input). Fix: add `PREPARATION_REPAIRABLE` to the parked tuple. A state-agnostic form that adds no threshold is "job state not in `SW.TERMINAL`, and `SW.next_runnable(s)` is not the job, and it is not RUNNING/QUEUED". Either needs the p09 loop to change or a helper-local copy of it.

## Important

**I1. Pause/hold restoration is not fail-safe (S).**
- (a) `ctl.advance`'s `finally` calls `flags(...)`, which asserts the SAME owner and `identity_state == alive`. If the supervisor exits or is replaced during the interval (the loop's own `assert alive` also routes into this `finally`), the assertion replaces the real error, the trace is never saved and `CTL.pause` stays False, because `advance` cleared it at the start. A restarted registered supervisor would then run unattended, outside the markers and the capture.
- (b) A hard kill of the helper (harness timeout, console close) never reaches any `finally`.
- Fix: in the helper's own `finally`, independent of `ctl.advance`, read the CTL and, if `pause` or `maintenance_hold` is not True, call the existing unconditional seam `SV.control(CAN, pause=True, maintenance_hold=True)` (p09 `restart()` already uses it); put `control_after = s.get(SV.CTL)` in the receipt; run detached with a harness timeout longer than the longest interval; document the manual recovery command.

**I2. "Only intended runnable work" is checked once, and only for the first runnable job (R+S).**
- (a) `SW.next_runnable` returns the FIRST runnable id in `source/jobs` order. `no_foreign_work` (`SW.next_runnable(s) in (None, JID)`) therefore cannot see a foreign runnable job queued after ours. It would run as soon as ours parks or ends, before the 0.1 s re-pause. Fix: at advance start, assert the list of source jobs with state in QUEUED/PAUSED/LEASE_EXPIRED and `desired_state == RUNNING` equals `[JID]`.
- (b) `ST.runnable(s)` and `OL.actionable(s)` are asserted once before the unpause, but the in-loop re-check (`no_foreign_work`) covers neither. The supervisor drains side tasks at idle and at source-step boundaries, and runs `oplearn_submit/watch` at idle. Add both (plus `W.next_runnable`, already in `no_foreign_work`) to the loop re-check.
- Current canonical state is clean (R): CTL `{hold True, pause True, stop False}`; INST pid 11088 alive; `SW.next_runnable` None; legacy jobs COMPLETE/FAILED only; `ST.runnable` False; `OL.actionable` []; pending hooks 0; one workflow graph, DONE; no non-SETTLED model lease; checkpoint None; campaign authorization present. One source job is `BLOCKED`/model and one `PAUSED` with `desired_state PAUSED`; neither is runnable.

**I3. Binding pins that the contract sha does not cover (S).**
- (a) The contract runs `p09-public-log-check-v2.py` (sha `9f51fe87…a9c7b` now) and puts a 120-file support tree on `PYTHONPATH`. The contract sha pins only their paths and the helper hashes neither. Add the checker sha and the support file set at submit and again at advance.
- (b) `capture_hold` trusts `session.json`. Add: `session['requirements_sha256']` equals the frozen requirements sha, `session['run_root']` and `ready['run_root']` equal `run`, and `session['pid']/token` equal the reservation's `pid/token`. After the B1/B2/I1 wrapper fix, also the re-pinned wrapper sha.
- (c) Before writing `job-started.json`, assert `control/abort.json` and `receipt.json` are absent. A stopping wrapper is still "alive" to `capture_hold`.

**I4. On-disk hashes are proof of the files, not of the loaded supervisor (S+R).** `ctl.checked` compares 131 files to `p09-operational-ready.json` (all match now, R), but the running supervisor (pid 11088, token `134410636329346762`) loaded its modules at start. After any integration (the maintenance-scope, line-reply or reviewed SW changes), the hash check will correctly refuse until the proof is regenerated. But regenerating the proof without a restart would pass with stale loaded code. Fix: assert the supervisor's start time (from its token) is later than the newest mtime among the pinned files.

**I5. Pre-start failures leave OBS recording (S).** `checked`, `no_foreign_work`, the capture proofs, the ledger reservation and the marker write all run after OBS is already recording. If any of them refuses before `job-started.json`, nothing tells the wrapper, which records until its allowance. Write `control/abort.json` with the refusal reason in that path (the wrapper reads `abort.json` in its loop). The ledger reservation and run receipt should record it.

**I6. Global attempt-ledger admission: correct target, thin guard (R+S).** The ledger is `C:\Users\ianmy\.hive-spend\campaign-c5d-attempts.jsonl` and its parent equals the helper's hard-coded `Path.home()/'.hive-spend'` (R). `'output'` is a valid `DA.KINDS`, the demand shape and the 8 MiB bytes are valid ints, and the overlap rule only conflicts with other active observed reservations. Remaining points:
- (a) Derive the path from `M.campaign_limits()['_path'].parent` instead of hard-coding it (`HIVE_CAMPAIGN_LIMITS` can override it).
- (b) The ledger shows `used 651 > total 256`, `remaining 0`, `intact True` (R). The run is possible only under the active campaign authorization (`reserve_attempt` skips the caps only then). `checked` asserts authorization once; add `M.campaign_attempts()['intact']` and the authorization immediately before the unpause, so an expiry or tamper refuses before OBS is committed.
- (c) The reservation is disk accounting only. Attempts are still counted by the model path, which is fine.

## Verified without a defect

- **Contract binding (R):** `SW.contract_problems(c) == []`, the asset sha is `82dda0ab…`, and `_hydrate` returns `c` unchanged because the contract has no `invoked_skill_id`, so `read_artifact(contract_ref) == c` is expected true. `exclusive_intent` plus the `next_runnable is None` pre-check prevent adopting another job. `_eff_harness(job, c) is None` is asserted, so the job takes the ordinary resident-context source path. No `SW.run_job`, no executor, no model load/unload. The `ctl.checked` lifecycle script is called with action `capture` only (inherited from p09), before the job.
- **Data shapes (R):** `_netstat_listeners` yields `(address, pid)` pairs and `{pid for address, pid in …}` is right. `identity_state` needs an int pid and a str token. The root hold, INST, DA record and `ready/owner` tokens are all `str`. The hold's pid is `int` and `hold()` compares correctly.
- **Capture proof:** reservation RESERVED, owner (wrapper) alive, run root among the demands; `ready`/`owner` pid+token equal and alive; the listener on 27110 must equal exactly the OBS pid. `owner.json` and `ready.json` are written by the wrapper only after OBS is recording.
- **Markers:** `job-started.json` is written after all proofs and before the unpause, so `dispatched_wall` precedes the dispatch. `job-finished.json` is written in `finally` for terminal, parked and error exits. If the wrapper is already gone, the failure is caught and kept in the receipt (`finish_marker_error`) instead of masking the job result. Writes are atomic (`.tmp` plus `replace`) and covered by the capture reservation, with `save()` re-proving the root hold for each cohesive write.
- **Restoration (normal path):** `maintenance_hold` stays True throughout; `ordinary_maintenance_unchanged` and the checkpoint before/after are asserted.
- **No false usefulness claim:** the marker carries only raw records plus a note that independent whole-result evaluation is separate. `model_identity` comes from receipts that exist only after a reply.

## Smaller notes

- **C13 semantics:** the wrapper checker tests `checker` for truthiness and `gpt-oss` as a substring. The helper's `checker` is always a non-empty dict (`NOT_RUN` or `RECORDED`), so C13 can pass for a failed job. Consumers must read `checker.status` and per-check `status`, as already stated in the p10 review. No new threshold is proposed.
- **Submit ordering:** if an assertion fails after `SW.submit` (state not QUEUED, harness not None), a QUEUED job exists without a submission file, and a rerun is blocked by the `next_runnable is None` pre-check. Print or save the job id before the post-asserts.
- **The checker's own admission:** the checker v2 reserves 96 MiB scratch itself and requires the root hold live when it runs. So its scratch is admitted. The hold must stay RESERVED for the whole interval.
- **The helper has no wall bound.** With B1 and I1 fixed, the state-based exits suffice; the wrapper's allowance and abort cover recording.
- **Preconditions from the OBS review stay in force** (the wrapper B1/B2/I1 fix, no desktop OBS, interactive_obs governor, stdout outside the run root, root-pid arguments). Not re-reviewed here.

## Recommendation

Fix B1 and I1 (with I2, I5 and I3 cheaply) in the helper or its p09 loop copy, re-pin the helper sha, and send me that diff only. The wrapper fix is separate. Until then run `submit` only, which has no interval effects beyond one QUEUED job under a held, paused supervisor.

Usage: native tokens and cache unknown. Actual model: Claude Sonnet 5.5 (high), authorized subscription, $0 extra. No nested agents, polling, private evaluator/TV inputs, tests, config, supervisor or canonical writes.
