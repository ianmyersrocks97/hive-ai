"""FAKE obs-websocket v5 server for validating the P10 wrapper WITHOUT a real OBS. It is NOT OBS: no capture, no encoder, no window. It speaks just enough of the protocol
(Hello/Identify with the real auth string, GetVersion, kind lists, CreateInput/CreateSourceFilter, scene/input/filter lists, GetStats, Get/Start/StopRecord, GetStreamStatus,
SetInputSettings) and writes a placeholder recording that StopRecord replaces with a small REAL mkv supplied by the test (so the checker's ffprobe/ffmpeg paths are exercised).

  python p10-obs-fake.py --config <cfg dir> --mkv <real tiny mkv> [--ignore-close] [--fail-stats-once] [--no-scroll-kind] [--extra-input]
                         [--listen-delay S] [--not-ready-for S] [--never-ready] [--fail-version] [--bad-version]   (real OBS accepts the websocket BEFORE it finishes loading and answers every request with status 207 "OBS is not ready to perform the request.")
                         [--marker FILE] [--spawn-child PIDFILE] [--rate BYTES_PER_S]   (marker = written first thing, so a child that never ran leaves no marker; spawn-child = starts a descendant and records its pid)
A file named QUIT in the config dir makes it exit (the test's stand-in for WM_CLOSE). Prints one line to stdout and one to stderr (the wrapper redirects both)."""
import argparse
import base64
import hashlib
import json
import os
import shutil
import socket
import struct
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
import resource_profile as RP  # noqa: E402

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def frame(data, op=1):
    n = len(data)
    return bytes([0x80 | op]) + (bytes([n]) if n < 126 else b"\x7e" + struct.pack(">H", n) if n < 65536 else b"\x7f" + struct.pack(">Q", n)) + data


class State:
    def __init__(self, a):
        self.a, self.t0, self.recording, self.path, self.size, self.inputs, self.items, self.filters, self.stats_failed = a, time.time(), False, None, 0, [], [], [], False
        self.lock = threading.Lock()


def handle(conn, st, password, out_dir):
    f = conn.makefile("rb")
    req = b""
    while b"\r\n\r\n" not in req:
        c = conn.recv(1)
        if not c:
            return
        req += c
    key = [l.split(b": ")[1] for l in req.split(b"\r\n") if l.lower().startswith(b"sec-websocket-key")][0].decode()
    acc = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
    conn.sendall(f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {acc}\r\n\r\n".encode())
    salt, chal = base64.b64encode(os.urandom(8)).decode(), base64.b64encode(os.urandom(8)).decode()
    conn.sendall(frame(json.dumps({"op": 0, "d": {"obsWebSocketVersion": "5.fake", "rpcVersion": 1, "authentication": {"challenge": chal, "salt": salt}}}).encode()))

    def recv(n):
        b = f.read(n)
        if len(b) < n:
            raise ConnectionError("closed")
        return b
    op, d = RP.ws_read(recv)
    ident = json.loads(d)["d"]
    if ident.get("authentication") != RP.auth_string(password, salt, chal):
        conn.close()
        return
    conn.sendall(frame(json.dumps({"op": 2, "d": {"negotiatedRpcVersion": 1}}).encode()))
    while True:
        try:
            op, d = RP.ws_read(recv)
        except (ConnectionError, OSError):
            return
        if op == 8:
            return
        if op != 1:
            continue
        m = json.loads(d)["d"]
        kind, data, rid = m["requestType"], m.get("requestData") or {}, m["requestId"]
        if st.a.never_ready or time.time() < st.ready_at:  # still "loading": a clean failed status on the OPEN connection, exactly as run-002 saw
            conn.sendall(frame(json.dumps({"op": 7, "d": {"requestType": kind, "requestId": rid, "requestStatus": {"result": False, "code": 207, "comment": "OBS is not ready to perform the request."}}}).encode()))
            continue
        try:
            res = respond(st, kind, data, out_dir)
            body = {"requestType": kind, "requestId": rid, "requestStatus": {"result": True, "code": 100}, "responseData": res}
        except Exception as e:
            body = {"requestType": kind, "requestId": rid, "requestStatus": {"result": False, "code": 600, "comment": str(e)}}
        conn.sendall(frame(json.dumps({"op": 7, "d": body}).encode()))


def respond(st, kind, data, out_dir):
    a, now = st.a, time.time()
    with st.lock:
        if kind == "GetVersion":
            if a.fail_version:
                raise RuntimeError("GetVersion: unsupported rpc version (fake non-transient failure)")
            return {} if a.bad_version else {"obsVersion": "fake", "obsWebSocketVersion": "5.fake"}
        if kind == "GetInputKindList":
            return {"inputKinds": ["color_source_v3", "text_gdiplus_v3", "image_source"]}
        if kind == "GetSourceFilterKindList":
            return {"sourceFilterKinds": [] if a.no_scroll_kind else ["scroll_filter", "color_filter"]}
        if kind == "CreateInput":
            st.inputs.append({"inputName": data["inputName"], "inputKind": data["inputKind"]})
            st.items.append({"sourceName": data["inputName"], "sceneItemEnabled": True})
            if a.extra_input and len(st.inputs) == 3:
                st.inputs.append({"inputName": "Display Capture", "inputKind": "monitor_capture"})
                st.items.append({"sourceName": "Display Capture", "sceneItemEnabled": True})
            return {"sceneItemId": len(st.items)}
        if kind == "CreateSourceFilter":
            st.filters.append({"filterName": data["filterName"], "filterKind": data["filterKind"], "sourceName": data["sourceName"]})
            return {}
        if kind == "GetSceneItemList":
            return {"sceneItems": list(st.items)}
        if kind == "GetInputList":
            return {"inputs": list(st.inputs)}
        if kind == "GetSourceFilterList":
            return {"filters": [x for x in st.filters if x["sourceName"] == data["sourceName"]]}
        if kind == "SetInputSettings":
            return {}
        if kind == "GetStreamStatus":
            return {"outputActive": False}
        if kind == "GetStats":
            if a.fail_stats_once and not st.stats_failed:
                st.stats_failed = True
                raise RuntimeError("GetStats: transient fake failure")
            s = now - st.t0
            return {"cpuUsage": 1.5, "memoryUsage": 250.0, "activeFps": 30.0, "averageFrameRenderTime": 0.8, "renderSkippedFrames": 0, "renderTotalFrames": int(s * 30),
                    "outputSkippedFrames": 0, "outputTotalFrames": int(s * 30) if st.recording else 0, "availableDiskSpace": 123456.0}
        if kind == "GetRecordStatus":
            if st.recording:
                st.size = int((now - st.rec0) * a.rate) + 64
                with open(st.path, "wb") as fh:
                    fh.write(b"\0" * st.size)
            return {"outputActive": st.recording, "outputPaused": False, "outputDuration": int(((now - st.rec0) if st.recording else 0) * 1000), "outputBytes": st.size if st.recording else 0}
        if kind == "StartRecord":
            st.recording, st.rec0 = True, now
            st.path = str(Path(out_dir) / time.strftime("%Y-%m-%d %H-%M-%S.mkv"))
            st.size = 64
            return {}
        if kind == "StopRecord":
            st.recording = False
            shutil.copyfile(a.mkv, st.path)
            return {"outputPath": st.path}
    raise RuntimeError("unsupported fake request " + kind)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--mkv", required=True)
    for f in ("ignore_close", "fail_stats_once", "no_scroll_kind", "extra_input", "never_ready", "fail_version", "bad_version"):
        ap.add_argument("--" + f.replace("_", "-"), action="store_true")
    ap.add_argument("--marker")
    ap.add_argument("--spawn-child")
    ap.add_argument("--rate", type=int, default=4000)
    ap.add_argument("--listen-delay", type=float, default=0.0)
    ap.add_argument("--not-ready-for", type=float, default=0.0)
    a = ap.parse_args()
    if a.marker:
        import ctypes
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.GetPriorityClass.argtypes = [ctypes.c_void_p]
        Path(a.marker).write_text(json.dumps({"pid": os.getpid(), "cwd": os.getcwd(), "priority_class": k.GetPriorityClass(ctypes.c_void_p(k.GetCurrentProcess()))}), encoding="utf-8")  # first effect of the process: proves it executed
    if a.spawn_child:
        import subprocess
        kid = subprocess.Popen([sys.executable, "-B", "-c", "import time; time.sleep(600)"])  # a descendant that must die with the owner's job
        Path(a.spawn_child).write_text(str(kid.pid), encoding="utf-8")
    cfg = Path(a.config)
    ws = json.loads((cfg / "plugin_config/obs-websocket/config.json").read_bytes())
    ini = (cfg / "basic/profiles/P10/basic.ini").read_text(encoding="utf-8")
    out_dir = [l.split("=", 1)[1] for l in ini.splitlines() if l.startswith("FilePath=")][0]
    st = State(a)
    time.sleep(a.listen_delay)  # not listening yet: connections are refused meanwhile
    st.ready_at = time.time() + a.not_ready_for
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 0)
    srv.bind(("127.0.0.1", ws["server_port"]))
    srv.listen(4)
    srv.settimeout(0.2)
    print("fake obs listening", ws["server_port"], flush=True)
    print("fake obs stderr line", file=sys.stderr, flush=True)
    while not ((cfg / "QUIT").exists() and not a.ignore_close):
        try:
            conn, _ = srv.accept()
        except socket.timeout:
            continue
        threading.Thread(target=handle, args=(conn, st, ws["server_password"], out_dir), daemon=True).start()


if __name__ == "__main__":
    main()
