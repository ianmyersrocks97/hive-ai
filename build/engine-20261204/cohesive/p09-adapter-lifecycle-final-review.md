# P09 adapter lifecycle: independent final review (frozen runtime `643ee816…`)

**Scoped verdict: NO BLOCKER found for a supervised, fresh CPU fixture (stub-client probes) under `Operation`. B1-B5, G1, S2 and S5 are closed in source, and each closure has a test that exercises the real code path. The same-process gated callback is safe from the runtime side, but "safe" there is conditional on boundaries that do not exist yet (callback, dispatch config, approval, final m2 bytes). I make no claim about the normal gated path.** Read-only review: nothing was executed against torch, a model, the supervisor or the canonical store, and no test was run (reading only). This is not a specialist-eligibility claim, and the lanes stay open.

Repo `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`. This was the first shell output, and was re-checked before writing. The accepted dirty tree was preserved. Reviewer: Sonnet 5.5 (high), independent, $0 extra spend.

## Hashes (sha256, identical at start and at write time)
| file | sha256 |
|---|---|
| src/hive/adapter_runtime.py | 643ee8162fd1b31cb39d75e707b6e24e7b6089d008a159366e0256ee1dd5df15 (matches the brief) |
| src/hive/adapter_learning.py | 374730b4dd950f74f6a0ad23a1832ca23da143cb95942b9d7523040d30055841 (matches) |
| tests/test_adapter_lifecycle.py | 65f7c1e4088ec1b67004f4218f9e768d84f0a7e21fb8dac93fb561d22b28004f |
| tests/test_adapter_binding.py | abcfec664cf647502891dcbc9e3deb17b73a113b63ec4ff9b255c2b7289fbc7a |
| src/hive/resource_leases.py | c80faa066854dc2c45b7be39e35207d82335841cc57c46c1352d883d21955638 (matches the author's report) |
| src/hive/local_profile.py | 8b464290bbc256672bc31f2d6f9d77b01c82b5238e2b786fe265295bb6d3b972 (matches) |
| src/hive/disk_admission.py | 5b9467ac68a46502b055d02551db12f342deee8a3b5073b391579022a957eede |
| src/hive/m2_model.py | 24d31812aacfc849de8aeba208db8581dfb192bd41f4ea16c5e17c715a12cd50. **Different from the author's `c720d7b2…`: another worker owns it. Not reviewed, and not treated as final.** |

Root hold `dk-bb2e4055a3ec` was read through a closed `ReadOnlyStore` on `C:/hive-work/demo/c5d`. It was RESERVED, pid 21792, token `134410452943140077`, equal to the live `_start_token(21792)`. That was true at the start and immediately before this write. The reads ran Python 3.11 with `-B -X utf8` and `PYTHONDONTWRITEBYTECODE=1`; no .pyc, no probe, no scratch file, no disk admission needed, no canonical write.

## Closure of the named findings (derived from source, cross-checked against the tests)
| id | verdict | evidence (adapter_runtime.py lines) |
|---|---|---|
| **B1** report inside the disk hold, after confirmed exit, before lease/disk release | **CLOSED** | `Operation.close` `:662-690`: `confirm_exited` → `active_s` → `_settle_joined` → `finalize(...)` → `_settle_parent` → `DA.release` in `finally`. `run_fixture` writes `report.json` with `_atomic_write_json` (tmp, fsync, `os.replace`) from `finalize` (`:877-890`). Each post-exit measurement is wrapped in `_guard`. A failing finalizer settles `error`, releases, then re-raises (`:682-689`). An unconfirmed exit gives `final="unknown"`, which means lease UNKNOWN and disk UNCERTAIN. The report cannot contain SETTLED/RELEASED. Tests: `:577` (spy sees both RESERVED), `:596`, `:607`, `:864` (report writer seen while both held). |
| **exact active_s** | **CLOSED** | `self.active_s` is computed once (`:674`), passed to `finalize` and to `RL.settle` (`:655`; `round(...,3)` is stable for 2-decimal values). `resources_released_after_exit` (`adapter_learning.py:315`) demands `settled_usage.active_s == closing.active_s`. Tests `:590` and `:883`. |
| **B2** no reused lease or old out | **CLOSED** | `__enter__` `:610-628`: refuses a reused disk hold (nothing released), refuses a `reused` or non-RESERVED lease, and releases only its own fresh disk. It never settles a lease it did not create. `run_fixture` default key carries a uuid (`:867`). A non-empty `out/` is refused before any admission or write (`:858`). Tests `:618`, `:895`. |
| **B3** no invented target, criterion/deadline stop, diagnostics | **CLOSED** | `max_steps=None` is the default for `run_fixture` and the CLI. `run_steps` `:245-264` stops on yielded, lease_deadline, diverged, criterion_met, or an explicit guard, and raises with no deadline. Every step is fsynced before the next. The trainer saves its adapter and `train_result.json` on every stop. `run_fixture` registers or serves only on `criterion_met` (`:923`), and `qualify.optimizer` requires it (`adapter_learning.py:221`). A failed training keeps `steps.jsonl`, the adapter and the log tail in the report (`:889`). Tests `:704-748`, `:910`. Residual: the torch `do_step` wiring (`:290-304`) has no torch test. I read it line by line (names in scope, finiteness guard, `peft.train()/eval()` order, the skip path) and found no defect. |
| **B4** exceptions still reach close with the report first | **CLOSED** | The `finally` at `:972-974` runs `halt()` then `op.close(outcome, finalize)`; `report["failure"]` is set before `finalize` runs, so logs are attached. Tests `:922`, `:930`, `:953`, `:981`, `:1000`. |
| **B5** hash frozen | **CLOSED (process)** | The hash is as given. Any later byte change to `adapter_runtime.py` invalidates `engine_sha256` and every binding built on it. |
| **G1** same-owner joined children | **CLOSED** | `_settle_joined` `:630-648`. It is only attempted when exits are confirmed. It touches only RESERVED/UNKNOWN children whose `occupancy_parent` is this lease, whose `(pid, token)` is this process and whose `occupancy_model` is this hold. The settle is `RL.settle(..., in, out, timeout_s, "error")`, which is full charge (confirmed against `resource_leases.settle` `:1286-1303`). A foreign child raises `RL.Refused`, so the parent goes UNKNOWN and the disk UNCERTAIN, and the child is left untouched. Tests `:644`, `:662`, `:683`, `:963`. |
| **S2** watchdog | **CLOSED** | `YieldMonitor(deadline=…)` checks the deadline first (before the sampler) on its own thread and kills the job through `on_yield`. `hard = min(op.t0+timeout_s, lease.expires_at)`. Waits are cut to the deadline. The probe, serve-ready and post-callback paths each check `monitor.triggered`. Tests `:749`, `:981` (a real hung request is killed, then settled `error`). Limit: it kills children; it cannot unstick the owner's main thread (see O6). |
| **S5** fixed-port listener identity | **CLOSED for what it claims** | `owned_listener` `:736-759`: every `netstat -ano` LISTENING socket on the port, any bind address, IPv4 and IPv6. Each must be the recorded serve child (pid plus start token) or a descendant created after it, and the listening pid must equal the server's own ready pid. Unreadable table, extra listener, token mismatch or no listener fails closed. It is observation only. It is proven at ready, after the stub probes and after the gated callback (`:951`, `:954`, `:960`), and the qualifier re-checks identity and ownership (`adapter_learning.py:323-328`). Real listener and real in-process impostor tests `:793`. Residual: the proof is a point check, not continuous (see O5). |
| S1 (root) | **seen** | `resource_leases.reserve:918` refuses CPU demand without a `peft:` hold. |
| G2 (root, in m2) | **not reviewed** | m2 bytes are in flux. The runtime's G1 settle independently covers a leaked child, so a leaked child cannot strand the parent. |

## BLOCKERS for the actual supervised CPU fixture run
**None found in the two reviewed files.** All of the following hold at these bytes:
- Admission, lease and disk-hold ordering, with a fresh nonce key.
- Kill-on-close job, confirmed direct-child exit, then report, settle, release.
- Fail-closed UNKNOWN/UNCERTAIN on every unproven path.
- An unmet criterion is never registered or served.
- Listener ownership is proven before any request.

### Conditions that must hold at launch (process, not code)
- **P1. `adapter_runtime.py` and `adapter_learning.py` hashes unchanged** (verified now). Any edit forces a fresh review.
- **P2. Re-run the focused tests on the FINAL m2_model.py bytes** (`test_adapter_binding`, `test_adapter_lifecycle`, root's shared tests). `probe_all` drives `m2_model.Model(stub=True)`. m2 is outside the engine hash, so a changed m2 does not invalidate runtime evidence, but it can change probe behaviour. The author's 129+10 pass was against m2 `c720d7b2…`.
- **P3. The owner process must survive to `close`.** See S3 below. Do not run it under a tool call whose timeout or kill can take down the process tree (a harness-killed owner is exactly the owner-death path). Run it detached, or in a console that stays open.
- **P4. Pre-flight state.** No existing UNKNOWN CPU hold or UNCERTAIN disk hold other than the intended root hold (`RL.status()` physical holds; the disk index). The parent lease refuses with "another lease is live" otherwise. That is safe, but it burns the run.
- **P5. Operator expectation.** If the criterion is never met, the run trains until about `timeout_s - margin_s` (1580 s by default), CPU-heavy, then ends `lease_deadline` with an error settle. Run-002 met it in 7 steps. The worst case is bounded and visible in `out/train/steps.jsonl`.

## S3 (no owner-death recovery): is it acceptable for a supervised run? **Yes, conditionally.**
- UNKNOWN/UNCERTAIN arises only from: owner death (crash, console close, power loss, harness kill); an unconfirmed child exit; a foreign joined child; a refused parent settle. All are rare and all fail closed, as intended.
- Containment: job semantics kill the children when the owner dies, so there are no orphan workers. The CPU slot is held only per device (`_device`), so GPU leases are not blocked. The disk hold is small (about 260 MiB demanded). `maintenance` treats any live lease as ACTIVE, so background maintenance keeps yielding until the hold is cleared.
- Recovery: the disk side has `DA.confirm_released` (needs authority and evidence). **The lease side has no sanctioned API**: `reconcile_occupancy` always refuses, and `settle` refuses a non-owner of an UNKNOWN until-completion lease. Clearing it needs a canonical store edit, which needs Ian's go. Agree that step before the run starts, with P3 as the prevention.
- Therefore: acceptable only for a supervised, operator-aware run. It is not acceptable for unattended or scheduled use until O1 exists.

## Same-process gated callback: scoped assessment (conditional)
The runtime side is sound. The callback runs in the owner process (so `_occupancy_parent`'s pid + start-token rule is satisfied), after ready and the stub probes, while the Operation and the server are alive. It sits inside the watchdog, and the listener is re-proven afterwards. An exception is recorded and fails the run with the lease `error`, the disk `RELEASED` and every child gone. A child left RESERVED or UNKNOWN by a timed-out gated request is settled at full charge by `close`, so the parent still settles. **I do not claim the normal gated path works. The gated configuration and callback are not built.** What makes a future "gated" pass meaningful lies outside this module:
- **C1.** The callback must raise on any failed gated assertion. The runtime records `stages.gated.result` and does not grade it (`qualification.details.gated_stage_recorded_not_judged_here` only says a result exists). `plumbing_complete` can be true even if the callback returns a dict saying it failed.
- **C2.** Use `M.Model(..., occupancy_parent=op.lease["rid"])` with a short per-call `timeout` (about 60 s) and strictly sequential requests. Each joined child books its full reservation against the `active_s` budget (G3 from the first review). No threads may outlive the callback.
- **C3.** Do not call `op.close`, `op.job.kill()` or `op.job.start()` from the callback, and do not mutate existing `report` keys. `op.close` from the callback would set `closed`, so the outer close would skip `finalize` and `report.json` would never be written (resources still settle and release).
- **C4.** For a fixed-port dispatch endpoint, call the public `AR.owned_listener(ready["port"], <serve pid>, <serve start_token from op.job.records()>, ready["pid"])` immediately before the first request. The runtime's own proofs bracket the callback but sit outside it, and no code change is needed. Run with `port=N` equal to the dispatch endpoint.
- **C5.** The gate must be canonically active. `HIVE_RESOURCE_FIXTURE=1` refuses live dispatch. m2's final bytes (the seam another worker is changing) and `test_adapter_selection` need their own review and must not be inferred from this one.
- **C6.** The approval, `adapter_slot`, `runtime_sha256` pin and dispatch entry must be written only after P1/P2 hold. They pin the frozen hash.

## Optional future improvements (not blockers)
- **O1.** An owner-dead reconcile: pid and token gone, plus every `children.jsonl` identity gone, then `settle("error")` and `confirm_released`. This closes S3.
- **O2.** `run_fixture` returns normally when `close` demotes the outcome to `unknown`. The only signal is `report["closing"]["outcome"]`, and the CLI prints `status: complete` regardless. Callers must check it (the qualifier does).
- **O3.** `confirm_exited` waits for direct children only. Descendants (the real interpreter behind a venv launcher) die with the job, but their exit is not individually confirmed. Querying the job's active-process count would prove it. The tiny window is accepted.
- **O4.** `serve_worker` writes `ready.json` with a plain `write_text`. The parent polls every 0.5 s, so a partial read is possible with probability of order 0.1%. A spurious failure is safe (kill, error settle) but would waste a training. A tmp + replace write in the worker fixes it. Doing so changes the engine hash, so batch it with any future edit.
- **O5.** The listener proof is a point check (ready, after stub probes, after gated), not continuous. A hijack between checks is seen only at the next one.
- **O6.** The watchdog cannot unstick a hung owner main thread. It kills children only, so a hung callback leaves lease and disk held until the owner is stopped (S3 path). Bound the callback's own calls.
- **O7.** The monitor can trip between the last `monitor.triggered` check and `halt()`, recording `yield_control.triggered` on a run whose outcome is `ok`. The qualifier then fails `yield_monitor_observed`. This is conservative and cosmetic.
- **O8.** `TRAIN_SAVE_GRACE_S=30` is the post-stop budget for the trainer's digest, save and runtime hashing. If it is exceeded, the parent kills the trainer ("training exceeded its lease"), which is a safe loss of that run's result. It matters only on the non-criterion path.
- **O9.** The `netstat` parse expects the English `LISTENING` token. A localized OS would fail closed (nothing listening), which is safe.
- **O10.** `_settle_joined` calls the private `RL._anchor`. That is acceptable coupling today; a public read helper would be cleaner.

## Limitations of this review
- Nothing was run, by instruction. Findings come from source, the two author reports and the retained tests. I did not independently reproduce the 129+10 pass, and the root shared tests "on these bytes" are still outstanding.
- Never exercised against torch/PEFT or a real server: `train_worker.do_step`, the `deadline_epoch` spec field, `probe_all` v3 with listener proofs, and the gated seam. The old run-002 evidence is invalid under this engine hash by design.
- `m2_model.py`, `test_adapter_selection`, G2 and the selection and checkpoint boundaries were not reviewed (the bytes are changing under another worker). Nothing here covers wider architecture.
- TOCTOU between hashing the base and loading it, and `loaded_template_matches` possibly being False on a real run, are the author's earlier open gaps, unchanged.
- No canonical writes, no disk admission (no probe was run), and no repo files were touched other than the two report files named in the brief.
