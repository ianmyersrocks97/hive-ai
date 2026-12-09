# P11 upstream runtime: fixes for independent review U1 / U2

**FIXED_FOCUSED_CHECKS_PASS. Not integrated, not registered, not run live.** First command proved `C:/hive-work/cmp`, `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`; `maintenance.py`/`supervisor.py`/`disk_admission.py` and frozen AR/AL are byte-unchanged (hashes below). Owned writes only: `upstream_learning.py`, `test_upstream_learning.py`, `p11-upstream-fixes.{md,json}`, `p11-upstream-fixes-logs/`. Existing Sonnet subscription, $0 extra, no children, no model/network/torch/GPU/serve, no canonical watch registration, no supervisor started. The old implementation MD/JSON stay as the superseded record.

## Final tested bytes

| File | SHA256 |
|---|---|
| src/hive/upstream_learning.py | db9649e46e3ec9128faafb2f4abad548767b83875d0a37960223f7a493916759 |
| tests/test_upstream_learning.py (42 tests) | 64abf01d4105a785d4cf14f4e9950a22583dfff6f05c49c64c72d66cd48b5ed0 |
| p11-upstream-fixes.json (hook patch, hashes) | 3fd802efd2444e566bba8c2c616011644016e2d19e0f99a707596a3714ad8987 |
| maintenance.py (NOT edited, anchors checked against it) | fdc1b75e8606d1968c1f4a41f8ee42361f14c2d5af17ce3945a5b84aee97d34d |
| supervisor.py / disk_admission.py | 86c4ec68...2def7 / 5b9467ac...7eede |
| adapter_runtime.py (frozen) | 643ee8162fd1b31cb39d75e707b6e24e7b6089d008a159366e0256ee1dd5df15 |
| adapter_learning.py (frozen) | 374730b4dd950f74f6a0ad23a1832ca23da143cb95942b9d7523040d30055841 |

(Pre-fix hashes `f2a909078f3439facf9b47eefcc0db24267baee89d5828cb7895f9bd7dd8e6e1` module and `082612b3893741a422f591a14aec3d6e58bac7a8948c51cf120bfdace9695dd2` tests are the reviewed bytes; copies are in scratch.)

Results on those bytes: focused **42 passed** (`40-final-focused.log`, JSON present so the hook-equals-report check ran); neighbors **234 passed** (operational_learning, operational_supervisor, learning_maintenance, maintenance, supervisor, supervisor_control_yield, dispatch_gate, research_evidence, p06_memory: `30-neighbors.log`) and **39 passed** (disk_admission, resource_leases: `41-neighbors-da-rl.log`).

## U1: held during a failing retrieval

Defect: `_fail` wrote failure/last_attempt/(last_ordinal) with no fresh gate. Fix: a single fresh gate `_blocked` (pause/stop/STOP file/`maintenance_hold` read now, plus `queue_waiting`) is passed to every canonical write. `_reserved` checks it before the reservation record and again after the reservation, before the write (the reservation is released `cancelled`). Both `_fail` and `_record` write only through `_reserved`. On a gate hit the result is `did_work False, yielded True, suppressed_failure=<kind>` and nothing is written: no watch record, state, ordinal mark, claim, action, observation or accounting row. Seven-field basis, dedup, origin evidence and per-watch isolation are unchanged; strict missing/unexpected/incompatible-key behavior stays **OPEN** (not exercised, not claimed).

Tests (all real Store/DA/Supervisor, injected retrieval): 16 cases = {unavailable, refused source, identity error, unexpected error} x {maintenance_hold, pause, STOP file, foreground} where the retrieval itself raises the control and then fails, asserting the whole kv table (except the test's own flag) and artifact count are identical; 4 controls proving the same failures ARE persisted without a hold; hold arriving after the reservation on the failure and success paths (reservation record `RELEASED/cancelled`, no other row); and the real `Supervisor` where the hold arrives during a failing retrieval (cycle `YIELDED`, `supervisor/maint` n stays 0, no state/ordinal).

## U2: corrected exact parent hook (two hunks; anchors unique in the current maintenance.py)

Hunk 1: replace the final line `    return sorted(units, key=lambda u: (u["tier"], u["id"]))` of `_skill_units` with:

```python
    try:  # P11: registered installed-component upstream watches are ordinary tier-2 units (one per supervisor-numbered cycle)
        if importlib.util.find_spec("hive.upstream_learning"):
            from . import upstream_learning as UL
            units += UL.units(store_root)
    except Exception as e:  # visible, never silent and never fatal; a failed module is NOT imported again by the dispatch below
        units.append({"tier": 2, "kind": "upstream_inspect", "id": "!error", "need": (0, 0, 0), "category": "maintenance", "error": f"{type(e).__name__}: {str(e)[:160]}"})
    return sorted(units, key=lambda u: (u["tier"], u["id"]))
```

Hunk 2: insert immediately before `        if u["kind"] == "cap_continuation":` in `learning_unit`:

```python
        if u["kind"].startswith("upstream_"):  # P11: a failing, unchanged or unimportable watch reports did_work False and never aborts or starves the units behind it
            try:
                if u["kind"] == "upstream_inspect":  # local: this unit exists BECAUSE importing/enumerating the module failed; it is never imported again here
                    r = dict(base, outcome=u.get("error", "upstream watch enumeration failed"), status="NEEDS_INPUT", next_action="repair hive.upstream_learning; other maintenance continues")
                else:
                    from . import upstream_learning as UL
                    r = dict(base, **UL.run_unit(store_root, u, ctx))
            except Exception as e:  # an import or dispatch failure is visible, did_work False, and never aborts later units
                r = dict(base, outcome=f"upstream watch dispatch failed: {type(e).__name__}: {str(e)[:160]}", status="NEEDS_INPUT", next_action="repair hive.upstream_learning; other maintenance continues")
            if r["did_work"]:
                return r
            if r.get("yielded"):
                return None
            blocked = blocked or r
            continue
```

Early yield and successful-work return are unchanged. The JSON `hook.patch` is the byte-exact pair list and equals the test's `PATCH`.

Tests: a meta-path finder makes `hive.upstream_learning` findable but every import raise (`ImportError`); (1) a later ordinary `consolidate_episode` unit still runs and captures a skill after the failed upstream unit, failed imports == enumerations (the dispatch never re-imports), and the failure stays visible in `learning_status.units`; (2) alone, `learning_unit` returns the visible `upstream_inspect` result (`did_work False`, `NEEDS_INPUT`, `ImportError: optional dependency vanished`) and `run_cycle` still completes; (3) the superseded unguarded hunk 2 (kept in the test as `OLD_DISPATCH`) raises `ImportError` out of `run_cycle` and the later unit never runs, so the tests discriminate; (4) a dispatch failure after a good import is `did_work False` and the later unit runs.

## Discrimination evidence (retained, all RELEASED)

Pre-fix module on the new tests: 19 failed / 23 passed (`21-prefix-module-red.log`: all 16+2+1 U1 cases). Mutants of the fixed module (baseline 42/42 in the same tree, `20-mut-baseline.log`): fail-path gate off 18 failed; post-reservation gate off 2 failed; pre-reservation gate off 16 failed; dedup off 6; origin discriminator off 1; per-watch isolation off 6; interface ignored 1; due-ordinal off 1.

## Retained evidence (nothing cleaned)

`build/engine-20261204/cohesive/p11-upstream-fixes-logs/` (18 logs, hashed in `43`/the JSON): baseline + hold proofs (`00`,`01`; the root hold was proven pid 21792 / token 134410452943140077 equal to fresh `_start_token` before each write batch and around every reservation), focused `10`/`40`, mutants `20-*`, pre-fix red `21`, neighbors `30`/`41`, hashes `42`, canonical readback `43`. Scratch retained at `C:/hive-work/p11-upstream-fixes-scratch` (before-fix copies, mutation tree, `mutate.py`, `mutrun.sh`, `patch_block.py`, `new_tests.py`, all pytest basetemps). Own reservations (15 `p11-upstream-fixes-*`, ids in `43`) are all RELEASED/ok; canonical `upstream/watches` is still absent, the existing action `4e26533a...` is unchanged, root hold still RESERVED.

## Failure attempts and process gaps, disclosed

1. First test-file splice (heredoc escaping) wrote literal newlines inside the anchor strings; caught by inspection before any run and redone from the saved copy via a file-based splice.
2. First JSON writer could not `literal_eval` the `PATCH` (it uses named anchors); rewritten to exec only the four literal assignments. No test or artifact was affected.
3. Batch 4 copied the scratch mutation tree before its hold proof was logged (scratch is outside the hold-covered src/tests/cohesive; the proof preceded every write into those). No test run failed unexpectedly; all red runs above were intended.

## Limits

Still not run: real network, real `run_identity`, real canonical, a real supervisor. `register()` still opens the Store and writes spec/index without its own disk reservation (root's hold must cover that operator write); `status()/units()` use a writable Store (they can initialise a missing root; use the existing store). `check_observation` still returns the stored `rendered_reproduced` flag rather than recomputing it. `upstream_inspect` is visible in the returned unit only when no later unit works, and always in `learning_status.units`. Strict-loader behavior stays OPEN; no upgrade, install, activation or model benefit is shown.
