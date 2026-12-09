"""HIVE v4 operator integration: six deterministic operators + S08 local policy + S05 checks through the EXISTING executor.

Every case uses disposable Stores (pytest tmp dirs) and fresh CLI subprocesses with HIVE_RESOURCE_FIXTURE=1 (never the canonical
c5d Store, models, network or evaluator data). Fixture `expected` blocks are hand-written references; the operators are never
re-run to derive an expected answer. Nothing here qualifies a capability."""
import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from hive import pantheon_operator_adapter as PA
from hive import pantheon_operators as PO
from hive import pantheon_policy as PP
from hive import pantheon_runtime as R
from hive import pantheon_verification as V
from hive import work_orders as W
from hive.storage import Store

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "configs" / "pantheon-fixtures"
EXAMPLE = ROOT / "configs" / "pantheon-operator-example"
VID = "verifier:operator-envelope-reference@v1"
BOOT = "import sys\nfrom hive import disk_admission as d\nd.free_bytes = lambda p: 8 << 30\nfrom hive.cli import main\nraise SystemExit(main(sys.argv[1:]))\n"
CAPS = {t["tool_id"]: t for t in PO.list_tools()}


class Cli:
    def __init__(self, tmp):
        self.tmp, self.store = tmp, tmp / "state"
        self.env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), HIVE_RESOURCE_FIXTURE="1", HIVE_RUNTIME_PROFILE="development", PYTHONIOENCODING="utf-8")
        assert "c5d" not in str(self.store)

    def raw(self, *args):
        p = subprocess.run([sys.executable, "-c", BOOT, "--store", str(self.store), *map(str, args)], cwd=ROOT, env=self.env, capture_output=True, text=True, timeout=240)
        return p.returncode, p.stdout, p.stderr

    def __call__(self, *args, rc=0):
        code, out, err = self.raw(*args)
        assert code == rc, f"rc {code} != {rc}\nstdout={out[-1500:]}\nstderr={err[-1800:]}"
        return json.loads(out) if rc == 0 else err

    def doc(self, name, obj):
        p = self.tmp / "docs" / f"{name}.json"
        p.parent.mkdir(exist_ok=True)
        p.write_text(json.dumps(obj), encoding="utf-8")
        return p


@pytest.fixture
def env(tmp_path):
    return Cli(tmp_path)


def fixture_case(tool, case_id):
    fx = json.loads((FIX / f"{tool}.json").read_text(encoding="utf-8"))
    return next(c for c in fx["cases"] if c["id"] == case_id), fx.get("compare_default", "exact")


def package(env, tool, payload, reference, *, compare="exact", attempts=1, verifier=VID, reference_kind="synthetic_fixture", name="in"):
    """(task, recipe, order) for ONE operator step with one requested S05 check. `payload` is a mapping or raw text."""
    inp = env.tmp / name
    inp.mkdir(exist_ok=True)
    (inp / "step-1.input.json").write_text(payload if isinstance(payload, str) else json.dumps(payload), encoding="utf-8")
    meta = CAPS[tool]
    recipe = {"template": "hive:rcp:RCP01", "nodes": [{"id": "n1", "operator": meta["operator"], "operator_kind": meta["operator_kind"],
                                                        "inputs": {"input": meta["operator_input_schema"]}, "outputs": {"result": meta["operator_output_schema"]},
                                                        "settings": {"work_order_step": 1}}],
              "edges": [], "combine": "sequential", "run": "sequential", "verifier": verifier, "context_policy": {}}
    check = {"step": 1, "output": "envelope.json", "verifier": verifier, "acceptance": {"kind": "operator-envelope-reference", "tool_id": tool, "compare": compare},
             "reference": reference, "reference_kind": reference_kind}
    task = {"task_id": f"hive:task:{tool.replace('.', '-')}-lane", "task_rev": 1, "objective": f"Run {tool} on one frozen synthetic input and check it against a hand-written reference.",
            "family": "hive:family:deterministic-operators@v1", "capability_ids": [meta["capability"]], "mode": "practice", "activity": "PRACTICE", "constraints": {},
            "acceptance": {"required_outputs": ["envelope.json"], "checks": [check]}, "risk": "R1",
            "budget": {"input_tokens": 0, "output_tokens": 0, "context_tokens": 0, "wall_seconds": 300, "spend": 0, "attempts": attempts}}
    order = {"schema": "hive-work-order-v1", "goal": f"Run {tool} once.", "input": str(inp), "steps": [{"capability": tool, "attempts": attempts, "args": {"input": "step-1.input.json"}}], "wall_s": 120}
    return task, recipe, order


def submit(env, task, recipe, order, intent="i1", rc=0):
    return env("pantheon", "submit", "--task", env.doc("task", task), "--recipe", env.doc("recipe", recipe), "--order", env.doc("order", order), "--intent-id", intent, rc=rc)


def lane(tool):
    """(payload, reference, compare) from the hand-written fixture; lexrank builds its per-arm reference from the hand-derived ranked ids."""
    if tool == "pantheon.lexrank":
        case, _ = fixture_case(tool, "lex-ord-1")
        ids = case["expected"]["arms"]["tokenized_bm25"]["ranked_ids"]
        return (dict(case["input"], method="tokenized_bm25"),
                {"status": "ok", "result": {"method": "tokenized_bm25", "ranking": [{"id": i, "rank": n + 1} for n, i in enumerate(ids)]}}, "subset")
    case_id = {"pantheon.arith": "arith-ord-2", "pantheon.fields": "fields-ord-1", "pantheon.pyast": "pyast-ord-1",
               "pantheon.contradict": "contra-ord-1", "pantheon.docparse": "doc-ord-1"}[tool]
    case, default = fixture_case(tool, case_id)
    return case["input"], case["expected"], case.get("compare", default)


def kv_rows(store):
    s = Store(store)
    try:
        return {r["key"]: r["value"] for r in s.db.execute("SELECT key,value FROM kv")}
    finally:
        s.close()


def tree_digest(store):
    return {p.relative_to(store).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(Path(store).rglob("*")) if p.is_file()}


def ledger_lines(store):
    p = Path(store) / "workorder-usage.jsonl"
    return len(p.read_text(encoding="utf-8").splitlines()) if p.exists() else 0


# ------------------------------------------------------------------ the six lanes: real CLI -> executor -> output -> observer -> S05
@pytest.mark.parametrize("tool", sorted(CAPS))
def test_lane_real_cli_executor_observer_and_s05(env, tool):
    payload, reference, compare = lane(tool)
    sub = submit(env, *package(env, tool, payload, reference, compare=compare))
    jid = sub["job_id"]
    mapping = sub["binding"]["mapping"][0]
    assert mapping["capability"] == tool and mapping["input_name"] == "step-1.input.json" and len(mapping["input_sha256"]) == 64
    assert sub["binding"]["verification_plan"][0]["verifier_id"] == VID
    pre = env("pantheon", "inspect", jid)
    assert pre["markers"]["issued"] == [] and all(not e["gate"]["ready"] and e["gate"]["missing"] == ["policy"] for e in pre["effects"])
    ran = env("pantheon", "run", jid)
    assert ran["canonical"]["state"] == "VERIFIED" and ran["problems"] == [] and ran["run"]["verification_errors"] == []
    step = ran["steps"][0]
    assert step["state"] == "ACCEPTED" and step["verified_on_disk"] and step["observation_ok"] and step["attempts"][0]["state"] == "ACCEPTED"
    assert any(o["name"] == "envelope.json" for o in step["outputs"]) and step["inputs"] == [{"name": "step-1.input.json", "sha256": mapping["input_sha256"]}]
    # the actual output is the operator's own envelope, byte-for-byte stable
    envelope = json.loads((env.store / next(o["store_path"] for o in step["outputs"] if o["name"] == "envelope.json")).read_text(encoding="utf-8"))
    assert envelope["schema"] == "hive-pantheon-operator-result-v1" and envelope["status"] == "ok" and envelope["tool_id"] == tool
    # OBS from the executor observer receipt, VER only from the S05 verdict for exactly this property
    assert ran["markers"]["issued"] == ["OBS", "VER"]
    ver = [c for c in ran["claims"] if "VER" in c["markers"]]
    assert len(ver) == 1 and ver[0]["scope"] == {"property": VID} and ver[0]["artifact"] == "step-1/envelope.json"
    assert ran["verification"]["checks"][0]["status"] == "valid" and ran["verification"]["checks"][0]["outcome"] == "accepted"
    assert ran["acceptance"]["met"] and ran["acceptance"]["verified"]
    assert ran["qualification"]["status"] == "UNKNOWN" and ran["qualification"]["evidence"] == []
    # S08: receipt-backed effect gate; costs: actual wall time, zero model/spend, unmeasured tokens are null
    assert all(e["gate"]["ready"] and e["gate"]["policy_receipt"] for e in ran["effects"])
    assert ran["costs"]["model_calls"] == 0 and ran["costs"]["spend"] == 0 and ran["costs"]["wall_s"] > 0 and ran["costs"]["input_tokens"] is None
    assert ran["costs"]["executor_reported_model_calls"] is None and ran["run"]["model_calls"] == 0
    # result manifest: members, inputs/outputs, attempts, verification, costs
    assert ran["result"]["recorded"]
    s = Store(env.store)
    try:
        manifest = s.read_artifact(s.get(R.RESULT + jid)["ref"])
        member = manifest["members"][0]
        assert member["operator"] == CAPS[tool]["operator"] and member["inputs"][0]["name"] == "step-1.input.json"
        assert "envelope.json" in {o["name"] for o in member["outputs"]} and member["attempts"][0]["state"] == "ACCEPTED"
        assert manifest["verification"][0]["outcome"] == "accepted" and manifest["costs"]["model_calls"] == 0 and manifest["qualification"]["status"] == "UNKNOWN"
        assert manifest["markers"] == ["OBS", "VER"] and manifest["effects"][0]["ready"] is True
        # mandatory authenticated claim path and receipt resolution from a fresh read-only authority
        rid = ran["verification"]["checks"][0]["receipt_id"]
        body = V.read_verdict(s, rid)
        assert V.validate_stored_claim(s, body["claim"])["markers"] == ["VER"]
        assert V.authority(env.store).resolver(rid)["outcome"] == "accepted"
        assert body["receipt"]["verifier_id"] == VID and body["receipt"]["method"] == "exact_scoped"
    finally:
        s.close()
    # a different process reads the same thing, read-only, and a second run duplicates nothing
    before, rows, lines = tree_digest(env.store), kv_rows(env.store), ledger_lines(env.store)
    again = env("pantheon", "inspect", jid, "--canonical")
    assert again["canonical"]["state"] == "VERIFIED" and again["markers"]["issued"] == ["OBS", "VER"] and again["problems"] == []
    env("pantheon", "status", jid), env("pantheon", "list")
    assert tree_digest(env.store) == before and kv_rows(env.store) == rows   # read-only: no byte, sidecar or row changed
    replay = env("pantheon", "run", jid)
    assert replay["run"]["attempted"] is False and replay["result"]["recorded"] is False and replay["result"]["same"] is True
    assert ledger_lines(env.store) == lines == 1 and len([k for k in kv_rows(env.store) if k.startswith(PP.PREFIX)]) == 1
    assert len([k for k in kv_rows(env.store) if k.startswith(V.PREFIX)]) == 1


def test_example_directory_runs_end_to_end_with_three_verified_lanes(env, tmp_path):
    inp = tmp_path / "example-input"
    shutil.copytree(EXAMPLE / "input", inp)
    order = json.loads((EXAMPLE / "order.json").read_text(encoding="utf-8"))
    order["input"] = str(inp)
    sub = submit(env, json.loads((EXAMPLE / "task.json").read_text(encoding="utf-8")), json.loads((EXAMPLE / "recipe.json").read_text(encoding="utf-8")), order)
    ran = env("pantheon", "run", sub["job_id"])
    assert ran["canonical"]["state"] == "VERIFIED" and ran["problems"] == [] and ran["run"]["verification_errors"] == []
    assert [c["outcome"] for c in ran["verification"]["checks"]] == ["accepted"] * 3 and ran["markers"]["issued"] == ["OBS", "VER"]
    assert ran["acceptance"]["verified"] and ran["qualification"]["status"] == "UNKNOWN"
    assert [s["capability"] for s in ran["steps"]] == ["pantheon.arith", "pantheon.lexrank", "pantheon.fields"]


def test_generated_registry_pins_the_adapter_and_operator_sources(tmp_path):
    """The legacy-registry form is generated for THIS installation (checkout or wheel): absolute module paths, nothing relative to a repo."""
    out = subprocess.run([sys.executable, "-m", "hive.pantheon_operator_adapter", "write-registry", str(tmp_path / "ops")], cwd=tmp_path, capture_output=True, text=True,
                         env=dict(os.environ, PYTHONPATH=str(ROOT / "src")), timeout=60)
    assert out.returncode == 0, out.stderr
    path = Path(out.stdout.strip())
    reg = W._registry(path)
    assert set(reg["capabilities"]) == set(CAPS) and reg["cwd"] == str(path.parent.resolve())
    pins = {Path(p).name: d for p, d in reg["pins"].items()}
    assert {"registry.json", "pantheon_operator_adapter.py", "pantheon_operators.py", Path(sys.executable).name} <= set(pins)
    assert pins["pantheon_operators.py"] == PO.MODULE_SHA256
    assert pins["pantheon_operator_adapter.py"] == hashlib.sha256(Path(PA.__file__).read_bytes()).hexdigest()
    argv = reg["capabilities"]["pantheon.arith"]["actions"]["run"]
    assert Path(argv[0]) == Path(sys.executable).resolve() and Path(argv[2]) == Path(PA.__file__).resolve() and Path(argv[5]) == Path(PO.__file__).resolve()
    assert not (EXAMPLE / "registry.json").exists()    # the bound path derives its registry; no repo-relative registry is shipped
    assert PA.ensure_registry(tmp_path / "ops") == path
    assert path.read_bytes() == (json.dumps(PA.registry_document(), indent=1, sort_keys=True) + chr(10)).encode("utf-8")


def test_bound_descriptor_pins_operator_adapter_and_registry_sources(env):
    payload, reference, compare = lane("pantheon.arith")
    jid = submit(env, *package(env, "pantheon.arith", payload, reference, compare=compare))["job_id"]
    s = Store(env.store)
    try:
        job = s.get(W.JOB + jid)
        pins = s.read_artifact(job["tools"]["projection_ref"])["descriptors"]["pantheon.arith"]["source_pins"]
        names = {Path(p).name for p in pins}
        assert {"pantheon_operator_adapter.py", "pantheon_operators.py", "registry.json", Path(sys.executable).name} <= names
        assert W.tool_snapshot(s.read_artifact(job["definition_ref"])["registry"])["tools"]["pantheon.arith"]["source_pins"] == pins
    finally:
        s.close()


# ------------------------------------------------------------------ baselines, refusals and false acceptance
def test_baseline_wrong_expected_reference_is_refuted_and_never_accepted(env):
    payload, reference, compare = lane("pantheon.arith")
    wrong = copy.deepcopy(reference)
    wrong["result"]["canonical"] = "3"
    ran = env("pantheon", "run", submit(env, *package(env, "pantheon.arith", payload, wrong, compare=compare))["job_id"])
    assert ran["canonical"]["state"] == "VERIFIED" and ran["problems"] == []
    check = ran["verification"]["checks"][0]
    assert check["status"] == "valid" and check["outcome"] == "refuted" and check["markers"] == ["REF"]
    assert "VER" not in ran["markers"]["issued"] and "REF" in ran["markers"]["issued"]
    assert ran["acceptance"]["met"] is False and ran["acceptance"]["verified"] is False   # the file exists; the property does not hold


def test_operator_refusal_exit_zero_is_not_an_accepted_step(env):
    payload, reference, compare = lane("pantheon.arith")
    jid = submit(env, *package(env, "pantheon.arith", {"expression": "1/0"}, reference, compare=compare))["job_id"]
    ran = env("pantheon", "run", jid)
    step = ran["steps"][0]
    assert ran["canonical"]["state"] == "BLOCKED" and step["state"] == "RUNNING" and step["attempts"][0]["state"] == "REJECTED"
    assert "operator refused: division_by_zero" in step["attempts"][0]["discrepancy"] and step["outputs"] == []
    assert ran["markers"]["issued"] == [] and ran["acceptance"]["met"] is False and ran["acceptance"]["verified"] is False
    assert ran["verification"]["checks"][0]["status"] == "pending" and ran["result"] is None
    # raw operator output is preserved as evidence even though nothing was accepted
    s = Store(env.store)
    try:
        attempt = s.get(W.JOB + jid)["steps"][0]["attempts"][0]
        raw = json.loads(Path(attempt["artifact"]).read_text(encoding="utf-8"))
        assert raw["status"] == "refused" and raw["refusal"]["code"] == "division_by_zero"
        assert s.read_artifact(attempt["observation_ref"])["facts"]["refusal_code"] == "division_by_zero"
    finally:
        s.close()


@pytest.mark.parametrize("payload,code", [("{not json", "invalid_input"), ('{"expression": 1.5}', "invalid_input"), ('{"expression": "1+1", "extra": 1}', "invalid_input"),
                                          ('{"expression": "1", "expression": "2"}', "invalid_input")])
def test_malformed_input_is_a_refusal_envelope_and_a_rejected_attempt(env, payload, code):
    _, reference, compare = lane("pantheon.arith")
    jid = submit(env, *package(env, "pantheon.arith", payload, reference, compare=compare))["job_id"]
    ran = env("pantheon", "run", jid)
    assert ran["canonical"]["state"] == "BLOCKED" and ran["steps"][0]["attempts"][0]["state"] == "REJECTED" and ran["markers"]["issued"] == []
    assert f"operator refused: {code}" in ran["steps"][0]["attempts"][0]["discrepancy"]


@pytest.mark.parametrize("mutate,blocker", [
    (lambda f: f["order"]["steps"][0].update(args={"input": "../escape.json"}), "args_unsupported"),
    (lambda f: f["order"]["steps"][0].update(args={"input": "step-1.input.json", "extra": "x"}), "args_unsupported"),
    (lambda f: f["order"]["steps"][0].update(args={"input": "step-2.input.json"}), "args_unsupported"),
    (lambda f: f["order"]["steps"][0].pop("args"), "args_unsupported"),
    (lambda f: f["order"]["steps"][0].update(action="other"), "action_unsupported"),
    (lambda f: f["recipe"]["nodes"][0]["inputs"].update(input="schema:something.else@v1"), "ports_unsupported"),
    (lambda f: f["recipe"]["nodes"][0]["settings"].update(extra=1), "node_unsupported"),
    (lambda f: f["recipe"].update(verifier="NONE"), "verifier_not_declared"),
    (lambda f: f["recipe"].update(verifier="hive:verifier:self@1"), "verifier_unsupported"),
    (lambda f: f["task"]["acceptance"]["checks"][0].update(verdict="accepted"), "verification_unsupported"),
    (lambda f: f["task"]["acceptance"]["checks"][0].update(outcome="accepted"), "verification_unsupported"),
    (lambda f: f["task"]["acceptance"]["checks"][0]["acceptance"].update(reference_ref="artifacts/" + "0" * 64 + ".json"), "verification_unsupported"),
    (lambda f: f["task"]["acceptance"]["checks"][0]["acceptance"].update(tool_id="pantheon.fields"), "verification_unsupported"),
    (lambda f: f["task"]["acceptance"]["checks"][0].update(output="stdout"), "verification_unsupported"),
    (lambda f: f["task"]["acceptance"]["checks"][0].update(step=9), "verification_unsupported"),
    (lambda f: f["task"].update(capability_ids=["hive:cap:C03"]), "capability_mismatch"),
    (lambda f: f["recipe"]["nodes"][0].update(operator="hive:tool:pantheon.fields@1"), "mapping_mismatch"),
    (lambda f: f["recipe"]["edges"].append({"source": "n1", "source_port": "result", "target": "n1", "target_port": "input", "kind": "data"}), None),
    (lambda f: f["recipe"].update(combine="judge"), "combine_unsupported"),
    (lambda f: f["task"].update(risk="R2"), "risk_unsupported"),
])
def test_unsupported_or_smuggled_operator_plans_are_refused_before_anything_is_created(env, mutate, blocker):
    payload, reference, compare = lane("pantheon.arith")
    task, recipe, order = package(env, "pantheon.arith", payload, reference, compare=compare)
    f = {"task": task, "recipe": recipe, "order": order}
    mutate(f)
    code, out, err = env.raw("pantheon", "submit", "--task", env.doc("task", f["task"]), "--recipe", env.doc("recipe", f["recipe"]), "--order", env.doc("order", f["order"]), "--intent-id", "i1")
    assert code == 2 and (blocker is None or blocker in err), err
    s = Store(env.store) if (env.store / "hive.sqlite3").exists() else None
    assert s is None or s.get(W.INDEX, []) == []
    if s:
        s.close()


def test_input_scope_must_hold_the_frozen_payload(env):
    payload, reference, compare = lane("pantheon.arith")
    task, recipe, order = package(env, "pantheon.arith", payload, reference, compare=compare)
    (Path(order["input"]) / "step-1.input.json").rename(Path(order["input"]) / "other.json")
    err = submit(env, task, recipe, order, rc=2)
    assert "input_scope_invalid" in err


# ------------------------------------------------------------------ drift: input, output, source, mapping, acceptance
def test_frozen_input_drift_is_refused_before_any_effect(env):
    payload, reference, compare = lane("pantheon.arith")
    task, recipe, order = package(env, "pantheon.arith", payload, reference, compare=compare)
    jid = submit(env, task, recipe, order)["job_id"]
    (Path(order["input"]) / "step-1.input.json").write_text('{"expression":"2+2"}', encoding="utf-8")
    view = env("pantheon", "inspect", jid)
    assert view["stale"] and any("frozen input step-1.input.json differs" in p for p in view["problems"])
    assert "stale or unsupported binding" in env("pantheon", "run", jid, rc=2)
    assert not (env.store / "output" / "workorders" / jid).exists() and not [k for k in kv_rows(env.store) if k.startswith(PP.PREFIX)]


def test_output_drift_after_the_run_invalidates_obs_and_ver(env):
    payload, reference, compare = lane("pantheon.arith")
    jid = submit(env, *package(env, "pantheon.arith", payload, reference, compare=compare))["job_id"]
    ran = env("pantheon", "run", jid)
    out = env.store / next(o["store_path"] for o in ran["steps"][0]["outputs"] if o["name"] == "envelope.json")
    out.write_bytes(out.read_bytes().replace(b'"5/2"', b'"7/2"'))
    bad = env("pantheon", "inspect", jid)
    assert bad["markers"]["issued"] == [] and bad["acceptance"]["met"] is False and bad["acceptance"]["verified"] is False
    assert any("no longer matches its manifest" in p for p in bad["problems"]) and bad["verification"]["checks"][0]["status"] == "invalid"
    assert bad["verification"]["checks"][0]["outcome"] == "UNKNOWN"


def test_registered_source_drift_blocks_dispatch_and_descriptors_catch_the_operator_module(tmp_path):
    """Real registered subprocess machinery with COPIES of the adapter/operator: an unlisted byte change to the operator source
    (semantic dependency of the wrapper) is refused before any invocation."""
    work = tmp_path / "pkg"
    work.mkdir()
    adapter, operator = work / "pantheon_operator_adapter.py", work / "pantheon_operators.py"
    shutil.copy(PA.__file__, adapter)
    shutil.copy(PO.__file__, operator)
    registry = work / "registry.json"
    registry.write_text(json.dumps(PA.registry_document(adapter, operator)), encoding="utf-8")
    inp = tmp_path / "in"
    inp.mkdir()
    (inp / "step-1.input.json").write_text('{"expression":"1+1"}', encoding="utf-8")
    store = tmp_path / "state"
    job = W.submit(store, {"goal": "legacy registered operator", "input": str(inp), "steps": [{"capability": "pantheon.arith", "args": {"input": "step-1.input.json"}}]}, registry=str(registry))
    operator.write_bytes(operator.read_bytes() + b"\n# one semantic-dependency byte\n")
    done = W.run_job(store, job["job_id"])
    assert done["state"] == "BLOCKED" and "registered tool changed" in done["blocker"] and done["steps"] == []
    assert not (store / "output").exists() or not any((store / "output").rglob("envelope.json"))


def test_registry_drift_and_policy_removal_refuse_bound_dispatch(env, monkeypatch):
    payload, reference, compare = lane("pantheon.arith")
    jid = submit(env, *package(env, "pantheon.arith", payload, reference, compare=compare))["job_id"]
    registry = env.store / "pantheon-operators" / "registry.json"
    registry.write_bytes(registry.read_bytes() + b" ")
    done = W.run_job(env.store, jid)
    assert done["state"] == "BLOCKED" and "registered tool changed" in done["blocker"] and all(not st["attempts"] for st in done["steps"])
    assert not (env.store / "output" / "workorders" / jid).exists()


# ------------------------------------------------------------------ S08 policy
def test_policy_missing_receipt_wrong_policy_and_default_deny(env, monkeypatch):
    payload, reference, compare = lane("pantheon.arith")
    jid = submit(env, *package(env, "pantheon.arith", payload, reference, compare=compare))["job_id"]
    s = Store(env.store)
    try:
        g = PP.gate(s, jid, 1)
        assert g["ready"] is False and g["missing"] == ["policy"] and g["decision"] == "allow" and g["expected_receipt_id"].startswith("hive:policy:")
        with pytest.raises(PP.PolicyDenied):
            PP.require(s, jid, 1)
        # derived, never a caller flag: the evaluation depends on the authenticated binding only
        ev = PP.evaluate(s, jid, 1)
        assert ev["operation"]["permission"] == "Make" and ev["risk"] == "R1" and ev["operation"]["scope"] == f"hive:scope:store-output/{jid}"
        assert ev["body"]["receipt"]["pins"]["output_location"] == f"output/workorders/{jid}/step-1"
        assert PP.evaluate(s, jid, 2)["decision"] == "deny" and PP.evaluate(s, "wo-missing", 1)["reasons"] == ["no_such_job"]
        # fixed default deny: a tool absent from the rules table never gets a receipt
        monkeypatch.setattr(PP, "_rules", lambda: {})
        assert PP.evaluate(s, jid, 1)["reasons"] == ["tool_not_in_default_deny_table"]
        with pytest.raises(PP.PolicyDenied):
            PP.issue(s, jid, 1)
    finally:
        s.close()
    # the shared executor refuses the effect (legacy `work run` entry is the same executor): nothing is created
    monkeypatch.setattr(PP, "_rules", lambda: {})
    done = W.run_job(env.store, jid)
    assert done["state"] == "BLOCKED" and "S08 policy refused" in done["blocker"] and all(not st["attempts"] for st in done["steps"])
    assert not (env.store / "output" / "workorders" / jid).exists()


def test_policy_receipt_is_immutable_authenticated_and_invalidated_by_drift(env, monkeypatch):
    payload, reference, compare = lane("pantheon.arith")
    jid = submit(env, *package(env, "pantheon.arith", payload, reference, compare=compare))["job_id"]
    ran = env("pantheon", "run", jid)
    rid = ran["effects"][0]["gate"]["policy_receipt"]
    s = Store(env.store)
    try:
        body = PP.read_receipt(s, rid)
        r = body["receipt"]
        assert r["kind"] == "policy" and r["issuer"] == "slot:position:S08" and r["decision"] == "allow" and r["permission"] == "Make" and r["risk"] == "R1"
        assert r["pins"]["tool"]["descriptor_sha256"] and r["source_policy_fingerprint"] == PP.source_fingerprint() and r["subject"] == f"hive:op:{jid}/r1/step-1"
        assert PP.authority(s).resolver(rid)["id"] == rid
        # a forged row is not the owner event's after-artifact
        key = PP.PREFIX + rid
        forged = dict(s.get(key))
        forged["receipt"] = dict(forged["receipt"], decision="deny")
        s.set(key, forged)
        assert PP.authority(s).resolver(rid) is None and PP.gate(s, jid, 1)["ready"] is False
        s.set(key, dict(forged, receipt=body["receipt"]))
        assert PP.authority(s).resolver(rid)["id"] == rid
        # policy source / rules drift: the old receipt stops resolving instead of being relabelled
        monkeypatch.setattr(PP, "source_fingerprint", lambda: "0" * 64)
        assert PP.authority(s).resolver(rid) is None and PP.gate(s, jid, 1)["ready"] is False
    finally:
        s.close()


def test_pause_and_stop_issue_no_receipt_and_create_no_effect(env):
    payload, reference, compare = lane("pantheon.arith")
    jid = submit(env, *package(env, "pantheon.arith", payload, reference, compare=compare))["job_id"]
    env("pantheon", "halt", jid, "--intent-id", "h1", "--stop")
    held = env("pantheon", "run", jid)
    assert held["run"]["attempted"] is False and held["canonical"]["cursor"] == 0
    assert not (env.store / "output" / "workorders" / jid).exists() and not [k for k in kv_rows(env.store) if k.startswith(PP.PREFIX)]
    env("pantheon", "resume", jid, "--pause-intent", "h1", "--clear-stop")
    assert env("pantheon", "run", jid)["canonical"]["state"] == "VERIFIED"


def test_checkpoint_resume_preserves_completed_work_and_never_duplicates_usage(env, tmp_path):
    inp = tmp_path / "example-input"
    shutil.copytree(EXAMPLE / "input", inp)
    order = json.loads((EXAMPLE / "order.json").read_text(encoding="utf-8"))
    order["input"] = str(inp)
    jid = submit(env, json.loads((EXAMPLE / "task.json").read_text(encoding="utf-8")), json.loads((EXAMPLE / "recipe.json").read_text(encoding="utf-8")), order)["job_id"]
    first = env("pantheon", "run", jid, "--max-steps", "1")
    assert first["canonical"]["state"] == "PAUSED" and first["canonical"]["cursor"] == 1
    assert [c["status"] for c in first["verification"]["checks"]] == ["valid", "pending", "pending"] and first["markers"]["issued"].count("VER") == 1
    out = env.store / next(o["store_path"] for o in first["steps"][0]["outputs"] if o["name"] == "envelope.json")
    stamp, lines = out.stat().st_mtime_ns, ledger_lines(env.store)
    assert lines == 1 and len([k for k in kv_rows(env.store) if k.startswith(PP.PREFIX)]) == 1 and first["result"] is None if "result" in first else True
    done = env("pantheon", "run", jid)
    assert done["canonical"]["state"] == "VERIFIED" and out.stat().st_mtime_ns == stamp and ledger_lines(env.store) == 3
    assert [c["outcome"] for c in done["verification"]["checks"]] == ["accepted"] * 3 and done["result"]["recorded"]
    # a stale legacy re-entry and a double replay add neither usage rows, receipts nor effects
    W.run_job(env.store, jid)
    env("pantheon", "run", jid)
    assert ledger_lines(env.store) == 3 and len([k for k in kv_rows(env.store) if k.startswith(PP.PREFIX)]) == 3


def test_legacy_work_run_entry_enforces_the_binding_and_policy(env):
    payload, reference, compare = lane("pantheon.arith")
    jid = submit(env, *package(env, "pantheon.arith", payload, reference, compare=compare))["job_id"]
    env("work", "amend", jid, "--note", "requirements changed", "--by", "tester")
    done = W.run_job(env.store, jid)            # the legacy executor entry, not the bridge
    assert done["cursor"] == 0 and done["steps"] == [] and not (env.store / "output" / "workorders" / jid).exists()
    assert not [k for k in kv_rows(env.store) if k.startswith(PP.PREFIX)]


def test_policy_limits_are_explicit_and_supported_matrix_does_not_advertise_qualification(env):
    limits = PP.limits()
    assert limits["default"] == "deny" and set(limits["unsupported"]) >= {"R2", "R3", "Spend", "Reach/network/downloads"}
    assert limits["allowed"]["network"] is False and limits["allowed"]["spend"] == 0 and "hive:tool:pantheon.arith@1" in limits["allowed"]["tools"]
    matrix = env("pantheon", "supported")
    tools = matrix["executable"]["tools"]
    assert set(CAPS) <= set(tools) and all(tools[t]["pantheon_capabilities"] == [CAPS[t]["capability"]] for t in CAPS)
    assert matrix["executable"]["markers"] == ["OBS"] and matrix["executable"]["markers_via_s05"] == ["VER", "REF"]
    assert "label only" in matrix["executable"]["template_scope"]["hive:rcp:RCP02"] and "no retrieval" in matrix["executable"]["template_scope"]["hive:rcp:RCP02"]
    assert "qualified" not in json.dumps(matrix).lower().replace("unqualified", "").replace("no qualification", "").replace("qualification follows", "")


# ------------------------------------------------------------------ the adapter as an ordinary registered subprocess
def adapter(verb, tool, packet, operator=None):
    p = subprocess.run([sys.executable, "-I", PA.__file__, verb, tool, str(operator or PA.operator_source())], input=json.dumps(packet).encode(), capture_output=True, timeout=60)
    return p.returncode, p.stdout.decode(), p.stderr.decode()


def packet_for(tmp, payload, name="step-1.input.json", **over):
    inp, out = tmp / "ain", tmp / "aout"
    inp.mkdir(exist_ok=True), out.mkdir(exist_ok=True)
    (inp / name).write_text(payload, encoding="utf-8")
    base = {"input": str(inp), "artifact": str(out / "envelope.json"), "args": {"input": name}, "action": "run"}
    return {**base, **over}


@pytest.mark.parametrize("over", [{"args": {"input": "../x.json"}}, {"args": {"input": "step-1.input.json", "env": "X"}}, {"args": {}}, {"action": "page"},
                                  {"artifact": "other.json"}, {"args": {"input": "/abs/step-1.input.json"}}])
def test_adapter_accepts_no_arbitrary_argument_path_or_action(tmp_path, over):
    code, out, err = adapter("run", "pantheon.arith", packet_for(tmp_path, '{"expression":"1+1"}', **over))
    assert code == 3 and out == "" and "adapter refused" in err and not (tmp_path / "aout" / "envelope.json").exists()


def test_adapter_refusal_is_exit_zero_but_the_observer_rejects_it(tmp_path):
    pkt = packet_for(tmp_path, '{"expression":"1/0"}')
    code, out, _ = adapter("run", "pantheon.arith", pkt)
    assert code == 0 and json.loads(out)["status"] == "refused"
    code, out, _ = adapter("verify", "pantheon.arith", pkt)
    obs = json.loads(out)
    assert code == 0 and obs["ok"] is False and "operator refused: division_by_zero" in obs["discrepancy"] and obs["facts"]["refusal_code"] == "division_by_zero"
    assert adapter("run", "pantheon.arith", pkt)[0] == 3           # attempts never overwrite an envelope


def test_adapter_observer_detects_tampering_and_wrong_tool_identity(tmp_path):
    pkt = packet_for(tmp_path, '{"expression":"10/4"}')
    assert adapter("run", "pantheon.arith", pkt)[0] == 0
    ok = json.loads(adapter("verify", "pantheon.arith", pkt)[1])
    assert ok["ok"] is True and ok["facts"]["status"] == "ok" and ok["facts"]["input_file_sha256"] == hashlib.sha256(b'{"expression":"10/4"}').hexdigest()
    art = Path(pkt["artifact"])
    good = art.read_bytes()
    # consistent-looking edit of the result (hashes untouched) and an edit that recomputes nothing
    for tampered in (good.replace(b'"5/2"', b'"9/2"'), good.replace(b'"tool_id":"pantheon.arith"', b'"tool_id":"pantheon.fields"', 1), b"{}", b"not json"):
        art.write_bytes(tampered)
        assert json.loads(adapter("verify", "pantheon.arith", pkt)[1])["ok"] is False
    art.write_bytes(good)
    assert json.loads(adapter("verify", "pantheon.arith", pkt)[1])["ok"] is True
    # the frozen payload changed after the run
    Path(pkt["input"], "step-1.input.json").write_text('{"expression":"1+1"}', encoding="utf-8")
    assert json.loads(adapter("verify", "pantheon.arith", pkt)[1])["ok"] is False
    # the pinned operator source must be the plain operator module
    other = tmp_path / "pantheon_operators.py"
    other.write_text("MODULE_SHA256='x'\n", encoding="utf-8")
    assert adapter("verify", "pantheon.arith", pkt, operator=other)[0] == 3


def test_adapter_payload_must_be_a_plain_file_under_the_declared_input(tmp_path):
    pkt = packet_for(tmp_path, '{"expression":"1+1"}')
    inp = Path(pkt["input"])
    (inp / "step-1.input.json").unlink()
    (inp / "step-1.input.json").mkdir()
    assert adapter("run", "pantheon.arith", pkt)[0] == 3
    (inp / "step-1.input.json").rmdir()
    (inp / "step-1.input.json").write_bytes(b"{" + b" " * (2 * 64 * 1024))
    assert adapter("run", "pantheon.arith", pkt)[0] == 3


def test_verifier_registry_and_source_hash_are_current():
    reg = V.list_verifiers()
    assert {v["id"] for v in reg["verifiers"]} == set(V.SUPPORTED) and VID in V.SUPPORTED
    assert V.describe_verifier(VID)["implementation_sha256"] == hashlib.sha256(Path(V.__file__).read_bytes()).hexdigest()
    assert V.describe_verifier(VID)["cost"] == {"model_calls": 0, "spend": 0, "wall_seconds": None}
    assert reg["unsupported"]["model_verifiers"] == "UNCALIBRATED"


def test_envelope_checker_is_independent_and_exact():
    ref = {"status": "ok", "result": {"canonical": "5/2"}}
    good = PO.run_operator("pantheon.arith", {"expression": "10/4"})
    acc = {"kind": "operator-envelope-reference", "tool_id": "pantheon.arith", "reference_ref": "artifacts/" + "a" * 64 + ".json", "reference_kind": "synthetic_fixture", "compare": "subset"}
    inputs = [{"ref": acc["reference_ref"], "value": ref}]
    assert V._check(VID, good, inputs, acc)["outcome"] == "accepted"
    assert V._check(VID, good, inputs, dict(acc, compare="exact"))["outcome"] == "refuted"                       # exact needs the whole projection
    assert V._check(VID, good, [dict(inputs[0], value={"status": "ok", "result": {"canonical": "3"}})], acc)["outcome"] == "refuted"
    broken = json.loads(json.dumps(good))
    broken["result"]["canonical"] = "7/2"                                                                          # hash no longer matches the body
    assert V._check(VID, broken, inputs, acc)["details"]["envelope_consistent"] is False
    refused = PO.run_operator("pantheon.arith", {"expression": "1/0"})
    assert V._check(VID, refused, [dict(inputs[0], value={"status": "refused", "refusal_code": "division_by_zero"})], dict(acc, compare="exact"))["outcome"] == "accepted"
    assert V._check(VID, {}, inputs, acc)["outcome"] == "refuted" and V._check(VID, good, inputs, dict(acc, tool_id="pantheon.fields"))["outcome"] == "refuted"
    for bad in (dict(acc, compare="fuzzy"), dict(acc, tool_id="pantheon.other"), {**acc, "verdict": "accepted"}):
        with pytest.raises(V.VerificationError):
            V._check(VID, good, inputs, bad)
    assert "pantheon_operators" not in Path(V.__file__).read_text(encoding="utf-8").replace("hive-pantheon-operator-result-v1", "")
