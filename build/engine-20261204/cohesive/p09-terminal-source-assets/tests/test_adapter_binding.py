"""P09 exact adapter request/response binding through the ORDINARY HIVE client (m2_model.Model, loopback stub) against the real adapter HTTP
boundary (adapter_runtime.Serving + make_server) with a fake engine. No torch. Covers: pinned identity echoed and verified, base/adapter/tokenizer/template/runtime
mismatches refused before generation, unpinned requests refused, per-request adapter state serialized under one lock, reset-to-base on failure, poisoned engine
refusal, fresh-prefill cache report with unknown native cache retained, and unchanged behaviour for ordinary (unbound) policies."""
import json, threading, time
import pytest

from hive import adapter_runtime as AR
from hive import m2_model as M
from hive import m2_workflow as W
from hive import model_registry as MR

BASE, TOK, TPL, RT, BASE_ID = ("1" * 64, "2" * 64, "3" * 64, "4" * 64, "7" * 64)
ADAPTER, ADAPTER_SHA = "5" * 64, "6" * 64
LABEL = "fake-base"
DISPATCH = "hive/fake-peft"


class FakeEngine:
    """Adapter-state machine with the same contract as PeftEngine; records overlap, selected states and injected failures."""
    def __init__(self):
        self.current, self.active, self.max_active, self.log = "base", 0, 0, []
        self.fail_run = self.fail_reset = False
        self.guard = threading.Lock()

    def identity(self):
        return {"base_id": BASE_ID, "base_sha256": BASE, "tokenizer_sha256": TOK, "template_sha256": TPL, "runtime_sha256": RT, "adapters": {ADAPTER: ADAPTER_SHA},
                "labels": {LABEL: None, LABEL + "@" + ADAPTER[:12]: ADAPTER}, "dispatch_label": DISPATCH}

    def state(self): return self.current

    def reset_base(self):
        if self.fail_reset: raise RuntimeError("reset exploded")
        self.current = "base"

    def run(self, adapter_id, messages, params):
        with self.guard:
            self.active += 1; self.max_active = max(self.max_active, self.active)
        try:
            self.current = adapter_id or "base"
            time.sleep(0.03)
            self.log.append(self.current)
            if params.get("fault") or self.fail_run: raise RuntimeError("boom after selection")
            text = ("ADAPTED:" if adapter_id else "BASE:") + messages[-1]["content"]
            return {"content": text, "prompt_tokens": 7, "completion_tokens": 3, "finish": "stop"}
        finally:
            with self.guard: self.active -= 1


def binding(adapter=True, **over):
    b = {"base_id": BASE_ID, "base_sha256": BASE, "tokenizer_sha256": TOK, "template_sha256": TPL, "runtime_sha256": RT, "adapter_id": ADAPTER if adapter else None, "adapter_sha256": ADAPTER_SHA if adapter else None}
    return dict(b, **over)


@pytest.fixture
def served():
    engine = FakeEngine(); serving = AR.Serving(engine, allow_faults=True); server = AR.make_server(serving)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield engine, serving, f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown(); server.server_close()


def client(tmp_path, url, bind, model_id=None, tag="c"):
    pol = W.load_policy()
    pol["model"] = {"id": model_id or (LABEL + "@" + ADAPTER[:12] if bind and bind["adapter_id"] else LABEL), "endpoint": url + "/v1", "context": 4096}
    if bind is not None: pol["model"]["adapter_binding"] = bind
    pol["sampling"] = dict(pol["sampling"], temperature=0.0, max_tokens=16)
    pol.update(transport_retries=0, call_timeout_s=30)
    return M.Model(tmp_path / tag, stub=True, endpoint=url + "/v1", pol=pol)


MSG = [{"role": "user", "content": "hello"}]


def test_pinned_requests_run_base_and_adapter_and_echo_is_verified(served, tmp_path):
    engine, _, url = served
    a = client(tmp_path, url, binding(True), tag="a").call("probe", MSG, 1)
    b = client(tmp_path, url, binding(False), tag="b").call("probe", MSG, 1)
    assert a["content"] == "ADAPTED:hello" and b["content"] == "BASE:hello"
    assert a["adapter_binding_verified"] is True and b["adapter_binding_verified"] is True
    assert a["usage"] == {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10} and a["cache_count_available"] is False  # native usage exact; native cache count unknown, not zero
    assert a["hive_cache"]["prefill"] == "fresh" and a["hive_cache"]["cached_tokens"] is None and a["hive_cache"]["native_cache_proof"] is False
    assert engine.state() == "base"  # restored after every request
    sent = json.loads((tmp_path / "a" / "model_calls.jsonl").read_text().splitlines()[0])["request_body"]
    assert json.loads(sent)["hive_binding"] == binding(True)


def test_unbound_policy_requests_are_byte_identical_to_before(tmp_path):
    pol = W.load_policy()
    plain = M.Model(tmp_path / "p", stub=True, endpoint="http://127.0.0.1:1/v1", pol=json.loads(json.dumps(pol)))
    assert "hive_binding" not in plain.body(MSG, 3) and plain._adapter_binding() is None
    body = plain.body(MSG, 3)
    assert set(body) == {"model", "messages", "temperature", "top_p", "top_k", "max_tokens", "stream", "n", "repeat_penalty", "frequency_penalty", "presence_penalty", "seed"}
    pol["model"] = dict(pol["model"], adapter_binding=binding(True))
    bound = M.Model(tmp_path / "q", stub=True, endpoint="http://127.0.0.1:1/v1", pol=pol).body(MSG, 3)
    assert {k: v for k, v in bound.items() if k != "hive_binding"} == body


def test_every_identity_mismatch_is_refused_before_generation(served, tmp_path):
    engine, _, url = served
    for field, value in (("base_id", "9" * 64), ("base_sha256", "9" * 64), ("tokenizer_sha256", "9" * 64), ("template_sha256", "9" * 64), ("runtime_sha256", "9" * 64), ("adapter_sha256", "9" * 64), ("adapter_id", "9" * 64)):
        r = client(tmp_path, url, binding(True, **{field: value}), tag="m" + field).call("probe", MSG, 1)
        assert r["status"] == "transport_failure", field
        row = json.loads((tmp_path / ("m" + field) / "model_calls.jsonl").read_text().splitlines()[-1])
        assert row["http_status"] == 409, field
    wrong_label = client(tmp_path, url, binding(False), model_id=LABEL + "@" + ADAPTER[:12], tag="label").call("probe", MSG, 1)
    assert wrong_label["status"] == "transport_failure"
    assert engine.log == []  # nothing ever reached generation


def test_unpinned_or_malformed_binding_is_refused_not_defaulted(served, tmp_path):
    engine, _, url = served
    status, obj = AR._post(url + "/v1/chat/completions", {"model": LABEL, "messages": MSG})
    assert status == 400 and "not explicitly pinned" in obj["error"]
    nobase = {k: v for k, v in binding(True).items() if k != "base_id"}
    for bad in ({"base_sha256": BASE}, nobase, dict(binding(True), adapter_sha256=None), dict(binding(False), extra=1), "x"):
        assert AR._post(url + "/v1/chat/completions", {"model": LABEL, "messages": MSG, "hive_binding": bad})[0] == 400
    with pytest.raises(M.Refused, match="invalid"): client(tmp_path, url, dict(binding(True), adapter_id=None), tag="bad").body(MSG, 1)
    assert engine.log == []


def test_client_refuses_a_response_whose_echoed_binding_differs(tmp_path, monkeypatch):
    engine = FakeEngine(); serving = AR.Serving(engine)
    real = serving.chat
    def lying(body, score_text=None):
        status, obj = real(body, score_text)
        if status == 200: obj["hive_binding"] = dict(obj["hive_binding"], adapter_id=None, adapter_sha256=None)  # serves the adapter but claims the base
        return status, obj
    serving.chat = lying
    server = AR.make_server(serving); threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}"
        with pytest.raises(M.Invalidated, match="binding echo"): client(tmp_path, url, binding(True), tag="lie").call("probe", MSG, 1)
        rows = [json.loads(l) for l in (tmp_path / "lie" / "model_calls.jsonl").read_text().splitlines()]
        assert rows[-1]["status"] == "ok" and "hive_binding" in rows[-1]["response_text"]  # the evidence is retained even though the call is refused
    finally:
        server.shutdown(); server.server_close()


def test_concurrent_adapter_selection_is_serialized_and_isolated(served, tmp_path):
    engine, _, url = served
    results, order = {}, [True, False, True, True, False, False, True, False]
    def go(i):
        results[i] = client(tmp_path, url, binding(order[i]), tag=f"t{i}").call("probe", MSG, 1)
    threads = [threading.Thread(target=go, args=(i,)) for i in range(len(order))]
    [t.start() for t in threads]; [t.join() for t in threads]
    assert engine.max_active == 1  # PEFT set_adapter state is process-global: one request at a time
    assert all(results[i]["content"] == ("ADAPTED:hello" if order[i] else "BASE:hello") for i in results)  # no request ever saw another's adapter
    assert max(r["hive_engine"]["lock_wait_s"] for r in results.values()) > 0 and engine.state() == "base"


def test_failure_resets_to_base_and_a_failed_reset_poisons_the_engine(served, tmp_path):
    engine, serving, url = served
    status, obj = AR._post(url + "/v1/chat/completions", {"model": LABEL + "@" + ADAPTER[:12], "messages": MSG, "hive_binding": binding(True), "hive_fault": "after_set_adapter"})
    assert status == 500 and obj["hive_engine"]["reset_to_base"] is True and obj["hive_engine"]["adapter_state_before"] == "base" and engine.state() == "base"
    assert client(tmp_path, url, binding(False), tag="after").call("probe", MSG, 1)["content"] == "BASE:hello"  # next request is unaffected
    engine.fail_reset = True
    status, obj = AR._post(url + "/v1/chat/completions", {"model": LABEL, "messages": MSG, "hive_binding": binding(False)})
    assert status == 200 or status == 500
    engine.fail_reset = False
    status, obj = AR._post(url + "/v1/chat/completions", {"model": LABEL, "messages": MSG, "hive_binding": binding(False)})
    assert status == 503 and "poisoned" in obj["error"] and serving.poisoned  # never serve from an engine whose state is not provably base
    assert AR._get(url + "/hive/identity")["poisoned"]


def test_fault_injection_is_off_unless_the_server_was_started_with_it(tmp_path):
    engine = FakeEngine(); server = AR.make_server(AR.Serving(engine)); threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}"
        assert AR._post(url + "/v1/chat/completions", {"model": LABEL, "messages": MSG, "hive_binding": binding(False), "hive_fault": "after_set_adapter"})[0] == 400
    finally:
        server.shutdown(); server.server_close()


def test_cache_decision_never_claims_reuse_without_native_proof():
    d = AR.cache_decision("k1", "k2")
    assert d == {"reuse": False, "prefill": "fresh", "cached_tokens": None, "native_cache_proof": False, "invalidated_previous": True, "reason": "runtime exposes no native prefix cache"}
    assert AR.cache_decision(None, "k")["invalidated_previous"] is False


def test_binding_helpers_validate_identity_shape():
    assert AR.validate_binding(binding(True)) == binding(True)
    base = {"id": BASE_ID, "base_sha256": BASE, "tokenizer_sha256": TOK, "template_sha256": TPL}
    assert AR.make_binding(base, {"id": ADAPTER, "adapter_sha256": ADAPTER_SHA}, RT) == binding(True)
    assert AR.make_binding(base, None, RT) == binding(False)
    assert AR.binding_mismatch(binding(True), {"base_id": BASE_ID, "base_sha256": BASE, "tokenizer_sha256": TOK, "template_sha256": TPL, "runtime_sha256": "0" * 64}, {ADAPTER: ADAPTER_SHA}) == ["runtime_sha256"]
    assert MR.is_sha256(MR.digest({"a": 1}))


def test_dispatch_label_serves_any_exact_pin_but_aliases_stay_strict(served, tmp_path):
    engine, serving, url = served
    assert DISPATCH in [m["id"] for m in AR._get(url + "/v1/models")["data"]]
    a = client(tmp_path, url, binding(True), model_id=DISPATCH, tag="da").call("probe", MSG, 1)  # the generic label + the full adapter pin
    b = client(tmp_path, url, binding(False), model_id=DISPATCH, tag="db").call("probe", MSG, 1)  # the generic label + the base-only pin
    assert (a["content"], b["content"]) == ("ADAPTED:hello", "BASE:hello") and a["adapter_binding_verified"] and b["adapter_binding_verified"]
    post = lambda body: AR._post(url + "/v1/chat/completions", body)[0]
    assert post({"model": DISPATCH, "messages": MSG}) == 400  # generic label still needs a full validated binding
    assert post({"model": DISPATCH, "messages": MSG, "hive_binding": binding(True, adapter_sha256="9" * 64)}) == 409
    assert post({"model": DISPATCH, "messages": MSG, "hive_binding": binding(True, base_id="9" * 64)}) == 409
    assert post({"model": LABEL + "@" + ADAPTER[:12], "messages": MSG, "hive_binding": binding(False)}) == 409  # adapter-specific alias with the wrong pin: still strict
    assert post({"model": "someone-elses-model", "messages": MSG, "hive_binding": binding(True)}) == 409


def test_serving_state_is_physical_not_a_label_the_engine_wrote(served, tmp_path):
    engine, serving, url = served
    engine.state = lambda: "base" if engine.current == "base" else "mixed:x"  # an engine whose reset leaves a LoRA layer enabled
    engine.reset_base = lambda: None
    status, obj = AR._post(url + "/v1/chat/completions", {"model": LABEL + "@" + ADAPTER[:12], "messages": MSG, "hive_binding": binding(True)})
    assert status == 200 and obj["hive_engine"]["adapter_state_after"] == "UNKNOWN" and serving.poisoned  # the reset did not physically restore the base -> poisoned, not "base"
    assert AR._post(url + "/v1/chat/completions", {"model": LABEL, "messages": MSG, "hive_binding": binding(False)})[0] == 503


class FakeLayer:
    def __init__(self, disabled, active): self.lora_A, self.disable_adapters, self.active_adapters = {}, disabled, active


def test_lora_layer_state_is_derived_from_the_layers_themselves():
    names = {"aX": "ID-X", "aY": "ID-Y"}
    state = lambda *layers: AR.lora_layer_state(list(layers) + [object()], names)
    assert state(FakeLayer(True, ["aX"]), FakeLayer(True, ["aX"])) == "base"            # all disabled (a stale active name is irrelevant)
    assert state(FakeLayer(False, ["aX"]), FakeLayer(False, ["aX"])) == "ID-X"
    assert state(FakeLayer(False, ["aX"]), FakeLayer(True, ["aX"])) == "ID-X"
    assert state(FakeLayer(True, ["aX"]), FakeLayer(False, ["aY"])) == "ID-Y"
    assert state(FakeLayer(False, ["aX"]), FakeLayer(False, ["aY"])).startswith("mixed:")  # one layer disabled is not enough, mixed adapters never pass as base
    assert state(FakeLayer(False, ["aX", "aY"])).startswith("mixed:")
    assert state(FakeLayer(False, ["zzz"])).startswith("mixed:")
    assert AR.lora_layer_state([object()], names) == "unverifiable"                      # no LoRA layer at all can never certify "base"


def test_server_port_is_optional_and_fixture_default_is_unchanged(tmp_path):
    engine = FakeEngine(); server = AR.make_server(AR.Serving(engine))
    try: assert server.server_address[1] > 0  # default 0: any free loopback port
    finally: server.server_close()
    import socket
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    pinned = AR.make_server(AR.Serving(engine), port=port)
    try: assert pinned.server_address[1] == port
    finally: pinned.server_close()
    with pytest.raises(ValueError): AR.make_server(AR.Serving(engine), host="0.0.0.0")
    with pytest.raises(ValueError, match="port"): AR.serve_worker({"port": 70000})
