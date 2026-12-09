No high-severity bug found. I saw no replay path, early release, stale-callback adoption, double booking or lost usage. There are two important correctness/liveness bugs, one medium permission concern that is partly inferred, and some smaller items.

**Review identity**
- **Target:** first command proved `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`, with the authorized P02/P03 files dirty.
- **Read-only:** no edits, subagents, suite, native/model/CLI/service calls or evaluator reads. My only Python was one in-memory class check.
- **Source hashes, start and end (unchanged):** harness_adapter `2CE6109E4501AB57`, harness_proxy `7867E6800696886D`, harness_bridge `074E6A04C72AE22D`, source_workflow `06E3A817402DADB8`, resource_leases `A1A1BAA07C51A3E8`.
- **Model and effort:** model is `claude-opus-5-5`. The session's reasoning budget looked low, so actual effort is not independently proven.
- **Incoming edits:** the `isolation_env` USERPROFILE change and the `build_prompt` change don't touch any finding below, except #8.

**Findings**

1. **Important, proven by code. Any snapshot failure other than `Refused` freezes the invocation, even though nothing was reserved or sent.**
   - **Trigger:** `reserve_harness` calls `_harness_snapshot` inside the `BEGIN IMMEDIATE` transaction on the canonical store. Errors such as `lms ps` CalledProcessError or TimeoutExpired, a JSON decode error, a node failure, or an OSError reading the settings file are not `Refused`. My in-memory check confirmed `CalledProcessError` is not a subclass of `Refused`.
   - **What happens:** the transaction rolls back, so no lease exists. But the proxy's `except Exception` path records UNKNOWN and freezes the invocation. The route returns UNKNOWN, the disk hold is released as "unknown", and the bridge marks the invocation UNKNOWN. The operation is then blocked until someone supersedes it from Python.
   - **Second effect:** each model request holds the global write lock while up to three subprocesses run, with 15 s timeouts each. SQLite's busy timeout is 30 s, so other HIVE writers can fail with "database is locked".
   - **Minimal fix:** take the snapshot before the transaction and convert `(OSError, ValueError, subprocess.SubprocessError)` into `Refused`. Inside the binding, only compare against the cached snapshot. The proxy then records REFUSED and returns 429.

2. **Important, proven. A harness disk refusal becomes UNKNOWN instead of a disk wait.**
   - **Trigger:** `reserve_disk` is the route's first effect and raises `DA.DiskRefused`. That class subclasses `RL.Refused`, not `HA.RequestInvalid` (confirmed in memory).
   - **What happens:** `_after_runner_error` treats it as UNKNOWN and raises NeedsReconciliation. The operation is blocked, and the job gets no `disk_wake`. Other pre-effect failures that aren't `RequestInvalid` take the same path, such as a `ValueError` from the HarnessProxy constructor.
   - **Minimal fix:** in `_after_runner_error`, when the error is `RL.Refused` and `not _native_started(rec)`, mark the invocation REFUSED. For `DiskRefused`, re-raise it so `_run_claimed` parks the job as a disk block with its wake.

3. **Medium. The shared temp folder is proven; the exploit is inferred.**
   - **Shared folder:** `capture_dir` is `inv/tmp`, which is also the child's `TEMP`. The privileged capture writes `capture.json`, which contains `sdk_root`, into that folder. Node then loads the SDK from `sdk_root` using the full parent environment, secrets included.
   - **Inferred exploit:** model-written code run through an allowed check command could swap that file during the race window and run arbitrary JS with the user's secrets.
   - **Broader limit:** a check command runs model-written code with full user file and network access while the invocation is live. The post-run diff only covers the workspace. `result.json` and `proxy-ledger.jsonl` sit in a parent folder that code can write to, and `_read_route_output` trusts `result.json` after a runner exception.
   - **Minimal fix:** give the capture its own `inv/capture` folder that the child's environment doesn't point at, and pass the request on stdin. Also state that the "tree diff is the authority on scope" claim holds only inside the workspace.

4. **Medium, proven. The operator recovery paths dead-end.**
   - `supersede`, `supply_host_result`, `pending_requests` and `reconcile_harness` have no CLI.
   - `reconcile_step --redo` on a harness propose step doesn't work. `_book_uncertain` looks up the step's `op_key`, but harness leases are keyed `harness:<iid>:<n>`, so it does nothing. The bridge record is never superseded, so the new invocation hits "operation already has an unresolved invocation" again.
   - `--accept` on any propose step stores a receipt with no `diagnostic`. `_drive` then hits a KeyError on `pr["diagnostic"]` and the job FAILS. This one predates the harness.
   - **Minimal fix:** make redo of a harness step require, or perform, a bridge supersede with evidence. Give the accept receipt `edits: None` and a `diagnostic`.

5. **Medium, inferred. The response model is never checked.**
   - The proxy records `res["model"]` but never compares it with the pinned id or the identity on the lease. Identity is captured only before dispatch. If LM Studio JIT-loads or aliases another model, the result is still OK and is booked against the captured identity.
   - **Minimal fix:** in `_finish`, if the response model differs from `o.model_id`, record a mismatch state, freeze the invocation, settle the measured usage with completion observed, and return FAILED from the route.

6. **Low-medium, proven. The T3 deadline is not enforced.** `check_result`, `result_from_t3` and `supply_host_result` ignore `deadline_ts`, so a callback with the same identity is accepted however late it arrives. The delivered job sj-0ca26f96a515 was fine. **Fix:** treat receipts that arrive after the deadline as evidence only.

7. **Low, proven. `result_from_t3` crashes on a non-dict `final_json`.** A list from the child raises AttributeError on `fj.get`. **Fix:** add an `isinstance` guard.

8. **Low, proven. The harness check environment differs from the authoritative one.**
   - `_run_check` uses the full `os.environ`; the harness uses the stripped `ENV_KEEP` set. The Path.home failure in your local run is one case of this.
   - After the USERPROFILE fix, APPDATA, LOCALAPPDATA, HOMEDRIVE and HOMEPATH are still missing, so node, npm or pip checks can fail the same way.
   - **Suggested addition:** point APPDATA and LOCALAPPDATA at invocation folders in the same edit, and keep treating a harness PASS as advisory.

9. **Low, proven. Sizing skips nested `.git` folders but staging copies them.** `tree_bytes` skips any `.git` path part, while `stage_workspace` and `tree_hashes` skip only the root `.git`. A nested `.git` therefore causes a clean but needless REFUSED.

10. **Low. The new identity data isn't easy to reach from the source receipt.** The source receipt sets `lease: None`. `resident_identity_sha256` can only be reached through the reply artifact, then `ha_result.actual.lease_ids`, then the lease. Lifting `lease_ids` and the identity hash into the bridge's result shape would make provenance direct.

**Checked and held**
- **Replay:** intent is committed before any effect, the operation guard blocks unresolved invocations, a reused lease is refused, and proxy freezes survive restart.
- **Stale callbacks:** identity is checked at supply time and again at adoption, `_caller_fence` applies, and a displaced generation is reattached.
- **Booking:** usage is booked once per invocation inside one fenced commit.
- **Early release:** an UNKNOWN harness lease keeps its slot until reconciled, and `settle(unknown)` can't free it. On TIMEOUT the job object kills and joins the tree before the disk hold is released.
- **Delivered job:** sj-0ca26f96a515 matches the code. It moved from generation 1 to 2 with the same invocation, recorded `harness_invocations: 1`, and recorded usage as unknown rather than zero.

**Incoming usage change:** the proxy's completion tokens include reasoning, so compare `out_delta = native out + native reasoning ? gateway out` for comparison only. Keep `added_to_gateway=False`. The bridge's `_usage` already books from the gateway alone.