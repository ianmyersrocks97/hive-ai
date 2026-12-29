"""Independent offline integration review. Every store and CLI response is isolated.

These are boundary regressions, not evidence of a real LM Studio operation.
"""
import json
import os
import threading
import time
import urllib.request
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from hive import compositions as C, m2_model as M, model_dispatch as D
from hive import resource_leases as RL, work_orders as W
from hive.storage import Store, _start_token


@pytest.fixture
def isolated_campaign(tmp_path, monkeypatch):
    monkeypatch.delenv("HIVE_RESOURCE_FIXTURE", raising=False)
    root = tmp_path / "canonical"
    Store(root).close()
    config = json.loads(RL.AMEND_FILE.read_text(encoding="utf-8"))
    config["accounting"]["canonical_store"] = str(root)
    path = tmp_path / "resource.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.setattr(RL, "AMEND_FILE", path)
    envelope = tmp_path / "envelope.json"
    envelope.write_text(json.dumps({"limits": {"processed_input_tokens": 100000, "output_tokens": 20000},
                                   "operating_window": {"end": "2999-01-01T00:00:00Z"}}), encoding="utf-8")
    RL.migrate(campaign_file=envelope)
    RL.authorize_campaign(root, "independent-review", "isolated offline integration test")
    return root


def _latched(root, key="unfinished"):
    lease = RL.reserve(root, key, 0, 0, 30)
    with closing(Store(root)) as store:
        ref = store.put_artifact({"operation_key": key, "operation": "load", "state": "started",
                                  "lease": lease["rid"], "pid": os.getpid(),
                                  "token": _start_token(os.getpid())})
        store.set("model-lifecycle/operation/" + key, ref)
        store.set(RL.LIFECYCLE_UNKNOWN, key)
    return lease


def test_lifecycle_reconciliation_must_refuse_a_live_owner(isolated_campaign, monkeypatch):
    """Idle inventory alone cannot prove the live lifecycle owner's request is done."""
    import subprocess
    _latched(isolated_campaign)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(stdout="[]"))
    with pytest.raises(RL.Refused, match="owner|live|running|active"):
        D.reconcile_lifecycle("unfinished", expected_sessions=[])
    with closing(Store(isolated_campaign)) as store:
        assert store.get(RL.LIFECYCLE_UNKNOWN) == "unfinished"
    with pytest.raises(RL.Refused, match="unresolved model lifecycle"):
        RL.reserve(isolated_campaign, "new-inference", 100, 100, 10)


def test_scheduler_eligibility_reports_lifecycle_latch(isolated_campaign):
    with closing(Store(isolated_campaign)) as store:
        store.set(RL.LIFECYCLE_UNKNOWN, "unresolved-load")
    ok, reason = RL.eligible(isolated_campaign, 100, 100, 10, category="local_inference")
    assert not ok
    assert "lifecycle" in reason


def test_lifecycle_impossible_estimate_refuses_before_unload(isolated_campaign, monkeypatch):
    """An estimate exceeding physical VRAM plus reserves cannot justify eviction."""
    import subprocess
    from hive import local_profile as LP
    monkeypatch.setattr(D, "load", lambda: {"backends": {"list": [{"id": "base"}]}})
    rows = [{"identifier": "base", "modelKey": "base", "status": "idle", "queued": 0,
             "contextLength": 32768, "parallel": 4}]
    sample = {"gpu_total_mib": 16303, "gpu_used_mib": 12650, "gpu_free_mib": 3348,
              "ram_available_mib": 11000, "disk_free_mib": 10000, "obs_running": False}
    monkeypatch.setattr(LP, "measure", lambda *args: sample)
    def inspect_or_estimate(argv, **kwargs):
        if argv[1:3] == ["ps", "--json"]:
            return SimpleNamespace(stdout=json.dumps(rows))
        assert "--estimate-only" in argv
        return SimpleNamespace(stdout="Estimated GPU Memory: 14.01 GiB\nEstimated Total Memory: 14.01 GiB\n")
    monkeypatch.setattr(subprocess, "run", inspect_or_estimate)
    mutations = []
    def refuse_mutation(argv, **kwargs):
        mutations.append(argv)
        raise AssertionError("physical impossibility must be detected before mutation")
    monkeypatch.setattr(subprocess, "Popen", refuse_mutation)
    result = D.lifecycle("cold-reload", source="base", operation_key="impossible-reload")
    assert mutations == []
    assert result["state"] == "failed"
    assert result["mutated"] is False


@pytest.mark.parametrize("phases", [[], [{"phase": "load", "status": "starting", "child": None}],
    [{"phase": "load", "status": "running", "child": {"pid": os.getpid(),
       "token": _start_token(os.getpid()), "guarded": True, "reaped": False}}],
    [{"phase": "load", "status": "unknown", "child": {"pid": 99999999,
       "token": "finished-direct-child", "guarded": False, "reaped": True}}],
    [{"phase": "unload", "status": "unknown", "child": {"pid": 99999999,
       "token": "unprotected-earlier-phase", "guarded": False, "reaped": True}},
     {"phase": "load", "status": "finished", "child": {"pid": 99999998,
       "token": "protected-later-phase", "guarded": True, "reaped": True}}]])
def test_crashed_owner_cannot_clear_unproven_or_live_child(isolated_campaign, monkeypatch, phases):
    import subprocess
    lease = _latched(isolated_campaign)
    with closing(Store(isolated_campaign)) as store:
        lease["token"] = "previous-owner-start-token"
        store.set(RL.LEASE + lease["rid"], lease)
        key = "model-lifecycle/operation/unfinished"
        record = store.read_artifact(store.get(key))
        record["phases"] = phases
        store.set(key, store.put_artifact(record))
    inventory_reads = []
    def inventory(*args, **kwargs):
        inventory_reads.append(True)
        return SimpleNamespace(stdout="[]")
    monkeypatch.setattr(subprocess, "run", inventory)
    with pytest.raises(RL.Refused, match="phase|child"):
        D.reconcile_lifecycle("unfinished", expected_sessions=[])
    assert inventory_reads == []
    with closing(Store(isolated_campaign)) as store:
        assert store.get(RL.LIFECYCLE_UNKNOWN) == "unfinished"


def test_reaped_child_still_needs_idle_inventory_before_reconciliation(isolated_campaign, monkeypatch):
    import subprocess
    lease = _latched(isolated_campaign)
    with closing(Store(isolated_campaign)) as store:
        lease["token"] = "previous-owner-start-token"
        store.set(RL.LEASE + lease["rid"], lease)
        key = "model-lifecycle/operation/unfinished"
        record = store.read_artifact(store.get(key))
        record["phases"] = [{"phase": "load", "status": "finished", "child": {"pid": 99999999,
                             "token": "finished-child", "guarded": True, "reaped": True},
                             "server_ack": {"action": "load", "response_ref": store.put_artifact(
                                 {"transport": "legacy-cli", "returncode": 0, "stdout": "loaded"})}}]
        store.set(key, store.put_artifact(record))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(stdout='[{"status":"busy","queued":0}]'))
    with pytest.raises(RL.Refused, match="active"):
        D.reconcile_lifecycle("unfinished", expected_sessions=[])
    assert RL.status(isolated_campaign)["lifecycle_unknown"] == "unfinished"
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(stdout="[]"))
    result = D.reconcile_lifecycle("unfinished", expected_sessions=[])
    assert result["verified_sessions"] == []
    assert RL.status(isolated_campaign)["lifecycle_unknown"] is None
    assert RL.operation(isolated_campaign, "unfinished")["state"] == "SETTLED"


def _job(root, tmp_path):
    source = tmp_path / "input"
    source.mkdir()
    (source / "index.html").write_text("<p>review fixture</p>", encoding="utf-8")
    return W.submit(root, {"goal": "Inspect fixture", "input": str(source),
                           "steps": [{"capability": "site.audit"}], "composition": {"mode": "local"}})["job_id"]


def test_composition_counts_fresh_cached_and_output_once_on_saved_replay(isolated_campaign, tmp_path, monkeypatch):
    jid = _job(isolated_campaign, tmp_path)
    requests = []
    def response(*args, **kwargs):
        requests.append(args[3])
        return {"status": "ok", "content": '{"verdict":"complete"}', "active_s": .02,
                "lease": "simulated", "usage": {"prompt_tokens": 100,
                "prompt_tokens_details": {"cached_tokens": 70}, "completion_tokens": 20}}
    monkeypatch.setattr(M, "source_call", response)
    with closing(Store(isolated_campaign)) as store:
        assert C._call(store, jid, "checker-review", "checker", {}) == {"verdict": "complete"}
        before = store.get(W.JOB + jid)
    with closing(Store(isolated_campaign)) as store:
        assert C._call(store, jid, "checker-review", "checker", {}) == {"verdict": "complete"}
        after = store.get(W.JOB + jid)
    assert before == after
    assert len(requests) == 1
    assert after["usage"]["model_calls"] == 1
    assert after["usage"]["input_tokens"] == 30
    assert after["usage"]["cached_tokens"] == 70
    assert after["usage"]["output_tokens"] == 20
    assert after["composition"]["usage"]["tokens"] == 120


def test_postdispatch_model_id_error_retains_unknown_charge_and_blocks_replay(isolated_campaign, tmp_path, monkeypatch):
    jid = _job(isolated_campaign, tmp_path)
    sends = []
    class Mismatched:
        hosted = False
        weights_path = None
        endpoint = "http://127.0.0.1:1/v1"
        def __init__(self, *args, **kwargs):
            pass
        def list_models(self):
            pass
        def call(self, *args, **kwargs):
            sends.append(True)
            M._TICKET.get()["used"] = True
            self._source_dispatch_started = True  # actual transport marks a send before reading the response
            raise M.Invalidated("unexpected model id in response")
    monkeypatch.setattr(M, "Model", Mismatched)
    monkeypatch.setattr(D, "loaded", lambda *args: True)
    # the reservation reads the resident's context from LM Studio: inject it, like the model and the loaded check
    monkeypatch.setattr(RL, "_harness_snapshot", lambda model_id, fixture=False, **kw: {"modelKey": model_id, "context_length": 32768, "parallel": 4,
                                                                                       "config_sha256": "cfg-fixture", "identity_sha256": "instance-fixture"})
    with closing(Store(isolated_campaign)) as store:
        with pytest.raises(M.DispatchedError, match="reconciliation"):
            C._call(store, jid, "wrong-id", "checker", {})
        call = store.get(W.JOB + jid)["composition"]["calls"]["wrong-id"]
        assert call["state"] == "dispatching"
        with pytest.raises(RuntimeError, match="reconciliation"):
            C._call(store, jid, "wrong-id", "checker", {})
    assert sends == [True]
    status = RL.status(isolated_campaign)
    assert len(status["unknown_leases"]) == 1
    assert status["physical_holds"] == status["unknown_leases"]
    assert status["reserved"]["in"] > 0 and status["reserved"]["out"] == 1024
    assert status["settled"]["calls"] == 0  # no positive completion: keep the full charge reserved


def test_verified_terminal_failure_rolls_back_route_and_procedure(isolated_campaign, tmp_path, monkeypatch):
    source = tmp_path / "input"
    source.mkdir()
    (source / "index.html").write_text("<p>review fixture</p>", encoding="utf-8")
    order = {"goal": "Inspect fixture", "input": str(source), "steps": [{"capability": "site.audit"}],
             "save_as": "review-sequence"}
    job = W.submit(isolated_campaign, order)
    original = C.terminal
    def interrupted(store, item, state, reason):
        if state == "VERIFIED":
            raise RuntimeError("injected terminal transaction failure")
        return original(store, item, state, reason)
    monkeypatch.setattr(C, "terminal", interrupted)
    assert W.run_job(isolated_campaign, job["job_id"])["state"] == "BLOCKED"
    with closing(Store(isolated_campaign)) as store:
        saved = store.read_artifact(store.get(W.JOB + job["job_id"])["definition_ref"])
        assert store.get(W.ROUTES + W._signature(saved["order"], saved["registry"])) is None
        assert "review-sequence" not in store.get(W.FLOWS, {})


def test_no_memory_replay_does_not_inherit_work_order_action_route(isolated_campaign, tmp_path):
    source = tmp_path / "input"
    source.mkdir()
    (source / "index.html").write_text('<link rel="stylesheet" href="style.css">', encoding="utf-8")
    (source / "style.css").write_text('body{background:url(missing.svg)}', encoding="utf-8")
    order = {"goal": "Inspect linked styles", "input": str(source), "steps": [{"capability": "site.audit"}]}
    first = W.submit(isolated_campaign, order)
    learned = W.run_job(isolated_campaign, first["job_id"])
    assert learned["state"] == "VERIFIED"
    assert learned["steps"][0]["attempts"][-1]["action"] == "styles"
    second = W.submit(isolated_campaign, {**order, "composition": {"mode": "replay", "use_memory": False}})
    baseline = W.run_job(isolated_campaign, second["job_id"])
    assert baseline["composition"]["retrieved"] == []
    assert baseline["steps"][0]["attempts"][0]["action"] == "page"


@pytest.mark.parametrize("drip", ["body", "headers"])
def test_local_dispatch_total_deadline_is_not_reset_by_response_chunks(isolated_campaign, drip, monkeypatch, record_property):
    """A real loopback drip response must not extend a 100 ms operation indefinitely."""
    payload = b'{"usage":{"prompt_tokens":1,"completion_tokens":1}}'
    class Drip(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            try:
                headers = f"HTTP/1.0 200 OK\r\nContent-Length: {len(payload)}\r\n\r\n".encode()
                if drip == "headers":
                    for start in range(0, len(headers), 5):
                        self.wfile.write(headers[start:start + 5])
                        self.wfile.flush()
                        time.sleep(.04)
                else:
                    self.wfile.write(headers)
                for start in range(0, len(payload), 5):
                    self.wfile.write(payload[start:start + 5])
                    self.wfile.flush()
                    time.sleep(.04)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Drip)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    model = M.Model.__new__(M.Model)
    model.run_id = "independent-offline-deadline"
    request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/v1/chat/completions",
                                     data=json.dumps({"messages": [], "max_tokens": 1}).encode())
    network_elapsed = []
    real_response = M._local_response
    def measured_response(*args, **kwargs):
        before = time.monotonic()
        try:
            return real_response(*args, **kwargs)
        finally:
            network_elapsed.append(time.monotonic() - before)
    monkeypatch.setattr(M, "_local_response", measured_response)
    started = time.monotonic()
    try:
        with pytest.raises(TimeoutError):
            model._gated_fetch(request, .1)
        record_property("gateway_elapsed_s", time.monotonic() - started)
        record_property("network_elapsed_s", network_elapsed[0])
        # SQLite admission/settlement can contend with concurrent test workers;
        # the request timeout governs transport rather than ledger lock waits.
        assert len(network_elapsed) == 1
        assert network_elapsed[0] < .3
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=1)
