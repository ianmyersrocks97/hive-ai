# P11 runtime upstream watch: implementation (not yet integrated, not run live)

**IMPLEMENTED_FOCUSED_CHECKS_PASS. Root integration, canonical registration and the first supervisor-owned run are NOT done.** Base proven first: `C:/hive-work/cmp`, `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`. Route: Sonnet 5.5 subscription, $0 extra, no children. No model, network, torch, GPU, install, serving, supervisor control or canonical watch/hypothesis/config/approval change. Canonical was touched only by my own disk reservations (17 records, all RELEASED; root hold `dk-bb2e4055a3ec` proven RESERVED with pid 21792 / token 134410452943140077 equal to a fresh `_start_token` before every reserve and release, and before the JSON/MD writes).

## Tested bytes (final run `-g`, 15 passed, exit 0, the JSON present so the hook-equals-report check ran)

| File | SHA256 |
|---|---|
| src/hive/upstream_learning.py (new, 465 lines) | f2a909078f3439facf9b47eefcc0db24267baee89d5828cb7895f9bd7dd8e6e1 |
| tests/test_upstream_learning.py (new, 15 tests) | 082612b3893741a422f591a14aec3d6e58bac7a8948c51cf120bfdace9695dd2 |
| cohesive/p11-upstream-runtime-implementation.json | e61a2628518563b9b9c0fbedaa76f18923c6ce7ef9140157e4a3954f59a6bb2b |
| adapter_runtime.py (frozen, unchanged) | 643ee8162fd1b31cb39d75e707b6e24e7b6089d008a159366e0256ee1dd5df15 |
| adapter_learning.py (frozen, unchanged) | 374730b4dd950f74f6a0ad23a1832ca23da143cb95942b9d7523040d30055841 |

No existing src/tests/config/script/requirements file was edited. The old `cohesive/p11-upstream-watch.py` stays historical; the module has no import of or path to it. Its one data reference is the registered `locally_exercised` record path/hash (p09 run003 readback, `dacdd9b7...`), carried in the spec, never read at runtime.

## What it is

`hive.upstream_learning` makes the existing PEFT watch an ordinary maintenance unit, the same way `operational_learning` is: `units(store_root)` / `run_unit(store_root, unit, ctx)`. No daemon, scheduler, second Store or selection authority. Reused: `research_tools.read_source`/guards, `memory_store.claim_version`, `operator_runtime._txn`, the one canonical Store, `disk_admission.reserve/release`, the supervisor's maintenance numbering.

- **Registration is explicit** (`register`, `register-peft`): only registered installed components are watched, no scan. `peft_watch()` carries exactly the old script's inputs, and the basis keeps the same seven fields (`BASIS_KEYS`), so an unchanged real upstream dedups against the existing canonical action `4e26533a...` (a test seeds the legacy record shape and shows no new action, observations 2 -> 3).
- **Cadence is the existing one:** a watch is due once per supervisor-numbered maintenance cycle (`supervisor/maint` n+1 vs `upstream/state/<id>.last_ordinal`, set only by supervisor-origin runs). No timer, token, dispatch or retry ceiling; need `(0,0,0)`.
- **Dedup:** unchanged basis = one small observation, no action, no claim version, no rediagnosis, `did_work False` (so it never suppresses ranking/improvement or starves a later unit). Changed source/release/installed file/environment/engine = one new action `QUALIFICATION_REQUIRED` + claim version with `supersedes_action` and `changed_basis_fields`; old actions are kept.
- **Changed installed interface:** if the installed loader now names `strict_adapter_check` the action is kind `upstream_requalification`, status `REQUALIFICATION_REQUIRED` (the stale gap is not repeated; nothing claims what the installed check does). The existing PEFT action stays `QUALIFICATION_REQUIRED`; strict missing/unexpected/incompatible-key behavior remains **NOT_EXERCISED**.
- **Retained bytes:** full source and release bytes as content-addressed `upstream_raw_bytes` artifacts (own sha256 + length); observation/action cite `source_bytes_ref`/`release_bytes_ref`; the reader envelope's `raw_sha256`/`raw_bytes` are cross-checked against the captured bytes (`check_observation` recomputes them); `rendered_reproduced` records whether the plain-text rule reproduces `rendered_sha256`. Identical bytes share one artifact, so repeat observations add only the small observation.
- **Per-watch isolation:** unavailable upstream, refused/unsupported source, bad release identity, local identity error, invalid registration, disk refusal and unexpected errors each become an explicit, signature-deduplicated state in `upstream/state/<id>.failure` (repeat only counts), leave actions/claims untouched, return `did_work False`, and never raise into the cycle.
- **Gates:** foreground (`queue_waiting`), pause, stop, STOP file and `maintenance_hold` are checked before retrieval and again before the write (nothing written if it arrives mid-retrieval). Operator calls honour them too. Each canonical write holds a `disk_admission` reservation (`upstream-watch/<id>`, one demand on `<store>/artifacts`, sized from the actual payload bytes plus whole kv pages x2, `observe_growth` False), released ok/error in `finally`.
- **Invocation evidence on every observation/action:** `supervisor_step` (ctx `queue_waiting` is a bound Supervisor method whose owner equals `supervisor/instance`, pid/token are this process, and `supervisor/state` written only by `Supervisor._step` names it; with `maintenance_n`), `supervisor_idle_command` (same live holder, not stepped: `supervisor idle`), or `operator_or_unattested`. Limit: `supervisor run` vs `step/once` are both `_step` and are not distinguished.

## Exact proposed maintenance hook (two hunks, root applies after its own source check)

Hunk 1, `_skill_units`, replace the final line `    return sorted(units, key=lambda u: (u["tier"], u["id"]))` with:

```python
    if importlib.util.find_spec("hive.upstream_learning"):  # P11: registered installed-component upstream watches are ordinary tier-2 units (one per supervisor-numbered cycle)
        try:
            from . import upstream_learning as UL
            units += UL.units(store_root)
        except Exception as e:  # visible, never silent and never fatal to the other learning units
            units.append({"tier": 2, "kind": "upstream_inspect", "id": "!error", "need": (0, 0, 0), "category": "maintenance", "error": f"{type(e).__name__}: {str(e)[:160]}"})
    return sorted(units, key=lambda u: (u["tier"], u["id"]))
```

Hunk 2, `learning_unit`, insert immediately before `        if u["kind"] == "cap_continuation":`:

```python
        if u["kind"].startswith("upstream_"):  # P11: a failing or unchanged watch reports and never starves the units behind it
            from . import upstream_learning as UL
            r = dict(base, **UL.run_unit(store_root, u, ctx))
            if r["did_work"]:
                return r
            if r.get("yielded"):
                return None
            blocked = blocked or r
            continue
```

Both anchors occur exactly once in the current (dirty) `maintenance.py`; the test asserts that, applies these exact pairs to a copy of the current source, and runs the real `run_cycle` and a real `Supervisor` on the copy. The JSON `hook.patch` equals the test's `PATCH` (a test compares them).

## What root must do

1. Source check: both anchors still unique in the then-current `maintenance.py`; apply the two hunks; CPU review.
2. Hold proof, then register once: `PYTHONPATH=C:/hive-work/cmp/src python -B -X utf8 -m hive.upstream_learning --store C:/hive-work/demo/c5d register-peft <authority>`.
3. Let the existing supervisor loop run its next due maintenance cycle (no new process), then `... -m hive.upstream_learning --store C:/hive-work/demo/c5d status`.
4. Expected if upstream and installed bytes are unchanged: `duplicate_action True`, actions stays 1 (`4e26533a...`), observations 2 -> 3, `origin_counts {operator_script_legacy: 2, supervisor_step: 1}`; if something changed, one new action instead. The retention check is `check_observation(store, last_observation)`.
5. Decide one consequence: `maintenance.learning_status` returns READY for the first pending unit, so after the supervisor increments `supervisor/maint` a registered watch shows READY `upstream_watch <id>` until the next cycle runs it (it is not pending in the end-of-cycle status of the cycle that ran it). Not changed here.

## Evidence (all injected retrieval/identity; real Store, claims, transactions, disk accounting, real run_cycle, real Supervisor)

Observations vs actionable gaps (actions): dedup 3 obs / 1 action, claim stays v1 and `claim_version` is never called on repeats; changed-inputs 6 obs / 5 actions (4 `QUALIFICATION_REQUIRED` + 1 `upstream_requalification`; engine, environment, installed file, then interface) with the repeat after the interface change deduplicated; source/release change: claim head keeps v1 as `versions[0]`; failure scenarios: 2 obs / 1 action with refusal/unavailable/identity/release failures leaving the record byte-equal; real cycle: good watch 2 obs / 1 action while the broken one (sorted first) is `UPSTREAM_UNAVAILABLE`; real Supervisor: 4 obs / 1 action with `{supervisor_step: 2, supervisor_idle_command: 1, operator_or_unattested: 1}` and `maintenance_hold` leaving it unrun; legacy-record compatibility: 3 obs (2 legacy) / 1 action. A watch write touches only `maintenance/upstream/*`, `upstream/*`, `memory/claims`, `resources/*`; jobs table unchanged; no `torch/peft/transformers/hive.adapter_runtime` import; `subprocess.Popen`, `urlopen`, `getaddrinfo`, `create_connection` are patched to fail.

Mutation checks (scratch copy, baseline 14/14 first): disable dedup -> 6 tests fail; drop hold check -> hold test fails; drop idle/step discriminator -> supervisor test fails; remove per-watch exception isolation -> isolation test fails; ignore interface name -> requalification test fails; ignore due-ordinal -> due test fails. Scratch deleted.

## Failure attempts, disclosed

1. First helper process reserved then exited, orphaning `dk-d4b513797c9f` (UNCERTAIN); I `confirm_released` it with evidence (nothing ran under it); later runs reserve, run pytest and release inside one owning process.
2. Run `-b`: SyntaxError (backslash in an f-string, Python 3.11) in my test.
3. Run `-c`: 3 failures, one a real module bug (`Refused` is a `ValueError`, so the duplicate-key check was swallowed; fixed), one wrong assumption in my test (second-resolution retrieval can make a re-cut release share claim content), one wrong waiting-iterator count.
4. Run `-d`: 1 NameError from a test edit that silently did not apply. Mutation run `m1` never started (helper missing PYTHONPATH, no reservation), `m2`/`m3` and `m4` failed from an incomplete scratch copy (no `scripts/`), not from the code.
5. Process gap: I proved the root hold before every reserve/release and before the JSON and MD writes, but did **not** run a proof before each individual earlier edit of src/tests files; those edits are in the new files only and the hold was still live and matching at every later check.

## Not demonstrated / open

Real network fetch, real `adapter_runtime.run_identity` subprocess, the real canonical store, and a real supervisor on canonical were not run. The source is read twice (reader, then exact bytes); a change between the two is refused as unavailable and retried next cycle. Retrieval and identity run inline in the maintenance cycle under the existing reader (15 s) and identity (60 s) timeouts. Practical model benefit is not shown: this only makes the gap and any change to it visible and requalifiable.
