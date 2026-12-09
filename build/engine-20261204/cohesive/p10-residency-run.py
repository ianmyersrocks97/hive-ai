"""P10 matched CPU residency measurement wrapper: ONE loaded base with adapter switching (arm A) versus a fresh process and full base load per request (arm B).

Requirements/criteria are frozen in p10-residency-requirements.json BEFORE this file existed. This wrapper pins that file's sha256 and the frozen adapter_runtime/adapter_learning
bytes, reuses adapter_runtime (Operation, ChildJob, YieldMonitor, cpu_plan, owned_listener, its `serve` worker) WITHOUT changing it, and adds no scheduler, no config, no approval,
no selection write. It measures whole accepted outcomes, not decoder speed, and makes no efficiency / GPU / cache / specialist claim.

CLI (Python 3.11, -B -X utf8, PYTHONDONTWRITEBYTECODE=1, PYTHONPATH=<repo>/src). NOTHING here has been run against a real model; `run` is for root's released CPU window only.
  preflight [--pass N]                                  read-only: hold, pins, run-003 inputs, registry + adapter bytes, canonical holds
  run --pass N --window-id W --expect-requirements-sha256 H --expect-wrapper-sha256 H     the measurement (real torch in the children; after independent review and root release)
  qualify --pass N                                      re-derive the qualification from a saved report (read-only)

Trust limit (disclosed): the qualification writer runs in the same process family as the launcher; it is mechanical derivation, not independent review.
"""
from __future__ import annotations

import argparse, copy, ctypes, hashlib, json, math, os, subprocess, sys, threading, time, uuid
from pathlib import Path

HERE = Path(__file__).resolve()
CMP = HERE.parents[3]
if str(CMP / "src") not in sys.path: sys.path.insert(0, str(CMP / "src"))

from hive import adapter_runtime as AR, disk_admission as DA, executable_skills as ES, model_registry as MR, resource_leases as RL  # noqa: E402
from hive.storage import _start_token  # noqa: E402

REQ_PATH = HERE.with_name("p10-residency-requirements.json")
AL_PATH = Path(AR.__file__).with_name("adapter_learning.py")  # the frozen adapter_learning bytes; hashed again by qualify
MIB = 1 << 20


def _sha(b): return hashlib.sha256(b).hexdigest()
def _fsha(p): return _sha(Path(p).read_bytes())
def _finite(x): return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def load_req():
    raw = REQ_PATH.read_bytes()
    return json.loads(raw), _sha(raw)


R, R_SHA = load_req()
SEQ = R["sequence"]["steps"]
SAMPLING = {k: R["request_policy"]["sampling"][k] for k in ("temperature", "top_p", "top_k", "max_tokens", "seed")}
CALL_TIMEOUT = R["request_policy"]["per_call_timeout_s"]
TIMEOUT_S = R["admission_and_ownership"]["timeout_s"]
PASSES = {1: ("C:/hive-work/p10-residency/run-001", ("A_resident", "B_full_reload")), 2: ("C:/hive-work/p10-residency/run-002", ("B_full_reload", "A_resident"))}
PREDICTED = R["sequence"]["predictions"]["verdicts"]
LIMITS = ["file cache and arm order are confounded and unobserved; one pass cannot identify an order-independent benefit, a reverse pass is also descriptive", "RSS peaks are sums of per-process lifetime peaks at sample points, not a simultaneous or concurrent tree peak; shared pages may count twice",
          "the two arms are different serving SHAPES (resident keeps disabled LoRA wrappers on base requests; base-only processes have none), not a pure switch-only experiment", "no first-token time and no isolated adapter switch/reset time: server wall bundles selection, generation and reset; spawn-to-ready bundles interpreter start, identity hashing, model and adapter load",
          "peak working set >= weights bytes is a plausibility floor only, not attestation of a storage read, an uncached load or allocation ownership", "'full reload' means reloading this same base in a fresh process, not swapping a different specialist checkpoint",
          "no GPU, native cache, general efficiency, latency, throughput, ordinary m2 gating or specialist claim; qualification is same-process derivation, not independent review"]


class Refused(RuntimeError):
    """Preflight refusal: nothing native ran and nothing was written."""
    def __init__(self, problems): super().__init__("; ".join(problems)); self.problems = list(problems)


class RunFailure(RuntimeError):
    """A mechanical failure inside the measurement: the run fails (children killed, lease settled error, evidence kept). Never retried."""


def inputs_frozen(): return copy.deepcopy(R["inputs_run003"])


def _ro(fn, root=None):
    s = ES.ReadOnlyStore(root or RL.canonical_root())
    try: return fn(s)
    finally: s.close()


def check_hold():
    h = R["admission_and_ownership"]["root_hold"]
    l = _ro(lambda s: s.get(DA.REC + h["rid"]))
    ok = bool(l) and l["state"] == "RESERVED" and (l["pid"], l["token"]) == (h["owner_pid"], h["owner_token"]) and _start_token(l["pid"]) == l["token"]
    return ok, {"rid": h["rid"], "state": (l or {}).get("state"), "pid": (l or {}).get("pid"), "token": (l or {}).get("token"), "live_token": _start_token(h["owner_pid"])}


def canonical_checkpoint():
    return _ro(lambda s: {"current": s.get("current_checkpoint"), "previous": s.get("previous_checkpoint")})


def canonical_holds():
    """Read-only view of live leases, unknown/physical holds and uncertain disk holds (never reconciles or writes)."""
    now = time.time()
    def go(s):
        leases = [l for l in (s.get(RL.LIVE.LEASE + rid) for rid in s.get(RL.LIVE.IDX, [])) if l]
        disks = [l for l in (s.get(DA.REC + rid) for rid in s.get(DA.IDX, [])) if l]
        return {"live_cpu": [l["rid"] for l in RL._live_leases(s, RL.LIVE, now) if RL._device(l) == "cpu"], "live_all": [l["rid"] for l in RL._live_leases(s, RL.LIVE, now)],
                "unknown": [l["rid"] for l in leases if l["state"] == "UNKNOWN"], "physical": [l["rid"] for l in leases if RL._physical_hold(l)], "lifecycle_unknown": s.get(RL.LIFECYCLE_UNKNOWN),
                "disk_uncertain": [{"rid": l["rid"], "op_key": l["op_key"]} for l in disks if DA._state(l, now) == "UNCERTAIN"]}
    return _ro(go)


# ----------------------------------------------------------------------------------------------------------------------- read-only preflight
def input_problems(inp, registry_physical=True):
    """Run-003 inputs against the frozen requirements: registry records (content addressed), adapter directory bytes, weights size (stat only; the base is NOT hashed here: each
    serve process re-hashes it at load, and a preflight hash would warm the file cache for the first arm)."""
    bad = []
    try:
        reg = MR.Registry(inp["registry_root"])
        base, adapter = reg.get(inp["base_record_id"], "base"), reg.get(inp["adapter_record_id"], "adapter")
        for k, v in (("base_sha256", inp["base_sha256"]), ("tokenizer_sha256", inp["tokenizer_sha256"]), ("template_sha256", inp["template_sha256"]), ("config_sha256", inp["config_sha256"])):
            if base[k] != v: bad.append(f"base record {k} differs from the frozen requirement")
        if adapter["adapter_sha256"] != inp["adapter_sha256"] or adapter["base_id"] != base["id"] or adapter["runtime_sha256"] != inp["runtime_sha256"]: bad.append("adapter record differs from the frozen requirement")
        if {f["name"]: f["sha256"] for f in adapter["files"]} != inp["adapter_files"]: bad.append("adapter file list/hashes differ from the frozen requirement")
        if registry_physical: MR.verify_adapter_dir(adapter, inp["adapter_dir"])
        w = Path(inp["snapshot"]) / inp["weights_file"]
        if not w.is_file() or w.stat().st_size != inp["weights_bytes"] or base["weights"][0]["bytes"] != inp["weights_bytes"]: bad.append("weights file size differs from the registered base")
    except Exception as e: bad.append(f"inputs unreadable: {type(e).__name__}: {e}")
    return bad


def preflight_problems(pass_no, root=None, inp=None, host=True):
    """-> (problems, facts). Read-only: no write, no process, no model."""
    inp, bad, facts = inp or inputs_frozen(), [], {}
    root = Path(root or PASSES[pass_no][0])
    ok, h = check_hold(); facts["hold"] = h
    if not ok: bad.append("root hold dk-bb2e4055a3ec is not live RESERVED with the recorded pid/token")
    for rel, want in R["frozen_pins"].items():
        if rel.startswith("src/") and _fsha(CMP / rel) != want: bad.append(f"{rel} differs from the frozen pin")
    facts["requirements_sha256"], facts["wrapper_sha256"] = R_SHA, _fsha(HERE)
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=CMP, capture_output=True, text=True, check=True, timeout=30).stdout.strip()
        branch = subprocess.run(["git", "branch", "--show-current"], cwd=CMP, capture_output=True, text=True, check=True, timeout=30).stdout.strip()
        facts["head"], facts["branch"] = head, branch
        if head != R["repo"]["head"] or branch != R["repo"]["branch"]: bad.append("repo HEAD/branch differ from the frozen requirements")
    except (OSError, subprocess.SubprocessError) as e: bad.append(f"git unreadable: {e}")
    bad += input_problems(inp)
    for rel, want in inp["evidence_sha256"].items():
        p = (Path(inp["root"]) / rel) if rel.startswith("out/") else (CMP / "build/engine-20261204" / rel)
        if not p.is_file() or _fsha(p) != want: bad.append(f"run-003 evidence {rel} missing or changed")
    if not Path(AR.SOUP_PYTHON).is_file(): bad.append("training interpreter missing: " + AR.SOUP_PYTHON)
    out = root / "out"
    if out.exists() and any(out.iterdir()): bad.append(f"{out} is not empty: a pass never overwrites evidence")
    try:
        holds = canonical_holds(); facts["holds"] = holds
        if holds["live_cpu"] or holds["unknown"] or holds["physical"] or holds["lifecycle_unknown"]: bad.append("a live CPU lease, unknown lease, physical hold or lifecycle_unknown exists")
        if holds["disk_uncertain"]: facts["disk_uncertain_note"] = "uncertain disk holds exist; the Operation's own demand overlap check decides"
        facts["canonical_checkpoint"] = canonical_checkpoint()
        if facts["canonical_checkpoint"]["current"] is not None: bad.append("canonical checkpoint is not None")
    except Exception as e: bad.append(f"canonical state unreadable: {type(e).__name__}: {e}")
    if host:
        try:
            s = AR.host_sample(); facts["host"] = s
            weights = int(inp["weights_bytes"] * 2 * AR.RAM_FACTOR / MIB); facts["plan"] = AR.cpu_plan(s, weights, 4)
        except AR.Refused as e: bad.append(f"host not admissible now: {e}")
        except Exception as e: bad.append(f"host unreadable: {type(e).__name__}: {e}")
    return bad, facts


# ----------------------------------------------------------------------------------------------------------------------- process memory (observation only)
class _PMC(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong)] + [(n, ctypes.c_size_t) for n in ("PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
                "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage", "PrivateUsage")]


def proc_mem(pid):
    """Windows working set / peak working set / private bytes of one process (GetProcessMemoryInfo). {pid, error} when unreadable: never zero."""
    try:
        k, ps = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("psapi", use_last_error=True)
        k.OpenProcess.restype, k.OpenProcess.argtypes = ctypes.c_void_p, [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        ps.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(_PMC), ctypes.c_ulong]
        h = k.OpenProcess(0x0410, False, pid) or k.OpenProcess(0x1010, False, pid)
        if not h: return {"pid": pid, "error": f"OpenProcess failed ({ctypes.get_last_error()})"}
        try:
            c = _PMC(); c.cb = ctypes.sizeof(c)
            if not ps.GetProcessMemoryInfo(h, ctypes.byref(c), c.cb): return {"pid": pid, "error": f"GetProcessMemoryInfo failed ({ctypes.get_last_error()})"}
            return {"pid": pid, "working_set_mib": round(c.WorkingSetSize / MIB, 1), "peak_working_set_mib": round(c.PeakWorkingSetSize / MIB, 1), "private_mib": round(c.PrivateUsage / MIB, 1)}
        finally: k.CloseHandle(h)
    except Exception as e: return {"pid": pid, "error": f"{type(e).__name__}: {e}"}


def proc_alive(pid, token):
    """True iff the process created with `token` is still RUNNING (exit code STILL_ACTIVE). A finished process whose handle is still held somewhere (e.g. a Popen object) reads as dead,
    which _start_token alone would not tell; a reused pid (another creation token) is not this process. Unreadable -> alive (fail closed)."""
    try:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.restype, k.OpenProcess.argtypes = ctypes.c_void_p, [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        k.GetExitCodeProcess.argtypes, k.CloseHandle.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)], [ctypes.c_void_p]
        h = k.OpenProcess(0x1000, False, pid)
        if not h: return ctypes.get_last_error() == 5  # no such process: gone; access denied: cannot tell
        try:
            code = ctypes.c_ulong()
            if not k.GetExitCodeProcess(h, ctypes.byref(code)): return True
            return code.value == 259 and _start_token(pid) == token
        finally: k.CloseHandle(h)
    except Exception: return True


def rss_tree(root_pid):
    """The process tree under `root_pid` (a venv launcher may own the real interpreter): per-process rows and sums of working set / peak / private. Any unreadable member -> error."""
    rec = {"at": time.time(), "root_pid": root_pid}
    try: parents = AR._process_parents()
    except Exception as e: return dict(rec, error=f"process table unreadable: {type(e).__name__}: {e}")
    pids, grew = [root_pid], True
    while grew:
        grew = False
        for p, pp in parents.items():
            if pp in pids and p not in pids: pids.append(p); grew = True
    rows = [proc_mem(p) for p in pids]
    if any("error" in r for r in rows): return dict(rec, processes=rows, error="a tree member's memory was unreadable")
    return dict(rec, processes=rows, working_set_mib=round(sum(r["working_set_mib"] for r in rows), 1), peak_working_set_mib=round(sum(r["peak_working_set_mib"] for r in rows), 1),
                private_mib=round(sum(r["private_mib"] for r in rows), 1))


# ----------------------------------------------------------------------------------------------------------------------- one Job Object per child (existing ChildJob), composed
class MultiJob:
    """The ChildJob interface Operation / YieldMonitor use (start, kill, confirm_exited, records, closed), built from one existing adapter_runtime.ChildJob PER child so ONE child's
    whole tree can be killed and confirmed gone while the Operation stays open (arm B). kill()/confirm_exited() act on every child; close() therefore still proves them all gone.
    LIFECYCLE IS SERIALIZED by one lock (R1): start() checks `closed`, REGISTERS its new ChildJob in `jobs` and only then starts it (the existing ChildJob still creates the child
    suspended, assigns it to its Job Object, logs its identity, and only then resumes it), all under the lock. kill()/confirm_exited() set `closed` FIRST (every start that has not
    yet passed its check refuses) and then take the same lock for the sweep, so a start already in flight finishes (child assigned, resumed, registered) and is INCLUDED in the sweep.
    After kill() returns no child runs that it did not kill and none can start."""
    def __init__(self, evidence_path):
        self.evidence_path, self.jobs, self.closed, self._by_pid, self._lock = evidence_path, [], False, {}, threading.Lock()

    def start(self, argv, env, log=None, role="child"):
        with self._lock:
            if self.closed: raise OSError("job already closed: no new children")
            job = AR.ChildJob(self.evidence_path)
            self.jobs.append(job)  # registered BEFORE its child exists or can resume: a sweep can never miss it
            p, f = job.start(argv, env, log, role)  # a failed start leaves an empty registered job: harmless (ChildJob already killed and cleaned the child)
            self._by_pid[p.pid] = job
            return p, f

    def stop(self, proc, timeout=60):
        """Kill ONE child's job (its whole tree) and confirm it exited -> bool."""
        with self._lock: job = self._by_pid[proc.pid]
        return job.confirm_exited(timeout)

    def _sweep_set(self):
        self.closed = True  # first, without the lock: starts not yet past their check refuse
        with self._lock: return list(self.jobs)  # waits for an in-flight start, which is then in this list

    def kill(self):
        for j in self._sweep_set(): j.kill()

    def confirm_exited(self, timeout=60):
        return all([j.confirm_exited(timeout) for j in self._sweep_set()])

    def records(self):
        with self._lock: jobs = list(self.jobs)
        return [r for j in jobs for r in j.records()]


# ----------------------------------------------------------------------------------------------------------------------- the measurement
class Run:
    """Everything one pass needs, so the arms are plain functions and the checks can inject fakes (post, python, sample) without touching adapter_runtime."""
    def __init__(self, **kw): self.__dict__.update(kw)

    def check_monitor(self):
        if self.monitor.triggered: AR._raise_for_monitor(self.monitor)


def request_body(run, step):
    msgs = AR.FIXTURE["messages"] if step["messages"] == "FIXTURE" else AR.RETENTION
    binding = run.bind_adapter if step["binding"] == "adapter" else run.bind_base
    return dict(SAMPLING, model=AR.DISPATCH_LABEL, messages=msgs, hive_binding=binding), binding


def mechanical(step, body, status, binding):
    """The same per-request mechanical acceptance in both arms. -> {check: bool}."""
    eng = (body or {}).get("hive_engine") or {}
    want_during = binding["adapter_id"] if binding["adapter_id"] else "base"
    cache = (body or {}).get("hive_cache") or {}
    usage = (body or {}).get("usage")
    content = (((body or {}).get("choices") or [{}])[0].get("message") or {}).get("content")
    return {"http_200": status == 200, "echo_equals_requested_binding": (body or {}).get("hive_binding") == binding, "state_before_base": eng.get("adapter_state_before") == "base",
            "state_during_expected": eng.get("adapter_state_during") == want_during, "state_after_base": eng.get("adapter_state_after") == "base",
            "cache_fresh": cache.get("reuse") is False and cache.get("prefill") == "fresh" and cache.get("cached_tokens") is None,
            "usage_present": isinstance(usage, dict) and all(isinstance(usage.get(k), int) for k in ("prompt_tokens", "completion_tokens")), "content_is_string": isinstance(content, str)}


def reply_content(resp):
    try: return ((resp or {}).get("choices") or [{}])[0].get("message", {}).get("content")
    except (AttributeError, IndexError, TypeError): return None


def expected_requests(inp, reg=None):
    """The five request bodies derived ONLY from the frozen sequence, sampling, registry records and runtime pin (never from a report): [(step, body, binding)]."""
    reg = reg or MR.Registry(inp["registry_root"])
    base, adapter = reg.get(inp["base_record_id"], "base"), reg.get(inp["adapter_record_id"], "adapter")
    out = []
    for st in SEQ:
        binding = AR.make_binding(base, adapter if st["binding"] == "adapter" else None, inp["runtime_sha256"])
        msgs = AR.FIXTURE["messages"] if st["messages"] == "FIXTURE" else AR.RETENTION
        out.append((st, dict(SAMPLING, model=AR.DISPATCH_LABEL, messages=msgs, hive_binding=binding), binding))
    return out


def verdicts_for(contents, target):
    """ONE grading function for both arms: -> five verdicts from the five reply contents (own T0)."""
    t0 = contents[0]
    return ["REFERENCE", "PASS" if contents[1] == target else "FAIL", "PASS" if contents[2] == t0 else "FAIL", "PASS" if contents[3] == target else "FAIL", "PASS" if contents[4] == t0 else "FAIL"]


def identity_problems(ident, inp, adapters, engine_sha):
    bad = [k for k in ("base_sha256", "tokenizer_sha256", "template_sha256", "config_sha256", "runtime_sha256") if ident.get(k) != inp[k]]
    if ident.get("base_id") != inp["base_record_id"]: bad.append("base_id")
    if ident.get("loaded_template_matches") is not True: bad.append("loaded_template_matches")
    if ident.get("adapters") != {a["id"]: a["adapter_sha256"] for a in adapters}: bad.append("adapters")
    if ident.get("dispatch_label") != AR.DISPATCH_LABEL: bad.append("dispatch_label")
    if (ident.get("runtime") or {}).get("engine_sha256") != engine_sha or (ident.get("runtime") or {}).get("device") != "cpu": bad.append("runtime")
    return bad


def serve_process(run, arm, name, adapters, steps):
    """Spawn ONE serve worker (own Job Object), wait for ready, run `steps` against it, record everything, then kill its tree and confirm it gone BEFORE returning. The process record is
    in `arm` from the start, so a refusal or failure keeps its row."""
    out, inp = run.out, run.inp
    prec = {"name": name, "adapters": [a["id"] for a in adapters], "steps": [], "errors": []}
    arm["processes"].append(prec)
    t_prep = time.perf_counter()
    live = [p["pid"] for p in run.procs if p.get("token") and proc_alive(p["pid"], p["token"])]
    prec["live_children_before_spawn"] = live
    if live: raise RunFailure(f"earlier child still alive before spawning {name}: {live}")
    unconfirmed = [p["name"] for p in run.procs if not (p.get("exit_confirmed") is True and p.get("gone") is True and not p.get("errors"))]  # R2: positive teardown, not just a dead root pid
    prec["unconfirmed_before_spawn"] = unconfirmed
    if unconfirmed: raise RunFailure(f"{name}: an earlier process's teardown was not positively confirmed: {unconfirmed}")
    spec = {"snapshot": inp["snapshot"], "model_id": inp["model_id"], "revision": inp["revision"], "threads": run.plan["threads"], "template_kwargs": dict(AR.TEMPLATE_KWARGS), "label": "qwen3-0.6b",
            "dispatch_label": AR.DISPATCH_LABEL, "allow_faults": False, "ready": str(out / (name + ".ready.json")), "port": 0, "expect": {"id": inp["base_record_id"]},
            "adapters": [{"id": a["id"], "dir": inp["adapter_dir"], "adapter_sha256": a["adapter_sha256"]} for a in adapters]}
    spec_path = out / (name + ".serve_spec.json"); spec_path.write_text(json.dumps(spec, indent=1), encoding="utf-8")
    prec["host_before_spawn"] = AR._guard(AR.quick_sample)
    t_spawn = time.perf_counter(); prec["prepare_s"] = round(t_spawn - t_prep, 4); prec["spawn_epoch"] = time.time()
    prec["spec_sha256"] = _sha(spec_path.read_bytes())
    try: proc, f = run.op.job.start(AR.worker_argv(run.python, ["serve", "--spec", str(spec_path)]), run.env, out / (name + ".serve.log"), "serve:" + name)
    except OSError: run.check_monitor(); raise  # a start refused because the watchdog/yield already killed the job reports THAT
    crec = next(r for r in run.op.job.records() if r["pid"] == proc.pid)
    prec["pid"], prec["token"], prec["role"], prec["argv_sha256"] = proc.pid, crec["start_token"], crec["role"], crec["argv_sha256"]
    run.procs.append(prec)
    active = None
    try:
        ready_path = Path(spec["ready"]); info = None
        while info is None:
            if proc.poll() is not None or time.monotonic() > run.hard or run.monitor.triggered: run.check_monitor(); raise RunFailure(f"{name}: server did not become ready (see out/{name}.serve.log)")
            if ready_path.exists():
                try: info = json.loads(ready_path.read_text(encoding="utf-8"))
                except ValueError: info = None  # the worker is still writing it
            if info is None: time.sleep(0.1)
        t_ready = time.perf_counter(); prec["ready_epoch"], prec["spawn_to_ready_s"] = time.time(), round(t_ready - t_spawn, 4)
        prec["ready"] = {"port": info["port"], "pid": info["pid"], "peak_rss_mib": info["peak_rss_mib"], "identity": info["identity"]}
        bad = identity_problems(info["identity"], inp, adapters, run.engine_sha)
        if bad: raise RunFailure(f"{name}: served identity differs from the frozen pins: {bad}")
        prec["rss_at_ready"] = rss_tree(proc.pid)
        url = f"http://127.0.0.1:{info['port']}"
        for st in steps:
            body, binding = request_body(run, st)
            srec = {"n": st["n"], "name": st["name"], "binding_kind": st["binding"], "request": body, "request_sha256": MR.digest(body), "started_epoch": time.time()}  # the RAW request is retained (R3)
            prec["steps"].append(srec)  # recorded before anything can fail: a failure keeps its row
            t = time.perf_counter(); proof = AR.owned_listener(info["port"], proc.pid, prec["token"], info["pid"]); srec["listener"] = proof; srec["proof_wall_s"] = round(time.perf_counter() - t, 4)
            if not proof["ok"]: raise RunFailure(f"{name} step {st['n']}: listener ownership not proven: {proof.get('reason')}")
            srec["rss_before"] = rss_tree(proc.pid)
            t = time.perf_counter()
            try: status, resp = run.post(url + "/v1/chat/completions", body, CALL_TIMEOUT)
            except Exception as e: srec["request_wall_s"] = round(time.perf_counter() - t, 4); srec["error"] = f"{type(e).__name__}: {e}"; run.check_monitor(); raise RunFailure(f"{name} step {st['n']}: request failed: {srec['error']}")  # a request killed by the watchdog/yield reports THAT
            srec["request_wall_s"] = round(time.perf_counter() - t, 4)
            srec["rss_after"] = rss_tree(proc.pid)
            content = (((resp or {}).get("choices") or [{}])[0].get("message") or {}).get("content")
            srec.update(http_status=status, response=resp, content=content, content_sha256=_sha(content.encode("utf-8")) if isinstance(content, str) else None, usage=(resp or {}).get("usage"),
                        hive_engine=(resp or {}).get("hive_engine"), hive_cache=(resp or {}).get("hive_cache"), response_id=(resp or {}).get("id"), error_body=(resp or {}).get("error"))
            srec["mechanical"] = mechanical(st, resp, status, binding); srec["mechanical_ok"] = all(srec["mechanical"].values())
            run.check_monitor()
            if not srec["mechanical_ok"]: raise RunFailure(f"{name} step {st['n']}: mechanical acceptance failed: {[k for k, v in srec['mechanical'].items() if not v]}")
        prec["identity_after"] = run.get(url + "/hive/identity", 60)
        if prec["identity_after"].get("poisoned") is not None or prec["identity_after"].get("state") != "base": raise RunFailure(f"{name}: engine not provably base after its requests")
    except BaseException as e:
        active = e; raise
    finally:
        t, confirmed = time.perf_counter(), False
        try: confirmed = bool(run.op.job.stop(proc))
        except Exception as e: prec["errors"].append(f"stop: {type(e).__name__}: {e}")
        f.close()
        prec["teardown_s"], prec["exit_epoch"], prec["exit_confirmed"] = round(time.perf_counter() - t, 4), time.time(), confirmed
        prec["gone"] = not proc_alive(prec["pid"], prec["token"])
        if not confirmed or not prec["gone"]: prec["errors"].append("child exit not confirmed")
        # R2: an unconfirmed teardown FAILS the run after cleanup (the root pid being dead proves nothing about its tree). An exception already in flight is preserved (never replaced);
        # the teardown problem is then kept on the process row and copied into report.failure.teardown_errors.
        if prec["errors"] and active is None: raise RunFailure(f"{name}: teardown not positively confirmed: {prec['errors']}")
    return prec


def arm_summary(arm):
    p = arm["processes"]
    arm["sums"] = {"load_s": round(sum(x.get("spawn_to_ready_s", 0) for x in p), 4), "request_s": round(sum(s.get("request_wall_s", 0) for x in p for s in x["steps"]), 4),
                   "teardown_s": round(sum(x.get("teardown_s", 0) for x in p), 4), "prepare_s": round(sum(x.get("prepare_s", 0) for x in p), 4),
                   "listener_proof_s": round(sum(s.get("proof_wall_s", 0) for x in p for s in x["steps"]), 4)}
    arm["sums"]["other_s"] = round(arm["arm_wall_s"] - sum(arm["sums"][k] for k in ("load_s", "request_s", "teardown_s", "prepare_s", "listener_proof_s")), 4)
    rows = [x["rss_at_ready"] for x in p if "rss_at_ready" in x] + [s[k] for x in p for s in x["steps"] for k in ("rss_before", "rss_after") if k in s]
    peaks = [r["peak_working_set_mib"] for r in rows if "peak_working_set_mib" in r]
    arm["peak_tree_working_set_mib"] = max(peaks) if peaks else None
    arm["peak_basis"] = "largest observed SUM of per-process lifetime peak working sets over the ready and request samples; not a simultaneous tree peak, shared pages may be counted twice"
    arm["server_peak_rss_mib_at_ready"] = [x["ready"]["peak_rss_mib"] for x in p if "ready" in x]


def run_arm(run, name):
    arm = {"name": name, "start_epoch": time.time(), "processes": [], "failed": None}
    run.report["arms"][name] = arm
    t0 = time.perf_counter()
    try:
        if name == "A_resident": steps_by = [("A-resident", [run.adapter], SEQ)]
        else: steps_by = [(f"B-{st['n']}-{st['name']}", [run.adapter] if st["binding"] == "adapter" else [], [st]) for st in SEQ]
        for pname, adapters, steps in steps_by:
            serve_process(run, arm, pname, adapters, steps)
    except BaseException as e:
        arm["failed"] = {"type": type(e).__name__, "message": str(e)[:1500]}; raise
    finally:
        arm["arm_wall_s"], arm["end_epoch"] = round(time.perf_counter() - t0, 4), time.time()
        arm["steps"] = [s for x in arm["processes"] for s in x["steps"]]
        arm_summary(arm)
    return arm


def build_comparison(report):
    a, b = report["arms"].get("A_resident"), report["arms"].get("B_full_reload")
    c = {"claim": "none: descriptive numbers for this host, this pass, this order and this sequence; not an efficiency, latency, GPU or cache claim", "order": report["order"],
         "file_cache_confound": R["arms"]["order"]["reading"], "native_cache": "unknown; fresh prefill every request", "predictions": {"expected": PREDICTED}, "limits": LIMITS}
    if not (a and b and a.get("failed") is None and b.get("failed") is None and len(a["steps"]) == 5 and len(b["steps"]) == 5): return dict(c, status="incomplete: an arm failed or is missing")
    target, va, vb = AR.FIXTURE["target"], verdicts_for([s["content"] for s in a["steps"]], AR.FIXTURE["target"]), verdicts_for([s["content"] for s in b["steps"]], AR.FIXTURE["target"])
    c.update(status="complete", verdicts={"A_resident": va, "B_full_reload": vb}, contents_equal=[x["content_sha256"] == y["content_sha256"] for x, y in zip(a["steps"], b["steps"])],
             outcome_equivalent=va == vb and all(x["content_sha256"] == y["content_sha256"] for x, y in zip(a["steps"], b["steps"])) and all(s["mechanical_ok"] for s in a["steps"] + b["steps"]),
             arm_wall_s={"A_resident": a["arm_wall_s"], "B_full_reload": b["arm_wall_s"]}, difference_s_B_minus_A=round(b["arm_wall_s"] - a["arm_wall_s"], 4),
             ratio_B_over_A=round(b["arm_wall_s"] / a["arm_wall_s"], 4) if a["arm_wall_s"] else None, sums={"A_resident": a["sums"], "B_full_reload": b["sums"]},
             peak_tree_working_set_mib={"A_resident": a["peak_tree_working_set_mib"], "B_full_reload": b["peak_tree_working_set_mib"]},
             first_load_s={"A_resident": a["processes"][0]["spawn_to_ready_s"], "B_full_reload_loads": [p["spawn_to_ready_s"] for p in b["processes"]]})
    c["predictions"].update(held=va == PREDICTED and vb == PREDICTED)
    return c


def run_pass(pass_no, root=None, store_root=None, python=AR.SOUP_PYTHON, sample=None, monitor_sampler=None, window_id=None, inputs=None, hold_check=None, post=None, monitor_interval=5.0,
             op_key=None, timeout_s=TIMEOUT_S):
    """ONE pass under ONE adapter_runtime.Operation (canonical unless store_root is a fixture store). Returns the report (also written atomically to root/out/report.json inside close,
    before the disk is released). Raises Refused before anything is written, RunFailure/other after (evidence kept, lease error)."""
    inp, order = inputs or inputs_frozen(), PASSES[pass_no][1]
    root = Path(root or PASSES[pass_no][0]).resolve(); out = root / "out"
    if out.exists() and any(out.iterdir()): raise Refused([f"{out} is not empty"])
    reg = MR.Registry(inp["registry_root"]); base, adapter = reg.get(inp["base_record_id"], "base"), reg.get(inp["adapter_record_id"], "adapter")
    sample = sample or AR.host_sample()
    ram_need = int(inp["weights_bytes"] * 2 * AR.RAM_FACTOR / MIB)
    plan = AR.cpu_plan(sample, ram_need, 4)
    demand = {"device": "cpu", "ram_mib": ram_need, "cpu_threads": plan["threads"]}
    op_key = op_key or f"p10-residency-pass{pass_no}-{root.name}-{uuid.uuid4().hex[:10]}"
    engine_sha = MR.sha256_file(AR.__file__)
    report = {"schema": "hive-p10-residency-report-v1", "scope": "residency_measurement", "claim": "none", "useful_specialist_claim": False, "pass": pass_no, "order": list(order), "window_id": window_id,
              "pins": {"requirements_sha256": R_SHA, "wrapper_sha256": _fsha(HERE), "adapter_runtime_sha256": engine_sha, "adapter_learning_sha256": _fsha(AL_PATH)},
              "engine": {"sha256": engine_sha}, "inputs": {k: inp[k] for k in ("base_record_id", "adapter_record_id", "base_sha256", "adapter_sha256", "runtime_sha256", "weights_bytes", "snapshot", "adapter_dir")},
              "sample": sample, "plan": plan, "physical_demand": demand, "sampling": SAMPLING, "children_evidence": str(out / "children.jsonl"), "arms": {}, "failure": None, "sequence": [s["name"] for s in SEQ],
              "python": str(python), "interpreter_note": "children: the training interpreter with CUDA_VISIBLE_DEVICES=-1; the parent is this interpreter"}
    demands = [{"path": str(out), "bytes": 64 * MIB, "kind": "output"}, {"path": str(root / "tmp"), "bytes": 192 * MIB, "kind": "temp"}]
    state = {"monitor": None}
    op = AR.Operation(op_key, demands, timeout_s, store_root, hold_model="peft:" + base["id"], physical_demand=demand, evidence_path=out / "children.jsonl")
    with op:
        report["admission"] = {"disk_rid": op.disk["rid"], "lease_rid": op.lease["rid"], "op_key": op_key, "owner_pid": os.getpid(), "owner_token": _start_token(os.getpid()), "hold_model": op.hold_model,
                               "lease_occupancy": op.lease.get("occupancy")}
        op.job.kill(); op.job = MultiJob(out / "children.jsonl")  # the Operation's own (still empty) ChildJob is closed; one ChildJob per child from here on

        def finalize(closing):
            report["closing"] = {k: closing[k] for k in ("exited", "active_s", "outcome", "joined_children", "joined_error")}
            report["finalized_before_release"] = True
            report["yield_control"] = AR._guard(state["monitor"].stop) if state["monitor"] else {"monitor": "not_started"}
            report["children"], report["children_exited"] = op.job.records(), closing["exited"]
            after = {"gpu_observed": AR._guard(AR.gpu_observation), "taken_after": "all children exited" if closing["exited"] else "children NOT confirmed exited"}
            q = AR._guard(AR.quick_sample) if closing["exited"] else {}
            after.update({"sample_error": q["error"]} if "error" in q else q); report["sample_after"] = after
            if report["failure"]: report["failure"]["logs"] = {p.name: AR._tail(p) for p in sorted(out.glob("*.serve.log"))}
            report["comparison"] = build_comparison(report)
            AR._atomic_write_json(out / "report.json", report)

        outcome = "error"
        try:
            out.mkdir(parents=True, exist_ok=True); (root / "tmp").mkdir(parents=True, exist_ok=True)
            hard = time.monotonic() + max(1.0, min(op.t0 + timeout_s - time.monotonic(), op.lease["expires_at"] - time.time()))
            report["limits"] = {"timeout_s": timeout_s, "watchdog_in_s": round(hard - time.monotonic(), 1), "per_call_timeout_s": CALL_TIMEOUT}
            env = AR.child_env(root, plan["threads"])
            state["monitor"] = monitor = AR.YieldMonitor(out / "yield.flag", plan["ram_reserve_mib"], monitor_interval, sampler=monitor_sampler, on_yield=lambda r: op.job.kill(), deadline=hard)
            monitor.start()
            hold_ok, report["hold_before"] = (hold_check or check_hold)()
            if not hold_ok: raise RunFailure("root hold dk-bb2e4055a3ec is not live RESERVED with the recorded pid/token")
            report["gpu_before"] = AR._guard(AR.gpu_observation); report["canonical_checkpoint_before"] = AR._guard(canonical_checkpoint) if hold_check is None else None
            if monitor.triggered: AR._raise_for_monitor(monitor)
            rt = inp["runtime_sha256"]
            run = Run(op=op, out=out, root=root, inp=inp, plan=plan, env=env, python=python, hard=hard, monitor=monitor, procs=[], report=report, engine_sha=engine_sha, adapter=adapter, base=base,
                      bind_base=AR.make_binding(base, None, rt), bind_adapter=AR.make_binding(base, adapter, rt), post=post or AR._post, get=lambda u, t=60: AR._get(u, t))
            for name in order: run_arm(run, name)
            outcome = "ok"
        except BaseException as e:
            report["failure"] = {"type": type(e).__name__, "message": str(e)[:2000], "wake": getattr(e, "wake", None),
                                 "teardown_errors": {x["name"]: x["errors"] for a in report["arms"].values() for x in a["processes"] if x.get("errors")}}; raise
        finally:
            if state["monitor"]: state["monitor"].halt()
            op.close(outcome, finalize)
    return report


# ----------------------------------------------------------------------------------------------------------------------- derived qualification (after close)
def qualify(report, store_root=None, inputs=None, wrapper_sha=None, expected_requirements=None):
    """Stage verdicts DERIVED from the report's primary fields and independent re-reads (canonical lease/disk through a closed ReadOnlyStore, the live process table, the registry
    and adapter directory). A stage that cannot be derived is False with its reason. Same-process mechanical derivation: NOT an independent review. Speed is never graded."""
    inp, r, why, stages = inputs or inputs_frozen(), report if isinstance(report, dict) else {}, {}, {}
    def stage(name, fn):
        try: ok = bool(fn())
        except Exception as e: stages[name], why[name] = False, f"{type(e).__name__}: {e}"; return
        stages[name] = ok
        if not ok: why[name] = "derived check failed"
    procs = lambda: [p for arm in ("A_resident", "B_full_reload") for p in r["arms"][arm]["processes"]]
    steps = lambda arm: r["arms"][arm]["steps"]
    target = AR.FIXTURE["target"]

    def pinned():
        return (r["pins"]["requirements_sha256"] == R_SHA == _fsha(REQ_PATH) == (expected_requirements or R_SHA) and r["pins"]["wrapper_sha256"] == (wrapper_sha or _fsha(HERE)) and r["schema"] == "hive-p10-residency-report-v1"
                and r["useful_specialist_claim"] is False)

    def engine():
        return (r["pins"]["adapter_runtime_sha256"] == r["engine"]["sha256"] == MR.sha256_file(AR.__file__) == R["frozen_pins"]["src/hive/adapter_runtime.py"]
                and r["pins"]["adapter_learning_sha256"] == _fsha(AL_PATH) == R["frozen_pins"]["src/hive/adapter_learning.py"]  # BOTH frozen files, hashed again NOW
                and all(p["ready"]["identity"]["runtime_sha256"] == inp["runtime_sha256"] for p in procs()))

    def inputs_ok():
        return not input_problems(inp) and all(r["inputs"][k] == inp[k] for k in r["inputs"])

    def closed():
        c = r["closing"]
        return (r["finalized_before_release"] is True and c["exited"] is True and c["outcome"] == "ok" and c["joined_error"] is None and r["children_exited"] is True and r["failure"] is None and _finite(c["active_s"]) and c["active_s"] > 0)

    def canonical():
        adm, root = r["admission"], store_root if store_root is not None else RL.canonical_root()
        s = ES.ReadOnlyStore(root)
        try:
            k = RL.FX if adm["lease_rid"].startswith("rf-") else RL.LIVE
            lease, disk = s.get(k.LEASE + adm["lease_rid"]), s.get(DA.REC + adm["disk_rid"])
        finally: s.close()
        stages["__disk"] = disk["state"] == "RELEASED" and disk["outcome"] == "ok" and disk["rid"] == adm["disk_rid"] and (disk["pid"], disk["token"]) == (adm["owner_pid"], adm["owner_token"])
        return (lease["state"] == "SETTLED" and lease["outcome"] == "ok" and lease["rid"] == adm["lease_rid"] and lease.get("occupancy") == "until_completion" and lease.get("occupancy_model") == adm["hold_model"] == "peft:" + inp["base_record_id"]
                and (lease["pid"], lease["token"]) == (adm["owner_pid"], adm["owner_token"]) and lease["settled_usage"]["active_s"] == r["closing"]["active_s"] > 0)

    def children_ok():
        ch = r["children"]
        evidence = [json.loads(l) for l in (Path(r["children_evidence"]).read_text(encoding="utf-8").splitlines()) if l.strip()]
        logged = {(e["pid"], e["start_token"]) for e in evidence if e.get("event") == "assigned"}
        toks = [c["start_token"] for c in ch]
        return (len(ch) == 6 and len(set(toks)) == 6 and len({c["pid"] for c in ch}) == 6 and all(c["job_assigned_before_resume"] is True and c["resumed"] is True and c["env_CUDA_VISIBLE_DEVICES"] == "-1" and c["exit_code"] is not None
                and (c["pid"], c["start_token"]) in logged and not proc_alive(c["pid"], c["start_token"]) for c in ch))

    def children_bound():
        """R3: the six assigned-child records, the evidence file and the six process rows are the same six processes (pid, start token, role, argv digest, serve spec, ready pid)."""
        ch, ps, edir = r["children"], procs(), Path(r["children_evidence"]).parent
        evidence = [json.loads(l) for l in (Path(r["children_evidence"]).read_text(encoding="utf-8").splitlines()) if l.strip()]
        logged = {(e["pid"], e["start_token"], e["role"]) for e in evidence if e.get("event") == "assigned"}
        ok = len(ch) == len(ps) == 6 and len({(c["pid"], c["start_token"]) for c in ch}) == 6
        for p in ps:
            c = [c for c in ch if c["pid"] == p["pid"] and c["start_token"] == p["token"]]
            ok = ok and len(c) == 1 and c[0]["role"] == p["role"] == "serve:" + p["name"] and c[0]["argv_sha256"] == p["argv_sha256"] and (p["pid"], p["token"], p["role"]) in logged
            spec = json.loads((edir / (p["name"] + ".serve_spec.json")).read_text(encoding="utf-8"))
            ok = ok and _fsha(edir / (p["name"] + ".serve_spec.json")) == p["spec_sha256"] and [a["id"] for a in spec["adapters"]] == p["adapters"] and spec["allow_faults"] is False and spec["port"] == 0
            ok = ok and spec["expect"]["id"] == inp["base_record_id"] and spec["threads"] == r["plan"]["threads"] and json.loads((edir / (p["name"] + ".ready.json")).read_text(encoding="utf-8"))["pid"] == p["ready"]["pid"]
        return ok

    def no_overlap():
        ps = sorted(procs(), key=lambda p: p["spawn_epoch"])
        return len(ps) == 6 and all(not p["live_children_before_spawn"] and p["exit_confirmed"] and p["gone"] for p in ps) and all(ps[i]["spawn_epoch"] > ps[i - 1]["exit_epoch"] for i in range(1, len(ps)))

    names = [s["name"] for s in SEQ]
    def arm_a():
        a = r["arms"]["A_resident"]
        return a["failed"] is None and len(a["processes"]) == 1 and [s["name"] for s in a["steps"]] == names and a["processes"][0]["adapters"] == [inp["adapter_record_id"]] and a["processes"][0]["spawn_to_ready_s"] > 0

    def arm_b():
        b = r["arms"]["B_full_reload"]; ps = b["processes"]
        floor = inp["weights_bytes"] / MIB  # a process that really loaded the weights holds at least their bytes (physical lower bound, not a tuned threshold)
        return (b["failed"] is None and len(ps) == 5 and [s["name"] for s in b["steps"]] == names and all(len(p["steps"]) == 1 for p in ps) and len({p["pid"] for p in ps}) == 5 and len({p["token"] for p in ps}) == 5
                and [bool(p["adapters"]) for p in ps] == [False, False, False, True, False] and all(p["spawn_to_ready_s"] > 0 and p["ready"]["peak_rss_mib"] >= floor for p in ps)
                and r["arms"]["A_resident"]["processes"][0]["ready"]["peak_rss_mib"] >= floor)

    def served_identity():
        def after(p):  # the PHYSICAL state each server reported after its requests (R3: post-request base state)
            a = p["identity_after"]
            lay = a["layers"]
            return (a["state"] == "base" and a["poisoned"] is None and a["requests"] == len(p["steps"]) and lay["enabled"] == 0 and (lay["lora_layers"] > 0 if p["adapters"] else lay["lora_layers"] == 0))
        return all(not identity_problems(p["ready"]["identity"], inp, [{"id": i, "adapter_sha256": inp["adapter_sha256"]} for i in p["adapters"]], r["engine"]["sha256"]) and after(p) for p in procs())

    exp = lambda: expected_requests(inp)

    def requests_frozen():
        """R3: every retained RAW request equals the body derived from the frozen sequence, sampling, registry records and runtime pin; request digests, order, names and cross-arm equality hold;
        every stored summary (content, hash, usage, engine, cache, verdict-relevant fields) equals what is re-derived from the retained RAW response."""
        e = exp()
        if r["sampling"] != SAMPLING or len(e) != 5: return False
        for arm in ("A_resident", "B_full_reload"):
            ss = steps(arm)
            if len(ss) != 5: return False
            for s, (st, body, binding) in zip(ss, e):
                resp, content = s["response"], reply_content(s["response"])
                if not (s["n"] == st["n"] and s["name"] == st["name"] and s["binding_kind"] == st["binding"] and s["request"] == body and s["request_sha256"] == MR.digest(body)): return False
                if not (isinstance(content, str) and s["content"] == content and s["content_sha256"] == _sha(content.encode("utf-8")) and s["usage"] == resp.get("usage")
                        and s["hive_engine"] == resp.get("hive_engine") and s["hive_cache"] == resp.get("hive_cache")): return False
        return all(a["request"] == b["request"] and a["request_sha256"] == b["request_sha256"] for a, b in zip(steps("A_resident"), steps("B_full_reload")))

    def mech():
        """Mechanical acceptance RE-DERIVED from the raw responses (echo, physical states, cache, usage, content); the stored flags must also equal the re-derivation."""
        e = exp()
        return all(len(steps(arm)) == 5 and all(s["http_status"] == 200 and all((m := mechanical(st, s["response"], s["http_status"], binding)).values()) and s["mechanical"] == m and s["mechanical_ok"] is True
                                                 for s, (st, _, binding) in zip(steps(arm), e)) for arm in ("A_resident", "B_full_reload"))

    def listeners():
        return all(s["listener"]["ok"] is True and s["listener"]["owner_pid"] == p["pid"] and s["listener"]["owner_token"] == p["token"] and s["listener"]["port"] == p["ready"]["port"] and s["listener"]["ready_pid"] == p["ready"]["pid"]
                   and s["listener"]["ready_pid"] in [x["pid"] for x in s["listener"]["listeners"]] and all(x["owned"] is True for x in s["listener"]["listeners"]) for p in procs() for s in p["steps"])

    def monitor():
        y = r["yield_control"]
        return y["monitor"] == "active" and y["samples"] >= 1 and y["failures"] == 0 and y["triggered"] is None and y["watchdog_armed"] is True

    def measured():
        ok = all(_finite(r["arms"][a]["arm_wall_s"]) and r["arms"][a]["arm_wall_s"] > 0 for a in ("A_resident", "B_full_reload"))
        ok = ok and all(_finite(p["spawn_to_ready_s"]) and _finite(p["teardown_s"]) and _finite(p["prepare_s"]) for p in procs())
        return ok and all(_finite(s["request_wall_s"]) and "error" not in s["rss_before"] and "error" not in s["rss_after"] and _finite(s["rss_after"]["working_set_mib"]) for p in procs() for s in p["steps"]) and all("error" not in p["rss_at_ready"] for p in procs())

    def equivalence():
        ca, cb = [reply_content(s["response"]) for s in steps("A_resident")], [reply_content(s["response"]) for s in steps("B_full_reload")]  # from the RAW responses, never stored hashes
        va, vb = verdicts_for(ca, target), verdicts_for(cb, target)
        c = r["comparison"]
        return (len(ca) == len(cb) == 5 and all(isinstance(x, str) for x in ca + cb) and c["status"] == "complete" and c["verdicts"] == {"A_resident": va, "B_full_reload": vb} and va == vb and ca == cb
                and [_sha(x.encode("utf-8")) for x in ca] == [_sha(x.encode("utf-8")) for x in cb] and all(c["contents_equal"]) and c["outcome_equivalent"] is True)

    def predictions_reported():
        c = r["comparison"]
        return c["predictions"]["expected"] == PREDICTED and c["predictions"]["held"] == (c["verdicts"]["A_resident"] == PREDICTED and c["verdicts"]["B_full_reload"] == PREDICTED)

    def checkpoint():
        return r["canonical_checkpoint_before"] in (None, {"current": None, "previous": None}) and (store_root is not None or canonical_checkpoint() == {"current": None, "previous": None})

    def no_gpu():
        b, a = r["gpu_before"], r["sample_after"]["gpu_observed"]
        binding_ok = all(c["env_CUDA_VISIBLE_DEVICES"] == "-1" for c in r["children"]) and all(p["ready"]["identity"]["runtime"]["device"] == "cpu" for p in procs())
        sensors_ok = isinstance(b.get("used_mib"), int) and isinstance(a.get("used_mib"), int)
        if binding_ok and not sensors_ok: stages["__gpu_sensor_only"] = True
        return binding_ok and sensors_ok

    for name, fn in (("requirements_and_wrapper_pinned", pinned), ("engine_and_runtime_pins_match", engine), ("inputs_run003_identity_matches", inputs_ok), ("operation_closed_ok_report_finalized_before_release", closed),
                     ("canonical_lease_settled_ok_and_active_s_equals_report", canonical), ("children_gone_and_distinct", children_ok), ("children_bound_to_process_rows", children_bound), ("no_concurrent_double_allocation", no_overlap),
                     ("arm_A_single_load_five_requests", arm_a), ("arm_B_five_fresh_loads_five_requests", arm_b), ("served_identity_matches_pins_every_process", served_identity), ("requests_match_frozen_sequence_and_pins", requests_frozen), ("every_request_mechanical_ok", mech),
                     ("listener_owned_before_every_request", listeners), ("monitor_active_untriggered", monitor), ("walls_and_rss_recorded", measured), ("outcome_equivalence", equivalence),
                     ("predictions_reported", predictions_reported), ("canonical_checkpoint_unchanged_none", checkpoint), ("no_gpu_used", no_gpu)):
        stage(name, fn)
    stages["canonical_disk_released_ok"] = stages.pop("__disk", False)
    sensor_only = stages.pop("__gpu_sensor_only", False)
    if sensor_only: why["no_gpu_used"] = "GPU sensor missing: INCONCLUSIVE, not evidence of GPU use (the CPU binding itself is proven)"
    if not stages["canonical_disk_released_ok"]: why["canonical_disk_released_ok"] = "derived check failed or not derivable"
    complete = bool(stages) and all(stages.values())
    c = (r.get("comparison") or {}) if isinstance(r, dict) else {}
    held = (c.get("predictions") or {}).get("held")
    if complete: grade = "PASS_MATCHED_MEASUREMENT" if held else "MEASURED_PREDICTION_MISSED"
    elif stages.get("outcome_equivalence") is False and all(v for k, v in stages.items() if k != "outcome_equivalence"): grade = "MEASURED_NOT_EQUIVALENT"
    else: grade = "FAILED"
    return {"schema": "hive-p10-residency-qualification-v1", "scope": "residency_measurement", "stages": stages, "qualified_complete": complete, "failures": why, "overall": grade,
            "claim": "none", "useful_specialist_claim": False, "speed_graded": False, "gpu_sensor_inconclusive": sensor_only, "limits": LIMITS, "non_independence": R["qualification"]["non_independence"],
            "comparison_excerpt": {k: c.get(k) for k in ("status", "order", "arm_wall_s", "difference_s_B_minus_A", "ratio_B_over_A", "outcome_equivalent", "predictions")}}


def write_outputs(pass_no, report, qual, evidence_dir=None, hold_check=None, store_root=None):
    """After the Operation released: create-only, atomic, under the root hold (verified live through a closed ReadOnlyStore + _start_token immediately before)."""
    ok, facts = (hold_check or check_hold)()
    if not ok: raise RuntimeError(f"root hold not live before the evidence write: {facts}")
    d = Path(evidence_dir or HERE.parent)
    ev, ql = d / f"p10-residency-pass{pass_no}-evidence.json", d / f"p10-residency-pass{pass_no}-qualification.json"
    for p in (ev, ql):
        if p.exists(): raise FileExistsError(f"{p} exists: never overwritten")
    AR._atomic_write_json(ev, {"schema": "hive-p10-residency-evidence-v1", "report": report, "qualification": qual, "root_hold": facts, "report_sha256": MR.digest(report), "requirements_sha256": R_SHA,
                               "wrapper_sha256": _fsha(HERE), "additional_spend_usd": 0, "native_subagent_usage": "unknown", "trust_limit": R["qualification"]["non_independence"]})
    AR._atomic_write_json(ql, qual)
    return ev, ql


# ----------------------------------------------------------------------------------------------------------------------- CLI
def main(argv=None):
    ap = argparse.ArgumentParser(prog="p10-residency-run"); sub = ap.add_subparsers(dest="cmd", required=True)
    for n in ("preflight", "run", "qualify"):
        s = sub.add_parser(n); s.add_argument("--pass", dest="pass_no", type=int, choices=(1, 2), default=1); s.add_argument("--root")
    sub.choices["run"].add_argument("--window-id", required=True); sub.choices["run"].add_argument("--expect-requirements-sha256", required=True); sub.choices["run"].add_argument("--expect-wrapper-sha256", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "qualify":
        root = Path(a.root or PASSES[a.pass_no][0]); rep = json.loads((root / "out" / "report.json").read_text(encoding="utf-8"))
        print(json.dumps(qualify(rep), indent=1, sort_keys=True, default=str)); return 0
    bad, facts = preflight_problems(a.pass_no, a.root)
    if a.cmd == "preflight":
        print(json.dumps({"ok": not bad, "problems": bad, "facts": facts}, indent=1, default=str, sort_keys=True)); return 0 if not bad else 3
    if bad: print(json.dumps({"status": "REFUSED", "problems": bad}, indent=1, default=str)); return 3
    if a.expect_requirements_sha256 != R_SHA or a.expect_wrapper_sha256 != _fsha(HERE): print(json.dumps({"status": "REFUSED", "problems": ["requirements or wrapper sha256 differs from the reviewed one"]})); return 3
    rep, err = None, None
    try: rep = run_pass(a.pass_no, a.root, window_id=a.window_id)
    except (AR.Refused, RL.Refused) as e: print(json.dumps({"status": "REFUSED", "type": type(e).__name__, "reason": str(e), "wake": getattr(e, "wake", None)}, indent=1, default=str)); return 3
    except BaseException as e: err = f"{type(e).__name__}: {e}"
    root = Path(a.root or PASSES[a.pass_no][0]); path = root / "out" / "report.json"
    rep = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else rep or {"failure": {"message": err}}
    qual = qualify(rep) if "arms" in rep else {"schema": "hive-p10-residency-qualification-v1", "overall": "FAILED", "qualified_complete": False, "failures": {"report": err or "no report"}}
    ev, ql = write_outputs(a.pass_no, rep, qual)
    print(json.dumps({"overall": qual["overall"], "evidence": str(ev), "qualification": str(ql), "error": err}, indent=1)); return 0 if qual["overall"] != "FAILED" else 1


if __name__ == "__main__":
    sys.exit(main())
