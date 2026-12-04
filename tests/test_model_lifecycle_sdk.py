"""Exact-config lifecycle boundary tests; SDK and LM inventory are simulated."""
import copy
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from hive import model_dispatch as D, local_profile as LP
from test_model_lifecycle import rig


@pytest.fixture
def sdk_rig(tmp_path, monkeypatch):
    store, calls, settled = rig(tmp_path, monkeypatch)
    cli = subprocess.run
    original = {"contextLength": 32768, "maxParallelPredictions": 4,
                "gpu": {"ratio": 1}, "useUnifiedKvCache": True,
                "flashAttention": True, "offloadKVCacheToGpu": True,
                "evalBatchSize": 2048, "physicalBatchSize": 512,
                "llamaKCacheQuantizationType": False, "llamaVCacheQuantizationType": False}
    state = {"configs": {"base": copy.deepcopy(original)}, "requests": [],
             "rows": json.loads(cli(["lms", "ps", "--json"]).stdout),
             "estimates": {"base": 3000, "small": 6000}, "fail_load": False,
             "mismatch_target": False, "mismatch_restore": False}
    def reply(request):
        state["requests"].append(copy.deepcopy(request))
        action, model = request["action"], request["model"]
        if state.get("on_request"):
            state["on_request"](request)
        value = {"ok": True, "sdk_version": "2.1.0", "model": model, "action": action}
        if action == "capture":
            return {**value, "config": state["configs"][model]}
        if action == "estimate":
            return {**value, "config": request["config"], "estimate": {"memory": {
                "totalVramBytes": state["estimates"][model] * 1048576,
                "totalBytes": state["estimates"][model] * 1048576}}}
        assert request["allow_mutation"] is True
        if action == "unload":
            state["rows"][:] = [r for r in state["rows"] if r["identifier"] != model]
            if state.get("after_mutation"):
                state["after_mutation"](request)
            return {**value, "unloaded": model}
        if state["fail_load"]:
            raise RuntimeError("simulated SDK connection lost while loading")
        config = copy.deepcopy(request["config"])
        if state["mismatch_target"] and model == "small" or state["mismatch_restore"] and model == "base":
            config["flashAttention"] = False
        state["configs"][model] = config
        if state.get("extra_source_key") and model == "base":
            config["gpuStrictVramCap"] = False
        if state.get("resolved_target_defaults") and model == "small":
            config["evalBatchSize"] = 512
        state["rows"].append({"identifier": model, "modelKey": model, "status": "idle", "queued": 0,
                              "contextLength": config["contextLength"], "parallel": config["maxParallelPredictions"]})
        if state.get("after_mutation"):
            state["after_mutation"](request)
        return {**value, "config": config}
    def run(argv, **kwargs):
        if "--request" not in argv:
            if argv[1:] == ["ps", "--json"]:
                return SimpleNamespace(stdout=json.dumps(state["rows"]))
            return cli(argv, **kwargs)
        request = json.loads(Path(argv[argv.index("--request") + 1]).read_text())
        return SimpleNamespace(stdout=json.dumps(reply(request)))
    class Process:
        pid = 12345
        returncode = None
        def __init__(self, argv, **kwargs):
            self.request = json.loads(Path(argv[argv.index("--request") + 1]).read_text())
            self.output = kwargs["stdout"]
            key = store.get("model-lifecycle/unknown")
            saved = store.read_artifact(store.get("model-lifecycle/operation/" + key))
            assert saved["phases"][-1]["status"] == "starting"
        def wait(self, timeout=None):
            if self.returncode is None:
                try:
                    self.output.write(json.dumps(reply(self.request)).encode())
                    self.returncode = 0
                except RuntimeError:
                    self.returncode = 1
            return self.returncode
        def poll(self): return self.returncode
        def kill(self): self.returncode = 1
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(subprocess, "Popen", Process)
    yield store, state, settled, original
    store.close()


def operate(**kwargs):
    return D.lifecycle(sdk_root="C:/isolated-sdk-fixture", operation_key="sdk-test", **kwargs)


def target():
    return {"contextLength": 4096, "maxParallelPredictions": 1,
            "gpu": {"ratio": 1}, "flashAttention": True, "useUnifiedKvCache": True}


def test_cold_reload_captures_and_reuses_full_current_config(sdk_rig):
    store, state, settled, original = sdk_rig
    result = operate(operation="cold-reload", source="base")
    assert result["state"] == "complete", result
    assert result["original_config"] == result["verified_config"] == original
    assert [r["config"] for r in state["requests"] if r["action"] in {"estimate", "load"}] == [original, original]
    assert store.get("model-lifecycle/unknown") is None
    assert len(settled) == 1 and settled[0][0][-1] == "ok"


def test_switch_uses_same_target_config_for_estimate_load_and_verification(sdk_rig):
    _, state, _, _ = sdk_rig
    result = operate(operation="switch", source="base", target="small", target_config=target())
    assert result["state"] == "complete", result
    requests = [r for r in state["requests"] if r["model"] == "small" and r["action"] in {"estimate", "load"}]
    assert requests[0]["config"] == requests[1]["config"] == target()
    assert result["verified_config"] == target()


def test_impossible_target_or_restore_refuses_before_unload(sdk_rig):
    store, state, settled, _ = sdk_rig
    state["estimates"]["base"] = 14500
    result = operate(operation="switch", source="base", target="small", target_config=target())
    assert result["state"] == "failed" and "source retained" in result["error"]
    assert not any(r["action"] in {"load", "unload"} for r in state["requests"])
    assert store.get("model-lifecycle/unknown") is None
    assert len(settled) == 1


def test_known_headroom_refusal_restores_original_once_under_held_lease(sdk_rig, monkeypatch):
    store, state, settled, original = sdk_rig
    samples = [16000, 6000, 6000, 6000, 6000]
    monkeypatch.setattr(LP, "measure", lambda root: {"gpu_total_mib": 16303,
        "gpu_free_mib": samples.pop(0), "ram_available_mib": 20000})
    result = operate(operation="switch", source="base", target="small", target_config=target())
    assert result["state"] == "failed_restored", result
    assert result["restore"]["verified_config"] == original
    assert [r["model"] for r in state["requests"] if r["action"] == "load"] == ["base"]
    assert len(settled) == 1 and settled[0][0][-1] == "error"
    assert store.get("model-lifecycle/unknown") is None


def test_known_target_config_mismatch_unloads_target_then_restores(sdk_rig):
    _, state, _, original = sdk_rig
    state["mismatch_target"] = True
    result = operate(operation="switch", source="base", target="small", target_config=target())
    assert result["state"] == "failed_restored", result
    mutations = [(r["action"], r["model"]) for r in state["requests"] if r["action"] in {"load", "unload"}]
    assert mutations == [("unload", "base"), ("load", "small"), ("unload", "small"), ("load", "base")]
    assert result["restore"]["verified_config"] == original


def test_unknown_sdk_load_retains_latch_without_automatic_second_load(sdk_rig):
    store, state, settled, _ = sdk_rig
    state["fail_load"] = True
    result = operate(operation="switch", source="base", target="small", target_config=target())
    assert result["state"] == "unknown", result
    assert [r["model"] for r in state["requests"] if r["action"] == "load"] == ["small"]
    assert "restore" not in result
    assert store.get("model-lifecycle/unknown") == "sdk-test" and settled == []


def test_reconciliation_cannot_treat_reaped_sdk_wrapper_as_server_completion(sdk_rig, monkeypatch):
    from hive import resource_leases as RL, storage
    store, state, _, _ = sdk_rig
    state["fail_load"] = True
    result = operate(operation="switch", source="base", target="small", target_config=target())
    assert result["state"] == "unknown"
    monkeypatch.setattr(RL, "operation", lambda *a, **k: {"rid": "test-lease", "timeout_s": 300,
        "pid": 54321, "token": "dead-owner"})
    monkeypatch.setattr(storage, "_alive", lambda pid: False)
    # SDK load child is dead and reaped; server could still be loading despite
    # the current empty lms inventory. No authoritative load ack was received.
    with pytest.raises(RL.Refused, match="server completion acknowledgement"):
        D.reconcile_lifecycle("sdk-test", expected_sessions=[])
    assert store.get("model-lifecycle/unknown") == "sdk-test"


def test_failed_restore_does_not_loop_or_release_latch(sdk_rig):
    store, state, settled, _ = sdk_rig
    state.update(mismatch_target=True, mismatch_restore=True)
    result = operate(operation="switch", source="base", target="small", target_config=target())
    assert result["state"] == "unknown", result
    assert [r["model"] for r in state["requests"] if r["action"] == "load"] == ["small", "base"]
    assert result["restore"]["attempted"]
    assert store.get("model-lifecycle/unknown") == "sdk-test" and settled == []


def test_cold_reload_refuses_caller_config_override():
    with pytest.raises(ValueError, match="caller override"):
        operate(operation="cold-reload", source="base", target_config=target())


def test_cold_and_restore_require_full_config_equality_including_added_keys(sdk_rig):
    store, state, settled, _ = sdk_rig
    state["extra_source_key"] = True
    result = operate(operation="cold-reload", source="base")
    assert result["state"] == "unknown", result
    assert result["restore"]["state"] == "unknown"
    assert [r["model"] for r in state["requests"] if r["action"] == "load"] == ["base", "base"]
    assert store.get("model-lifecycle/unknown") == "sdk-test" and settled == []


def test_new_target_subset_is_verified_and_resolved_full_config_recorded(sdk_rig):
    _, state, _, _ = sdk_rig
    state["resolved_target_defaults"] = True
    result = operate(operation="switch", source="base", target="small", target_config=target())
    assert result["state"] == "complete", result
    assert result["verified_config"] == {**target(), "evalBatchSize": 512}


def test_original_engine_cwd_refused_before_any_mutation(sdk_rig):
    _, state, _, _ = sdk_rig
    state["configs"]["base"]["engineCwd"] = "C:/unsupported-engine-workspace"
    result = operate(operation="cold-reload", source="base")
    assert result["state"] == "failed" and "unsupported" in result["error"]
    assert not any(r["action"] in {"load", "unload"} for r in state["requests"])


def test_explicit_retained_load_preserves_full_resident_config_and_identity(sdk_rig):
    store, state, settled, original = sdk_rig
    result = operate(operation="load", target="small", target_config=target(), retained_models=["base"])
    assert result["state"] == "complete", result
    assert result["retained_models"]["base"]["config"] == state["configs"]["base"] == original
    assert {r["identifier"] for r in state["rows"]} == {"base", "small"}
    assert [(r["action"], r["model"]) for r in state["requests"] if r["allow_mutation"]] == [("load", "small")]
    assert store.get("model-lifecycle/unknown") is None and len(settled) == 1


def test_retained_unload_removes_only_explicit_source(sdk_rig):
    _, state, _, original = sdk_rig
    state["configs"]["small"] = target()
    state["rows"].append({"identifier": "small", "modelKey": "small", "status": "idle", "queued": 0,
                          "contextLength": 4096, "parallel": 1})
    result = operate(operation="unload", source="small", retained_models=["base"])
    assert result["state"] == "complete", result
    assert [r["identifier"] for r in state["rows"]] == ["base"]
    assert state["configs"]["base"] == original
    assert [(r["action"], r["model"]) for r in state["requests"] if r["allow_mutation"]] == [("unload", "small")]


def test_default_load_still_refuses_existing_residents(sdk_rig):
    _, state, _, _ = sdk_rig
    result = operate(operation="load", target="small", target_config=target())
    assert result["state"] == "failed" and "inventory" in result["error"]
    assert not any(r["allow_mutation"] for r in state["requests"])


@pytest.mark.parametrize("change", ["active", "unknown", "duplicate", "unsupported"])
def test_retained_preflight_refuses_untrusted_inventory_or_config(sdk_rig, change):
    _, state, _, _ = sdk_rig
    if change == "active": state["rows"][0]["status"] = "busy"
    if change == "unknown": state["rows"][0]["modelKey"] = "unregistered-alias"
    if change == "duplicate": state["rows"].append(copy.deepcopy(state["rows"][0]))
    if change == "unsupported": state["configs"]["base"]["engineCwd"] = "C:/unsupported"
    result = operate(operation="load", target="small", target_config=target(), retained_models=["base"])
    assert result["state"] == "failed", result
    assert not any(r["allow_mutation"] for r in state["requests"])


def test_retained_load_gates_actual_free_memory_without_unloading_resident(sdk_rig, monkeypatch):
    _, state, _, _ = sdk_rig
    monkeypatch.setattr(LP, "measure", lambda root: {"gpu_total_mib": 16303,
        "gpu_free_mib": 8000, "ram_available_mib": 20000})
    result = operate(operation="load", target="small", target_config=target(), retained_models=["base"])
    assert result["state"] == "failed" and "GPU headroom" in result["error"]
    assert not any(r["allow_mutation"] for r in state["requests"])
    assert [r["identifier"] for r in state["rows"]] == ["base"]


def test_retained_config_rechecked_after_estimate_before_mutation(sdk_rig):
    _, state, _, _ = sdk_rig
    def change(request):
        if request["action"] == "estimate": state["configs"]["base"]["flashAttention"] = False
    state["on_request"] = change
    result = operate(operation="load", target="small", target_config=target(), retained_models=["base"])
    assert result["state"] == "failed" and "retained model configuration changed" in result["error"]
    assert not any(r["allow_mutation"] for r in state["requests"])


@pytest.mark.parametrize("change", ["config", "identity", "missing"])
def test_postmutation_retained_change_preserves_unknown_latch(sdk_rig, change):
    store, state, settled, _ = sdk_rig
    def damage(request):
        if change == "config": state["configs"]["base"]["newField"] = True
        if change == "identity": state["rows"][0]["contextLength"] = 4096
        if change == "missing": state["rows"][:] = [r for r in state["rows"] if r["identifier"] != "base"]
    state["after_mutation"] = damage
    result = operate(operation="load", target="small", target_config=target(), retained_models=["base"])
    assert result["state"] == "unknown", result
    assert store.get("model-lifecycle/unknown") == "sdk-test" and settled == []
    assert not any(r["action"] == "unload" for r in state["requests"])


@pytest.mark.parametrize("unknown", [False, True])
def test_failed_retained_target_load_never_unloads_resident(sdk_rig, unknown):
    store, state, settled, original = sdk_rig
    state["fail_load" if unknown else "mismatch_target"] = True
    result = operate(operation="load", target="small", target_config=target(), retained_models=["base"])
    assert result["state"] == ("unknown" if unknown else "failed"), result
    assert state["configs"]["base"] == original
    assert not any(r["action"] == "unload" for r in state["requests"])
    assert (store.get("model-lifecycle/unknown") == "sdk-test") is unknown
    assert (settled == []) is unknown


@pytest.mark.parametrize("args", [
    {"retained_models": ["base", "base"]}, {"retained_models": ["small"]},
    {"retained_models": ["unregistered"]}, {"retained_models": "base"},
    {"retained_models": [""]}, {"retained_models": ["base"], "operation": "switch", "source": "base"},
    {"retained_models": ["base"], "sdk_root": "", "target_config": None, "context": 4096, "parallel": 1},
])
def test_retained_requires_explicit_distinct_registered_sdk_only_models(sdk_rig, args, monkeypatch):
    monkeypatch.delenv("HIVE_LMSTUDIO_SDK_ROOT", raising=False)
    kwargs = {"operation": "load", "target": "small", "target_config": target(),
              "sdk_root": "C:/isolated-sdk-fixture", **args}
    with pytest.raises(ValueError):
        D.lifecycle(**kwargs)


def test_bridge_helpers_do_not_autoload_and_require_mutation_handoff():
    bridge = (Path(__file__).resolve().parents[1] / "scripts/lmstudio_lifecycle.mjs").as_uri()
    code = f"""
import assert from 'node:assert/strict';
import {{ execute }} from {json.dumps(bridge)};
let calls=[]; let expected={{contextLength:4096,maxParallelPredictions:1}};
const client={{llm:{{
  model(){{throw Error('getOrLoad forbidden')}},
  createDynamicHandle(id){{calls.push(['capture',id]);return {{getLoadConfig:async()=>expected}}}},
  estimateResourcesUsage:async(id,config,opts)=>{{assert.equal(config,expected);assert.equal(opts.deviceIdentifier,null);return {{memory:{{totalBytes:1,totalVramBytes:1}}}}}},
  load:async(id,opts)=>{{calls.push(['load',id]);assert.equal(opts.config,expected);return {{getLoadConfig:async()=>expected}}}},
  unload:async(id,opts)=>{{calls.push(['unload',id]);assert.equal(opts.deviceIdentifier,null)}}
}}}};
assert.deepEqual((await execute({{action:'capture',model:'base'}},client)).config,expected);
await execute({{action:'estimate',model:'base',config:expected}},client);
await assert.rejects(execute({{action:'load',model:'base',config:expected}},client),/handoff/);
await execute({{action:'load',model:'base',config:expected,allow_mutation:true,timeout_ms:1000}},client);
assert.deepEqual(calls,[['capture','base'],['load','base']]);
console.log('offline bridge contracts passed');
"""
    result = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr


def test_loaded_probe_does_not_follow_redirects():
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    hits = []
    class Redirect(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/redirect-target")
            self.end_headers()
        def log_message(self, *args): pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        assert D.loaded(f"http://127.0.0.1:{server.server_port}/v1", "base") is None
        assert hits == ["/api/v0/models/base"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=1)
