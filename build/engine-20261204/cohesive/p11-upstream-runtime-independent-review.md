# P11 upstream runtime-module independent review

**CHANGES_REQUIRED_BEFORE_RUNTIME_INTEGRATION.** Two bounded blockers remain in the proposed hold/failure path and maintenance hook. The module is still unintegrated and unregistered; no live watch or qualification is accepted by this review. The earlier operator-watch evidence acceptance remains intact.

First shell command proved C:/hive-work/cmp, build/prototype, HEAD 561aa33f0887cd6b1d135939e04327a4ba83fd87. All dirty source was preserved. No module, tests, identity subprocess, network request, supervisor or probe was run.

## Must fix

### U1 ? failure persistence bypasses the second hold/foreground gate (medium)

Source: [upstream_learning.py:260](C:/hive-work/cmp/src/hive/upstream_learning.py:260) and the _gather exception branches in run_watch at lines 302-308.

Successful gathering reaches a fresh _held()/waiting() check before _record. Gathering failures call _fail immediately. _fail has no ctx/waiting callback and writes failure, last_attempt and sometimes last_ordinal under its disk hold without rechecking current controls.

Concrete case: retrieval starts unheld; maintenance_hold or foreground work arrives; the source/release/identity call then times out. Failure state is still persisted and the ordinal can be marked attempted. This contradicts the stated nothing-written-if-held-during-retrieval contract. It is a state/write gate defect, not a claim of runaway model work.

Required: apply the same fresh gate to failure persistence, yielding without watch/state/action/claim writes while held. Add an author-admitted focused case where retrieval sets hold or queues foreground work and then raises. Existing hold tests cover successful retrieval followed by hold, not this failure path.

### U2 ? the hook reimports the optional module after generating its import-error sentinel (medium)

Source: [implementation JSON](C:/hive-work/cmp/build/engine-20261204/cohesive/p11-upstream-runtime-implementation.json), hook.patch[0]/[1]; identical PATCH in [test_upstream_learning.py:27](C:/hive-work/cmp/tests/test_upstream_learning.py:27).

Hunk 1 catches a UL import/units error and appends upstream_inspect !error. Hunk 2 unconditionally imports UL for every upstream_* kind outside a guard, including this sentinel. If the optional module or a dependency fails during import, the second import fails again, aborting learning_unit/run_cycle before later unrelated work. run_unit's catch cannot help when import never completes.

Required: handle upstream_inspect locally before importing, or catch hook import/dispatch failures and continue with a visible did_work=False result. Retain early yield and successful-work behavior. Add an author-admitted import-failure test proving a later ordinary unit still runs. Existing broken-watch tests operate after successful import and do not cover this branch.

## What is sound within scope

- The supplied module, tests and implementation JSON hashes match. Both maintenance anchors are currently unique; the proposal equals the test PATCH extracted without execution. No hook is applied.
- Explicit immutable registration and per-watch identity isolate named components; conflicting state keys are refused.
- The reader envelope's raw digest and length are checked against captured source bytes. Full source/release bytes are retained as content-addressed base64 artifacts with digest/length verification. Reader/capture mismatch is refused; identical byte artifacts are shared.
- The default installed-source paths and worker identity are consistent with prior PEFT evidence. Named parameter discovery records interface evidence and REQUALIFICATION_REQUIRED, never semantic strict-loader qualification.
- The unchanged seven-field basis reproduces canonical 10c2493a74ad49b822e542fe84c9ba9b9fe7f10ddf1d4c0dd576cc9b35070908. The existing action 4e26533a... and claim v1 can be preserved on a genuinely unchanged future fetch/environment. No future retrieval/identity was run here.
- Each registered watch is filtered by supervisor/maint n+1 versus last_ordinal. New actionable work returns to the cycle; unchanged observations return did_work=False and permit later units. This is per-watch cadence, not a single global request limit.
- Observation/failure writes reserve and release disk in finally. Foreign and uncertain active DA owners are refused by the existing helper. Ordinary per-watch failures become explicit results.
- Origin distinguishes the supported fresh-owner SV.idle path from _step with matching instance pid/token/owner. A once/step call and a recurring loop both use _step; actual repeated-loop provenance still needs real runtime receipts.

## Conditions and limits after repair

1. Freeze repaired module/tests/proposal/report bytes and obtain focused re-review, then recheck anchors before root applies the two actual maintenance hunks.
2. Register only under explicit admitted authority. register() itself opens Store and writes spec/index without an internal DA reservation; the documented root hold must actually cover that operator write, or registration needs DA coverage. Observation/failure admission does not cover it.
3. status()/units() use writable Store rather than ReadOnlyStore. Their enumeration is logically read-only, but opening a missing root can initialize it and create schema/sidecars. Use the existing admitted store and do not claim these APIs cannot write.
4. Observe the existing supervisor's actual canonical attempt, byte checks, origin and settlement. Current canonical upstream/watches and watch state are absent, and legacy history is still one action / claim v1 / two observations.
5. Keep missing/unexpected/incompatible tensor-key behavior OPEN. Unchanged source bytes or a named parameter do not prove refusal. No upgrade, install, activation or general model benefit is authorized or demonstrated.

The fixed v0.22.0 endpoints are a watch of that tagged source/release plus installed identity, not latest-release discovery. Inline retrieval/identity use the existing nominal HTTP/identity timeouts; real-network foreground responsiveness and mid-call preemption were not exercised.

check_observation rederives raw bytes and basis self-digests but returns the stored rendered_reproduced flag. A later independent readback should actually recompute rendered text and cross-field provenance from retained bytes.

## Author evidence and preservation

I inspected all 15 test functions, including real-Store fixtures, scratch-only hooks, Supervisor path and mutation-sensitive cases. Final 15-pass and six-mutant results remain author-reported: runtime scratch is deleted, and the implementation JSON identifies no retained final/mutant output logs. I did not rerun tests or claim an independent pass.

Canonical resource readback confirms 17 runtime scratch reservations RELEASED, including the first orphan subsequently confirmed released. DA outcome ok proves reservation settlement, not pytest/mutant success. The author's earlier failed attempts and admission-proof gap remain disclosed.

All 11 hashed local inputs remained unchanged. Full separate before/after hashes, exact proposed-hook assessment, canonical snapshot and admission records are in JSON. Frozen AR/AL remain unchanged. Only these two new review reports were written.

Immediately before each write, dk-bb2e4055a3ec was verified RESERVED with pid 21792/token 134410452943140077 equal to fresh storage._start_token(21792), through ReadOnlyStore explicitly closed. No src/tests/config/canonical/control changes, model/torch/network/heavy work, scratch, private evaluator/TV/brain access, delegate or polling occurred.

Python: C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe -B -X utf8; PYTHONDONTWRITEBYTECODE=1; PYTHONPATH=C:/hive-work/cmp/src. Actual reviewer: retained authorized Codex gpt-6.1-sol high, bounded subscription route with prior context. Root advisory no-match 0.3 / Sonnet 0.733 was not re-queried. $0 additional spend; native counters unknown.

## Exact before/after hashes

| File | Before = after SHA256 |
|---|---|
| upstream_learning.py | f2a909078f3439facf9b47eefcc0db24267baee89d5828cb7895f9bd7dd8e6e1 |
| test_upstream_learning.py | 082612b3893741a422f591a14aec3d6e58bac7a8948c51cf120bfdace9695dd2 |
| maintenance.py | fdc1b75e8606d1968c1f4a41f8ee42361f14c2d5af17ce3945a5b84aee97d34d |
| supervisor.py | 86c4ec68c5de3ad7667609a627c3e18f66c20408e41fb9ed0c0ac4779ea2def7 |
| disk_admission.py | 5b9467ac68a46502b055d02551db12f342deee8a3b5073b391579022a957eede |
| adapter_runtime.py | 643ee8162fd1b31cb39d75e707b6e24e7b6089d008a159366e0256ee1dd5df15 |
| adapter_learning.py | 374730b4dd950f74f6a0ad23a1832ca23da143cb95942b9d7523040d30055841 |
| p11-upstream-runtime-implementation.md | a2f8fb546fdc57b437e6258a545d440b1c0e5fc44cfb005530e53eeab6a8d7cc |
| p11-upstream-runtime-implementation.json | e61a2628518563b9b9c0fbedaa76f18923c6ce7ef9140157e4a3954f59a6bb2b |
| p11-upstream-independent-review.json | f1b6da36b30752620bb6bdda0a624b99dde4b71e97988881af5db76fd39c0886 |
| peft_model.py | c07bf9545b3b17ea0363263b11fc25d0a2ebe814e3f8083da3fa08adaa824879 |
