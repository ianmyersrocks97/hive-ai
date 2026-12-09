# P09 base-only CPU source route: independent pre-run review

Verdict: **NOT READY TO RUN AS-IS. One blocker (B1) needs a small source fix first. Two important fixes (I1, I2) should go in the same change.** The core lifecycle is sound: startup → claim → send → close, gate and lease order, and unknown-outcome holding. The critical eligibility question resolves in the route's favour (see E). No acceptance or qualification is claimed. Nothing real was run (no torch, model, server or GPU).

Target was verified as the first shell action: cwd and git root `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`. Dirty P08/P09 files were left alone. All five owned hashes match the brief (m2 `31198845…`, SW `6aae7c39…`, SV `86c4ec68…`, SMS `e1e8bafb…`, test `f0b026c7…`), and AR `643ee816…` and AL `374730b4…` are unchanged. I diffed m2 and SW against the frozen run003 copies (`p09-run003-frozen-source`, `b7d0a441…` and `0894096e…`) and SV against `D:/hive-jobs/sj-f732ca364858/work` (`05c5ea57…`).

Write authority: `dk-bb2e4055a3ec` RESERVED, pid 21792, token `134410452943140077` equal to `_start_token(21792)`. I checked this through ReadOnlyStore (explicitly closed) before the probes and again immediately before writing these two files.

## Static vs reproduced

| item | evidence |
|---|---|
| E: eligibility with a live CPU parent | **REPRODUCED** (fixture accounting, same `_check`/`status` code as canonical) |
| B1: unverified base-only reply recovered and applied | **REPRODUCED** (`SW._recover_reply` on the reviewed bytes) |
| I1: stale `work_lease` gives the service a 1 s lease | static (arithmetic on `_launch`), certain |
| I2, N1–N4, preconditions | static |

Probes: `C:/hive-work/p09-checks/p09-base-review2-20261206T113917/probe-result.json`, under my own reservation `dk-3f63e4b63b1e` (RELEASED ok). An earlier probe, `…/p09-base-review-20261206T112728` (`dk-9160967b18bf`, RELEASED error), failed while copying a before-bytes overlay because of over-long `.hive` paths. Its partial `overlay/` directory is still in that scratch path and was not deleted. That baseline was meant for the 4th test, which root has since corrected in tests, so it was dropped.

## E. Critical uncertainty: does the first job admit with the GPU idle? YES.

`_run_claimed` calls `RL.eligible(s,1,1,1,"local_inference")` with no `physical_demand`, so device = gpu. `_check` counts only `status()["live_by_device"]["gpu"]`. The SMS parent (Operation lease, `physical_demand.device=cpu`) and every joined child are in the `cpu` list.

Reproduced results:
- With the parent alone: `eligible` returns `(True, None)`.
- With parent and joined child: `(True, None)`. `live_by_device`: `{cpu:[parent,child], gpu:[]}`.
- A second CPU parent is refused ("another lease is live").
- One live GPU lease makes `eligible` return `(False, "another lease is live")`.

So the first job admits whenever no GPU lease is live. Idle resident gpt-oss holds no lease. **No shared fix is needed for the first run.**

Warning on the author's proposed CPU-aware eligibility: passing `physical_demand=CPU0` to `eligible` without also excluding the parent rid would make the job **block on its own parent** (cpu list ≥ gpu_concurrency 1). Do not adopt a partial version. Cost of the current order: if a GPU lease is live at claim, the job parks BLOCKED/resource (not auto-looped) after one wasted model load.

## Blocker

**B1. A discarded or unverified base-only reply is resurrected by step reconciliation and its edits are applied.**

`Model.call` writes `status: ok` to `model_calls.jsonl` *before* it checks the response model id and the binding echo. `source_call` then runs `finish_call`, which can raise `ServiceError` after settlement (after-listener not owned, engine not base before/after, model id, echo). `_propose` turns that into `Blocked`. `_step` marks the step `FAILED_RETRYABLE`, and `_step` reconciles both `STARTED` **and** `FAILED_RETRYABLE` steps through `_recon_propose → _recover_reply`. That function accepts any matching `ok` row. It attaches `SMS.recovered(...)` but never gates on it.

The same happens after a process death between the ok row and `finish_call` (job resumes as RUNNING with a dead owner).

Reproduced:
- echo equal, no `after` event: receipt returned with edits, `live_service_proof: false`.
- echo **mismatched** (runtime pin differs): receipt returned with edits, `binding_verified: false`, `live_service_proof: false`.

This breaks the design's "a failure after settlement discards the reply" and the requirement that a recovered reply never qualify unverified identity.

Smallest fix (source_workflow `_recover_reply`, plus one condition in SMS `recovered`):
- In `recovered()`, match `after` only when `e["request_sha256"] == row["request_sha256"] and e.get("binding_verified") is True and e.get("request_binding") == pin`.
- In `_recover_reply`, when `request_body.hive_binding` is not None and `not (svc.live_service_proof and svc.binding_verified)`, `continue` (skip the row) instead of returning it.

Outcome:
- ServiceError case: the call lease is already SETTLED, `_recon_propose` returns None, and the call is re-dispatched under a new op key and a new service. The old usage stays booked.
- Crash case: the lease is RESERVED or UNKNOWN, which gives `NeedsReconciliation` (correct).

Unbound and ordinary recoveries keep their exact behaviour.

Add one test per case: the two probe cases above must return None.

## Important

**I1. A stale `work_lease` gives the service a 1-second lease, so resumed jobs always BLOCK.**

In `_launch`, `timeout_s = int(min(LEASE_S, max(1.0, wl["expires_at"] - time.time()) if wl.get("expires_at") else LEASE_S))`. `job_service` runs *before* the claim. `next_runnable` returns PAUSED, LEASE_EXPIRED and dead-owner RUNNING jobs, which normally carry an *expired* `work_lease`. The arithmetic gives 1 s; then `deadline = hard - 30 ≤ now+1`, so `_launch` refuses, the service is unavailable, and the job parks BLOCKED/model at propose. `_run_claimed` would have renewed the work lease to now + LEASE_S.

A fresh QUEUED job (`work_lease: None`) is unaffected, so this does **not** block the first run.

Fix (one line, mirrors `_run_claimed`):

```python
left = wl["expires_at"] - time.time() if wl.get("expires_at") and wl["expires_at"] > time.time() else SW.LEASE_S
timeout_s = int(min(SW.LEASE_S, max(1.0, left)))
```

**I2. Base-only cap and size violations fail the job terminally instead of parking it.**

`source_call` raises `ValueError` when contract limits exceed 2048/512, and `PromptTooLarge` when `prompt_bound(messages) > in_limit`. `_propose` catches neither, so `_step` marks the step FAILED and `_run_claimed`'s generic handler marks the job **FAILED terminal**. That is safe, because nothing is sent and the lease is settled with an error, but it is unrecoverable.

For the first run, treat this as a precondition: contract `limits.in ≤ 2048`, `limits.out ≤ 512`, and `M.prompt_bound(built packet messages, schema) ≤ 2048`, checked on the frozen packet before submission. Optional later: map these to `Blocked(kind="model")`.

## Nits (no run impact)

- **N1.** A `check_pin` mismatch raises plain `M.Refused`, and `Model.list_models` id mismatch raises `M.Invalidated`. Both land in `_propose`'s third clause, whose next action reads "load openai/gpt-oss-20b in LM Studio", which is misleading for base-only. Fix: raise `ServiceRequired` from `check_pin`, or branch on `SMS.service_for(...) is not None`.
- **N2.** When `finish_call` raises after an ok settlement, `_bump` is skipped. Job-level usage then undercounts, though the canonical lease ledger is correct.
- **N3.** The service starts before the claim, the disk admission and eligibility. An early park (Busy, GPU lease live, disk refused, held pause) costs one CPU model load, about 5 GiB RAM for its lifetime. The service also lives for the whole `run_job` (apply, checks, delivery), not only for propose. It is fail-closed but holds RAM and threads while checks run, and the YieldMonitor RAM floor can kill it mid-job. That is harmless, but it wastes the load if a second propose follows.
- **N4.** When the job's route comes from a job-level harness override (contract `harness` absent), `job_service` still starts a service that `_propose` never uses. Cost only.

## Verified as correct (not just repeated from the author)

- **Order inside `source_call`:** service `before_call` (pid/token, open, deadline, owned listener), then caps, then `apply_backend` (pre-lease), then ONE `RL.reserve` (local_inference, `hold_model peft:<base>`, CPU 0/0, `occupancy_parent`), then `Model(occupancy_parent=parent)`, then `check_pin(model._adapter_binding())`, then `before` event, then `ticket`. In `_gated_fetch`: `validate_ticket` (re-runs `_occupancy_parent`), the bound-ticket check (parent equals the Model's parent, `occupancy_model == peft:+pin.base_id`, CPU 0/0), then `claim_ticket`, then send. The LM Studio `MD.loaded` call is skipped only on this path. The ordinary, harness and gpt-oss paths build `Model` and call `source_call` with byte-identical arguments (no `service` kwarg is forwarded unless a bound context exists).
- **PeftEngine/Serving shape:** `/v1/models` lists `dispatch_label`. The Serving `_bound` generic label plus validated pin selects `adapter_id None`. The 200 reply carries `hive_binding`, `hive_cache`, and `hive_engine.adapter_state_before/after`. A 500 includes `hive_engine` and an int `http_status`, so outcome is `error` (settled, not held). `finish_call` reads `request_body`/`response_text`/`request_sha256`/`response_sha256`, all of which `Model.call` writes. `adapter_binding_verified`, `hive_engine` and `hive_cache` are returned for bound requests. `_launch` matches `run_fixture`'s serve section: `child_env` (CUDA -1), `worker_argv`, start token taken from `job.records()`, `ready.pid`, `binding_mismatch`, `owned_listener` (launcher chain). No train or `run_fixture` path is reachable.
- **Unknown outcomes / missing exits:**
  - A timeout without HTTP status settles the child UNKNOWN, and `Blocked` model-timeout follows. At close, `Operation` kills the job, confirms exits, `_settle_joined` charges the child in full (`error`), and the parent settles. On rerun, `_recon_propose` sees SETTLED and safely re-dispatches.
  - Exits not confirmed: parent and child stay UNKNOWN (CPU only; GPU admission unaffected, per E) and disk stays UNCERTAIN. Later base-only jobs are refused until `reconcile_occupancy`.
  - A close failure is recorded as `source.cpu_service_close_error` and never reaches the supervisor loop.
- **Deadline/watchdog:** `hard = min(op timeout, lease expiry)`. The YieldMonitor kills at `hard`. `ctx.deadline = hard - 30` refuses new sends, and `dispatch_deadline` is the min of call, service and caller deadlines. Parent expiry mid-job moves it RESERVED → UNKNOWN through `_reconcile`; the owner's positive settle at close still releases it (same pid/token).
- **Stale bindings:** the fence must carry the claimed `{owner,pid,token,generation,requirement_revision}`; `_claim` provides all five. A re-fence or new generation refuses, and a context in another process or after close refuses.
- **Default/harness integrity:** `job_service` yields None for non-base-only or harness contracts. `SMS.service_for` returns None unless CURRENT is set *and* the backend is base-only. The supervisor's `orders().run_job` path and `executable_skills` direct `run_job` are untouched; a base-only contract there yields `ServiceRequired`, then BLOCKED, with no fallback.

## Canonical slot reuse (root proposal `p09-base-route-backend-proposal.json`, sha `4587176d…`, NOT applied): acceptable, with conditions

1. **The base record is absent today.** `C:/hive-work/demo/c5d/artifacts/48eef8bc…a5f.json` does not exist (checked). The slot note says it will be added. Root must confirm that `Store.put_artifact(base_record)` returns exactly that ref (content addressing depends on serialization), then dry-run `SMS._resolve("hive/qwen3-0.6b-base-only")` after config apply. That runs no launch and no torch.
2. `SP.active(c5d)` and `current_checkpoint` are store-global. Read-only now: `SP.active=None`, `current_checkpoint=None`, `Checkpoints.is_fixture()=False`. Any future activation of a canonical checkpoint (P08/P09 learning) disables the base-only route; it fails closed to BLOCKED. That is acceptable and should be recorded as intended coupling.
3. Service roots are `C:/hive-work/demo/service-<nonce>`, outside c5d. C: has about 19.8 GB free, and Operation demands about 260 MiB plus the canonical record. D: (HF cache, read-only) is at 100% with about 5.7 GB free; nothing is written there.
4. The entry checks out: id `hive/qwen3-0.6b-base-only`, `adapter_scope base_only_baseline` (the run003 `peft` entry stays `plumbing_fixture`, so its path is unchanged), endpoint `http://127.0.0.1:27121/v1` (must be exactly `/v1`; port must be listener-free), `file` parent equals the revision snapshot directory, `bytes` 1503300328 (giving 5017 MiB), zero pricing present, runtime `992c414…` (engine AR `643ee816…`, soup Python).

## Safe preconditions for the first real run (in addition to fixing B1, and ideally I1)

- Source hashes frozen at the fixed bytes; the supervisor restarted onto them.
- Config and approval applied with gate `[]`, the base artifact present in c5d with the exact ref, and `SMS._resolve` dry-run OK.
- No live GPU lease at claim (E). No CPU or UNKNOWN occupancy (`RL.status().live_by_device.cpu == []`, `physical_holds` empty). No `lifecycle_unknown` or `resident_uncertain`.
- Either an active campaign authorization, or `remaining.active_s ≥ 1800 + call timeout + margin` (the parent reserves 1800 active-seconds).
- OBS (`obs64.exe`) not running. Measured idle cores ≥ 4 and RAM ≥ `ram_reserve_mib + 5017` (`python -m hive.adapter_runtime host`; this does not import torch). Port 27121 free.
- A fresh QUEUED job (`work_lease None`). Contract limits ≤ 2048/512, packet `prompt_bound ≤ 2048`, no `resident_context`, `collect_stats`, `background` or `trial`.
- On the real run, check: one parent (`local_training`, CPU 5017/4, `peft:48eef8…`, `until_completion`); joined children at CPU 0/0 with the same pid and token; `service_calls.jsonl` before/after events with `binding_verified: true`; `report.json` closing with exits confirmed, parent SETTLED, disk RELEASED; gpt-oss still resident with no GPU lease taken.

## Root's test corrections

Root reports the four prior failures are closed in tests only (54/54 at `p09-checks/operational-20261206T112521`, report `cohesive/p09-base-route-regression-corrections.json`). I did not re-run or re-read those. The postdispatch test file now sets `_source_dispatch_started` in its fake, consistent with root's description. I flag no source regression from that test.

Usage: native tokens and cache unknown (not measurable here). Actual model: Claude Opus 5.5, high effort, authorized subscription, $0 extra. No nested agents, polling, private evaluator, reserved TV, P08 private inputs, brain, config, approval, supervisor, job or canonical mutation, other than my own two scratch disk reservations, both RELEASED.
