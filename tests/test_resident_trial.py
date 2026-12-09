"""Governed resident sharing: isolated canonical stores and mocked read-only probes."""
import copy
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from hive import discovery as D, local_profile as LP, m2_model as M, model_dispatch as MD, resource_leases as RL
from hive.storage import Store

MODELS = ["ornith-1.0-9b", "qwen35-9b-antidoom"]
REAL_SNAPSHOT = RL._resident_snapshot


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.delenv("HIVE_RESOURCE_FIXTURE", raising=False)
    root = tmp_path / "canonical"
    Store(root).close()
    cfg = json.loads(RL.AMEND_FILE.read_text(encoding="utf-8"))
    cfg["accounting"]["canonical_store"] = str(root)
    path = tmp_path / "resources.json"
    path.write_text(json.dumps(cfg))
    monkeypatch.setattr(RL, "AMEND_FILE", path)
    campaign = tmp_path / "campaign.json"
    campaign.write_text(json.dumps({"limits": {"processed_input_tokens": 1000000, "output_tokens": 1000000},
                                   "operating_window": {"end": "2999-01-01T00:00:00Z"}}))
    RL.migrate(campaign_file=campaign)
    RL.authorize_campaign(root, "trial-campaign", "explicit offline test")
    captured = {model: {"modelKey": model, "context_length": 4096, "parallel": 1, "status": "idle",
                        "identity": {"identifier": model, "modelKey": model, "path": model + ".gguf"},
                        "identity_proof": {"pinned_sha256": model + "-pin"},
                        "config": {"contextLength": 4096, "maxParallelPredictions": 1}, "config_sha256": model + "-config"}
                for model in MODELS}
    monkeypatch.setattr(RL, "_resident_snapshot", lambda *_a, **_k: copy.deepcopy(captured))
    sample = {"at": time.time(), "gpu_free_mib": 4829, "ram_available_mib": 16000,
              "disk_free_mib": 10000, "obs_running": False}
    monkeypatch.setattr(LP, "measure", lambda *_a: dict(sample))
    return root, captured, sample


def enable(env, **kwargs):
    return RL.enable_resident_trial(env[0], "two-residents", MODELS, 600, "explicit offline trial", sdk_root="fixture-sdk", **kwargs)


def reserve(model, operation, **kwargs):
    return RL.reserve(None, operation, 512, 256, 120, resident_trial_id="two-residents", model_id=model, **kwargs)


def test_two_named_residents_share_but_every_other_heavy_work_stays_exclusive(env):
    root, _, _ = env
    original = RL.status(None)["settled"]
    record = enable(env)
    assert record["slots"] == 2 and RL.status(None)["gpu_concurrency"] == 1
    assert RL.status(None)["settled"] == original
    first = reserve(MODELS[0], "first")
    second = reserve(MODELS[1], "second")
    state = RL.status(None)
    assert len(state["live_leases"]) == 2 and state["reserved"]["in"] == 1024
    assert second["desktop_profile"]["outstanding_requests"] == 2
    for category in RL.LOCAL:
        reason = "only by reserve_harness" if category == "coding_harness" else "another lease is live"
        with pytest.raises(RL.Refused, match=reason):
            RL.reserve(None, "exclusive-" + category, 0, 0, 60, category=category)
    with pytest.raises(RL.Refused, match="slots occupied"):
        reserve(MODELS[0], "duplicate-model")
    assert reserve(MODELS[0], "first")["reused"] is True
    assert not RL.eligible(None, 1, 1, 10)[0]  # default readiness remains exclusive
    for lease in (first, second):
        RL.settle(None, lease["rid"], 100, 20, 1, "ok")
    assert RL.status(None)["settled"]["calls"] == 2
    assert RL.eligible(None, 1, 1, 10)[0]


def test_trial_cannot_overlap_exclusive_or_background_work(env):
    enable(env)
    exclusive = RL.reserve(None, "lifecycle-like", 0, 0, 60)
    with pytest.raises(RL.Refused, match="exclusive"):
        reserve(MODELS[0], "shared")
    RL.settle(None, exclusive["rid"], 0, 0, 1, "ok")
    with RL.background_work():
        with pytest.raises(RL.Refused, match="foreground"):
            reserve(MODELS[0], "background")
    for category in ("maintenance", "local_training", "hosted_inference"):
        with pytest.raises(RL.Refused, match="foreground"):
            reserve(MODELS[0], category, category=category)


def test_memory_is_fresh_and_reserves_all_outstanding_requests(env):
    _, _, sample = env
    enable(env)
    first = reserve(MODELS[0], "first")
    sample["gpu_free_mib"] = 3071  # 2048 desktop + 2*512 request buffers need 3072
    before = RL.status(None)["reserved"]
    with pytest.raises(RL.Refused, match="outstanding-request reserve 3072"):
        reserve(MODELS[1], "gpu-rejected")
    assert RL.status(None)["reserved"] == before
    sample["gpu_free_mib"] = 4829
    sample["ram_available_mib"] = 3071
    with pytest.raises(RL.Refused, match="ram_available"):
        reserve(MODELS[1], "ram-rejected")
    assert RL.operation(None, "first")["rid"] == first["rid"]


def test_changed_config_unaccounted_busy_model_and_context_are_refused(env):
    _, captured, _ = env
    enable(env)
    captured[MODELS[0]]["config_sha256"] = "changed"
    with pytest.raises(RL.Refused, match="configuration changed"):
        reserve(MODELS[0], "changed")
    captured[MODELS[0]]["config_sha256"] = MODELS[0] + "-config"
    captured[MODELS[1]]["status"] = "busy"
    with pytest.raises(RL.Refused, match="unaccounted inference"):
        reserve(MODELS[0], "external")
    captured[MODELS[1]]["status"] = "idle"
    with pytest.raises(RL.Refused, match="effective context"):
        RL.reserve(None, "schema-too-large", 4000, 256, 120, resident_trial_id="two-residents", model_id=MODELS[0])
    with pytest.raises(RL.Refused, match="outside"):
        reserve("other-model", "unauthorized")


@pytest.mark.parametrize("unknown_state", ["expired", "settled-unknown"])
def test_unknown_trial_occupancy_survives_expiry_disable_and_blocks_lifecycle(env, unknown_state):
    root, _, _ = env
    record = enable(env)
    first = reserve(MODELS[0], "uncertain")
    now = first["expires_at"] + 1
    if unknown_state == "settled-unknown":
        RL.settle(None, first["rid"], 0, 0, 1, "unknown")
    RL.disable_resident_trial(root, "two-residents", "stop trial")
    assert RL.status(None, now=now)["resident_uncertain_leases"] == [first["rid"]]
    assert not RL.eligible(None, 1, 1, 10, now=now)[0]
    with pytest.raises(RL.Refused, match="explicit reconciliation"):
        RL.reserve(None, "lifecycle-after-expiry", 0, 0, 60, now=now)
    with pytest.raises(RL.Refused, match="explicit reconciliation"):
        reserve(MODELS[1], "second", now=now)
    assert RL.enable_resident_trial(root, "two-residents", MODELS, 600, "explicit offline trial") == record


def test_expiry_disable_and_lifecycle_latch_never_silently_fall_back(env):
    root, _, _ = env
    trial = enable(env)
    with pytest.raises(RL.Refused, match="expired"):
        reserve(MODELS[0], "expired", now=trial["expires_at"] + 1)
    with closing(Store(root)) as store:
        store.set(RL.LIFECYCLE_UNKNOWN, "pending-load")
    with pytest.raises(RL.Refused, match="unresolved model lifecycle"):
        reserve(MODELS[0], "latched")
    with closing(Store(root)) as store:
        store.set(RL.LIFECYCLE_UNKNOWN, None)
    RL.disable_resident_trial(root, "two-residents", "test complete")
    with pytest.raises(RL.Refused, match="disabled"):
        reserve(MODELS[0], "disabled")
    assert RL.reserve(None, "ordinary-exclusive", 1, 1, 10)["state"] == "RESERVED"


def test_forged_model_context_and_config_ticket_bindings_are_refused(env, monkeypatch):
    import urllib.request
    enable(env)
    lease = reserve(MODELS[0], "bound")
    ticket = {key: lease[key] for key in ("rid", "in", "out", "timeout_s", "resident_trial_id", "model_id", "context_length", "resident_config_sha256")}
    assert RL.validate_ticket(ticket) == (True, None)
    for field, value in (("model_id", MODELS[1]), ("context_length", 8192), ("resident_config_sha256", "forged"), ("resident_trial_id", "forged")):
        assert not RL.validate_ticket({**ticket, field: value})[0]
    calls = []
    monkeypatch.setattr(M, "_local_response", lambda *_a: calls.append(True))
    model = M.Model.__new__(M.Model)
    request = urllib.request.Request("http://127.0.0.1:1/v1/chat/completions",
        data=json.dumps({"model": MODELS[1], "messages": [], "max_tokens": 256}).encode())
    with M.ticket(lease):
        with pytest.raises(M.Refused, match="resident ticket model"):
            model._gated_fetch(request, 120)
    assert calls == []


def test_disabled_or_expired_trial_ticket_cannot_start_http(env):
    root, _, _ = env
    trial = enable(env)
    lease = reserve(MODELS[0], "late-ticket")
    ticket = {key: lease[key] for key in ("rid", "in", "out", "timeout_s", "resident_trial_id", "model_id", "context_length", "resident_config_sha256")}
    assert not RL.validate_ticket(ticket, now=trial["expires_at"] + 1)[0]
    assert not RL.validate_ticket(ticket, now=trial["expires_at"] - lease["timeout_s"] + 1)[0]
    RL.disable_resident_trial(root, "two-residents", "stop before send")
    assert RL.validate_ticket(ticket) == (False, "resident trial expired or disabled before dispatch")


@pytest.mark.parametrize("bad", ["extra-model", "busy", "processingPrompt", "generating", "unknown-status", "queued", "config-mismatch", "identity-mismatch", "wrong-file", "traversal", "missing-path", "wrong-size", None])
def test_readonly_probe_requires_exact_idle_inventory_and_pinned_sdk_config(env, monkeypatch, bad):
    from types import SimpleNamespace
    from pathlib import Path
    model_root = env[0].parent / "models"
    model_root.mkdir()
    for model in MODELS: (model_root / (model + ".gguf")).write_bytes(b"weights")
    settings = env[0].parent / "lm-settings.json"
    settings.write_text(json.dumps({"downloadsFolder": str(model_root)}))
    monkeypatch.setattr(RL, "LMSTUDIO_SETTINGS", settings)
    monkeypatch.setattr(M, "apply_backend", lambda policy, model: {"model": {
        "file": str(model_root / (model + ".gguf")), "bytes": 7, "sha256": "a" * 64}})
    rows = [{"identifier": model, "modelKey": model, "status": "idle", "queued": 0,
             "contextLength": 4096, "parallel": 1, "path": model + ".gguf", "sizeBytes": 7} for model in MODELS]
    if bad == "extra-model": rows.append(dict(rows[0], identifier="unlisted"))
    if bad in ("busy", "processingPrompt", "generating", "unknown-status"): rows[0]["status"] = bad
    if bad == "queued": rows[0]["queued"] = 1
    if bad == "identity-mismatch": rows[0]["modelKey"] = "alias"
    if bad == "wrong-file": rows[0]["path"] = MODELS[1] + ".gguf"
    if bad == "traversal": rows[0]["path"] = "../models/" + MODELS[0] + ".gguf"
    if bad == "missing-path": del rows[0]["path"]
    if bad == "wrong-size": rows[0]["sizeBytes"] = 8
    actions = []
    def process(args, **kwargs):
        if "--request" not in args:
            return SimpleNamespace(stdout=json.dumps(rows))
        request = json.loads(Path(args[-1]).read_text())
        assert request["action"] == "capture" and request["allow_mutation"] is False
        actions.append(request["action"])
        return SimpleNamespace(stdout=json.dumps({"ok": True, "action": "capture", "model": request["model"], "sdk_version": "2.1.0",
            "config": {"contextLength": 8192 if bad == "config-mismatch" else 4096, "maxParallelPredictions": 1}}))
    monkeypatch.setattr(RL.subprocess, "run", process)
    if bad:
        with pytest.raises(RL.Refused): REAL_SNAPSHOT(MODELS, "fixture-sdk", True)
        if bad in ("busy", "processingPrompt", "generating"):
            assert REAL_SNAPSHOT(MODELS, "fixture-sdk", False)[MODELS[0]]["status"] == bad
        elif bad in ("unknown-status", "queued"):
            with pytest.raises(RL.Refused): REAL_SNAPSHOT(MODELS, "fixture-sdk", False)
    else:
        captured = REAL_SNAPSHOT(MODELS, "fixture-sdk", True)
        assert set(captured) == set(MODELS) and actions == ["capture", "capture"]
        assert captured[MODELS[0]]["identity"]["path"] == MODELS[0] + ".gguf"


def test_readonly_probe_roundtrips_utf8_paths_and_sdk_config_on_non_utf8_locale(env, monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace
    model_root = env[0].parent / "résidents-模型"
    model_root.mkdir()
    files = {model: model_root / f"café-模型-{model}.gguf" for model in MODELS}
    for path in files.values(): path.write_bytes(b"weights")
    settings = env[0].parent / "lm-settings-unicode.json"
    settings.write_text(json.dumps({"downloadsFolder": str(model_root)}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(RL, "LMSTUDIO_SETTINGS", settings)
    monkeypatch.setattr(M, "apply_backend", lambda policy, model: {"model": {
        "file": str(files[model]), "bytes": 7, "sha256": "a" * 64}})
    monkeypatch.setattr("shutil.which", lambda name: name)
    rows = [{"identifier": model, "modelKey": model, "status": "idle", "queued": 0,
             "contextLength": 4096, "parallel": 1, "path": files[model].name, "sizeBytes": 7} for model in MODELS]
    config = {"contextLength": 4096, "maxParallelPredictions": 1, "fixture_unicode": "préfixe 模型"}
    captures = []

    def process(args, **kwargs):
        if "--request" in args:
            request = json.loads(Path(args[-1]).read_text(encoding="utf-8"))
            assert request["action"] == "capture" and request["allow_mutation"] is False
            captures.append(request["model"])
            payload = {"ok": True, "action": "capture", "model": request["model"], "sdk_version": "2.1.0", "config": config}
        else:
            payload = rows
        # Model the Windows cp1252 default: explicit encoding must decode the
        # actual UTF-8 JSON bytes for both subprocesses, not just ASCII escapes.
        wire = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        return SimpleNamespace(stdout=wire.decode(kwargs.get("encoding") or "cp1252"))

    monkeypatch.setattr(RL.subprocess, "run", process)
    captured = REAL_SNAPSHOT(MODELS, "fixture-sdk", True)
    assert captures == MODELS
    for model in MODELS:
        assert captured[model]["identity"]["path"] == files[model].name
        assert captured[model]["identity_proof"]["reported_file"] == str(files[model].resolve())
        assert captured[model]["config"] == config


def test_hosted_probe_refuses_before_any_native_read(env, monkeypatch):
    calls = []
    monkeypatch.setattr(RL.subprocess, "run", lambda *_a, **_k: calls.append(True))
    with pytest.raises(RL.Refused, match="registered local"):
        REAL_SNAPSHOT([MODELS[0], "moonshotai/kimi-k3.1-pro"], "fixture-sdk", True)
    assert calls == []


def test_gateway_transport_timeout_preserves_uncertain_trial_occupancy(env, tmp_path, monkeypatch):
    enable(env)
    class TimedOut:
        hosted = False
        endpoint = "http://127.0.0.1:1/v1"
        pol = {"model": {"id": MODELS[0]}}   # production Model identity contract; timeout semantics are the subject
        def __init__(self, *args, **kwargs): pass
        def list_models(self): pass
        def ledger(self): return [{"status": "timeout"}]
        def call(self, *args, **kwargs):
            M._TICKET.get()["used"] = True
            return {"content": "", "usage": {}, "status": "transport_failure"}
    monkeypatch.setattr(M, "Model", TimedOut)
    monkeypatch.setattr(M, "_weights_cached", lambda *_a: None)
    monkeypatch.setattr(MD, "loaded", lambda *_a: True)
    result = M.source_call(env[0], tmp_path / "model", [{"role": "user", "content": "fixture"}],
        "remote-timeout", 1, backend=MODELS[0], out_limit=256, timeout_s=5, resident_trial_id="two-residents")
    assert result["outcome"] == "unknown" and result["status"] == "transport_failure"
    assert RL.operation(None, "remote-timeout")["outcome"] == "unknown"
    with pytest.raises(RL.Refused, match="explicit reconciliation"):
        reserve(MODELS[1], "not-freed")


def test_source_gateway_counts_response_schema_against_resident_context(env, tmp_path):
    enable(env)
    messages = [{"role": "user", "content": "fixture"}]
    schema = {"type": "object", "description": "x" * 10000}
    assert M.prompt_bound(messages, schema) < RL.ROLE_IN
    with pytest.raises(RL.Refused, match="effective context"):
        M.source_call(env[0], tmp_path / "model", messages, "schema-context", 1, backend=MODELS[0],
                      out_limit=1024, timeout_s=5, response_schema=schema, resident_trial_id="two-residents")
    assert RL.operation(None, "schema-context") is None


def test_atomic_competing_requests_cannot_double_book_one_model(env):
    enable(env)
    start = threading.Barrier(3)
    def compete(index):
        start.wait()
        try: return reserve(MODELS[0], "race-" + str(index))
        except RL.Refused: return None
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(compete, range(3)))
    assert len([x for x in results if x]) == 1
    assert len(RL.status(None)["live_leases"]) == 1


def test_two_gateway_requests_are_in_flight_and_accounted_separately(env, tmp_path, monkeypatch):
    root, _, _ = env
    both, release = threading.Event(), threading.Event()
    posts, lock = [], threading.Lock()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args): pass
        def send(self, payload):
            raw = json.dumps(payload).encode()
            self.send_response(200); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
        def do_GET(self): self.send({"data": [{"id": model} for model in MODELS]})
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            with lock:
                posts.append(body)
                if len(posts) == 2: both.set()
            release.wait(8)
            self.send({"model": body["model"], "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}],
                       "usage": {"prompt_tokens": 100, "completion_tokens": 20}})
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True); thread.start()
    endpoint = f"http://127.0.0.1:{httpd.server_port}/v1"
    original_apply = M.apply_backend
    def apply(policy, backend=None, cfg=None):
        result = original_apply(policy, backend, cfg)
        result["model"]["endpoint"] = endpoint
        return result
    monkeypatch.setattr(M, "apply_backend", apply)
    monkeypatch.setattr(M, "approval_problems", lambda *_a, **_k: [])
    monkeypatch.setattr(M, "_weights_cached", lambda *_a, **_k: None)
    monkeypatch.setattr(MD, "loaded", lambda *_a, **_k: True)
    enable(env)
    def call(index):
        return M.source_call(root, tmp_path / f"model-{index}", [{"role": "user", "content": "fixture"}],
                             f"concurrent-{index}", 1, out_limit=256, timeout_s=5,
                             backend=MODELS[index], resident_trial_id="two-residents")
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(call, index) for index in range(2)]
            try:
                assert both.wait(6), [f.exception() for f in futures if f.done()]
                assert len(RL.status(None)["live_leases"]) == 2
            finally:
                release.set()
            results = [future.result(timeout=6) for future in futures]
        assert all(result["status"] == "ok" for result in results)
        assert len(posts) == 2 and {p["model"] for p in posts} == set(MODELS)
        state = RL.status(None)
        assert state["settled"]["calls"] == 2 and state["settled"]["in"] == 200 and state["reserved"] == RL._zero()
        assert M.campaign_attempts()["used"] == 2
    finally:
        release.set(); httpd.shutdown(); httpd.server_close(); thread.join(timeout=1)
