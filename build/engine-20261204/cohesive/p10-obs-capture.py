"""P10 OBS capture rehearsal wrapper. PROPOSED and NOT RUN against a real OBS: written after p10-obs-requirements.json was frozen and refuses to run unless it is pinned.

Seam for root: `Capture(cfg)` -> preflight() / start() / row() / stop(reason) / finish(), or run() (all of them plus the control-file loop). Reuses, by re-implementation, the P07
lifecycle patterns (token-checked GuardedObs, named-mutex exclusive session, owned-Popen launch/close, readback) WITHOUT importing or running p07-obs-tool.py (old holds/owners).
Reuses scripts/resource_profile.py read-only (stdlib obs-websocket client, OBS stat keys, nvidia-smi/RAM samplers; streaming stays refused there) and the existing disk_admission.

Commands (stdout is JSON). Do NOT redirect stdout to a file inside the run root: the shell would create the run root first and preflight/start refuse a non-empty root. receipt.json in the run root is authoritative; capture stdout through the harness or a path outside the run root:
  plan      --job-timeout-s T [--interval-s 2]                                   -> the reservation demands from the measured plan coefficients
  preflight --run-root R --expect-requirements-sha256 H                          -> read-only checks and the protected baseline (writes nothing)
  run       --run-root R --store S --op-key K --demand-portable-bytes N --demand-out-bytes N --demand-run-bytes N --expect-requirements-sha256 H
            [--interval-s 2] [--root-pid P --root-token T] [--watch-pid PID:TOKEN ...]
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))
import resource_profile as RP  # noqa: E402  (stdlib obs-websocket client; read-only reuse)
from hive import disk_admission as DA  # noqa: E402
from hive.storage import _alive, _start_token  # noqa: E402

P07 = Path("C:/hive-work/p07-apps/obs")
PORT, MUTEX = 27110, "Local\\HIVE_P10_OBS_portable"
CONNECT_DEADLINE_S, SHUTDOWN_GRACE_S = 35, 20  # inherited from the P07-qualified launch()/close_owned(); liveness bounds, not capture budgets
SCHEMA = "hive-p10-obs-receipt-v1"
POLL_S = 0.25  # the launch loop's existing retry interval (inherited from P07 launch()), reused for readiness polls: not a new budget
NOT_READY_CODE = 207  # obs-websocket RequestStatus::NotReady, "OBS is not ready to perform the request."
MARKER = "portable_mode.txt"  # the generated OBS portable sentinel: not a bound runtime member; the wrapper writes its own empty one
SEQ, BG, SCROLL = "P10 sequence", "P10 background", "P10 scroll"
EXPECTED_ITEMS = {BG, SCROLL, SEQ}
KIND_CANDIDATES = {"color": ["color_source_v3", "color_source_v2", "color_source"], "text": ["text_gdiplus_v3", "text_gdiplus_v2"]}
ARGV_TAIL = ["--portable", "--profile", "P10", "--collection", "P10", "--scene", "P10", "--minimize-to-tray", "--disable-updater", "--only-bundled-plugins", "--disable-missing-files-check"]


class Refusal(RuntimeError):
    """A precondition or ownership check failed: nothing further is done by that step."""


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def dump(p, v):
    p = Path(p)
    tmp = p.with_name(p.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(v, f, indent=1, sort_keys=True, default=str)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)


def append_row(p, v):
    with open(p, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(v, sort_keys=True, default=str) + "\n")
        f.flush()
        os.fsync(f.fileno())


def ini_path(p):
    """A Windows path as an OBS .ini value, in OBS's OWN on-disk form: every backslash doubled (what OBS itself writes and re-reads: the P07 resaved profile and the AppData profile both show
    two backslashes per separator). A single backslash starts an escape in OBS's config parser: in run-003 the path .../p10-obs/run-003/out (single backslashes) became CARRIAGE RETURN + "un-003"
    ("Recording stopped because of bad output path"). Doubling is safe for every component, including ones that start with r, n or t."""
    return str(p).replace("\\", "\\\\")


def native_out_bytes(rec):
    """R1: the OBS GetRecordStatus.outputBytes counter as a measurement, or (None, reason) when it is absent or not a valid current counter. Windows does not refresh the directory size of a file that
    is still open (run-004: 421888 on disk while OBS reported 1715140 -> 3664694), so this counter is the live signal. A missing or invalid value is NEVER turned into zero or into a guess."""
    if rec is None:
        return None, "GetRecordStatus unavailable"
    v = rec.get("outputBytes")
    if v is None:
        return None, "outputBytes absent from GetRecordStatus"
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v in (float("inf"), float("-inf")) or v < 0 or (isinstance(v, float) and not v.is_integer()):
        return None, f"outputBytes is not a valid byte counter: {v!r}"
    return int(v), None


def dir_bytes(p):
    """Bytes of a tree by scandir, never following links; 0 when absent."""
    total, stack = 0, [str(p)]
    while stack:
        try:
            with os.scandir(stack.pop()) as it:
                for e in it:
                    if e.is_symlink():
                        continue
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
                    elif e.is_file(follow_symlinks=False):
                        total += e.stat(follow_symlinks=False).st_size
        except OSError:
            continue
    return total


# ---------------------------------------------------------------- every outside-world touch point (tests replace members; production uses these)
class Host:
    def now(self): return time.time()
    def perf(self): return time.perf_counter()
    def sleep(self, s): time.sleep(s)
    def token(self, pid): return _start_token(pid)

    def alive(self, pid, token):
        """The process is running (exit code check, NOT just OpenProcess: a held handle keeps an exited process readable) AND its start token equals `token`."""
        return bool(pid) and _alive(pid) and _start_token(pid) == token

    def obs_processes(self):
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq obs64.exe", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=10, check=True).stdout
        return [int(l.split('","')[1]) for l in out.splitlines() if l.strip().lower().startswith('"obs64.exe"')]

    def listener_pids(self, port):
        """Owning pids of every listening TCP socket on `port` (IPv4 and IPv6) from GetExtendedTcpTable: no subprocess, no name lookup."""
        iph, owners = ctypes.windll.iphlpapi, set()
        for af, row, off in ((2, 24, 20), (23, 56, 52)):
            size = ctypes.c_ulong(0)
            iph.GetExtendedTcpTable(None, ctypes.byref(size), False, af, 3, 0)
            buf = ctypes.create_string_buffer(size.value)
            if iph.GetExtendedTcpTable(buf, ctypes.byref(size), False, af, 3, 0) != 0:
                raise OSError("GetExtendedTcpTable failed")
            for i in range(struct.unpack_from("<I", buf, 0)[0]):
                base = 4 + i * row
                lport = struct.unpack_from("<I", buf, base + (8 if af == 2 else 20))[0] & 0xFFFF
                if socket.ntohs(lport) == port:
                    owners.add(struct.unpack_from("<I", buf, base + off)[0])
        return owners

    def map_argv(self, argv):
        """Hook for validation only: tests map the OBS argv to a fake server; production returns it unchanged."""
        return argv

    def spawn(self, argv, env, cwd, out, err):
        """B1: the owned child is created SUSPENDED, assigned to a kill-on-close Job Object (existing experiment_compare._new_job, the helper adapter_runtime.ChildJob uses) and only then
        resumed (adapter_runtime._resume_process), so it executes nothing outside the job and its descendants inherit membership. If the job cannot be made or the assignment/resume fails
        the child is killed before it ran and the spawn raises. Closing the returned handle (or the death of this process) kills the whole tree. Normal priority (no BELOW_NORMAL, which would
        bias OBS timing), the requested cwd, separate stdout/stderr files and the requested hidden window (STARTUPINFO SW_HIDE, no NO_WINDOW flag) are kept as before.
        -> (process, close_job)."""
        from hive import adapter_runtime as AR
        from hive import experiment_compare as EC
        made = EC._new_job()
        if not made:
            raise Refusal("kill-on-close job object unavailable: refusing to spawn an unconfined OBS")
        assign, close = made
        info = subprocess.STARTUPINFO()
        info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        info.wShowWindow = 0
        p = None
        try:
            p = subprocess.Popen(self.map_argv(argv), cwd=cwd, env=env, startupinfo=info, stdout=out, stderr=err, creationflags=AR.CREATE_SUSPENDED)
            if not assign(p):
                raise OSError("child could not be assigned to the job object; it never ran")
            AR._resume_process(p)
        except BaseException:
            if p is not None:
                p.kill()
                p.wait()
            close()
            raise
        return p, close

    def post_close(self, pid):
        cb_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def cb(hwnd, _):
            p = ctypes.c_ulong()
            ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
            if p.value == pid:
                ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)
            return True
        ctypes.windll.user32.EnumWindows(cb_type(cb), 0)

    def gpu(self): return RP._gpu()
    def ram(self): return RP._ram()

    def proc_ws(self, pid):
        """Working set bytes of `pid` or None."""
        class PMC(ctypes.Structure):
            _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong)] + [(n, ctypes.c_size_t) for n in ("Peak", "WorkingSetSize", "QPPP", "QPP", "QPNPP", "QNPP", "Pagefile", "PeakPagefile")]
        k = ctypes.windll.kernel32
        k.OpenProcess.restype = ctypes.c_void_p
        h = k.OpenProcess(0x1000, False, pid)
        if not h:
            return None
        try:
            m = PMC()
            m.cb = ctypes.sizeof(m)
            return m.WorkingSetSize if ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(h), ctypes.byref(m), m.cb) else None
        finally:
            k.CloseHandle(ctypes.c_void_p(h))

    def self_cpu_s(self):
        from ctypes import wintypes as w
        t = [w.FILETIME() for _ in range(4)]
        k = ctypes.windll.kernel32
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.GetProcessTimes.argtypes = [ctypes.c_void_p] + [ctypes.POINTER(w.FILETIME)] * 4
        if not k.GetProcessTimes(ctypes.c_void_p(k.GetCurrentProcess()), *map(ctypes.byref, t)):
            return None
        ft = lambda x: ((x.dwHighDateTime << 32) | x.dwLowDateTime) / 1e7
        return ft(t[2]) + ft(t[3])  # kernel + user CPU seconds of this process

    def media(self):
        c = json.loads(Path("C:/Users/ianmy/AppData/Local/MOM-Consolidation-20261203/runtime.json").read_bytes())
        return c["ffprobe"], c["ffmpeg"]

    def probe(self, path):
        ffprobe, _ = self.media()
        out = subprocess.run([ffprobe, "-v", "error", "-count_frames", "-show_streams", "-show_format", "-of", "json", str(path)], capture_output=True, check=True, text=True).stdout
        return json.loads(out)

    def decode_ok(self, path):
        _, ffmpeg = self.media()
        return subprocess.run([ffmpeg, "-v", "error", "-xerror", "-i", str(path), "-f", "null", "-"], capture_output=True).returncode == 0

    def governor(self, root):
        """Read-only observation of the EXISTING governor, verbatim outcomes (never bypassed, edited or stubbed)."""
        from hive import local_profile as LP
        out = {}
        try:
            out["measure"] = LP.measure(root)
        except Exception as e:
            out["measure"] = {"error": f"{type(e).__name__}: {e}"}
        for name, cat, demand in (("local_inference", "local_inference", None), ("local_training", "local_training", None),
                                  ("cpu_demand", "local_inference", {"device": "cpu", "ram_mib": 0, "cpu_threads": 1})):
            try:
                out[name] = {"value": LP.check(root, cat, demand=demand)}
            except Exception as e:
                out[name] = {"refused": f"{type(e).__name__}: {e}"}
        return out


class Cfg:
    """Everything a run needs; the defaults are the production paths. Tests pass scratch paths and a fake exe."""
    def __init__(self, run_root, store=None, op_key=None, demands=None, interval_s=2, expect_sha=None, root_pid=None, root_token=None, watch=(),
                 runtime_src=P07 / "portable", binding=P07 / "source-binding-v2.json", original_obs=Path("C:/Users/ianmy/AppData/Roaming/obs-studio"),
                 cohesive=HERE, requirements=HERE / "p10-obs-requirements.json", port=PORT, mutex=MUTEX, exe_rel="bin/64bit/obs64.exe", p07=P07):
        self.run, self.store, self.op_key, self.demands = Path(run_root), store, op_key, demands or {}
        self.interval_s, self.expect_sha, self.root_pid, self.root_token, self.watch = interval_s, expect_sha, root_pid, root_token, list(watch)
        self.runtime_src, self.binding, self.original_obs, self.cohesive, self.requirements = Path(runtime_src), Path(binding), Path(original_obs), Path(cohesive), Path(requirements)
        self.port, self.mutex, self.exe_rel, self.p07 = port, mutex, exe_rel, Path(p07)
        r = self.run
        self.portable, self.out, self.tmp, self.native, self.control, self.evidence = r / "portable", r / "out", r / "tmp", r / "native", r / "control", r / "evidence"
        self.exe = self.portable / exe_rel
        self.cfgdir = self.portable / "config/obs-studio"


class Mutex:
    """Named OS mutex: one P10 OBS session at a time (P07 ExclusiveSession pattern, own name)."""
    def __init__(self, name): self.name, self.handle = name, None

    def __enter__(self):
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateMutexW.restype = ctypes.c_void_p
        self.k, self.handle = k, k.CreateMutexW(None, True, self.name)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        if ctypes.get_last_error() == 183:
            k.CloseHandle(ctypes.c_void_p(self.handle))
            self.handle = None
            raise Refusal("another coordinator owns the P10 OBS recipe")
        return self

    def __exit__(self, *_):
        if self.handle:
            self.k.ReleaseMutex(ctypes.c_void_p(self.handle))
            self.k.CloseHandle(ctypes.c_void_p(self.handle))
            self.handle = None


class ObsRequestError(RuntimeError):
    """An obs-websocket request answered with a failed status. resource_profile.Obs.request keeps only the comment, so the readiness probe keeps the code too."""
    def __init__(self, kind, code, comment):
        super().__init__(f"{kind}: {comment}")
        self.kind, self.code, self.comment = kind, code, comment


class NotReady(ObsRequestError):
    """The ONLY transient answer: OBS accepted the websocket but has not finished loading (status 207)."""


class Guard:
    """Every OBS request re-verifies the owned generation (token + owner record) and measures its own round trip (P07 GuardedObs pattern)."""
    def __init__(self, native, identity, host, owner_path, latencies):
        self.native, self.identity, self.host, self.owner_path, self.lat = native, identity, host, Path(owner_path), latencies

    def request(self, kind, data=None):
        if json.loads(self.owner_path.read_bytes()) != self.identity or not self.host.alive(self.identity["pid"], self.identity["token"]):
            raise Refusal("stale application session generation")
        t = self.host.perf()
        try:
            return self.native.request(kind, data)
        finally:
            self.lat.setdefault(kind, []).append(round((self.host.perf() - t) * 1000, 3))

    def probe_ready(self):
        """GetVersion with the generation guard, keeping the obs-websocket status code (the P07 client's request() drops it): 207 -> NotReady (retry), any other failed status -> ObsRequestError
        (fatal). Uses the P07 client's own framing (_send/_msg) on the open connection; the latency of every attempt is recorded like any request."""
        if json.loads(self.owner_path.read_bytes()) != self.identity or not self.host.alive(self.identity["pid"], self.identity["token"]):
            raise Refusal("stale application session generation")
        rid, t = uuid.uuid4().hex, self.host.perf()
        try:
            self.native._send({"op": 6, "d": {"requestType": "GetVersion", "requestId": rid, "requestData": {}}})
            while True:
                m = self.native._msg()
                if m["op"] == 7 and m["d"]["requestId"] == rid:
                    st = m["d"]["requestStatus"]
                    if st.get("result"):
                        return m["d"].get("responseData") or {}
                    cls = NotReady if st.get("code") == NOT_READY_CODE else ObsRequestError
                    raise cls("GetVersion", st.get("code"), st.get("comment"))
        finally:
            self.lat.setdefault("GetVersion", []).append(round((self.host.perf() - t) * 1000, 3))

    def close(self): self.native.close()


class Capture:
    def __init__(self, cfg, host=None):
        self.cfg, self.h = cfg, host or Host()
        self.rows, self.failures, self.lat, self.res, self.proc, self.obs, self.ident, self.secret = [], [], {}, None, None, None, None, None
        self.status, self.exit_confirmed, self.mutex, self.stop_facts, self.start_facts, self.job = "NOT_STARTED", True, None, {}, {}, {}
        self.out_path = None
        self.job_close = None
        self.allowance_trigger = None
        self.measurement_unavailable = None

    # ------------------------------------------------------------ requirements pin, preflight
    def req_sha(self):
        have = sha(self.cfg.requirements)
        if not self.cfg.expect_sha or have != self.cfg.expect_sha:
            raise Refusal(f"requirements not pinned or changed: expected {self.cfg.expect_sha}, file {have}")
        return have

    def protected(self):
        c, out = self.cfg, {}

        def add(label, base, files):
            for f in files:
                if f.is_file() and not f.is_symlink():
                    out[label + "/" + f.relative_to(base).as_posix()] = sha(f)
        add("appdata_obs", c.original_obs, c.original_obs.rglob("*"))
        add("p07_portable_config", c.p07 / "portable/config", (c.p07 / "portable/config").rglob("*"))
        add("p07_artifacts", c.p07, [*c.p07.glob("qualification-*/*"), *(c.p07 / "input").rglob("*"), *c.p07.glob("source-binding*.json"), *c.p07.glob("owned-process-*.json"),
                                      c.p07 / "current-owned-session.json"])
        add("cohesive_p07", c.cohesive, c.cohesive.glob("p07-*"))
        return out

    def preflight(self):
        c, checks = self.cfg, []

        def chk(name, ok, detail=None):
            checks.append({"id": name, "ok": bool(ok), "detail": detail})
        try:
            chk("requirements_pinned", bool(self.req_sha()))
        except Refusal as e:
            chk("requirements_pinned", False, str(e))
        chk("run_root_absent_or_empty", not c.run.exists() or not any(c.run.iterdir()), str(c.run))
        procs = self.h.obs_processes()
        chk("no_obs_process", not procs, procs)
        chk("port_free", not self.h.listener_pids(c.port), sorted(self.h.listener_pids(c.port)))
        chk("runtime_source_present", (c.runtime_src / c.exe_rel).is_file() and c.binding.is_file())
        try:  # the same file-set rule the copy applies, read-only and without copying: a mismatch is visible BEFORE any run root or reservation exists
            binding, have = self._runtime_source_set()
            chk("runtime_source_set_matches_binding", have == set(binding), {"extra": sorted(have - set(binding))[:3], "missing": sorted(set(binding) - have)[:3]})
        except Exception as e:
            chk("runtime_source_set_matches_binding", False, f"{type(e).__name__}: {str(e)[:200]}")
        stale = [str(p) for p in c.run.parent.glob("*/owner.json") if json.loads(p.read_bytes()).get("token") and self.h.alive(json.loads(p.read_bytes())["pid"], json.loads(p.read_bytes())["token"])]
        chk("no_live_stale_owner", not stale, stale)
        base = self.protected()
        return {"ok": all(x["ok"] for x in checks), "checks": checks, "protected_baseline_files": len(base), "protected_baseline_sha256": hashlib.sha256(json.dumps(base, sort_keys=True).encode()).hexdigest(),
                "wall": self.h.now()}, base

    # ------------------------------------------------------------ start
    def _reserve(self):
        c = self.cfg
        d = c.demands
        demands = [{"path": str(c.portable), "bytes": int(d["portable"]), "kind": "build", "observe_growth": False},
                   {"path": str(c.out), "bytes": int(d["out"]), "kind": "output"},
                   {"path": str(c.run), "bytes": int(d["run"]), "kind": "temp", "observe_growth": False}]
        self.res = DA.reserve(c.store, c.op_key, demands)

    def _runtime_source_set(self):
        """Read-only (no copy, no hashing): -> (binding files, source member set). ONLY the exact root `portable_mode.txt` is recognised as the generated portable sentinel and left out of the
        member set; if present it must be a regular, non-symlink, zero-byte file (anything else refuses). Every other extra or missing file stays a refusal in the caller; config/ is never a member."""
        c = self.cfg
        binding = json.loads(c.binding.read_bytes())["files"]
        m = c.runtime_src / MARKER
        if m.exists() or m.is_symlink():
            if m.is_symlink() or not m.is_file() or m.stat().st_size != 0:
                raise Refusal(f"runtime source {MARKER} must be a regular, non-symlink, zero-byte file (the generated portable sentinel); found something else")
        have = {p.relative_to(c.runtime_src).as_posix() for p in c.runtime_src.rglob("*") if p.is_file() and not p.relative_to(c.runtime_src).as_posix().startswith("config/")} - {MARKER}
        return binding, have

    def _copy_runtime(self):
        c = self.cfg
        binding, have = self._runtime_source_set()
        if have != set(binding):
            raise Refusal(f"runtime source file set differs from the binding: extra {sorted(have - set(binding))[:3]} missing {sorted(set(binding) - have)[:3]}")
        bad, total = [], 0
        for rel, meta in sorted(binding.items()):
            src, dst = c.runtime_src / rel, c.portable / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            if sha(dst) != meta["sha256"]:
                bad.append(rel)
            total += dst.stat().st_size
        (c.portable / MARKER).write_text("", encoding="utf-8")  # the wrapper's OWN empty marker; the source marker is never copied or touched
        facts = {"files": len(binding), "bytes": total, "mismatches": bad, "exe_sha256": sha(c.exe)}
        dump(c.evidence / "runtime-verify.json", facts)
        if bad:
            raise Refusal(f"runtime copy mismatches binding: {bad[:3]}")
        return facts

    def _write_config(self):
        c, self.secret = self.cfg, os.urandom(24).hex()
        for d in (c.cfgdir / "basic/profiles/P10", c.cfgdir / "basic/scenes", c.cfgdir / "plugin_config/obs-websocket"):
            d.mkdir(parents=True, exist_ok=True)
        dump(c.cfgdir / "plugin_config/obs-websocket/config.json", dict(server_enabled=True, server_port=c.port, auth_required=True, server_password=self.secret, alerts_enabled=False, first_load=False))
        (c.cfgdir / "global.ini").write_text("[General]\nEnableAutoUpdates=false\nBrowserHWAccel=false\nLastVersion=537001986\n", encoding="utf-8")
        (c.cfgdir / "user.ini").write_text("[General]\nFirstRun=true\nConfirmOnExit=false\nWarnedAboutClosingDocks=true\n[Basic]\nProfile=P10\nProfileDir=P10\nSceneCollection=P10\nSceneCollectionFile=P10\nConfigOnNewProfile=false\n", encoding="utf-8")
        (c.cfgdir / "basic/profiles/P10/basic.ini").write_text(
            "[General]\nName=P10\n[Output]\nMode=Simple\n[SimpleOutput]\nFilePath=" + ini_path(c.out.resolve()) + "\nRecFormat2=mkv\nRecQuality=Small\nRecEncoder=x264\nStreamEncoder=x264\nVBitrate=2500\nABitrate=128\nUseAdvanced=false\nRecRB=false\n"
            "[Video]\nBaseCX=720\nBaseCY=1280\nOutputCX=720\nOutputCY=1280\nFPSType=0\nFPSCommon=30\nColorFormat=NV12\nColorSpace=709\nColorRange=Partial\n[Audio]\nSampleRate=48000\nChannelSetup=Stereo\n", encoding="utf-8")
        scene = dict(name="P10", sources=[dict(name="P10", id="scene", settings=dict(items=[]))], groups=[], scene_order=[dict(name="P10")], current_scene="P10", current_program_scene="P10",
                     current_transition="Fade", transition_duration=0, transitions=[], quick_transitions=[], saved_projectors=[], preview_locked=False, modules={}, version=2)
        for k in ("DesktopAudioDevice1", "DesktopAudioDevice2", "AuxAudioDevice1", "AuxAudioDevice2", "AuxAudioDevice3", "AuxAudioDevice4"):
            scene[k] = None
        dump(c.cfgdir / "basic/scenes/P10.json", scene)

    def _launch(self):
        c, h = self.cfg, self.h
        if h.listener_pids(c.port):
            raise Refusal("port already owned before launch")
        argv = [str(c.exe), *ARGV_TAIL]
        env = dict(os.environ, TEMP=str(c.tmp), TMP=str(c.tmp), TMPDIR=str(c.tmp), PYTHONDONTWRITEBYTECODE="1")
        self._out, self._err = open(c.native / "obs.stdout.txt", "wb"), open(c.native / "obs.stderr.txt", "wb")
        self.proc, self.job_close = h.spawn(argv, env, str(c.exe.parent), self._out, self._err)
        token = h.token(self.proc.pid)
        if not token:
            raise Refusal("new native process start token unavailable")  # self.ident stays None: stop() then works from the owned Popen handle alone
        self.ident = dict(pid=self.proc.pid, token=token, argv=argv, started_at=h.now(), generation=uuid.uuid4().hex, exe_sha256=sha(c.exe))
        dump(c.run / "owner.json", self.ident)  # before any websocket request or record effect
        # Bounded readiness handshake (one CONNECT_DEADLINE_S for connect + ready). run-002 showed OBS accepts the websocket BEFORE it finishes loading and answers GetVersion with status 207;
        # that, and only that (plus transient connect/transport errors), is retried. A real error (other failed status, no obsVersion, stale generation, foreign listener) fails at once.
        # self.obs is assigned ONLY after readiness, so a failed handshake can never leave a closed socket for stop() to use. Every attempt is preserved in start.ready_attempts and evidence/ready-attempts.json.
        deadline = h.perf() + CONNECT_DEADLINE_S
        attempts, native = self.start_facts.setdefault("ready_attempts", []), None

        def note(phase, outcome, **kw):
            attempts.append(dict(n=len(attempts) + 1, wall=h.now(), phase=phase, outcome=outcome, **kw))
        try:
            while self.proc.poll() is None and h.perf() < deadline:
                try:
                    if native is None:
                        native = RP.Obs.connect(port=c.port, password=self.secret, timeout=2)
                    guard = Guard(native, self.ident, h, c.run / "owner.json", self.lat)
                    version = guard.probe_ready()
                except NotReady as e:  # a clean status on an open connection: poll again on the same socket
                    note("ready", "not_ready", code=e.code, comment=e.comment)
                    h.sleep(POLL_S)
                    continue
                except (OSError, ConnectionError) as e:  # not listening yet / closed / timed out: drop the socket, reconnect next attempt
                    note("connect" if native is None else "transport", "transient", error=f"{type(e).__name__}: {str(e)[:120]}")
                    if native is not None:
                        try:
                            native.close()
                        except Exception:
                            pass
                        native = None
                    h.sleep(POLL_S)
                    continue
                except BaseException as e:
                    note("ready", "fatal", error=f"{type(e).__name__}: {str(e)[:160]}", code=getattr(e, "code", None))
                    raise
                if not isinstance(version, dict) or not version.get("obsVersion"):
                    note("ready", "fatal", error="GetVersion answered without obsVersion")
                    raise Refusal("GetVersion answered without obsVersion: not an obs-websocket server")
                if h.listener_pids(c.port) != {self.ident["pid"]}:
                    note("ready", "fatal", error="listener is not the owned pid")
                    raise Refusal("listener ownership is not the owned pid")
                note("ready", "ready")
                self.start_facts["version"] = version
                self.obs, native = guard, None
                return
            note("deadline", "refused", owned_exited=self.proc.poll() is not None)
            raise Refusal(f"owned OBS did not become ready within {CONNECT_DEADLINE_S}s (owned process {'exited' if self.proc.poll() is not None else 'alive'}); last attempt: {attempts[-1:] if attempts else None}")
        finally:
            if native is not None:
                try:
                    native.close()
                except Exception:
                    pass
            dump(c.evidence / "ready-attempts.json", attempts)

    def _scene(self):
        o, ev = self.obs, self.cfg.evidence
        kinds = o.request("GetInputKindList", {"unversioned": False})["inputKinds"]
        pick = {k: next((x for x in KIND_CANDIDATES[k] if x in kinds), None) for k in KIND_CANDIDATES}
        fkinds = [f["filterKind"] if isinstance(f, dict) else f for f in o.request("GetSourceFilterKindList").get("sourceFilterKinds", [])]
        if not pick["color"] or not pick["text"] or "scroll_filter" not in fkinds:
            raise Refusal(f"CAPTURE_SOURCE_UNAVAILABLE: kinds {pick}, scroll_filter listed {'scroll_filter' in fkinds}")
        font = {"face": "Arial", "size": 110, "style": "Bold", "flags": 1}
        o.request("CreateInput", dict(sceneName="P10", inputName=BG, inputKind=pick["color"], inputSettings=dict(color=0xFF402060, width=720, height=1280), sceneItemEnabled=True))
        o.request("CreateInput", dict(sceneName="P10", inputName=SCROLL, inputKind=pick["text"], inputSettings=dict(text="HIVE P10 OBS REHEARSAL", font=font, color=0xFFFFFFFF), sceneItemEnabled=True))
        o.request("CreateSourceFilter", dict(sourceName=SCROLL, filterName="P10 scroll motion", filterKind="scroll_filter", filterSettings=dict(speed_x=120.0, speed_y=0.0, loop=True)))
        o.request("CreateInput", dict(sceneName="P10", inputName=SEQ, inputKind=pick["text"], inputSettings=dict(text="SEQ 0", font=dict(font, size=60), color=0xFF00FFFF), sceneItemEnabled=True))
        items = o.request("GetSceneItemList", {"sceneName": "P10"})["sceneItems"]
        inputs = o.request("GetInputList")["inputs"]
        filters = o.request("GetSourceFilterList", {"sourceName": SCROLL})["filters"]
        facts = {"kinds": pick, "items": [{"name": i["sourceName"], "enabled": i["sceneItemEnabled"]} for i in items], "inputs": [{"name": i["inputName"], "kind": i["inputKind"]} for i in inputs],
                 "scroll_filters": [f.get("filterKind") for f in filters]}
        dump(ev / "scene-readback.json", facts)
        if {i["name"] for i in facts["items"]} != EXPECTED_ITEMS or len(facts["items"]) != 3 or len(facts["inputs"]) != 3 or not all(i["enabled"] for i in facts["items"]) or facts["scroll_filters"] != ["scroll_filter"]:
            raise Refusal("scene readback differs from the three allowed OBS-owned items")
        return facts

    def start(self):
        c, h = self.cfg, self.h
        self.req_sha()
        self.mutex = Mutex(c.mutex).__enter__()
        try:
            for p in c.run.parent.glob("*/owner.json"):
                old = json.loads(p.read_bytes())
                if old.get("token") and h.alive(old["pid"], old["token"]):
                    raise Refusal("prior owned OBS remains live; reconcile " + str(old["pid"]))
            if h.obs_processes():
                raise Refusal("an obs64.exe process already exists: not ours, nothing is closed on its behalf")
            self._reserve()
            self.exit_confirmed = True
            c.run.mkdir(parents=True, exist_ok=False)
            dump(c.run / "session.json", dict(pid=os.getpid(), token=h.token(os.getpid()), requirements_sha256=self.cfg.expect_sha, run_root=str(c.run), reservation=self.res["rid"], started_at=h.now()))
            for d in (c.out, c.tmp, c.native, c.control, c.evidence):
                d.mkdir(parents=True, exist_ok=True)
            self.protected_before = self.protected()
            dump(c.evidence / "protected-before.json", self.protected_before)
            self.start_facts["cpu_self_s_start"], self.start_facts["wrapper_ws_start"] = h.self_cpu_s(), h.proc_ws(os.getpid())
            self.start_facts["runtime"] = self._copy_runtime()
            self._write_config()
            self.status = "LAUNCHING"
            self._launch()
            self.start_facts["scene"] = self._scene()
            gov = h.governor(c.run)
            dump(c.evidence / "governor-first.json", dict(gov, wall=h.now()))
            t0 = h.perf()
            self.record_request_wall = h.now()
            self.obs.request("StartRecord")
            deadline = h.perf() + CONNECT_DEADLINE_S
            while True:
                st = self.obs.request("GetRecordStatus")
                if st.get("outputActive") and (st.get("outputBytes") or 0) > 0:
                    break
                if self.proc.poll() is not None or h.perf() > deadline:
                    raise Refusal("recording did not produce bytes while the owned OBS was alive")
                h.sleep(0.25)
            self.start_facts["start_record_to_first_bytes_ms"] = round((h.perf() - t0) * 1000, 3)
            self.start_facts["record_started_wall"] = self.record_request_wall
            self.status = "RECORDING"
            self.row()
            dump(c.control / "ready.json", dict(pid=self.ident["pid"], token=self.ident["token"], record_started_wall=self.record_request_wall, first_sample_wall=self.rows[0]["wall"], run_root=str(c.run)))
        except BaseException as e:
            self.failures.append(f"start: {type(e).__name__}: {str(e)[:300]}")
            self.status = "FAILED"
            raise

    # ------------------------------------------------------------ one sample row
    def _req(self, row, kind, data=None):
        try:
            return self.obs.request(kind, data)
        except Refusal:
            raise
        except Exception as e:
            row["unavailable"][kind] = f"{type(e).__name__}: {str(e)[:160]}"
            return None

    def row(self):
        c, h, n = self.cfg, self.h, len(self.rows)
        r = {"n": n, "wall": h.now(), "unavailable": {}}
        stats, rec, stream = self._req(r, "GetStats"), self._req(r, "GetRecordStatus"), self._req(r, "GetStreamStatus")
        self._req(r, "SetInputSettings", {"inputName": SEQ, "inputSettings": {"text": f"SEQ {n} {r['wall']:.3f}"}, "overlay": True})
        r["obs"] = {k: (stats or {}).get(k) for k in RP.OBS_KEYS + ("availableDiskSpace",)} if stats else None
        r["record"] = {k: (rec or {}).get(k) for k in ("outputActive", "outputPaused", "outputDuration", "outputBytes")} if rec else None
        r["stream_active"] = (stream or {}).get("outputActive") if stream else None
        r["latency_ms"] = {k: v[-1] for k, v in self.lat.items() if v}
        g = h.gpu()
        r["gpu"] = g or None
        if not g:
            r["unavailable"]["gpu"] = "nvidia-smi unavailable"
        try:
            tot, avail = h.ram()
            r["ram"] = {"total_mib": tot, "available_mib": avail}
        except Exception as e:
            r["ram"], r["unavailable"]["ram"] = None, repr(e)
        r["ws"] = {"obs": h.proc_ws(self.ident["pid"]), "watch": {str(p): (h.proc_ws(p) if h.alive(p, t) else None) for p, t in c.watch}}
        disk_out = dir_bytes(c.out)
        obs_out, why = native_out_bytes(rec)
        if why:
            r["unavailable"]["outputBytes"] = why  # reported honestly: not a measured zero, not carried forward; the disk measurement alone judges this row
        r["disk"] = {"out_bytes": disk_out, "out_bytes_obs": obs_out, "out_bytes_effective": disk_out if obs_out is None else max(disk_out, obs_out),
                     "out_bytes_source": "disk_only_obs_unavailable" if obs_out is None else ("obs" if obs_out > disk_out else "disk"),
                     "dynamic_run_bytes": sum(dir_bytes(d) for d in (c.tmp, c.native, c.evidence, c.control)),  # B2: EXCLUDES out/ (the recording is judged against the out allowance, everything else against the run allowance)
                     "free_bytes": shutil.disk_usage(c.run).free}
        r["owner_listener_ok"] = h.listener_pids(c.port) == {self.ident["pid"]}
        self.rows.append(r)
        append_row(c.evidence / "samples.jsonl", r)
        return r

    # ------------------------------------------------------------ positive stop
    def stop(self, reason):
        h, c = self.h, self.cfg
        f = self.stop_facts = {"reason": reason, "stop_called_wall": h.now()}
        if self.proc is None:
            return f
        try:
            if self.obs and self.proc.poll() is None:
                t = h.perf()
                try:
                    resp = self.obs.request("StopRecord")
                    f["stop_ack_ms"], self.out_path = round((h.perf() - t) * 1000, 3), resp.get("outputPath")
                    deadline = h.perf() + SHUTDOWN_GRACE_S
                    while True:
                        st = self.obs.request("GetRecordStatus")
                        if not st.get("outputActive"):
                            f["record_inactive_after_ms"], f["record_inactive_observed"] = round((h.perf() - t) * 1000, 3), True
                            break
                        if self.proc.poll() is not None or h.perf() > deadline:
                            f["record_inactive_observed"] = False
                            break
                        h.sleep(0.25)
                except Exception as e:
                    f["stop_request_error"] = f"{type(e).__name__}: {str(e)[:200]}"
                finally:
                    try:
                        self.obs.close()
                    except Exception:
                        pass
            f["stop_to_close_started_wall"] = h.now()
            self._exit_owned(f)
        finally:
            for fh in (getattr(self, "_out", None), getattr(self, "_err", None)):
                if fh:
                    fh.close()
        f["listener_after"] = sorted(h.listener_pids(c.port))
        return f

    def _exit_owned(self, f):
        h, proc, tok = self.h, self.proc, (self.ident or {}).get("token")
        t = h.perf()
        if proc.poll() is None:
            if tok and h.token(proc.pid) != tok:
                f["method"], self.exit_confirmed = "identity-changed", False
                raise Refusal("OBS owner identity changed")
            h.post_close(proc.pid)
            try:
                f["exit_code"], f["method"] = proc.wait(timeout=SHUTDOWN_GRACE_S), "graceful"
            except subprocess.TimeoutExpired:
                proc.terminate()  # the OWNED handle: it can never name a reused pid, so no token is required
                f["method"] = "forced"
                try:
                    f["exit_code"] = proc.wait(timeout=SHUTDOWN_GRACE_S)
                except subprocess.TimeoutExpired:
                    pass
        else:
            f["method"], f["exit_code"] = "already-exited", proc.returncode
        f["stop_to_exit_ms"] = round((h.perf() - t) * 1000, 3)
        self._close_job(f)
        f["exit_confirmed"] = self.exit_confirmed = proc.poll() is not None  # decided from the owned handle only

    def _close_job(self, f):
        """B1: close the kill-on-close job AFTER the owned exit is confirmed (the muxer is closed; any descendant dies with the job), or as the last resort when it is not."""
        if not self.job_close:
            return
        before = self.proc.poll() is not None
        try:
            self.job_close()
        except Exception as e:
            f["job_close_error"] = f"{type(e).__name__}: {str(e)[:120]}"
        finally:
            self.job_close = None
        f["job_closed"], f["job_closed_after_confirmed_exit"] = True, before
        if not before:
            f["method"] = "forced"
            try:
                f["exit_code"] = self.proc.wait(timeout=SHUTDOWN_GRACE_S)
            except subprocess.TimeoutExpired:
                pass

    def _last_resort(self, f, why):
        """I1: stop() raised before the exit was proven. Close the job and kill the OWNED handle (safe without a token), then decide ONLY from the handle: a process that is still alive keeps the
        reservation UNCERTAIN (unconfirmed holding), one that is gone is a confirmed (forced) exit. Never raises."""
        f["last_resort"] = why
        try:
            self._close_job(f)
            if self.proc.poll() is None:
                self.proc.kill()
                f["method"] = "forced"
                try:
                    self.proc.wait(timeout=SHUTDOWN_GRACE_S)
                except subprocess.TimeoutExpired:
                    pass
        except Exception as e:
            f["last_resort_error"] = f"{type(e).__name__}: {str(e)[:120]}"
        f["exit_confirmed"] = self.exit_confirmed = self.proc.poll() is not None

    # ------------------------------------------------------------ finish: flush readback, protected compare, receipt, reservation
    def finish(self):
        c, h = self.cfg, self.h
        rec = {"schema": SCHEMA, "requirements_sha256": c.expect_sha, "run_root": str(c.run), "session": json.loads((c.run / "session.json").read_bytes()) if (c.run / "session.json").exists() else None,
               "owner": self.ident, "start": self.start_facts, "stop": self.stop_facts, "rows": len(self.rows), "interval_s": c.interval_s, "failures": list(self.failures), "latency_ms_by_request": self.lat}
        try:
            out = Path(self.out_path) if self.out_path else None
            if out is None or out.resolve().parent != c.out.resolve():
                raise Refusal("recording path missing or outside the owned out directory")
            if not self.exit_confirmed or self.stop_facts.get("method") not in ("graceful", "already-exited"):
                raise Refusal(f"owned process stop is not a confirmed graceful exit: {self.stop_facts.get('method')}")
            a = out.stat().st_size
            digest = sha(out)
            b = out.stat().st_size
            probe = h.probe(out)
            vs = [s for s in probe["streams"] if s["codec_type"] == "video"]
            rec["recording"] = {"path": str(out), "sha256": digest, "bytes_after_exit": a, "bytes_after_hash": b, "stable": a == b and a > 0, "decode_ok": h.decode_ok(out),
                                "video_streams": len(vs), "width": vs[0]["width"] if vs else None, "height": vs[0]["height"] if vs else None,
                                "decoded_frames": int(vs[0].get("nb_read_frames", 0)) if vs else 0, "duration_s": float(probe["format"]["duration"])}
        except Exception as e:
            self.failures.append(f"finish-recording: {type(e).__name__}: {str(e)[:300]}")
            rec["recording"] = None
        try:
            gov = h.governor(c.run)
            dump(c.evidence / "governor-after.json", dict(gov, wall=h.now()))
            after = self.protected()
            dump(c.evidence / "protected-after.json", after)
            before = self.protected_before
            rec["protected"] = {"unchanged": before == after, "added": sorted(set(after) - set(before)), "removed": sorted(set(before) - set(after)),
                                "changed": sorted(k for k in set(before) & set(after) if before[k] != after[k]), "classification_if_changed": "UNATTRIBUTED: writer identity is not established by this wrapper"}
        except Exception as e:
            self.failures.append(f"finish-protected: {type(e).__name__}: {str(e)[:300]}")
        rec["allowance_trigger"] = self.allowance_trigger
        rec["measurement_unavailable"] = self.measurement_unavailable
        try:
            rec["wrapper"] = {"cpu_self_s_start": self.start_facts.get("cpu_self_s_start"), "cpu_self_s_end": h.self_cpu_s(), "ws_start": self.start_facts.get("wrapper_ws_start"), "ws_end": h.proc_ws(os.getpid())}
        except Exception as e:
            rec["wrapper"] = {"unavailable": f"{type(e).__name__}: {str(e)[:120]}"}
        clean = (not self.failures and self.exit_confirmed and rec.get("recording") and rec["recording"]["stable"] and rec["recording"]["decode_ok"] and rec.get("protected", {}).get("unchanged")
                 and self.stop_facts.get("record_inactive_observed") and self.stop_facts.get("listener_after") == [] and self.stop_facts.get("reason") == "job_finished")
        self.status = "CLOSED_CLEAN" if clean else ("UNCONFIRMED_EXIT" if not self.exit_confirmed else "FORCED_STOP" if self.stop_facts.get("method") == "forced" else "FAILED")
        rec["status"] = self.status
        rec["ended_at"] = h.now()
        dump(c.run / "receipt.json", rec)
        return rec

    def release(self):
        if self.res is None:
            return None
        live = self.proc is not None and self.proc.poll() is None  # I1: a reservation is never released ok/error while the owned process is alive
        if live:
            self.exit_confirmed = False
        outcome = "ok" if self.status == "CLOSED_CLEAN" and not live else ("error" if self.exit_confirmed and not live else "unknown")
        try:
            return DA.release(self.cfg.store, self.res["rid"], outcome)
        finally:
            self.res = None

    # ------------------------------------------------------------ the control-file loop (the seam root drives)
    def _read(self, name):
        p = self.cfg.control / name
        return json.loads(p.read_bytes()) if p.exists() else None

    def run(self):
        c, h, reason, started, gov_during = self.cfg, self.h, None, False, False
        try:
            pre, base = self.preflight()
            if not pre["ok"]:
                raise Refusal("preflight failed: " + json.dumps([x for x in pre["checks"] if not x["ok"]]))
            self.start()
            started = True
            while reason is None:
                job_done = self._read("job-finished.json")  # observed BEFORE the row: that row is the one final row
                t0 = h.perf()
                row = self.row()
                if not gov_during and self._read("job-started.json") and not job_done:  # one governor observation inside the job interval (read-only, verbatim)
                    dump(c.evidence / "governor-during.json", dict(h.governor(c.run), wall=h.now()))
                    gov_during = True
                if self._read("abort.json"):
                    reason = "abort_file"
                elif c.root_pid and not h.alive(c.root_pid, c.root_token):
                    reason = "root_process_gone"
                elif self.proc.poll() is not None:
                    reason = "owned_obs_exited"
                elif row["disk"]["out_bytes_effective"] >= int(c.demands["out"]) or row["disk"]["dynamic_run_bytes"] >= int(c.demands["run"]):  # R1: larger of the disk size and the valid OBS counter
                    reason = "RECORDING_ALLOWANCE_REACHED"
                    self.allowance_trigger = {"row": row["n"], "out_allowance": int(c.demands["out"]), "run_allowance": int(c.demands["run"]), **{k: row["disk"][k] for k in ("out_bytes", "out_bytes_obs", "out_bytes_effective", "out_bytes_source", "dynamic_run_bytes")}}
                elif row["disk"]["out_bytes_obs"] is None:
                    # R1b: a live row without a valid current GetRecordStatus.outputBytes cannot be bounded: the directory size is observed to go stale while the open recording grows
                    # (run-004: 421888 on disk vs 1715140 -> 3664694 from OBS), so disk-only is not a verified bound. Same positive stop and cleanup as every other stop; no new quota or timer.
                    # It ranks AFTER abort/root death/owned exit and after a real over-allowance refusal, and BEFORE job_finished: an end-of-job final row with an invalid counter is not accepted either.
                    why = row["unavailable"].get("outputBytes", "no valid current outputBytes")
                    reason = "OUT_BYTES_UNAVAILABLE"
                    self.measurement_unavailable = {"row": row["n"], "reason": why, "out_bytes_disk": row["disk"]["out_bytes"], "out_allowance": int(c.demands["out"]), "job_finished_marker_seen": bool(job_done)}
                    self.failures.append(f"measurement unavailable: {why} (row {row['n']}); the out allowance cannot be verified from the directory size alone")
                elif job_done:
                    reason = "job_finished"
                else:
                    h.sleep(max(0.0, c.interval_s - (h.perf() - t0)))
        except BaseException as e:
            self.failures.append(f"run: {type(e).__name__}: {str(e)[:300]}")
            reason = reason or f"error:{type(e).__name__}"
        finally:
            try:
                if started or self.proc is not None:
                    try:
                        self.stop(reason or "unknown")
                    except BaseException as e:  # I1: nothing escapes before the exit is proven
                        self.failures.append(f"stop: {type(e).__name__}: {str(e)[:300]}")
                        self.exit_confirmed = False
                        self._last_resort(self.stop_facts, f"stop-raised:{type(e).__name__}")
                if started or self.proc is not None or c.run.exists():
                    self.job = {"started": self._read("job-started.json"), "finished": self._read("job-finished.json")}
                    if (c.run / "session.json").exists():
                        try:
                            self.finish()
                        except BaseException as e:  # never lose the retained evidence or the reservation settlement to a receipt failure
                            self.failures.append(f"finish: {type(e).__name__}: {str(e)[:300]}")
                            self.status = "FAILED" if self.exit_confirmed else "UNCONFIRMED_EXIT"
                            dump(c.run / "receipt-fallback.json", {"schema": SCHEMA, "status": self.status, "failures": self.failures, "owner": self.ident, "stop": self.stop_facts})
            finally:
                try:
                    self.release()
                finally:
                    if self.mutex:
                        self.mutex.__exit__(None, None, None)
        return {"status": self.status, "reason": reason, "run_root": str(c.run), "failures": self.failures}


# ---------------------------------------------------------------- plan (coefficients measured and recorded in p10-obs-plan.json)
def demands_from_plan(plan, job_timeout_s, interval_s=2):
    """demand = runtime + config/logs + (row_bytes_max/interval_s + recording_bytes_per_s_max) * T,  T = job timeout + one sample interval + shutdown grace. No margin is added."""
    k = plan["coefficients"]
    t = job_timeout_s + interval_s + SHUTDOWN_GRACE_S
    out = int(k["recording_bytes_per_s_max"] * t) + 1
    run = int(k["row_bytes_max"] / interval_s * t) + int(k["config_logs_bytes"]) + 1
    return {"portable": int(k["runtime_bytes"]) + int(k["config_logs_bytes"]), "out": out, "run": run, "T_s": t}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("plan")
    p.add_argument("--plan", default=str(HERE / "p10-obs-plan.json"))
    p.add_argument("--job-timeout-s", type=float, required=True)
    p.add_argument("--interval-s", type=float, default=2)
    for name in ("preflight", "run"):
        q = sp.add_parser(name)
        q.add_argument("--run-root", required=True)
        q.add_argument("--expect-requirements-sha256", required=True)
        q.add_argument("--interval-s", type=float, default=2)
        if name == "run":
            q.add_argument("--store", required=True)
            q.add_argument("--op-key", required=True)
            for d in ("portable", "out", "run"):
                q.add_argument(f"--demand-{d}-bytes", type=int, required=True)
            q.add_argument("--root-pid", type=int)
            q.add_argument("--root-token")
            q.add_argument("--watch-pid", action="append", default=[])
    a = ap.parse_args(argv)
    if a.cmd == "plan":
        print(json.dumps(demands_from_plan(json.loads(Path(a.plan).read_bytes()), a.job_timeout_s, a.interval_s), indent=1))
        return 0
    cfg = Cfg(a.run_root, interval_s=a.interval_s, expect_sha=a.expect_requirements_sha256)
    if a.cmd == "preflight":
        res, _ = Capture(cfg).preflight()
        print(json.dumps(res, indent=1))
        return 0 if res["ok"] else 1
    cfg.store, cfg.op_key = a.store, a.op_key
    cfg.demands = {"portable": a.demand_portable_bytes, "out": a.demand_out_bytes, "run": a.demand_run_bytes}
    cfg.root_pid, cfg.root_token = a.root_pid, a.root_token
    cfg.watch = [(int(x.split(":")[0]), x.split(":")[1]) for x in a.watch_pid]
    out = Capture(cfg).run()
    print(json.dumps(out, indent=1))
    return 0 if out["status"] == "CLOSED_CLEAN" else 1


if __name__ == "__main__":
    sys.exit(main())
