# P09 independent review: operational learning + resident-context source path

Verdict: **NEEDS_FIXES** (scoped). The resident-context source change is PASS_SCOPED. Operational learning has 4 blockers that must be fixed before the supervisor-driven run on the canonical Store. 2 of them (B2, B1-observe) bite that first run directly.

Reviewer: Claude Opus 5.5, independent, read-only. cwd `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87` (dirty P08/P09 tree accepted).
Canonical `C:/hive-work/demo/c5d` was read only through `executable_skills.ReadOnlyStore`, with an explicit `db.close()`. No probes ran, so nothing was written to scratch and no disk reservation was made.
The only writes are this report and its JSON, under root hold `dk-bb2e4055a3ec`. Before writing I confirmed that hold is RESERVED, with pid 21792 and a live `_start_token` of 134410452943140077 that matches the stored token.
I made no supervisor control call or model call. I did not read the private brain, the held evaluator, the reserved TV input or the P08/P09 private media.

## Reviewed hashes (re-hashed after review, unchanged)
| file | sha256 |
|---|---|
| src/hive/operational_learning.py | 3a9630b28dfeb885246322a284eb14710c0a742cf34e0f36399eb5d497985234 |
| src/hive/maintenance.py (hook +19) | fdc1b75e8606d1968c1f4a41f8ee42361f14c2d5af17ce3945a5b84aee97d34d |
| tests/test_operational_learning.py | da24e418cdf902296f59aa9268783d4eff8ef750f961834c9d17b980e38c4094 |
| cohesive/p09-operational-integration.md | 9643e8351c87175b856c6678fab45830eb5fc9334e0977a11c300e87efa8cf30 |
| src/hive/source_workflow.py | 89a9395f36175f532a5836a68b39190a9547122baf28753c8be1b3e2071bc746 |
| cohesive/p09-source-context-before.py (baseline) | 7b3d1302d5f7020900e27dba510850f4e597e8325a39f49cdfadc3c1b22102a3 |
| tests/test_source_resident_context.py | c271303a91c23325bfd877ab6b03cfacab173fe5f1dacfd88d50eee8f9f506b1 |
| src/hive/m2_model.py (only `source_call` 838–960 reviewed; the A worker's adapter-binding edits are NOT part of this verdict) | 721be74a5165e5e622e120b01c3a60998337d98a6d14ec4eda3a0cecfe9ed54f |
| src/hive/resource_leases.py (reserve_context, settle, eligible, reconcile_occupancy) | 968c235161f0d0818077dc313f68bcecd606bd7dcb43faf56ea88d4c6730a382 |
| src/hive/supervisor.py (_due, _step, _maintenance) | e103f5a04bcc5e977382f47b892860b4e95d08132899a37deb1dba05cf755239 |
| src/hive/selection_pipeline.py (freeze evaluator path) | 0f8ff9310eb64f9b200d70504c178fb56c4641b6e7022986b3f7c92d5efcda74 |
| registered: p09-path-preflight-check-v2.py | 500dc1782343fb62eaabb867647eb55e8d4f85c24084a7456eb0b278e9121ece (equals the registered evaluator_sha256) |
| p09-path-preflight.contract.json / acceptance-v2 / registration | 87f39dd5… / 6b9c90a4… / 466075139… |

Tests: I ran none, so the counts below are taken from the coordinator's report. Operational learning: 18 focused tests, 31 with the two maintenance suites. Resident context: 7 new tests plus 66 prior, all passed. The fixes below come from reading the code and from the canonical read-only scan; I did not reproduce them in a scratch store.

## Blockers
**B1. Wrong and merged defect labels on real canonical data** (seen in the read-only scan). `source_workflow` never increments `job["attempts"]`: it is initialised at line 175 and never written again.
13 of the 14 canonical FAILED jobs have `usage.calls=3` and `propose#1..3` steps but `attempts=0`. `_diagnose` therefore labels them layer `code`, "failed before any model proposal", which is false.
`_signature` also merges `sj-0021f6fd2873` ("behaviour evidence failed") with the 12 "no verified change after 3 attempts" jobs, because both are `RuntimeError` with `failed_step` None.
The observe step diagnoses a signature once and never revisits it, so the first `oplearn_observe` on canonical would write these wrong records permanently.
The registered evidence job `sj-1ac6d27be306` really is zero-proposal (calls 0, only `prepare`), so `ol-a3c9433a43001d4a` itself is unaffected.
Patch:
- Keep `_observed()` exactly as it is. Its output is hashed into `evidence_sha256`, so any change would turn the registered hypothesis into EVIDENCE_REFUSED.
- Correct the counts only in observe/diagnose:
```python
def _facts(j, o):
    props = sum(1 for k in (j.get("steps") or {}) if k.startswith("propose#"))
    n = max(o["attempts"], props, int((j.get("usage") or {}).get("calls") or 0))
    m = re.match(r"\s*[\w.]+:\s*([^:;\n]*)", o["reason"] or "")
    return n, re.sub(r"\d+", "#", m.group(1)).strip()[:60] if m else None
# _signature(o, n, head): fields = {state, blocker_kind, failed_step, reason_class, reason_head: head, zero_attempts: n == 0}
# _diagnose(o, n): use n instead of o["attempts"]; _do_observe passes _facts(s.get(SW.JOB + jid), o)
```

**B2. One bad unit poisons maintenance, and would kill a dedicated supervisor branch.** `learning_unit` calls `OL.run_unit` with no guard. Several paths can raise:
- `_do_watch` and `_do_evaluate` call `_load` unguarded, and `_load` raises `Refused` on a tampered record.
- `_do_watch` reads `ev["changed_files"]` and `ev["checks"]` outside its `try`.
- `_do_submit` raises `RuntimeError` on a job-id mismatch.
- `_do_observe` calls `_observed` on any malformed job.

The exception reaches the supervisor, which records the cycle FAILED. The next cycle picks the same tier-1 unit first, so every other learning unit is starved forever. In a separate supervisor step (the cadence fix below), the same exception would end `Supervisor.run`.
Patch (operational_learning.run_unit):
```python
    try:
        return fn(store_root, unit["id"], ctx)
    except Exception as e:
        if unit["kind"] == "oplearn_observe":
            return {"did_work": False, "outcome": f"observe failed: {type(e).__name__}: {str(e)[:200]}", "status": "NEEDS_INPUT"}
        s = Store(store_root)
        try:
            with _txn(s):
                _move(s, unit["id"], "RUNTIME_REFUSED", ("REGISTERED", "SUBMITTING", "SUBMITTED", "AWAITING_EVALUATION"), detail=f"{type(e).__name__}: {str(e)[:300]}")
        finally:
            s.close()
        return {"did_work": True, "outcome": f"refused: {type(e).__name__}", "status": "NEEDS_INPUT"}
# FINAL |= {"RUNTIME_REFUSED"}; NEXT["RUNTIME_REFUSED"] = "inspect detail; register a successor (supersedes)"
```

**B3. The delivered artifacts are only loosely bound to the comparison.** `attach_comparison` accepts a candidate that carries *either* `evidence_ref` *or* `manifest_ref` anywhere in `candidate_ref`, `output_refs` or `source_refs`. So a candidate that merely cites the delivery as a source (a derived or edited variant) passes as "the exact delivered artifacts".
Patch: drop `source_refs` from `_cand_refs` and require both refs: `mine = [c for c in spec["candidates"] if exact <= _cand_refs(s, c)]`. The existing fixture `cand(..., extra=delivered)` still passes.

**B4. The frozen evaluator is not checked against file content.** Two gaps:
- `register` stores the operator-supplied `evaluator_sha256` without hashing the `evaluator_path` it was given.
- `attach_comparison` accepts a comparison frozen without `evaluator.path`, and `SP.freeze` only verifies the sha when a path is present. It also never compares the comparison's path with the registered one.

The registered hypothesis happens to be correct (the file sha equals the registered sha). Patch:
- `register`: `if a.get("evaluator_path") and hashlib.sha256(Path(a["evaluator_path"]).read_bytes()).hexdigest() != a["evaluator_sha256"]: raise Refused("evaluator_path content does not match evaluator_sha256")`
- `attach`: `if not ev.get("path") or (a.get("evaluator_path") and Path(ev["path"]).resolve() != Path(a["evaluator_path"]).resolve()): bad.append("comparison evaluator must be the registered, content-verified file")`

## Should fix (not blocking the first run)
- **S1. The successor "new evidence" check is weak.** An older repeat already coalesced into the same signature counts as unused evidence: canonical has 13 of them, which would allow 13 retries with no new information. Accept a successor only if its evidence is the head's own candidate job, has a different signature, or is a job created after the head's `registered_at`.
- **S2. A blocked candidate is invisible.** BLOCKED, NEEDS_RECONCILIATION, AWAITING_CHECK and PAUSED are not terminal, so the hypothesis sits at `SUBMITTED` and `status` shows nothing. Fix: `status` should include the job's state, blocker kind and next action.
- **S3. resident_context and operational learning conflict.** Every candidate is submitted as `background=True`. `_propose` then always refuses a resident-context call ("real foreground local inference only"), so the candidate parks BLOCKED with a misleading "load openai/gpt-oss-20b" next action and the hypothesis is stuck at SUBMITTED. Fix: `register` refuses `contract.get("resident_context")`. The registered contract has `resident_context: None`, so it is unaffected.
- **S4. Native harness candidates are not low priority.** For the registered `t3-claude` / `claude-sonnet-5-5` contract, `background` only changes the m2 lease category. A harness candidate takes a normal-priority `coding_harness` slot and runs FIFO, so the report's "low-priority" claim does not hold. `register` also omits the harness model and route from `producers`. Add `(contract.get("harness") or {}).get("model")` and `.get("route")`.
- **S5. A narrow window can adopt someone else's job.** After the claim, an identical contract submitted by another actor before `SW.submit` runs is adopted through the existing-job path. Fix: after submit, if `job["created_at"] < st["claimed_at"]`, set OWNERSHIP_CONFLICT.
- **S6. Evidence and delivery state are not re-checked.** Evidence may cite a non-FAILED (even DELIVERED or RUNNING) job: require a TERMINAL, non-DELIVERED state. `attach` and `evaluate` do not re-check that the job is still DELIVERED, which matters after a rollback.

## Resident-context source change (against the before-copy; old default caps remain): PASS_SCOPED
- The diff is exactly the `contract_problems` validation, the unclipped `_packet` caps when `resident_context`, and passing `resident_context` through `_propose`. Without `resident_context` the behaviour is identical to the baseline.
- No bypass found:
  - The gateway still refuses stub/fixture runs, a resident trial, `RL._BACKGROUND`, and any category other than local_inference.
  - `reserve_context` re-checks input+output against the captured context inside admission.
  - A harness route chosen by task context (the contract-level harness check does not cover it) ignores `resident_context` harmlessly: the harness uses its own `h.max_out` and admission, and packet limits only enter the request digest.
- Recovery gap, message only: with `outcome == "unknown"` (sent, no positive reply), `_propose` says "lease … settled at the worst case … retried under a new lease". In fact the until-completion lease stays UNKNOWN.
  - A rerun correctly reaches NEEDS_RECONCILIATION through `_recon_propose`.
  - But `--redo` (`_book_uncertain` → `settle(unknown)`) leaves it UNKNOWN, and `RL.eligible`/`reserve` then refuse all local inference ("uncertain resident inference requires explicit reconciliation"). `reconcile_occupancy` cannot release an UNKNOWN lease.
  - That release policy is existing RL design, not this change. Fix the message: for resident calls with `outcome == "unknown"`, raise `NeedsReconciliation` naming `r["lease"]` and the held slot.

## Cadence / dispatch: exact recommendation (parent implements)
Reading the canonical store confirms the risk the parent raised. Supervisor control is `pause: True`. MAINT is `n=31`, last run 14.9 h ago, with 2 new composition episodes (244 vs 242). So **maintenance is already due**: the first idle step after unpausing would run the full CM and maintenance cycle (promote, learning, acquire/improve, train/cleanup).
The other queues are clear: the one runnable-looking job `sj-9df800a40983` is PAUSED with `desired_state` PAUSED, which `next_runnable` skips, and there are no legacy jobs, work orders, pending hooks or runnable side tasks.

Do **not** put this in `_due()`. `_maintenance` calls `_due()` inside `O._txn(self.s)`:
- `OL.units(root)` opens a second mutable Store, whose constructor runs PRAGMA and CREATE.
- Borrowing `self.s` inside the transaction breaks `_eval_key`. `RunStates(...).resume` issues `BEGIN DEFERRED` on the same connection, the error is swallowed, and state becomes `None`. That makes `eval_key` differ between in-transaction and out-of-transaction reads, which can produce false evaluate work and a busy loop.

Recommended (outside any transaction):
1. In operational_learning, add a pure-read seam on a **borrowed** Store (never closed, no RunStates, no `_unobserved` scan):
```python
def actionable(s):
    """Supervisor cadence seam: hids with a submit/watch step ready now. kv reads only; caller owns `s`."""
    SW = _sw(); out = []
    for hid in s.get(IDX, []):
        st = s.get(STATE + hid) or {}
        if st.get("state") in ("REGISTERED", "SUBMITTING") or (st.get("state") == "SUBMITTED" and (s.get(SW.JOB + st["job_id"]) or {}).get("state") in SW.TERMINAL):
            out.append(hid)
    return out
```
   - Add `units(store_root, observe=True)` and `tick(store_root, ctx=None, observe=True)` so the fast path excludes `oplearn_observe` and its canonical OBS writes. Evaluate is driven by the parent's explicit `OL.tick` after an independent ingest.
2. In `Supervisor._step`, after the `ST.drain` idle branch and before `maintenance_due`:
```python
        if OL_actionable := self._oplearn_ready():          # borrowed self.s, outside any txn
            r = OL.tick(self.root, {"queue_waiting": self._queue_waiting}, observe=False)   # tick already uses RL.background_work + queue/pause gate
            if r and r.get("did_work"):
                return "maintenance"
        if c.get("maintenance_hold"):
            return "idle"
        if self.maintenance_due(): ...
```
   - `_oplearn_ready` = `try: return OL.actionable(self.s) except Exception: return []`. B2 must be fixed first so `tick` cannot raise; also wrap the `tick` in `try/except Exception` and record the error at most once per distinct message.
   - `maintenance_hold` needs no new API: `supervisor.control(store, maintenance_hold=True)` already accepts arbitrary flags. Set it before unpausing for the one-shot run and clear it afterwards. Without it, the due maintenance runs.
   - There is no busy loop: an actionable submit or watch always moves the state forward (one step per state change). A resource refusal or a yield returns no work, so the step falls through to idle and sleeps.
3. **Remove the submit gate `need=(0,0,30)`; use `(0,0,0)`.** Submitting only queues the job and makes no inference.
   - With the gate, any live lease ("local workload slots occupied") or a held UNKNOWN resident lease blocks the queueing indefinitely, while measuring nothing.
   - The candidate's real work is already gated at dispatch: `maintenance` for m2, `reserve_harness` for the registered t3-claude route.
   - Keep the queue_waiting and pause gates.
   - Trade-off: a candidate may queue and then park BLOCKED on resources, so S2's status visibility is needed.

Expected one-shot trace with `maintenance_hold` set, after unpausing:
1. Step 1: the operational-learning submit moves `ol-a3c9433a43001d4a` REGISTERED → SUBMITTING → SUBMITTED, and the job is QUEUED with background=True.
2. Step 2: `run_source_job` runs the native t3-claude job until it is terminal or parked.
3. Step 3 (terminal only): the watch moves the hypothesis to AWAITING_COMPARISON or CANDIDATE_FAILED. The supervisor then stays idle with no unrelated maintenance.

If the job parks instead (BLOCKED, NEEDS_RECONCILIATION or AWAITING_CHECK), the hypothesis stays SUBMITTED and the parent handles the job directly.
Before attaching any comparison, fix B3 and B4. Before any `oplearn_observe` on canonical, fix B1.

## Deviations
None from the brief.
