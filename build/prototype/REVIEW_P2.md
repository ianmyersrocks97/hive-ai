# REVIEW_P2: re-check of the REVIEW_P1 fixes (a62f671..afbe56a)

Reviewer: independent, read-only on src/tests/configs. Threat model as in P1: the attacker writes the store, goal and experiment records and controls
proposer output; the attacker cannot reach the signing key, configs/ or evaluator files.

## Verdict: BLOCK (on N1 alone)

Every P1 HIGH and MEDIUM is fixed, except M4, which is narrowed. The fixes are careful: stored plans are rebuilt from the registry, the replay is
re-verified by the oracle, failures are classed by allowlist, and admission re-measures the previous version. Honest plans and an honest
improvement still pass.

The block is a new HIGH, **N1**. It was there before these fixes and is the registry-op sibling of H2, which P1 missed. A forged
`operator/task/<tid>` record makes a registry step VERIFIED with no execution and no oracle. The goal then reads the forged artifact `ref` from
any path on disk. The PoC carries an outside file's content into `output/goal/<id>/` as a VERIFIED inventory diff, which the attacker can then read
from the store. The fix is about 15 lines (below). Once it lands, the verdict becomes ACCEPT WITH FIXES (N2 and N3 to fix or record as known risks).

Tests run on afbe56a (Docker-free; all used a short `--basetemp`):
- `tests/test_p_fix_runner.py tests/test_p_fix_admission.py tests/test_p_fix_model.py`: **40 passed** (98.8 s).
- `tests/test_p_planner.py test_p_improve.py test_p_model.py test_p_sec_hostile.py test_p_cli.py`: **66 passed, 1 skipped** (143 s).
- Review PoCs (appendix, not committed): **18 passed** (44.2 s). These are the 7 P1 PoCs adapted so they now assert the fix, plus variants, the new
  findings and one honest real-path admission.
- Honest stored-plan round-trip (appendix): **2 passed**. A DAG fan-out plan (H2 pictures) and a 3-step linear chain with a same-interface
  alternative both keep every run field after `_refresh_stored` and `validate_plan`: op, kind, inputs, after, expected_output, pins, report_name,
  dag and estimate.

---

## P1 findings: status

| ID | Status | Evidence (afbe56a) | PoC result |
|----|--------|--------------------|------------|
| H1 stored plan fields | **FIXED** | `goal_runner.py:767-803`: `_refresh_stored` keeps only step_id/op/inputs/pins. Kind, adapter, expected_output, verifier, allowance, after and report_name come from `ok` (`_step_from` `:744-764`). `STEP_ID` is checked at `:23`/`:776` and in `validate_plan` `:404-406`. The stored ranking is dropped and dag/estimate are recomputed (`:781`, `:799-802`). The contract id, budget clamp and fields are re-checked in `_check_stored_contract` `:806-815` (called at `:844`). Every write goes through `_goal_dir` `:27-32` + `O.contained` (`operator_runtime.py:391-399`). | The report_name escape now ends VERIFIED with no outside file. Honest round-trip passes. |
| H2 forged saved result | **FIXED** | `_cached_output` `goal_runner.py:613-627`: matching statement, the contract's artifact name, the ref resolves under `output/`, a size cap and a hash check. The oracle is re-run before VERIFIED (`:573-580`). Export names come from the contract, not the record (`:561-571`). The oracle is an exact-equality reference (`capcontract.py:37-38`), so forged bytes can only equal the correct answer. | The forged record (escape name, and wrong bytes under `output/` with a matching hash) is re-executed. Nothing is written outside. |
| M1 fallback interface | **FIXED** | `_discovered` `:693-695` recomputes alternatives from `_collapse(eligible_caps)` after the first failure. The stored ranking is never read. Run-plan substitution requires an equal `(types, arity, out)` (`:789`). Writing another interface's op straight into a stored step is refused by `validate_plan` (PoC). | Other-interface capability is not run; the op-swap variant gives PLAN_INVALID. |
| M2 integrity fail-closed | **FIXED** | `_failure_class` `:630-635`: exact-type allowlist, so `SandboxUnavailable` (a RuntimeError subclass) becomes INTEGRITY. `Refused` from load_module/exec_args is re-raised (`:591-592`). A missing chain head is INTEGRITY (`:655-657`). Run-plan substitutes only for "every version revoked" (`_revoked_iface` `:728-741`). Anything else goes to `bad`, then `integrity_failure` and PLAN_INVALID (`:785-787`, `:878-882`). Residual (see the PoC): a `docker run` exit 125 is still EXECUTION. That is harmless, because the next attempt re-inspects the image first. | Cleanup-unverified now gives STEP_FAILED with `integrity_failure` and no fallback. |
| M3 forged improve_eval | **FIXED** | `hive_admission.py:144-196`: the record flag is ignored. The base body, sha and active version must match (`:169-173`). The objective is re-validated (`:174`). The previous-version receipt is re-checked and, on the real path, **re-measured** (`:179-185`). `met` is recomputed (`:186-189`), the dev regression is re-run in a container (`:190-195`), and the statement signs the recomputed values (`:85-87`). Production passes `rerun=None` (`cap_cli.py:184`). | Forged improve_eval is refused. A forged previous receipt is refused on the real path ("does not reproduce"); only the `rerun=` test seam trusts it. Honest real-path improvement admits v2. |
| M4 version binding | **PARTIAL** | Fixed against record forgery: refused when the exp_id was already admitted, or when the body equals any admitted or revoked version (`:152-156`). An existing version requires an explicit improvement (`:157-165`). **Gap:** the binding reads the store chain. If a store writer deletes or rewinds `operator/capreg/<cap>` after a signed revoke, the authority sees no versions and re-admits the revoked body as v1 (PoC m4c). Root cause and fix: N2. | Re-admitting the revoked exp is refused, and so is the same body under a new exp_id. With the chain deleted it is admitted (m4c). |
| M5 clone URL | **FIXED** | `acq_github.py:93-103`: `clone_url` derives `https://github.com/<full_name>` and refuses any stored URL that differs. It is used for both resolve and clone (`acquire.py:275-279`), so the name the deny/allow gate checks is the source fetched. Nits N7. | n/a (F2 tests pass) |
| L1 history on read | **FIXED** | `cap_history.py:30-41`: rows are re-validated with the same rules as `record()`, and a non-list value is ignored. | The forged row no longer crashes planning. |
| L2 improve ledger | **FIXED (accepted design)** | `discovery.py:215-220`: own frozen budget AND a per-capability total of `2 x BUDGET`. See the answer below. | n/a |
| L3 latency objective | **FIXED** (removed) | `check_objective` `discovery.py:410-418` accepts only failure_class. `objective_result` `:425-431` is a pure function of two receipts, and the CLI help is updated. | n/a |
| L4 DRAFT approval | **FIXED** | `m2_model.py:115-121`: a DRAFT name or text, or a status other than active, is refused. A non-default backend needs `status: active` AND the file sha bound in configs (`apply_backend` `:51-52`, `model_dispatch.json:29` is `null`). That defeats both rename and edit. New functional problem: N4. | n/a (F3 tests pass) |
| L5 spend gate | **FIXED** (nit) | A priced model with no budget is refused (`:215-216`). `KeyError`/`TypeError`/`AttributeError` fail closed before HTTP (`:218`, `:230`). One project ledger `ROOT/.hive/model-spend-ledger.jsonl` (`:149-152`) sits outside the documented store `.hive/operator`. Nit: with the CLI default `--store .hive` (`cli.py:23`) the ledger, and also `.hive/c3-private`, sit inside the store root. Refuse a ledger path that resolves under the store. | n/a |
| L6 holdout leak / resume | **FIXED** | The previous version's counts are gone from `why` (`discovery.py:429`). On resume, the objective, `sha(base_body)` and the active base are re-validated before any prompt (`:530-540`). Residual by design: the candidate's own hidden failure count is still fed back (`:656`), one number per proposal. | n/a (F2 tests pass) |
| 9f27c0a | **PASS** | Only `capabilities/site.ref-*` and the types/docs/tests/export script changed; no src. The proposer sees spec.md (natural-language grammar, no code), `gen_public` cases and the envelope text. oracle.py and baseline.py are evaluator-side only and not referenced from `proposer`. `adapter_ref` is null. | n/a |

### Question: F2's per-capability improvement cap instead of the global ledger (L2): acceptable?

Yes. The global ledger is a lifetime cap of one discovery budget (`BUDGET[k] - g[k]`, never reset). Applying it to improvements would block every
improvement once the first discovery had spent it. The chosen bound is tighter in practice:
- each experiment needs an explicit `cap improve`;
- there are at most 2 per base version;
- each one has its own frozen budget;
- each capability has 2 discovery budgets in total;
- each new version needs the key holder.

Two caveats, neither blocking:
- The cap is per capability for its whole life, not per base version as the comment at `discovery.py:36` says. After about two fully spent
  improvement experiments, a capability can never be improved again. Fix the comment, or key the sum by `base_version`.
- Like the global ledger, it is summed from store-written experiment ledgers, so a store writer can reset it. The real-money bound is the F3
  project ledger, which is outside the documented store.

### Question: qwen in `qualified` with `measured: true` and no live receipt?

No. Set it to `measured: false` until the conductor records a live smoke receipt, and flip it in the same commit that adds that receipt to
`evidence`. Three reasons:
- `measured` is the only "qualified" gate in `model_dispatch.plan` (`model_dispatch.py:49`). The approval binding is a separate owner gate. With
  `measured: true`, binding `approval_sha256` alone makes qwen executable.
- The requested model comes from the store-written `frozen.proposer.model` (`discovery.py:569`), so a store writer could then route experiments to
  a model never measured on the evaluator.
- The live path is untested and does not work today (N4). The evidence line itself says no receipt exists.

---

## New findings

### N1 (HIGH, existed before these fixes, sibling of H2, missed in P1): a forged registry task replay is VERIFIED without any check, and the goal reads the forged ref from any path

- `operator_runtime.py:424-428`: `run_task` returns any saved `operator/task/<tid>` whose state is VERIFIED or REJECTED when `_replayable`
  (`:368-375`) holds. That needs only the current genome and the evaluator pin, both public in the store. No file, hash or oracle is checked, and
  `tid` is computable (`task_id` `:378-380`).
- `goal_runner.py:950-958`: the registry branch takes the forged artifacts and does `(store_root / a["ref"]).read_bytes()`. An absolute `ref`
  reads any file the process can read. Those bytes feed the next step, and the forged list becomes `rec["deliverable"]`.
- Scenario (PoC `test_poc_n1c...`):
  1. Store-write the convert task of `before.csv` with `ref` = an outside CSV file.
  2. Run `run_goal` for "compare before and after". The goal is VERIFIED, the convert step is `saved_result_replay` with 0 container runs, and
     inventory-diff runs on the outside file's rows. The oracle agrees, because it checks the diff against the forged input.
  3. The outside file's content now sits in `output/goal/<id>/`, which the attacker reads.

  PoC `n1` shows a single-step VERIFIED goal whose deliverable ref is the absolute outside path.
- Minimal fix:
  - `_finish`: also save the raw output as an artifact (`raw_output_ref = s.put_artifact({"text": out})`).
  - `run_task` replay: accept a record only if its artifact names are the op's fixed export set, each `ref == f"output/operator/{tid}/{name}"`,
    and each file hashes to `a["sha256"]`. Then reload the raw output, require `_sha(out) == raw_output_sha256`, and re-run
    `independent_verify(op, texts, out)` until it passes. Otherwise re-execute. This is the H2 rule applied to the second replay path.
  - `goal_runner` registry branch: read through `O.contained(store_root / "output" / "operator" / t["task_id"], a["name"])` and check the hash.

### N2 (MEDIUM, existed before these fixes; root cause of the M4 gap): revocation does not survive a store writer

- `capability_registry.py:72,75-85,119-150`: the chain head is a plain store key and every prefix of a valid chain verifies. A store writer who sets
  `operator/capreg/<cap>` back to the admit event makes a revoked v1 active again (PoC `n2`). Deleting the key and asking for a re-admission brings
  the revoked body back through the authority (PoC `m4c`). P1's answer to Q2 ("no revoked code executes") does not hold against a store writer.
  The code is still once-signed, rechecked and sandboxed.
- Minimal fix: `hive_admission.revoke` also appends `cap_id version impl_sha256` to an owner-written `configs/admission_revocations`, next to
  `admission_signers`. `_state` / `resolve_discovered` refuse a listed (cap, version), and `_chain_and_improvement` refuses a listed impl_sha256.

### N3 (LOW, defence in depth): `_write` follows a planted `<name>.tmp` link

- `operator_runtime.py:402-406` writes `path.with_suffix(".tmp")` with `write_bytes`. `contained()` checks only the final name. Reproduced as the
  same user on this machine: a pre-planted **hardlink** `output/goal/<gid>/report.json.tmp` (no privilege needed; symlinks were refused, WinError
  1314) made the goal write overwrite the link target.
- Whether a store-only principal can hardlink a file in `configs/` depends on OS policy, so this rates LOW.
- Fix: `fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".w-")` (O_EXCL, random name), write, then `os.replace`.

### N4 (LOW, functional, fails closed): an honestly activated qwen approval is refused in discovery

- The DRAFT carries the M2 caps (`proposals_total 48, model_calls 64, ...`), but discovery's policy requires `APPROVAL_CAPS` (`discovery.py:37,90`).
  `apply_backend` keeps the policy's caps. Simulated: the DRAFT activated with `activate_backend_approval.py` semantics and the sha bound gives
  `approval_problems(...) == ['caps']`.
- The F3 test drives qwen only through the stub, which skips the approval gate.
- Fix: give the DRAFT the C3 caps (or carry per-backend `approval_caps`) and add one non-stub `approval_problems` test on an activated copy. Keep
  `measured: false` until a live receipt exists.

### Nits (no security impact today)

- N5 `_refresh_stored` `:781` derives `dag` from the **stored** ops. If a revoked typed-slot op is substituted, `dag` can flip to False: report
  names collapse to `report.json` and the up-front estimate check is skipped. Derive it from `steps` after substitution.
- N6 A stored `allowance.timeout_s` "may only be lower" (`:749-752`), but it only feeds the estimate, so a store writer can only shrink the up-front
  budget check. Drop the stored value. `_check_stored_contract` checks `deliverable in T["types"]`, not `T["deliverables"]`, and does not validate
  the shape of `inputs[*]` (a KeyError crash, not a Refused).
- N7 `FULL_NAME` uses `^...$`, so a trailing newline matches. It is caught later by the whitespace check in `repo_intel._validate_repo_url`; use
  `fullmatch`. Store-injected candidates are not checked against deny/allow before the clone (`acquire.py:275-279`), so a denied github.com repo is
  fetched to disk and refused only at the card. Call `AG.source_refusal` before `clone_url`.
- N8 In run-plan, an excluded registry op gives PLAN_INVALID without `integrity_failure`. At run time, a primary revoked between plan and run no
  longer falls back (`_collapse` has no group for an op that is no longer eligible). Group it by `_revoked_iface` if that matters.
- N9 Revoking the only version is now permanent. With versions present a non-improvement is refused, and with nothing active an improvement is
  refused. Allow a non-improvement admission when `cur is None`, keeping the exp_id and impl_sha checks, if that is wanted. The `"DRAFT"`
  substring test (`m2_model.py:115`) also refuses an honest approval that uses the word anywhere.

---

## Appendix A: review PoCs (not committed)

Run: `python -m pytest <file> -q --basetemp D:/tmp/rv2 -c C:/hive-work/cmp/pyproject.toml --rootdir C:/hive-work/cmp -p no:cacheprovider`.
Result on afbe56a: `18 passed in 44.16s`. The P1 PoCs now assert the fix. `n1`, `n1c`, `n2`, `m4c` and `m3b_test_seam` demonstrate live gaps or
seams. `m2_docker_cli_error` documents a residual.

```python
"""REVIEW_P2 PoCs (not committed). Original P1 PoCs adapted to afbe56a (now asserting the fix), plus new findings N1/N2 and M3/M4 variants."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path("C:/hive-work/cmp")
sys.path.insert(0, str(ROOT / "tests")); sys.path.insert(0, str(ROOT / "scripts"))
import hive_admission as H
import test_capability_admission as TA
from test_p_planner import rig, admit, contract_for, two, goal, plan_of, BODY, RANGES, GOAL, FIRST, SECOND
from test_p_improve import beh, engine, auth, store, improve, reply, v1_body, active, FC, CAP
from hive import capability_registry as CR, capcontract as CC, discovery as D, experiment_compare as EC, goal_runner as G, operator_runtime as O
from hive.operator_runtime import Refused, _json, _sha
from hive.storage import Store


def _admit_contract(store_root, key, cap, c, body):
    st = {"schema": CR.SCHEMA, "cap_id": cap, "version": 1, "contract": c, "contract_sha256": CC.sha(c), "impl_sha256": _sha(body), "body": body,
          "harness_sha256": CC.harness_sha(c), "pin": CC.pin(c), "evaluation": {"pass_count": 10, "n": 10}, "lineage": {}, "authority": {}, "admitted_at": "t"}
    s = Store(store_root)
    try: CR.append(s, cap, "admit", statement=st, statement_sha=_sha(CR.canon(st)), signature=CR.sign(CR.canon(st), key), exp_id="direct")
    finally: s.close()


def _stored(rig, edit):
    root = rig.tmp / "in"; root.mkdir(exist_ok=True); (root / "ranges.txt").write_bytes(RANGES[0][2])
    contract, _ = G.prepare(rig.store, root, GOAL, ["ranges.txt"], "merged_intervals")
    assert G.plan_only(rig.store, contract, ["ranges.txt"])["state"] == "PLANNED"
    s = Store(rig.store); key = "operator/goal/" + contract["contract_id"]; rec = s.get(key)
    edit(s, rec["plan"]); s.set(key, rec); s.close()
    return G.run_plan(rig.store, contract["contract_id"], root)


# ------------------------------------------------------------ original P1 PoCs, now expected to be blocked
def test_poc_h1_report_name_contained(rig):
    admit(rig.store, rig.key, FIRST)
    r = _stored(rig, lambda s, p: p["steps"][0].update(report_name="../../../../outside/admission_signers"))
    assert r["state"] == "VERIFIED" and not (rig.tmp / "outside" / "admission_signers").exists()


def test_poc_h2_forged_saved_result_reexecuted(rig):
    admit(rig.store, rig.key, FIRST)
    s = Store(rig.store); r = CR.resolve_discovered(s, FIRST)
    tid = "u-" + _sha(_json({"cap": r["statement_sha"], "pin": CC.pin(CC.normalize(r["statement"])), "inputs": [_sha(RANGES[0][2])]}))[:20]
    payload = b"ssh-ed25519 AAAA...attacker key\n"; (rig.store / "evil.bin").write_bytes(payload)
    s.set("operator/capuse/" + tid, {"artifacts": [{"name": "../../../../outside/pwn.txt", "ref": "evil.bin", "sha256": _sha(payload)}],
                                     "verification": {"verdict": "PASS"}, "statement_sha": r["statement_sha"], "at": "t"}); s.close()
    out = goal(rig)
    assert out["state"] == "VERIFIED" and rig.calls and out["usage"]["container_runs"] == 1
    assert not (rig.tmp / "outside" / "pwn.txt").exists()


def test_poc_h2_forged_cache_under_output_with_wrong_bytes_reexecuted(rig):
    admit(rig.store, rig.key, FIRST)
    s = Store(rig.store); r = CR.resolve_discovered(s, FIRST); an = CC.normalize(r["statement"])["outputs"]["artifact_name"]
    tid = "u-" + _sha(_json({"cap": r["statement_sha"], "pin": CC.pin(CC.normalize(r["statement"])), "inputs": [_sha(RANGES[0][2])]}))[:20]
    payload = b"[[1,999]]"; (rig.store / "output").mkdir(exist_ok=True); (rig.store / "output" / "evil.json").write_bytes(payload)
    s.set("operator/capuse/" + tid, {"artifacts": [{"name": an, "ref": "output/evil.json", "sha256": _sha(payload)}],
                                     "verification": {"verdict": "PASS"}, "statement_sha": r["statement_sha"], "at": "t"}); s.close()
    out = goal(rig)
    assert out["steps"][-1]["mode"] == "retained_capability_execution" and (rig.store / out["deliverable"][0]["ref"]).read_bytes() != payload


def test_poc_m1_stored_ranking_other_interface_ignored(rig):
    admit(rig.store, rig.key, FIRST, BODY + "\n# BOOM\n")
    other = "cap-other-interface"; c = contract_for(other); c["outputs"]["type"] = "group_summary"
    _admit_contract(rig.store, rig.key, other, c, BODY)
    def edit(s, p):
        o = CR.resolve_discovered(s, other)
        p["steps"][0]["ranking"] = {"alternatives": [{"op": FIRST}, {"op": other, "version": o["version"], "statement_sha": o["statement_sha"]}]}
    r = _stored(rig, edit)
    assert r["state"] == "STEP_FAILED" and all(x["op"] != other for x in r["steps"])


def test_poc_m1_stored_op_swap_to_other_interface_refused(rig):
    """Variant: write the other-interface op straight into the step (pins copied from the public chain)."""
    admit(rig.store, rig.key, FIRST)
    other = "cap-other-interface"; c = contract_for(other); c["outputs"]["type"] = "group_summary"
    _admit_contract(rig.store, rig.key, other, c, BODY)
    def edit(s, p):
        o = CR.resolve_discovered(s, other)
        p["steps"][0].update(op=other, genome=o["statement_sha"], statement_sha=o["statement_sha"], version=o["version"])
    r = _stored(rig, edit)
    assert r["state"] == "PLAN_INVALID" and not rig.calls


def test_poc_m2_sandbox_integrity_no_fallback(rig, monkeypatch):
    from hive.adapters.isolation import SandboxUnavailable
    two(rig, BODY + "\n# SANDBOXFAIL\n"); inner = EC.run_isolated
    def run(src, *a, **k):
        if "SANDBOXFAIL" in src: raise SandboxUnavailable("BLOCKED_SANDBOX: timed out container cleanup could not be verified")
        return inner(src, *a, **k)
    monkeypatch.setattr(EC, "run_isolated", run)
    r = goal(rig)
    assert r["state"] == "STEP_FAILED" and r["fallbacks"] == [] and r["integrity_failure"]["op"] == FIRST


def test_poc_m2_docker_cli_error_exit_is_still_recoverable(rig, monkeypatch):
    """Residual (documented, not a bypass): `docker run` failing itself (exit 125, e.g. image removed between inspect and run) is a plain
    RuntimeError from _run_container and is classed EXECUTION, so the goal falls back. The next attempt re-inspects the image first."""
    two(rig, BODY + "\n# D125\n"); inner = EC.run_isolated
    def run(src, *a, **k):
        if "D125" in src: raise RuntimeError("candidate process failed (exit 125)")
        return inner(src, *a, **k)
    monkeypatch.setattr(EC, "run_isolated", run)
    r = goal(rig)
    assert r["state"] == "VERIFIED" and r["fallbacks"][0]["reason"] == "EXECUTION"


def test_poc_m3_forged_improve_eval_refused(store, auth, tmp_path, beh):
    out = improve(store, None, tmp_path, [reply(v1_body(store) + f"\n# v2 {i}\n") for i in range(3)], objective=FC)
    assert out["state"] == "REJECTED"
    s = Store(store); key = D.KEY + out["exp_id"]; rec = s.get(key); p = rec["proposals"][0]; h = p["sha256"]
    rec.update(state="CANDIDATE_PASSED", candidate_sha256=h, receipt=dict(p["acceptance"], path=f"receipt-candidate-{h[:12]}.json"),
               improve_eval={"objective": {"met": True}, "regression": {"new_passes_all": True}, "new": {"candidate_sha256": h}})
    s.set(key, rec); s.close()
    with pytest.raises(Refused, match="objective"):
        H.admit(store, out["exp_id"], auth, rerun=TA.rerun_fake(store))
    assert active(store) == 1


def _forge_prev_receipt(store, out):
    """M3 variant: also forge the self-hashed previous-version receipt to claim v1 had a wrong_output failure."""
    s = Store(store); key = D.KEY + out["exp_id"]; rec = s.get(key); p = rec["proposals"][0]; h = p["sha256"]
    rec.update(state="CANDIDATE_PASSED", candidate_sha256=h, receipt=dict(p["acceptance"], path=f"receipt-candidate-{h[:12]}.json"))
    s.set(key, rec); s.close()
    d = Path(store) / "discovery" / out["exp_id"]
    pf = d / f"receipt-previous_version-{rec['frozen']['improve']['base_impl_sha256'][:12]}.json"
    prev = json.loads(pf.read_text(encoding="utf-8"))
    prev.update(pass_count=prev["n"] - 1, verdict="FAIL"); prev.pop("receipt_sha256")
    prev["receipt_sha256"] = _sha(json.dumps(prev, sort_keys=True, separators=(",", ":")))
    pf.write_text(json.dumps(prev), encoding="utf-8")


def test_poc_m3b_forged_prev_receipt_refused_on_real_path(store, auth, tmp_path, beh):
    out = improve(store, None, tmp_path, [reply(v1_body(store) + f"\n# v2 {i}\n") for i in range(3)], objective=FC)
    _forge_prev_receipt(store, out)
    with pytest.raises(Refused, match="previous-version receipt does not reproduce"):
        H.admit(store, out["exp_id"], auth)  # rerun=None: the authority re-measures v1 (in-process evaluator via the engine fixture)
    assert active(store) == 1


def test_poc_m3b_test_seam_trusts_forged_prev_receipt(store, auth, tmp_path, beh):
    """Documents the seam: with rerun= given, the previous-version re-measure is skipped and the forged receipt admits v2."""
    out = improve(store, None, tmp_path, [reply(v1_body(store) + f"\n# v2 {i}\n") for i in range(3)], objective=FC)
    _forge_prev_receipt(store, out)
    res = H.admit(store, out["exp_id"], auth, rerun=TA.rerun_fake(store))
    assert res["version"] == 2


def test_poc_m4_readmit_revoked_refused(store, auth):
    H.revoke(store, CAP, 1, "v1 withdrawn", auth)
    with pytest.raises(Refused):
        H.admit(store, TA.EXP, auth, rerun=TA.rerun_fake(store))


def test_poc_m4b_same_body_under_new_exp_id_refused(store, auth):
    """Re-key the original experiment (new frozen -> new exp_id, same body, receipts re-forged) after revoking v1."""
    H.revoke(store, CAP, 1, "v1 withdrawn", auth)
    s = Store(store); rec = s.get(D.KEY + TA.EXP)
    fz = dict(rec["frozen"], attempt=99); sha = _sha(O._json(fz)); new = "d-" + sha[:20]
    rec = dict(rec, frozen=fz, frozen_sha=sha, exp_id=new); s.set(D.KEY + new, rec); s.close()
    with pytest.raises(Refused):
        H.admit(store, new, auth, rerun=TA.rerun_fake(store))


def test_poc_l1_forged_history_row_ignored(rig):
    two(rig)
    s = Store(rig.store); s.set("operator/caphist/" + FIRST, [{"v": 1, "status": "OK", "ms": "slow"}]); s.close()
    assert plan_of(rig)["steps"][0]["op"] == FIRST


# ------------------------------------------------------------ new findings
def test_poc_n1_forged_registry_task_replay_verified_without_check(rig):
    """N1: the registry-op replay in operator_runtime.run_task (sibling of H2) trusts a store-written operator/task record: VERIFIED, no execution,
    no oracle, and goal_runner reads the forged artifact ref from ANY path (absolute) as the step output / deliverable."""
    secret = rig.tmp / "outside" / "secret.csv"; secret.parent.mkdir(exist_ok=True); secret.write_bytes(b"id,group,bytes\nSECRET,x,1\n")
    ins = [("x.csv", "file", b"id,group,bytes\na.txt,docs,10\n")]
    c = G.make_contract("convert this file", ins, deliverable="canonical_rows")
    s = Store(rig.store)
    tid = O.task_id("convert", [(n, d) for n, _, d in ins])
    s.set("operator/task/" + tid, {"task_id": tid, "op": "convert", "state": "VERIFIED", "capability": {"genome": O.resolve(s, "convert")["genome"]},
                                   "verification": {"verdict": "PASS", "pin": O.evaluator_pin()},
                                   "artifacts": [{"name": "rows.csv", "ref": str(secret), "sha256": "0" * 64}, {"name": "report.json", "ref": str(secret), "sha256": "0" * 64}]})
    s.close()
    r = G.run_goal(rig.store, c, ins)
    assert r["state"] == "VERIFIED" and r["usage"]["container_runs"] == 0 and r["steps"][0]["mode"] == "saved_result_replay"
    assert r["deliverable"][0]["ref"] == str(secret)


def test_poc_n2_chain_head_rollback_reactivates_revoked_version(store, auth):
    """N2 (pre-existing): revocation is not durable against a store writer. Point the chain head back at the admit event: v1 is active again."""
    s = Store(store); admit_ref = CR.head(s, CAP); s.close()
    H.revoke(store, CAP, 1, "v1 withdrawn", auth)
    s = Store(store)
    with pytest.raises(CR.Unavailable):
        CR.resolve_discovered(s, CAP)
    s.set(CR.CHAIN + CAP, admit_ref)  # store write only; no key
    assert CR.resolve_discovered(s, CAP)["version"] == 1
    s.close()


def test_poc_n1c_forged_registry_replay_exfiltrates_outside_file_into_store_output(store, tmp_path):
    """N1 end to end: convert(before) is forged to 'replay' a file OUTSIDE the store; inventory-diff then runs on its bytes, the oracle agrees (it
    checks the diff against the forged input), and the outside file's content lands in output/goal/<id>/ inside the store, VERIFIED."""
    ins = [("before.csv", "file", TA.BEFORE), ("after.csv", "file", TA.AFTER)]
    c = G.make_contract("compare before and after", ins, deliverable="inventory_diff")
    r0 = G.run_goal(store, c, ins)
    assert r0["state"] == "VERIFIED" and [x["op"] for x in r0["steps"]][-1] == CAP
    conv = next(x for x in r0["steps"] if x["op"] == "convert")
    rows = next(a for a in conv["artifacts"] if a["name"] != "report.json")
    secret = tmp_path / "outside" / "secret.csv"; secret.parent.mkdir(exist_ok=True)
    secret.write_bytes((Path(store) / rows["ref"]).read_bytes().replace(b"a.txt", b"SECRET-OUTSIDE.txt"))
    s = Store(store); key = "operator/task/" + conv["task_id"]; t = s.get(key)
    t["artifacts"] = [dict(a, ref=str(secret)) if a["name"] == rows["name"] else a for a in t["artifacts"]]
    s.set(key, t); s.close()
    r = G.run_goal(store, c, ins)
    assert r["state"] == "VERIFIED" and r["steps"][0]["mode"] == "saved_result_replay"
    out = (Path(store) / r["deliverable"][0]["ref"])
    assert out.resolve().is_relative_to((Path(store) / "output").resolve()) and b"SECRET-OUTSIDE" in out.read_bytes()


def test_honest_improvement_admits_on_real_path(store, auth, tmp_path, beh):
    """Honest path: v1 is wrong on the hidden holdout, v2 fixes it; admission with rerun=None (re-measures v1, re-runs v2, dev regression) admits v2."""
    beh.flaw_old = True
    out = improve(store, None, tmp_path, [reply(v1_body(store) + "\n# v2\n")], objective=FC)
    s = Store(store); rec = s.get(D.KEY + out["exp_id"]); s.close()
    assert rec["state"] == "CANDIDATE_PASSED", (rec["state"], rec.get("reason"))
    res = H.admit(store, out["exp_id"], auth)
    assert res["version"] == 2 and active(store) == 2


def test_poc_m4c_deleted_chain_lets_revoked_body_be_readmitted(store, auth):
    """M4 residual (root cause N2): the version binding reads the store chain. Delete the chain head after a signed revoke and the authority sees a
    capability with no versions, so the original experiment is admitted again as v1 with the revoked impl_sha256."""
    s = Store(store); revoked_impl = CR.resolve_discovered(s, CAP)["statement"]["impl_sha256"]; s.close()
    H.revoke(store, CAP, 1, "v1 withdrawn", auth)
    s = Store(store); s.db.execute("DELETE FROM kv WHERE key = ?", (CR.CHAIN + CAP,)); s.db.commit(); s.close()
    res = H.admit(store, TA.EXP, auth, rerun=TA.rerun_fake(store))
    s = Store(store); cur = CR.resolve_discovered(s, CAP); s.close()
    assert res["version"] == 1 and cur["statement"]["impl_sha256"] == revoked_impl
```

## Appendix B: honest stored-plan round-trip (not committed)

Result on afbe56a: `2 passed in 2.46s`.

```python
"""Honest-path check: an honestly stored plan (linear and DAG) survives _refresh_stored + validate_plan unchanged in every field the run uses."""
import sys
from pathlib import Path
sys.path.insert(0, "C:/hive-work/cmp/tests")
import pytest
from test_p_site_planner import store, held, retain, mk, PICS, G_H2, G_H1, PAGES, MAN, EXTRACT, RESOLVE, CHECK, ALT, MATCH, PROPS, RECON
from hive import goal_runner as G

KEYS = ("step_id", "op", "kind", "inputs", "expected_output", "after", "genome", "statement_sha", "version", "adapter")


def _same(store, c):
    plan = G.plan_goal(store, c)
    assert plan["steps"] and not G.validate_plan(store, c, plan)
    new, subs, bad = G._refresh_stored(store, c, plan)
    assert not subs and not bad and not G.validate_plan(store, c, new)
    for a, b in zip(plan["steps"], new["steps"]):
        assert {k: a.get(k) for k in KEYS} == {k: b.get(k) for k in KEYS}
        assert a.get("report_name", "report.json") == b.get("report_name", "report.json")
        assert b["allowance"]["timeout_s"] <= a["allowance"]["timeout_s"]
    assert bool(plan.get("dag")) == bool(new.get("dag"))
    if plan.get("estimate"):
        assert new["estimate"]["container_runs"] == plan["estimate"]["container_runs"] and new["estimate"]["worst_wall_s"] == plan["estimate"]["worst_wall_s"]
    return plan, new


def test_dag_plan_roundtrip(store, held):
    retain(held, MATCH, PROPS, RECON)
    plan, new = _same(store, G.make_contract(G_H2, PICS))
    assert plan.get("dag")


def test_linear_chain_roundtrip(store, held):
    retain(held, EXTRACT, RESOLVE, CHECK, ALT)
    _same(store, G.make_contract(G_H1, [("site.json", "file", PAGES), ("manifest.json", "file", MAN)]))
```

---

## P3 re-check (a8e0a3d..c97e0d0, HEAD c97e0d0)

### Final verdict: ACCEPT

The HIGH and MEDIUM findings N1, N2 and M4 are fixed, and so are N3 and N4. What is left is one LOW residual and the earlier nits, recorded below as
known risks. None is needed for the prototype.

Runs (Docker-free; the live demo was not touched):
- The four P2 exploit PoCs (`n1`, `n1c`, `n2`, `m4c`) now **fail**, because the exploits are blocked.
- The P3 PoCs (Appendix C), which assert the fixes: **8 passed**.
- `test_p_fix_{runner,admission,model}{,2}.py` and `test_p_model.py`: **68 passed, 1 skipped**.
- The rewritten tests, plus the registry replay tests in `test_operator_runtime.py`: **5 passed**.

| Item | Status | Evidence |
|------|--------|----------|
| N1 registry replay | **FIXED** | `operator_runtime.py:418-439` `_verified_replay`: the raw output must sit at the fixed `output/operator/<tid>/raw_output.json` (`contained`) and hash as recorded. It is re-checked NOW by `independent_verify`, the exports are rebuilt by `_finish` from the verified bytes, and the state must re-derive. Otherwise the task re-executes (`:459`). The goal reads registry output only through `contained(output/operator/<tid>, name)` plus a hash check (`goal_runner.py:958-961`). PoCs: a forged ref is ignored and the task re-executed; a forged raw output at the fixed ref fails the fresh check; the outside file no longer reaches the store; an honest replay still replays. |
| N3 temp-file link | **FIXED** | `_write` `:402-414` uses `mkstemp` (O_EXCL, random name) and removes the temp file on any error. |
| N2 revocation durability | **FIXED** | `capability_registry.py:74-98,184-187`: owner-written `configs/capability_revocations.json`, beside the signers and outside the store. It is applied in `_state`, so rollback is covered too (rollback_target and rollback events). A malformed file fails closed. `revoke` writes the list before signing and restores it on failure (`hive_admission.py:201-217`). PoC: a rewound head stays Unavailable, and the file resolves outside the store. |
| M4 version binding | **FIXED** | `hive_admission.py:152`: a listed impl_sha256 is refused even with the chain deleted. PoC: m4c is now Refused ("listed in configs/capability_revocations.json"). |
| N4 qwen approval | **FIXED** | The DRAFT now carries `APPROVAL_CAPS`. A copy activated with the script's semantics and a bound sha gives `approval_problems == []`, and a one-byte edit is refused. `measured: false` is in the shipped config. |
| N9 DRAFT text | **FIXED** | `m2_model.py:115` refuses on name or `status` only. The activation script still refuses leftover DRAFT text. |
| Proposer per-call cap 2000 to 4096 | **OK** | The per-experiment output stays 6000 (`discovery.BUDGET.out_tokens`, `acquire.py:359` `min(..., 6000)`), and each call is clamped by `_left(out_tokens)`. `APPROVAL_CAPS` is unchanged, so the owner-signed totals hold. |
| Rewritten tests | **Not weakened** | `test_capcontract` mixed chain: the order is swapped (real admission v1, legacy statement v2), because a second non-improvement admission is now refused by design. It still covers mixed-schema execution, rollback and revoke. `test_g2_kernel`: tuple arity only. `test_p_fix_model`: qwen is measured only inside the test config. `test_p_model`: uses the discovery policy and caps. Revoke tests write the revocation list beside a monkeypatched `SIGNERS` (tmp), and the repo has no `configs/capability_revocations.json`. |

Known risks (non-blocking):
- **R1 (LOW, new residual):** rewinding the chain head past a later admit that was never revoked restores the older signed version without the key,
  a silent downgrade (PoC `test_p3_residual_rewind...`). If that matters, also record the newest admitted version per capability in the
  owner-written file, and refuse a head whose current version is lower.
- **Nit (new):** `_finish` now writes `raw_output.json` even when verification is not PASS. These are unverified bytes under `output/`; they are not
  served, because they are not in `artifacts`. `dict(saved, **fin)` keeps store-written display fields such as `reason`.
- **Still open from P2:** nits N5 to N8, and the N9 point that revoking a capability's only version is permanent.

## Appendix C: P3 PoCs (not committed)

Result on c97e0d0: `8 passed` (`-k test_p3_`). The file imports the Appendix A module for its fixtures.

```python
"""P3 re-check PoCs (not committed): the N1/N2/M4c exploits now assert the fix, plus variants and one residual."""
import hashlib, json, sys
from pathlib import Path
import pytest
sys.path.insert(0, "C:/Users/ianmy/AppData/Local/Temp/claude/0fa2f3b7e932577a/0e40f804-4247-4c0c-869e-fa8ca7db7c54/scratchpad")
from poc_p2 import *  # noqa: F401,F403  (fixtures + helpers)
from test_p_improve import improve, reply, v1_body, active, FC


def test_p3_n1_forged_task_ref_ignored_reexecuted(rig):
    secret = rig.tmp / "outside" / "secret.csv"; secret.parent.mkdir(exist_ok=True); secret.write_bytes(b"id,group,bytes\nSECRET,x,1\n")
    ins = [("x.csv", "file", b"id,group,bytes\na.txt,docs,10\n")]
    c = G.make_contract("convert this file", ins, deliverable="canonical_rows")
    s = Store(rig.store); tid = O.task_id("convert", [(n, d) for n, _, d in ins])
    s.set("operator/task/" + tid, {"task_id": tid, "op": "convert", "state": "VERIFIED", "capability": {"genome": O.resolve(s, "convert")["genome"]},
                                   "verification": {"verdict": "PASS", "pin": O.evaluator_pin()},
                                   "artifacts": [{"name": "converted.json", "ref": str(secret), "sha256": "0" * 64}]}); s.close()
    r = G.run_goal(rig.store, c, ins)
    assert r["state"] == "VERIFIED" and r["usage"]["container_runs"] == 1 and r["steps"][0]["mode"] != "saved_result_replay"
    assert r["deliverable"][0]["ref"].startswith("output/operator/")


def test_p3_n1_forged_raw_output_at_fixed_ref_fails_fresh_check(rig):
    ins = [("x.csv", "file", b"id,group,bytes\na.txt,docs,10\n")]
    c = G.make_contract("convert this file", ins, deliverable="canonical_rows")
    s = Store(rig.store); tid = O.task_id("convert", [(n, d) for n, _, d in ins])
    raw = json.dumps({"converted": json.dumps([{"id": "FORGED", "group": "x", "bytes": 1}])}).encode()
    d = rig.store / "output" / "operator" / tid; d.mkdir(parents=True); (d / "raw_output.json").write_bytes(raw)
    s.set("operator/task/" + tid, {"task_id": tid, "op": "convert", "state": "VERIFIED", "capability": {"genome": O.resolve(s, "convert")["genome"]},
                                   "verification": {"verdict": "PASS", "pin": O.evaluator_pin()}, "raw_output_ref": f"output/operator/{tid}/raw_output.json",
                                   "raw_output_sha256": O._sha(raw), "artifacts": []}); s.close()
    r = G.run_goal(rig.store, c, ins)
    assert r["state"] == "VERIFIED" and r["usage"]["container_runs"] == 1
    assert b"FORGED" not in (rig.store / r["deliverable"][0]["ref"]).read_bytes()


def test_p3_n1c_outside_file_not_exfiltrated_honest_replay_still_works(store, tmp_path):
    ins = [("before.csv", "file", TA.BEFORE), ("after.csv", "file", TA.AFTER)]
    c = G.make_contract("compare before and after", ins, deliverable="inventory_diff")
    r0 = G.run_goal(store, c, ins); conv = next(x for x in r0["steps"] if x["op"] == "convert")
    rows = next(a for a in conv["artifacts"] if a["name"] != "report.json")
    secret = tmp_path / "outside" / "secret.csv"; secret.parent.mkdir(exist_ok=True)
    secret.write_bytes((Path(store) / rows["ref"]).read_bytes().replace(b"a.txt", b"SECRET-OUTSIDE.txt"))
    s = Store(store); key = "operator/task/" + conv["task_id"]; t = s.get(key)
    t["artifacts"] = [dict(a, ref=str(secret)) if a["name"] == rows["name"] else a for a in t["artifacts"]]; s.set(key, t); s.close()
    r = G.run_goal(store, c, ins)
    assert r["state"] == "VERIFIED" and r["steps"][0]["mode"] == "saved_result_replay"  # honest raw output re-verified; forged ref ignored
    assert b"SECRET-OUTSIDE" not in (Path(store) / r["deliverable"][0]["ref"]).read_bytes()


def test_p3_n2_rewound_head_stays_revoked(store, auth):
    s = Store(store); admit_ref = CR.head(s, CAP); s.close()
    H.revoke(store, CAP, 1, "v1 withdrawn", auth)
    s = Store(store); s.set(CR.CHAIN + CAP, admit_ref)
    with pytest.raises(CR.Unavailable):
        CR.resolve_discovered(s, CAP)
    s.close()


def test_p3_m4c_deleted_chain_cannot_readmit_revoked_body(store, auth):
    H.revoke(store, CAP, 1, "v1 withdrawn", auth)
    s = Store(store); s.db.execute("DELETE FROM kv WHERE key = ?", (CR.CHAIN + CAP,)); s.close()
    with pytest.raises(Refused, match="capability_revocations"):
        H.admit(store, TA.EXP, auth, rerun=TA.rerun_fake(store))


def test_p3_revocation_file_is_outside_the_store(store, auth):
    H.revoke(store, CAP, 1, "v1 withdrawn", auth)
    p = CR.revocations_path().resolve()
    assert p.is_file() and not p.is_relative_to(Path(store).resolve()) and p.parent == Path(CR.SIGNERS).resolve().parent


def test_p3_residual_rewind_downgrades_to_older_unrevoked_version(store, auth, tmp_path, beh):
    """Residual (LOW): rewinding the head past a later admit (no revoke) re-activates the older signed version without the key."""
    s = Store(store); v1_ref = CR.head(s, CAP); s.close()
    beh.flaw_old = True
    out = improve(store, None, tmp_path, [reply(v1_body(store) + "\n# v2\n")], objective=FC)
    H.admit(store, out["exp_id"], auth)
    assert active(store) == 2
    s = Store(store); s.set(CR.CHAIN + CAP, v1_ref); s.close()
    assert active(store) == 1


def test_p3_n4_activated_qwen_draft_passes_body_checks():
    from hive import m2_model as M
    import tempfile
    d = json.loads((ROOT / "build/prototype/approvals/qwen3.8-27b.approval.DRAFT.json").read_text(encoding="utf-8"))
    d.update(status="active", approver="Owner", approved_at="2026-11-26T00:00:00Z", statement="I authorise this local backend.")
    t = Path(tempfile.mkdtemp()) / "qwen.approval.json"; data = (json.dumps(d, indent=2) + "\n").encode(); t.write_bytes(data)
    cfg = json.loads((ROOT / "configs/model_dispatch.json").read_text(encoding="utf-8"))
    assert cfg["qualified"]["qwen/qwen3.8-27b"]["measured"] is False
    e = next(x for x in cfg["backends"]["list"] if x["id"] == "qwen/qwen3.8-27b"); e.update(approval_path=str(t), approval_sha256=hashlib.sha256(data).hexdigest())
    assert M.approval_problems(t, M.apply_backend(D.pol(), "qwen/qwen3.8-27b", cfg)) == []
    t.write_bytes(data + b" ")
    assert "approval file sha256 differs from the bound sha256 (renamed or edited)" in M.approval_problems(t, M.apply_backend(D.pol(), "qwen/qwen3.8-27b", cfg))
```
