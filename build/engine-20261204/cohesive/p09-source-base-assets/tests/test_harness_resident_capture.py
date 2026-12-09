"""coding_harness resident capture: fixtures only (no lms, SDK, model call or load); real-capture receipt lives in cohesive/p03-resident-capture-worker.md."""
import copy
import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from hive import m2_model as M, resource_leases as RL
from hive.storage import Store
from test_body_jobs import harness, hreserve, RESIDENT

MODEL = "openai/gpt-oss-20b"
ROW = {"type": "llm", "modelKey": MODEL, "format": "gguf", "displayName": "GPT-OSS 20B", "publisher": "openai", "path": MODEL, "sizeBytes": 12109664217,
       "indexedModelIdentifier": MODEL, "deviceIdentifier": None, "selectedVariant": MODEL + "@mxfp4", "variants": [MODEL + "@mxfp4"], "identifier": MODEL,
       "ttlMs": None, "lastUsedTime": 1, "maxContextLength": 131072, "contextLength": 32768, "status": "idle", "queued": 0, "parallel": 4, "engineConfigFileEnabled": False}
INFO = {key: ROW[key] for key in ("type", "modelKey", "format", "path", "sizeBytes", "indexedModelIdentifier", "selectedVariant", "identifier", "contextLength")} | {"instanceReference": "inst-1"}
CONFIG = {"contextLength": 32768, "maxParallelPredictions": 4, "llamaCppArgumentsOverride": {"enabled": False}, "promptTemplate": "x"}


@pytest.mark.parametrize("failure", [OSError("missing settings"), ValueError("bad capture JSON"), subprocess.CalledProcessError(1, "lms"), subprocess.TimeoutExpired("node", 15)])
def test_capture_failure_is_refused_without_a_lease_or_usage(harness, monkeypatch, failure):
    def usage():
        s = Store(harness)
        try: return s.get(RL.USAGE)
        finally: s.close()
    before = usage()
    def fail(*a, **k): raise failure
    monkeypatch.setattr(RL, "_harness_snapshot", fail)
    with pytest.raises(RL.Refused, match="nothing was reserved or sent"):
        hreserve(harness, "capture-failure")
    assert RL.operation(harness, "capture-failure", fixture=True) is None
    assert usage() == before


def test_capture_does_not_hold_store_write_lock_and_admission_rechecks_other_owners(harness, monkeypatch):
    other = []
    def capture(*a, **k):
        s = Store(harness)
        try:
            s.db.execute("PRAGMA busy_timeout=20")
            with RL.O._txn(s): s.set("capture-concurrent-write", True)
        finally: s.close()
        other.append(RL.reserve(harness, "concurrent-owner", 10, 10, 30, fixture=True))
        return dict(RESIDENT)
    monkeypatch.setattr(RL, "_harness_snapshot", capture)
    with pytest.raises(RL.Refused, match="another lease is live"):
        hreserve(harness, "after-capture")
    assert len(other) == 1 and RL.operation(harness, "after-capture", fixture=True) is None
    RL.settle(harness, other[0]["rid"], 0, 0, 0, "ok")


def test_repeated_harness_operation_does_not_capture_or_dispatch_again(harness, monkeypatch):
    first = hreserve(harness, "same-request")
    monkeypatch.setattr(RL, "_harness_snapshot", lambda *a, **k: pytest.fail("reused request performed another capture"))
    again = hreserve(harness, "same-request")
    assert again["rid"] == first["rid"] and again["reused"]


class Fake:
    """lms ps rows (one list per call; the last repeats) and the node reply; records every child launch."""
    def __init__(self, rows=None, reply=None):
        self.rows = rows or [[copy.deepcopy(ROW)]]
        self.reply = {"ok": True, "sdk_version": "2.1.0", "action": "capture", "model": MODEL, "config": copy.deepcopy(CONFIG), "info": copy.deepcopy(INFO),
                      "loaded": [{"identifier": MODEL, "path": MODEL}]} if reply is None else reply
        self.ps_calls, self.node_calls = 0, []

    def run(self, argv, **kw):
        if argv[1] == "ps":
            rows = self.rows[min(self.ps_calls, len(self.rows) - 1)]
            self.ps_calls += 1
            return SimpleNamespace(stdout=json.dumps(rows))
        assert argv[argv.index("--request") + 1] == "-"  # request never appears in a shared writable file
        request = json.loads(kw["input"])
        self.node_calls.append((request, kw))
        return SimpleNamespace(stdout=json.dumps(self.reply))


@pytest.fixture
def env(tmp_path, monkeypatch):
    root = tmp_path / "models"; root.mkdir()
    settings = tmp_path / "settings.json"; settings.write_text(json.dumps({"downloadsFolder": str(root)}))
    monkeypatch.setattr(RL, "LMSTUDIO_SETTINGS", settings)
    monkeypatch.setattr(shutil, "which", lambda name: name)
    capture = tmp_path / "admitted"; capture.mkdir()
    fake = Fake()
    monkeypatch.setattr(subprocess, "run", fake.run)
    return SimpleNamespace(root=root, capture=capture, fake=fake, monkeypatch=monkeypatch)


def snap(env, **kw):
    return RL._harness_snapshot(MODEL, sdk_root="sdk", capture_dir=str(env.capture), **kw)


def test_logical_bundle_is_accepted_with_honest_proof_and_confined_temp(env):
    env.monkeypatch.setenv("OPENAI_API_KEY", "must-not-inherit")
    env.monkeypatch.setenv("NODE_OPTIONS", "must-not-inherit")
    s = snap(env)
    assert (s["modelKey"], s["context_length"], s["parallel"], s["status"]) == (MODEL, 32768, 4, "idle")
    assert s["config"] == CONFIG and s["config_sha256"] == RL._sha(json.dumps(CONFIG, sort_keys=True))
    assert s["identity"]["instanceReference"] == "inst-1" and "lastUsedTime" not in s["identity"]
    proof = s["identity_proof"]
    assert proof["physical_binding"]["status"] == "unverified" and "NOT a GPU byte attestation" in proof["scope"]
    assert proof["identity_sha256"] == s["identity_sha256"] == RL._sha(json.dumps(s["identity"], sort_keys=True))
    assert env.fake.ps_calls == 2                                  # read before and after the capture
    (request, kw), = env.fake.node_calls
    assert request["include_info"] is True and request["allow_mutation"] is False and request["action"] == "capture"
    folder = Path(kw["cwd"]); assert folder.parent == env.capture and kw["env"]["TEMP"] == kw["env"]["TMP"] == str(folder)
    assert not ({"OPENAI_API_KEY", "NODE_OPTIONS"} & set(kw["env"]))
    assert not any(env.capture.iterdir())                          # child temp removed before return
    assert snap(env)["identity_sha256"] == s["identity_sha256"]    # stable across captures


def test_instance_change_changes_identity_hash(env):
    first = snap(env)["identity_sha256"]
    env.fake.reply["info"]["instanceReference"] = "inst-2"
    assert snap(env)["identity_sha256"] != first


def test_fixture_and_missing_capture_dir_are_refused(env):
    with pytest.raises(RL.Refused, match="injected"): RL._harness_snapshot(MODEL, fixture=True)
    with pytest.raises(RL.Refused, match="admitted capture directory"): RL._harness_snapshot(MODEL, sdk_root="sdk")
    with pytest.raises(RL.Refused, match="admitted capture directory"): RL._harness_snapshot(MODEL, sdk_root="sdk", capture_dir=str(env.capture / "absent"))
    assert env.fake.node_calls == []


def test_unregistered_or_hosted_model_is_refused(env):
    with pytest.raises(RL.Refused, match="registered local"): RL._harness_snapshot("not/registered", sdk_root="sdk", capture_dir=str(env.capture))


@pytest.mark.parametrize("mutate", [
    lambda row: row.update(status="busy"), lambda row: row.update(status="generating"), lambda row: row.update(queued=1),
    lambda row: row.update(identifier="other"), lambda row: row.update(modelKey="other"), lambda row: row.update(parallel=0),
    lambda row: row.update(contextLength=True), lambda row: row.update(sizeBytes="1"), lambda row: row.update(format="mlx"),
    lambda row: row.update(path="../escape"), lambda row: row.update(path="openai/other"),
    lambda row: row.update(selectedVariant="openai/other@q4"), lambda row: row.pop("selectedVariant"),
    lambda row: row.update(indexedModelIdentifier="x"), lambda row: row.update(engineConfigFileEnabled=True),
])
def test_ps_row_that_is_not_the_exact_idle_expected_model_is_refused(env, mutate):
    row = copy.deepcopy(ROW); mutate(row); env.fake.rows = [[row]]
    with pytest.raises(RL.Refused): snap(env)
    assert env.fake.node_calls == []


def test_zero_or_several_residents_are_refused(env):
    for rows in ([], [ROW, dict(ROW, identifier="x", modelKey="x")]):
        env.fake.rows = [rows]
        with pytest.raises(RL.Refused, match="exactly the one"): snap(env)
    assert env.fake.node_calls == []


@pytest.mark.parametrize("mutate", [
    lambda r: r.update(ok=False), lambda r: r.update(sdk_version="2.0.0"), lambda r: r.update(model="x"), lambda r: r.pop("info"), lambda r: r.pop("config"),
    lambda r: r.update(loaded=[]), lambda r: r.update(loaded=r["loaded"] * 2), lambda r: r.update(loaded=[{"identifier": "x", "path": MODEL}]),
    lambda r: r["info"].update(instanceReference=""), lambda r: r["info"].pop("instanceReference"), lambda r: r["info"].update(path="x"),
    lambda r: r["info"].update(sizeBytes=1), lambda r: r["info"].update(contextLength=1), lambda r: r["info"].update(selectedVariant="x@y"),
    lambda r: r["config"].update(contextLength=1), lambda r: r["config"].update(maxParallelPredictions=1), lambda r: r["config"].pop("contextLength"),
    lambda r: r["config"].update(engineConfigFileContents="{}"), lambda r: r["config"].update(engineCwd="C:/x"),
    lambda r: r["config"].update(llamaCppArgumentsOverride={"enabled": True}),
])
def test_capture_reply_that_disagrees_or_is_unsafe_is_refused(env, mutate):
    mutate(env.fake.reply)
    with pytest.raises(RL.Refused): snap(env)


def test_resident_changing_during_capture_is_refused(env):
    env.fake.rows = [[ROW], [dict(ROW, contextLength=16384)]]
    with pytest.raises(RL.Refused, match="changed during capture"): snap(env)
    env.fake.rows = [[ROW], [dict(ROW, status="busy")]]
    with pytest.raises(RL.Refused, match="idle, unqueued"): snap(env)


def physical(env, name="m.gguf", registered_bytes=10, file_bytes=10, reported=None, size=10):
    f = env.root / name; f.write_bytes(b"x" * file_bytes)
    env.monkeypatch.setattr(M, "apply_backend", lambda policy, model: {"model": {"file": str(f), "bytes": registered_bytes, "sha256": "pin"}})
    path = reported or name
    env.fake.rows = [[dict(ROW, path=path, sizeBytes=size)]]
    env.fake.reply["info"].update(path=path, sizeBytes=size); env.fake.reply["loaded"] = [{"identifier": MODEL, "path": path}]
    return f


def test_physical_gguf_path_keeps_the_strict_registered_file_and_size_binding(env):
    f = physical(env)
    binding = snap(env)["identity_proof"]["physical_binding"]
    assert binding["status"] == "path-and-size-matched" and Path(binding["reported_file"]) == f.resolve()


@pytest.mark.parametrize("kw", [dict(registered_bytes=11), dict(file_bytes=11), dict(size=11)])
def test_physical_path_size_mismatch_is_refused(env, kw):
    physical(env, **kw)
    with pytest.raises(RL.Refused, match="differs from the registered weight file"): snap(env)


def test_physical_path_to_a_different_file_is_refused(env):
    physical(env)
    (env.root / "other.gguf").write_bytes(b"x" * 10)
    env.fake.rows = [[dict(ROW, path="other.gguf", sizeBytes=10)]]
    with pytest.raises(RL.Refused, match="differs from the registered weight file"): snap(env)


def test_bridge_capture_info_is_opt_in_read_only_and_drops_lastusedtime():
    node = shutil.which("node")
    if not node: pytest.skip("node unavailable")
    script = Path(RL.ROOT, "scripts", "lmstudio_lifecycle.mjs").as_uri()
    js = f"""import {{ execute }} from {json.dumps(script)};
const calls = [];
const client = {{ llm: {{ createDynamicHandle: m => ({{ getLoadConfig: async () => ({{ contextLength: 1 }}),
  getModelInfo: async () => ({{ identifier: m, instanceReference: 'r', lastUsedTime: 5 }}) }}),
  listLoaded: async () => [{{ identifier: 'a', path: 'p' }}], load: async () => calls.push('load'), unload: async () => calls.push('unload') }} }};
const plain = await execute({{ action: 'capture', model: 'a' }}, client);
const full = await execute({{ action: 'capture', model: 'a', include_info: true }}, client);
console.log(JSON.stringify({{ plain, full, calls }}));"""
    out = json.loads(subprocess.run([node, "--input-type=module", "-e", js], capture_output=True, text=True, check=True, timeout=30).stdout)
    assert out["plain"] == {"config": {"contextLength": 1}}          # existing raw-GGUF trial reply is unchanged
    assert out["full"] == {"config": {"contextLength": 1}, "info": {"identifier": "a", "instanceReference": "r"}, "loaded": [{"identifier": "a", "path": "p"}]}
    assert out["calls"] == []                                        # no load / unload
