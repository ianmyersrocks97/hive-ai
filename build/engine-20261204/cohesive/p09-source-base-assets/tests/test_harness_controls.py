"""P03 operator controls + source-level harness recovery. Real git repo, real source job/steps, real fixture Store accounting (resource leases + disk admission); the NATIVE route is an injected fake (or the real
OpenCodeRoute up to its first effect, the disk reservation). No OpenCode, model, :1234, T3, service or process. Run through cohesive/p02-test-wrapper.py (canonical disk admission)."""
import json, time
from pathlib import Path
import pytest
from hive import cli
from hive import disk_admission as DA
from hive import harness_adapter as HA
from hive import harness_bridge as B
from hive import resource_leases as RL
from hive import source_workflow as SW
from hive.storage import Store
from test_harness_bridge import World, host_receipts, rec_of, deadline_of, _fence_reset  # noqa: F401  (autouse fence reset)
from test_source_workflow import Stub, edit, make

STUB = "http://127.0.0.1:1/v1"                      # truthy stub endpoint = fixture accounting; the harness path never calls it
RESIDENT = {"modelKey": HA.MODEL_ID, "context_length": 32768, "parallel": 4, "config_sha256": "cfg-fixture", "identity_sha256": "instance-fixture"}
USAGE = {"coverage": "complete", "in": 100, "out": 50, "calls": 1, "known_in": 100, "known_out": 50, "authoritative": "gateway", "semantics": "gateway_sum",
         "harness_native": {"in": 90, "out": 55, "added_to_gateway": False}, "double_counted": False}


class Job:
    """A real source job whose contract names the local harness route; `mode` picks what the injected native route does: ok | die | disk."""
    def __init__(self, tmp, monkeypatch, route="opencode-local"):
        self.store, self.contract, self.tmp = make(Path(tmp))
        self.state_root = str(self.tmp / "hstate"); self.mode, self.calls, self.dead = "ok", 0, {}
        self.contract["harness"] = {"route": route, "state_root": self.state_root if route == "opencode-local" else None, "timeout_s": 600}
        monkeypatch.setattr(B, "_preflight_default", lambda cfg, probe: None)
        monkeypatch.setattr(B, "_default_runner", lambda s, cfg, text, cmds: lambda ha, *, source_dir, resume_session=None: self.act(s, cfg, text, cmds, ha, source_dir))
        monkeypatch.setattr(RL, "_harness_snapshot", lambda model_id, fixture=False, **kw: dict(RESIDENT))
        self.jid = SW.submit(self.store, self.contract)["job_id"]
        RL.status(self.store, fixture=True); RL.grant(self.store, active_s=1000, in_tokens=100000, out_tokens=100000, authority="test", basis="fixture headroom", fixture=True)

    def run(self, **kw): return SW.run_job(self.store, self.jid, stub_endpoint=STUB, **kw)
    def job(self): return SW.get_job(self.store, self.jid)
    def invs(self): return [i["invocation_id"] for i in self.job()["steps"]["propose#1"]["invocations"]]

    def job_disk(self):
        s = Store(self.store)
        try: return s.get(DA.OPS + f"{self.jid}:disk")
        finally: s.close()

    def disk_state(self, rid):
        s = Store(self.store)
        try: return s.get(DA.REC + rid)["state"]
        finally: s.close()

    def act(self, s, cfg, text, cmds, ha, source_dir):
        self.calls += 1
        inv = B._inv_dir(self.state_root, ha.invocation_id)
        if self.mode == "disk":                                              # the REAL route up to its first effect: an impossible disk demand is refused by the real admission code
            return HA.OpenCodeRoute(state_root=self.state_root, admission=None, packet_text=text, check_commands=tuple(cmds), disk=(str(s.root), True), state_allowance=10 ** 15)(ha, source_dir=source_dir)
        lease = RL.reserve_harness(self.store, f"harness:{ha.invocation_id}:1", 100, 50, 30, model_id=HA.MODEL_ID, context_length=32768, invocation_id=ha.invocation_id, fixture=True)
        if self.mode == "die":
            inv.mkdir(parents=True, exist_ok=True); (inv / "events.jsonl").write_text("{}")
            RL.settle_harness(self.store, lease["rid"], None, None, 0, completion_observed=False, outcome="timeout")
            d = HA.reserve_disk(self.store, ha.invocation_id, inv, workspace_bytes=1000, fixture=True, store_path=str(self.store))
            DA.release(self.store, d["rid"], "unknown")
            self.dead = {"iid": ha.invocation_id, "lease": lease["rid"], "disk": d["rid"]}
            raise RuntimeError("the replaceable Mind died mid-run")
        RL.settle_harness(self.store, lease["rid"], 100, 50, 1, completion_observed=True, outcome="ok")
        base = {"app.txt": (Path(source_dir) / "app.txt").read_bytes().decode()}
        new = {"app.txt": base["app.txt"].replace("title = Old", "title = New")}
        res = HA.build_result(ha, status="OK", native={"session_id": "ses_1", "turn": 3, "exit": 0, "tools": ["read", "edit", "bash"]}, edits=HA.edits_from_changes(base, new), patch=None,
                              resulting=HA.resulting_hash(new, ha.allowed_files), usage=USAGE,
                              actual={"provider_label_original": "lmstudio", "requested_model": HA.MODEL_ID, "response_models": [HA.MODEL_ID], "provider_request_ids": ["chatcmpl-1"], "lease_ids": [lease["rid"]]},
                              output_refs=[str(inv / "events.jsonl")], check_refs=[{"tool": "bash", "status": "completed"}], cursor=7, started=time.time() - 2)
        inv.mkdir(parents=True, exist_ok=True); (inv / "result.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
        return res


def crashed(tmp, monkeypatch):
    J = Job(tmp, monkeypatch); J.mode = "die"; j = J.run()
    assert j["state"] == "NEEDS_RECONCILIATION" and B.status(J.store, J.dead["iid"])["state"] == "UNKNOWN"
    return J


def resolve_holds(J, authority="op", evidence="native tree and ledger verified stopped"):
    B.reconcile_hold(J.store, J.dead["lease"], authority=authority, evidence=evidence)
    DA.confirm_released(J.store, J.dead["disk"], authority, evidence); DA.confirm_released(J.store, J.job_disk(), authority, evidence)


def proof(store, iid, **over):
    """A structurally valid terminal-native proof bound to this invocation (the observation itself is the operator's / T3 parent's)."""
    rec = B.status(store, iid); t3 = rec["route"] in HA.T3_PROVIDER
    nat = {"session_id": "ses_dead", "terminal_state": "interrupted", "active_run_id": None, "cursor": 3}
    if t3: nat.update(task_id="t1", child_thread_id="th1", request_digest_echo=rec["native_request_digest"], provider=HA.T3_PROVIDER[rec["route"]])
    p = {"schema": B.PROOF_SCHEMA, "invocation_id": iid, "task_id": rec["task_id"], "operation_id": rec["operation_id"], "route": rec["route"], "native_request_digest": rec["native_request_digest"],
         "native": nat, "observed_by": "op", "observed_at": time.time()}
    if not t3: p.update(inv_dir=rec["inv_dir"], writers={"exited": True, "evidence": "process tree verified gone; ledger closed"})
    for k, v in over.items():
        if k.startswith("n_"): p["native"][k[2:]] = v
        else: p[k] = v
    return p


# ---------------------------------------------------------------------------------------------- review 2: actual disk refusal -> BLOCKED disk with wake
def test_actual_disk_refusal_parks_the_source_job_on_disk_with_wake_and_the_retry_runs_a_fresh_invocation(tmp_path, monkeypatch):
    J = Job(tmp_path, monkeypatch); J.mode = "disk"; j = J.run()
    assert j["state"] == "BLOCKED" and j["blocker"]["kind"] == "disk" and "disk admission" in j["blocker"]["reason"] and j["disk_wake"]["need_free_bytes"] > j["disk_wake"]["free_bytes"]
    (iid,) = J.invs(); rec = B.status(J.store, iid)
    assert rec["state"] == "REFUSED" and B.recover(J.store, {k: rec[k] for k in ("operation_id", "invocation_id", "source_request_digest", "harness_request_digest")}) is None
    assert J.disk_state(J.job_disk()) == "RELEASED"                          # the job's own hold is released (nothing wrote), not left UNCERTAIN behind a confirm_released dead end
    assert SW.next_runnable(J.store) is None                                 # the wake rereads real free space: the impossible demand is still refused
    J.mode = "ok"; done = J.run()                                            # operator/supervisor retry once admission allows
    assert done["state"] == "DELIVERED" and len(J.invs()) == 2 and J.calls == 2
    assert [B.status(J.store, i)["state"] for i in J.invs()] == ["REFUSED", "RESULT_RECORDED"] and done["usage"]["harness_invocations"] == 1


def test_completed_earlier_invocation_is_not_replayed_by_a_later_run(tmp_path, monkeypatch):
    J = Job(tmp_path, monkeypatch); paused = J.run(until="apply#1")
    assert paused["state"] == "PAUSED" and J.calls == 1 and paused["steps"]["propose#1"]["state"] == "DONE"
    (iid,) = J.invs(); frozen = B.status(J.store, iid)["result_ref"]
    done = J.run()
    assert done["state"] == "DELIVERED" and J.calls == 1 and J.invs() == [iid] and B.status(J.store, iid)["result_ref"] == frozen
    rc = done["steps"]["propose#1"]["receipt"]
    assert rc["lease_ids"] and rc["resident_identity_sha256"] == ["instance-fixture"] and done["usage"]["in"] == 100   # provenance reaches the source receipt; booked once


# ---------------------------------------------------------------------------------------------- review 4: redo / accept cannot release unknowns
def test_redo_requires_evidence_native_proof_and_resolved_holds_and_a_refused_attempt_releases_nothing(tmp_path, monkeypatch):
    J = crashed(tmp_path, monkeypatch); d = J.dead; step = J.job()["steps"]["propose#1"]
    assert step["state"] == "FAILED"
    with pytest.raises(ValueError, match="does not prove it stopped") as e: SW.reconcile_step(J.store, J.jid, "propose#1", "redo")
    assert "--authority" in str(e.value) and "--native-proof" in str(e.value) and J.jid in str(e.value) and "--step propose#1" in str(e.value)
    assert J.job()["state"] == "NEEDS_RECONCILIATION" and J.job()["steps"]["propose#1"] == step and B.status(J.store, d["iid"])["state"] == "UNKNOWN"      # nothing changed
    with pytest.raises(ValueError, match="does not prove it stopped"): SW.reconcile_step(J.store, J.jid, "propose#1", "redo", "op", "   ")                  # a blank claim is not evidence
    with pytest.raises(ValueError, match="not proven stopped") as e: SW.reconcile_step(J.store, J.jid, "propose#1", "redo", "op", "the Mind is dead")       # authority + a bare claim still is not proof
    assert B.PROOF_SCHEMA in str(e.value)
    for bad, word in ((proof(J.store, d["iid"], n_active_run_id="run-9"), "active_run_id"), (proof(J.store, d["iid"], n_terminal_state="running"), "terminal_state"),
                      (proof(J.store, d["iid"], writers={"exited": True, "evidence": " "}), "writers"), (proof(J.store, d["iid"], n_cursor=None), "cursor"),
                      (proof(J.store, d["iid"], invocation_id="inv-other"), "invocation_id"), (proof(J.store, d["iid"], native_request_digest="0" * 64), "native_request_digest"),
                      (proof(J.store, d["iid"], observed_at=time.time() + 3600), "observed_at"), ("the tree is gone", "not proven stopped")):
        with pytest.raises(ValueError, match=word): SW.reconcile_step(J.store, J.jid, "propose#1", "redo", "op", "native tree gone", bad)
    good = proof(J.store, d["iid"])
    with pytest.raises(ValueError, match="holds are still unresolved") as e: SW.reconcile_step(J.store, J.jid, "propose#1", "redo", "op", "the Mind is dead", good)
    msg = str(e.value)
    assert d["lease"] in msg and d["disk"] in msg and J.job_disk() in msg and "harness-reconcile" in msg and "disk-release" in msg      # model + harness disk + job disk, each with its own command
    # direct supersede: bare claim refused, proof without settled holds refused; every refusal leaves every hold charged and the invocation UNKNOWN
    for kw in ({}, {"native_proof": good}):
        with pytest.raises(ValueError): B.supersede(J.store, d["iid"], authority="op", evidence="abandon the invocation", **kw)
    assert RL.status(J.store, fixture=True)["unknown_leases"] == [d["lease"]] and J.disk_state(d["disk"]) == "UNCERTAIN" and B.status(J.store, d["iid"])["state"] == "UNKNOWN"
    assert {h["rid"] for h in B.open_holds(J.store, [d["iid"]], J.jid)["model"] + B.open_holds(J.store, [d["iid"]], J.jid)["disk"]} == {d["lease"], d["disk"], J.job_disk()}
    resolve_holds(J)                                                                                                                                    # each hold through its OWN evidence path
    assert RL.status(J.store, fixture=True)["unknown_leases"] == [] and B.open_holds(J.store, [d["iid"]], J.jid) == {"model": [], "disk": [], "unreadable": []}
    with pytest.raises(ValueError, match="not proven stopped"): SW.reconcile_step(J.store, J.jid, "propose#1", "redo", "op", "native tree + proxy ledger verified stopped")   # settled holds are not exit proof
    out = SW.reconcile_step(J.store, J.jid, "propose#1", "redo", "op", "native tree + proxy ledger verified stopped", good)
    st = J.job()["steps"]["propose#1"]; old = B.status(J.store, d["iid"])
    assert out["state"] == "QUEUED" and st["state"] == "REDO" and [i["invocation_id"] for i in st["invocations"]] == [d["iid"]] and st["operation_id"] == step["operation_id"] and st["tries"] == 1
    assert (B._inv_dir(J.state_root, d["iid"]) / "events.jsonl").exists() and old["state"] == "SUPERSEDED"                                           # old effects and history are retained
    assert old["native_proof_sha256"] == B._sha(B._canon(good)) and Store(J.store).read_artifact(old["native_proof_ref"])["proof"] == good               # the proof is persisted and hashed
    J.mode = "ok"; done = J.run()
    assert done["state"] == "DELIVERED" and len(J.invs()) == 2 and J.invs()[0] == d["iid"] and done["usage"]["harness_invocations"] == 1


def test_direct_supersede_of_a_dead_local_invocation_needs_proof_then_retires_it_once_holds_are_settled(tmp_path, monkeypatch):
    J = crashed(tmp_path, monkeypatch); d = J.dead; resolve_holds(J)
    with pytest.raises(ValueError, match="not proven stopped"): B.supersede(J.store, d["iid"], authority="op", evidence="a dead Mind and settled holds")   # absence of holds is not exit proof
    assert B.status(J.store, d["iid"])["state"] == "UNKNOWN"
    rec = B.supersede(J.store, d["iid"], authority="op", evidence="tree gone", native_proof=proof(J.store, d["iid"]))
    assert rec["state"] == "SUPERSEDED" and rec["native_proof_ref"]


def test_accept_with_evidence_supersedes_the_unresolved_invocation_and_has_no_keyerror_receipt(tmp_path, monkeypatch):
    J = crashed(tmp_path, monkeypatch); d = J.dead
    with pytest.raises(ValueError, match="does not prove it stopped"): SW.reconcile_step(J.store, J.jid, "propose#1", "accept")
    with pytest.raises(ValueError, match="not proven stopped"): SW.reconcile_step(J.store, J.jid, "propose#1", "accept", "op", "dead")
    with pytest.raises(ValueError, match="holds are still unresolved"): SW.reconcile_step(J.store, J.jid, "propose#1", "accept", "op", "dead", proof(J.store, d["iid"]))
    resolve_holds(J)
    with pytest.raises(ValueError, match="does not prove it stopped"): SW.reconcile_step(J.store, J.jid, "propose#1", "accept")                          # resolved holds still need explicit authority for an UNKNOWN invocation
    out = SW.reconcile_step(J.store, J.jid, "propose#1", "accept", "op", "tree verified stopped", proof(J.store, d["iid"]))
    rc = J.job()["steps"]["propose#1"]["receipt"]
    assert out["state"] == "QUEUED" and rc["edits"] is None and "without a candidate" in rc["diagnostic"] and rc["redo_gate"]["superseded"] == [d["iid"]] and B.status(J.store, d["iid"])["native_proof_sha256"]
    h = B.status(J.store, d["iid"]); assert h["state"] == "SUPERSEDED" and "tree verified stopped" in h["history"][-1]["detail"] and h["history"][-1]["detail"].startswith("op:")
    J.mode = "ok"; done = J.run()                                                                                                                       # _drive no longer KeyErrors; the NEXT attempt is a new operation and passes the ordinary checks
    assert done["state"] == "DELIVERED" and "propose#2" in done["steps"] and J.calls == 2 and done["steps"]["apply#1"]["receipt"]["rejected"] is True


def test_redo_of_a_refused_only_harness_step_needs_no_operator_evidence(tmp_path, monkeypatch):
    J = Job(tmp_path, monkeypatch); J.mode = "disk"; J.run()
    j = J.job(); j["state"] = "NEEDS_RECONCILIATION"; s = Store(J.store); s.set(SW.JOB + J.jid, j); s.close()                  # a refused invocation holds nothing and ran nothing
    assert SW.reconcile_step(J.store, J.jid, "propose#1", "redo")["state"] == "QUEUED"


def test_ordinary_accept_of_a_propose_step_no_longer_keyerrors(tmp_path):
    store, contract, tmp = make(tmp_path); stub = Stub([edit("title = Old", "title = New")])
    try:
        jid = SW.submit(store, contract)["job_id"]; SW.run_job(store, jid, stub_endpoint=stub.url, until="propose#1")
        s = Store(store); jj = s.get(SW.JOB + jid); jj["steps"]["propose#1"] = {"op_key": f"{jid}:propose#1:1", "state": "FAILED", "tries": 1}; s.set(SW.JOB + jid, jj); s.close()
        SW.reconcile_step(store, jid, "propose#1", "accept")                                                              # compatible ordinary call: no authority/evidence needed
        rc = SW.get_job(store, jid)["steps"]["propose#1"]["receipt"]; assert rc["edits"] is None and rc["diagnostic"] and "redo_gate" not in rc
        done = SW.run_job(store, jid, stub_endpoint=stub.url)
        assert done["state"] == "DELIVERED" and stub.calls == 1
    finally: stub.close()


# ---------------------------------------------------------------------------------------------- review 4: thin CLI, structured receipts, idempotent existing controls
def run_cli(capsys, store, *args):
    capsys.readouterr()
    rc = cli.main(["--store", str(store), "work", *args]); out = capsys.readouterr()
    return rc, json.loads(out.out if out.out.strip() else out.err)


def test_harness_cli_pending_status_supply_supersede_are_idempotent_and_structured(tmp_path, capsys):
    w = World(tmp_path, route="t3-codex", harness={"state_root": None}); call, ident = w.source_call()
    with pytest.raises(SW.Blocked): B.propose(w.s, call)
    store = tmp_path / "store"
    for _ in range(2):                                                                                                 # read-only controls repeat identically
        rc, out = run_cli(capsys, store, "harness-pending"); assert rc == 0 and [p["invocation_id"] for p in out["pending"]] == ["inv-1"]
        rc, out = run_cli(capsys, store, "harness-status", "inv-1"); assert rc == 0 and out["invocation"]["state"] == "HOST_PENDING" and out["open_holds"] == {"model": [], "disk": [], "unreadable": []}
    receipts = tmp_path / "receipts.json"; receipts.write_text(json.dumps(host_receipts(w, rec_of(w)["native_request_digest"])), encoding="utf-8")
    rc, first = run_cli(capsys, store, "harness-supply", "inv-1", "--receipts", str(receipts)); assert rc == 0 and first["accepted"] is True and first["duplicate"] is False and first["result_ref"]
    rc, again = run_cli(capsys, store, "harness-supply", "inv-1", "--receipts", str(receipts)); assert rc == 0 and again["accepted"] is True and again["duplicate"] is True and again["result_ref"] == first["result_ref"]
    rc, out = run_cli(capsys, store, "harness-pending"); assert out["pending"] == []
    assert B.recover(w.s, ident)["edits"][0]["replace"]                                                                # the CLI-filed receipt is the result the source adopts
    rc, err = run_cli(capsys, store, "harness-supply", "inv-1", "--receipts", str(tmp_path / "missing.json")); assert rc == 2 and "error" in err
    w2 = World(tmp_path / "two", route="t3-codex", harness={"state_root": None}); c2, _ = w2.source_call()
    with pytest.raises(SW.Blocked): B.propose(w2.s, c2)
    two = tmp_path / "two" / "store"
    rc, err = run_cli(capsys, two, "harness-supersede", "inv-1", "--authority", "op", "--evidence", "T3 task cancelled and thread idle")                # a bare claim never retires a HOST_PENDING invocation
    assert rc == 2 and "not proven stopped" in err["error"] and B.status(w2.s, "inv-1")["state"] == "HOST_PENDING"
    pf = tmp_path / "t3proof.json"; pf.write_text(json.dumps(proof(w2.s, "inv-1")), encoding="utf-8")
    rc, sup = run_cli(capsys, two, "harness-supersede", "inv-1", "--authority", "op", "--evidence", "T3 task cancelled and thread idle", "--native-proof", str(pf))
    assert rc == 0 and sup["state"] == "SUPERSEDED" and sup["holds_released"] is False and "evidence only" in sup["note"]
    rc, out = run_cli(capsys, tmp_path / "two" / "store", "harness-pending"); assert out["pending"] == []


def test_harness_cli_reconcile_and_disk_release_through_the_existing_evidence_paths_and_ordinary_reconcile_flags(tmp_path, monkeypatch, capsys):
    J = crashed(tmp_path, monkeypatch); d = J.dead
    rc, err = run_cli(capsys, J.store, "reconcile", J.jid, "--step", "propose#1", "--redo")                           # the ordinary flags still parse; the gate answers with the exact next command
    assert rc == 2 and "does not prove it stopped" in err["error"] and "--authority" in err["error"]
    rc, out = run_cli(capsys, J.store, "harness-status", d["iid"]); assert rc == 0 and {h["rid"] for h in out["open_holds"]["model"]} == {d["lease"]} and {h["rid"] for h in out["open_holds"]["disk"]} == {d["disk"], J.job_disk()}
    rc, rec = run_cli(capsys, J.store, "harness-reconcile", d["lease"], "--authority", "op", "--evidence", "lms ps: model idle, queued 0")
    assert rc == 0 and rec["state"] == "SETTLED" and rec["completion_observed"] is True and rec["completion_evidence"]["authority"] == "op"
    rc, again = run_cli(capsys, J.store, "harness-reconcile", d["lease"], "--authority", "op", "--evidence", "again"); assert rc == 0 and again["state"] == "SETTLED"   # idempotent
    for rid in (d["disk"], J.job_disk()):
        rc, out = run_cli(capsys, J.store, "disk-release", rid, "--authority", "op", "--evidence", "writer tree verified stopped"); assert rc == 0 and out["state"] == "RELEASED"
    rc, err = run_cli(capsys, J.store, "reconcile", J.jid, "--step", "propose#1", "--redo", "--authority", "op", "--evidence", "native tree verified stopped")
    assert rc == 2 and "not proven stopped" in err["error"] and B.status(J.store, d["iid"])["state"] == "UNKNOWN"                    # settled holds + a claim are still not native exit proof
    pf = tmp_path / "proof.json"; pf.write_text(json.dumps(proof(J.store, d["iid"])), encoding="utf-8")
    rc, out = run_cli(capsys, J.store, "reconcile", J.jid, "--step", "propose#1", "--redo", "--authority", "op", "--evidence", "native tree verified stopped", "--native-proof", str(pf))
    assert rc == 0 and out["state"] == "QUEUED" and B.status(J.store, d["iid"])["state"] == "SUPERSEDED"
    rc, err = run_cli(capsys, J.store, "harness-reconcile", d["lease"], "--authority", " ", "--evidence", "x"); assert rc == 2


# ---------------------------------------------------------------------------------------------- HOST_PENDING: no local holds, so ONLY observed native proof can retire it
def t3_world(tmp):
    w = World(tmp, route="t3-codex", harness={"state_root": None}); call, ident = w.source_call()
    with pytest.raises(SW.Blocked): B.propose(w.s, call)
    return w, call, ident


def test_host_pending_with_empty_holds_and_bare_evidence_cannot_reenable_a_new_invocation(tmp_path):
    w, call, ident = t3_world(tmp_path)
    assert B.open_holds(w.s, ["inv-1"]) == {"model": [], "disk": [], "unreadable": []}                               # T3 owns no local hold: absence of holds proves nothing
    for kw in ({}, {"native_proof": "the T3 child is dead"}, {"native_proof": {"note": "cancelled"}}):
        with pytest.raises(ValueError, match="not proven stopped|refused"): B.supersede(w.s, "inv-1", authority="op", evidence="T3 task cancelled, thread idle", **kw)
    assert rec_of(w)["state"] == "HOST_PENDING" and len(B.pending_requests(w.s)) == 1
    w.new_invocation("inv-2"); call2, _ = w.source_call()
    with pytest.raises(SW.NeedsReconciliation, match="unresolved invocation"): B.propose(w.s, call2)                  # the operation guard still refuses a second T3 child
    assert rec_of(w, "inv-2") is None
    for bad, word in ((proof(w.s, "inv-1", native_request_digest="0" * 64), "native_request_digest"), (proof(w.s, "inv-1", n_request_digest_echo="1" * 64), "request_digest_echo"),
                      (proof(w.s, "inv-1", n_active_run_id="run-1"), "active_run_id"), (proof(w.s, "inv-1", n_terminal_state="in_progress"), "terminal_state"),
                      (proof(w.s, "inv-1", n_provider="claude"), "provider"), (proof(w.s, "inv-1", route="t3-claude"), "route"), (proof(w.s, "inv-1", n_cursor=None), "cursor")):
        with pytest.raises(ValueError, match=word): B.supersede(w.s, "inv-1", authority="op", evidence="T3 task cancelled", native_proof=bad)
    assert rec_of(w)["state"] == "HOST_PENDING"
    good = proof(w.s, "inv-1")
    rec = B.supersede(w.s, "inv-1", authority="op", evidence="T3 task cancelled, thread idle", native_proof=good)
    assert rec["state"] == "SUPERSEDED" and rec["native_proof_sha256"] == B._sha(B._canon(good)) and w.s.read_artifact(rec["native_proof_ref"])["proof"] == good
    with pytest.raises(SW.Blocked, match="host-callback request is pending"): B.propose(w.s, call2)                  # only now may the next invocation start
    assert rec_of(w, "inv-2")["state"] == "HOST_PENDING"


def test_host_proof_must_name_and_match_every_identity_the_bridge_already_holds(tmp_path):
    w, call, ident = t3_world(tmp_path)
    dl = deadline_of(w); rc = host_receipts(w, rec_of(w)["native_request_digest"])                                    # delegate task t1 / child th1
    assert B.supply_host_result(w.s, "inv-1", rc, clock=lambda: dl + 1)["late"] is True and rec_of(w)["late_host_receipts"]
    for over in ({"n_task_id": "t9"}, {"n_child_thread_id": "th9"}, {"n_task_id": None}, {"n_child_thread_id": None}):
        with pytest.raises(ValueError, match="contradicts or omits the host receipt"): B.supersede(w.s, "inv-1", authority="op", evidence="cancelled", native_proof=proof(w.s, "inv-1", **over))
    p = proof(w.s, "inv-1"); p["native"].pop("task_id"); p["native"].pop("child_thread_id"); p["native"]["session_id"] = "ses_other"                    # a different identity key cannot stand in for the known ones
    with pytest.raises(ValueError, match="contradicts or omits"): B.supersede(w.s, "inv-1", authority="op", evidence="cancelled", native_proof=p)
    assert B.supersede(w.s, "inv-1", authority="op", evidence="cancelled", native_proof=proof(w.s, "inv-1"))["state"] == "SUPERSEDED"
    w2, _, _ = t3_world(tmp_path / "amb"); dg = rec_of(w2)["native_request_digest"]; dl2 = deadline_of(w2)
    for tid in ("t1", "t2"): B.supply_host_result(w2.s, "inv-1", host_receipts(w2, dg, delegate={"task_id": tid}), clock=lambda: dl2 + 1)   # conflicting late receipts name two tasks
    with pytest.raises(ValueError, match="ambiguous"): B.supersede(w2.s, "inv-1", authority="op", evidence="cancelled", native_proof=proof(w2.s, "inv-1"))


def test_recovery_of_an_ontime_received_result_and_its_retirement_need_no_native_proof(tmp_path):
    w, call, ident = t3_world(tmp_path)
    dl = deadline_of(w); rc = host_receipts(w, rec_of(w)["native_request_digest"])
    assert B.supply_host_result(w.s, "inv-1", rc, clock=lambda: dl - 1)["accepted"] is True
    out = B.recover(w.s, ident, clock=lambda: dl + 500); assert out["edits"][0]["replace"] and out["origin"] == "host"                 # unaffected by the proof gate
    assert B.supersede(w.s, "inv-1", authority="op", evidence="operator discards the received result")["state"] == "SUPERSEDED"   # a durable result is already terminal evidence


def park(w):
    j = w.job(); j["lease"] = dict(j["lease"], owner=None); w.s.set(SW.JOB + w.jid, j)                                 # the producing caller no longer owns the job (parked / displaced)


def test_local_dispatched_needs_proof_even_when_the_dir_is_missing_and_the_job_is_parked_or_displaced(tmp_path):
    """Lease owner=None is not process death: a paused old caller can still create the route dir and launch after losing the job."""
    from test_harness_bridge import Runner, Crash
    w = World(tmp_path); call, ident = w.source_call()
    with pytest.raises(Crash): B.propose(w.s, call, runner=Runner(w, "crash_before_result"))                         # intent committed; the route never created its invocation dir
    assert not B._inv_dir(w.state_root, "inv-1").exists() and rec_of(w)["state"] == "DISPATCHED"
    for step in ("owned", "parked", "displaced"):
        if step == "parked": park(w)
        if step == "displaced": w.bump_generation("sw-B")
        with pytest.raises(ValueError, match="not proven stopped"): B.supersede(w.s, "inv-1", authority="op", evidence="Mind died before the route started")
        with pytest.raises(ValueError, match="not proven stopped"): B.supersede(w.s, "inv-1", authority="op", evidence="Mind died", native_proof="gone")
        assert rec_of(w)["state"] == "DISPATCHED"
    assert B.supersede(w.s, "inv-1", authority="op", evidence="old caller process verified exited", native_proof=proof(w.s, "inv-1"))["state"] == "SUPERSEDED"
    w2 = World(tmp_path / "two"); c2, _ = w2.source_call()                                                           # a finished route result.json is a durable terminal result: no proof needed
    with pytest.raises(Crash): B.propose(w2.s, c2, runner=Runner(w2, "crash_after_result"))
    assert B.supersede(w2.s, "inv-1", authority="op", evidence="operator discards a finished result")["state"] == "SUPERSEDED"


def test_source_redo_of_a_host_pending_step_needs_proof_and_reenables_only_with_it(tmp_path, monkeypatch):
    J = Job(tmp_path, monkeypatch, route="t3-codex"); j = J.run()
    assert j["state"] == "BLOCKED" and j["blocker"]["kind"] == "host"
    (iid,) = J.invs(); assert B.status(J.store, iid)["state"] == "HOST_PENDING"
    with pytest.raises(ValueError, match="does not prove it stopped"): SW.reconcile_step(J.store, J.jid, "propose#1", "redo")
    with pytest.raises(ValueError, match="not proven stopped"): SW.reconcile_step(J.store, J.jid, "propose#1", "redo", "op", "T3 task cancelled, thread idle")   # empty holds + bare evidence
    assert B.status(J.store, iid)["state"] == "HOST_PENDING" and J.job()["steps"]["propose#1"]["state"] != "REDO"
    out = SW.reconcile_step(J.store, J.jid, "propose#1", "redo", "op", "T3 task cancelled, thread idle", proof(J.store, iid))
    st = J.job()["steps"]["propose#1"]
    assert st["state"] == "REDO" and st["redo_gate"]["superseded"] == [iid] and [i["invocation_id"] for i in st["invocations"]] == [iid] and B.status(J.store, iid)["state"] == "SUPERSEDED"
    j2 = J.run(); assert len(J.invs()) == 2 and j2["blocker"]["kind"] == "host" and B.status(J.store, J.invs()[1])["state"] == "HOST_PENDING"           # a fresh T3 request, only after proof
