"""P03 harness proxy: fixture HTTP stubs only (no real model, no :1234). Every test builds its own loopback upstream; the proxy is the unit under test."""
import http.client, json, os, socket, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import pytest
from hive import harness_proxy as HP

MODEL = "openai/gpt-oss-20b"


def test_admission_passes_sdk_and_owned_capture_directory():
    seen = {}
    def reserve(*args, **kwargs):
        seen.update(kwargs)
        return {"rid": "fixture"}
    admission = HP.ResourceAdmission("fixture", model_id=MODEL, context_length=32768,
                                     sdk_root="C:/existing-sdk", reserve=reserve)
    admission.capture_dir = "D:/owned-inv/tmp"
    admission.admit(op_key="op", invocation_id="inv", est_in=100, max_out=100, timeout_s=30)
    assert seen["sdk_root"] == "C:/existing-sdk" and seen["capture_dir"] == "D:/owned-inv/tmp"


class Upstream:
    """Scripted loopback stand-in for LM Studio. mode: ok | nousage | tear | redirect | err500 | err400 | json. `script(k)` -> tool call tuple (id, name, args) or None; k = tool messages so far."""
    def __init__(self, mode="ok", script=None, usage=(1000, 20), model=MODEL):
        self.mode, self.script, self.usage, self.calls, self.lock = mode, script or (lambda k: None), usage, [], threading.Lock()
        self.model = model
        up = self
        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            def log_message(self, *a): pass
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                with up.lock: up.calls.append(body)
                k = sum(1 for m in body["messages"] if m.get("role") == "tool"); n = len(up.calls)
                if up.mode == "redirect": self.send_response(302); self.send_header("Location", "http://127.0.0.1:9/evil"); self.send_header("Content-Length", "0"); self.end_headers(); return
                if up.mode in ("err500", "err400"):
                    b = b'{"error":"boom"}'; self.send_response(500 if up.mode == "err500" else 400); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b); return
                base = {"id": f"chatcmpl-{n}", "model": up.model}
                if up.mode == "json":
                    b = json.dumps(dict(base, choices=[{"message": {"role": "assistant", "content": "hi"}, "finish_reason": "stop"}], usage={"prompt_tokens": up.usage[0], "completion_tokens": up.usage[1]})).encode()
                    self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b); return
                self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.send_header("Transfer-Encoding", "chunked"); self.end_headers()
                def w(o):
                    d = ("data: " + (o if isinstance(o, str) else json.dumps(o)) + "\n\n").encode(); self.wfile.write(b"%x\r\n%s\r\n" % (len(d), d)); self.wfile.flush()
                tc = up.script(k)
                if tc: w(dict(base, choices=[{"index": 0, "delta": {"role": "assistant", "tool_calls": [{"index": 0, "id": tc[0], "type": "function", "function": {"name": tc[1], "arguments": json.dumps(tc[2])}}]}, "finish_reason": None}]))
                else: w(dict(base, choices=[{"index": 0, "delta": {"role": "assistant", "content": "all done"}, "finish_reason": None}]))
                if up.mode == "tear":   # the connection dies after output started: the model may have run
                    self.connection.shutdown(socket.SHUT_RDWR); return
                w(dict(base, choices=[{"index": 0, "delta": {}, "finish_reason": "tool_calls" if tc else "stop"}]))
                if up.mode != "nousage": w(dict(base, choices=[], usage={"prompt_tokens": up.usage[0] + k, "completion_tokens": up.usage[1], "total_tokens": up.usage[0] + up.usage[1] + k, "prompt_tokens_details": {"cached_tokens": 5}}))
                w("[DONE]"); self.wfile.write(b"0\r\n\r\n")
        self.server = HP._Quiet(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_address[1]

    def close(self): self.server.shutdown(); self.server.server_close()


class Adm:
    """Admission double with the ResourceAdmission surface; records every lease and settle."""
    def __init__(self, refuse=None): self.log, self.refuse, self.completions = [], refuse, []
    def admit(self, **k):
        if self.refuse: raise HP.AdmissionRefused(self.refuse)
        self.log.append(("admit", k)); return {"rid": f"L{len(self.log)}", "in": k["est_in"], "out": k["max_out"]}
    def settle(self, lease, usage, outcome, active_s, *, completion_observed):
        self.log.append(("settle", lease["rid"], usage, outcome)); self.completions.append(completion_observed)
    def settles(self): return [e for e in self.log if e[0] == "settle"]


@pytest.fixture
def up():
    made = []
    def mk(*a, **k): u = Upstream(*a, **k); made.append(u); return u
    yield mk
    for u in made: u.close()


@pytest.fixture
def proxy(tmp_path):
    made = []
    def mk(upstream, adm=None, **k):
        kw = dict(invocation_id="op#inv-1", request_digest="a" * 64, model_id=MODEL, admission=adm or Adm(), ledger_path=tmp_path / "led.jsonl", deadline_ts=time.time() + 60, upstream=("127.0.0.1", upstream.port))
        kw.update(k); p = HP.HarnessProxy(**kw).start(); made.append(p); return p
    yield mk
    for p in made: p.stop()


def post(px, body, token=None, path="/v1/chat/completions", method="POST"):
    c = http.client.HTTPConnection("127.0.0.1", px.server.server_address[1], timeout=30)
    h = {"Content-Type": "application/json", "Authorization": "Bearer " + (px.token if token is None else token)}
    c.request(method, path, json.dumps(body) if body is not None else None, h)
    r = c.getresponse(); d = r.read(); c.close(); return r.status, d


def msg(content="hi", **kw): return dict({"model": MODEL, "messages": [{"role": "user", "content": content}], "stream": True}, **kw)


def test_stream_roundtrip_binds_invocation_leases_each_request_and_captures_real_usage(up, proxy):
    u, adm = up(), Adm(); px = proxy(u, adm)
    code, data = post(px, msg(tools=[{"type": "function", "function": {"name": "edit", "parameters": {"type": "object"}}}]))
    assert code == 200 and b"all done" in data and data.rstrip().endswith(b"[DONE]")
    assert u.calls[0]["stream_options"] == {"include_usage": True} and u.calls[0]["max_tokens"] == 4096    # streaming usage forced; output cap applied
    rec = [r for r in px.records if r["state"] == "DONE"][0]
    assert rec["invocation_id"] == "op#inv-1" and rec["request_digest"] == "a" * 64 and rec["response_id"] == "chatcmpl-1" and rec["response_model"] == MODEL
    assert rec["usage"]["prompt_tokens"] == 1000 and rec["lease_outcome"] == "ok" and rec["est_in"] > 0 and rec["call_digest"] != rec["upstream_digest"]
    assert adm.log[0][0] == "admit" and adm.log[0][1]["op_key"] == "harness:op#inv-1:1" and adm.settles()[0][3] == "ok" and adm.settles()[0][2]["prompt_tokens"] == 1000
    s = px.summary()
    assert s["coverage"] == "complete" and (s["in"], s["out"], s["cache_read"], s["cache_write"]) == (1000, 20, 5, None) and s["semantics"] == HP.SOURCE and not s["frozen"]


def test_admission_covers_the_whole_assembled_request_tools_included(up, proxy):
    u, adm = up(), Adm(); px = proxy(u, adm, context_length=4000, max_out=1000)
    big_tools = [{"type": "function", "function": {"name": f"t{i}", "description": "x" * 500, "parameters": {"type": "object"}}} for i in range(30)]   # tools alone ~15k chars
    code, data = post(px, msg("short", tools=big_tools))
    assert code == 400 and b"context_length_exceeded" in data
    assert u.calls == [] and adm.log == []                           # nothing admitted, nothing sent
    small = post(px, msg("short"))[0]
    assert small == 200 and adm.log[0][1]["est_in"] + adm.log[0][1]["max_out"] <= 4000
    assert HP.estimate_tokens(msg("short", tools=big_tools)) > HP.estimate_tokens(msg("short")) + 3000


def test_output_cap_is_clamped_and_recorded(up, proxy):
    u = up(); px = proxy(u, max_out=512)
    post(px, msg(max_tokens=99999)); post(px, msg(max_tokens=100, max_completion_tokens=5))
    assert [c["max_tokens"] for c in u.calls] == [512, 100] and all("max_completion_tokens" not in c for c in u.calls)
    assert [r["clamped"] for r in px.records if r["state"] == "DONE"] == [True, False]


def test_token_route_model_and_shape_are_enforced_before_anything_is_sent(up, proxy):
    u, adm = up(), Adm(); px = proxy(u, adm)
    assert post(px, msg(), token="wrong")[0] == 401
    assert post(px, msg(model="other/model"))[0] == 400 and post(px, msg(n=2))[0] == 400
    assert post(px, msg(), path="/v1/completions")[0] == 404 and post(px, msg(), path="/v1/embeddings")[0] == 404 and post(px, None, path="/api/v0/models", method="GET")[0] == 404
    code, data = post(px, None, path="/v1/models", method="GET")
    assert code == 200 and json.loads(data)["data"][0]["id"] == MODEL            # answered locally, not forwarded
    assert u.calls == [] and adm.log == []


def test_upstream_pin_must_be_loopback_literal_and_fixed_port(tmp_path):
    for bad in (("example.com", 1234), ("192.168.1.9", 1234), ("127.0.0.1", 0), ("127.0.0.1", "1234")):
        with pytest.raises(ValueError): HP.HarnessProxy(invocation_id="i", request_digest="a" * 64, model_id=MODEL, admission=Adm(), ledger_path=tmp_path / "l", deadline_ts=time.time() + 5, upstream=bad)


def test_admission_refusal_sends_nothing_and_is_recorded(up, proxy):
    u = up(); px = proxy(u, Adm(refuse="another lease is live"))
    code, data = post(px, msg())
    assert code == 429 and b"another lease is live" in data and u.calls == []
    assert [r["state"] for r in px.records] == ["REFUSED"] and px.summary()["coverage"] == "none"


def test_missing_shared_api_is_a_visible_refusal_not_a_silent_category_misuse(up, proxy, tmp_path, monkeypatch):
    from hive import resource_leases as RL
    monkeypatch.delattr(RL, "reserve_harness", raising=False)
    u = up(); px = proxy(u, HP.ResourceAdmission(tmp_path / "st", model_id=MODEL, context_length=32768))
    code, data = post(px, msg())
    assert code == 429 and b"resource_leases.reserve_harness is missing" in data and u.calls == []


def test_resource_admission_calls_the_named_api_and_settles_existing_settle(up, proxy, tmp_path):
    seen = {}
    def reserve(store, op, i, o, t, **kw): seen["r"] = (store, op, i, o, t, kw); return {"rid": "rf-x", "in": i, "out": o}
    def settle(store, rid, i, o, a, *, completion_observed, outcome): seen["s"] = (store, rid, i, o, outcome, completion_observed)
    u = up(); px = proxy(u, HP.ResourceAdmission("STORE", model_id=MODEL, context_length=32768, fixture=True, reserve=reserve, settle=settle))
    assert post(px, msg())[0] == 200
    store, op, i, o, t, kw = seen["r"]
    assert (store, op, o) == ("STORE", "harness:op#inv-1:1", 4096) and kw == {"model_id": MODEL, "context_length": 32768, "invocation_id": "op#inv-1", "fixture": True} and 0 < t <= 60
    assert seen["s"][:2] == ("STORE", "rf-x") and seen["s"][4] == "ok" and seen["s"][2] == 1000          # measured, not reserved
    assert seen["s"][5] is True


def test_reused_reservation_is_never_dispatched(up, proxy):
    u = up(); px = proxy(u, HP.ResourceAdmission("S", model_id=MODEL, context_length=32768, reserve=lambda *a, **k: {"rid": "r", "in": 1, "out": 1, "reused": True}, settle=lambda *a: None))
    assert post(px, msg())[0] == 429 and u.calls == []


def test_torn_stream_is_unknown_keeps_full_reservation_freezes_and_never_replays(up, proxy):
    u, adm = up("tear"), Adm(); px = proxy(u, adm)
    with pytest.raises((http.client.IncompleteRead, OSError)): post(px, msg())   # the harness sees a BROKEN stream, never a clean end
    assert [r["state"] for r in px.records] == ["DISPATCHED", "UNKNOWN"] and px.frozen
    assert adm.settles()[0][3] == "unknown" and adm.settles()[0][2] is None                  # settle: no usage invented, outcome unknown (owner keeps the FULL reservation charged)
    assert adm.completions == [False]
    n = len(u.calls); code, data = post(px, msg()); assert code == 422 and b"hive_invocation_frozen" in data and len(u.calls) == n and len(adm.log) == 2
    s = px.summary()
    assert s["coverage"] == "unknown" and s["in"] is None and s["out"] is None and s["unknown_calls"] == 1 and s["uncertain_ordinals"] == [1]


def test_terminal_unknown_stays_frozen_after_restart(up, proxy):
    u = up("tear"); first = proxy(u)
    with pytest.raises((http.client.IncompleteRead, OSError)): post(first, msg())
    assert first.stop()
    again = proxy(u)
    assert again.frozen and again.summary()["uncertain_ordinals"] == [1]
    assert post(again, msg())[0] == 422 and len(u.calls) == 1


def test_pending_dispatch_counts_as_unknown_usage_instead_of_complete():
    records = [{"ordinal": 1, "state": "DONE", "usage": {"prompt_tokens": 12, "completion_tokens": 3}},
               {"ordinal": 2, "state": "DISPATCHED"}]
    s = HP.usage_summary(records)
    assert s["coverage"] == "partial" and s["in"] is None and s["out"] is None and s["unknown_calls"] == 1


def test_waiting_request_rechecks_freeze_after_first_call_tears(up, proxy):
    entered, release, waiting = threading.Event(), threading.Event(), threading.Event()
    def slow(k): entered.set(); assert release.wait(5)
    u = up("tear", script=slow); px = proxy(u)
    gate = px._gpu
    class Gate:
        def acquire(self, *a, **k):
            if entered.is_set(): waiting.set()
            return gate.acquire(*a, **k)
        def release(self): return gate.release()
    px._gpu = Gate()
    results = {}
    def call(n):
        try: results[n] = post(px, msg())
        except (http.client.IncompleteRead, OSError) as e: results[n] = type(e).__name__
    a = threading.Thread(target=call, args=(1,)); b = threading.Thread(target=call, args=(2,))
    a.start(); assert entered.wait(5); b.start(); assert waiting.wait(5); release.set()
    a.join(5); b.join(5)
    assert not a.is_alive() and not b.is_alive()
    assert results[2][0] == 422 and len(u.calls) == 1


def test_stop_reports_a_handler_still_writing_until_it_exits(up, proxy):
    entered, release = threading.Event(), threading.Event()
    def slow(k): entered.set(); assert release.wait(5)
    u = up(script=slow); px = proxy(u)
    def call():
        try: post(px, msg())
        except (http.client.IncompleteRead, OSError): pass
    t = threading.Thread(target=call); t.start(); assert entered.wait(5)
    assert px.stop(timeout=0) is False
    release.set(); t.join(5)
    assert px.server.wait_handlers(5) and px.stop(timeout=0) is True


def test_ledger_cannot_be_reused_for_a_different_request(up, proxy, tmp_path):
    u = up(); px = proxy(u); post(px, msg()); assert px.stop()
    with pytest.raises(ValueError, match="request_digest"):
        proxy(u, request_digest="b" * 64)


def test_dispatched_without_terminal_record_stays_uncertain_across_a_proxy_restart(up, proxy, tmp_path):
    led = tmp_path / "led.jsonl"; led.write_text(json.dumps({"ordinal": 1, "state": "DISPATCHED", "op_key": "harness:op#inv-1:1"}) + "\n" + '{"ordinal": 2, "sta')  # crash + torn last line
    u = up(); px = proxy(u, ledger_path=led)
    assert px.frozen and HP.uncertain_calls(px.records) == [1]
    assert post(px, msg())[0] == 422 and u.calls == []
    assert px.summary()["uncertain_ordinals"] == [1]


def test_completed_without_usage_is_unknown_never_zero(up, proxy):
    u, adm = up("nousage"), Adm(); px = proxy(u, adm)
    assert post(px, msg())[0] == 200
    r = px.records[-1]; assert r["state"] == "DONE_USAGE_UNKNOWN" and r["usage"] is None and not px.frozen   # finished: later requests are allowed
    assert adm.settles()[0][3] == "unknown"
    assert adm.completions == [True]
    s = px.summary(); assert s["coverage"] == "unknown" and s["in"] is None and s["known_in"] == 0 and s["unknown_calls"] == 1


@pytest.mark.parametrize("mode,stream", [("ok", True), ("json", False)])
@pytest.mark.parametrize("model", ["wrong/resident", None])
def test_response_identity_mismatch_freezes_without_losing_usage_or_holding_finished_slot(up, proxy, mode, stream, model):
    u, adm = up(mode, model=model), Adm(); px = proxy(u, adm)
    code, _ = post(px, msg(stream=stream))
    assert code == (200 if stream else 502)
    r = px.records[-1]
    assert r["state"] == "MODEL_MISMATCH" and r["completion_observed"] and r["usage"]["prompt_tokens"] == 1000
    assert adm.completions == [True] and adm.settles()[0][2] == r["usage"]
    s = px.summary()
    assert s["frozen"] and s["model_mismatch_ordinals"] == [1] and s["uncertain_ordinals"] == [] and s["coverage"] == "complete"
    assert post(px, msg())[0] == 422 and len(u.calls) == 1
    assert px.stop()
    again = proxy(u, adm)
    assert post(again, msg())[0] == 422 and len(u.calls) == 1 and again.summary()["model_mismatch_ordinals"] == [1]


def test_partial_coverage_does_not_pretend_to_be_complete(up, proxy):
    u = up(); px = proxy(u)
    post(px, msg()); u.mode = "nousage"; post(px, msg())
    s = px.summary(); assert s["coverage"] == "partial" and s["in"] is None and s["known_in"] == 1000 and s["calls"] == 2 and s["calls_with_usage"] == 1


def test_non_stream_json_is_relayed_and_measured(up, proxy):
    u = up("json"); px = proxy(u)
    code, data = post(px, msg(stream=False))
    assert code == 200 and json.loads(data)["choices"][0]["message"]["content"] == "hi" and px.summary()["coverage"] == "complete" and "stream_options" not in u.calls[0]


def test_redirect_is_never_followed_and_5xx_is_uncertain_but_4xx_is_a_known_rejection(up, proxy):
    adm = Adm(); px = proxy(up("redirect"), adm)
    code, _ = post(px, msg()); assert code == 502 and px.records[-1]["state"] == "REJECTED" and not px.frozen and adm.settles()[0][3] == "error" and adm.settles()[0][2] == {"prompt_tokens": 0, "completion_tokens": 0}
    adm4 = Adm(); px4 = proxy(up("err400"), adm4)
    code, data = post(px4, msg()); assert code == 400 and b"boom" in data and px4.records[-1]["state"] == "REJECTED"
    adm5 = Adm(); px5 = proxy(up("err500"), adm5)
    post(px5, msg()); assert px5.frozen and adm5.settles()[0][3] == "unknown"


def test_connection_refused_means_nothing_was_sent(proxy, tmp_path):
    import socket
    s = socket.socket(); s.bind(("127.0.0.1", 0)); dead = s.getsockname()[1]; s.close()
    class Gone:  port = dead
    adm = Adm(); px = proxy(Gone, adm)
    code, _ = post(px, msg()); assert code == 503 and px.records[-1]["state"] == "NOT_SENT" and not px.frozen and adm.settles()[0][2] == {"prompt_tokens": 0, "completion_tokens": 0}


def test_deadline_and_cancel_stop_new_requests_before_admission(up, proxy):
    u, adm = up(), Adm(); px = proxy(u, adm, deadline_ts=time.time() - 1)
    assert post(px, msg())[0] == 408 and adm.log == []
    px2 = proxy(u, adm); px2.cancel(); assert post(px2, msg())[0] == 422 and u.calls == []


def test_requests_serialize_one_upstream_call_at_a_time(up, proxy):
    live, peak = [0], [0]
    def slow(k):
        live[0] += 1; peak[0] = max(peak[0], live[0]); time.sleep(0.15); live[0] -= 1; return None
    u = up(script=slow); px = proxy(u)
    ts = [threading.Thread(target=post, args=(px, msg())) for _ in range(3)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert peak[0] == 1 and px.summary()["calls"] == 3 and px.wait_idle(5)


def test_ledger_is_durable_jsonl_with_dispatch_before_terminal(up, proxy, tmp_path):
    px = proxy(up()); post(px, msg())
    lines = [json.loads(l) for l in (tmp_path / "led.jsonl").read_text().splitlines()]
    assert [l["state"] for l in lines] == ["DISPATCHED", "DONE"] and lines[0]["lease"] == "L1" and lines[0]["upstream_digest"] == lines[1]["upstream_digest"]


def test_known_rejection_does_not_erase_measured_usage(up, proxy):
    u = up(); px = proxy(u)
    post(px, msg()); u.mode = "err400"; post(px, msg())
    s = px.summary()
    assert s["coverage"] == "complete" and s["in"] == 1000 and s["out"] == 20
    assert s["calls_with_usage"] == 1 and s["known_zero_calls"] == 1 and s["unknown_calls"] == 0


def test_dispatch_write_failure_releases_known_unsent_lease(up, proxy, monkeypatch):
    u, adm = up(), Adm(); px = proxy(u, adm)
    def failed(rec): px.frozen = True; raise OSError("disk full")
    monkeypatch.setattr(px, "_append", failed)
    assert post(px, msg())[0] == 507 and not u.calls
    assert adm.settles()[0][2:] == ({"prompt_tokens": 0, "completion_tokens": 0}, "error")
