# P09 adapter corrections + root shared serving boundary: independent pre-serving review

**Verdict: NOT YET SAFE for the live run as `run_fixture` stands. The root integration (physical demand, per-device slot, occupancy join, m2 binding, checkpoint pins) holds up. Four defects in the author's `run_fixture`/`Operation` lifecycle (B1-B4) need small edits first, and the engine-hash order (B5) has to be respected.** After those edits, a new CPU fixture can run. Ordinary *gated* requests need a further set of changes (G1-G3) that do not exist yet. This is not a specialist-eligibility claim. Nothing was run: no torch, model, supervisor, test or config write, and no private media, held evaluator or reserved TV read. Findings come from source and retained evidence. They are *not* reproduced, because the brief said no new tests.

Source `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87` (verified as the first shell action and again before writing), accepted dirty P08/P09 tree preserved. Root hold `dk-bb2e4055a3ec` was read through a closed `ReadOnlyStore` on `C:/hive-work/demo/c5d`. It was RESERVED, pid 21792, token `134410452943140077`, equal to the live `resource_leases._start_token(21792)`, both when the review started and immediately before these writes. Python was always the explicit 3.11 with `-B -X utf8`, and no .pyc was written.

## Source hashes (sha256, identical before and after the review)
| file | sha256 |
|---|---|
| src/hive/local_profile.py | 8b464290bbc256672bc31f2d6f9d77b01c82b5238e2b786fe265295bb6d3b972 |
| src/hive/resource_leases.py | de62ab7ceb6db9ad6c9fd76a4896fc13f3b0ff3f873fbb1652cab50b17c8b938 |
| src/hive/m2_model.py | efef1c5bd62ef2a269ac03e4e8f395c78dfd92f16504bf51526e41a54939b106 (the author's report lists `2161c2b7…`, so root edited it afterwards) |
| src/hive/selection_pipeline.py | b66e5ea23df17851480da225fd64387921f74ff00a2a8d4eb42911c32b6e47f0 |
| src/hive/checkpoint_manager.py | c06438131f72b69a41446cf67e09639d70fd65d23d7eac04f8a0e180d780c0b4 |
| src/hive/adapter_runtime.py | 34340c4a1963468277306e129edb53335e15bd2c19065d96be5c1407e52bb9a2 (matches the fixes report) |
| src/hive/adapter_learning.py | 6c1ed81c38209b40b53daaed82def490b0be067065cca6b88f512bdcac328bf1 |
| src/hive/model_registry.py | 7ef7bb9c27e54c77a489ca98a2d930c16c018c25f080ec72187ce7ca5563171a |
| tests/test_physical_demand.py | e26840d6862e661c09d48cd6edda5a92b4e6c27afa32e3cb373386c147225d23 |
| tests/test_adapter_selection.py | 9138ca476e80d6f932348be8414b12f3fb592bf3291bb1383c131bb8b26f7c66 |
| tests/test_adapter_lifecycle.py | a0f2f04e998de591b7332096f0b0e24c4c4ca192ccf5ddbcd21b8b5b95fad137 |
| tests/test_adapter_binding.py | abcfec664cf647502891dcbc9e3deb17b73a113b63ec4ff9b255c2b7289fbc7a |
| configs/model_dispatch.json | 7faad1efed63ea3de30542dc4cb581a87225994ee7598dfc789ff43462455b0b (unchanged since the first review: no PEFT backend entry exists yet) |
| configs/local_profile.json | e69342aa3d543620617cf0791b417d1a4f12bad1cd954fd08299357043ece228 |

## Blockers before the live CPU fixture run (all in the author's `adapter_runtime.py`)

**B1. Final-report lifecycle (root's finding, confirmed and widened).** `run_fixture` ends with `report["active_s"] = op.close(outcome)` and then `report.json` is written (`adapter_runtime.py:720-729`). `Operation.close` runs `RL.settle` and then `DA.release` (`:587-588`). The report is therefore written after the disk reservation is released: outside the reserved bytes and not counted in `observed_growth`.

The sequence in `finally` has more problems:
- `quick_sample()` (`:724`) is unguarded. It raises on a `tasklist` or RAM failure, and `gpu_observation()` is the only guarded call. An exception there skips both the report write and the `outcome="ok"` close. The result is that a fully successful run loses its report and is settled "error" by `__exit__`.
- `monitor.stop()` can block for up to `interval+15` s before any child is confirmed gone.
- The monitor can also trip *after* the work succeeded but before `stop()`, which records a spurious `triggered`.
- `Operation.close` computes `active_s` only after `confirm_exited`, so the report cannot hold the value that gets settled.

Precise fix:
1. Give `Operation.close(outcome, finalize=None)` this order: `confirm_exited()`, then compute `active_s`, then `finalize({"exited", "active_s", "outcome"})` in a try/except, then settle the lease, then release the disk. The settle and release belong in `finally`, so a writer failure still releases (outcome `error`) and re-raises afterwards.
2. `run_fixture` passes a `finalize` that does the post-exit measurements (each in try/except, recording `{"error": ...}`), stops the monitor, and writes `report.json` atomically (tmp file, fsync, `os.replace`) inside `out/`. It also sets `report["finalized_before_release"]=True` and `report["closing"]={"exited","active_s","outcome"}`.
3. `run_fixture` calls `op.close(outcome, finalize=...)` exactly once from its own try/finally. `__exit__` stays only as a fallback and has no writer.
4. The report cannot contain the final SETTLED/RELEASED states, because they come after it. Qualification must read them post-close from the canonical records, which `qualify_plumbing` already does. Add a qualify check that the lease `settled_usage.active_s` equals `report["closing"]["active_s"]`.

**B2. A rerun with an existing operation key runs native children under a dead lease. Derived from source, not reproduced.**
- `RL.reserve` returns a prior lease for the same `operation_key` as `reused=True` when its state is RESERVED, SETTLED or UNKNOWN (`resource_leases.py:951-954`). The docstring says "a caller must NOT dispatch on a reused reservation".
- `Operation.__enter__` (`adapter_runtime.py:567-578`) never inspects `reused` or `state`.
- `run_fixture` derives `op_key` from `root.name` alone (`:665`).
- A same-named rerun after a yield or an error is the *expected* retry path, since the Refused carries a `wake`. It finds the prior lease SETTLED, and the disk reservation (RELEASED) is admitted anew. Training and serving then run with **no live lease and no held CPU slot**.
- An UNCERTAIN prior disk is refused, which is why the existing tests never hit this. The tests only reuse fresh keys (`:174`).

Fix:
- In `__enter__`, refuse unless `lease["state"]=="RESERVED"` and `not lease.get("reused")`. Settle and release on that refusal.
- Add a per-run nonce to the default key (timestamp or uuid).
- Refuse a non-empty `root/out`.
- Add one test: run a fixture Operation to SETTLED, then re-enter it with the same key and assert it is refused.

**B3. Remove `max_steps=48`: agreed, with conditions.** Run-002 met the criterion in 7 steps (`status: criterion_met`), so 48 was never a measured need. The proposal (`max_steps=None`, loop to criterion or yield, no new target) is right, but three more things must change with it:
- **Loop form.** `train_worker` does `range(1, spec["max_steps"]+1)` (`:260`), so `None` raises a TypeError. Use `itertools.count(1)` when `None`. Make the CLI default `None` (`:810`) and the `run_fixture` parameter `None`. The report records `max_steps: null` as criterion-only.
- **Lease-bounded and recoverable.** Today the trainer writes `train_result.json` only at the very end (`:292`). If the criterion never holds, the parent's `proc.wait(timeout)` kills the job at `timeout_s-120` (`:687-688`) and *everything is lost*: no adapter, no per-step diagnostics.
  - Pass `deadline_s` in the spec. It is the remaining lease minus a measured margin for serve load and probes (run-002: load about 16 s plus probes). This is an existing lease control, not a new step target.
  - The trainer stops with a new status `lease_deadline`. It still saves the adapter and result, and `run_fixture` must then refuse to build a qualifying adapter from it.
  - Append each step to `out/train/steps.jsonl` with fsync, so a yield or kill keeps the evidence.
  - Add a stop `diverged` on a non-finite loss or gradient. That is a failure guard and not a target.
  - The parent's kill stays as the backstop.
- **Qualification must require the criterion.** `qualify_plumbing.optimizer()` checks only that the steps are finite with a positive gradient (`adapter_learning.py:221-222`). It never checks `train.status`, so a `guard_reached` or `lease_deadline` adapter could still qualify on the logprob and text probes. Require `status == "criterion_met"`.

**B4. Operation lifecycle edge cases (small).**
- `__enter__` failure after a successful lease settles `error` (right).
- `confirm_exited` failure becomes `unknown` with lease UNKNOWN and disk UNCERTAIN (right, tested).
- After B1, `run_fixture`'s own `Refused` on yield, raised from inside the with block, must still reach `close` with the report written first.
- `main()` catches only `Refused` and `RL.Refused`. `DA.DiskRefused` subclasses `RL.Refused`, so that part is fine.

**B5. Freeze the engine hash before anything is pinned (process blocker).**
- `runtime_sha256` includes `engine_sha256`, which is the whole of `adapter_runtime.py`. The approval's `adapter_slot.runtime_sha256`, the bindings, the dispatch config and `qualify.engine_current` all depend on it.
- B1-B4 edit that file, so its hash will change from `34340c4a…`.
- Order: make all `adapter_runtime.py` edits, rerun the author's 79+10 tests and root's 38, **then** write the dispatch entry, approval, slot and selection records, then run live.
- Any later edit (even a comment) invalidates the evidence.

## Additional blockers for ordinary gated requests (not for the stub-probe fixture)

**G1. A timed-out gated request strands the disk and the CPU slot.**
- The m2 timeout path settles the child `timeout` (`m2_model.py:650`). An until-completion child then goes UNKNOWN and holds its slot (`resource_leases.py:1285-1289`). That is correct while the server might still be running.
- At `Operation.close` the job has killed the server, so no request can still run. But `RL.settle` of the parent then raises `Refused("CPU service still has unfinished joined requests")` (`:1290-1292`).
- That happens at `adapter_runtime.py:587`, *before* `DA.release`, so the disk reservation is never released. `__exit__` retries and fails the same way. The lease is also never settled. A live owner that then exits turns it into an UNCERTAIN disk and an UNKNOWN lease that nothing but a manual store edit can clear.
- Fix: after `confirm_exited`, `close` settles its own RESERVED/UNKNOWN children (where `occupancy_parent == lease rid`) as `cancelled` or `error` at full charge. The evidence is that the job confirmed the server gone. Do the disk release in a `finally`.

**G2. Pre-send refusals leak the child lease (`m2_model.py:632-643`).**
- After `own = RL.reserve(...)` there are three `raise Refused` exits before the `try`/settle block: the dispatch-deadline checks and the `claim_ticket` failure.
- None settles `own`. For an ordinary GPU lease that merely lingers until its 30-minute expiry. For a bound adapter request (it carries `hold_model`), expiry makes it a permanent UNKNOWN hold. That is G1's blocker again, with nothing in flight.
- Fix: settle `own` as `error` with 0/0 tokens on those three exits, since nothing was sent.

**G3. The gated phase does not exist yet, and its constraints are easy to get wrong.**
- `model_dispatch.json` still has no PEFT backend. It needs `file`, `sha256`, `bytes`, a **fixed** loopback `endpoint` port (`run_fixture(port=...)` supports one), `context`, `adapter_slot`, `adapter_scope`, `approval_path` and `approval_sha256`.
- `probe_all` still uses `Model(stub=True)`.
- Gated requests must run inside the `with Operation` block, in the same process, between server ready and the job kill, as `Model(..., occupancy_parent=op.lease["rid"])`. `_occupancy_parent` requires the same pid and start token, so no other process can join.
- The gate must be canonically active. `HIVE_RESOURCE_FIXTURE=1` refuses live dispatch (`m2_model.py:576`), so there is no fixture-store end-to-end for this path. The first real proof charges the canonical envelope.
- Only one joined child runs at a time. Others refuse with "another lease is live" and are not retried. The current 8-thread `probe_all` concurrency check cannot move onto gated `Model` calls. Keep it direct HTTP, or make it sequential.
- Budget: the parent reserves `timeout_s` (1700 s) of `active_s`. Each child reserves its full call timeout, which defaults to up to 900 s. Without campaign authorization this fails the `active_s` check, as the first review's attempt did at 300 s remaining. Construct the gated `Model` with a short `timeout` (for example 60 s).

## Should-fix (not blocking)
- **S1. CPU device claim is caller-asserted.** Any `reserve(physical_demand={"device":"cpu",...})` skips the GPU floor and the GPU slot. Nothing ties a CPU claim to a CPU-only workload. Require `hold_model` starting with `peft:` for any CPU-device lease (`resource_leases.py:922`).
- **S2. No watchdog for hung probes.** The probe phase has no overall deadline (the ready loop is the only wait with a check). `_post` waits up to 600 s and `Model` up to 900 s per call. Have the monitor, or a timer, kill the job at the lease deadline and record it.
- **S3. No owner-death recovery path.** After owner death the job kills the children (tested), but the lease stays UNKNOWN. `reconcile_occupancy` always refuses and `settle` refuses a non-owner (`:1293-1294`). Only a manual store edit clears the slot and disk. The fixes report calls this a gap. It is acceptable only if root knows that a crashed live run needs an operator fix. A small owner-dead reconcile (pid and token gone, `children.jsonl` identities gone, then `settle` error and `confirm_released`) would close it.
- **S4. Post-release writes.** Qualification output, `candidate_record` and selection-store registration all happen after release, outside the disk reservation. Give them their own small reservation, or write them into the canonical records only.
- **S5. Echo-only server identity on a fixed port.** The client trusts any process on the pinned loopback port that echoes the pin. Same-user local impostor risk only. Verify that the listening pid belongs to the job child, or pass a per-run token.
- **S6. Physical re-verification cost.** `verify_candidate(physical=True)` re-hashes the 1.2 GB base on every `_pin_problems`, on `evaluate()` (documented "pure read") and inside the `BEGIN IMMEDIATE` of `_switch`/`_check_revert`. It is correct and fail-closed, only slow. The per-request path uses `physical=False`.
- **S7. m2 weight check.** `check_weights` re-hashes `file` on every call if a caller uses it. That is a large cost with the 1.2 GB base.

## Root integration: verified (source read plus the retained passing tests)
- **`local_profile.physical_demand/check`**
  - `physical_demand` accepts only `{device,ram_mib,cpu_threads,gpu_mib?}`, rejects bool, negative and unknown keys, and refuses CPU with GPU memory.
  - `check` with a CPU demand skips only the `gpu_free` dimension. It still enforces the RAM reserve plus `ram_mib`, the disk reserve, and measured idle cores `>= cpu_threads`. It refuses a missing or non-finite idle value (fail closed). It refuses OBS for `local_training` and for any CPU demand with threads > 0.
  - With `demand=None` the old behaviour is bytewise the same. `measure` still needs `nvidia-smi` even for CPU demand, which is acceptable.
- **`resource_leases`**
  - `_device` defaults to `gpu`, `_check`/`eligible` count per device, and `status().live_by_device` includes physical holds.
  - A CPU service coexists with a resident GPU lease. Two CPU leases are refused. An UNKNOWN until-completion lease still holds its device (covered by `test_physical_demand.py:31-45`).
  - `maintenance.py:1044` still treats any live lease as ACTIVE (conservative).
  - `_occupancy_parent` requires:
    - the same pid and start token;
    - RESERVED and unexpired;
    - until-completion with a `peft:` model equal to the request's;
    - CPU device and zero tokens;
    - no parent of its own.
  - The child requires foreground local inference with zero demand and a `hold_model`. Only the parent is excluded from its slot count, so children serialize.
  - Tickets bind `physical_demand`, `occupancy_parent` and `occupancy_model`, and `_validate_ticket` re-checks the parent at claim time.
  - Parent `settle` refuses while a child is RESERVED or UNKNOWN. `unknown`/`timeout` keep the hold. Covered by `:51-72` and `:74-89`.
- **m2**
  - Live bindings need an approved `adapter_slot`.
  - `slot` and `adapter_scope` are compared with the approval (`:402-404`).
  - The binding is resolved from the same P08 checkpoint (`SP.active`), with a base-only fallback only when no checkpoint exists.
  - Foreign or untyped checkpoints, a requirement mismatch, runtime mismatch and out-of-scope fixtures are refused.
  - A static binding with a slot is refused. A live static binding is refused. The gate must be `active`.
  - A bound ticket must carry the matching parent, model and zero demand. An unbound request is refused on a joined ticket.
  - The echo is compared after the call is recorded and settled.
- **Selection and checkpoint**
  - `model_adapter` is in `KINDS`. Activation and revert re-verify the physical pins (`_pin_problems`, `_check_adapter`).
  - `_adapter_compatible` pins base id, base, tokenizer, template and runtime, and the current/predecessor/stale checks hold.
  - `controlled_fixture` is checked on revert and in `promote_fixture`. A fixture can never activate outside a labelled fixture store, and production `activate` never promotes.
  - There is no second activation authority: the registry has no activation (`candidate()` asserts it).
- **Test gaps worth knowing**
  - `reserve` skips `local_profile.check` on a fixture store, so the demand check runs against the real profile only in the live run.
  - There is no `run_fixture` orchestration test, no test of the rerun case (B2), and no test of a child that is UNKNOWN at close (G1).

## Safe-to-execute scope
- **After B1-B5:** a new CPU fixture (training plus the PEFT server on CPU under the job, with the existing stub-client probes) is in scope. The disk and lease holds, the kill-on-close job, the yield monitor and the hash-pinned identities are sound.
- **After G1-G3 and a fixed-port backend, approval and slot:** gated requests are in scope for one-at-a-time sequential requests only.
- **Not claimed anywhere:** specialist eligibility, usefulness or data readiness.
