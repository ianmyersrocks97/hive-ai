# Final integration review

**PARTIAL for final campaign acceptance; PASS for the executed isolated boundary checks.** No new release-blocking runtime counterexample was found in this review. One non-blocking P2 encoding defect was reproduced and reported for repair. The final isolated full suite and sustained pressure campaign were still running, so this is not a claim of complete campaign acceptance.

Reviewed `C:/hive-work/cmp`, branch `build/prototype`, initial release base `e6c19f1`, at current revision `55cf9179cffb694008ba6fd8d14b28e5c4f2d81a`. Runtime review covered `7ec6064` and the subsequent resident lifecycle/admission, file identity cache, maintenance control/history, source syntax guard and integration changes through `55cf917`. The last commit changes tests only. No source edits, live inference, lifecycle actions, service controls, canonical writes, private memories or evaluator data access were performed during this continuation. The reviewer previously implemented exact-config/retained lifecycle support; that portion is an author re-review, not an independent review of its implementation. The other component changes were not authored by this reviewer. Prior independent acceptance, source guard, maintenance resumption, recovery and source-delivery reports were read to avoid rerunning broad scenarios.

## Concrete finding

**P2, non-blocking for the two observed installed models: `resource_leases._resident_snapshot` decodes subprocess JSON using the Windows locale.** Both the `lms ps` and SDK capture calls specify `text=True` without an explicit encoding. This machine reports `locale.getencoding() == 'cp1252'` and UTF-8 mode 0. An actual isolated Python child writing UTF-8 JSON containing `review \u2603 \u4e2d\u6587` round-tripped incorrectly through those subprocess arguments: the decoded configuration contained `\u00e2\u02dc\u0192 \u00e4\u00b8\u00ad\u00e6\u2013\u2021`. Thus a Unicode template can be hashed as corrupted text, and a Unicode model path can fail identity resolution. This is an executed subprocess reproduction, not live SDK/model testing. Use `encoding='utf-8'` for both reads and add a Unicode path/config regression. The coordinator assigned that minimal repair to a separate owner. The saved Ornith and Qwen trial full configurations were independently compared with the corresponding UTF-8 exact lifecycle captures and were equal; no current trial evidence corruption was observed.

Reproduction, without LM Studio or a store:

```python
expected = {'config': {'promptTemplate': 'review \u2603 \u4e2d\u6587'}}
raw = json.dumps(expected, ensure_ascii=False).encode('utf-8')
code = 'import sys; sys.stdout.buffer.write(' + repr(raw) + ')'
actual = json.loads(subprocess.run(
    [sys.executable, '-c', code], capture_output=True,
    text=True, check=True, timeout=5).stdout)
assert actual == expected  # Fails under the observed cp1252 locale.
```

## Executed verification

**115 passed in 21.48 seconds**, using a unique short temporary directory and the active source. Modules: `test_resident_trial`, `test_weights_cache`, `test_supervisor_control_yield`, `test_source_python_guard`, `test_campaign_integration_review`, `test_model_lifecycle`, `test_model_lifecycle_sdk`. Evidence: `final-integration-review-tests.xml`, SHA-256 `398ff00cff6f020a69cf974bbe177b8c05c20df7ac505d5c810ba1323404d4ed`.

These exercise isolated canonical SQLite stores; simulated inventory, hardware and SDK lifecycle interfaces; real temporary loopback HTTP servers for transport/concurrent-request boundaries; and real temporary files/processes for file identity and syntax checks. They do not call paid APIs or perform real model inference. They cover:

- One canonical live accounting authority, idempotent operation keys, complete input/schema/output ticket bounds, measured token settlement and unknown/replay protection. Fresh and cached input are checked separately where provided; missing provider cache detail remains unavailable rather than measured zero.
- Explicit two-model admission with one request per model, simultaneous competing reservation exclusion, default exclusive heavy work, fresh reserves, native active states only with a matching lease, disabled/expired trial rejection, and resident uncertainty surviving expiry and disable. Transport failure after a resident dispatch retains an uncertain slot.
- Separate per-model hash markers, same-size replacement with restored mtime, change during hashing, corrupt marker rehash and contending Windows cache publication. Cache publication failure does not turn completed verification into unverified success.
- Guarded exact-config lifecycle, retained resident identity/configuration checks, physical preflight and actual free-memory gates, one bounded known-state restoration, and refusal to reconcile missing or uncertain server completion. This is author revalidation for lifecycle, supplemented by prior independent review evidence.
- Terminal work-order route/procedure/episode writes sharing the final job transaction, rollback on terminal failure, and a no-memory control that does not inherit the work-order action route.
- Final-batch Python syntax rejection before writes; operator pause/stop/STOP and arriving work yielding between units; repeated/interrupted maintenance snapshot preservation and displaced-owner fencing.

## Read-only actual evidence

At **2026-12-04 22:58:21 UTC**, a SQLite URI `mode=ro` transaction snapshot of the original canonical `C:/hive-work/demo/c5d` found 477 settled leases, no reserved leases, no resident-uncertain leases and no lifecycle latch. The resident trial was explicitly disabled with its reason preserved. This is a point-in-time interarrival snapshot, not a claim that the pressure campaign had finished. `final-integration-readonly-evidence.json` preserves the observations.

All eight successful resident diagnostic calls in `resident-concurrency-02/report.json` resolve to canonical `SETTLED/ok` leases whose prompt/completion charges exactly match the recorded provider usage. Its summary reports eight passed diagnostics, three parallel pairs and 13/33 native samples with both models generating. It correctly limits this to overlapping backend requests; sequential telemetry is not GPU kernel-overlap proof or general model ranking. Full trial configs equal the earlier exact lifecycle captures for both models.

Five real SDK lifecycle receipts were inspected: GPT cold reload (17.828s), GPT to Ornith (25.5s), retained Qwen load (54.359s), retained Qwen unload (4.547s), and return to GPT (78.0s). All are `complete`, every mutation has a content-addressed server-ack artifact whose bytes match its hash, and all recorded children are guarded and reaped. Return-to-GPT success is an explicitly requested switch; this is **not** observed execution of the automatic failure-restoration branch. That branch remains offline-tested.

The supervisor instance record for PID 34680 matches its actual live start token `134408982967504256`; pressure runner PID 37680 is also live. Recorded recovery-02 workers 11496, 16032, 28492 and 22772 are absent, and Windows process enumeration found no processes with those parent PIDs. This proves no observable remaining workers/direct children at inspection, not continuous historical tracing or every possible detached descendant. Maintenance cadence had reached n=20. The existing independent maintenance resumption report establishes the exact original yielded n=13 snapshot was retained in history and later completed; COMPLETE means cycle completion, not successful learning.

The prior independent frozen acceptance report establishes durable procedure retrieval/citation across a supervisor restart, and an equal-input no-memory control also passed. It explicitly found **no efficiency gain**. Source delivery and source-edit guard reports retain their distinctions between delivered patches, failed model proposals, verified compile/behavior checks and unexecuted rejected proposals.

## Material remaining limits

The frozen `7ec6064` broad run recorded **2454 passed, 28 failed, 24 skipped**. Later dated-fixture/backend/PID/prerequisite fixes have focused evidence, but the replacement full suite was still pending. Two G2 temporary filesystem/Git failures remain unexplained despite an isolated file passing; no causal fix is established. Do not describe the broad suite as green or claim an exact-current-HEAD full run until its result exists. The active sustained pressure window was also unfinished at this review.

Independent LM Studio clients are not controlled by HIVE's lease. Resident path/size/config binding plus gateway file hashing verifies registered disk identity, not resident GPU bytes or cancellation of remote generation. Ambiguous resident and lifecycle mutations deliberately remain latched; recovery requires authoritative evidence or controlled operator recovery. An ordinary non-resident UNKNOWN lease retains its conservative accounting charge but is not the resident-specific persistent admission latch; the default lease-expiry policy should not be described as proof that remote inference stopped.

Maintenance yields at safe unit boundaries, not immediate preemption. Source Python guards use the running interpreter and intentionally permit repair of already-invalid input; they do not replace declared independent behavior checks. The hash cache relies on OS file identity/change metadata and a trusted local marker directory; it is not an adversarial filesystem attestation. Procedure retention/retrieval is memory improvement, not model-weight training or demonstrated general learning gain. Physical desktop responsiveness, every crash window against a real LM Studio server, and the complete pressure matrix are not established by this review.

## P2 disposition — 46d0bcd

**FIXED / PASS on review and the targeted regression.** Commit `46d0bcddcd112b8276e6d83477e56527f6ac4779` adds explicit `encoding="utf-8"` to exactly the two resident inventory/SDK subprocess reads identified above. The new regression models raw UTF-8 JSON bytes and a cp1252 fallback, uses actual temporary Unicode model root/file names, and verifies both captured native path identity and full Unicode configuration equality. It covers both reads without invoking LM Studio. Independent execution of that one test passed; evidence is `final-integration-utf8-disposition.xml`. The implementing worker separately reported 60 targeted tests passed; that broader result was not rerun by this reviewer. The concrete P2 is closed, with no new blocker from this diff.

At this disposition the isolated **full suite for `55cf917` remains running**. The later `46d0bcd` runtime change is covered by targeted tests, not by that frozen full-suite run. Overall final campaign acceptance therefore remains PARTIAL pending the full-suite and sustained-pressure outcomes; the fixed P2 is no longer an open acceptance risk.

## Claim telemetry disposition — 5ce05bb

**PASS: no runtime blocker found.** Reviewed the three added runtime lines in `work_orders.run_job` and the focused tests in commit `5ce05bb04357a78ab68a04905d814949c6afb729`. The RUNNING event is appended inside the same `_mut` transaction that establishes ownership, after the state/live-owner check succeeds. A competing loser sees the committed winning job and appends nothing; a winner that has already completed remains terminal. `dict(r['lease'])` preserves the winning lease identity after terminal lease clearing or a later recovery claim. A failed claim write cannot commit ownership or history separately. Dead-owner recovery still claims RUNNING jobs through the existing PID/start-token checks and records a new event while preserving the first.

Independently executed only `test_work_order_claim_history` and `test_sustained_pressure_safety`: **10 passed in 1.65s**. Evidence: `claim-history-review-tests.xml`. The tests cover committed visibility before tool execution, terminal no-op, pause/resume, live-owner no-op, dead-owner recovery, winning/losing interleavings, write failure, and safe process observations. Race interleavings in the claim tests are deliberately orchestrated, rather than a stochastic multiprocess stress test. No live service, model or canonical store action was performed.

Queue wait derived from `created_at` and the first RUNNING `at` is coarse wall-clock timing: both use the existing second-resolution `O._now()`. It should not be presented as millisecond or monotonic timing; the copied lease also retains fractional epoch time. Existing historical jobs are not backfilled. A supervisor that already imported the old module needs the coordinator's controlled restart/reload before new claims use this code; the source commit alone does not update a running Python process. The broad suite remains frozen at `55cf917`; this later telemetry change has the focused coverage above, not exact-HEAD full-suite coverage.
