"""P03 bridge (source seam <-> harness adapter). Real Store, real source_workflow request/receipt helpers and the real HarnessRequest/check_result; the NATIVE runner is an injected fake that writes a
route-shaped result.json (no OpenCode, no model, no :1234, no T3, no processes). Run only through cohesive/p03-bridge-check.py (it holds a canonical <=64 MiB disk reservation)."""
import json, os, socket, subprocess, sys, time
from pathlib import Path
import pytest
from hive import disk_admission as DA
from hive import harness_adapter as HA
from hive import harness_bridge as B
from hive import resource_leases as RL
from hive import source_workflow as SW
from hive.storage import Fenced, Store

TARGET = "def add(a, b):\n    return a - b\n"
NEW = "def add(a, b):\n    return a + b\n"


class Crash(BaseException):
    """Simulated death of the replaceable Mind: not an Exception, so no bridge handler runs."""


@pytest.fixture(autouse=True)
def _fence_reset():
    tok = SW._FENCE.set(None)
    yield
    SW._FENCE.reset(tok)


class World:
    def __init__(self, tmp, *, route="opencode-local", target=TARGET, harness=None, jid="sj-bridge1"):
        self.tmp, self.jid, self.route = Path(tmp), jid, route
        self.s = Store(self.tmp / "store")
        self.jd = self.tmp / "job"; self.work = self.jd / "work"; self.work.mkdir(parents=True)
        (self.work / "target.py").write_bytes(target.encode()); (self.work / "api.py").write_text("API = 1\n")
        (self.work / "check.py").write_text("import target\nassert target.add(2, 3) == 5\nprint('CHECK OK')\n")
        self.state_root = str(self.tmp / "hstate")
        h = {"route": route, "state_root": self.state_root, "timeout_s": 600, "context_length": 32768, "max_out": 4096, "call_timeout_s": 180}
        h.update(harness or {})
        self.c = {"schema": SW.SCHEMA, "objective": "Fix add() in target.py so check.py passes; read api.py first.", "constraints": ["Do not change the checker."], "source_group": "g",
                  "repository": {"path": str(self.tmp / "repo"), "revision": "a" * 40}, "allowed_files": ["target.py"], "regions": [{"file": "target.py", "start": 1, "end": 2}],
                  "checks": [{"name": "chk", "argv": [sys.executable, "{work}/check.py"], "timeout_s": 30}], "limits": {"in": 4096, "out": 2048, "max_edits": 3}, "harness": h}
        self.cref = self.s.put_artifact(self.c)
        msgs = [{"role": "system", "content": SW.SYSTEM}, {"role": "user", "content": "OBJECTIVE: " + self.c["objective"] + "\nALLOWED FILES: target.py\n=== target.py (lines 1-2 of 2)\n    1| def add(a, b):\n    2|     return a - b\n"}]
        self.lim = {"in": 4096, "out": 2048}
        pref = self.s.put_artifact({"kind": "source_packet", "job_id": jid, "attempt": 1, "messages": msgs, "limits": self.lim, "sha256": SW._sha(SW._canon(msgs))})
        self.pk = {"packet_ref": pref, "limits": self.lim}
        op = f"{jid}/r1/propose#1"
        self.s.set(SW.JOB + jid, {"job_id": jid, "kind": "source", "state": "RUNNING", "contract_ref": self.cref, "requirement_revision": 1, "amendments": [], "desired_state": "RUNNING", "history": [],
                                  "usage": {"in": 0, "out": 0, "active_s": 0.0, "calls": 0}, "lease": {"owner": "sw-A", "pid": os.getpid(), "token": None, "generation": 1}, "heartbeat_at": time.time(),
                                  "work_lease": {"expires_at": time.time() + 600}, "steps": {"propose#1": {"op_key": f"{jid}:propose#1:1", "operation_id": op, "tries": 1, "state": "STARTED", "outbox_state": "DISPATCHED",
                                  "invocations": [{"invocation_id": "inv-1", "op_key": f"{jid}:propose#1:1", "generation": 1, "requirement_revision": 1, "started_unix": time.time()}]}}})
        self.set_fence()

    def job(self): return self.s.get(SW.JOB + self.jid)

    def set_fence(self):
        j = self.job(); SW._FENCE.set({"jid": self.jid, "owner": j["lease"]["owner"], "generation": j["lease"]["generation"], "requirement_revision": j["requirement_revision"]})

    def bump_generation(self, owner="sw-B"):
        j = self.job(); j["lease"] = dict(j["lease"], owner=owner, generation=j["lease"]["generation"] + 1); self.s.set(SW.JOB + self.jid, j)

    def amend(self):
        j = self.job(); j["requirement_revision"] += 1; self.s.set(SW.JOB + self.jid, j)

    def new_invocation(self, iid):
        j = self.job(); st = j["steps"]["propose#1"]; st["invocations"].append({"invocation_id": iid, "op_key": st["op_key"], "generation": j["lease"]["generation"], "requirement_revision": 1, "started_unix": time.time()}); st["tries"] += 1
        self.s.set(SW.JOB + self.jid, j)

    def source_call(self):
        """Exactly what source_workflow._propose sends: the real _invocation/_harness_request + the digest it adds."""
        pkt = self.s.read_artifact(self.pk["packet_ref"]); ident = SW._invocation(self.s, self.jid, "propose#1", pkt, self.lim)
        req = SW._harness_request(self.s, self.jid, self.c, self.jd, 1, "op", self.pk, ident); hd = SW._sha(SW._canon(req))
        return dict(req, harness_request_digest=hd), dict(ident, harness_request_digest=hd)


class Runner:
    def __init__(self, w, mode="ok", usage=None, status="OK", new=NEW, during=None, raises=None, lease_ids=None):
        self.w, self.mode, self.usage, self.status, self.new, self.during, self.raises, self.calls, self.seen = w, mode, usage, status, new, during, raises, [], []
        self.lease_ids = lease_ids

    def __call__(self, ha, *, source_dir, resume_session=None):
        self.calls.append(ha.invocation_id)
        rec = self.w.s.get(B.INV + ha.invocation_id); self.seen.append(rec)          # the durable intent must already exist when the native effect starts
        if self.during: self.during()
        if self.raises: raise self.raises
        inv = B._inv_dir(self.w.state_root, ha.invocation_id)
        if self.mode == "crash_before_result": raise Crash()
        base = {"target.py": (Path(source_dir) / "target.py").read_bytes().decode()}
        ok = self.status == "OK"
        usage = self.usage if self.usage is not None else {"coverage": "complete", "in": 1200, "out": 300, "calls": 4, "known_in": 1200, "known_out": 300, "authoritative": "gateway", "semantics": "gateway_sum",
                                                          "harness_native": {"in": 1100, "out": 310, "added_to_gateway": False}, "double_counted": False}
        res = HA.build_result(ha, status=self.status, native={"session_id": "ses_1", "turn": 3, "exit": 0, "tools": ["read", "edit", "bash"]},
                              edits=HA.edits_from_changes(base, {"target.py": self.new}) if ok else None, patch=None, resulting=HA.resulting_hash({"target.py": self.new}, ha.allowed_files) if ok else None, usage=usage,
                              actual={"provider_label_original": "lmstudio", "requested_model": HA.MODEL_ID, "response_models": ["openai/gpt-oss-20b"], "provider_request_ids": ["chatcmpl-1"], "lease_ids": list(self.lease_ids or [])},
                              output_refs=[str(inv / "events.jsonl")], check_refs=[{"tool": "bash", "status": "completed"}], cursor=7, started=time.time() - 2)
        inv.mkdir(parents=True, exist_ok=True); (inv / "result.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
        if self.mode == "crash_after_result": raise Crash()
        return res


def rec_of(w, iid="inv-1"): return B.status(w.s, iid)
def evs(w): return [e["event_type"] for e in w.s.events_after(w.jid)]


# ---------------------------------------------------------------------------------------------- identity, shape, source acceptance
def test_canon_matches_source_and_request_identity_is_preserved_and_accepted_by_source_receipt(tmp_path):
    assert B._canon({"b": [1, "é"], "a": 1}) == SW._canon({"b": [1, "é"], "a": 1}) and B._sha("x") == SW._sha("x")
    w = World(tmp_path); call, ident = w.source_call(); r = Runner(w)
    out = B.propose(w.s, call, runner=r)
    assert r.calls == ["inv-1"] and r.seen[0]["state"] == "DISPATCHED" and r.seen[0]["request_ref"]            # intent + immutable request existed BEFORE the native effect
    assert (out["invocation_id"], out["operation_id"]) == ("inv-1", call["operation_id"]) and out["source_request_digest"] == ident["source_request_digest"] and out["harness_request_digest"] == call["harness_request_digest"]
    assert out["native_request_digest"] not in (out["source_request_digest"], out["harness_request_digest"])        # three SEPARATE digests
    assert (out["requirement_revision"], out["requirement_revision_harness"]) == (1, "r1") and rec_of(w)["fence"] == {"owner": "sw-A", "generation": 1, "requirement_revision": 1}
    assert out["usage"] == dict(out["usage"], **{"in": 1200, "out": 300, "coverage": "complete"}) and out["native"]["turn_id"] == "ses_1:3" and out["native"]["cursor"] == 7 and out["model"] == "openai/gpt-oss-20b" and out["finish"] == "stop"
    art = w.s.read_artifact(rec_of(w)["request_ref"]); text = w.s.read_artifact(art["packet_text_ref"])["text"]
    assert HA.sha(text) == art["native_request"]["packet_digest"] == art["packet_text_sha256"] and art["source_tree_hash"] == art["native_request"]["source_tree_hash"]
    assert SW.SYSTEM not in text and "ONE JSON object" not in text and "./check.py" in text and "{work}" not in text and "api.py" in text and "Editable files" in text and "OBJECTIVE:" in text
    rc = SW._harness_receipt(w.s, w.jid, 1, ident, out)                                                        # the real source receipt path accepts the raw shape
    assert rc["edits"] == out["edits"] and rc["invocation_id"] == "inv-1" and w.job()["usage"]["in"] == 1200 and w.job()["usage"]["calls"] == 4 and w.job()["usage"]["harness_invocations"] == 1
    assert rec_of(w)["state"] == "RESULT_RECORDED" and "harness.intent" in evs(w) and "harness.result_recorded" in evs(w)
    assert B.check_commands(w.c) == [subprocess.list2cmdline([sys.executable, "./check.py"])]
    with pytest.raises(SW.Blocked): B.check_commands(dict(w.c, checks=[dict(w.c["checks"][0], cwd="sub")]))


def test_same_invocation_is_never_dispatched_twice(tmp_path):
    w = World(tmp_path); call, _ = w.source_call(); r = Runner(w)
    first = B.propose(w.s, call, runner=r); again = B.propose(w.s, call, runner=r)
    assert r.calls == ["inv-1"] and again["result_ref"] == first["result_ref"] and again["recovered"] is True


# ---------------------------------------------------------------------------------------------- crash after result, before acknowledgement
def test_crash_after_route_result_recovers_exact_invocation_under_fresh_generation_without_new_run(tmp_path):
    w = World(tmp_path); call, ident = w.source_call(); r = Runner(w, "crash_after_result")
    with pytest.raises(Crash): B.propose(w.s, call, runner=r)
    assert rec_of(w)["state"] == "DISPATCHED" and rec_of(w)["result_ref"] is None
    w.bump_generation(); w.set_fence()                                                                          # a fresh Mind claims a new generation
    out = B.recover(w.s, ident)
    assert r.calls == ["inv-1"] and out["recovered"] is True and out["origin"] == "route_output" and out["invocation_id"] == "inv-1" and out["edits"][0]["replace"] == NEW
    rec = rec_of(w); frozen = (rec["result_ref"], rec["result_digest"])
    assert rec["state"] == "RESULT_RECORDED" and [(x["from_generation"], x["to_generation"]) for x in rec["reattachments"]] == [(1, 2)] and "harness.reattached" in evs(w)
    again = B.recover(w.s, ident); rec2 = rec_of(w)
    assert (rec2["result_ref"], rec2["result_digest"]) == frozen and len(rec2["reattachments"]) == 1 and again["usage"] == out["usage"] and again["book_once_key"] == out["book_once_key"] == "inv-1"
    assert B.propose(w.s, call, runner=r)["result_ref"] == frozen[0] and r.calls == ["inv-1"]                    # even the original call can never re-run it
    assert w.s.read_artifact(frozen[0])["result"]["request_digest"] == rec["native_request_digest"]            # original native result stays immutable and bound to its request
    assert w.job()["usage"]["in"] == 0                                                                           # the bridge books nothing: the source receipt path is the only booker


@pytest.mark.parametrize("tamper", ["edit", "request_digest", "invocation", "revision"])
def test_tampered_or_foreign_durable_result_is_refused_and_not_rerun(tmp_path, tamper):
    w = World(tmp_path); call, ident = w.source_call(); r = Runner(w, "crash_after_result")
    with pytest.raises(Crash): B.propose(w.s, call, runner=r)
    p = Path(rec_of(w)["result_path"]); res = json.loads(p.read_text())
    if tamper == "edit": res["edits"][0]["replace"] = "def add(a, b):\n    return 42\n"           # resulting_hash no longer matches
    elif tamper == "request_digest": res["request_digest"] = "1" * 64
    elif tamper == "invocation": res["invocation_id"] = "inv-OTHER"
    else: res["requirement_revision"] = "r9"
    p.write_text(json.dumps(res))
    with pytest.raises(SW.NeedsReconciliation): B.recover(w.s, ident)
    assert rec_of(w)["state"] == "INVALID" and rec_of(w)["evidence_result_ref"] and r.calls == ["inv-1"]
    with pytest.raises(SW.NeedsReconciliation): B.recover(w.s, ident)


def test_lost_result_is_needs_reconciliation_never_redispatched(tmp_path):
    w = World(tmp_path); call, ident = w.source_call(); r = Runner(w, "crash_before_result")
    with pytest.raises(Crash): B.propose(w.s, call, runner=r)
    for _ in range(2):
        with pytest.raises(SW.NeedsReconciliation, match="not dispatched again"): B.recover(w.s, ident)
    with pytest.raises(SW.NeedsReconciliation): B.propose(w.s, call, runner=r)                                   # a retry of the same call is also refused
    assert r.calls == ["inv-1"] and rec_of(w)["state"] == "DISPATCHED" and "harness.lost_result" in evs(w)
    assert B.recover(w.s, dict(ident, invocation_id="inv-never")) is None                                         # no intent at all = provably undispatched


# ---------------------------------------------------------------------------------------------- digests / identity binding
def test_source_and_full_digest_mismatches_block_before_any_intent(tmp_path):
    w = World(tmp_path); call, ident = w.source_call(); r = Runner(w)
    bad_src = dict(call, source_request_digest="0" * 64); bad_src.pop("harness_request_digest")
    bad_src["harness_request_digest"] = SW._sha(SW._canon({k: v for k, v in bad_src.items()}))                 # consistent full digest over a body whose source digest is not the packet's
    with pytest.raises(SW.Blocked, match="source_request_digest"): B.propose(w.s, bad_src, runner=r)
    with pytest.raises(SW.Blocked, match="harness_request_digest"): B.propose(w.s, dict(call, harness_request_digest="2" * 64), runner=r)
    with pytest.raises(SW.Blocked, match="malformed"): B.propose(w.s, dict(call, invocation_id=call["operation_id"]), runner=r)
    assert r.calls == [] and rec_of(w) is None and "harness.intent" not in evs(w)
    ok = B.propose(w.s, call, runner=r)
    for k in ("source_request_digest", "harness_request_digest", "operation_id"):                                 # recovery refuses another same-text call's identity
        with pytest.raises(SW.NeedsReconciliation, match="mismatch"): B.recover(w.s, dict(ident, **{k: "f" * 64 if k.endswith("digest") else "other"}))
    assert ok["source_request_digest"] != ok["native_request_digest"]


def test_request_must_equal_canonical_contract_not_its_own_copy(tmp_path):
    w = World(tmp_path); call, _ = w.source_call(); r = Runner(w)
    forged = dict(call, harness=dict(call["harness"], state_root=str(tmp_path / "elsewhere"))); forged["harness_request_digest"] = SW._sha(SW._canon({k: v for k, v in forged.items() if k != "harness_request_digest"}))
    with pytest.raises(SW.Blocked, match="canonical source contract"): B.propose(w.s, forged, runner=r)
    assert r.calls == [] and rec_of(w) is None


# ---------------------------------------------------------------------------------------------- fences: displaced generation, amendments
def test_displaced_generation_before_dispatch_changes_nothing(tmp_path):
    w = World(tmp_path); call, _ = w.source_call(); r = Runner(w); w.bump_generation()
    with pytest.raises(Fenced): B.propose(w.s, call, runner=r)
    assert r.calls == [] and rec_of(w) is None


def test_generation_displaced_during_run_records_result_and_fresh_generation_adopts_it(tmp_path):
    w = World(tmp_path); call, ident = w.source_call(); r = Runner(w, during=w.bump_generation)
    with pytest.raises(Fenced, match="adoptable"): B.propose(w.s, call, runner=r)                                # the old owner may not return it to the source
    rec = rec_of(w); assert rec["state"] == "RESULT_RECORDED" and "harness.completed_displaced" in evs(w)
    w.set_fence(); old = SW._FENCE.get()
    stale = dict(old, generation=1)
    SW._FENCE.set(stale)
    with pytest.raises(Fenced): B.recover(w.s, ident)                                                            # a STALE caller cannot adopt
    w.set_fence(); out = B.recover(w.s, ident)
    assert out["recovered"] and out["invocation_id"] == "inv-1" and r.calls == ["inv-1"] and rec_of(w)["reattachments"][0]["to_generation"] == 2 and rec_of(w)["result_ref"] == rec["result_ref"]


def test_amendment_rejected_before_dispatch_and_late_after_dispatch(tmp_path):
    w = World(tmp_path); call, ident = w.source_call(); r = Runner(w); w.amend()
    with pytest.raises(Fenced): B.propose(w.s, call, runner=r)                                                   # source fence compares the ORIGINAL int revision
    assert r.calls == [] and rec_of(w) is None
    w2 = World(tmp_path / "second"); call2, ident2 = w2.source_call(); r2 = Runner(w2, during=w2.amend)
    with pytest.raises(Fenced, match="late evidence"): B.propose(w2.s, call2, runner=r2)
    rec = rec_of(w2); assert rec["state"] == "LATE" and rec["result_ref"] and "harness.late_result" in evs(w2)
    assert w2.s.read_artifact(rec["result_ref"])["result"]["requirement_revision"] == "r1"                      # evidence keeps its producing revision
    w2.set_fence()
    with pytest.raises(SW.NeedsReconciliation): B.recover(w2.s, ident2)


# ---------------------------------------------------------------------------------------------- same-operation attempts
def test_same_operation_second_invocation_needs_supersede_and_never_reuses_results(tmp_path):
    w = World(tmp_path); call, ident = w.source_call(); r1 = Runner(w, "crash_after_result")
    with pytest.raises(Crash): B.propose(w.s, call, runner=r1)
    w.new_invocation("inv-2"); call2, ident2 = w.source_call(); r2 = Runner(w)
    assert call2["operation_id"] == call["operation_id"] and call2["invocation_id"] == "inv-2"
    with pytest.raises(SW.NeedsReconciliation, match="unresolved invocation"): B.propose(w.s, call2, runner=r2)
    assert r2.calls == [] and rec_of(w, "inv-2") is None
    with pytest.raises(ValueError): B.supersede(w.s, "inv-1", authority="", evidence="")
    B.supersede(w.s, "inv-1", authority="overseer", evidence="native tree gone, proxy ledger closed")
    out = B.propose(w.s, call2, runner=r2)
    assert r2.calls == ["inv-2"] and out["invocation_id"] == "inv-2" and out["operation_id"] == call["operation_id"] and out["native_request_digest"] != rec_of(w, "inv-1")["native_request_digest"]
    assert B.status(w.s, "inv-2")["origin"] == "bridge" and B.status(w.s, "inv-2")["result_ref"] != rec_of(w, "inv-1")["result_ref"]
    with pytest.raises(SW.NeedsReconciliation, match="SUPERSEDED"): B.recover(w.s, dict(ident, invocation_id="inv-1"))
    assert json.loads(Path(rec_of(w, "inv-1")["result_path"]).read_text())["invocation_id"] == "inv-1"            # the earlier native output is untouched


def test_runner_failures_classified_refused_only_when_provably_no_effect(tmp_path):
    w = World(tmp_path); call, ident = w.source_call()
    with pytest.raises(SW.Blocked, match="before any model or native effect"): B.propose(w.s, call, runner=Runner(w, raises=HA.RequestInvalid("isolation proof failed")))
    assert rec_of(w)["state"] == "REFUSED" and B.recover(w.s, ident) is None                                      # safe to retry under a fresh invocation
    w.new_invocation("inv-2"); call2, ident2 = w.source_call()
    with pytest.raises(SW.NeedsReconciliation, match="may have run"): B.propose(w.s, call2, runner=Runner(w, raises=RuntimeError("boom")))
    assert rec_of(w, "inv-2")["state"] == "UNKNOWN"
    with pytest.raises(SW.NeedsReconciliation): B.recover(w.s, ident2)


# ---------------------------------------------------------------------------------------------- T3 host callback
def host_receipts(w, ha_digest, **kw):
    fj = {"request_digest": ha_digest, "files": {"target.py": NEW}, "summary": "fixed"}
    d = {"task_id": "t1", "child_thread_id": "th1", "provider": "codex", "model": "gpt-5-codex"}; d.update(kw.get("delegate", {}))
    return {"delegate": d, "read": {"child_thread_id": "th1", "final_json": kw.get("final_json", fj), "turn": 2, "event_cursor": 9, "usage": {"input": 10, "output": 5}, "usage_semantics": "t3_thread"}, "control": []}


def test_t3_route_persists_host_request_and_accepts_only_validated_receipts(tmp_path, monkeypatch):
    w = World(tmp_path, route="t3-codex", harness={"state_root": None}); call, ident = w.source_call()
    def no_spawn(*a, **k): raise AssertionError("the bridge must never launch a process for a T3-owned route")
    monkeypatch.setattr(subprocess, "Popen", no_spawn); monkeypatch.setattr(subprocess, "run", no_spawn)
    def no_runner(*a, **k): raise AssertionError("a host-owned route has no in-process runner")
    with pytest.raises(SW.Blocked, match="host-callback request is pending") as ei: B.propose(w.s, call, runner=no_runner)
    assert ei.value.kind == "host"
    (p,) = B.pending_requests(w.s)
    assert p["invocation_id"] == "inv-1" and p["host_request"]["provider"] == "codex" and p["host_request"]["execution_owner"] == "t3" and p["host_request"]["request_digest"] == p["native_request_digest"]
    assert "request_digest" in p["host_request"]["brief"] or p["native_request_digest"] in p["host_request"]["brief"]
    with pytest.raises(SW.NeedsReconciliation, match="host callback"): B.recover(w.s, ident)
    with pytest.raises(HA.HostCallbackRequired): B.supply_host_result(w.s, "inv-1", {})
    assert rec_of(w)["state"] == "HOST_PENDING" and rec_of(w)["result_ref"] is None
    bad = B.supply_host_result(w.s, "inv-1", host_receipts(w, "0" * 64, final_json={"request_digest": "0" * 64, "files": {"target.py": NEW}}))
    assert bad["accepted"] is True and B.status(w.s, "inv-1")["result_status"] == "FAILED"                      # recorded honestly as FAILED (digest not echoed), not applied
    out = B.recover(w.s, ident)
    assert out["finish"] == "failed" and out["edits"] is None and "did not echo" in out["diagnostic"] and out["usage"]["in"] is None


def test_t3_good_supply_duplicate_conflict_and_stale_callbacks(tmp_path):
    w = World(tmp_path, route="t3-codex", harness={"state_root": None}); call, ident = w.source_call()
    with pytest.raises(SW.Blocked): B.propose(w.s, call)
    dg = rec_of(w)["native_request_digest"]; rc = host_receipts(w, dg)
    ok = B.supply_host_result(w.s, "inv-1", rc)
    assert ok["accepted"] and B.pending_requests(w.s) == []
    out = B.recover(w.s, ident)
    assert out["edits"][0]["replace"] == NEW and out["origin"] == "host" and out["model"] == "gpt-5-codex" and out["provider"] == "codex" and out["native"]["session_id"] == "th1" and out["native"]["turn"] == 2
    assert out["usage"]["in"] is None and out["usage"]["coverage"] == "unknown" and out["usage"]["t3_reported"] == {"input": 10, "output": 5}   # foreign usage is evidence, not booked local usage
    assert B.supply_host_result(w.s, "inv-1", rc) == dict(B.supply_host_result(w.s, "inv-1", rc), accepted=True, duplicate=True)
    other = B.supply_host_result(w.s, "inv-1", host_receipts(w, dg, delegate={"task_id": "t2"}))
    assert other["accepted"] is False and "immutable" in other["reason"] and B.status(w.s, "inv-1")["result_ref"] == ok["result_ref"]
    w2 = World(tmp_path / "stale", route="t3-codex", harness={"state_root": None}); c2, _ = w2.source_call()
    with pytest.raises(SW.Blocked): B.propose(w2.s, c2)
    w2.amend()
    stale = B.supply_host_result(w2.s, "inv-1", host_receipts(w2, B.status(w2.s, "inv-1")["native_request_digest"]))
    assert stale["accepted"] is False and "stale" in stale["reason"] and B.status(w2.s, "inv-1")["result_ref"] is None and "harness.stale_host_callback" in evs(w2)


# ---------------------------------------------------------------------------------------------- usage honesty / no double accounting
def test_unknown_usage_stays_unknown_and_zero_calls_are_proven_zero(tmp_path):
    w = World(tmp_path); call, ident = w.source_call()
    part = {"coverage": "partial", "in": None, "out": None, "calls": 3, "known_in": 900, "known_out": 10, "authoritative": "gateway", "unknown_calls": 1}
    out = B.propose(w.s, call, runner=Runner(w, usage=part))
    assert out["usage"]["in"] is None and out["usage"]["out"] is None and out["usage"]["coverage"] == "partial" and out["usage"]["known_in"] == 900
    SW._harness_receipt(w.s, w.jid, 1, ident, out)
    j = w.job(); assert j["usage"]["in"] == 0 and j["usage"]["out"] == 0 and j["usage"]["unknown"][0]["dimensions"] == ["in", "out"]   # measured-partial is never promoted to complete
    w2 = World(tmp_path / "zero"); c2, _ = w2.source_call()
    z = B.propose(w2.s, c2, runner=Runner(w2, status="NO_CHANGE", usage={"coverage": "none", "in": None, "out": None, "calls": 0}))
    assert z["usage"]["in"] == 0 and z["usage"]["coverage"] == "complete" and z["edits"] is None and z["diagnostic"] == "harness made no change" and z["finish"] == "stop"
    w3 = World(tmp_path / "frozen"); c3, _ = w3.source_call()
    with pytest.raises(SW.NeedsReconciliation, match="UNKNOWN"): B.propose(w3.s, c3, runner=Runner(w3, status="UNKNOWN", usage={"coverage": "none", "calls": 0, "frozen": True}))
    assert B.status(w3.s, "inv-1")["state"] == "UNKNOWN" and B.status(w3.s, "inv-1")["result_ref"]
    with pytest.raises(SW.NeedsReconciliation): B.recover(w3.s, dict(ident, invocation_id="inv-1", operation_id=c3["operation_id"], source_request_digest=c3["source_request_digest"], harness_request_digest=c3["harness_request_digest"]))


def test_gateway_and_native_usage_are_not_summed_and_replays_book_nothing(tmp_path):
    w = World(tmp_path); call, ident = w.source_call(); r = Runner(w, "crash_after_result")
    with pytest.raises(Crash): B.propose(w.s, call, runner=r)
    w.bump_generation(); w.set_fence(); before = w.job()["usage"]
    a, b = B.recover(w.s, ident), B.recover(w.s, ident)
    assert a["usage"] == b["usage"] and a["usage"]["in"] == 1200 and a["ha_result"]["usage"]["harness_native"]["in"] == 1100 and a["usage"]["added_to_gateway"] is False
    assert w.job()["usage"] == before and a["book_once_key"] == b["book_once_key"] == ident["invocation_id"]


def test_crlf_native_vs_source_planned_hash_are_labelled_separately(tmp_path):
    w = World(tmp_path, target=TARGET.replace("\n", "\r\n")); call, _ = w.source_call()
    out = B.propose(w.s, call, runner=Runner(w, new=NEW))                                                          # the native output is LF-only
    pv = out["source_plan_preview"]
    assert pv["available"] and pv["differs_from_native"] is True and "NOT the delivered source hash" in pv["note"] and out["native_resulting_hash"] and pv["planned_sha256"] != pv["native_sha256"]
    w2 = World(tmp_path / "lf"); c2, _ = w2.source_call()
    assert B.propose(w2.s, c2, runner=Runner(w2))["source_plan_preview"]["differs_from_native"] is False


# ---------------------------------------------------------------------------------------------- real boundary missing -> concrete refusal, no intent, no AttributeError
def closed_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def test_default_route_missing_boundaries_become_blocked_with_no_intent(tmp_path, monkeypatch):
    cases = []
    w = World(tmp_path / "a", harness={"state_root": None}); cases.append((w, "state_root", None))
    w = World(tmp_path / "b", harness={"exe": "C:/nowhere/opencode.cmd"}); cases.append((w, "executable", None))
    w = World(tmp_path / "c", harness={"exe": sys.executable, "upstream": ["127.0.0.1", closed_port()]}); cases.append((w, "not reachable", None))
    for w, word, _ in cases:
        call, _ = w.source_call()
        with pytest.raises(SW.Blocked, match=word) as ei: B.propose(w.s, call)
        assert ei.value.next_action and rec_of(w) is None
    w = World(tmp_path / "d", harness={"exe": sys.executable}); call, _ = w.source_call()
    monkeypatch.delattr(RL, "reserve_harness", raising=False)
    with pytest.raises(SW.Blocked, match="reserve_harness") as ei: B.propose(w.s, call)
    assert ei.value.kind == "resource" and rec_of(w) is None


def test_missing_sdk_is_refused_before_native_intent(tmp_path, monkeypatch):
    monkeypatch.delenv("HIVE_LMSTUDIO_SDK_ROOT", raising=False)
    w = World(tmp_path, harness={"exe": sys.executable})
    call, _ = w.source_call()
    with pytest.raises(SW.Blocked, match="capture bridge"):
        B.propose(w.s, call, probe=lambda *_: True)
    assert rec_of(w) is None


# ---------------------------------------------------------------------------------------------- review 2: known refusals before any effect
def real_disk_refusal(tmp):
    """A REAL disk_admission.DiskRefused from the real admission code (no fabricated exception)."""
    try: HA.reserve_disk(tmp / "acct", "never", tmp / "inv", workspace_bytes=10 ** 15, fixture=True, store_path=str(tmp / "acct"))
    except DA.DiskRefused as e: return e
    raise AssertionError("an impossible demand must be refused")


def test_actual_disk_refusal_before_effect_is_refused_reraised_with_wake_and_a_fresh_invocation_may_run(tmp_path):
    w = World(tmp_path); call, ident = w.source_call(); refusal = real_disk_refusal(tmp_path)
    r1 = Runner(w, raises=refusal)
    with pytest.raises(DA.DiskRefused) as ei: B.propose(w.s, call, runner=r1)
    assert ei.value is refusal and ei.value.wake["need_free_bytes"] > ei.value.wake["free_bytes"] and "volume" in ei.value.wake
    rec = rec_of(w); assert rec["state"] == "REFUSED" and "harness.refused_before_effect" in evs(w) and rec["result_ref"] is None
    assert B.recover(w.s, ident) is None                                                                          # no durable effect: the source may run it again
    w.new_invocation("inv-2"); call2, _ = w.source_call(); r2 = Runner(w)
    out = B.propose(w.s, call2, runner=r2)                                                                        # a REFUSED invocation never blocks the operation
    assert r2.calls == ["inv-2"] and out["invocation_id"] == "inv-2" and B.status(w.s, "inv-1")["state"] == "REFUSED"


def test_other_known_resource_refusal_before_effect_is_refused_but_not_after_native_start_or_for_arbitrary_errors(tmp_path):
    w = World(tmp_path); call, ident = w.source_call()
    with pytest.raises(SW.Blocked, match="before any model or native effect"): B.propose(w.s, call, runner=Runner(w, raises=RL.Refused("another lease is live")))
    assert rec_of(w)["state"] == "REFUSED" and B.recover(w.s, ident) is None
    w.new_invocation("inv-2"); call2, ident2 = w.source_call()
    def started():                                                                                                # the native run wrote evidence before the refusal surfaced
        d = B._inv_dir(w.state_root, "inv-2"); d.mkdir(parents=True, exist_ok=True); (d / "events.jsonl").write_text("{}")
    with pytest.raises(SW.NeedsReconciliation, match="may have run"): B.propose(w.s, call2, runner=Runner(w, raises=real_disk_refusal(tmp_path), during=started))
    assert rec_of(w, "inv-2")["state"] == "UNKNOWN"                                                               # post-start is never called safe: UNKNOWN, no replay
    w.new_invocation("inv-3"); call3, _ = w.source_call()
    with pytest.raises(SW.NeedsReconciliation): B.propose(w.s, call3, runner=Runner(w))                           # and it blocks any further invocation of the operation
    w2 = World(tmp_path / "arb"); c2, _ = w2.source_call()
    with pytest.raises(SW.NeedsReconciliation, match="may have run"): B.propose(w2.s, c2, runner=Runner(w2, raises=ValueError("arbitrary")))
    assert rec_of(w2)["state"] == "UNKNOWN"


# ---------------------------------------------------------------------------------------------- review 6: late host callbacks
def deadline_of(w, iid="inv-1"): return w.s.read_artifact(rec_of(w, iid)["request_ref"])["native_request"]["deadline_ts"]


def test_late_host_callback_is_evidence_only_but_an_ontime_result_stays_valid_and_recoverable_after_the_deadline(tmp_path):
    w = World(tmp_path, route="t3-codex", harness={"state_root": None}); call, ident = w.source_call()
    with pytest.raises(SW.Blocked): B.propose(w.s, call)
    dg, dl = rec_of(w)["native_request_digest"], deadline_of(w); rc = host_receipts(w, dg)
    late = B.supply_host_result(w.s, "inv-1", rc, clock=lambda: dl + 1)
    assert late["accepted"] is False and late["late"] is True and "late" in late["reason"] and late["result_ref"] is None and "harness.late_host_callback" in evs(w)
    assert w.s.read_artifact(late["receipts_ref"])["receipts"] == rc                                               # the late receipt itself is retained as evidence
    rec = rec_of(w); assert rec["state"] == "HOST_PENDING" and rec["result_ref"] is None and len(B.pending_requests(w.s)) == 1   # nothing adopted, still addressable by supersede
    with pytest.raises(SW.NeedsReconciliation, match="host callback"): B.recover(w.s, ident, clock=lambda: dl + 1)
    ok = B.supply_host_result(w.s, "inv-1", rc, clock=lambda: dl - 5)                                              # the same receipts ON TIME are accepted
    assert ok["accepted"] is True and rec_of(w)["state"] == "RESULT_RECORDED"
    after = B.supply_host_result(w.s, "inv-1", rc, clock=lambda: dl + 100)                                         # duplicate after the deadline: original stays valid
    assert after["accepted"] is True and after["duplicate"] is True and after["result_ref"] == ok["result_ref"]
    other = B.supply_host_result(w.s, "inv-1", host_receipts(w, dg, delegate={"task_id": "t2"}), clock=lambda: dl + 100)
    assert other["accepted"] is False and "immutable" in other["reason"]
    out = B.recover(w.s, ident, clock=lambda: dl + 1000)                                                          # recovery of a durably received on-time result ignores the clock
    assert out["edits"][0]["replace"] == NEW and out["origin"] == "host" and out["recovered"] is True


# ---------------------------------------------------------------------------------------------- review 10: provenance lifted into the bridge shape
RESIDENT = {"modelKey": HA.MODEL_ID, "context_length": 32768, "parallel": 4, "config_sha256": "cfg-fixture", "identity_sha256": "instance-fixture"}


def test_lease_ids_and_resident_identity_are_lifted_from_the_exact_ledger_leases(tmp_path, monkeypatch):
    monkeypatch.setattr(RL, "_harness_snapshot", lambda model_id, fixture=False, **kw: dict(RESIDENT))
    w = World(tmp_path); call, ident = w.source_call()
    RL.status(w.s, fixture=True); RL.grant(w.s, active_s=1000, in_tokens=100000, out_tokens=100000, authority="test", basis="fixture headroom", fixture=True)
    lease = RL.reserve_harness(w.s, "harness:inv-1:1", 100, 50, 30, model_id=HA.MODEL_ID, context_length=32768, invocation_id="inv-1", fixture=True)
    RL.settle_harness(w.s, lease["rid"], 100, 50, 1, completion_observed=True, outcome="ok")
    out = B.propose(w.s, call, runner=Runner(w, lease_ids=[lease["rid"]]))
    assert out["lease_ids"] == [lease["rid"]] and out["resident_identity_sha256"] == ["instance-fixture"]
    (row,) = out["leases"]; assert row["found"] and row["state"] == "SETTLED" and row["resident_config_sha256"] == "cfg-fixture" and row["invocation_id"] == "inv-1" and row["op_key"] == "harness:inv-1:1"
    rc = SW._harness_receipt(w.s, w.jid, 1, ident, out)
    assert rc["lease_ids"] == [lease["rid"]] and rc["resident_identity_sha256"] == ["instance-fixture"] and rc["lease"] is None
    assert B.lease_facts(w.s, ["rf-doesnotexist"])[0]["found"] is False and B.lease_facts(w.s, []) == [] and B.lease_facts(w.s, None) == []


def test_fixture_and_t3_results_without_leases_have_empty_provenance_not_a_keyerror(tmp_path):
    w = World(tmp_path); call, _ = w.source_call(); out = B.propose(w.s, call, runner=Runner(w))
    assert out["lease_ids"] == [] and out["leases"] == [] and out["resident_identity_sha256"] == []
    w2 = World(tmp_path / "t3", route="t3-codex", harness={"state_root": None}); c2, i2 = w2.source_call()
    with pytest.raises(SW.Blocked): B.propose(w2.s, c2)
    B.supply_host_result(w2.s, "inv-1", host_receipts(w2, rec_of(w2)["native_request_digest"]))
    t3 = B.recover(w2.s, i2); assert t3["lease_ids"] == [] and t3["resident_identity_sha256"] == []


@pytest.mark.skipif(os.name != "nt", reason="native Windows command rendering")
def test_staged_check_preserves_environment_arguments_and_exit_without_shell_interpretation(tmp_path):
    check = tmp_path / "env check.py"
    check.write_text("import json,os,sys\nprint(json.dumps([os.environ['P09_VALUE'], sys.argv[1], sys.dont_write_bytecode]))\nraise SystemExit(7)\n")
    value = 'quoted " value & echo should-not-run | > %TEMP%'
    c = {"checks": [{"name": "env", "argv": [sys.executable, "-B", "{work}/env check.py", value], "env": {"P09_VALUE": value}}]}
    command = B.check_commands(c)[0]
    got = subprocess.run(command, cwd=tmp_path, shell=True, capture_output=True, text=True)
    assert got.returncode == 7, got.stderr
    assert json.loads(got.stdout) == [value, value, True]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["env check.py"]
