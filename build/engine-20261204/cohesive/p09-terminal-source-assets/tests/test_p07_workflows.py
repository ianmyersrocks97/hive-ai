"""P07 workflow integration: graph on one work order + single integrator, stale-result refusal, supervisor-owned hooks,
typed recipes with resumable stages, live tool descriptors at the effect boundary, application target freshness.
Fixture stores and fake local tools only: no model, no T3, no device, no canonical Store."""
import json
import os
from pathlib import Path
import sys

import pytest

from hive import harness_bridge as HB
from hive import source_workflow as SW
from hive import tool_descriptors as TD
from hive import work_orders as W
from hive import workflow_graph as WG
from hive.storage import Store, _start_token

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_harness_bridge import World, host_receipts  # noqa: E402  (real bridge fixture; T3 route needs no process)


@pytest.fixture(autouse=True)
def _disk(monkeypatch):
    from hive import disk_admission as disk
    monkeypatch.setattr(disk, "free_bytes", lambda path: 8 << 30)


def _register_supervisor(s, owner="sup-test"):
    s.set("supervisor/instance", {"owner": owner, "pid": os.getpid(), "token": _start_token(os.getpid()), "heartbeat_at": 0})
    return owner


def _site(root, text="one"):
    root.mkdir(parents=True, exist_ok=True)   # same content -> same content-derived child job
    (root / "index.html").write_text('<link rel="stylesheet" href="style.css">' + text)
    (root / "style.css").write_text("body{}")
    return root


TOOL = r'''import json,sys,time
from pathlib import Path
p=json.load(sys.stdin)
out=Path(p['artifact'])
mode=sys.argv[1]
if mode=='part':
    out.write_text('PART:'+p['args']['name'])
elif mode=='combine':
    parts=[]
    for x in p['graph']['inputs']:
        f=sorted(Path(x['path']).glob('*.txt'))[0]
        parts.append(f.read_text())
    out.write_text('\n'.join(parts))
    tamper=p['args'].get('tamper')
    if tamper:
        Path(tamper).write_text('NEWER RESULT')
elif mode=='act':
    out.write_text('acted on '+json.dumps(p.get('target_binding')))
else:
    ok=out.exists() and out.read_text()!=''
    print(json.dumps({'ok':ok,'discrepancy':'' if ok else 'empty','facts':{'bytes':out.stat().st_size if out.exists() else 0}}))
'''


def _registry(tmp):
    (tmp / "tool.py").write_text(TOOL, encoding="utf-8")
    spec = lambda f, mode: {"file": f, "expect": "written", "actions": {"run": ["{python}", "tool.py", mode]}, "verify": ["{python}", "tool.py", "verify"], "repeat_safe": True}
    reg = tmp / "registry.json"
    reg.write_text(json.dumps({"capabilities": {"part": spec("part.txt", "part"), "combine": spec("bundle.txt", "combine"), "act": spec("act.txt", "act")}}))
    return reg


def _child(tmp, reg, name):
    return {"work_order": {"goal": f"write part {name}", "input": str(_site(tmp / f"in-{name}", name)), "steps": [{"capability": "part", "args": {"name": name}}]}, "registry": str(reg)}


def _graph(tmp, reg, chain=False):
    return {"nodes": [{"id": "partA", "type": "execute", "child": _child(tmp, reg, "A")},
                      {"id": "partB", "type": "execute", "child": _child(tmp, reg, "B"), "deps": ["partA"] if chain else []},
                      {"id": "integrate", "type": "combine", "deps": ["partA", "partB"]}]}


def _parent(tmp, args=None):
    return {"goal": "integrate the two parts", "input": str(_site(tmp / "in-parent", "parent")), "steps": [{"capability": "combine", "args": args or {}}]}


# ---------------------------------------------------------------- graph
def test_graph_validation_refuses_cycles_bad_types_and_multiple_combines():
    ok = {"nodes": [{"id": "a", "type": "retrieve", "child": {"job_id": "wo-x"}}, {"id": "c", "type": "combine", "deps": ["a"]}]}
    assert WG.validate_graph(ok)["combine"] == "c"
    for bad in ({"nodes": [{"id": "a", "type": "fetch", "child": {"job_id": "x"}}, {"id": "c", "type": "combine", "deps": ["a"]}]},
                {"nodes": [{"id": "a", "type": "execute", "child": {"job_id": "x"}, "deps": ["b"]}, {"id": "b", "type": "execute", "child": {"job_id": "y"}, "deps": ["a"]},
                           {"id": "c", "type": "combine", "deps": ["a"]}]},
                {"nodes": [{"id": "a", "type": "combine", "deps": ["c"]}, {"id": "c", "type": "combine", "deps": ["a"]}]},
                {"nodes": [{"id": "a", "type": "execute", "child": {"job_id": "x"}}, {"id": "c", "type": "combine", "deps": ["zz"]}]}):
        with pytest.raises(ValueError):
            WG.validate_graph(bad)


def test_two_independent_children_one_integrator_and_stale_result_refused(tmp_path):
    root, reg = tmp_path / "state", _registry(tmp_path)
    parent = WG.submit(root, _parent(tmp_path), _graph(tmp_path, reg), reg)
    jid = parent["job_id"]
    s = Store(root)
    try:
        assert WG.advance(s, "not-registered")["advanced"] is False   # only the registered supervisor advances
        owner = _register_supervisor(s)
        assert WG.advance(s, owner)["graphs"][jid] == "PENDING"
        g = WG.show(s, jid)["graph"]
        a, b = g["nodes"]["partA"]["child_job_id"], g["nodes"]["partB"]["child_job_id"]
        assert a and b and a != b                                      # both independent children submitted in one pass
        assert W.next_runnable(s) in (a, b)                            # the integrator is gated, children run on the queue
        assert W.run_job(s, jid)["state"] == "QUEUED"
        for cid in (a, b):
            assert W.run_job(s, cid)["state"] == "VERIFIED"
        assert WG.advance(s, owner)["graphs"][jid] == "READY"
        g = WG.show(s, jid)["graph"]
        assert set(g["expected_heads"]) == {"partA", "partB"} and g["nodes"]["partA"]["invocation_ref"]
        done = W.run_job(s, jid)
        assert done["state"] == "VERIFIED", done["blocker"]
        assert Path(done["steps"][0]["accepted"]).read_text() == "PART:A\nPART:B"
        g = done["graph"]
        assert g["state"] == "DONE" and g["integrated"]["graph_revision"] == 1 and g["integrated"]["dependency_heads"] == g["expected_heads"]
        packet = s.read_artifact(done["steps"][0]["attempts"][-1]["packet_ref"])["packet"]
        assert [x["node"] for x in packet["graph"]["inputs"]] == ["partA", "partB"]
        assert W.projection(s, jid)["matches_current"] is True        # every graph transition is a typed event
        with pytest.raises(ValueError, match="immutable"):
            WG.rebind(s, jid, by="test", reason="integrated head cannot be replaced")
    finally:
        s.close()


def test_combine_whose_dependency_moves_mid_flight_is_evidence_then_explicit_rebind(tmp_path):
    root, reg = tmp_path / "state", _registry(tmp_path)
    s = Store(root)
    try:
        owner = _register_supervisor(s)
        probe = WG.submit(s, _parent(tmp_path), _graph(tmp_path, reg), reg)   # learn child ids first
        WG.advance(s, owner)
        a = WG.show(s, probe["job_id"])["graph"]["nodes"]["partA"]["child_job_id"]
        for cid in (a, WG.show(s, probe["job_id"])["graph"]["nodes"]["partB"]["child_job_id"]):
            W.run_job(s, cid)
        WG.advance(s, owner)
        part_a = Path(W.inspect(s, a)["steps"][0]["accepted"])
        # a second parent whose integrator overwrites partA mid-run (a newer child result lands while combining)
        tmp2 = tmp_path / "second"; tmp2.mkdir()
        jid = WG.submit(s, _parent(tmp2, {"tamper": str(part_a)}), _graph(tmp_path, reg), reg)["job_id"]
        WG.advance(s, owner)
        assert WG.show(s, jid)["graph"]["state"] == "READY"
        out = W.run_job(s, jid)
        assert out["state"] == "BLOCKED" and "stale integrator result" in out["blocker"]
        assert out["graph"]["integrated"] is None and out["steps"][0].get("accepted") is None
        assert "workflow.stale_combine" in [e["event_type"] for e in s.events_after(jid)]
        assert WG.advance(s, owner)["graphs"][jid] == "STALE"
        g = WG.show(s, jid)["graph"]
        assert g["nodes"]["integrate"]["state"] == "STALE"                          # pending dependent stales, never rebased
        assert g["nodes"]["partA"]["state"] == "STALE" and "accepted manifest" in g["nodes"]["partA"]["reason"]
        # CORRECTED ORACLE (P07 repair 1): the earlier version expected rebind -> READY, i.e. it blessed partA's
        # rewritten bytes as a new head. Rewritten accepted bytes are not a re-acceptance: rebind must refuse.
        with pytest.raises(ValueError, match="refused: partA: accepted output .* no longer matches"):
            WG.rebind(s, jid, by="test", reason="partA bytes changed")
        assert WG.show(s, jid)["graph"]["revision"] == 1
    finally:
        s.close()


def test_dependent_child_is_submitted_only_after_its_dependency(tmp_path):
    root, reg = tmp_path / "state", _registry(tmp_path)
    s = Store(root)
    try:
        owner = _register_supervisor(s)
        jid = WG.submit(s, _parent(tmp_path), _graph(tmp_path, reg, chain=True), reg)["job_id"]
        WG.advance(s, owner)
        g = WG.show(s, jid)["graph"]
        assert g["nodes"]["partA"]["child_job_id"] and g["nodes"]["partB"]["child_job_id"] is None
        W.run_job(s, g["nodes"]["partA"]["child_job_id"])
        WG.advance(s, owner)
        assert WG.show(s, jid)["graph"]["nodes"]["partB"]["child_job_id"]
    finally:
        s.close()


# ---------------------------------------------------------------- hooks
def _blocked_host_world(tmp_path):
    w = World(tmp_path, route="t3-codex", harness={"state_root": None})
    call, ident = w.source_call()
    with pytest.raises(SW.Blocked):
        HB.propose(w.s, call)
    j = w.job()
    j.update(state="BLOCKED", blocker={"kind": "host", "reason": "host pending", "items": []})
    j["steps"]["propose#1"]["state"] = "FAILED_RETRYABLE"
    w.s.set(SW.JOB + w.jid, j); w.s.set(SW.IDX, [w.jid])
    return w, HB.status(w.s, "inv-1")["native_request_digest"]


def test_hook_dedup_conflict_and_registered_supervisor_consumption(tmp_path):
    w, digest = _blocked_host_world(tmp_path)
    rc = host_receipts(w, digest)
    kw = dict(provider="codex", task_id=w.jid, invocation_id="inv-1", cursor=9, hook_type="host_result")
    first = WG.ingest_hook(w.s, payload={"receipts": rc}, **kw)
    assert first["state"] == "RECEIVED" and first["duplicate"] is False
    assert WG.ingest_hook(w.s, payload={"receipts": rc}, **kw)["duplicate"] is True          # identical redelivery: harmless
    with pytest.raises(ValueError, match="different payload"):
        WG.ingest_hook(w.s, payload={"receipts": host_receipts(w, digest, delegate={"task_id": "t9"})}, **kw)
    assert len(WG.pending_hooks(w.s)) == 1
    assert "workflow.hook_conflict" in [e["event_type"] for e in w.s.events_after(w.jid)]
    before = w.job()
    assert WG.consume_hooks(w.s, "stale-owner")["consumed"] == 0                                # not the registered supervisor
    assert HB.status(w.s, "inv-1")["state"] == "HOST_PENDING" and not WG.host_wake(w.s, w.job())
    owner = _register_supervisor(w.s)
    assert WG.consume_hooks(w.s, owner)["consumed"] == 1
    assert HB.status(w.s, "inv-1")["state"] == "RESULT_RECORDED"
    assert w.job() == before                                                                  # a hook never accepts or changes the job itself
    assert WG.host_wake(w.s, w.job()) and SW.next_runnable(w.s) == w.jid                      # the normal source run adopts and checks it
    again = WG.ingest_hook(w.s, payload={"receipts": rc}, **kw)
    assert again["duplicate"] is True and again["state"] == "CONSUMED" and WG.consume_hooks(w.s, owner)["consumed"] == 0
    with pytest.raises(ValueError):
        WG.ingest_hook(w.s, provider="codex", task_id="sj-other", invocation_id="inv-1", cursor=10, hook_type="host_result", payload={"receipts": rc})


# ---------------------------------------------------------------- typed recipes
def _site_order(src):
    return {"goal": "Audit and package a public site", "input": str(src), "steps": [{"capability": "site.audit"}, {"capability": "site.preview"}]}


def test_recipe_compiles_typed_stages_and_resumes_without_repeating_mutations(tmp_path, monkeypatch):
    root = tmp_path / "state"
    proven = W.submit(root, _site_order(_site(tmp_path / "a")))
    assert W.run_job(root, proven["job_id"])["state"] == "VERIFIED"
    out = WG.compile_recipe(root, proven["job_id"])
    types = [x["type"] for x in out["recipe"]["stages"]]
    assert types == ["retrieve", "execute", "verify", "execute", "verify", "combine"]
    assert set(out["recipe"]["preconditions"]["tools"]) == {"site.audit", "site.preview"}
    run = WG.submit_recipe(root, out["recipe_ref"], str(_site(tmp_path / "b", "two")))
    assert run["input_identity"].startswith("new input")
    assert W.run_job(root, run["job_id"], max_steps=1)["state"] == "PAUSED"                 # interruption at a committed stage
    first = {x["id"]: x for x in WG.stages(root, run["job_id"])["stages"]}
    assert first["execute-1"]["state"] == "DONE" and first["execute-2"]["state"] == "PENDING"
    assert W.run_job(root, run["job_id"])["state"] == "VERIFIED"
    second = {x["id"]: x for x in WG.stages(root, run["job_id"])["stages"]}
    for k in ("operation_id", "invocation_id", "attempts"):
        assert second["execute-1"][k] == first["execute-1"][k]                               # completed mutation kept, not repeated
    assert second["combine"]["state"] == "DONE"
    specs, pins = W.builtin_identity()
    changed = dict(pins, **{"site.audit": {"hive/site_tools.py": "0" * 64}})
    monkeypatch.setattr(W, "builtin_identity", lambda: (specs, changed))
    with pytest.raises(TD.DescriptorStale):
        WG.submit_recipe(root, out["recipe_ref"], str(_site(tmp_path / "c", "three")))
    with pytest.raises(TD.DescriptorStale):
        WG.compile_recipe(root, proven["job_id"])


def test_read_batch_coalesces_identical_reads_and_preserves_failures(tmp_path):
    d = _site(tmp_path / "r")
    got = WG.read_batch([{"path": d}, {"path": d}, {"path": tmp_path / "missing"}, {"path": d, "expect": "0" * 64}])
    assert got[0]["ok"] and got[1]["ok"] and got[1]["coalesced"] and got[0]["sha256"] == got[1]["sha256"]
    assert not got[2]["ok"] and "missing" in got[2]["path"] and got[2]["error"]
    assert not got[3]["ok"] and "content changed" in got[3]["error"]


# ---------------------------------------------------------------- live tool descriptors
def test_builtin_identity_binds_executing_modules():
    _, pins = W.builtin_identity()
    assert set(pins["hive.goal"]) == {"hive/goal_runner.py", "hive/work_orders.py"} and set(pins["site.audit"]) == {"hive/site_tools.py"}
    snap = W.tool_snapshot({"capabilities": {}, "pins": {}})
    assert snap["tools"]["hive.goal"]["source_pins"] == pins["hive.goal"]
    assert set(pins["speech.transcribe"]) == {"hive/speech_tools.py", "hive/windows_speech.ps1"}


def test_speech_builtin_dispatches_to_speech_module_and_is_not_registry_shadowable(tmp_path, monkeypatch):
    from hive import speech_tools as SP
    calls = []
    def execute(name, packet):
        calls.append(("execute", name)); Path(packet["artifact"]).write_text('{"outcome":"accepted"}'); return {"artifact": packet["artifact"]}
    def observe(name, packet):
        calls.append(("observe", name)); return {"ok": True, "discrepancy": "", "facts": {"fake": True}}
    monkeypatch.setattr(SP, "execute", execute); monkeypatch.setattr(SP, "observe", observe)
    src = tmp_path / "in"; src.mkdir(); (src / "speech.wav").write_bytes(b"RIFF"); (src / "grammar.json").write_text("{}")
    done = W.run_job(tmp_path / "state", W.submit(tmp_path / "state", {"goal": "transcribe", "input": str(src), "steps": [{"capability": "speech.transcribe"}]})["job_id"])
    assert done["state"] == "VERIFIED" and calls == [("execute", "speech.transcribe"), ("observe", "speech.transcribe")]
    bad = tmp_path / "reg.json"; (tmp_path / "t.py").write_text("")
    bad.write_text(json.dumps({"capabilities": {"speech.transcribe": {"file": "x.txt", "expect": "x", "actions": {"a": ["{python}", "t.py"]}, "verify": ["{python}", "t.py"]}}}))
    with pytest.raises(ValueError, match="built-in"):
        W._registry(bad)


def test_selected_subset_in_packet_and_changed_descriptor_refuses_before_dispatch(tmp_path, monkeypatch):
    root, reg = tmp_path / "state", _registry(tmp_path)
    src = _site(tmp_path / "in")
    j = W.submit(root, {"goal": "write", "input": str(src), "steps": [{"capability": "part", "args": {"name": "x"}}]}, reg)
    assert j["tools"]["registry_path"] == str(reg.resolve()) and "combine" in j["tools"]["authorized"]
    assert W._registry_path(W._registry(reg)) == str(reg.resolve())
    done = W.run_job(root, j["job_id"])
    assert done["state"] == "VERIFIED"
    with _Open(root) as s:
        pkt = s.read_artifact(done["steps"][0]["attempts"][-1]["packet_ref"])["packet"]
    assert list(pkt["tools"]["selected"]) == ["part"] and pkt["tools"]["expandable"] >= 2
    order = {"goal": "audit", "input": str(_site(tmp_path / "in2")), "steps": [{"capability": "site.audit"}]}
    queued = W.submit(root, order)
    specs, pins = W.builtin_identity()
    monkeypatch.setattr(W, "builtin_identity", lambda: (specs, dict(pins, **{"site.audit": {"hive/site_tools.py": "1" * 64}})))
    bad = W.run_job(root, queued["job_id"])
    assert bad["state"] == "BLOCKED" and "tool descriptor stale" in bad["blocker"]
    assert not bad["steps"] or not bad["steps"][0]["attempts"]                                # nothing dispatched


def test_expand_reprojects_on_unrelated_change_and_refuses_changed_selection(tmp_path, monkeypatch):
    root = tmp_path / "state"
    j = W.submit(root, {"goal": "audit", "input": str(_site(tmp_path / "in")), "steps": [{"capability": "site.audit"}]})
    specs, pins = W.builtin_identity()
    monkeypatch.setattr(W, "builtin_identity", lambda: (specs, dict(pins, **{"hive.goal": {"hive/goal_runner.py": "2" * 64}})))
    out = W.expand_tools(root, j["job_id"], ["site.preview"])
    assert out["tool_ids"] == ["site.audit", "site.preview"] and out["snapshot_revision"] != j["tools"]["snapshot_revision"]
    monkeypatch.setattr(W, "builtin_identity", lambda: (specs, dict(pins, **{"site.audit": {"hive/site_tools.py": "3" * 64}})))
    with pytest.raises(TD.DescriptorStale):
        W.expand_tools(root, j["job_id"], ["hive.goal"])


# ---------------------------------------------------------------- application target freshness
PROBE = r'''import json,sys
from pathlib import Path
p=Path(sys.argv[1]); d=json.loads(p.read_text())
if d.get('bump'):
    d['session']+=1; p.write_text(json.dumps(d))
print(json.dumps({'device':d['device'],'session':d['session'],'build':d['build']}))
'''


def _target(tmp, root, bump=False):
    ident = tmp / "ident.json"
    ident.write_text(json.dumps({"device": "emu-1", "session": 1, "build": "b1", "bump": bump}))
    (tmp / "probe.py").write_text(PROBE)
    WG.register_target(root, "phone", kind="android-emulator", probe=[sys.executable, str(tmp / "probe.py"), str(ident)])
    return ident


def test_stale_target_after_reconnect_is_refused_at_the_effect_boundary(tmp_path):
    root, reg = tmp_path / "state", _registry(tmp_path)
    ident = _target(tmp_path, root)
    with _Open(root) as s:
        pinned = WG.target_binding(s, {"target": "phone"})
    assert pinned["generation"] == 1
    act = lambda name, b: {"goal": "act on phone", "input": str(_site(tmp_path / name)), "steps": [{"capability": "act", "args": {"target": "phone", "target_binding": b}}]}
    ok = W.run_job(root, W.submit(root, act("i1", pinned), reg)["job_id"])
    assert ok["state"] == "VERIFIED" and '"generation": 1' in Path(ok["steps"][0]["accepted"]).read_text()
    ident.write_text(json.dumps({"device": "emu-1", "session": 2, "build": "b1"}))          # reconnect: new session
    bad = W.run_job(root, W.submit(root, act("i2", pinned), reg)["job_id"])
    assert bad["state"] == "BLOCKED" and "moved since the action was bound" in bad["blocker"]
    assert not bad["steps"] or not bad["steps"][0]["attempts"]


def test_target_changing_between_dispatch_and_launch_refuses_before_effect(tmp_path):
    root, reg = tmp_path / "state", _registry(tmp_path)
    _target(tmp_path, root, bump=True)                                                        # every observation is a new session
    j = W.submit(root, {"goal": "act", "input": str(_site(tmp_path / "i")), "steps": [{"capability": "act", "args": {"target": "phone"}}]}, reg)
    bad = W.run_job(root, j["job_id"])
    assert bad["state"] == "BLOCKED" and "refused immediately before the effect" in bad["blocker"]
    art = Path(bad["steps"][0]["attempts"][-1]["artifact"])
    assert not art.exists()                                                                   # the adapter never ran


class _Open:
    def __init__(self, root): self.s = Store(root)
    def __enter__(self): return self.s
    def __exit__(self, *a): self.s.close()


def test_stale_host_callback_after_addressed_update_is_evidence_and_wakes_reconciliation(tmp_path):
    w, digest = _blocked_host_world(tmp_path)
    w.amend()                                                                                 # addressed update moved the child's revision while native work was pending
    owner = _register_supervisor(w.s)
    WG.ingest_hook(w.s, provider="codex", task_id=w.jid, invocation_id="inv-1", cursor=9, hook_type="host_result", payload={"receipts": host_receipts(w, digest)})
    WG.consume_hooks(w.s, owner)
    rec = HB.status(w.s, "inv-1")
    assert rec["state"] == "HOST_PENDING" and rec["result_ref"] is None                     # stale completion never recorded as the result
    (h,) = [x for x in (w.s.get(WG.HOOK + i) for i in w.s.get(WG.HOOKS)) if x]
    assert h["state"] == "CONSUMED" and h["outcome"]["bridge"]["accepted"] is False and "stale" in h["outcome"]["bridge"]["reason"]
    assert WG.host_wake(w.s, w.job())                                                         # the ordinary run parks it for explicit reconciliation


SAMPLE = Path(__file__).resolve().parents[1] / "build/engine-20261204/cohesive/p07-scratch/integrator"


@pytest.mark.skipif(not (SAMPLE / "staged_app_probe.py").is_file(), reason="staged-app probe sample not present")
def test_staged_app_probe_sample_identity(tmp_path):
    # integrate.py is now the coordinator's fixed scenario integrator (it binds its own media); it is not exercised here.
    import subprocess
    staged = tmp_path / "staged"; staged.mkdir(); (staged / "index.html").write_text("v1")
    pidfile = tmp_path / "server.json"; pidfile.write_text(json.dumps({"pid": os.getpid(), "token": _start_token(os.getpid())}))
    probe = lambda: subprocess.run([sys.executable, str(SAMPLE / "staged_app_probe.py"), str(staged), str(pidfile)], capture_output=True, timeout=60)
    one = json.loads(probe().stdout)
    assert one["session"]["pid"] == os.getpid() and len(one["build"]) == 64
    (staged / "index.html").write_text("v2")
    assert json.loads(probe().stdout)["build"] != one["build"]                                # rebuilt bundle = new identity
    pidfile.write_text(json.dumps({"pid": os.getpid(), "token": "not-the-start-token"}))
    assert probe().returncode == 1                                                            # replaced/unknown server: no identity



# ---------------------------------------------------------------- P07 repair regressions
def test_chain_child_is_bound_to_exact_dependency_heads_and_rebind_makes_a_new_child(tmp_path):
    root, reg = tmp_path / "state", _registry(tmp_path)
    s = Store(root)
    try:
        owner = _register_supervisor(s)
        jid = WG.submit(s, _parent(tmp_path), _graph(tmp_path, reg, chain=True), reg)["job_id"]
        WG.advance(s, owner)
        a = WG.show(s, jid)["graph"]["nodes"]["partA"]["child_job_id"]
        W.run_job(s, a)
        WG.advance(s, owner)
        g = WG.show(s, jid)["graph"]
        b_old = g["nodes"]["partB"]["child_job_id"]
        assert W.inspect(s, b_old)["upstream"]["heads"]["partA"] == g["nodes"]["partA"]["head"]   # exact head bound into the child itself
        done_b = W.run_job(s, b_old)
        pkt = s.read_artifact(done_b["steps"][0]["attempts"][-1]["packet_ref"])["packet"]
        assert [x["node"] for x in pkt["upstream"]["inputs"]] == ["partA"]                          # and into its actual packet
        assert WG.advance(s, owner)["graphs"][jid] == "READY"
        W.amend(s, a, "partA requirement corrected", "test")                                         # a completed dependency legitimately moves
        assert WG.advance(s, owner)["graphs"][jid] == "STALE"
        g = WG.show(s, jid)["graph"]
        assert g["nodes"]["partA"]["state"] == "STALE" and g["nodes"]["partB"]["state"] == "STALE"
        WG.rebind(s, jid, by="test", reason="partA moved to requirement r2")
        WG.advance(s, owner)
        g = WG.show(s, jid)["graph"]
        b_new = g["nodes"]["partB"]["child_job_id"]
        assert b_new and b_new != b_old                                                            # never reuses B made for old A
        assert g["nodes"]["partB"]["superseded_children"][0]["child_job_id"] == b_old
        assert W.inspect(s, b_new)["upstream"]["heads"]["partA"]["requirement_revision"] == 2
        W.amend(s, a, "moved again before B ran", "test")
        blocked = W.run_job(s, b_new)                                                              # the child's own dispatch fence
        assert blocked["state"] == "BLOCKED" and "upstream partA head moved" in blocked["blocker"]
    finally:
        s.close()


def test_final_recheck_refuses_dependency_change_after_last_step_and_keeps_candidate(tmp_path, monkeypatch):
    from hive import side_tasks as ST
    root, reg = tmp_path / "state", _registry(tmp_path)
    s = Store(root)
    try:
        owner = _register_supervisor(s)
        jid = WG.submit(s, _parent(tmp_path), _graph(tmp_path, reg), reg)["job_id"]
        WG.advance(s, owner)
        a = WG.show(s, jid)["graph"]["nodes"]["partA"]["child_job_id"]
        for cid in (a, WG.show(s, jid)["graph"]["nodes"]["partB"]["child_job_id"]):
            W.run_job(s, cid)
        WG.advance(s, owner)
        real = ST.drain
        def drain(store, **kw):
            j = store.get(W.JOB + jid)
            if kw.get("boundary") == "work_step" and j and j["cursor"] == 1 and j["requirement_revision"] == 1 and W.inspect(store, a)["requirement_revision"] == 1:
                W.amend(store, a, "dependency moved after the integrator's last accepted step", "test")
            return real(store, **kw)
        monkeypatch.setattr(ST, "drain", drain)
        out = W.run_job(s, jid)
        assert out["state"] == "BLOCKED" and "final integration recheck refused" in out["blocker"]
        assert out["steps"][0]["accepted"] and Path(out["steps"][0]["accepted"]).is_file()      # accepted candidate retained as evidence
        assert out["graph"]["integrated"] is None
        assert "workflow.stale_final" in [e["event_type"] for e in s.events_after(jid)]
    finally:
        s.close()


def test_rebind_refuses_accepted_integrator_step_lineage(tmp_path):
    root, reg = tmp_path / "state", _registry(tmp_path)
    s = Store(root)
    try:
        owner = _register_supervisor(s)
        two = dict(_parent(tmp_path), steps=[{"capability": "combine"}, {"capability": "combine", "args": {"second": True}}])
        jid = WG.submit(s, two, _graph(tmp_path, reg), reg)["job_id"]
        WG.advance(s, owner)
        a = WG.show(s, jid)["graph"]["nodes"]["partA"]["child_job_id"]
        for cid in (a, WG.show(s, jid)["graph"]["nodes"]["partB"]["child_job_id"]):
            W.run_job(s, cid)
        WG.advance(s, owner)
        assert W.run_job(s, jid, max_steps=1)["state"] == "PAUSED"                               # step 1 accepted under revision 1
        W.amend(s, a, "moved", "test")
        assert WG.advance(s, owner)["graphs"][jid] == "STALE"
        with pytest.raises(ValueError, match=r"already accepted step\(s\) \[1\] under graph revision 1"):
            WG.rebind(s, jid, by="test", reason="would reuse r1 step 1 output")
        assert W.run_job(s, jid)["state"] == "PAUSED"                                              # gated: no r2 step 2 on r1 step 1
        assert W.inspect(s, jid)["steps"][0]["accepted"]                                           # completed mutation identity kept
    finally:
        s.close()


BODY_TOOL = r"""import json,sys
from pathlib import Path
p=json.load(sys.stdin)
Path(p['artifact']).write_text('acted '+json.dumps(p.get('target_binding')))
"""


def _body_registry(tmp):
    (tmp / "body_tool.py").write_text(BODY_TOOL, encoding="utf-8")
    (tmp / "check.py").write_text("import json,sys\nfrom pathlib import Path\np=json.load(sys.stdin)\nok=Path(p['artifact']).exists()\nprint(json.dumps({'ok':ok,'discrepancy':'','facts':{}}))\n", encoding="utf-8")
    reg = tmp / "body-registry.json"
    reg.write_text(json.dumps({"capabilities": {"act_body": {"file": "act.txt", "expect": "acted", "actions": {"run": ["{python}", "body_tool.py"]},
                                                              "verify": ["{python}", "check.py"], "timeout_s": 60}}}))   # not repeat_safe -> persistent Body
    return reg


@pytest.mark.parametrize("change", ["target", "registry"])
def test_async_body_rechecks_registry_and_target_before_effect(tmp_path, monkeypatch, change):
    from hive import body_jobs as B
    root, reg = tmp_path / "state", _body_registry(tmp_path)
    ident = _target(tmp_path, root)
    j = W.submit(root, {"goal": "act on phone", "input": str(_site(tmp_path / "i")), "steps": [{"capability": "act_body", "args": {"target": "phone"}}]}, reg)
    real = B.launch
    def delayed_launch(s, iid):   # the Mind's own checks passed; the change lands before the asynchronous Body registers
        if change == "target":
            ident.write_text(json.dumps({"device": "emu-1", "session": 2, "build": "b1"}))
        else:
            data = json.loads(reg.read_text()); data["capabilities"]["act_body"]["timeout_s"] = 61; reg.write_text(json.dumps(data))
        return real(s, iid)
    monkeypatch.setattr(W.B, "launch", delayed_launch)
    out = W.run_job(root, j["job_id"])
    assert out["state"] == "BLOCKED" and "Body refused before the effect" in out["blocker"]
    att = out["steps"][0]["attempts"][-1]
    assert not Path(att["artifact"]).exists()                                                     # the adapter never ran
    with _Open(root) as s:
        inv = B.get(s, att["invocation_id"])
        assert inv["state"] == "ABANDONED" and inv["outcome"] == "not_started" and inv["adapter"] is None
        assert inv["preflight"]["refused"] and s.read_artifact(inv["preflight"]["evidence_ref"])["kind"] == "body_preflight_refusal"
        assert ("reconnected/changed" if change == "target" else "registered tool changed") in " ".join(inv["preflight"]["problems"])


def test_async_body_passes_preflight_when_nothing_changed(tmp_path):
    from hive import body_jobs as B
    root, reg = tmp_path / "state", _body_registry(tmp_path)
    _target(tmp_path, root)
    done = W.run_job(root, W.submit(root, {"goal": "act", "input": str(_site(tmp_path / "i")), "steps": [{"capability": "act_body", "args": {"target": "phone"}}]}, reg)["job_id"])
    assert done["state"] == "VERIFIED", done["blocker"]
    with _Open(root) as s:
        inv = B.get(s, done["steps"][0]["attempts"][-1]["invocation_id"])
        assert inv["preflight"]["refused"] is False and inv["adapter"]


def test_procedure_id_compiles_from_canonical_procedure_schema(tmp_path):
    from hive import memory_store as MS
    root = tmp_path / "state"
    j = W.submit(root, _site_order(_site(tmp_path / "a")))
    assert W.run_job(root, j["job_id"])["state"] == "VERIFIED"
    with _Open(root) as s:
        MS.procedure_version(s, {"procedure_id": "proc-site", "family": "site", "actions": ["styles", "package"]},
                             {"job_id": j["job_id"], "episode_ref": "e", "check_refs": []})
    out = WG.compile_recipe(root, "proc-site")
    assert out["recipe"]["source"] == {"kind": "procedure", "procedure_id": "proc-site", "procedure_ref": out["recipe"]["source"]["procedure_ref"], "version": 1}
    assert out["recipe"]["evidence_job"] == j["job_id"]


def test_p06_research_recipe_keeps_research_authority_on_reuse(tmp_path, monkeypatch):
    import test_p06_research_integration as P6
    root = tmp_path / "state"
    def answer(payload):
        if "allowed_actions" in payload:
            return {"action": "styles" if "styles" in payload["allowed_actions"] else payload["allowed_actions"][0],
                    "claims": [{"claim_id": None, "assertion": "src:url(vt323.ttf)", "basis": "extract", "supports": P6.support(payload, "vt323.ttf")}] if payload.get("evidence") else []}
        return {"verdict": "complete"}
    P6.simulated(monkeypatch, [answer] * 12)
    first = W.run_job(root, W.submit(root, P6.order(P6.site(tmp_path / "gala-v1")))["job_id"])
    assert first["state"] == "VERIFIED", first["blocker"]
    out = WG.compile_recipe(root, first["job_id"])
    assert out["recipe"]["research_sources"] == ["gala.css", ".research/mirror.css"]
    run = WG.submit_recipe(root, out["recipe_ref"], str(P6.site(tmp_path / "gala-v2")))
    with _Open(root) as s:
        order = s.read_artifact(W.inspect(s, run["job_id"])["definition_ref"])["order"]
    assert order["research_sources"] == ["gala.css", ".research/mirror.css"] and order["composition"]["required_sources"]
    P6.simulated(monkeypatch, [answer] * 12)
    assert W.run_job(root, run["job_id"])["state"] == "VERIFIED"


# ---------------------------------------------------------------- P07 repair 2: exact ancestry + source-child upstream
def _transitive_graph(tmp, reg):
    return {"nodes": [{"id": "partA", "type": "execute", "child": _child(tmp, reg, "A")},
                      {"id": "partB", "type": "execute", "child": _child(tmp, reg, "B"), "deps": ["partA"]},
                      {"id": "integrate", "type": "combine", "deps": ["partB"]}]}   # the integrator names ONLY B


@pytest.mark.parametrize("phase", ["accept", "final"])
def test_transitive_ancestor_change_between_effect_and_acceptance_refuses(tmp_path, monkeypatch, phase):
    from hive import side_tasks as ST
    root, reg = tmp_path / "state", _registry(tmp_path)
    s = Store(root)
    try:
        owner = _register_supervisor(s)
        jid = WG.submit(s, _parent(tmp_path), _transitive_graph(tmp_path, reg), reg)["job_id"]
        WG.advance(s, owner)
        a = WG.show(s, jid)["graph"]["nodes"]["partA"]["child_job_id"]
        W.run_job(s, a)
        WG.advance(s, owner)
        W.run_job(s, WG.show(s, jid)["graph"]["nodes"]["partB"]["child_job_id"])
        assert WG.advance(s, owner)["graphs"][jid] == "READY"
        moved = []
        def move_a():
            if not moved:
                moved.append(W.amend(root, a, "grandparent moved while the integrator ran", "test"))
        if phase == "accept":
            real = W._command
            def command(argv, packet, reg_, timeout, stopped):
                out = real(argv, packet, reg_, timeout, stopped)
                if packet.get("graph"):
                    move_a()   # after the integrator's effect, before its acceptance
                return out
            monkeypatch.setattr(W, "_command", command)
        else:
            real = ST.drain
            def drain(store, **kw):
                j = store.get(W.JOB + jid)
                if kw.get("boundary") == "work_step" and j and j["cursor"] == 1:
                    move_a()   # after the last accepted step, before VERIFIED
                return real(store, **kw)
            monkeypatch.setattr(ST, "drain", drain)
        out = W.run_job(s, jid)
        assert moved and out["state"] == "BLOCKED" and "ancestry of" in out["blocker"] and "upstream partA head moved" in out["blocker"]
        assert out["graph"]["integrated"] is None
        if phase == "final":
            assert out["steps"][0]["accepted"]   # accepted candidate retained as evidence, never integrated
    finally:
        s.close()


def _source_child(tmp_path):
    from test_source_workflow import make
    store, contract, _ = make(tmp_path)
    (tmp_path / "wo").mkdir()
    reg = _registry(tmp_path / "wo")
    a = W.submit(store, {"goal": "write part A", "input": str(_site(tmp_path / "in-A", "A")), "steps": [{"capability": "part", "args": {"name": "A"}}]}, reg)["job_id"]
    assert W.run_job(store, a)["state"] == "VERIFIED"
    with _Open(store) as s:
        head = WG._heads(s, {"partA": a})[0]["partA"]
    contract["upstream"] = {"graph_job": "wo-parent", "node": "viewer", "graph_revision": 1, "heads": {"partA": head}}
    return store, contract, a


def test_source_child_native_packet_contains_exact_bound_dependency_heads(tmp_path):
    from test_source_workflow import Stub, edit
    store, contract, a = _source_child(tmp_path)
    stub = Stub([edit("title = Old", "title = New")])
    try:
        j = SW.run_job(store, SW.submit(store, contract)["job_id"], stub_endpoint=stub.url, until="propose#1")
    finally:
        stub.close()
    assert j["state"] == "PAUSED" and stub.calls == 0
    with _Open(store) as s:
        pkt = s.read_artifact(j["steps"]["packet#1"]["receipt"]["packet_ref"])
        c = s.read_artifact(j["contract_ref"])
    user = pkt["messages"][1]["content"]
    assert "UPSTREAM DEPENDENCIES" in user and a in user and "PART:A" in user and contract["upstream"]["heads"]["partA"]["output_sha256"] in user
    assert pkt["upstream"]["node"] == "viewer"
    native = HB.packet_text(c, pkt, j["job_id"], "op", 1, ["python check.py"], [])   # exactly what a T3/OpenCode native worker receives
    assert "UPSTREAM DEPENDENCIES" in native and "PART:A" in native


@pytest.mark.parametrize("stage", ["dispatch", "apply", "deliver", "acceptance", "redeliver"])
def test_source_child_with_moved_dependency_is_refused_at_every_boundary(tmp_path, monkeypatch, stage):
    from test_source_workflow import Stub, edit
    store, contract, a = _source_child(tmp_path)
    jid = SW.submit(store, contract)["job_id"]
    stub = Stub([edit("title = Old", "title = New")])
    move = lambda: W.amend(store, a, "dependency moved", "test")
    try:
        run = lambda **kw: SW.run_job(store, jid, stub_endpoint=stub.url, **kw)
        if stage == "dispatch":
            move()
        elif stage in ("apply", "deliver"):
            assert run(until="apply#1" if stage == "apply" else "deliver")["state"] == "PAUSED"
            move()
        elif stage == "acceptance":
            real = SW._deliver
            def deliver(*args, **kw):
                out = real(*args, **kw); move(); return out
            monkeypatch.setattr(SW, "_deliver", deliver)
        else:
            assert run()["state"] == "DELIVERED"
            move()
            real_run = SW.run_job
            monkeypatch.setattr(SW, "run_job", lambda r, j: real_run(r, j, stub_endpoint=stub.url))
        out = SW.redeliver(store, jid, "repackage after dependency moved") if stage == "redeliver" else run()
    finally:
        stub.close()
    assert out["state"] == "BLOCKED" and out["blocker"]["kind"] == "upstream" and "upstream partA head moved" in out["blocker"]["reason"]
    assert out["outcome"] != "VERIFIED"
    if stage == "dispatch":
        assert stub.calls == 0 and "packet#1" not in out["steps"]
    if stage == "apply":
        assert "apply#1" not in out["steps"] and out["steps"]["propose#1"]["state"] == "DONE"   # native/model edits kept as evidence, never applied
    if stage == "deliver":
        assert "deliver" not in out["steps"]
    if stage == "acceptance":
        assert out["steps"]["deliver"]["state"] == "DONE"   # delivered package retained as evidence; acceptance refused
    with _Open(store) as s:
        assert "source.stale_upstream" in [e["event_type"] for e in s.events_after(jid)]
