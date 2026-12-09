"""P10 residency wrapper: FAKE-ENGINE checks (stdlib only: no torch, no model, no GPU, no training, no download). The serve worker is a tiny stdlib script run as a real child in a real
per-child Job Object; the HTTP server is the real adapter_runtime Serving/make_server around a fake engine; accounting uses a FIXTURE store inside the check's own admitted scratch.
These checks prove the wrapper's orchestration, matching, grading, ordering, failure and qualification logic. They prove NOTHING about real torch, real timing or real memory.

Run ONLY under disk admission, e.g.:
  python -m hive.adapter_runtime scratch-run --op p10-residency-check-<unique> --path C:/hive-work/p10-checks/<unique> --mib 128 -- \
      C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe -B -X utf8 build/engine-20261204/cohesive/p10-residency-check.py --out C:/hive-work/p10-checks/<unique>/results.json
(Python 3.11, -B -X utf8, PYTHONDONTWRITEBYTECODE=1, PYTHONPATH=C:/hive-work/cmp/src; TEMP is the admitted scratch's tmp.)
"""
from __future__ import annotations

import copy, importlib.machinery, importlib.util, json, os, socket, subprocess, sys, tempfile, threading, time, traceback
from pathlib import Path

os.environ["HIVE_RESOURCE_FIXTURE"] = "1"  # leases/disks book on the check's own fixture store (rf-/df- ids), never the canonical store
HERE = Path(__file__).resolve()
SRC = str(HERE.parents[3] / "src")
if SRC not in sys.path: sys.path.insert(0, SRC)

from hive import adapter_runtime as AR, disk_admission as DA, model_registry as MR, resource_leases as RL  # noqa: E402
from hive.executable_skills import ReadOnlyStore  # noqa: E402
from hive.storage import _start_token  # noqa: E402

WRAPPER = Path(sys.argv[sys.argv.index("--wrapper") + 1]) if "--wrapper" in sys.argv else HERE.with_name("p10-residency-run.py")  # --wrapper lets the SAME checks run against a retained original (mutation evidence)
spec_ = importlib.util.spec_from_loader("p10_residency_run", importlib.machinery.SourceFileLoader("p10_residency_run", str(WRAPPER)))
W = importlib.util.module_from_spec(spec_); sys.modules["p10_residency_run"] = W; spec_.loader.exec_module(W)  # the wrapper under test, unmodified
PY = sys.executable
H = "a" * 64
RUNTIME = "4" * 64
SAMPLE = {"obs_running": False, "ram_available_mib": 64000, "cpu_logical": 16, "cpu_busy": 0.0, "gpu_observed": {"used_mib": 1000}, "ram_total_mib": 65000, "at": 0}
FINE = lambda: {"obs_running": False, "ram_available_mib": 10 ** 6}
HOLD_OK = lambda: (True, {"fake_root_hold": True})

FAKE_WORKER = r'''
import json, os, sys, time
from pathlib import Path
sys.path.insert(0, __SRC__)
from hive import adapter_runtime as AR, model_registry as MR
mode, spec = sys.argv[1], json.loads(Path(sys.argv[3]).read_text(encoding="utf-8"))
if mode != "serve": sys.exit(9)
pins, fm = json.loads(os.environ["P10_FAKE_PINS"]), os.environ.get("P10_FAKE_MODE", "ok")
TARGET = AR.FIXTURE["target"]
class E:
    def identity(self):
        return {"base_id": spec["expect"]["id"], "base_sha256": pins["base_sha256"], "tokenizer_sha256": pins["tokenizer_sha256"], "template_sha256": pins["template_sha256"], "config_sha256": pins["config_sha256"],
                "runtime_sha256": "9" * 64 if fm == "wrong_runtime" else pins["runtime_sha256"], "loaded_template_matches": True, "adapters": {a["id"]: a["adapter_sha256"] for a in spec["adapters"]},
                "labels": {spec["label"]: None}, "dispatch_label": spec["dispatch_label"], "runtime": {"device": "cpu", "engine_sha256": MR.sha256_file(AR.__file__)}}
    def state(self): return "base"
    def reset_base(self): pass
    def layers(self): return {"lora_layers": 8 if spec["adapters"] else 0, "enabled": 0}
    def run(self, adapter_id, messages, params):
        if fm == "hang_adapter" and adapter_id: time.sleep(120)
        fix = messages == AR.FIXTURE["messages"]
        text = TARGET if adapter_id else "Marker: P09 Plumbing Fixture." if fix else ("two" if fm == "base_only_differs" and not spec["adapters"] else "2")
        return {"content": text, "prompt_tokens": 24, "completion_tokens": 3, "finish": "stop", "state_during": "mixed" if fm == "bad_state_during" and adapter_id else (adapter_id or "base")}
serving = AR.Serving(E()); server = AR.make_server(serving, port=spec["port"])
Path(spec["ready"]).write_text(json.dumps({"port": server.server_address[1], "pid": os.getpid(), "peak_rss_mib": float(os.environ.get("P10_FAKE_PEAK", "50")), "identity": serving.ident}))
server.serve_forever()
'''


class World:
    """A fake input world (tiny snapshot + registry + adapter dir) and the helpers to run a pass against fake workers."""
    def __init__(self, tmp, mode="ok", peak="50"):
        self.tmp = Path(tmp); self.tmp.mkdir(parents=True, exist_ok=True); self.store = self.tmp / "st"
        snap = self.tmp / "snap"; snap.mkdir()
        (snap / "model.safetensors").write_bytes(b"w" * 4096)
        for n, c in (("tokenizer.json", "{}"), ("vocab.json", "{}"), ("merges.txt", ""), ("generation_config.json", json.dumps({"eos_token_id": 1})), ("config.json", json.dumps({"architectures": ["Qwen3ForCausalLM"]}))): (snap / n).write_text(c)
        (snap / "tokenizer_config.json").write_text(json.dumps({"chat_template": "{{ messages }}"}))
        self.base = MR.base_identity(snap, "Qwen/Qwen3-0.6B", dict(AR.TEMPLATE_KWARGS), revision="rev-fake")
        adir = self.tmp / "adapter"; adir.mkdir()
        (adir / "adapter_model.safetensors").write_bytes(b"lora-bytes"); (adir / "adapter_config.json").write_text("{}")
        files = MR.file_entries(adir, sorted(p.name for p in adir.iterdir()))
        self.adapter = MR.adapter_record(self.base, files, ["q_proj"], 4, 8, {"name": "peft"}, {"id": "fx", "kind": "controlled_plumbing_fixture", "sha256": H}, "plumbing_fixture", RUNTIME)
        reg = MR.Registry(self.tmp / "registry"); reg.put(self.base); reg.put(self.adapter)
        self.inp = {"root": str(self.tmp), "snapshot": str(snap), "model_id": "Qwen/Qwen3-0.6B", "revision": "rev-fake", "weights_file": "model.safetensors", "weights_bytes": 4096,
                    "base_record_id": self.base["id"], "base_sha256": self.base["base_sha256"], "tokenizer_sha256": self.base["tokenizer_sha256"], "template_sha256": self.base["template_sha256"],
                    "config_sha256": self.base["config_sha256"], "adapter_record_id": self.adapter["id"], "adapter_sha256": self.adapter["adapter_sha256"], "adapter_dir": str(adir),
                    "adapter_files": {f["name"]: f["sha256"] for f in files}, "registry_root": str(self.tmp / "registry"), "runtime_sha256": RUNTIME, "evidence_sha256": {}}
        self.script = self.tmp / "fake_worker.py"; self.script.write_text(FAKE_WORKER.replace("__SRC__", repr(SRC)), encoding="utf-8")
        self.mode, self.peak, self.n = mode, peak, 0

    def run(self, pass_no=1, name=None, mode=None, **kw):
        self.n += 1
        os.environ["P10_FAKE_MODE"], os.environ["P10_FAKE_PEAK"] = mode or self.mode, self.peak
        os.environ["P10_FAKE_PINS"] = json.dumps({k: self.inp[k] for k in ("base_sha256", "tokenizer_sha256", "template_sha256", "config_sha256", "runtime_sha256")})
        root = self.tmp / (name or f"run{self.n}")
        args = dict(root=root, store_root=self.store, python="unused", sample=SAMPLE, monitor_sampler=FINE, window_id="fake-window", inputs=self.inp, hold_check=HOLD_OK, monitor_interval=0.2, timeout_s=600)  # the fixture store ceiling is 900 s; the real default (1700) is the frozen lease value
        return W.run_pass(pass_no, **dict(args, **kw)), root


class Patch:
    """Tiny monkeypatch: set attributes, restore on exit."""
    def __init__(self, *items): self.items, self.saved = items, []
    def __enter__(self):
        for obj, name, val in self.items: self.saved.append((obj, name, getattr(obj, name))); setattr(obj, name, val)
        return self
    def __exit__(self, *a):
        for obj, name, old in reversed(self.saved): setattr(obj, name, old)


def fake_patches(world):
    argv = lambda python, args: [PY, "-B", "-X", "utf8", str(world.script)] + list(args)
    return Patch((AR, "worker_argv", argv), (AR, "gpu_observation", lambda: {"used_mib": 1000, "total_mib": 16000, "at": time.time()}))


def canon(store, rep):
    ro = ReadOnlyStore(store)
    try:
        a = rep["admission"]; k = RL.FX if a["lease_rid"].startswith("rf-") else RL.LIVE
        return ro.get(k.LEASE + a["lease_rid"]), ro.get(DA.REC + a["disk_rid"])
    finally: ro.close()


def read_report(root): return json.loads((Path(root) / "out" / "report.json").read_text(encoding="utf-8"))


def expect_raises(exc, fn, match=None):
    try: fn()
    except exc as e:
        assert match is None or match in str(e), f"{type(e).__name__}: {e} lacks {match!r}"
        return e
    raise AssertionError(f"{getattr(exc, '__name__', exc)} not raised")


# ======================================================================================================================= checks
def check_units(tmp):
    assert W.verdicts_for(["2", "Marker: P09 Plumbing Fixture.", "2", AR.FIXTURE["target"], "2"], AR.FIXTURE["target"]) == W.PREDICTED  # REFERENCE, FAIL, PASS, PASS, PASS
    assert W.verdicts_for(["2", AR.FIXTURE["target"], "x", "nope", "2 "], AR.FIXTURE["target"]) == ["REFERENCE", "PASS", "FAIL", "FAIL", "FAIL"]  # no trimming anywhere
    b = {"adapter_id": "a" * 64, "adapter_sha256": H}
    good = {"hive_binding": b, "hive_engine": {"adapter_state_before": "base", "adapter_state_during": "a" * 64, "adapter_state_after": "base"}, "hive_cache": {"reuse": False, "prefill": "fresh", "cached_tokens": None},
            "usage": {"prompt_tokens": 1, "completion_tokens": 1}, "choices": [{"message": {"content": "x"}}]}
    assert all(W.mechanical({}, good, 200, b).values())
    for bad, key in ((dict(good, hive_binding=dict(b, adapter_sha256="0" * 64)), "echo_equals_requested_binding"), (dict(good, hive_engine=dict(good["hive_engine"], adapter_state_after="a" * 64)), "state_after_base"),
                     (dict(good, hive_cache={"reuse": True, "prefill": "fresh", "cached_tokens": None}), "cache_fresh"), (dict(good, usage=None), "usage_present"), (dict(good, choices=[]), "content_is_string")):
        assert W.mechanical({}, bad, 200, b)[key] is False, key
    assert W.mechanical({}, good, 500, b)["http_200"] is False
    assert [s["name"] for s in W.SEQ] == ["initial-base", "base-marker", "base-retention", "adapter-marker", "adapter-retention"] and W.CALL_TIMEOUT == 60 and W.TIMEOUT_S == 1700
    assert W.SAMPLING == {"temperature": 0.0, "top_p": 1.0, "top_k": 1, "max_tokens": 24, "seed": 1}


def check_memory_observation(tmp):
    p = subprocess.Popen([PY, "-B", "-c", "import time;x=bytearray(20*1024*1024);time.sleep(30)"], stdin=subprocess.DEVNULL)
    try:
        time.sleep(1.0)
        t = W.rss_tree(p.pid)
        assert "error" not in t and t["working_set_mib"] > 5 and t["peak_working_set_mib"] >= t["working_set_mib"] > 0 and p.pid in [r["pid"] for r in t["processes"]], t
    finally: p.kill(); p.wait()
    gone = W.proc_mem(2 ** 22 + 12345)
    assert "error" in gone and "working_set_mib" not in gone  # unreadable is an error row, never a zero


def check_proc_alive(tmp):
    p = subprocess.Popen([PY, "-B", "-c", "import time;time.sleep(60)"], stdin=subprocess.DEVNULL)
    tok = _start_token(p.pid)
    try:
        assert W.proc_alive(p.pid, tok) is True and W.proc_alive(p.pid, "1") is False  # another creation token is not this process
    finally: p.kill(); p.wait()
    assert _start_token(p.pid) == tok and W.proc_alive(p.pid, tok) is False  # exited, but the Popen handle is still held: _start_token alone would say alive
    assert W.proc_alive(2 ** 22 + 12345, "1") is False


def check_multijob(tmp):
    mj = W.MultiJob(tmp / "mj.jsonl")
    grand = "import subprocess,sys,time\ng=subprocess.Popen([sys.executable,'-B','-c','import time;time.sleep(120)'])\nopen(sys.argv[1],'w').write(str(g.pid))\ntime.sleep(120)\n"
    marker = tmp / "g.pid"
    p1, _ = mj.start([PY, "-B", "-c", grand, str(marker)], dict(os.environ), None, "one")
    p2, _ = mj.start([PY, "-B", "-c", "import time;time.sleep(120)"], dict(os.environ), None, "two")
    end = time.time() + 30
    while not (marker.exists() and marker.read_text().strip()) and time.time() < end: time.sleep(0.1)
    gpid = int(marker.read_text()); gtok = _start_token(gpid); ptok2 = _start_token(p2.pid)
    assert mj.stop(p1) is True and p1.poll() is not None
    end = time.time() + 20
    while _start_token(gpid) == gtok and time.time() < end: time.sleep(0.2)
    assert _start_token(gpid) != gtok, "grandchild outlived its child's job"
    assert p2.poll() is None and _start_token(p2.pid) == ptok2  # stopping ONE child leaves the other running
    assert mj.confirm_exited() is True and p2.poll() is not None and mj.closed
    expect_raises(OSError, lambda: mj.start([PY, "-B", "-c", "pass"], dict(os.environ), None, "late"), "closed")
    assert len(mj.records()) == 2 and all(r["job_assigned_before_resume"] and r["exit_code"] is not None for r in mj.records())


def check_input_problems(tmp):
    w = World(tmp / "w")
    assert W.input_problems(w.inp) == []
    (Path(w.inp["adapter_dir"]) / "adapter_model.safetensors").write_bytes(b"tampered")
    assert any("adapter" in x for x in W.input_problems(w.inp))
    (Path(w.inp["adapter_dir"]) / "adapter_model.safetensors").write_bytes(b"lora-bytes")
    assert W.input_problems(dict(w.inp, weights_bytes=5)) and W.input_problems(dict(w.inp, adapter_sha256="0" * 64)) and W.input_problems(dict(w.inp, registry_root=str(tmp / "nope")))


def check_happy_both_orders(tmp):
    w, seen = World(tmp / "w"), []
    real = AR._atomic_write_json
    def spy(path, obj):
        if Path(path).name == "report.json":
            lease, disk = canon(w.store, obj)
            seen.append((lease["state"], disk["state"], obj["closing"]["active_s"], [c["exit_code"] is not None for c in obj["children"]]))
        return real(path, obj)
    with fake_patches(w), Patch((AR, "_atomic_write_json", spy)):
        rep, root = w.run(1)
        rep2, root2 = w.run(2)
    assert seen[0][:2] == ("RESERVED", "RESERVED") and seen[0][3] == [True] * 6 and seen[1][:2] == ("RESERVED", "RESERVED")  # finalized while held, after every child exited
    for r, rt, order in ((rep, root, ["A_resident", "B_full_reload"]), (rep2, root2, ["B_full_reload", "A_resident"])):
        q = W.qualify(r, store_root=w.store, inputs=w.inp)
        assert q["qualified_complete"] is True and q["overall"] == "PASS_MATCHED_MEASUREMENT" and not q["failures"] and q["speed_graded"] is False and q["claim"] == "none", q["failures"]
        assert r["order"] == order and list(r["arms"]) == order  # arms ran in the declared order
        a, b = r["arms"]["A_resident"], r["arms"]["B_full_reload"]
        assert len(a["processes"]) == 1 and len(a["steps"]) == 5 and len(b["processes"]) == 5 and all(len(p["steps"]) == 1 for p in b["processes"])
        assert [bool(p["adapters"]) for p in b["processes"]] == [False, False, False, True, False] and a["processes"][0]["adapters"] == [w.adapter["id"]]
        assert len({p["pid"] for p in b["processes"]} | {a["processes"][0]["pid"]}) == 6  # five fresh processes plus the resident one
        assert [s["content"] for s in a["steps"]] == [s["content"] for s in b["steps"]] and r["comparison"]["outcome_equivalent"] is True and r["comparison"]["predictions"]["held"] is True
        assert r["comparison"]["verdicts"]["A_resident"] == W.PREDICTED and r["comparison"]["claim"].startswith("none")
        ps = sorted(a["processes"] + b["processes"], key=lambda p: p["spawn_epoch"])
        assert all(ps[i]["spawn_epoch"] > ps[i - 1]["exit_epoch"] for i in range(1, 6)) and all(p["live_children_before_spawn"] == [] for p in ps)  # strictly sequential, no double allocation
        assert r["finalized_before_release"] is True and "SETTLED" not in json.dumps(r) and "RELEASED" not in json.dumps(r)
        lease, disk = canon(w.store, r)
        assert lease["state"] == "SETTLED" and lease["outcome"] == "ok" and lease["settled_usage"]["active_s"] == r["closing"]["active_s"] and disk["state"] == "RELEASED" and disk["outcome"] == "ok"
        assert json.loads((rt / "out" / "report.json").read_text(encoding="utf-8")) == json.loads(json.dumps(r, default=str))
        for arm in (a, b):
            assert arm["arm_wall_s"] > 0 and arm["sums"]["load_s"] > 0 and arm["sums"]["request_s"] >= 0 and arm["peak_tree_working_set_mib"] > 0 and arm["sums"]["other_s"] > -0.5
        assert all(s["rss_after"]["working_set_mib"] > 0 and s["listener"]["ok"] for arm in (a, b) for s in arm["steps"])
        assert r["comparison"]["difference_s_B_minus_A"] == round(b["arm_wall_s"] - a["arm_wall_s"], 4)
        assert all(isinstance(s["request"], dict) and isinstance(s["response"], dict) and s["request_sha256"] == W.MR.digest(s["request"]) and s["response"]["hive_binding"] == s["request"]["hive_binding"] for arm in (a, b) for s in arm["steps"])
        assert [x[1] for x in W.expected_requests(w.inp)] == [s["request"] for s in a["steps"]] == [s["request"] for s in b["steps"]]  # the frozen bodies, retained raw, equal in both arms
        assert r["comparison"]["limits"] == W.LIMITS and all(p["role"] == "serve:" + p["name"] and p["argv_sha256"] and p["spec_sha256"] for p in a["processes"] + b["processes"])
        assert {"requests_match_frozen_sequence_and_pins", "children_bound_to_process_rows"} <= set(q["stages"])
    ev = tmp / "evidence"; ev.mkdir()
    e1, q1 = W.write_outputs(1, rep, W.qualify(rep, store_root=w.store, inputs=w.inp), evidence_dir=ev, hold_check=HOLD_OK)
    assert e1.name == "p10-residency-pass1-evidence.json" and json.loads(e1.read_text(encoding="utf-8"))["qualification"]["overall"] == "PASS_MATCHED_MEASUREMENT"
    expect_raises(FileExistsError, lambda: W.write_outputs(1, rep, {}, evidence_dir=ev, hold_check=HOLD_OK), "never overwritten")
    expect_raises(RuntimeError, lambda: W.write_outputs(2, rep, {}, evidence_dir=ev, hold_check=lambda: (False, {})), "root hold")
    assert not (ev / "p10-residency-pass2-evidence.json").exists()  # no evidence without the live root hold
    return rep


def check_not_equivalent_keeps_numbers(tmp):
    w = World(tmp / "w")
    with fake_patches(w): rep, root = w.run(1, mode="base_only_differs")
    q = W.qualify(rep, store_root=w.store, inputs=w.inp)
    assert q["overall"] == "MEASURED_NOT_EQUIVALENT" and q["stages"]["outcome_equivalence"] is False and all(v for k, v in q["stages"].items() if k != "outcome_equivalence"), q["failures"]
    assert rep["comparison"]["outcome_equivalent"] is False and rep["comparison"]["contents_equal"] == [False, True, False, True, False] and rep["comparison"]["arm_wall_s"]["B_full_reload"] > 0


def check_mechanical_failure_is_preserved_and_stops(tmp):
    w = World(tmp / "w")
    with fake_patches(w): expect_raises(W.RunFailure, lambda: w.run(1, mode="bad_state_during"), "mechanical acceptance failed")
    rep = read_report(w.tmp / "run1")
    assert rep["failure"]["type"] == "RunFailure" and rep["arms"]["A_resident"]["failed"] and "B_full_reload" not in rep["arms"]  # the second arm never started
    bad = rep["arms"]["A_resident"]["processes"][0]["steps"]
    assert [s["name"] for s in bad][-1] == "adapter-marker" and bad[-1]["mechanical"]["state_during_expected"] is False and bad[-1]["content"] == AR.FIXTURE["target"]  # the failing row is kept in full
    assert rep["children_exited"] is True and rep["arms"]["A_resident"]["processes"][0]["exit_confirmed"] and rep["failure"]["logs"] is not None
    lease, disk = canon(w.store, rep)
    assert lease["state"] == "SETTLED" and lease["outcome"] == "error" and disk["state"] == "RELEASED" and disk["outcome"] == "error"
    q = W.qualify(rep, store_root=w.store, inputs=w.inp)
    assert q["overall"] == "FAILED" and q["qualified_complete"] is False


def check_request_timeout_and_watchdog(tmp):
    w = World(tmp / "w")
    with fake_patches(w), Patch((W, "CALL_TIMEOUT", 2)):
        t0 = time.monotonic(); expect_raises(W.RunFailure, lambda: w.run(1, mode="hang_adapter"), "request failed"); first = time.monotonic() - t0
    rep = read_report(w.tmp / "run1")
    bad = rep["arms"]["A_resident"]["processes"][0]["steps"][-1]
    assert "error" in bad and bad["name"] == "adapter-marker" and rep["children_exited"] is True and first < 60  # a hung request is bounded by its own timeout, recorded, never retried
    assert canon(w.store, rep)[0]["outcome"] == "error"
    w2 = World(tmp / "w2")
    with fake_patches(w2):
        t0 = time.monotonic(); expect_raises(RuntimeError, lambda: w2.run(1, mode="hang_adapter", timeout_s=8), "lease_deadline"); took = time.monotonic() - t0
    r2 = read_report(w2.tmp / "run1")
    assert r2["yield_control"]["triggered"]["reason"] == "lease_deadline" and r2["yield_control"]["watchdog_armed"] is True and took < 8 + 30 and r2["children_exited"] is True  # the watchdog killed the owned job
    lease, disk = canon(w2.store, r2)
    assert lease["outcome"] == "error" and disk["state"] == "RELEASED"


def check_wrong_identity_and_refusals(tmp):
    w = World(tmp / "w")
    with fake_patches(w): expect_raises(W.RunFailure, lambda: w.run(1, mode="wrong_runtime"), "differs from the frozen pins")
    rep = read_report(w.tmp / "run1")
    assert rep["arms"]["A_resident"]["processes"][0]["steps"] == [] and canon(w.store, rep)[0]["outcome"] == "error"  # no request was ever sent to a mis-identified server
    dirty = w.tmp / "dirty"; (dirty / "out").mkdir(parents=True); (dirty / "out" / "old.json").write_text("{}")
    with fake_patches(w): expect_raises(W.Refused, lambda: w.run(1, name="dirty"), "not empty")
    assert (dirty / "out" / "old.json").read_text() == "{}" and sorted(p.name for p in (dirty / "out").iterdir()) == ["old.json"]


def check_never_two_children_alive(tmp):
    w = World(tmp / "w")
    with fake_patches(w), Patch((W.MultiJob, "stop", lambda self, proc, timeout=60: False)):  # teardown "cannot be confirmed" and the child is in fact still running
        expect_raises(W.RunFailure, lambda: w.run(1), "teardown not positively confirmed")
    rep = read_report(w.tmp / "run1")
    assert len(rep["arms"]["A_resident"]["processes"]) == 1 and rep["arms"]["A_resident"]["processes"][0]["errors"] and "B_full_reload" not in rep["arms"]  # the second arm never started
    assert rep["closing"]["exited"] is True and rep["children_exited"] is True and all(c["exit_code"] is not None for c in rep["children"])  # close() still killed and confirmed everything
    assert len(rep["children"]) == 1  # the second server was never spawned: no concurrent double allocation
    lease, disk = canon(w.store, rep)
    assert lease["outcome"] == "error" and disk["state"] == "RELEASED"


def real_stop_then(match=None, exc=None, result=False):
    """A stop() that REALLY kills and confirms the tree, then reports failure (or raises) for the process whose argv mentions `match` (all when None): the direct root is dead and the
    tree is gone, but the teardown was not positively confirmed to the caller."""
    orig = W.MultiJob.stop
    def stop(self, proc, timeout=60):
        ok = orig(self, proc, timeout)
        if match is None or any(match in str(a) for a in proc.args):
            if exc: raise exc
            return result
        return ok
    return stop


def check_unconfirmed_teardown_variants(tmp):
    w = World(tmp / "w")
    # (1) the resident process: stop False although its tree is dead -> RunFailure, the second arm never starts
    with fake_patches(w), Patch((W.MultiJob, "stop", real_stop_then("A-resident"))):
        expect_raises(W.RunFailure, lambda: w.run(1), "teardown not positively confirmed")
    rep = read_report(w.tmp / "run1")
    a = rep["arms"]["A_resident"]["processes"][0]
    assert a["exit_confirmed"] is False and a["gone"] is True and a["errors"] and "B_full_reload" not in rep["arms"] and len(rep["children"]) == 1 and rep["failure"]["type"] == "RunFailure"
    assert canon(w.store, rep)[0]["outcome"] == "error" and rep["closing"]["outcome"] == "error"
    q = W.qualify(rep, store_root=w.store, inputs=w.inp); assert q["overall"] == "FAILED" and q["stages"]["operation_closed_ok_report_finalized_before_release"] is False
    # (2) a stop that RAISES with the direct process already gone
    with fake_patches(w), Patch((W.MultiJob, "stop", real_stop_then("A-resident", exc=OSError("job handle vanished")))):
        expect_raises(W.RunFailure, lambda: w.run(1), "teardown not positively confirmed")
    rep = read_report(w.tmp / "run2")
    assert any("stop: OSError" in e for e in rep["arms"]["A_resident"]["processes"][0]["errors"]) and "B_full_reload" not in rep["arms"]
    # (3) a MIDDLE reload process: no process after it is ever launched
    with fake_patches(w), Patch((W.MultiJob, "stop", real_stop_then("B-3-base-retention"))):
        expect_raises(W.RunFailure, lambda: w.run(1), "teardown not positively confirmed")
    rep = read_report(w.tmp / "run3")
    bp = rep["arms"]["B_full_reload"]["processes"]
    assert [p["name"] for p in bp] == ["B-1-initial-base", "B-2-base-marker", "B-3-base-retention"] and len(rep["children"]) == 4 and rep["arms"]["B_full_reload"]["failed"]
    # (4) the LAST process (previously: outcome ok and only a later qualification rejection)
    with fake_patches(w), Patch((W.MultiJob, "stop", real_stop_then("B-5-adapter-retention"))):
        expect_raises(W.RunFailure, lambda: w.run(1), "teardown not positively confirmed")
    rep = read_report(w.tmp / "run4")
    assert len(rep["arms"]["B_full_reload"]["processes"]) == 5 and rep["arms"]["B_full_reload"]["processes"][4]["exit_confirmed"] is False and rep["failure"]["type"] == "RunFailure"
    lease, disk = canon(w.store, rep)
    assert lease["outcome"] == "error" and rep["closing"]["outcome"] == "error" and disk["state"] == "RELEASED"  # never settled ok
    q = W.qualify(rep, store_root=w.store, inputs=w.inp); assert q["qualified_complete"] is False and q["overall"] == "FAILED"
    # (5) an exception already in flight is PRESERVED; the teardown problem is recorded next to it
    with fake_patches(w), Patch((W.MultiJob, "stop", real_stop_then("A-resident"))):
        expect_raises(W.RunFailure, lambda: w.run(1, mode="bad_state_during"), "mechanical acceptance failed")
    rep = read_report(w.tmp / "run5")
    assert "mechanical acceptance failed" in rep["failure"]["message"] and "child exit not confirmed" in rep["failure"]["teardown_errors"]["A-resident"][0] and "B_full_reload" not in rep["arms"]


def check_prespawn_requires_positive_teardown(tmp):
    prior = {"name": "earlier", "pid": 2 ** 22 + 99, "token": "1", "exit_confirmed": False, "gone": True, "errors": []}  # root pid long gone, teardown never confirmed
    arm = {"processes": []}
    run = W.Run(out=tmp, inp={}, procs=[prior])
    expect_raises(W.RunFailure, lambda: W.serve_process(run, arm, "next", [], []), "not positively confirmed")
    assert arm["processes"][0]["unconfirmed_before_spawn"] == ["earlier"] and "pid" not in arm["processes"][0]  # refused before any spawn
    for bad in (dict(prior, exit_confirmed=True, gone=False), dict(prior, exit_confirmed=True, errors=["stop: OSError"]), {"name": "earlier", "pid": 1}):
        arm = {"processes": []}
        expect_raises(W.RunFailure, lambda: W.serve_process(W.Run(out=tmp, inp={}, procs=[bad]), arm, "next", [], []), "not positively confirmed")


class GatedChildJob(AR.ChildJob):
    """Test double: ChildJob.start blocks at its very top (AFTER MultiJob registered the job, BEFORE any child exists) until released, then runs the real start."""
    gate_in, gate_out = threading.Event(), threading.Event()
    def start(self, argv, env, log=None, role="child"):
        GatedChildJob.gate_in.set()
        assert GatedChildJob.gate_out.wait(60)
        return super().start(argv, env, log, role)


SLEEP = [PY, "-B", "-c", "import time;time.sleep(120)"]


def check_multijob_kill_races(tmp):
    # (a) kill BEFORE any start: the start is refused, nothing is registered or spawned
    mj = W.MultiJob(tmp / "a.jsonl"); mj.kill()
    expect_raises(OSError, lambda: mj.start(SLEEP, dict(os.environ), None, "late"), "closed")
    assert mj.jobs == [] and mj.records() == [] and mj.confirm_exited() is True
    # (b) kill DURING a start (forced interleaving): the job is already registered while its child does not yet exist; the kill waits for the in-flight start, a second start that arrives after
    #     the kill began is refused, and the in-flight child (assigned, resumed) is INCLUDED in the sweep
    GatedChildJob.gate_in.clear(); GatedChildJob.gate_out.clear()
    mj, res = W.MultiJob(tmp / "b.jsonl"), {}
    def starter(tag):
        try: res[tag] = mj.start(SLEEP, dict(os.environ), None, tag)
        except BaseException as e: res[tag] = e
    with Patch((AR, "ChildJob", GatedChildJob)):
        t1 = threading.Thread(target=starter, args=("one",)); t1.start()
        assert GatedChildJob.gate_in.wait(30)
        assert len(mj.jobs) == 1 and mj.jobs[0].records() == [] and not mj.closed  # registered BEFORE its child exists
        t2 = threading.Thread(target=mj.kill); t2.start()
        end = time.time() + 10
        while not mj.closed and time.time() < end: time.sleep(0.02)
        time.sleep(0.3)
        assert mj.closed and t2.is_alive()  # the sweep is waiting for the in-flight start
        t3 = threading.Thread(target=starter, args=("two",)); t3.start(); time.sleep(0.3)
        assert t3.is_alive()  # queued behind the in-flight start
        GatedChildJob.gate_out.set()
        for t in (t1, t2, t3): t.join(60); assert not t.is_alive()
    p1, _f = res["one"]
    assert isinstance(res["two"], OSError) and "closed" in str(res["two"]) and len(mj.jobs) == 1  # the late start never registered or ran
    recs = mj.records()
    assert len(recs) == 1 and recs[0]["job_assigned_before_resume"] is True and recs[0]["resumed"] is True  # it DID start (assignment before resume kept) ...
    assert p1.wait(timeout=30) is not None and not W.proc_alive(p1.pid, recs[0]["start_token"])  # ... and the sweep that waited for it killed it: nothing escaped
    assert mj.confirm_exited() is True
    # (c) kill AFTER registration and start: killed, nothing survives, no further start
    mj = W.MultiJob(tmp / "c.jsonl"); p, _ = mj.start(SLEEP, dict(os.environ), None, "plain"); tok = _start_token(p.pid)
    mj.kill(); assert p.wait(timeout=30) is not None and not W.proc_alive(p.pid, tok)
    expect_raises(OSError, lambda: mj.start(SLEEP, dict(os.environ), None, "later"), "closed")
    # (d) a failed start (the OS refuses the assignment) leaves a registered, empty job: the child never ran and confirm_exited is still True
    ran = tmp / "ran.txt"
    class NoAssign(AR.ChildJob):
        def start(self, argv, env, log=None, role="child"):
            self._assign = lambda p: 0
            return super().start(argv, env, log, role)
    mj = W.MultiJob(tmp / "d.jsonl")
    with Patch((AR, "ChildJob", NoAssign)): expect_raises(OSError, lambda: mj.start([PY, "-B", "-c", f"open({str(ran)!r},'w').write('x')"], dict(os.environ), None, "never"), "never ran")
    time.sleep(1.0); assert not ran.exists() and mj.records() == [] and mj.confirm_exited() is True
    # (e) a watchdog-style kill from another thread racing MANY starts: every child that was started is killed, every other start is refused
    mj, started, refused = W.MultiJob(tmp / "e.jsonl"), [], []
    def spam():
        for i in range(6):
            try: started.append(mj.start(SLEEP, dict(os.environ), None, f"s{i}")[0])
            except OSError: refused.append(i)
    th = threading.Thread(target=spam); th.start(); time.sleep(0.25); mj.kill(); th.join(60)
    assert mj.confirm_exited() is True and len(started) + len(refused) == 6 and len(started) == len(mj.records())
    assert all(p.wait(timeout=30) is not None for p in started) and all(not W.proc_alive(r["pid"], r["start_token"]) for r in mj.records())


def check_qualification_flips(tmp):
    w = World(tmp / "w")
    with fake_patches(w): rep, _ = w.run(1)
    assert W.qualify(rep, store_root=w.store, inputs=w.inp)["qualified_complete"] is True
    def flip(stage, mutate, **kw):
        r = copy.deepcopy(rep); mutate(r)
        q = W.qualify(r, store_root=w.store, inputs=w.inp, **kw)
        assert q["stages"][stage] is False and q["qualified_complete"] is False, (stage, q["failures"])
    b = lambda r: r["arms"]["B_full_reload"]["processes"]
    flip("operation_closed_ok_report_finalized_before_release", lambda r: r.update(finalized_before_release=False))
    flip("canonical_lease_settled_ok_and_active_s_equals_report", lambda r: r["closing"].update(active_s=r["closing"]["active_s"] + 1))
    flip("canonical_lease_settled_ok_and_active_s_equals_report", lambda r: r["admission"].update(owner_token="1"))
    flip("canonical_disk_released_ok", lambda r: r["admission"].update(disk_rid="df-nonexistent"))
    flip("children_gone_and_distinct", lambda r: r["children"][1].update(start_token=r["children"][0]["start_token"]))
    flip("children_gone_and_distinct", lambda r: r["children"][0].update(pid=os.getpid(), start_token=_start_token(os.getpid())))
    flip("children_gone_and_distinct", lambda r: r["children"][2].update(env_CUDA_VISIBLE_DEVICES="0"))
    flip("no_concurrent_double_allocation", lambda r: b(r)[1].update(spawn_epoch=b(r)[0]["exit_epoch"] - 1))
    flip("no_concurrent_double_allocation", lambda r: b(r)[2].update(live_children_before_spawn=[123]))
    flip("arm_B_five_fresh_loads_five_requests", lambda r: r["arms"]["B_full_reload"].update(processes=b(r)[:4]))
    flip("arm_B_five_fresh_loads_five_requests", lambda r: b(r)[3].update(adapters=[]))
    flip("arm_B_five_fresh_loads_five_requests", lambda r: b(r)[4]["ready"].update(peak_rss_mib=0.0001))  # a process that cannot hold the weights did not load them
    flip("arm_B_five_fresh_loads_five_requests", lambda r: b(r)[2].update(pid=b(r)[1]["pid"]))
    flip("arm_A_single_load_five_requests", lambda r: r["arms"]["A_resident"]["processes"][0].update(adapters=[]))
    flip("served_identity_matches_pins_every_process", lambda r: b(r)[0]["ready"]["identity"].update(base_sha256="0" * 64))
    flip("engine_and_runtime_pins_match", lambda r: b(r)[0]["ready"]["identity"].update(runtime_sha256="0" * 64))
    raw = lambda r, arm, i: r["arms"][arm]["steps"][i]["response"]
    flip("every_request_mechanical_ok", lambda r: raw(r, "A_resident", 2)["hive_cache"].update(reuse=True))  # raw cache field wrong, stored summary still true
    flip("listener_owned_before_every_request", lambda r: b(r)[0]["steps"][0]["listener"].update(ok=False))
    flip("listener_owned_before_every_request", lambda r: b(r)[1]["steps"][0]["listener"].update(owner_pid=1))
    flip("monitor_active_untriggered", lambda r: r["yield_control"].update(triggered={"reason": "obs_running"}))
    flip("walls_and_rss_recorded", lambda r: r["arms"]["A_resident"]["steps"][0]["rss_after"].update(error="unreadable"))
    flip("walls_and_rss_recorded", lambda r: r["arms"]["B_full_reload"].update(arm_wall_s=float("nan")))
    flip("requests_match_frozen_sequence_and_pins", lambda r: r["arms"]["B_full_reload"]["steps"][3].update(content="x"))  # a stored summary that differs from the raw response
    flip("outcome_equivalence", lambda r: r["comparison"].update(outcome_equivalent=False))
    flip("predictions_reported", lambda r: r["comparison"]["predictions"].update(held=False))
    flip("canonical_checkpoint_unchanged_none", lambda r: r.update(canonical_checkpoint_before={"current": "x", "previous": None}))
    flip("no_gpu_used", lambda r: r["sample_after"].update(gpu_observed={"error": "nvidia-smi missing"}))
    flip("requirements_and_wrapper_pinned", lambda r: r["pins"].update(requirements_sha256="1" * 64))
    flip("requirements_and_wrapper_pinned", lambda r: None, wrapper_sha="2" * 64)
    flip("inputs_run003_identity_matches", lambda r: r["inputs"].update(weights_bytes=1))
    # ---- R3 counterexamples: summaries and hashes stay TRUE while the raw evidence is wrong
    def set_content(r, arm, i, text): raw(r, arm, i)["choices"][0]["message"]["content"] = text
    def b_retention_changed(r):  # the reviewer's counterexample: all three B retention contents change consistently, own-T0 verdicts stay equal, stored hashes/summaries retained
        for i in (0, 2, 4): set_content(r, "B_full_reload", i, "a different answer")
    flip("outcome_equivalence", b_retention_changed)
    flip("requests_match_frozen_sequence_and_pins", b_retention_changed)
    def b_retention_forged_consistently(r):  # the forger also rewrites the stored content, its hash and rebuilds the comparison
        for i in (0, 2, 4):
            set_content(r, "B_full_reload", i, "a different answer"); s = r["arms"]["B_full_reload"]["steps"][i]
            s["content"] = "a different answer"; s["content_sha256"] = W._sha(b"a different answer")
        r["comparison"] = W.build_comparison(r)
    flip("outcome_equivalence", b_retention_forged_consistently)
    flip("every_request_mechanical_ok", lambda r: raw(r, "A_resident", 1)["hive_engine"].update(adapter_state_during="UNKNOWN"))
    flip("every_request_mechanical_ok", lambda r: raw(r, "B_full_reload", 4)["hive_engine"].update(adapter_state_after="UNKNOWN"))
    flip("every_request_mechanical_ok", lambda r: raw(r, "B_full_reload", 3)["hive_binding"].update(adapter_sha256="0" * 64))  # echo
    flip("every_request_mechanical_ok", lambda r: raw(r, "A_resident", 0).update(hive_binding=None))
    flip("every_request_mechanical_ok", lambda r: r["arms"]["A_resident"]["steps"][4].update(http_status=500))
    flip("every_request_mechanical_ok", lambda r: raw(r, "A_resident", 3).update(usage=None))
    def resum(r, arm, i, **kw):  # change the request and RE-STAMP its digest so every summary is self-consistent
        s = r["arms"][arm]["steps"][i]; s["request"].update(**kw); s["request_sha256"] = W.MR.digest(s["request"])
    flip("requests_match_frozen_sequence_and_pins", lambda r: resum(r, "A_resident", 0, temperature=0.7))  # sampling changed, digest re-stamped
    flip("requests_match_frozen_sequence_and_pins", lambda r: r["arms"]["A_resident"]["steps"][0]["request"].update(top_k=5))  # sampling changed, stale digest
    flip("requests_match_frozen_sequence_and_pins", lambda r: r["arms"]["B_full_reload"]["steps"][2].update(request_sha256="0" * 64))  # digest only
    flip("requests_match_frozen_sequence_and_pins", lambda r: resum(r, "B_full_reload", 0, messages=W.AR.FIXTURE["messages"]))  # a different prompt in one arm
    flip("requests_match_frozen_sequence_and_pins", lambda r: resum(r, "B_full_reload", 3, hive_binding=dict(r["arms"]["B_full_reload"]["steps"][3]["request"]["hive_binding"], adapter_id=None, adapter_sha256=None)))
    flip("requests_match_frozen_sequence_and_pins", lambda r: r["arms"]["B_full_reload"]["steps"][1].update(name="base-retention"))
    flip("requests_match_frozen_sequence_and_pins", lambda r: r["sampling"].update(max_tokens=99))
    flip("requests_match_frozen_sequence_and_pins", lambda r: raw(r, "A_resident", 2).update(usage={"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}))  # stored usage differs from raw
    # child / process bindings
    pa = lambda r: r["arms"]["A_resident"]["processes"]
    flip("children_bound_to_process_rows", lambda r: (pa(r)[0].update(token=b(r)[0]["token"]), b(r)[0].update(token=pa(r)[0]["token"])))  # tokens swapped between rows
    flip("children_bound_to_process_rows", lambda r: b(r)[1].update(role="serve:B-1-initial-base"))
    flip("children_bound_to_process_rows", lambda r: b(r)[2].update(argv_sha256="0" * 64))
    flip("children_bound_to_process_rows", lambda r: b(r)[3].update(spec_sha256="0" * 64))
    flip("children_bound_to_process_rows", lambda r: b(r)[4]["ready"].update(pid=b(r)[4]["ready"]["pid"] + 1))  # ready pid is not the server the spec/ready file names
    flip("children_bound_to_process_rows", lambda r: r["children"][2].update(role="serve:forged"))
    flip("children_bound_to_process_rows", lambda r: pa(r)[0].update(adapters=[]))
    flip("listener_owned_before_every_request", lambda r: b(r)[0]["steps"][0]["listener"].update(owner_token="1"))
    flip("listener_owned_before_every_request", lambda r: b(r)[1]["steps"][0]["listener"].update(ready_pid=b(r)[1]["ready"]["pid"] + 1))
    flip("listener_owned_before_every_request", lambda r: b(r)[2]["steps"][0]["listener"].update(port=1))
    # post-request base state reported by the servers
    flip("served_identity_matches_pins_every_process", lambda r: b(r)[0]["identity_after"].update(state="UNKNOWN"))
    flip("served_identity_matches_pins_every_process", lambda r: b(r)[1]["identity_after"].update(requests=2))
    flip("served_identity_matches_pins_every_process", lambda r: pa(r)[0]["identity_after"]["layers"].update(enabled=1))
    flip("served_identity_matches_pins_every_process", lambda r: b(r)[0]["identity_after"]["layers"].update(lora_layers=8))  # a base-only process cannot have LoRA layers
    # both frozen source hashes, re-hashed NOW
    flip("engine_and_runtime_pins_match", lambda r: r["pins"].update(adapter_learning_sha256="3" * 64))
    flip("engine_and_runtime_pins_match", lambda r: r["pins"].update(adapter_runtime_sha256="3" * 64))
    other = tmp / "other_al.py"; other.write_text("# not the frozen adapter_learning\n")
    with Patch((W, "AL_PATH", other)): assert W.qualify(rep, store_root=w.store, inputs=w.inp)["stages"]["engine_and_runtime_pins_match"] is False  # the report pin equals the frozen pin, the CURRENT file does not
    # GPU sensor missing is INCONCLUSIVE, never evidence of GPU use
    r2 = copy.deepcopy(rep); r2["sample_after"]["gpu_observed"] = {"error": "nvidia-smi missing"}
    q2 = W.qualify(r2, store_root=w.store, inputs=w.inp)
    assert q2["stages"]["no_gpu_used"] is False and q2["gpu_sensor_inconclusive"] is True and "INCONCLUSIVE" in q2["failures"]["no_gpu_used"] and q2["limits"]
    assert W.qualify(None)["qualified_complete"] is False and W.qualify({})["overall"] == "FAILED"


def main():
    out = Path(sys.argv[sys.argv.index("--out") + 1]) if "--out" in sys.argv else None
    base = Path(tempfile.mkdtemp(prefix="p10-check-"))
    checks = [(n, f) for n, f in sorted(globals().items()) if n.startswith("check_") and callable(f)]
    results = []
    for name, fn in checks:
        t0, d = time.time(), base / name; d.mkdir()
        try: fn(d); res = {"check": name, "ok": True}
        except BaseException as e: res = {"check": name, "ok": False, "error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()[-1800:]}
        res["wall_s"] = round(time.time() - t0, 2); results.append(res)
        print(("PASS " if res["ok"] else "FAIL ") + name, res["wall_s"], res.get("error", ""), flush=True)
    summary = {"schema": "hive-p10-residency-check-v1", "tmp": str(base), "checks": results, "passed": sum(r["ok"] for r in results), "failed": sum(not r["ok"] for r in results), "fake_engine_only": True,
               "requirements_sha256": W.R_SHA, "wrapper_path": str(WRAPPER), "wrapper_sha256": W._fsha(WRAPPER), "check_sha256": W._fsha(HERE)}
    if out: out.write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(f"{summary['passed']} passed, {summary['failed']} failed")
    return 0 if not summary["failed"] else 1


if __name__ == "__main__":
    sys.exit(main())
