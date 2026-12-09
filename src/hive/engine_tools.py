"""Bounded operator bridge to a fixed Blender 2.5D studio template.

This is a trusted-command boundary, not an OS sandbox. Model text is data only.
Requested artifacts and Blender user/temp paths stay inside the action directory;
shared locks are separate control metadata. This does not constrain OS-managed
application caches or replace a filesystem sandbox.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import stat
import struct
import subprocess
import sys
import time
import uuid

try:
    from .storage import _start_token
except ImportError:  # executed as the pinned registry script, outside the package
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from hive.storage import _start_token

BLENDER = Path("C:/Program Files/Blender Foundation/Blender 4.5/blender.exe")
SCENE_SCRIPT = Path(__file__).with_name("blender_scene.py").resolve()
LOCK_ROOT = Path("C:/hive-work/demo/c5d/engine-locks")
ACTIONS = {"studio_softbox", "studio_three_point"}
ACCENTS = {"purple": [0.42, 0.055, 0.8, 1.0], "amber": [1.0, 0.36, 0.035, 1.0]}
MAX_PACKET = 8192
OUTER_MARGIN_S = 15


def _unknown(exc):
    return isinstance(exc, (TimeoutError, KeyboardInterrupt, SystemExit))


def _budget(c, started, cap, combined_remaining=285):
    available = min(300, c["remaining_s"]) - (time.monotonic() - started) - OUTER_MARGIN_S
    budget = min(cap, combined_remaining, available)
    if budget < 1:
        raise ValueError("Insufficient engine budget after 15-second cleanup margin")
    return budget


def digest(path):
    value = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            value.update(chunk)
    return value.hexdigest()


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _safe_path(path):
    """Reject Windows junctions as well as symlinks, including ancestors."""
    p = Path(path).absolute()
    for part in (p, *p.parents):
        if part.exists() or part.is_symlink():
            info = part.lstat()
            if part.is_symlink() or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
                raise ValueError("Linked paths are not admitted")
    return p.resolve()


def _read_json(path, limit=8192):
    if not path.is_file() or path.stat().st_size > limit:
        raise ValueError("Missing or oversized JSON: " + path.name)
    return json.loads(path.read_text(encoding="utf-8-sig"))


def png_size(path):
    with Path(path).open("rb") as stream:
        head = stream.read(33)
    if len(head) != 33 or head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        raise ValueError("Expected PNG image")
    width, height = struct.unpack(">II", head[16:24])
    if not 1 <= width <= 4096 or not 1 <= height <= 4096:
        raise ValueError("PNG dimensions exceed 4096")
    return width, height


def contract(packet):
    if not isinstance(packet, dict) or packet.get("action") not in ACTIONS:
        raise ValueError("Unknown Blender action")
    args = packet.get("args")
    if not isinstance(args, dict) or set(args) != {"accent", "framing"}:
        raise ValueError("Required args are exactly accent and framing")
    if args["accent"] not in ACCENTS or args["framing"] not in {"tight", "wide"}:
        raise ValueError("Invalid accent or framing")
    remaining = packet.get("remaining_s", 300)
    if type(remaining) not in (int, float) or not math.isfinite(remaining) or remaining < OUTER_MARGIN_S + 1:
        raise ValueError("Insufficient finite engine budget after 15-second cleanup margin")
    source = _safe_path(packet["input"])
    if not source.is_dir() or {p.name for p in source.iterdir()} != {"scene-input.json", "subject.png"}:
        raise ValueError("Input must contain only scene-input.json and subject.png")
    spec_path, asset = _safe_path(source / "scene-input.json"), _safe_path(source / "subject.png")
    spec = _read_json(spec_path)
    if not isinstance(spec, dict) or set(spec) - {"schema", "asset_sha256", "composition", "native_seed"}:
        raise ValueError("Unknown scene-input fields; external asset paths are forbidden")
    if spec.get("schema") != "hive-blender-input-v1" or spec.get("composition") != "framed-caller-studio":
        raise ValueError("Unknown native scene composition")
    seed = spec.get("native_seed", 0)
    if seed is None:
        seed = 0
    if type(seed) is not int or not 0 <= seed <= 2147483647:
        raise ValueError("native_seed must be a bounded integer, never a file")
    if not asset.is_file() or asset.stat().st_size > 16 << 20 or digest(asset) != spec.get("asset_sha256"):
        raise ValueError("Approved subject asset hash mismatch or oversized asset")
    width, height = png_size(asset)
    artifact = _safe_path(packet["artifact"])
    output = artifact.parent
    if artifact.name != "engine-receipt.json" or not re.fullmatch(r"attempt-[1-8]", output.name) or not re.fullmatch(r"step-(?:[1-9]|1[0-2])", output.parent.name) or not re.fullmatch(r"wo-[a-f0-9]{16}", output.parent.parent.name):
        raise ValueError("Expected work-order job/step/attempt engine-receipt.json path")
    if output.is_relative_to(source) or source.is_relative_to(output):
        raise ValueError("Input and action output must not overlap")
    if output.exists():
        for path in output.rglob("*"):
            _safe_path(path)
    return {"source": source, "asset": asset, "asset_sha256": spec["asset_sha256"], "input_sha256": digest(spec_path),
            "seed": seed, "source_dimensions": [width, height], "output": output, "artifact": artifact,
            "job_id": output.parent.parent.name, "action_id": output.parent.name + "/" + output.name,
            "action": packet["action"], "args": args.copy(), "remaining_s": remaining}


def _identity():
    # Unique generation prevents PID reuse from being interpreted as ownership.
    return {"pid": os.getpid(), "generation": uuid.uuid4().hex, "started_unix": time.time()}


def _event(c, event, **values):
    with (c["output"] / ".engine-control" / "events.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(_json({"event": event, "at": time.time(), "job_id": c["job_id"], "action_id": c["action_id"], **values}) + "\n")


@contextmanager
def locks(c, mode):
    """Atomic exclusive locks. Unknown/stale owners are never auto-reaped."""
    root = _safe_path(LOCK_ROOT)
    root.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(os.path.normcase(str(c["source"])).encode()).hexdigest()
    targets = [root / (key + ".lock"), c["output"] / ".engine-writer.lock"]
    identity = {**_identity(), "mode": mode, "job_id": c["job_id"], "action_id": c["action_id"], "input": str(c["source"])}
    acquired, entered = [], False
    def release_owned():
        # Check every identity before removing either lock; never remove a lock
        # that was replaced by another generation during error handling.
        if any(_read_json(target) != identity for target in acquired):
            raise ValueError("Engine lock ownership changed")
        for target in reversed(acquired):
            target.unlink()
    try:
        for target in targets:
            if target == targets[1]:
                c["output"].mkdir(parents=True, exist_ok=True)
            _safe_path(target)
            try:
                with target.open("x", encoding="utf-8") as stream:
                    stream.write(_json(identity))
            except FileExistsError:
                raise ValueError("Engine writer lock exists; ownership must be inspected, never blindly retried: " + str(target)) from None
            acquired.append(target)
        entered = True
        yield identity
    except BaseException as exc:
        # _native stops/reaps its process tree before errors leave its scope.
        # Known failures may try a distinct action; uncertainty needs inspection.
        if not entered or not _unknown(exc):
            release_owned()
        raise
    else:
        release_owned()


def _guard():
    """A Blender process tree dies if this wrapper exits or times out."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes as w
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = w.HANDLE
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
    kernel.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    kernel.CloseHandle.argtypes = [w.HANDLE]
    class Basic(ctypes.Structure):
        _fields_ = [("a", ctypes.c_int64), ("b", ctypes.c_int64), ("flags", w.DWORD), ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("e", w.DWORD), ("f", ctypes.c_size_t), ("g", w.DWORD), ("h", w.DWORD)]
    class Extended(ctypes.Structure):
        _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6), ("p", ctypes.c_size_t), ("j", ctypes.c_size_t), ("pk", ctypes.c_size_t), ("pj", ctypes.c_size_t)]
    handle = kernel.CreateJobObjectW(None, None)
    info = Extended()
    info.basic.flags = 0x2000
    if not handle or not kernel.SetInformationJobObject(handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
        if handle:
            kernel.CloseHandle(handle)
        raise OSError("Cannot create Blender process guard")
    return lambda proc: kernel.AssignProcessToJobObject(handle, int(proc._handle)), lambda: kernel.CloseHandle(handle)


def _native(c, mode, timeout):
    if not BLENDER.is_file() or not SCENE_SCRIPT.is_file():
        raise ValueError("Pinned Blender or trusted native script is unavailable")
    control = c["output"] / ".engine-control"
    request = {k: c[k] for k in ("asset_sha256", "seed", "source_dimensions", "action", "args")}
    request.update(output=str(c["output"]), asset=str(c["asset"]), mode=mode)
    request_path = control / (mode + "-request.json")
    request_path.write_text(_json(request), encoding="utf-8")
    # No user project or script is ever accepted. Observe opens the saved native
    # file from within the fixed script, after disable-autoexec is already set.
    argv = [str(BLENDER), "--background", "--factory-startup", "--disable-autoexec", "--threads", "4", "--python-exit-code", "23", "--python", str(SCENE_SCRIPT), "--", str(request_path)]
    env = os.environ.copy()
    temp = control / "tmp"
    temp.mkdir(exist_ok=True)
    env.update(TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp), BLENDER_USER_RESOURCES=str(temp),
               BLENDER_USER_CONFIG=str(temp), BLENDER_USER_DATAFILES=str(temp), BLENDER_USER_SCRIPTS=str(temp), BLENDER_USER_EXTENSIONS=str(temp))
    guard, proc = _guard(), None
    with (control / (mode + "-blender.log")).open("wb") as log:
        try:
            proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                    cwd=c["output"], env=env, start_new_session=os.name != "nt",
                                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            if guard and not guard[0](proc):
                proc.kill()
                raise RuntimeError("Cannot attach Blender process guard")
            # Native handle for the persistent Body runner: PID plus process start token (PID reuse is not ownership).
            native = {"pid": proc.pid, "token": _start_token(proc.pid), "mode": mode, "at": time.time()}
            (control / (mode + "-native.json")).write_text(_json(native), encoding="utf-8")
            _event(c, "native-start", mode=mode, native_pid=proc.pid, native_token=native["token"], timeout_s=timeout)
            try:
                code = proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                raise TimeoutError("Blender timed out; candidate and locks retained; no automatic duplicate") from None
            if code:
                raise RuntimeError("Blender failed with exit " + str(code) + "; inspect .engine-control/" + mode + "-blender.log")
        finally:
            if guard:
                guard[1]()
            elif proc and proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
            if proc:
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    raise TimeoutError("Blender process tree did not confirm stop; outcome unknown; locks retained") from None


def _prepare(c):
    c["output"].mkdir(parents=True, exist_ok=True)
    (c["output"] / ".engine-control").mkdir(exist_ok=True)


def _unchanged(c):
    if digest(c["asset"]) != c["asset_sha256"] or digest(c["source"] / "scene-input.json") != c["input_sha256"]:
        raise ValueError("Approved input changed during engine execution")


def execute(packet):
    started = time.monotonic()
    c = contract(packet)
    budget = _budget(c, started, 225)
    marker = c["output"] / ".engine-control" / "body-started.json"
    def already_started():
        return marker.exists() or c["artifact"].exists() or any((c["output"] / name).exists() for name in ("scene.blend", "preview.png"))
    if already_started():
        raise ValueError("Action already started; inspect retained candidate before another order")
    with locks(c, "execute") as identity:
        _prepare(c)
        if already_started():
            raise ValueError("Action already started; inspect retained candidate before another order")
        marker.write_text(_json({"identity": identity, "state": "STARTED", "outcome_unknown": True}), encoding="utf-8")
        start = started
        _event(c, "start", mode="execute", identity=identity)
        try:
            _native(c, "execute", budget)
            _unchanged(c)
            outputs = {name: digest(c["output"] / name) for name in ("scene.blend", "preview.png")}
            if png_size(c["output"] / "preview.png") != (720, 1280):
                raise ValueError("Native preview dimensions are incorrect")
            receipt = {"schema": "hive-blender-receipt-v1", "provider": "native-blender-studio", "composition": "2.5D framed caller studio template",
                       "job_id": c["job_id"], "action_id": c["action_id"], "action": c["action"], "args": c["args"],
                       "asset_sha256": c["asset_sha256"], "input_sha256": c["input_sha256"], "native_seed": c["seed"], "outputs": outputs,
                       "visual_review_pending": True, "cpu_only": True, "inference_calls": 0, "body_elapsed_s": round(time.monotonic() - start, 4),
                       "native_script_sha256": digest(SCENE_SCRIPT), "blender_executable_sha256": digest(BLENDER),
                       "isolation": "trusted fixed command; not an OS sandbox"}
            c["artifact"].write_text(_json(receipt), encoding="utf-8")
            marker.write_text(_json({"identity": identity, "state": "COMPLETED", "outcome_unknown": False}), encoding="utf-8")
            _event(c, "result", mode="execute", ok=True)
        except BaseException as exc:
            unknown = _unknown(exc)
            try:
                marker.write_text(_json({"identity": identity, "state": "UNKNOWN" if unknown else "FAILED", "outcome_unknown": unknown, "error": str(exc)[:500]}), encoding="utf-8")
                _event(c, "result", mode="execute", ok=False, outcome_unknown=unknown, error=str(exc)[:500])
            except Exception:
                if unknown:
                    raise exc  # A metadata failure must not clear uncertainty.
                raise
            raise
    return {"produced": str(c["artifact"]), "provider": "native-blender-studio", "visual_review_pending": True, "inference_calls": 0}


def observe(packet):
    started = time.monotonic()
    c = contract(packet)
    saved = _read_json(c["artifact"])
    for key, value in {"schema": "hive-blender-receipt-v1", "job_id": c["job_id"], "action_id": c["action_id"], "action": c["action"], "args": c["args"],
                       "asset_sha256": c["asset_sha256"], "input_sha256": c["input_sha256"], "native_seed": c["seed"]}.items():
        if saved.get(key) != value:
            raise ValueError("Engine receipt contract mismatch: " + key)
    if saved.get("outputs") != {name: digest(c["output"] / name) for name in ("scene.blend", "preview.png")}:
        raise ValueError("Saved engine outputs changed")
    if png_size(c["output"] / "preview.png") != (720, 1280):
        raise ValueError("Native preview dimensions are incorrect")
    elapsed = saved.get("body_elapsed_s")
    if type(elapsed) not in (int, float) or not math.isfinite(elapsed) or elapsed < 0:
        raise ValueError("Invalid body time receipt")
    budget = _budget(c, started, 65, 285 - elapsed)
    with locks(c, "observe") as identity:
        _prepare(c)
        _event(c, "start", mode="observe", identity=identity)
        try:
            observation_path = c["output"] / ".engine-control" / "native-observation.json"
            observation_path.unlink(missing_ok=True)
            _native(c, "observe", budget)
            _unchanged(c)
            if saved["outputs"] != {name: digest(c["output"] / name) for name in ("scene.blend", "preview.png")}:
                raise ValueError("Saved engine outputs changed during native observation")
            observed = _read_json(observation_path, 16384)
            if not isinstance(observed, dict) or type(observed.get("ok")) is not bool or not isinstance(observed.get("discrepancy"), str) or not isinstance(observed.get("facts"), dict):
                raise ValueError("Invalid native observer response")
            provenance = {"native_observation_sha256": digest(observation_path), "observer_script_sha256": digest(SCENE_SCRIPT),
                          "native_scene_sha256": digest(c["output"] / "scene.blend"), "fresh_blender_process": True}
            first = c["output"] / ".engine-control" / "first-observation.json"
            if not first.exists():
                with first.open("x", encoding="utf-8") as stream:
                    stream.write(_json({"observation": observed, "provenance": provenance}))
            observed["facts"].update(provenance)
            observed["facts"]["first_observation_sha256"] = digest(first)
            _event(c, "result", mode="observe", ok=observed["ok"])
        except BaseException as exc:
            try:
                _event(c, "result", mode="observe", ok=False, outcome_unknown=_unknown(exc), error=str(exc)[:500])
            except Exception:
                if _unknown(exc):
                    raise exc
                raise
            raise
    observed["facts"]["visual_review_pending"] = True
    observed["facts"]["inference_calls"] = 0
    return observed


def main():
    try:
        if len(sys.argv) != 4 or sys.argv[1] not in {"execute", "observe"}:
            raise ValueError("Expected execute|observe trusted-scene-script pinned-blender")
        if _safe_path(sys.argv[2]) != SCENE_SCRIPT or _safe_path(sys.argv[3]) != BLENDER.resolve():
            raise ValueError("Only the fixed trusted native script and Blender executable are admitted")
        raw = sys.stdin.buffer.read(MAX_PACKET + 1)
        if len(raw) > MAX_PACKET:
            raise ValueError("Packet exceeds 8192 bytes")
        result = (execute if sys.argv[1] == "execute" else observe)(json.loads(raw))
        print(_json(result))
        return 0
    except (Exception, KeyboardInterrupt, SystemExit) as exc:
        error = _json({"ok": False, "discrepancy": str(exc)[:600], "facts": {"outcome_unknown": _unknown(exc)}})
        print(error)
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
