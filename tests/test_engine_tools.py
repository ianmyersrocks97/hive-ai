import hashlib
import io
import json
from pathlib import Path
import struct
import subprocess
import zlib
from types import SimpleNamespace

import pytest

from hive import engine_tools as E
from hive import work_orders as W


def png(width=20, height=32):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    pixels = b"".join(b"\x00" + bytes((90, 30, 180, 255)) * width for _ in range(height))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b"")


def packet(tmp_path, monkeypatch):
    monkeypatch.setattr(E, "LOCK_ROOT", tmp_path / "shared-locks")
    executable = tmp_path / "mock-blender.exe"
    executable.write_bytes(b"mock executable; subprocess is replaced in unit tests")
    monkeypatch.setattr(E, "BLENDER", executable)
    source = tmp_path / "input"
    source.mkdir()
    asset = source / "subject.png"
    asset.write_bytes(png())
    (source / "scene-input.json").write_text(json.dumps({"schema": "hive-blender-input-v1", "asset_sha256": E.digest(asset), "composition": "framed-caller-studio", "native_seed": 9}))
    return {"input": str(source), "action": "studio_softbox", "args": {"accent": "purple", "framing": "tight"},
            "artifact": str(tmp_path / "output" / "workorders" / "wo-0123456789abcdef" / "step-1" / "attempt-1" / "engine-receipt.json"), "remaining_s": 300}


def fake_native(c, mode, timeout):
    if mode == "execute":
        (c["output"] / "scene.blend").write_bytes(b"mock native file - not a real engine test")
        (c["output"] / "preview.png").write_bytes(png(720, 1280))
    else:
        (c["output"] / ".engine-control" / "native-observation.json").write_text(json.dumps({"ok": True, "discrepancy": "", "facts": {"mocked_native": True}}))


def test_contract_action_choices_and_required_args(tmp_path, monkeypatch):
    p = packet(tmp_path, monkeypatch)
    c = E.contract(p)
    assert c["source_dimensions"] == [20, 32] and c["seed"] == 9
    p["action"] = "studio_three_point"
    assert E.contract(p)["action"] == "studio_three_point"
    p["args"]["framing"] = "wide"
    assert E.contract(p)["args"]["framing"] == "wide"
    p["args"]["framing"] = "freeform"
    with pytest.raises(ValueError, match="Invalid accent or framing"):
        E.contract(p)
    p["args"]["framing"] = "wide"
    p["args"]["script"] = "evil.py"
    with pytest.raises(ValueError, match="exactly"):
        E.contract(p)


@pytest.mark.parametrize("mutation", ["asset", "path", "seed", "extra"])
def test_rejects_unapproved_asset_and_external_paths(tmp_path, monkeypatch, mutation):
    p = packet(tmp_path, monkeypatch)
    source = Path(p["input"])
    if mutation == "asset":
        (source / "subject.png").write_bytes(png(21, 32))
    else:
        spec = json.loads((source / "scene-input.json").read_text())
        if mutation == "path":
            spec["asset_path"] = "../../original.png"
        elif mutation == "seed":
            spec["native_seed"] = "C:/original.blend"
        else:
            (source / "another.py").write_text("raise SystemExit")
        (source / "scene-input.json").write_text(json.dumps(spec))
    with pytest.raises(ValueError):
        E.contract(p)


def test_exclusive_source_lock_across_different_actions_and_retained_unknown_owner(tmp_path, monkeypatch):
    p = packet(tmp_path, monkeypatch)
    c = E.contract(p)
    E._prepare(c)
    other = dict(c, output=c["output"].parent / "attempt-2")
    with E.locks(c, "execute"):
        with pytest.raises(ValueError, match="ownership must be inspected"):
            with E.locks(other, "execute"):
                pytest.fail("Two writers admitted")
        assert not other["output"].exists()
    assert not list(E.LOCK_ROOT.iterdir())
    with pytest.raises(TimeoutError):
        with E.locks(c, "execute"):
            raise TimeoutError("unknown native completion")
    lock = next(E.LOCK_ROOT.iterdir())
    owner = json.loads(lock.read_text())
    owner["pid"] = -999  # dead/unknown ownership still cannot authorize reaping
    lock.write_text(json.dumps(owner))
    with pytest.raises(ValueError, match="ownership must be inspected"):
        with E.locks(other, "execute"):
            pytest.fail("Stale unknown lock reaped")


def test_mocked_body_observer_preserve_visible_manifest_and_source(tmp_path, monkeypatch):
    p = packet(tmp_path, monkeypatch)
    monkeypatch.setattr(E, "_native", fake_native)
    before = W.manifest(p["input"])
    E.execute(p)
    visible = W.manifest(Path(p["artifact"]).parent)
    assert set(visible) == {"engine-receipt.json", "scene.blend", "preview.png"}
    assert E.observe(p)["facts"]["visual_review_pending"] is True
    assert E.observe(p)["ok"]
    assert visible == W.manifest(Path(p["artifact"]).parent)
    assert before == W.manifest(p["input"])
    with pytest.raises(ValueError, match="already started"):
        E.execute(p)


def test_observer_rejects_output_tamper_before_native_launch(tmp_path, monkeypatch):
    p = packet(tmp_path, monkeypatch)
    monkeypatch.setattr(E, "_native", fake_native)
    E.execute(p)
    (Path(p["artifact"]).parent / "scene.blend").write_bytes(b"tampered")
    monkeypatch.setattr(E, "_native", lambda *a: pytest.fail("Launched changed file"))
    with pytest.raises(ValueError, match="outputs changed"):
        E.observe(p)


def test_timeout_retains_candidate_and_blocks_blind_duplicate(tmp_path, monkeypatch):
    p = packet(tmp_path, monkeypatch)
    calls = []
    def timeout(c, mode, budget):
        calls.append(mode)
        (c["output"] / "scene.blend").write_bytes(b"partial")
        raise TimeoutError("native unknown")
    monkeypatch.setattr(E, "_native", timeout)
    with pytest.raises(TimeoutError):
        E.execute(p)
    with pytest.raises(ValueError, match="already started"):
        E.execute(p)
    assert calls == ["execute"]
    assert (Path(p["artifact"]).parent / "scene.blend").read_bytes() == b"partial"
    marker = json.loads((Path(p["artifact"]).parent / ".engine-control" / "body-started.json").read_text())
    assert marker["outcome_unknown"] is True and marker["state"] == "UNKNOWN"


def test_registry_pins_script_native_script_and_executable():
    registry = Path(__file__).resolve().parents[1] / "configs/engine-tools.example.json"
    if not E.BLENDER.is_file():
        pytest.skip("Local native provider not installed")
    frozen = W._registry(registry)
    assert str(E.SCENE_SCRIPT) in frozen["pins"]
    assert str(E.BLENDER.resolve()) in frozen["pins"]
    assert set(frozen["capabilities"]["engine.blender.studio"]["actions"]) == {"studio_softbox", "studio_three_point"}


def test_subprocess_uses_only_fixed_script_and_hides_native_stdout(tmp_path, monkeypatch):
    p = packet(tmp_path, monkeypatch)
    c = E.contract(p)
    E._prepare(c)
    calls = []
    class Process:
        pid, _handle = 123, 44
        def __init__(self, argv, **kwargs):
            calls.append((argv, kwargs))
        def wait(self, timeout):
            return 0
        def poll(self):
            return 0
    monkeypatch.setattr(E, "_guard", lambda: None)
    monkeypatch.setattr(E.subprocess, "Popen", Process)
    E._native(c, "observe", 15)
    argv, kwargs = calls[0]
    assert "--disable-autoexec" in argv and "--factory-startup" in argv
    assert argv[argv.index("--python") + 1] == str(E.SCENE_SCRIPT)
    assert kwargs["stdin"] == subprocess.DEVNULL and kwargs["stderr"] == subprocess.STDOUT
    assert kwargs["stdout"].name.endswith("observe-blender.log")


def test_cli_packet_limit_and_one_json_response(monkeypatch, capsys):
    monkeypatch.setattr(E.sys, "argv", ["engine_tools.py", "execute", str(E.SCENE_SCRIPT), str(E.BLENDER)])
    monkeypatch.setattr(E.sys, "stdin", SimpleNamespace(buffer=io.BytesIO(b" " * 8193)))
    assert E.main() == 1
    response = json.loads(capsys.readouterr().out)
    assert response["ok"] is False and "8192" in response["discrepancy"]
    monkeypatch.setattr(E.sys, "argv", ["engine_tools.py", "execute", "arbitrary.py", str(E.BLENDER)])
    assert E.main() == 1
    assert "fixed trusted" in json.loads(capsys.readouterr().out)["discrepancy"]


def test_native_timeout_closes_process_tree_guard(tmp_path, monkeypatch):
    p = packet(tmp_path, monkeypatch)
    c = E.contract(p)
    E._prepare(c)
    closed = []
    class Process:
        pid, _handle = 123, 44
        def __init__(self, *args, **kwargs):
            self.waits = 0
        def wait(self, timeout):
            self.waits += 1
            if self.waits == 1:
                raise subprocess.TimeoutExpired("blender", timeout)
            return 0
    monkeypatch.setattr(E, "_guard", lambda: (lambda p: True, lambda: closed.append(True)))
    monkeypatch.setattr(E.subprocess, "Popen", Process)
    with pytest.raises(TimeoutError, match="no automatic duplicate"):
        E._native(c, "execute", 1)
    assert closed == [True]


def test_known_native_failure_releases_locks_for_distinct_attempt(tmp_path, monkeypatch):
    p = packet(tmp_path, monkeypatch)
    def failed(c, mode, timeout):
        raise RuntimeError("confirmed native process exit 23")
    monkeypatch.setattr(E, "_native", failed)
    with pytest.raises(RuntimeError, match="confirmed native"):
        E.execute(p)
    assert not list(E.LOCK_ROOT.iterdir())
    assert not (Path(p["artifact"]).parent / ".engine-writer.lock").exists()
    p["artifact"] = str(Path(p["artifact"]).parent.parent / "attempt-2" / "engine-receipt.json")
    monkeypatch.setattr(E, "_native", fake_native)
    assert E.execute(p)["produced"] == p["artifact"]
    assert E.observe(p)["ok"]


@pytest.mark.parametrize("name", ["scene.blend", "preview.png"])
def test_observer_rejects_output_changed_during_fresh_native_process(tmp_path, monkeypatch, name):
    p = packet(tmp_path, monkeypatch)
    monkeypatch.setattr(E, "_native", fake_native)
    E.execute(p)
    def tampered(c, mode, timeout):
        fake_native(c, mode, timeout)
        (c["output"] / name).write_bytes(b"changed while native observer ran")
    monkeypatch.setattr(E, "_native", tampered)
    with pytest.raises(ValueError, match="changed during native observation"):
        E.observe(p)
    assert not list(E.LOCK_ROOT.iterdir())


def test_cleanup_margin_rejects_insufficient_budget_and_bounds_native_wait(tmp_path, monkeypatch):
    p = packet(tmp_path, monkeypatch)
    p["remaining_s"] = 15
    with pytest.raises(ValueError, match="15-second cleanup margin"):
        E.execute(p)
    assert not Path(p["artifact"]).parent.exists()
    waits = []
    def bounded(c, mode, timeout):
        waits.append(timeout)
        fake_native(c, mode, timeout)
    monkeypatch.setattr(E, "_native", bounded)
    p["remaining_s"] = 18
    E.execute(p)
    assert len(waits) == 1 and 1 <= waits[0] <= 3


def test_cli_error_is_bounded_and_preserved_on_stderr(monkeypatch, capsys):
    monkeypatch.setattr(E.sys, "argv", ["engine_tools.py", "execute", str(E.SCENE_SCRIPT), str(E.BLENDER)])
    monkeypatch.setattr(E.sys, "stdin", SimpleNamespace(buffer=io.BytesIO(b"{}")))
    def fail(packet):
        raise TimeoutError("native outcome unknown " + "x" * 20000)
    monkeypatch.setattr(E, "execute", fail)
    assert E.main() == 1
    output = capsys.readouterr()
    assert output.out == output.err and len(output.err.encode()) < 4096
    assert json.loads(output.out)["facts"]["outcome_unknown"] is True
