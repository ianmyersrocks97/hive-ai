"""A2 runtime gates: the visual AWAITING_CHECK gate, append-only reclassification, uncertain-send reconciliation, skill selection+invocation, and the shared Model dispatch boundary.
Loopback stub model only; no LM Studio, no spend."""
import json, os, sys, urllib.request
import pytest
sys.path.insert(0, os.path.dirname(__file__))
import test_source_workflow as T                                  # Stub / make / edit helpers
from test_resource_leases import canon                            # noqa: F401  (fixture: tmp canonical accounting store + config)
from hive import executable_skills as ES
from hive import m2_model as M
from hive import resource_leases as RL
from hive import disk_admission as DA
from hive import source_workflow as SW
from hive.storage import Store

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


def vis_env(tmp_path):
    store, contract, tmp = T.make(tmp_path)
    contract["artifacts"] = {"how_to_run": "n/a", "visual": "REQUIRED: emulator capture of the changed screen (parent)"}
    contract["ignore"] = [".git", "zzz"]
    return store, contract, tmp


def receipt(store, jid, tmp, result="pass", **kw):
    st = SW.visual_state(store, jid); b = st["receipt_must_bind"]
    shot = tmp / "shot.png"; shot.write_bytes(PNG)
    r = {"result": result, "checker": "overseer", "method": "emulator", "device": "Pixel_7 API 35", "captured_at": "2026-11-29T22:00:00Z",
         "checks": [{"id": "visual", "result": result, "note": ""}], "evidence": [{"path": str(shot)}], "bound": {"patch_sha256": b["patch_sha256"], "apk_sha256": None, "evidence_ref": b["evidence_ref"]}, "note": "seen"}
    r.update(kw); return r


def test_required_visual_job_awaits_check_and_captures_nothing_until_a_bound_receipt_passes(tmp_path):
    store, contract, tmp = vis_env(tmp_path)
    stub = T.Stub([T.edit("title = Old", "title = New")])
    try: j = T.run(store, contract, stub)
    finally: stub.close()
    jid = j["job_id"]
    assert j["state"] == "AWAITING_CHECK" and j["outcome"] == "PROVISIONAL" and j["visual"]["state"] == "AWAITING_CHECK" and "hive work visual" in j["next_action"]
    s = Store(store); assert s.get(SW.EPI + jid) is None and s.get("skill/episode/" + jid) is None; s.close()
    assert ES.list_skills(store) == [] and SW.run_job(store, jid)["state"] == "AWAITING_CHECK" and stub.calls == 1   # nothing captured; a held job is never re-run
    for bad, why in ((dict(receipt(store, jid, tmp), evidence=[]), "screenshot"), (receipt(store, jid, tmp, checker="regex"), "checker"),
                     (receipt(store, jid, tmp, bound={"patch_sha256": "0" * 64, "evidence_ref": None}), "patch"), (receipt(store, jid, tmp, method="build"), "method")):
        with pytest.raises(ValueError, match=why): SW.submit_visual(store, jid, bad)
    (tmp / "notimg.png").write_text("not an image")
    with pytest.raises(ValueError, match="not a png/jpg"): SW.submit_visual(store, jid, dict(receipt(store, jid, tmp), evidence=[{"path": str(tmp / "notimg.png")}]))
    assert SW.get_job(store, jid)["state"] == "AWAITING_CHECK"
    out = SW.submit_visual(store, jid, receipt(store, jid, tmp))
    assert out["state"] == "DELIVERED" and out["outcome"] == "VERIFIED" and out["capture"]["state"] == "CAPTURED"
    s = Store(store); ep = s.get(SW.EPI + jid); rc = s.read_artifact(out["visual"]["receipt_ref"]); s.close()
    assert ep["outcome"] == "VERIFIED" and any(c["name"] == "visual:visual" and c["status"] == "PASS" for c in ep["checks"]) and ep["provenance"]["visual_receipt"]["ref"] == out["visual"]["receipt_ref"]
    assert rc["binding"]["patch_sha256"] == rc["bound"]["patch_sha256"] and os.path.exists(rc["evidence"][0]["stored"]) and len(ES.list_skills(store)) == 1


def test_failed_visual_never_captures_a_verified_episode_or_a_skill(tmp_path):
    store, contract, tmp = vis_env(tmp_path)
    stub = T.Stub([T.edit("title = Old", "title = New")])
    try: j = T.run(store, contract, stub)
    finally: stub.close()
    out = SW.submit_visual(store, j["job_id"], receipt(store, j["job_id"], tmp, result="fail", note="banner still under the status bar", checks=[{"id": "visual", "result": "fail", "note": "x"}]))
    assert out["state"] == "FAILED" and out["blocker"]["kind"] == "visual"
    s = Store(store); assert s.get(SW.EPI + j["job_id"]) is None; keys = [r[0] for r in s.db.execute("SELECT key FROM kv WHERE key LIKE 'source/episode/%'")]; s.close()
    assert len(keys) == 1 and "!FAILED" in keys[0] and ES.list_skills(store) == []


def test_premature_verified_job_is_reclassified_append_only_and_its_skill_retired_then_reinstated(tmp_path):
    store, contract, tmp = vis_env(tmp_path)
    stub = T.Stub([T.edit("title = Old", "title = New")])
    try: j = T.run(store, contract, stub)
    finally: stub.close()
    jid = j["job_id"]
    s = Store(store); jj = s.get(SW.JOB + jid)                          # reproduce the legacy state: DELIVERED/VERIFIED with no visual receipt, its skill captured by the old code
    jj["state"], jj["outcome"] = "DELIVERED", "VERIFIED"; jj.pop("visual"); old = SW._episode(s, jj, s.read_artifact(jj["contract_ref"]), "VERIFIED"); s.set(SW.JOB + jid, jj); s.set(SW.EPI + jid, old); s.close()
    assert SW.capture(store, jid)["outcome"] == "VERIFIED" and ES.list_skills(store) == []     # the learning lane now refuses a VERIFIED capture without the visual (defence in depth)
    stub2 = T.Stub([T.edit("title = Old", "title = New")]); c0 = dict(contract, artifacts={"how_to_run": "n/a"}, objective="Rename the title to New (legacy)")
    try: j0 = T.run(store, c0, stub2)
    finally: stub2.close()
    sid = ES.list_skills(store)[0]; s = Store(store); rec = s.get("skill/rec/" + sid); rec["evidence"][0]["job_id"] = jid; s.set("skill/rec/" + sid, rec); s.set("skill/episode/" + jid, {"skill_id": sid, "episode_ref": rec["evidence"][0]["episode_ref"]}); s.close()
    s = Store(store); old = s.get(SW.EPI + jid); s.close()   # the original episode record, to be left untouched
    r = SW.reclassify_visual(store, jid, "contract marks the visual REQUIRED and none was filed", "overseer")
    assert r["job"]["state"] == "AWAITING_CHECK" and r["job"]["outcome"] == "PROVISIONAL" and r["skill"]["retired"] and r["skill"]["provisional"] == [jid]
    s = Store(store); corr = s.get(SW.CORR + jid); assert s.get(SW.EPI + jid) == old and corr["prior"]["state"] == "DELIVERED"; rec = s.get("skill/rec/" + sid); s.close()   # original episode untouched
    assert rec["retired"] and rec["history"][-1]["event"] == "retired_pending_visual" and ES.retrieve_skills(store, {"objective": contract["objective"], "repository": contract["repository"]["path"], "allowed_files": ["app.txt"]}) == []
    with pytest.raises(ValueError): SW.reclassify_visual(store, jid, "again", "overseer")
    out = SW.submit_visual(store, jid, receipt(store, jid, tmp))
    s = Store(store); rec = s.get("skill/rec/" + sid); new = s.get(SW.EPI + jid + "#visual"); s.close()
    assert out["state"] == "DELIVERED" and not rec["retired"] and rec["provisional_evidence"] == [] and new["outcome"] == "VERIFIED" and new["job_id"] == jid + "#visual"
    assert [h["event"] for h in rec["history"]][-2:] == ["evidence_confirmed_by_visual", "reinstated"]


def test_uncertain_send_is_never_dispatched_again_until_reconciled(tmp_path):
    store, contract, tmp = T.make(tmp_path)
    stub = T.Stub([T.edit("title = Old", "title = New")])
    try:
        j = SW.submit(store, contract); jid = j["job_id"]
        SW.run_job(store, jid, stub_endpoint=stub.url, until="propose#1")
        op = f"{jid}:propose#1:1"
        lease = RL.reserve(store, op, 500, 100, 30)                      # a propose attempt that reserved its lease and died inside the call
        s = Store(store); jj = s.get(SW.JOB + jid); jj["steps"]["propose#1"] = {"op_key": op, "state": "STARTED", "tries": 1}; jj["state"] = "QUEUED"; s.set(SW.JOB + jid, jj); s.close()
        out = SW.run_job(store, jid, stub_endpoint=stub.url)
        assert out["state"] == "NEEDS_RECONCILIATION" and stub.calls == 0 and lease["rid"] in out["blocker"]["reason"]   # held by a live process: never re-sent
        with pytest.raises(ValueError, match="still held"): SW.reconcile_step(store, jid, "propose#1", "redo")
        s = Store(store); l = s.get("resources/lease/" + lease["rid"]); l["pid"] = 2 ** 22 - 1; l["token"] = "gone"; s.set("resources/lease/" + lease["rid"], l); s.close()   # owner died
        assert RL.status(store)["unknown_leases"] == [lease["rid"]]
        assert SW.reconcile_step(store, jid, "propose#1", "redo")["state"] == "QUEUED"
        st = RL.status(store); assert st["settled"]["in"] == 500 and st["settled"]["out"] == 100 and st["unknown_leases"] == []   # booked in full, nothing hidden
        done = SW.run_job(store, jid, stub_endpoint=stub.url)
        assert done["state"] == "BLOCKED" and done["blocker"]["kind"] == "disk" and stub.calls == 0
        DA.confirm_released(store, done["disk_lease"], "fixture evaluator", "stub made no request; no body/check child was started; uncertain model lease was settled")
        done = SW.run_job(store, jid, stub_endpoint=stub.url)
        assert done["state"] == "DELIVERED" and stub.calls == 1
        with pytest.raises(RuntimeError, match="already has a"):          # the central call refuses a reused reservation outright (also stops nested reservation)
            M.source_call(store, tmp / "m", [{"role": "user", "content": "x"}], op, 1, stub_endpoint=stub.url)
    finally: stub.close()


def test_skill_run_selects_and_invokes_the_retained_skill_and_refuses_on_unresolved_visual_gate(tmp_path):
    store, contract, tmp = T.make(tmp_path)
    contract["ignore"] = [".git", "zzz"]
    stub = T.Stub([T.edit("title = Old", "title = New")] * 3)
    try:
        j = T.run(store, contract, stub); sid = j["capture"]["skill_id"]
        (tmp_path / "v").mkdir(); vstore, vcontract, _ = vis_env(tmp_path / "v")
        vj = T.run(vstore, vcontract, stub)                              # a different store holds a job stuck AWAITING_CHECK
        cur = {"objective": contract["objective"], "repository": contract["repository"]["path"], "source_revision": contract["repository"]["revision"], "allowed_files": ["app.txt"],
               "source_group": "test-layout", "regions": [{"file": "app.txt", "start": 1, "end": 3}], "behavior": contract["behavior"], "workdir_root": str(tmp / "jobs-skill"), "_stub_endpoint": stub.url}
        s = Store(store); s.set(SW.JOB + vj["job_id"], SW.get_job(vstore, vj["job_id"])); s.set(SW.IDX, s.get(SW.IDX, []) + [vj["job_id"]]); s.close()
        calls = stub.calls
        with pytest.raises(SW.Blocked, match="visual result is unresolved"): SW.run_skill(store, dict(cur, after_jobs=[vj["job_id"]]))
        assert stub.calls == calls                                       # no expensive edit while the gate is unresolved
        rec = SW.run_skill(store, cur)
        assert rec["selected"] == sid and rec["result"]["state"] == "VERIFIED" and rec["job"]["skills"]["invoked"] == sid and rec["job"]["leases"][0].startswith("rf-")
        s = Store(store); c2 = s.read_artifact(SW.get_job(store, rec["result"]["job_id"])["contract_ref"]); inv = s.get(SW.SKILLRUN + rec["op"]); s.close()
        assert c2["ignore"] == [".git", "zzz"] and c2["invoked_skill_id"] == sid and inv["selected"] == sid   # HOW (ignore) hydrated from the retained skill, WHAT from the current contract
        assert SW.run_skill(store, cur)["replay"] is True and stub.calls == calls + 1
        assert SW.run_skill(store, dict(cur, objective="completely unrelated gardening notes", allowed_files=["app.txt"]))["result"]["state"] == "DECLINED"
    finally: stub.close()


# ---------------------------------------------------------------- the shared Model dispatch boundary
def _model(stub, tmp_path):
    from hive import discovery as D
    return M.Model(tmp_path / "m", stub=True, endpoint=stub.url, pol=D.pol(), approval_path=M.ROOT / D.pol()["approval_path"], timeout=5)


def _req(stub, content="hello", max_tokens=100):
    body = {"model": T.MODEL, "messages": [{"role": "user", "content": content}], "max_tokens": max_tokens}
    return urllib.request.Request(stub.url + "/chat/completions", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")


def test_dispatch_boundary_leases_each_call_caps_actual_input_and_honours_a_single_ticket(canon, tmp_path):
    stub = T.Stub(["{}"] * 6)
    try:
        m = _model(stub, tmp_path)
        assert json.loads(m._gated_fetch(_req(stub), 5))["usage"]["prompt_tokens"] == 700                    # no ticket: its own lease, settled from the reply's usage
        st = RL.status(None); assert st["settled"]["in"] == 700 and st["settled"]["out"] == 90 and st["reserved"]["in"] == 0 and stub.calls == 1
        for req, why in ((_req(stub, "x" * 20000), "role cap"), (_req(stub, max_tokens=3000), "role cap")):  # the ACTUAL assembled input / max_tokens, nothing sent
            with pytest.raises(M.Refused, match=why): m._gated_fetch(req, 5)
        assert stub.calls == 1
        lease = RL.reserve(None, "owned", 2000, 500, 60)
        with M.ticket(lease):
            m._gated_fetch(_req(stub), 5)                                                                      # the ticket is the reservation: no second one
            assert RL.status(None)["reserved"]["in"] == 2000
            with pytest.raises(M.Refused, match="already used"): m._gated_fetch(_req(stub), 5)
        RL.settle(None, lease["rid"], 700, 90, 1, "ok")
        for size in ((4000, 2000), (500, 500)):                                                                # resource exhaustion at the boundary: the calibration allocation runs out
            for i in range(10):
                try: l = RL.reserve(None, f"burn{size[0]}-{i}", size[0], size[1], 10)
                except RL.Refused: break
                RL.settle(None, l["rid"], size[0], size[1], 10, "ok")
        n = stub.calls
        with pytest.raises(M.Refused, match="resource gate"): m._gated_fetch(_req(stub), 5)
        assert stub.calls == n
    finally: stub.close()


def test_fetch_routes_by_gate_state_fixture_refuses_live_legacy_keeps_old_policy(canon, tmp_path, monkeypatch):
    stub = T.Stub(["{}"] * 4)
    try:
        live = object.__new__(M.Model); live.hosted = False; live.stub = False; live.pol = {"model": {}}          # a live (non-stub) local client
        monkeypatch.setenv("HIVE_RESOURCE_FIXTURE", "1")
        with pytest.raises(M.Refused, match="never authorises a live"): live._fetch(_req(stub), 5)           # fixture mode fails closed on a live call
        assert stub.calls == 0 and live._fetch(urllib.request.Request(stub.url + "/models"), 5)              # the GET /models listing is not a dispatch
        monkeypatch.delenv("HIVE_RESOURCE_FIXTURE")
        assert RL.gate_state() == "active"; live._fetch(_req(stub), 5)
        assert RL.status(None)["settled"]["calls"] == 1                                                         # booked in the canonical store
        monkeypatch.setattr(RL, "AMEND_FILE", RL.ROOT / "configs" / "resource_amendment.json")                  # no current amendment reachable (real c5d is off limits to tests): legacy policy
        assert RL.gate_state() == "legacy"; live._fetch(_req(stub), 5) and stub.calls == 2
    finally: stub.close()


@pytest.mark.parametrize("phase", ["before_claim", "claim_refused", "after_claim"])
def test_presend_refusal_settles_only_the_owned_lease(canon, tmp_path, monkeypatch, phase):
    stub = T.Stub(["{}"])
    try:
        m = _model(stub, tmp_path)
        if phase == "before_claim": m._source_dispatch_deadline = 0
        claim = RL.claim_ticket
        def controlled(ticket):
            if phase == "claim_refused": raise RL.Refused("injected pre-send refusal")
            result = claim(ticket)
            if phase == "after_claim": m._source_dispatch_deadline = 0
            return result
        if phase == "after_claim":
            import time
            m._source_dispatch_deadline = time.monotonic() + 30
            def expired_after_claim(ticket):
                result = claim(ticket)
                monkeypatch.setattr(M.time, "monotonic", lambda: m._source_dispatch_deadline + 1)
                return result
            monkeypatch.setattr(RL, "claim_ticket", expired_after_claim)
        else: monkeypatch.setattr(RL, "claim_ticket", controlled)
        with pytest.raises(M.Refused, match="before send|pre-send"):
            m._gated_fetch(_req(stub), 5)
        st = RL.status(None)
        assert stub.calls == 0 and st["live_leases"] == [] and st["unknown_leases"] == []
        assert all(st["reserved"][key] == 0 for key in ("in", "out", "active_s", "calls"))
        assert st["settled"]["in"] == st["settled"]["out"] == 0
    finally: stub.close()


def test_repaired_blocked_source_job_requeues_without_replaying_completed_steps(tmp_path, monkeypatch):
    store, contract, tmp = T.make(tmp_path)
    stub = T.Stub([T.edit("title = Old", "title = New")])
    try:
        with monkeypatch.context() as mp:
            def blocked(*a, **kw): raise SW.Blocked("check environment unsupported", "repair bridge", "model")
            mp.setattr(SW, "_propose", blocked)
            job = T.run(store, contract, stub)
        assert job["state"] == "BLOCKED" and stub.calls == 0
        prepared = job["steps"]["prepare"]
        queued = SW.retry(store, job["job_id"], "bridge now preserves check environment")
        assert queued["state"] == "QUEUED" and queued["steps"]["prepare"] == prepared
        done = SW.run_job(store, job["job_id"], stub_endpoint=stub.url)
        assert done["state"] == "DELIVERED" and stub.calls == 1
        assert done["steps"]["prepare"] == prepared and done["steps"]["propose#1"]["tries"] == 2
    finally: stub.close()
