"""Canonical console bridge over real loopback HTTP with a fake task_control facade. Never runs a task, a model or a worker."""
import hashlib
import http.client
import json
import threading
from pathlib import Path

import pytest

from hive import console as console_mod
from hive import task_cli
from hive.console import Console, create_console_server
from hive.storage import Store


class FakeTC:
    def __init__(self):
        self.calls, self.seen, self.effects, self.revision = [], {}, 0, 3

    def projection(self, root, task_id):
        self.calls.append(("projection", task_id))
        if task_id == "missing":
            raise KeyError(task_id)
        return {"task_id": task_id, "kind": "side_question" if task_id.startswith("sd-") else "work", "state": "RUNNING", "revision": self.revision,
                "cursor": 11, "controls": {"pause": {"support": "native"}, "cancel": {"support": "emulated"}}, "usage": None,
                "evaluator": {"expected": "PRIVATE"}, "holdout_labels": ["PRIVATE"]}

    def intent(self, root, request):
        self.calls.append(("intent", dict(request)))
        if request.get("expected_revision") not in (None, self.revision):
            raise ValueError("stale revision: the task moved on")
        if request.get("intent_id") in self.seen:
            return {**self.seen[request["intent_id"]], "deduplicated": True}
        self.effects += 1
        self.seen[request.get("intent_id")] = {"accepted": True, "kind": request["kind"]}
        return self.seen[request.get("intent_id")]

    def bind_surface(self, root, task_id, proof):
        self.calls.append(("bind", task_id))
        return {"bound": True}

    def pending(self, root):
        return [{"task_id": "sd-1", "state": "QUEUED"}]


@pytest.fixture
def fake(monkeypatch):
    tc = FakeTC()
    monkeypatch.setattr(task_cli, "_facade", lambda: tc)
    return tc


@pytest.fixture
def store(tmp_path):
    Store(tmp_path / "store").close()
    return tmp_path / "store"


@pytest.fixture
def server(store, fake):
    srv = create_console_server(store, port=0, canonical=True)
    thread = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": .01}, daemon=True)
    thread.start()
    yield srv
    srv.shutdown(); srv.server_close(); thread.join(2)


def request(server, method, path, value=None, *, authenticated=True, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=3)
    hdr = {"Host": "127.0.0.1:" + str(server.server_port)}
    raw = None
    if authenticated:
        hdr["Authorization"] = "Bearer " + server.console.token
    if value is not None:
        raw = json.dumps(value); hdr["Content-Type"] = "application/json"
    hdr.update(headers or {})
    conn.request(method, path, body=raw, headers=hdr)
    r = conn.getresponse(); body = r.read(); conn.close()
    return r.status, body, dict(r.getheaders())


def jget(server, path, **kw):
    code, body, _ = request(server, "GET", path, **kw)
    return code, json.loads(body)


def add_work_output(store, task_id, name, data, *, sha=None):
    base = store / "workorder" / task_id / "step0"
    base.mkdir(parents=True, exist_ok=True)
    (base / name).write_bytes(data)
    s = Store(store)
    s.set("workorder/job/" + task_id, {"steps": [{"accepted": str(base / name), "output_manifest": {name: sha or hashlib.sha256(data).hexdigest()}}]})
    s.close()
    return base / name


# ---------------------------------------------------------------- mode and legacy isolation
def test_canonical_mode_skips_legacy_allocation_recovery_and_creates_nothing(store, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("legacy side effect ran in canonical mode")
    import hive.discovery, hive.operator_runtime
    monkeypatch.setattr(hive.operator_runtime, "recover", boom)
    monkeypatch.setattr(hive.discovery, "recover", boom)
    monkeypatch.setattr(console_mod, "load_prototype_config", boom)
    c = Console(store, canonical=True)
    assert c.canonical and c.thread is None and c.config is None
    s = Store(store)
    assert s.get("console_allocation") is None  # no allocation identity bound
    s.close()
    with pytest.raises(ValueError):
        Console(store, allowed_root=store.parent, canonical=True)  # no legacy inputs in canonical mode
    ghost = store.parent / "typo"
    with pytest.raises(ValueError):
        Console(ghost, canonical=True)
    assert not ghost.exists()
    ghost.mkdir()
    with pytest.raises(ValueError):
        Console(ghost, canonical=True)
    assert list(ghost.iterdir()) == []


def test_legacy_mode_still_requires_allowed_root_and_serves_legacy_page(tmp_path):
    with pytest.raises(ValueError):
        Console(tmp_path / "s")
    inputs = tmp_path / "in"; inputs.mkdir()
    srv = create_console_server(tmp_path / "legacy", allowed_root=inputs, port=0)
    t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": .01}, daemon=True); t.start()
    try:
        code, body, _ = request(srv, "GET", "/", authenticated=False)
        assert code == 200 and b"LOCAL OPERATOR CONSOLE" in body and b"CANONICAL TASK BRIDGE" not in body
        code, js, _ = request(srv, "GET", "/console.js", authenticated=False)
        assert code == 200 and b"hive-canon-task" not in js and b"opUpdate" in js
        assert b"CANONICAL" not in request(srv, "GET", "/console.css", authenticated=False)[1]
        assert request(srv, "GET", "/api/status")[0] == 200
    finally:
        srv.shutdown(); srv.server_close(); t.join(2)


def test_canonical_page_scope_and_no_unsafe_dom(server):
    code, page, headers = request(server, "GET", "/", authenticated=False)
    assert code == 200 and b"CANONICAL TASK BRIDGE" in page and b"Allocation" not in page and b"data-action" not in page and b"LOCAL OPERATOR" not in page
    assert b"native /side" in page and b"A01" in page and server.console.token.encode() not in page
    assert "script-src 'self'" in headers["Content-Security-Policy"]
    js = request(server, "GET", "/console.js", authenticated=False)[1]
    assert b"innerHTML" not in js and b"eval(" not in js and b"/api/canonical/intent" in js and b"hive-canon-cursor" in js
    assert request(server, "GET", "/console.css", authenticated=False)[0] == 200


def test_legacy_endpoints_and_global_stop_are_not_canonical_controls(server, store):
    for method, path, body in (("GET", "/api/status", None), ("GET", "/api/health", None), ("GET", "/api/sources", None), ("GET", "/api/operator", None),
                               ("POST", "/api/control", {"action": "stop"}), ("POST", "/api/submit", {"id": "x"}), ("POST", "/api/operator/goal", {"goal": "x"})):
        code, _, _ = request(server, method, path, body)
        assert code == 404, path
    assert not (store / "STOP").exists()


def test_auth_origin_host_and_csrf_checks_apply_to_canonical_endpoints(server):
    path = "/api/canonical/projection?task=wo-1"
    assert request(server, "GET", path, authenticated=False)[0] == 403
    assert request(server, "GET", path, headers={"Origin": "http://evil.example"})[0] == 403
    assert request(server, "GET", path, headers={"Host": "evil.example:" + str(server.server_port)})[0] == 403
    assert request(server, "GET", path, headers={"Sec-Fetch-Site": "cross-site"})[0] == 403
    body = {"kind": "ask", "task_id": "wo-1", "text": "q", "intent_id": "i-1"}
    assert request(server, "POST", "/api/canonical/intent", body, authenticated=False)[0] == 403
    assert request(server, "POST", "/api/canonical/intent", body, headers={"Origin": "http://evil.example"})[0] == 403
    assert request(server, "POST", "/api/canonical/intent", body, headers={"Sec-Fetch-Site": "cross-site"})[0] == 403


# ---------------------------------------------------------------- projection, controls, reconnect
def test_projection_view_cursor_reconnect_and_no_private_fields(server, fake):
    code, v = jget(server, "/api/canonical/projection?task=wo-1")
    assert code == 200 and v["revision"] == 3 and v["cursor"] == 11 and v["changed_since"] is None and v["surface_model_calls"] == 0
    assert "PRIVATE" not in json.dumps(v) and v["usage"]["coverage"] == "unknown" and "not zero" in v["usage"]["note"]
    support = {c["kind"]: c["support"] for c in v["controls"]}
    assert support["pause"] == "native" and support["cancel"] == "emulated" and support["promote"] == "unknown"
    # a reconnecting client sends the task id and its last cursor; reads never execute or enqueue anything
    assert jget(server, "/api/canonical/projection?task=wo-1&cursor=11")[1]["changed_since"] is False
    assert jget(server, "/api/canonical/projection?task=wo-1&cursor=4")[1]["changed_since"] is True
    assert all(c[0] == "projection" for c in fake.calls) and fake.effects == 0
    side = jget(server, "/api/canonical/projection?task=sd-1")[1]
    assert "boundary-emulated" in {c["kind"]: c for c in side["controls"]}["cancel"]["note"]
    assert "native /side" in side["scope_notice"]
    assert jget(server, "/api/canonical/projection?task=missing")[0] == 400
    assert jget(server, "/api/canonical/projection?task=../etc")[0] == 400
    assert jget(server, "/api/canonical/pending")[1]["pending"][0]["task_id"] == "sd-1"


# ---------------------------------------------------------------- typed intents
def test_intent_post_enqueues_dedupes_and_never_starts_execution(server, fake):
    body = {"kind": "ask", "task_id": "wo-1", "text": "why?", "intent_id": "i-q1", "expected_revision": 3}
    code, first, _ = request(server, "POST", "/api/canonical/intent", body)
    assert code == 202 and json.loads(first)["result"]["accepted"] is True
    code, again, _ = request(server, "POST", "/api/canonical/intent", body)  # browser reconnect resend
    assert code == 202 and json.loads(again)["result"]["deduplicated"] is True and fake.effects == 1
    assert server.console.thread is None and server.console.active_id is None
    code, status, _ = request(server, "POST", "/api/canonical/intent", {"kind": "status", "task_id": "wo-1"})
    assert code == 200


def test_intent_refusals_never_reach_the_facade(server, fake):
    def post(v):
        return request(server, "POST", "/api/canonical/intent", v)
    ok = {"kind": "pause", "task_id": "wo-1", "expected_revision": 3, "intent_id": "i-p"}
    assert post({**ok, "kind": "run_now"})[0] == 400
    assert post({**ok, "command": "rm -rf"})[0] == 400  # unscoped field
    assert post({k: v for k, v in ok.items() if k != "expected_revision"})[0] == 400
    assert post({k: v for k, v in ok.items() if k != "intent_id"})[0] == 400  # a retry must be able to deduplicate
    assert post({**ok, "task_id": "../x"})[0] == 400
    assert post({"kind": "ask", "task_id": "wo-1", "text": "q", "intent_id": "i-e", "evidence": [{"ref": "a/../b", "sha256": "a" * 64}]})[0] == 400
    assert not [c for c in fake.calls if c[0] == "intent"]
    code, body, _ = request(server, "POST", "/api/canonical/intent", {**ok, "expected_revision": 2})  # stale: facade refuses, nothing changes
    assert code == 400 and b"stale revision" in body and fake.effects == 0
    assert request(server, "POST", "/api/canonical/intent")[0] == 400  # no JSON body
    assert request(server, "POST", "/api/canonical/intent", {"kind": "ask", "text": "x" * 40000})[0] in {400, 413}


def test_bind_is_provenance_only_and_validated(server, fake):
    code, body, _ = request(server, "POST", "/api/canonical/bind", {"task_id": "wo-1", "proof": {"thread": "t3-abc"}})
    assert code == 200 and "provenance only" in json.loads(body)["note"] and fake.calls[-1] == ("bind", "wo-1")
    assert request(server, "POST", "/api/canonical/bind", {"task_id": "wo-1", "proof": "nope"})[0] == 400
    assert request(server, "POST", "/api/canonical/bind", {"task_id": "wo-1", "proof": {}, "grant": "execute"})[0] == 404


def test_keyboard_interrupt_never_writes_the_legacy_global_stop(store, monkeypatch):
    class Srv:
        server_port = 1
        browser_url = "http://127.0.0.1:1/"
        console = Console(store, canonical=True)
        def serve_forever(self, **k): raise KeyboardInterrupt
        def server_close(self): pass
    monkeypatch.setattr(console_mod, "create_console_server", lambda *a, **k: Srv())
    console_mod.serve_console(store, open_browser=False, canonical=True)
    assert not (store / "STOP").exists()


# ---------------------------------------------------------------- hash-verified artifacts
def test_work_manifest_output_is_listed_and_served_with_exact_hash(server, store):
    data = b"final answer bytes\n"
    add_work_output(store, "wo-7", "result.txt", data)
    code, listing = jget(server, "/api/canonical/outputs?task=wo-7")
    row = listing["outputs"][0]
    assert code == 200 and row["name"] == "step0/result.txt" and row["servable"] and row["bytes"] == len(data) and "path" not in row
    code, body, headers = request(server, "GET", "/api/canonical/artifact?task=wo-7&name=step0/result.txt&sha256=" + row["sha256"])
    assert code == 200 and body == data and "result.txt" in headers["Content-Disposition"]
    assert request(server, "GET", "/api/canonical/artifact?task=wo-7&name=step0/result.txt&sha256=" + "0" * 64)[0] == 400  # not the manifest hash
    assert request(server, "GET", "/api/canonical/artifact?task=wo-7&name=step0/result.txt")[0] == 200  # hash pin optional, manifest hash still enforced


def test_changed_missing_or_unlisted_outputs_are_refused(server, store, tmp_path):
    path = add_work_output(store, "wo-8", "a.txt", b"original")
    path.write_bytes(b"tampered after the manifest")  # bytes no longer match the recorded hash
    assert request(server, "GET", "/api/canonical/artifact?task=wo-8&name=step0/a.txt")[0] == 400
    row = jget(server, "/api/canonical/outputs?task=wo-8")[1]["outputs"][0]
    assert row["servable"] is True  # listable, but download re-verifies the bytes
    (tmp_path / "secret.txt").write_text("never serve")
    for name in ("../../secret.txt", "step0/../../../secret.txt", "..\\x", "step0/a.txt/../b", "C:/x", "/etc/passwd", "step0//a.txt", ""):
        assert request(server, "GET", "/api/canonical/artifact?task=wo-8&name=" + name)[0] == 400, name
    assert request(server, "GET", "/api/canonical/artifact?task=nope&name=a")[0] == 400
    path.unlink()
    assert request(server, "GET", "/api/canonical/artifact?task=wo-8&name=step0/a.txt")[0] == 400
    assert jget(server, "/api/canonical/outputs?task=wo-8")[1]["outputs"][0]["servable"] is False


def test_manifest_cannot_escape_or_follow_links(server, store, tmp_path, monkeypatch):
    monkeypatch.delenv("HIVE_SOURCE_ROOT", raising=False)
    monkeypatch.delenv("HIVE_DISK_ALT_ROOTS", raising=False)
    outside = tmp_path / "outside"; outside.mkdir()
    (outside / "x.txt").write_bytes(b"outside the roots")
    s = Store(store)  # a manifest whose base directory is outside the store and configured roots
    s.set("workorder/job/wo-out", {"steps": [{"accepted": str(outside / "x.txt"), "output_manifest": {"x.txt": hashlib.sha256(b"outside the roots").hexdigest()}}]})
    s.close()
    row = jget(server, "/api/canonical/outputs?task=wo-out")[1]["outputs"][0]
    assert row["servable"] is False and "outside" in row["reason"]
    assert request(server, "GET", "/api/canonical/artifact?task=wo-out&name=step0/x.txt")[0] == 400
    # a symlinked file under a legitimate base is refused
    base = store / "workorder" / "wo-link" / "step0"; base.mkdir(parents=True)
    try:
        (base / "link.txt").symlink_to(outside / "x.txt")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    s = Store(store)
    s.set("workorder/job/wo-link", {"steps": [{"accepted": str(base / "link.txt"), "output_manifest": {"link.txt": hashlib.sha256(b"outside the roots").hexdigest()}}]})
    s.close()
    assert request(server, "GET", "/api/canonical/artifact?task=wo-link&name=step0/link.txt")[0] == 400


def test_linked_ancestor_of_output_directory_is_refused(server, store, monkeypatch):
    path = add_work_output(store, "wo-ancestor", "a.txt", b"visible")
    original = task_cli._link
    ancestor = path.parent.parent
    monkeypatch.setattr(task_cli, "_link", lambda p: Path(p) == ancestor or original(p))
    assert request(server, "GET", "/api/canonical/artifact?task=wo-ancestor&name=step0/a.txt")[0] == 400


def test_only_current_adopted_side_answer_is_served(server, store):
    s = Store(store)
    ref = s.put_artifact({"kind": "side_answer", "side_id": "sq-1", "answer": "Evidence supports the bounded claim."})
    rec = {"kind": "side_question", "state": "ANSWERED", "result": {"answer_ref": ref, "answer_sha256": ref[10:74]}}
    s.set("workorder/job/sq-1", rec)
    s.close()
    row = jget(server, "/api/canonical/outputs?task=sq-1")[1]["outputs"][0]
    assert row["name"] == "answer.json" and row["evidence_ref"] == ref and row["servable"]
    code, data, _ = request(server, "GET", "/api/canonical/artifact?task=sq-1&name=answer.json&sha256=" + ref[10:74])
    assert code == 200 and json.loads(data)["answer"].startswith("Evidence")
    s = Store(store)
    s.set("workorder/job/sq-1", {**rec, "state": "CANCELLED"})
    s.close()
    assert jget(server, "/api/canonical/outputs?task=sq-1")[1]["outputs"] == []
    assert request(server, "GET", "/api/canonical/artifact?task=sq-1&name=answer.json")[0] == 400


def test_source_delivery_manifest_outputs_are_served_from_the_artifact_store(server, store):
    dv = store / "source" / "sj-1" / "deliver"; (dv / "final").mkdir(parents=True)
    patch = b"--- a/x\n+++ b/x\n"
    (dv / "change.patch").write_bytes(patch)
    s = Store(store)
    ref = s.put_artifact({"kind": "source_delivery_manifest", "job_id": "sj-1", "files": {"change.patch": hashlib.sha256(patch).hexdigest()}, "dir": str(dv)})
    s.set("source/job/sj-1", {"steps": {"deliver": {"state": "DONE", "receipt": {"deliver_dir": str(dv), "manifest_ref": ref}}}})
    s.close()
    row = jget(server, "/api/canonical/outputs?task=sj-1")[1]["outputs"][0]
    assert row["name"] == "change.patch" and row["servable"]
    assert request(server, "GET", "/api/canonical/artifact?task=sj-1&name=change.patch&sha256=" + row["sha256"])[1] == patch
    # a manifest whose recorded directory differs from the delivery receipt is not trusted
    s = Store(store)
    ref2 = s.put_artifact({"kind": "source_delivery_manifest", "job_id": "sj-1", "files": {"change.patch": hashlib.sha256(patch).hexdigest()}, "dir": str(dv / "final")})
    s.set("source/job/sj-1", {"steps": {"deliver": {"state": "DONE", "receipt": {"deliver_dir": str(dv), "manifest_ref": ref2}}}})
    s.close()
    assert jget(server, "/api/canonical/outputs?task=sj-1")[1]["outputs"] == []


def test_large_outputs_are_listed_but_not_served(server, store, monkeypatch):
    monkeypatch.setattr(task_cli, "MAX_ARTIFACT", 8)
    add_work_output(store, "wo-big", "big.bin", b"0123456789")
    row = jget(server, "/api/canonical/outputs?task=wo-big")[1]["outputs"][0]
    assert row["servable"] is False and "limit" in row["reason"]
    assert request(server, "GET", "/api/canonical/artifact?task=wo-big&name=step0/big.bin")[0] == 400
