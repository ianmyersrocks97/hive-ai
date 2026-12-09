"""Shared checkpoint and dispatch boundaries for adapters, with tiny physical fixture bytes and no model load."""
import copy
import hashlib
import json
import urllib.request
import uuid

import pytest

from hive import adapter_runtime as AR, model_registry as MR, m2_model as M, m2_workflow as W
from hive import resource_leases as RL, run_state as RS, selection_pipeline as SP
from hive.checkpoint_manager import Checkpoints, SELECTION_KIND
from hive.storage import Store

REQ = {"id": "adapter-binding-fixture", "revision": "1"}
RUNTIME = "a" * 64


@pytest.fixture
def world(tmp_path):
    snap = tmp_path / "base"; snap.mkdir()
    for name, value in {"model.safetensors": "weights", "tokenizer.json": "{}",
                        "tokenizer_config.json": '{"chat_template":"{{ messages }}"}',
                        "generation_config.json": '{"eos_token_id":1}', "config.json": "{}"}.items():
        (snap / name).write_text(value)
    base = MR.base_identity(snap, "fixture-base")
    s = Store(tmp_path / "store"); cp = Checkpoints(s); cp.mark_fixture("unit-only")
    def record(name):
        adapter = path = None
        if name != "base":
            path = tmp_path / name; path.mkdir()
            (path / "adapter_model.safetensors").write_text(name)
            (path / "adapter_config.json").write_text("{}")
            adapter = MR.adapter_record(base, MR.file_entries(path, [p.name for p in path.iterdir()]),
                                        ["q_proj"], 8, 16, {}, {}, "plumbing_fixture", RUNTIME)
        return {"kind": "model_adapter", "id": adapter["id"] if adapter else base["id"],
                "base": base, "adapter": adapter, "binding": AR.make_binding(base, adapter, RUNTIME),
                "base_path": str(snap), "adapter_path": str(path) if path else None}
    records = {name: record(name) for name in ("base", "a", "b")}
    def checkpoint(name, predecessor=None, **over):
        pol = {"kind": SELECTION_KIND, "candidate_kind": "model_adapter", "controlled_fixture": True,
               "requirement_sha256": SP._req_sha(REQ), "requirement": REQ, "active": name, "predecessor": predecessor,
               "binding": records[name]["binding"], "adapter_record_ref": s.put_artifact(records[name]), **over}
        return cp.save(pol, {"fixture": True}, approved=True)
    slot = {"store": str(s.root), "base_ref": s.put_artifact(base), "runtime_sha256": RUNTIME, "requirement": REQ}
    yield s, cp, records, checkpoint, slot
    s.close()


def client(tmp_path, world, evaluation=None, scope="plumbing_fixture"):
    s, cp, records, checkpoint, slot = world
    pol = W.load_policy()
    pol["model"] = {"id": "fixture-base", "endpoint": "http://127.0.0.1:1/v1", "context": 4096,
                    "sha256": records["base"]["base"]["base_sha256"], "adapter_slot": slot, "adapter_scope": scope}
    return M.Model(tmp_path / ("client-" + uuid.uuid4().hex[:8]), stub=True, pol=pol, evaluation_candidate=evaluation)


def test_shared_checkpoint_controls_the_next_request_and_restores_the_real_predecessor(tmp_path, world):
    s, cp, records, checkpoint, _ = world
    m = client(tmp_path, world)
    assert m._adapter_binding() == records["base"]["binding"]
    base = checkpoint("base"); cp.promote_fixture(base)
    a = checkpoint("a", "base"); cp.promote_fixture(a)
    b = checkpoint("b", "a"); cp.promote_fixture(b)
    assert m._adapter_binding() == records["b"]["binding"]
    cp.rollback_compatible(a, b)
    assert m._adapter_binding() == records["a"]["binding"]
    with pytest.raises(ValueError, match="stale"):
        cp.rollback_compatible(base, b)
    assert s.get("current_checkpoint") == a
    cp.rollback_compatible(base, a)
    assert m._adapter_binding() == records["base"]["binding"]
    assert all(s.get("checkpoint:" + ref) for ref in (base, a, b))


def test_adapter_files_are_rehashed_on_activation_and_revert(tmp_path, world):
    s, cp, records, checkpoint, _ = world
    base = checkpoint("base"); cp.promote_fixture(base)
    a = checkpoint("a", "base"); cp.promote_fixture(a)
    b = checkpoint("b", "a")
    from pathlib import Path
    p = Path(records["b"]["adapter_path"]) / "adapter_model.safetensors"
    p.write_text("changed")
    with pytest.raises(ValueError, match="hashes"):
        cp.promote_fixture(b)
    assert s.get("current_checkpoint") == a
    (Path(records["base"]["base_path"]) / "generation_config.json").write_text('{"eos_token_id":2}')
    with pytest.raises(ValueError, match="physical base"):
        cp.rollback(base)  # generic rollback also enforces adapter compatibility and physical pins
    assert s.get("current_checkpoint") == a


def test_stale_activation_cannot_overwrite_an_intervening_checkpoint(world):
    s, cp, records, checkpoint, _ = world
    base = checkpoint("base"); cp.promote_fixture(base)
    a = checkpoint("a", "base"); stale = checkpoint("b", "base")
    cp.promote_fixture(a)
    with pytest.raises(ValueError, match="stale activation"):
        cp.promote_fixture(stale)
    assert s.get("current_checkpoint") == a


def test_slot_rejects_incompatible_runtime_foreign_checkpoint_and_fixture_scope(tmp_path, world):
    s, cp, records, checkpoint, _ = world
    m = client(tmp_path, world)
    base = checkpoint("base"); cp.promote_fixture(base)
    m.pol["model"]["adapter_slot"]["runtime_sha256"] = "b" * 64
    with pytest.raises(M.Refused, match="incompatible"):
        m._adapter_binding()
    m.pol["model"]["adapter_slot"]["runtime_sha256"] = RUNTIME
    m.pol["model"]["adapter_scope"] = "specialist"
    with pytest.raises(M.Refused, match="scope"):
        m._adapter_binding()
    s.set("current_checkpoint", cp.save({"weights": "foreign"}, {}, approved=True))
    with pytest.raises(M.Refused, match="not a typed"):
        m._adapter_binding()


def test_live_static_binding_and_disabled_gate_are_refused_before_send(tmp_path, world, monkeypatch):
    m = client(tmp_path, world); binding = m._adapter_binding(); m.stub = False
    m.pol["model"].pop("adapter_slot"); m.pol["model"]["adapter_binding"] = binding
    with pytest.raises(M.Refused, match="checkpoint slot"):
        m._adapter_binding()
    monkeypatch.setattr(M, "_gate_state", lambda: "disabled")
    req = urllib.request.Request(m.endpoint + "/chat/completions", data=b"{}")
    with pytest.raises(M.Refused, match="canonical resource gate"):
        m._fetch(req, 1)


def test_shared_pipeline_checks_physical_adapter_candidate_pins(tmp_path, world):
    s, cp, records, checkpoint, _ = world
    candidates = []
    for name in ("base", "a"):
        candidates.append(SP.register_candidate(s, kind="model_adapter", requirement=REQ,
            candidate_ref=s.put_artifact(records[name]), output_refs=[], method_lineage=[name], source_refs=["base-source"],
            applicability={"preconditions": ["fixture"]}, predictions=[{"claim": "marker fixture only"}], author="author-" + name))
    spec = {"candidate_kind": "model_adapter", "candidates": candidates, "evaluator": {}}
    assert SP._pin_problems(s, spec) == []
    from pathlib import Path
    (Path(records["a"]["adapter_path"]) / "adapter_model.safetensors").write_text("tampered")
    assert "no longer verifies" in SP._pin_problems(s, spec)[0]


# ---------------------------------------------------------------- frozen-candidate EVALUATION through the gated request path (no selection, no promotion)
EVAL = "indep-eval"
CASES = [{"case_id": "e1", "group": "g1", "split": "evaluation", "refs": ["in:e1"]},
         {"case_id": "e2", "group": "g2", "split": "evaluation", "refs": ["in:e2"]},
         {"case_id": "r1", "group": "g3", "split": "retention", "refs": ["in:r1"]}]


def candidate(s, record, name, kind="model_adapter", req=REQ):
    return SP.register_candidate(s, kind=kind, requirement=req, candidate_ref=s.put_artifact(record), output_refs=[],
                                 method_lineage=[name], source_refs=["base-source"], applicability={"preconditions": ["fixture"]},
                                 predictions=[{"claim": "marker fixture only"}], author="author-" + name)


def freeze_cmp(s, tmp_path, cands, incumbent=None, evidence_class="controlled_fixture", tag="c1"):
    evf = tmp_path / f"evaluator-{tag}.py"; evf.write_text("def check(x): return x\n")
    ev = {"identity": EVAL, "version": "1", "sha256": hashlib.sha256(evf.read_bytes()).hexdigest(), "path": str(evf)}
    cid = SP.freeze(s, requirement=REQ, candidates=list(cands), incumbent=incumbent, evaluator=ev, cases=CASES, operating_conditions={"tag": tag},
                    retention={"holder": EVAL, "case_ids": ["r1"]}, output_type="code", author="coordinator", evidence_class=evidence_class)
    return cid, evf


def build(tmp_path, tag, adapter_scope="plumbing_fixture", fixture=True, names=("a", "b"), weights="weights"):
    """A separate adapter world (own base, store, slot) for the scope / marker / base cases the shared `world` fixture cannot express."""
    snap = tmp_path / (tag + "-base"); snap.mkdir()
    for name, value in {"model.safetensors": weights, "tokenizer.json": "{}", "tokenizer_config.json": '{"chat_template":"{{ messages }}"}',
                        "generation_config.json": '{"eos_token_id":1}', "config.json": "{}"}.items():
        (snap / name).write_text(value)
    base = MR.base_identity(snap, "fixture-base")
    s = Store(tmp_path / (tag + "-store"))
    if fixture: Checkpoints(s).mark_fixture("unit-only")
    records, cands = {}, {}
    for name in names:
        path = tmp_path / f"{tag}-{name}"; path.mkdir()
        (path / "adapter_model.safetensors").write_text(tag + name); (path / "adapter_config.json").write_text("{}")
        adapter = MR.adapter_record(base, MR.file_entries(path, [p.name for p in path.iterdir()]), ["q_proj"], 8, 16, {}, {}, adapter_scope, RUNTIME)
        records[name] = {"kind": "model_adapter", "id": adapter["id"], "base": base, "adapter": adapter, "binding": AR.make_binding(base, adapter, RUNTIME),
                         "base_path": str(snap), "adapter_path": str(path)}
        cands[name] = candidate(s, records[name], name)
    slot = {"store": str(s.root), "base_ref": s.put_artifact(base), "runtime_sha256": RUNTIME, "requirement": REQ}
    return s, slot, base, records, cands


def evaluator(tmp_path, built, cid, cand, scope="plumbing_fixture", slot=None, base=None, **over):
    s, own_slot, own_base = built[0], built[1], built[2]
    pol = W.load_policy()
    pol["model"] = {"id": "fixture-base", "endpoint": "http://127.0.0.1:1/v1", "context": 4096, "sha256": (base or own_base)["base_sha256"],
                    "adapter_slot": slot or own_slot, "adapter_scope": scope, **over}
    return M.Model(tmp_path / ("ev-" + uuid.uuid4().hex[:8]), stub=True, pol=pol, evaluation_candidate={"comparison": cid, "candidate": cand})


def snapshot(s):
    return ([tuple(r) for r in s.db.execute("SELECT key, value FROM kv ORDER BY key")], [tuple(r) for r in s.db.execute("SELECT * FROM run_events ORDER BY run_id, seq")],
            sorted(p.name for p in s.artifacts.iterdir()))


def test_unselected_frozen_candidate_resolves_for_evaluation_and_the_active_checkpoint_never_moves(tmp_path, world):
    s, cp, records, checkpoint, _ = world
    base_c, a_c, b_c = (candidate(s, records[n], n) for n in ("base", "a", "b"))
    cid, _evf = freeze_cmp(s, tmp_path, [base_c, a_c], incumbent=base_c)
    base_ck = checkpoint("base"); cp.promote_fixture(base_ck)
    before = snapshot(s)
    ev = client(tmp_path, world, {"comparison": cid, "candidate": a_c})
    assert ev._adapter_binding() == records["a"]["binding"] and records["a"]["binding"]["adapter_id"] is not None  # a is frozen and NOT selected
    body = ev.body([{"role": "user", "content": "x"}], 1)
    assert body["hive_binding"] == records["a"]["binding"]
    assert body["hive_evaluation"] == {"comparison": cid, "candidate": a_c, "frozen_ref": f"artifacts/{cid}.json", "evidence_class": "controlled_fixture"}
    assert client(tmp_path, world, {"comparison": cid, "candidate": base_c})._adapter_binding() == records["base"]["binding"]  # the frozen incumbent evaluates as the baseline
    assert snapshot(s) == before and s.get("current_checkpoint") == base_ck  # nothing written: no checkpoint, comparison, run state or artifact
    plain = client(tmp_path, world)  # unchanged ordinary serving: the active checkpoint, no evaluation metadata
    assert plain._adapter_binding() == records["base"]["binding"] and "hive_evaluation" not in plain.body([{"role": "user", "content": "x"}], 1)
    a_ck = checkpoint("a", "base"); cp.promote_fixture(a_ck)  # promoting elsewhere does not change what an evaluation resolves
    assert plain._adapter_binding() == records["a"]["binding"]
    assert client(tmp_path, world, {"comparison": cid, "candidate": base_c})._adapter_binding() == records["base"]["binding"]
    assert RS.RunStates(s).resume(cid)["state"] == "ADMITTED"
    RS.RunStates(s).transition(cid, "RUNNING", "go")
    assert ev._adapter_binding() == records["a"]["binding"]  # RUNNING is evaluable too


def test_evaluation_refuses_wrong_scope_kind_membership_requirement_base_and_runtime(tmp_path, world):
    s, cp, records, checkpoint, slot = world
    a_c, b_c = candidate(s, records["a"], "a"), candidate(s, records["b"], "b")
    cid, _ = freeze_cmp(s, tmp_path, [a_c, b_c])
    ok = {"comparison": cid, "candidate": a_c}
    for scope, why in (("specialist", "does not approve"), ("candidate_evaluation", "fixture comparison"), (None, "does not approve")):
        with pytest.raises(M.Refused, match=why): client(tmp_path, world, ok, scope=scope)
    other = candidate(s, records["base"], "unfrozen")
    for cand, why in ((other, "not a member"), ("f" * 64, "not a member")):
        with pytest.raises(M.Refused, match=why): client(tmp_path, world, {"comparison": cid, "candidate": cand})
    with pytest.raises(M.Refused, match="unknown comparison"): client(tmp_path, world, {"comparison": "e" * 64, "candidate": a_c})
    kind_c = [candidate(s, {"method": n}, n, kind="procedure") for n in ("p1", "p2")]
    kind_cid, _ = freeze_cmp(s, tmp_path, kind_c, tag="kind")
    with pytest.raises(M.Refused, match="not a model_adapter comparison"): client(tmp_path, world, {"comparison": kind_cid, "candidate": kind_c[0]})
    m = client(tmp_path, world, ok)
    m.pol["model"]["adapter_slot"] = dict(slot, requirement={"id": "other", "revision": "1"})
    with pytest.raises(M.Refused, match="requirement"): m._adapter_binding()
    m.pol["model"]["adapter_slot"] = dict(slot, runtime_sha256="b" * 64)
    with pytest.raises(M.Refused, match="incompatible"): m._adapter_binding()
    m.pol["model"]["adapter_slot"] = slot
    m.pol["model"].pop("adapter_slot"); m.pol["model"]["adapter_binding"] = records["a"]["binding"]  # a raw binding is never an evaluation authority
    with pytest.raises(M.Refused, match="approved adapter_slot"): m._adapter_binding()
    for bad in ({"comparison": cid}, {"comparison": cid, "candidate": a_c, "x": 1}, {"comparison": "A" * 64, "candidate": a_c}, "nope"):
        with pytest.raises(M.Refused, match="exactly"): client(tmp_path, world, bad)


def test_evaluation_refuses_a_base_that_differs_from_the_approved_slot(tmp_path):
    built = build(tmp_path, "one")
    other = build(tmp_path, "two", weights="other weights")  # a different physical base with its own approved slot
    cid, _ = freeze_cmp(built[0], tmp_path, built[4].values())
    with pytest.raises(M.Refused, match="incompatible"):
        evaluator(tmp_path, built, cid, built[4]["a"], slot=dict(built[1], base_ref=built[0].put_artifact(other[2])), base=other[2])
    assert evaluator(tmp_path, built, cid, built[4]["a"])._adapter_binding() == built[3]["a"]["binding"]
    built[0].close(); other[0].close()


def test_evaluation_refuses_decided_and_terminal_comparisons(tmp_path, world):
    s, cp, records, checkpoint, _ = world
    a_c, b_c = candidate(s, records["a"], "a"), candidate(s, records["b"], "b")
    decided, _ = freeze_cmp(s, tmp_path, [a_c, b_c], tag="decided")
    failed, _ = freeze_cmp(s, tmp_path, [a_c, b_c], tag="failed")
    m_decided, m_failed = (client(tmp_path, world, {"comparison": c, "candidate": a_c}) for c in (decided, failed))
    rs = RS.RunStates(s)
    for n, state in enumerate(("RUNNING", "CHECKPOINTED", "VERIFYING", "ACCEPTED")): rs.transition(decided, state, f"t{n}", {})
    rs.transition(failed, "FAILED", "stop", {})
    for m, state in ((m_decided, "ACCEPTED"), (m_failed, "FAILED")):
        with pytest.raises(M.Refused, match=state): m._adapter_binding()
        with pytest.raises(M.Refused, match=state): m.body([{"role": "user", "content": "x"}], 1)


def test_evaluation_requires_intact_frozen_pins_at_construction_and_on_every_request(tmp_path, world):
    s, cp, records, checkpoint, _ = world
    a_c, b_c = candidate(s, records["a"], "a"), candidate(s, records["b"], "b")
    cid, evf = freeze_cmp(s, tmp_path, [a_c, b_c])
    m = client(tmp_path, world, {"comparison": cid, "candidate": a_c})
    assert m._adapter_binding() == records["a"]["binding"]
    evf.write_text("def check(x): return 1\n")  # frozen evaluator pin tampered after freeze
    with pytest.raises(M.Refused, match="evaluator code tampered"): m._adapter_binding()
    evf.write_text("def check(x): return x\n")
    assert m._adapter_binding() == records["a"]["binding"]
    from pathlib import Path
    (Path(records["b"]["adapter_path"]) / "adapter_model.safetensors").write_text("tampered")  # a physical candidate pin (even the other candidate's)
    with pytest.raises(M.Refused, match="no longer verifies"): client(tmp_path, world, {"comparison": cid, "candidate": a_c})
    frozen_file = s.root / f"artifacts/{cid}.json"
    frozen_file.write_text(frozen_file.read_text() + " ")  # the frozen comparison artifact itself is no longer its digest
    with pytest.raises(M.Refused, match="not an intact immutable artifact"): m._adapter_binding()


def test_fixture_comparison_needs_a_really_labelled_isolated_store_and_natural_needs_its_own_scope(tmp_path, monkeypatch):
    unlabelled = build(tmp_path, "plain", fixture=False)
    cid, _ = freeze_cmp(unlabelled[0], tmp_path, unlabelled[4].values())
    with pytest.raises(M.Refused, match="labelled isolated fixture"): evaluator(tmp_path, unlabelled, cid, unlabelled[4]["a"])
    with pytest.raises(M.Refused, match="labelled isolated fixture"): evaluator(tmp_path, unlabelled, cid, unlabelled[4]["a"], scope="candidate_evaluation")
    labelled = build(tmp_path, "marked")
    cid2, _ = freeze_cmp(labelled[0], tmp_path, labelled[4].values(), tag="m")
    assert evaluator(tmp_path, labelled, cid2, labelled[4]["a"])._adapter_binding() == labelled[3]["a"]["binding"]
    from hive import checkpoint_manager as CM
    monkeypatch.setattr(CM, "CANONICAL_STORES", (str(labelled[0].root.resolve()).replace("\\", "/").casefold().rstrip("/"),))  # the same marker in the canonical store is no loophole
    with pytest.raises(M.Refused, match="labelled isolated fixture"): evaluator(tmp_path, labelled, cid2, labelled[4]["a"])
    natural = build(tmp_path, "nat", adapter_scope="specialist", fixture=False)
    ncid, _ = freeze_cmp(natural[0], tmp_path, natural[4].values(), evidence_class="natural", tag="n")
    assert evaluator(tmp_path, natural, ncid, natural[4]["a"], scope="candidate_evaluation")._adapter_binding() == natural[3]["a"]["binding"]
    for scope, why in (("plumbing_fixture", "candidate_evaluation"), ("specialist", "does not approve")):
        with pytest.raises(M.Refused, match=why): evaluator(tmp_path, natural, ncid, natural[4]["a"], scope=scope)
    plumbing = build(tmp_path, "natfix", adapter_scope="plumbing_fixture", fixture=False)  # a plumbing adapter is not natural evidence
    pcid, _ = freeze_cmp(plumbing[0], tmp_path, plumbing[4].values(), evidence_class="natural", tag="p")
    with pytest.raises(M.Refused, match="'specialist'"): evaluator(tmp_path, plumbing, pcid, plumbing[4]["a"], scope="candidate_evaluation")
    marked_nat = build(tmp_path, "natmarked", adapter_scope="specialist")  # natural evidence is never served out of a fixture-labelled store
    mcid, _ = freeze_cmp(marked_nat[0], tmp_path, marked_nat[4].values(), evidence_class="natural", tag="q")
    with pytest.raises(M.Refused, match="never from a fixture-labelled store"): evaluator(tmp_path, marked_nat, mcid, marked_nat[4]["a"], scope="candidate_evaluation")
    for b in (unlabelled, labelled, natural, plumbing, marked_nat): b[0].close()


def test_evaluation_request_and_ledger_name_the_frozen_candidate_and_keep_the_exact_echo(tmp_path, world, monkeypatch):
    s, cp, records, checkpoint, _ = world
    a_c, b_c = candidate(s, records["a"], "a"), candidate(s, records["b"], "b")
    cid, _ = freeze_cmp(s, tmp_path, [a_c, b_c])
    ev = client(tmp_path, world, {"comparison": cid, "candidate": a_c}); ev.pol["model"]["context"] = 8192  # above the policy's max_tokens
    seen = []
    def reply(req, timeout, echo=None):
        body = json.loads(req.data); seen.append(body)
        return json.dumps({"id": "r1", "model": "fixture-base", "choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": 3, "completion_tokens": 1},
                           "hive_binding": echo or body["hive_binding"]}).encode()
    monkeypatch.setattr(M, "_local_response", reply)
    res = ev.call("eval", [{"role": "user", "content": "x"}], 1)
    want = {"comparison": cid, "candidate": a_c, "frozen_ref": f"artifacts/{cid}.json", "evidence_class": "controlled_fixture"}
    assert res["hive_evaluation"] == want and res["adapter_binding_verified"] is True and seen[0]["hive_evaluation"] == want
    row = ev.ledger()[0]
    assert row["hive_evaluation"] == want and json.loads(row["request_body"])["hive_evaluation"] == want and json.loads(row["request_body"])["hive_binding"] == records["a"]["binding"]
    monkeypatch.setattr(M, "_local_response", lambda req, timeout: reply(req, timeout, echo=records["b"]["binding"]))  # the server executed another adapter
    with pytest.raises(M.Invalidated, match="echo differs"): ev.call("eval", [{"role": "user", "content": "x"}], 2)
    plain = client(tmp_path, world); plain.pol["model"]["context"] = 8192
    monkeypatch.setattr(M, "_local_response", reply)
    assert "hive_evaluation" not in plain.call("ord", [{"role": "user", "content": "x"}], 1) and "hive_evaluation" not in plain.ledger()[0]


def test_live_evaluation_needs_the_active_gate_and_its_owned_cpu_service_before_any_send(tmp_path, world, monkeypatch):
    s, cp, records, checkpoint, _ = world
    a_c, b_c = candidate(s, records["a"], "a"), candidate(s, records["b"], "b")
    cid, _ = freeze_cmp(s, tmp_path, [a_c, b_c])
    m = client(tmp_path, world, {"comparison": cid, "candidate": a_c}); m.stub = False
    monkeypatch.setattr(M, "_local_response", lambda *a, **k: pytest.fail("a refused request must not be sent"))
    body = m.body([{"role": "user", "content": "x"}], 1); body["max_tokens"] = 256  # inside the role caps so only the adapter-service rule can refuse
    req = urllib.request.Request(m.endpoint + "/chat/completions", data=json.dumps(body).encode())
    for gate, why in (("disabled", "canonical resource gate"), ("fixture", "canonical resource gate")):
        monkeypatch.setattr(M, "_gate_state", lambda gate=gate: gate)
        with pytest.raises(M.Refused, match=why): m._fetch(req, 1)
    monkeypatch.setattr(M, "_gate_state", lambda: "active")
    with pytest.raises(M.Refused, match="owned resident service lease"): m._fetch(req, 1)  # no occupancy_parent: the canonical lease path still refuses first
