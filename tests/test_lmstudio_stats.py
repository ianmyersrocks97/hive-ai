"""Local HTTP fixture only: no LM Studio/native calls or real canonical writes."""
import copy
import json
import math
import threading
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from hive import discovery as D, m2_model as M, model_dispatch as MD, resource_leases as RL
from hive.storage import Store

MODEL = "openai/gpt-oss-20b"
MESSAGES = [{"role": "system", "content": "Return a brief JSON object."}, {"role": "user", "content": "Inspect the fixture."}]
STATS = {"time_to_first_token": .125, "generation_time": .75, "tokens_per_second": 24.5, "stop_reason": "eosFound"}


def response():
    return {"id": "fixture-request-1", "model": MODEL,
            "choices": [{"message": {"content": '{"ok":true}'}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20}, "stats": dict(STATS),
            "model_info": {"arch": "gpt-oss", "quant": "fixture", "context_length": 4096},
            "runtime": {"name": "fixture-runtime", "version": "fixture"}}


@contextmanager
def server(payload):
    seen = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args): pass
        def send(self, value):
            raw = json.dumps(value).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        def do_GET(self):
            seen.append({"method": "GET", "path": self.path})
            self.send({"data": [{"id": MODEL}]})
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append({"method": "POST", "path": self.path, "body": body})
            self.send(payload)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_port}/v1", seen
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=1)


@pytest.fixture
def canonical(tmp_path, monkeypatch):
    monkeypatch.delenv("HIVE_RESOURCE_FIXTURE", raising=False)
    root = tmp_path / "isolated-canonical"
    Store(root).close()
    cfg = json.loads(RL.AMEND_FILE.read_text(encoding="utf-8"))
    cfg["accounting"]["canonical_store"] = str(root)
    config = tmp_path / "resource.json"
    config.write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.setattr(RL, "AMEND_FILE", config)
    envelope = tmp_path / "envelope.json"
    envelope.write_text(json.dumps({"limits": {"processed_input_tokens": 100000, "output_tokens": 20000},
                                   "operating_window": {"end": "2999-01-01T00:00:00Z"}}), encoding="utf-8")
    RL.migrate(campaign_file=envelope)
    RL.authorize_campaign(root, "stats-fixture", "explicit isolated test")
    monkeypatch.setattr(M, "approval_problems", lambda *_a, **_k: [])
    monkeypatch.setattr(M, "_weights_cached", lambda *_a, **_k: None)
    monkeypatch.setattr(MD, "loaded", lambda *_a, **_k: True)
    return root


def pin_fixture(monkeypatch, endpoint):
    policy = D.pol()
    policy["model"]["endpoint"] = endpoint
    monkeypatch.setattr(D, "pol", lambda: copy.deepcopy(policy))
    return policy


@pytest.mark.parametrize("collect_stats,path", [(False, "/v1/chat/completions"), (True, "/api/v0/chat/completions")])
def test_route_stats_identity_and_exactly_once_accounting(canonical, tmp_path, monkeypatch, collect_stats, path):
    payload = response()
    payload["usage"]["prompt_tokens_details"] = {"cached_tokens": 30}
    with server(payload) as (endpoint, seen):
        policy = pin_fixture(monkeypatch, endpoint)
        result = M.source_call(canonical, tmp_path / "model", MESSAGES, "stats-call", 17,
                               out_limit=64, timeout_s=5, collect_stats=collect_stats)
    assert [r["path"] for r in seen if r["method"] == "GET"] == ["/v1/models"]
    posts = [r for r in seen if r["method"] == "POST"]
    assert len(posts) == 1 and posts[0]["path"] == path
    body = posts[0]["body"]
    assert body["model"] == MODEL and body["messages"] == MESSAGES
    assert body["seed"] == 17 and body["max_tokens"] == 64
    assert body["temperature"] == policy["sampling"]["temperature"] and body["stream"] is False
    assert result["response_model"] == MODEL and result["provider_request_id"] == "fixture-request-1"
    assert result["request_path"] == path and result["stats"] == payload["stats"]
    assert result["runtime"] == payload["runtime"] and result["model_info"] == payload["model_info"]
    assert result["cache_count_available"] is True
    assert result["timing"]["prefill_s"] is None
    assert result["timing"]["clock"] == "monotonic"
    assert result["timing"]["total_wall_s"] >= result["timing"]["request_wall_s"] >= 0
    if collect_stats:
        assert result["measurement_source"] == "lmstudio_api_v0.stats"
        assert result["timing"]["first_token_s"] == .125
        assert result["timing"]["generation_s"] == .75
        assert result["timing"]["tokens_per_second"] == 24.5
    else:
        assert result["measurement_source"] == "openai_compatible_response"
        assert result["timing"]["first_token_s"] is None and result["timing"]["generation_s"] is None
    state = RL.status(canonical)
    assert state["settled"]["calls"] == 1 and state["settled"]["in"] == 100 and state["settled"]["out"] == 20
    assert state["reserved"] == RL._zero()
    with closing(Store(canonical)) as store:
        assert len(store.get(RL.IDX)) == 1
    usage_rows = [json.loads(line) for line in (tmp_path / "model" / "usage-ledger.jsonl").read_text().splitlines()]
    measured = [r for r in usage_rows if r.get("source") == "endpoint_usage"]
    assert len(measured) == 1
    assert measured[0]["fresh_input_tokens"] == 70 and measured[0]["cached_read_tokens"] == 30
    log = json.loads((tmp_path / "model" / "model_calls.jsonl").read_text().splitlines()[0])
    assert log["request_path"] == path and log["stats"] == payload["stats"]
    assert M.campaign_attempts()["used"] == 1


@pytest.mark.parametrize("bad", [-.1, True, "0.5", None, float("inf"), float("nan"), 10 ** 1000])
def test_invalid_provider_timings_stay_raw_but_are_not_surfaced(canonical, tmp_path, monkeypatch, bad):
    payload = response()
    payload["stats"] = {name: bad for name in ("time_to_first_token", "generation_time", "tokens_per_second")}
    with server(payload) as (endpoint, seen):
        pin_fixture(monkeypatch, endpoint)
        result = M.source_call(canonical, tmp_path / "model", MESSAGES, "invalid-stats", 1,
                               out_limit=64, timeout_s=5, collect_stats=True)
    assert result["status"] == "ok" and len([r for r in seen if r["method"] == "POST"]) == 1
    assert all(result["timing"][name] is None for name in ("first_token_s", "generation_s", "tokens_per_second", "prefill_s"))
    raw = result["stats"]["time_to_first_token"]
    assert math.isnan(raw) if type(bad) is float and math.isnan(bad) else raw == bad
    assert result["cache_count_available"] is False
    assert M._usage_tokens(result["usage"]) == (100, 0, 20)  # historical unknown zero remains explicitly unavailable


def test_zero_provider_timings_and_explicit_zero_cache_are_available(canonical, tmp_path, monkeypatch):
    payload = response()
    payload["stats"] = {name: 0 for name in ("time_to_first_token", "generation_time", "tokens_per_second")}
    payload["usage"]["prompt_tokens_details"] = {"cached_tokens": 0}
    with server(payload) as (endpoint, _seen):
        pin_fixture(monkeypatch, endpoint)
        result = M.source_call(canonical, tmp_path / "model", MESSAGES, "zero-stats", 1,
                               out_limit=64, timeout_s=5, collect_stats=True)
    assert result["timing"]["first_token_s"] == result["timing"]["generation_s"] == result["timing"]["tokens_per_second"] == 0
    assert result["cache_count_available"] is True and result["timing"]["prefill_s"] is None


def test_wrong_model_identity_after_stats_request_keeps_unknown_charge(canonical, tmp_path, monkeypatch):
    payload = response()
    payload["model"] = "different-model"
    with server(payload) as (endpoint, seen):
        pin_fixture(monkeypatch, endpoint)
        with pytest.raises(M.DispatchedError, match="reconciliation"):
            M.source_call(canonical, tmp_path / "model", MESSAGES, "wrong-model", 1,
                          out_limit=64, timeout_s=5, collect_stats=True)
    assert [r["path"] for r in seen if r["method"] == "POST"] == ["/api/v0/chat/completions"]
    lease = RL.operation(canonical, "wrong-model")
    assert lease["outcome"] == "unknown" and lease["settled_usage"]["out"] == 64
    with pytest.raises(RuntimeError, match="reconcile"):
        M.source_call(canonical, tmp_path / "model", MESSAGES, "wrong-model", 1,
                      out_limit=64, timeout_s=5, collect_stats=True)


def test_hosted_stats_opt_in_refuses_before_dispatch_or_accounting(tmp_path):
    root = tmp_path / "unused"
    with pytest.raises(M.Refused, match="hosted"):
        M.source_call(root, tmp_path / "model", MESSAGES, "hosted", 1,
                      backend="moonshotai/kimi-k3.1-pro", collect_stats=True)
    assert not root.exists()
    policy = D.pol()
    policy["local_stats"] = True
    policy["model"]["hosted"] = True
    with pytest.raises(M.Refused, match="stats are local-only"):
        M.Model(tmp_path / "unused-model", stub=True, endpoint="http://127.0.0.1:1/v1", pol=policy)
    assert not (tmp_path / "unused-model").exists()
