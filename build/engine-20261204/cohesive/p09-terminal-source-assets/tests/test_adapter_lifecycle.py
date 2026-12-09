"""P09 lanes A/C/E plumbing: immutable base/adapter identity (no activation authority), physical base recompute, candidate verification, measured CPU/RAM/OBS admission,
disk+lease+kill-on-close-job ownership (actual harmless children, owner death, descendants), periodic yield control, a runtime-identity subprocess, and a qualification that is
DERIVED from primary evidence and independent re-reads instead of caller booleans. Stdlib only: no torch, no GPU, no model load. Fixture accounting stores live under the
test's own tmp path; run this file under `adapter_runtime scratch-run` so its temp writes are admitted."""
import json, os, subprocess, sys, time
from pathlib import Path
import pytest

from hive import adapter_learning as AL
from hive import adapter_runtime as AR
from hive import disk_admission as DA
from hive import model_registry as MR
from hive import resource_leases as RL
from hive.executable_skills import ReadOnlyStore
from hive.storage import Store, _start_token

H = "a" * 64
HOLD = "peft:" + "b" * 64
SRC = str(Path(AR.__file__).resolve().parents[1])
PY = sys.executable


def snapshot(tmp_path, weights=b"w" * 4096, template="{{ messages }}", name="snap", tok_cfg=None, gen_cfg=None, config=None):
    snap = tmp_path / name; snap.mkdir()
    (snap / "model.safetensors").write_bytes(weights)
    (snap / "tokenizer.json").write_text("{}"); (snap / "vocab.json").write_text("{}"); (snap / "merges.txt").write_text("")
    (snap / "tokenizer_config.json").write_text(json.dumps(dict(tok_cfg or {}, chat_template=template)))
    (snap / "generation_config.json").write_text(json.dumps(gen_cfg or {"eos_token_id": 1}))
    (snap / "config.json").write_text(json.dumps(config or {"architectures": ["Qwen3ForCausalLM"]}))
    return snap


def adapter(base, payload=b"lora", scope="plumbing_fixture", parent=None):
    files = [{"name": "adapter_model.safetensors", "bytes": len(payload), "sha256": MR.digest(payload.decode())}]
    return MR.adapter_record(base, files, ["q_proj"], 4, 8, {"name": "peft"}, {"id": "fx", "kind": "controlled_plumbing_fixture", "sha256": H}, scope, H, parent)


def real_adapter(base, d, payload=b"lora-bytes"):
    d.mkdir(parents=True, exist_ok=True)
    (d / "adapter_model.safetensors").write_bytes(payload); (d / "adapter_config.json").write_text("{}")
    files = MR.file_entries(d, [p.name for p in d.iterdir()])
    return MR.adapter_record(base, files, ["q_proj"], 4, 8, {"name": "peft"}, {"id": "fx", "kind": "controlled_plumbing_fixture", "sha256": H}, "plumbing_fixture", H)


# ------------------------------------------------------------------------------------------------------------------------------ identity
def test_base_identity_separates_weights_tokenizer_template_and_never_copies(tmp_path):
    base = MR.base_identity(snapshot(tmp_path), "m", {"enable_thinking": False})
    assert MR.is_sha256(base["base_sha256"]) and MR.is_sha256(base["tokenizer_sha256"]) and MR.is_sha256(base["template_sha256"]) and base["id"] == MR.digest({k: v for k, v in base.items() if k != "id"})
    other_template = MR.base_identity(snapshot(tmp_path, template="different", name="s2"), "m", {"enable_thinking": False})
    assert other_template["template_sha256"] != base["template_sha256"] and other_template["base_sha256"] == base["base_sha256"]  # template identity is independent of weights
    assert MR.base_identity(snapshot(tmp_path, name="s3"), "m", {"enable_thinking": True})["template_sha256"] != base["template_sha256"]  # render kwargs are part of the template


def test_full_tokenizer_config_generation_config_and_config_are_in_the_physical_identity(tmp_path):
    base = MR.base_identity(snapshot(tmp_path), "m")
    assert {"tokenizer_config.json", "generation_config.json"} <= {f["name"] for f in base["tokenizer_files"]}
    special = MR.base_identity(snapshot(tmp_path, name="a", tok_cfg={"eos_token": "<x>", "added_tokens_decoder": {"1": "y"}}), "m")  # same template, other special tokens
    assert special["template_sha256"] == base["template_sha256"] and special["tokenizer_sha256"] != base["tokenizer_sha256"] and special["id"] != base["id"]
    assert MR.base_identity(snapshot(tmp_path, name="b", gen_cfg={"eos_token_id": 2}), "m")["tokenizer_sha256"] != base["tokenizer_sha256"]
    cfg = MR.base_identity(snapshot(tmp_path, name="c", config={"architectures": ["Qwen3ForCausalLM"], "rope_theta": 5}), "m")
    assert cfg["config_sha256"] != base["config_sha256"] and cfg["id"] != base["id"] and cfg["base_sha256"] == base["base_sha256"]
    assert MR.validate_binding(AR.make_binding(base, None, H))["base_id"] == base["id"]  # the record id is part of every request pin


def test_verify_base_recomputes_the_physical_snapshot(tmp_path):
    snap = snapshot(tmp_path); base = MR.base_identity(snap, "m", {"enable_thinking": False}, revision="r1")
    assert MR.verify_base(base, snap) == base
    for victim, edit in (("tokenizer.json", lambda p: p.write_text('{"swapped": 1}')), ("tokenizer_config.json", lambda p: p.write_text(json.dumps({"chat_template": "{{ messages }}", "eos_token": "z"}))),
                         ("generation_config.json", lambda p: p.write_text("{}")), ("config.json", lambda p: p.write_text(json.dumps({"architectures": ["X"]}))), ("model.safetensors", lambda p: p.write_bytes(b"x" * 4096))):
        copy = snapshot(tmp_path, name="v-" + victim)
        edit(copy / victim)
        with pytest.raises(ValueError, match="physical base differs"): MR.verify_base(base, copy)
    with pytest.raises(ValueError, match="digest"): MR.verify_base(dict(base, model_id="evil"), snap)


def test_records_are_content_addressed_immutable_and_tamper_evident(tmp_path):
    reg, base = MR.Registry(tmp_path / "reg"), MR.base_identity(snapshot(tmp_path), "m")
    assert reg.put(base) == base["id"] and reg.put(base) == base["id"]  # identical re-put is a no-op
    assert [e["event"] for e in reg.events()] == ["register"]
    forged = dict(base, model_id="evil")
    with pytest.raises(ValueError, match="digest"): reg.put(forged)
    path = reg.records / ("base-" + base["id"] + ".json")
    path.write_bytes(path.read_bytes().replace(b'"model_id":"m"', b'"model_id":"z"'))
    with pytest.raises(ValueError, match="digest"): reg.get(base["id"])


def test_registry_has_no_activation_authority_and_keeps_rejected_and_losing_candidates(tmp_path):
    reg, base = MR.Registry(tmp_path / "reg"), MR.base_identity(snapshot(tmp_path), "m")
    reg.put(base); a, b = adapter(base, b"one"), adapter(base, b"two")
    reg.put(a); reg.put(b)
    assert a["useful_specialist_claim"] is False and a["scope"] == "plumbing_fixture"
    with pytest.raises(ValueError, match="scope"): adapter(base, scope="specialist-ish")
    for gone in ("activate", "restore", "incumbent"): assert not hasattr(reg, gone), gone  # activation is selection_pipeline/checkpoint_manager's, never the registry's
    reg.reject(b["id"], "lost to incumbent", {"cases": 0})
    assert {c["id"]: c["status"] for c in reg.candidates()} == {a["id"]: "candidate", b["id"]: "rejected"}  # nothing was deleted
    assert len(list(reg.records.glob("adapter-*.json"))) == 2 and {e["event"] for e in reg.events()} == {"register", "reject"}


def test_file_entries_reject_path_traversal(tmp_path):
    for bad in ("../x", "a/b", "a\\b", "..", ".", "", "C:x", "x\0y", " x", "x."):
        with pytest.raises(ValueError, match="unsafe"): MR.safe_name(bad)
    base = MR.base_identity(snapshot(tmp_path), "m")
    with pytest.raises(ValueError, match="unsafe"): MR.adapter_record(base, [{"name": "../escape", "bytes": 1, "sha256": H}], ["q"], 1, 1, {}, {}, "plumbing_fixture", H)
    with pytest.raises(ValueError, match="unsafe"): MR.file_entries(tmp_path, ["../x"])


def test_verify_candidate_checks_records_binding_and_physical_files(tmp_path):
    snap = snapshot(tmp_path); base = MR.base_identity(snap, "m", {"enable_thinking": False})
    adir = tmp_path / "ad"; a = real_adapter(base, adir)
    bind = AR.make_binding(base, a, H)
    good = AL.candidate_record(base, a, bind, {"plumbing_complete": False}, base_path=snap, adapter_path=adir)
    assert good["kind"] == "model_adapter" and good["base"] == base and good["adapter"] == a and good["promotable"] is False and good["binding"]["base_id"] == base["id"]
    assert MR.verify_candidate(good) == {"base_id": base["id"], "adapter_id": a["id"]}
    only = AL.candidate_record(base, None, AR.make_binding(base, None, H), None, base_path=snap)  # a base-only incumbent candidate is possible
    assert MR.verify_candidate(only) == {"base_id": base["id"], "adapter_id": None} and only["adapter_path"] is None and only["id"] == base["id"]
    def bad(rec, match, physical=True):
        with pytest.raises(ValueError, match=match): MR.verify_candidate(rec, physical)
    bad(dict(good, binding=dict(bind, base_id="9" * 64)), "base record")
    bad(dict(good, binding=dict(bind, adapter_sha256="9" * 64)), "adapter record")
    bad(dict(good, base=dict(base, model_id="evil")), "digest")
    bad(dict(good, adapter=dict(a, rank=99)), "digest")
    bad(dict(only, binding=bind), "base-only")
    bad(dict(good, adapter_path=None), "adapter_path")
    bad(dict(good, base_path=None), "base_path")
    (adir / "adapter_model.safetensors").write_bytes(b"tampered")
    bad(good, "adapter file bytes")
    (adir / "adapter_model.safetensors").write_bytes(b"lora-bytes")
    (adir / "extra.bin").write_bytes(b"x")
    bad(good, "files differ")                                    # EXACTLY the record's files, nothing more
    (adir / "extra.bin").unlink()
    (snap / "tokenizer.json").write_text('{"swapped": 1}')
    bad(good, "physical base differs")
    assert MR.verify_candidate(good, physical=False)["adapter_id"] == a["id"]  # structure alone still holds; paths are locators, records are the authority
    traversal = dict(a, files=[dict(a["files"][0], name="../x")]); traversal["id"] = MR.digest({k: v for k, v in traversal.items() if k != "id"})
    bad(dict(good, adapter=traversal, binding=AR.make_binding(base, traversal, H), id=traversal["id"]), "unsafe", physical=False)


# ------------------------------------------------------------------------------------------------------------------------------ admission
def test_cpu_plan_uses_measured_cpu_ram_and_keeps_the_obs_refusal():
    ok = {"obs_running": False, "ram_available_mib": 11000, "cpu_logical": 16, "cpu_busy": 0.83}
    plan = AR.cpu_plan(ok, 4300, 4, 2048)
    assert plan["threads"] == 2 and plan["priority"] == "below_normal" and plan["idle_cores"] == pytest.approx(2.72)
    with pytest.raises(AR.Refused, match="OBS"): AR.cpu_plan(dict(ok, obs_running=True), 4300)
    with pytest.raises(AR.Refused, match="RAM") as ram: AR.cpu_plan(dict(ok, ram_available_mib=6000), 4300, 4, 2048)
    assert ram.value.wake["wake"] == "ram_available_mib >= 6348"
    with pytest.raises(AR.Refused, match="idle CPU") as cpu: AR.cpu_plan(dict(ok, cpu_busy=0.95), 4300)
    assert "idle logical cores" in cpu.value.wake["wake"]
    assert AR.cpu_plan(dict(ok, cpu_busy=0.1), 4300, 4, 2048)["threads"] == 4  # never above the requested bound


def test_host_sample_uses_the_shared_cpu_sampler_and_does_not_claim_a_stale_gpu_string():
    s = AR.host_sample(0.05)
    assert {"cpu_logical", "cpu_idle_cores", "cpu_busy", "ram_available_mib", "obs_running", "gpu_observed"} <= set(s)
    assert "CUDA_VISIBLE_DEVICES=-1" in s["gpu"] and "empty" not in s["gpu"] and AR.CHILD_CUDA_VISIBLE == "-1"
    assert isinstance(s["gpu_observed"].get("used_mib"), int) or "error" in s["gpu_observed"]  # an observation or an explicit error, never silence


def demands(path): return AR._demands(path)


def test_operation_needs_the_exact_peft_hold_and_books_disk_lease_job_in_one_owner(tmp_path):
    store, root = tmp_path / "st", tmp_path / "run"
    for bad in (None, "peft:short", "gpt:" + "b" * 64, "b" * 64):
        with pytest.raises(ValueError, match="hold_model"): AR.Operation("p09-bad", demands(root), 600, store, hold_model=bad)
    with AR.Operation("p09-test", demands(root), 600, store, hold_model=HOLD, physical_demand={"device": "cpu", "ram_mib": 64, "cpu_threads": 1}) as op:
        assert op.disk["rid"].startswith("df-") and op.lease["category"] == "local_training" and op.lease["pid"] == os.getpid()
        assert op.lease["occupancy"] == "until_completion" and op.lease["occupancy_model"] == HOLD and op.lease["physical_demand"]["device"] == "cpu"
        with pytest.raises(RL.Refused) as slot:  # one CPU workload at a time: a second operation is refused by the slot
            AR.Operation("p09-second", demands(tmp_path / "other"), 600, store, hold_model=HOLD, physical_demand={"device": "cpu", "ram_mib": 64, "cpu_threads": 1}).__enter__()
        assert not isinstance(slot.value, DA.DiskRefused)
        with pytest.raises(DA.DiskRefused, match="overlaps"):
            DA.reserve(store, "p09-overlap", [{"path": str(root / "out"), "bytes": 1024, "kind": "output"}])
        op.close("ok")
    again = AR.Operation("p09-test-2", demands(root), 600, store, hold_model=HOLD).__enter__()  # holds were released: the same paths admit again
    again.close("ok")


def test_operation_refuses_disk_before_any_lease(tmp_path, monkeypatch):
    store, root = tmp_path / "st", tmp_path / "run"
    with monkeypatch.context() as low:
        low.setattr(DA, "free_bytes", lambda p: 1024)  # far below the reserve floor
        with pytest.raises(DA.DiskRefused) as e: AR.Operation("p09-low", demands(root), 600, store, hold_model=HOLD).__enter__()
    assert e.value.wake and e.value.wake["need_free_bytes"] > 1024
    assert not root.exists()  # a refusal writes nothing


def test_unknown_outcome_keeps_the_physical_slot_and_the_uncertain_disk_hold(tmp_path):
    store, root = tmp_path / "st", tmp_path / "run"
    op = AR.Operation("p09-unknown", demands(root), 600, store, hold_model=HOLD).__enter__()
    op.close("unknown")
    s = RL.status(store)
    assert op.lease["rid"] in s["physical_holds"]  # held, not freed by 'unknown'
    with pytest.raises(RL.Refused) as slot:  # a second operation on ANOTHER path is refused by the slot (lease), not by the disk
        AR.Operation("p09-other", demands(tmp_path / "other"), 600, store, hold_model=HOLD).__enter__()
    assert not isinstance(slot.value, DA.DiskRefused)
    with pytest.raises(DA.DiskRefused, match="uncertain"): AR.Operation("p09-unknown", demands(root), 600, store, hold_model=HOLD).__enter__()  # a possibly-live child keeps its bytes held
    ro = ReadOnlyStore(store)
    try: assert ro.get(RL.FX.LEASE + op.lease["rid"])["state"] == "UNKNOWN" and ro.get(DA.REC + op.disk["rid"])["state"] == "UNCERTAIN"
    finally: ro.close()


def test_unconfirmed_child_exit_turns_any_outcome_into_unknown_and_holds_everything(tmp_path, monkeypatch):
    store, root = tmp_path / "st", tmp_path / "run"
    op = AR.Operation("p09-unconfirmed", demands(root), 600, store, hold_model=HOLD).__enter__()
    monkeypatch.setattr(op.job, "confirm_exited", lambda timeout=60: False)  # a child that cannot be confirmed gone
    op.close("ok")
    assert op.lease["rid"] in RL.status(store)["physical_holds"]
    ro = ReadOnlyStore(store)
    try: assert ro.get(DA.REC + op.disk["rid"])["state"] == "UNCERTAIN" and ro.get(RL.FX.LEASE + op.lease["rid"])["state"] == "UNKNOWN"
    finally: ro.close()


def test_timeout_outcome_with_confirmed_exits_settles_instead_of_holding_forever(tmp_path):
    store, root = tmp_path / "st", tmp_path / "run"
    op = AR.Operation("p09-timeout", demands(root), 600, store, hold_model=HOLD).__enter__()
    op.close("timeout")
    assert RL.status(store)["physical_holds"] == []
    ro = ReadOnlyStore(store)
    try: assert ro.get(DA.REC + op.disk["rid"])["state"] == "RELEASED" and ro.get(DA.REC + op.disk["rid"])["outcome"] == "timeout"
    finally: ro.close()


# ------------------------------------------------------------------------------------------------------------------------------ real children: job object
GRAND = ("import subprocess,sys,time\n"
         "g=subprocess.Popen([sys.executable,'-B','-c','import time;time.sleep(120)'])\n"
         "open(sys.argv[1],'w').write(str(g.pid))\n"
         "time.sleep(120)\n")


def gone(pid, token, wait=20):
    end = time.time() + wait
    while time.time() < end:
        if _start_token(pid) != token: return True
        time.sleep(0.2)
    return False


def read_when_present(path, wait=30):
    end = time.time() + wait
    while time.time() < end:
        if path.exists() and path.read_text().strip(): return path.read_text().strip()
        time.sleep(0.1)
    raise AssertionError("child never wrote " + str(path))


def test_job_confines_child_and_grandchild_and_kill_takes_both(tmp_path):
    job = AR.ChildJob(tmp_path / "ev.jsonl")
    marker = tmp_path / "grand.pid"
    p, _ = job.start([PY, "-B", "-c", GRAND, str(marker)], dict(os.environ, PYTHONDONTWRITEBYTECODE="1"), None, "harmless")
    gpid = int(read_when_present(marker)); gtoken = _start_token(gpid)
    assert p.poll() is None and gtoken is not None
    rec = job.records()[0]
    assert rec["job_assigned_before_resume"] is True and rec["resumed"] is True and rec["pid"] == p.pid and rec["start_token"] == _start_token(p.pid)
    ev = [json.loads(l) for l in (tmp_path / "ev.jsonl").read_text().splitlines()]
    assert ev[0]["event"] == "assigned" and (ev[0]["pid"], ev[0]["start_token"]) == (p.pid, rec["start_token"])  # identity logged before the child ran
    assert job.confirm_exited() is True and job.records()[0]["exit_code"] is not None
    assert gone(gpid, gtoken), "the grandchild escaped the job"
    with pytest.raises(OSError, match="closed"): job.start([PY, "-B", "-c", "pass"], dict(os.environ), None, "late")


def test_assignment_failure_means_the_child_never_ran(tmp_path):
    job = AR.ChildJob(tmp_path / "ev.jsonl")
    ran = tmp_path / "ran.txt"
    job._assign = lambda p: 0  # the OS refuses the assignment
    with pytest.raises(OSError, match="never ran"): job.start([PY, "-B", "-c", f"open({str(ran)!r},'w').write('x')"], dict(os.environ), None, "harmless")
    time.sleep(1.5)
    assert not ran.exists()  # created suspended and killed before it executed one instruction
    assert [json.loads(l)["event"] for l in (tmp_path / "ev.jsonl").read_text().splitlines()] == ["refused"]
    assert job.records() == [] and job.confirm_exited() is True


def test_owner_death_kills_children_and_descendants_but_keeps_the_slot_and_bytes_held(tmp_path):
    store, root, marker, ready = tmp_path / "st", tmp_path / "run", tmp_path / "grand.pid", tmp_path / "owner.json"
    code = ("import os,sys,json,time\nsys.path.insert(0,%r)\nfrom hive import adapter_runtime as AR\n"
            "op=AR.Operation('p09-owner-death',AR._demands(%r),600,%r,hold_model=%r,evidence_path=%r).__enter__()\n"
            "p,_=op.job.start([sys.executable,'-B','-c',%r,%r],dict(os.environ),None,'harmless')\n"
            "open(%r,'w').write(json.dumps({'child':p.pid,'disk':op.disk['rid'],'lease':op.lease['rid']}))\ntime.sleep(300)\n"
            % (SRC, str(root), str(store), HOLD, str(tmp_path / "ev.jsonl"), GRAND, str(marker), str(ready)))
    owner = subprocess.Popen([PY, "-B", "-X", "utf8", "-c", code], env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", HIVE_RESOURCE_FIXTURE="1"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        info = json.loads(read_when_present(ready)); gpid = int(read_when_present(marker))
        ctoken, gtoken = _start_token(info["child"]), _start_token(gpid)
        assert ctoken and gtoken
        owner.kill(); owner.wait(30)  # owner death with the job handle still open in the owner
    finally:
        if owner.poll() is None: owner.kill()
    assert gone(info["child"], ctoken) and gone(gpid, gtoken), "owner death left a child or descendant running"
    s = RL.status(store)  # reconcile: owner dead (pid + token) -> UNKNOWN
    assert info["lease"] in s["physical_holds"]
    with pytest.raises(RL.Refused) as slot: AR.Operation("p09-after-death", demands(tmp_path / "other"), 600, store, hold_model=HOLD).__enter__()
    assert not isinstance(slot.value, DA.DiskRefused)
    ro = ReadOnlyStore(store)
    try:
        assert ro.get(RL.FX.LEASE + info["lease"])["state"] == "UNKNOWN" and DA._state(ro.get(DA.REC + info["disk"]), time.time()) == "UNCERTAIN"
    finally: ro.close()
    ev = [json.loads(l) for l in (tmp_path / "ev.jsonl").read_text().splitlines()]
    assert ev[0]["pid"] == info["child"] and ev[0]["role"] == "harmless" and ev[0]["start_token"] == ctoken  # child identity survives the owner on the operation's evidence file


def test_scratch_run_admits_runs_in_a_job_and_releases_only_after_exit(tmp_path):
    store = tmp_path / "st"; marker = tmp_path / "g.pid"; path = tmp_path / "scratch"
    code = "import subprocess,sys;g=subprocess.Popen([sys.executable,'-B','-c','import time;time.sleep(120)']);open(sys.argv[1],'w').write(str(g.pid))"  # orphan grandchild outlives the command
    assert AR.scratch_run("p09-scratch", path, 8, [PY, "-B", "-c", code, str(marker)], store_root=store) == 0
    gpid = int(marker.read_text())
    end = time.time() + 20
    while _start_token(gpid) is not None and time.time() < end: time.sleep(0.2)
    assert _start_token(gpid) is None, "an orphan outlived the scratch run's job"
    assert AR.scratch_run("p09-scratch-fail", tmp_path / "s2", 8, [PY, "-B", "-c", "import sys;sys.exit(3)"], store_root=store) == 3
    ro = ReadOnlyStore(store)
    try:
        recs = [ro.get(DA.REC + rid) for rid in ro.get(DA.IDX)]
        assert [(r["op_key"], r["state"], r["outcome"]) for r in recs] == [("p09-scratch", "RELEASED", "ok"), ("p09-scratch-fail", "RELEASED", "error")]
    finally: ro.close()


def test_scratch_run_that_cannot_confirm_exit_leaves_the_disk_uncertain(tmp_path, monkeypatch):
    store = tmp_path / "st"
    monkeypatch.setattr(AR.ChildJob, "confirm_exited", lambda self, timeout=60: False)
    AR.scratch_run("p09-scratch-unsure", tmp_path / "s", 8, [PY, "-B", "-c", "pass"], store_root=store)
    ro = ReadOnlyStore(store)
    try: assert [ro.get(DA.REC + r)["state"] for r in ro.get(DA.IDX)] == ["UNCERTAIN"]
    finally: ro.close()


# ------------------------------------------------------------------------------------------------------------------------------ yield control
def test_yield_monitor_trips_on_obs_ram_or_an_unmeasurable_host_and_never_claims_absence(tmp_path):
    flag, killed = tmp_path / "yield.flag", []
    box = {"obs_running": False, "ram_available_mib": 9000}
    m = AR.YieldMonitor(flag, 2048, 0.05, sampler=lambda: dict(box), on_yield=killed.append).start()
    time.sleep(0.3); assert not flag.exists() and not killed and m.samples >= 2
    box["obs_running"] = True
    end = time.time() + 5
    while not killed and time.time() < end: time.sleep(0.05)
    rep = m.stop()
    assert killed == ["obs_running"] and flag.exists() and json.loads(flag.read_text())["reason"] == "obs_running" and rep["monitor"] == "active" and rep["triggered"]["reason"] == "obs_running"
    low = AR.YieldMonitor(tmp_path / "f2", 2048, 60, sampler=lambda: {"obs_running": False, "ram_available_mib": 1000}).start()
    assert low.triggered and "below floor" in low.triggered["reason"] and (tmp_path / "f2").exists(); low.stop()
    def boom(): raise OSError("tasklist missing")
    broken = AR.YieldMonitor(tmp_path / "f3", 2048, 60, sampler=boom).start()  # unmeasurable: fail CLOSED, record the failure
    assert broken.triggered["reason"].startswith("monitor_failed") and broken.failures == 1 and broken.stop()["monitor"] == "absent"  # zero good samples: never reported as an active monitor
    assert AR.YieldMonitor(tmp_path / "f4", 2048).stop()["monitor"] == "absent"  # never started


def test_quick_sample_measures_ram_and_obs_for_real():
    q = AR.quick_sample()
    assert q["ram_available_mib"] > 0 and isinstance(q["obs_running"], bool)


# ------------------------------------------------------------------------------------------------------------------------------ runtime identity command
def test_identity_command_runs_in_the_pinned_env_without_torch_cuda_or_a_model(tmp_path):
    if not Path(AR.SOUP_PYTHON).is_file(): pytest.skip("pinned training interpreter is not installed")
    ident = AR.run_identity(timeout=90)
    assert "error" not in ident, ident
    assert MR.is_sha256(ident["sha256"]) and ident["device"] == "cpu" and ident["packages"]["torch"] and ident["packages"]["peft"] and ident["python_path"] == AR.SOUP_PYTHON
    assert ident["engine_sha256"] == MR.sha256_file(AR.__file__)
    out = subprocess.run([PY, "-B", "-X", "utf8", "-I", AR.__file__, "identity"], capture_output=True, text=True, timeout=60, env=dict(os.environ, CUDA_VISIBLE_DEVICES="-1", PYTHONDONTWRITEBYTECODE="1"))
    assert out.returncode == 0 and json.loads(out.stdout)["engine_sha256"] == ident["engine_sha256"]
    probe = subprocess.run([PY, "-B", "-X", "utf8", "-I", "-c", f"import sys;sys.argv=['x','identity'];sys.path.insert(0,{SRC!r});from hive import adapter_runtime as A;A.runtime_identity();print('torch' in sys.modules)"],
                           capture_output=True, text=True, timeout=60)
    assert probe.stdout.strip() == "False"  # the identity code path never imports torch (so it cannot initialize CUDA)


def test_run_identity_reports_errors_instead_of_raising(tmp_path):
    assert "missing" in AR.run_identity(str(tmp_path / "nope.exe"))["error"]


# ------------------------------------------------------------------------------------------------------------------------------ adapter-plan repair (F5)
def test_adapter_plan_persist_reads_the_pinned_training_env_and_keeps_data_blockers(tmp_path, monkeypatch):
    from hive import discovery as D
    ident = {"python": "3.12.10", "packages": {"torch": "2.9.0", "transformers": "5.17.0", "peft": "0.20.0", "safetensors": "0.8.0", "accelerate": "1.15.0", "numpy": "2.5.2"}, "device": "cpu", "dtype": "float32",
             "engine_sha256": H, "sha256": H}
    monkeypatch.setattr(AR, "run_identity", lambda *a, **k: ident)
    monkeypatch.setattr(D, "pol", lambda: {"model": {"file": "x.gguf"}})
    monkeypatch.setattr(AL, "bound_hf_base", lambda: {"id": "c" * 64, "model_id": "Qwen/Qwen3-0.6B", "base_sha256": H, "snapshot": "s"})
    s = Store(tmp_path / "st")
    try: res = AL._persist(s, {"schema": 1}, {}, {"g1": "train"}, [])
    finally: s.close()
    assert res["training_packages"] == {"torch": True, "transformers": True, "peft": True, "safetensors": True} and res["training_runtime"] == ident and res["training_executed"] is False
    text = " | ".join(res["blockers"])
    assert "at least three distinct qualified real input groups" in text  # the real data blocker is untouched
    assert "Provision or select" not in text  # the training packages ARE present in the pinned env now
    assert "bound HF PEFT base Qwen/Qwen3-0.6B (base id cccccccccccc)" in text and "serving GGUF is not a PEFT training base" in text  # a known HF path is named, not hard-coded away
    assert "Selection through the gated normal HIVE request path" in text and "Model(stub=True)" in text and "Verify adapter export and selection through the actual serving API" not in text
    monkeypatch.setattr(AR, "run_identity", lambda *a, **k: {"error": "training interpreter missing: x"})
    monkeypatch.setattr(AL, "bound_hf_base", lambda: {"error": "OSError: no snapshot"})
    s = Store(tmp_path / "st2")
    try: res = AL._persist(s, {"schema": 1}, {}, {}, [])
    finally: s.close()
    text = " | ".join(res["blockers"])
    assert res["training_packages"] == {"torch": False, "transformers": False, "peft": False, "safetensors": False} and "identity unavailable (training interpreter missing: x)" in text
    assert "the serving GGUF is not a PEFT training base" in text and "bound HF PEFT base" not in text  # no verified HF base: the original blocker stands


# ------------------------------------------------------------------------------------------------------------------------------ qualification (derived, not trusted)
def build_world(tmp_path, outcome="ok"):
    store = tmp_path / "st"
    snap = snapshot(tmp_path, name="qsnap")
    kwargs = {"enable_thinking": False}
    base = MR.base_identity(snap, "m", kwargs)
    reg = MR.Registry(tmp_path / "registry"); reg.put(base)
    adir = tmp_path / "out" / "train" / "adapter"
    ad = real_adapter(base, adir); reg.put(ad)
    rt = {"python": "3.12.10", "packages": {"torch": "2.9.0", "peft": "0.20.0"}, "device": "cpu", "dtype": "float32", "engine_sha256": MR.sha256_file(AR.__file__)}; rt["sha256"] = MR.digest(rt)
    closing = {}
    with AR.Operation("qual-op", demands(tmp_path), 600, store, hold_model="peft:" + base["id"], evidence_path=tmp_path / "out" / "children.jsonl") as op:
        env = dict(os.environ, CUDA_VISIBLE_DEVICES="-1", PYTHONDONTWRITEBYTECODE="1")
        procs = [op.job.start([PY, "-B", "-c", "pass"], env, subprocess.PIPE, role)[0] for role in ("train", "serve")]
        for p in procs: p.communicate(timeout=60)
        time.sleep(0.05)
        op.close(outcome, finalize=closing.update)  # the SAME hook run_fixture uses: closing carries exited / active_s / outcome from inside close
        children = op.job.records()
    serve_child = next(c for c in children if c["role"] == "serve")
    checks = [{"ok": True, "label": lab, "port": 4242, "owner_pid": serve_child["pid"], "owner_token": serve_child["start_token"], "ready_pid": serve_child["pid"],
               "listeners": [{"addr": "127.0.0.1:4242", "pid": serve_child["pid"], "token": serve_child["start_token"], "chain": [serve_child["pid"]], "owned": True}]} for lab in ("ready", "after_stub_probes")]
    gold = {"id": base["id"], "base_sha256": base["base_sha256"], "tokenizer_sha256": base["tokenizer_sha256"], "template_sha256": base["template_sha256"], "config_sha256": base["config_sha256"]}
    ident = {"base_id": base["id"], "base_sha256": base["base_sha256"], "tokenizer_sha256": base["tokenizer_sha256"], "template_sha256": base["template_sha256"], "config_sha256": base["config_sha256"],
             "runtime_sha256": rt["sha256"], "loaded_template_matches": True, "adapters": {ad["id"]: ad["adapter_sha256"]}, "labels": {"q": None}, "dispatch_label": "hive/q", "runtime": rt}
    def row(tag, which, content):
        return {"tag": tag, "which": which, "status": "ok", "content": content, "usage": {}, "adapter_binding_verified": True, "cache_count_available": False, "hive_cache": None,
                "hive_engine": {"adapter_state_before": "base", "adapter_state_during": ad["id"] if which == "adapter" else "base", "adapter_state_after": "base", "lock_wait_s": 0.0, "wall_s": 0.1}}
    seq = [row("fixture-base-1", "base", "B"), row("fixture-adapter-1", "adapter", "A"), row("fixture-base-2", "base", "B"), row("fixture-adapter-2", "adapter", "A"),
           row("retention-base", "base", "2"), row("retention-adapter", "adapter", "2+2=4")]
    conc = [{"which": w, "content": "A" if w == "adapter" else "B", "state_during": ad["id"] if w == "adapter" else "base", "state_after": "base", "lock_wait_s": 0.0} for w in ("base", "adapter", "adapter", "base")]
    report = {
        "schema": "hive-p09-plumbing-report-v3", "scope": "plumbing_fixture", "useful_specialist_claim": False, "engine": {"sha256": rt["engine_sha256"]},
        "closing": dict(closing), "finalized_before_release": True, "children_exited": True, "failure": None,
        "paths": {"snapshot": str(snap), "registry": str(tmp_path / "registry"), "adapter_dir": str(adir), "children_evidence": str(tmp_path / "out" / "children.jsonl")}, "registry_root": str(tmp_path / "registry"),
        "admission": {"disk_rid": op.disk["rid"], "lease_rid": op.lease["rid"], "owner_pid": os.getpid(), "owner_token": _start_token(os.getpid()), "hold_model": op.hold_model},
        "children": children, "yield_control": {"monitor": "active", "samples": 3, "failures": 0, "triggered": None, "interval_s": 5.0, "ram_floor_mib": 2048},
        "sample": {"gpu_observed": {"used_mib": 12914}}, "sample_after": {"gpu_observed": {"used_mib": 12920}, "taken_after": "all children exited"},
        "stages": {"base_identity": gold, "adapter": {"id": ad["id"], "adapter_sha256": ad["adapter_sha256"]},
                   "train": {"result": {"status": "criterion_met", "steps": [{"loss_before_update": 2.0, "loss_after_update": 1.0, "grad_norm": 1.5, "update_l2": 0.5}], "step_count": 1, "adapter_files": ad["files"], "adapter_sha256": ad["adapter_sha256"],
                                        "saved_tensors_equal_live": True, "lora_B_tensors_changed": 4, "lora_tensors_changed": 8, "total_param_delta_l2": 1.2, "trainable_params": 100,
                                        "base_state_digest_before": H, "base_state_digest_after": H, "cuda_available": False, "runtime": rt}},
                   "serve": {"port": 4242, "listener_checks": checks, "identity_after": {"identity": ident, "state": "base", "layers": {"lora_layers": 8, "enabled": 0}, "poisoned": None}},
                   "probes": {"bindings": {"base": AR.make_binding(base, None, rt["sha256"]), "adapter": AR.make_binding(base, ad, rt["sha256"])}, "models": {"data": [{"id": "q"}, {"id": "hive/q"}]},
                              "sequential": seq, "dispatch": [row("dispatch-adapter", "adapter", "A"), row("dispatch-base", "base", "B")], "target_logprob": {"adapter": -0.3, "base": -34.0},
                              "concurrent": {"results": conc}, "refusals_http": dict(AL.EXPECTED_REFUSALS),
                              "fault": {"http": 500, "engine": {"reset_to_base": True, "adapter_state_after": "base"}, "after_fault_content": "B", "after_fault_engine": {"adapter_state_during": "base"}}}}}
    return report, store, snap, adir


def stage_map(report, store, **kw): return AL.qualify_plumbing(report, store_root=store, **kw)


def test_derived_qualification_passes_a_consistent_world_and_keeps_specialist_stages_open(tmp_path):
    report, store, *_ = build_world(tmp_path)
    q = stage_map(report, store)
    assert q["plumbing_complete"] is True, q["failures"]
    assert q["useful_specialist_claim"] is False and set(q["specialist_stages"].values()) == {"OPEN"} and set(q["specialist_stages"]) == set(AL.SPECIALIST_STAGES)
    assert q["details"] == {"gpu_used_mib_before": 12914, "gpu_used_mib_after": 12920, "gated_stage_recorded_not_judged_here": False}
    assert q["schema"] == "hive-p09-plumbing-qualification-v3"


def test_the_forged_boolean_report_the_reviewer_reproduced_no_longer_qualifies(tmp_path):
    forged = {"children_exited": True, "stages": {"base_identity": {"base_sha256": "not-a-hash"}, "train": {"result": {"step_count": 1, "steps": [{"update_l2": 0.1}], "adapter_files": [{"name": "a"}], "saved_tensors_equal_live": True,
              "lora_B_tensors_changed": 1, "base_weights_unchanged": True}}, "probes": {"sequential": [{"tag": "fixture-base-1", "status": "ok", "adapter_binding_verified": True}], "effective_logit_change": True,
              "served_text_differs_base_vs_adapter": True, "base_restored_equal": True, "concurrent": {"all_match_sequential": True, "adapter_state_after": ["base"]}, "refusals_http": {"one": 400},
              "fault": {"reset_to_base": True, "next_base_request_equals_earlier_base": True}, "registry": {"incumbent_after_restore": None, "candidates": [{"id": "x"}]}}}}
    q = AL.qualify_plumbing(forged, store_root=tmp_path / "none")
    assert q["plumbing_complete"] is False
    assert q["plumbing_stages"]["base_identity"] is False and q["plumbing_stages"]["mismatch_refused"] is False and q["plumbing_stages"]["resources_released_after_exit"] is False
    assert AL.qualify_plumbing({})["plumbing_complete"] is False and AL.qualify_plumbing(None)["plumbing_complete"] is False


@pytest.mark.parametrize("stage,mutate", [
    ("base_identity", lambda r, c: r["stages"]["base_identity"].update(base_sha256="not-a-hash")),
    ("base_identity", lambda r, c: r["stages"]["serve"]["identity_after"]["identity"].update(base_id="9" * 64)),
    ("adapter_artifact", lambda r, c: r["stages"]["serve"]["identity_after"]["identity"]["adapters"].update({r["stages"]["adapter"]["id"]: "0" * 64})),
    ("optimizer_update", lambda r, c: r["stages"]["train"]["result"]["steps"][0].update(update_l2=0.0)),
    ("parameters_changed", lambda r, c: r["stages"]["train"]["result"].update(lora_B_tensors_changed=0)),
    ("base_weights_untouched", lambda r, c: r["stages"]["train"]["result"].update(base_state_digest_after="1" * 64)),
    ("served_runtime_matches_train", lambda r, c: r["stages"]["serve"]["identity_after"]["identity"].update(runtime_sha256="5" * 64)),
    ("served_binding_verified", lambda r, c: r["stages"]["probes"]["sequential"][0].update(adapter_binding_verified=False)),
    ("served_binding_verified", lambda r, c: r["stages"]["probes"]["bindings"]["adapter"].update(base_id="8" * 64)),
    ("served_binding_verified", lambda r, c: r["stages"]["probes"]["sequential"][1]["hive_engine"].update(adapter_state_during="base")),
    ("served_text_change", lambda r, c: r["stages"]["probes"]["sequential"][1].update(content="B")),
    ("base_restored", lambda r, c: r["stages"]["probes"]["sequential"][2].update(content="drifted")),
    ("adapter_repeatable", lambda r, c: r["stages"]["probes"]["sequential"][3].update(content="other")),
    ("served_logit_change", lambda r, c: r["stages"]["probes"]["target_logprob"].update(adapter=-99.0)),
    ("dispatch_label_serves_exact_pins", lambda r, c: r["stages"]["probes"]["dispatch"][0].update(content="not the adapter")),
    ("dispatch_label_serves_exact_pins", lambda r, c: r["stages"]["probes"]["models"].update(data=[{"id": "q"}])),
    ("request_isolation", lambda r, c: r["stages"]["probes"]["concurrent"]["results"][1].update(content="B")),
    ("request_isolation", lambda r, c: r["stages"]["probes"]["concurrent"]["results"][0].update(state_after="aXYZ")),
    ("mismatch_refused", lambda r, c: r["stages"]["probes"]["refusals_http"].pop("wrong_runtime")),
    ("mismatch_refused", lambda r, c: r["stages"]["probes"]["refusals_http"].update(wrong_base=200)),
    ("mismatch_refused", lambda r, c: r["stages"]["probes"]["refusals_http"].update(extra=409)),
    ("failure_resets_to_base", lambda r, c: r["stages"]["probes"]["fault"].update(after_fault_content="A")),
    ("failure_resets_to_base", lambda r, c: r["stages"]["serve"]["identity_after"].update(poisoned="x")),
    ("lora_disabled_physically", lambda r, c: r["stages"]["serve"]["identity_after"]["layers"].update(enabled=2)),
    ("lora_disabled_physically", lambda r, c: r["stages"]["serve"]["identity_after"]["layers"].update(lora_layers=0)),
    ("children_job_confined_and_gone", lambda r, c: r["children"][0].update(job_assigned_before_resume=False)),
    ("children_job_confined_and_gone", lambda r, c: r["children"][0].update(env_CUDA_VISIBLE_DEVICES="0")),
    ("children_job_confined_and_gone", lambda r, c: r["children"][0].update(pid=os.getpid(), start_token=_start_token(os.getpid()))),  # a still-live process is not "gone"
    ("children_job_confined_and_gone", lambda r, c: r["children"].pop()),
    ("yield_monitor_observed", lambda r, c: r["yield_control"].update(samples=0, monitor="absent")),
    ("yield_monitor_observed", lambda r, c: r["yield_control"].update(failures=1)),
    ("gpu_sample_before_and_after", lambda r, c: r["sample_after"].update(gpu_observed={"error": "nvidia-smi missing"})),
    ("report_schema_current", lambda r, c: r.update(schema="hive-p09-plumbing-report-v2")),
    # B3: only a criterion-met training qualifies, whatever the probes say
    ("optimizer_update", lambda r, c: r["stages"]["train"]["result"].update(status="lease_deadline")),
    ("optimizer_update", lambda r, c: r["stages"]["train"]["result"].update(status="diverged")),
    ("optimizer_update", lambda r, c: r["stages"]["train"]["result"].update(status="guard_reached")),
    ("optimizer_update", lambda r, c: r["stages"]["train"]["result"]["steps"][0].update(loss_after_update=float("nan"))),
    # B1: the report was finalized inside close with the SAME active_s the canonical lease settled
    ("resources_released_after_exit", lambda r, c: r["closing"].update(active_s=r["closing"]["active_s"] + 1)),
    ("report_finalized_before_release", lambda r, c: r.update(finalized_before_release=False)),
    ("report_finalized_before_release", lambda r, c: r["closing"].update(exited=False)),
    ("report_finalized_before_release", lambda r, c: r["closing"].update(outcome="error")),
    ("report_finalized_before_release", lambda r, c: r["closing"].update(joined_error="foreign child")),
    ("report_finalized_before_release", lambda r, c: r.update(failure={"type": "RuntimeError"})),
    ("report_finalized_before_release", lambda r, c: r.pop("closing")),
    # S5: every listener on the fixed port must be proven to be this run's own server
    ("server_listener_owned", lambda r, c: r["stages"]["serve"]["listener_checks"][0].update(ok=False)),
    ("server_listener_owned", lambda r, c: r["stages"]["serve"]["listener_checks"][1]["listeners"].append({"addr": "0.0.0.0:4242", "pid": 99, "token": "1", "chain": [99], "owned": False})),
    ("server_listener_owned", lambda r, c: r["stages"]["serve"]["listener_checks"][0].update(owner_pid=1)),
    ("server_listener_owned", lambda r, c: r["stages"]["serve"]["listener_checks"][0].update(ready_pid=12345)),
    ("server_listener_owned", lambda r, c: r["stages"]["serve"].update(listener_checks=[r["stages"]["serve"]["listener_checks"][0]])),
    ("server_listener_owned", lambda r, c: r["stages"]["serve"].update(port=1)),
    ("engine_matches_current_source", lambda r, c: r["engine"].update(sha256="6" * 64)),
    ("resources_released_after_exit", lambda r, c: r["admission"].update(owner_token="1")),
    ("resources_released_after_exit", lambda r, c: r["admission"].update(hold_model="peft:" + "9" * 64)),
])
def test_each_stage_flips_when_its_primary_evidence_is_wrong(tmp_path, stage, mutate):
    report, store, *_ = build_world(tmp_path)
    mutate(report, None)
    q = stage_map(report, store)
    assert q["plumbing_stages"][stage] is False and q["plumbing_complete"] is False, (stage, q["failures"])


def test_qualification_re_reads_disk_registry_and_canonical_records(tmp_path):
    report, store, snap, adir = build_world(tmp_path)
    (adir / "adapter_model.safetensors").write_bytes(b"tampered after the run")
    q = stage_map(report, store); assert q["plumbing_stages"]["adapter_artifact"] is False
    (adir / "adapter_model.safetensors").write_bytes(b"lora-bytes")
    assert stage_map(report, store)["plumbing_complete"] is True
    (snap / "tokenizer.json").write_text('{"swapped": 1}')
    assert stage_map(report, store)["plumbing_stages"]["base_physical_recomputed"] is False
    (snap / "tokenizer.json").write_text("{}")
    reg = MR.Registry(report["registry_root"])
    reg.event("activate", "x")  # anything but register/reject in the log means somebody ran an activation system here
    assert stage_map(report, store)["plumbing_stages"]["candidate_registered_unactivated"] is False


def test_unknown_outcome_run_does_not_qualify_resources(tmp_path):
    report, store, *_ = build_world(tmp_path, outcome="unknown")
    q = stage_map(report, store)
    assert q["plumbing_stages"]["resources_released_after_exit"] is False and q["plumbing_complete"] is False  # canonical lease is UNKNOWN / disk UNCERTAIN, whatever the report says


def test_candidate_record_is_never_promotable_and_manifest_reuses_the_existing_contract(tmp_path):
    base = MR.base_identity(snapshot(tmp_path), "m"); a = adapter(base)
    manifest = AL.manifest_from_records(base, a)
    assert manifest["adapter_format"] == "peft-lora" and manifest["target_modules"] == ["q_proj"]
    cand = AL.candidate_record(base, a, AR.make_binding(base, a, H), {"plumbing_complete": False})
    assert cand["kind"] == "model_adapter" and cand["promotable"] is False and cand["useful_specialist_claim"] is False
    assert cand["incumbent"] == {"kind": "base", "base_id": base["id"], "adapter_id": None} and cand["base_path"] is None and cand["adapter_path"] is None
    with pytest.raises(ValueError): AL.validate_manifest({"base_sha256": "x"})
    with pytest.raises(ValueError): AL.candidate_record(base, a, dict(AR.make_binding(base, a, H), base_id="9" * 64), None)


# ============================================================================================================================== final fixes: close ordering, leases, joined children
CPU = {"device": "cpu", "ram_mib": 64, "cpu_threads": 1}
ZERO_CPU = {"device": "cpu", "ram_mib": 0, "cpu_threads": 0}


def canon(store, op):
    ro = ReadOnlyStore(store)
    try: return ro.get(RL.FX.LEASE + op.lease["rid"]), ro.get(DA.REC + op.disk["rid"])
    finally: ro.close()


def cpu_op(store, root, key):
    return AR.Operation(key, demands(root), 600, store, hold_model=HOLD, physical_demand=CPU).__enter__()


def test_close_finalizes_the_report_while_everything_is_held_then_settles_that_exact_active_s(tmp_path):
    store, root = tmp_path / "st", tmp_path / "run"
    op, seen, calls = cpu_op(store, root, "p09-order"), {}, []
    def finalize(closing):
        lease, disk = canon(store, op)
        seen.update(closing=closing, lease=lease["state"], disk=disk["state"])
        AR._atomic_write_json(root / "out" / "report.json", {"closing": closing})
        seen["leftovers"] = [p.name for p in (root / "out").iterdir() if p.suffix == ".tmp"]
        calls.append(1)
    returned = op.close("ok", finalize)
    assert seen["lease"] == "RESERVED" and seen["disk"] == "RESERVED" and seen["closing"]["exited"] is True and seen["closing"]["outcome"] == "ok" and seen["leftovers"] == []
    lease, disk = canon(store, op)
    assert lease["state"] == "SETTLED" and lease["outcome"] == "ok" and disk["state"] == "RELEASED" and disk["outcome"] == "ok"
    assert lease["settled_usage"]["active_s"] == seen["closing"]["active_s"] == returned == op.active_s  # the settled time IS the one in the report
    text = (root / "out" / "report.json").read_text()
    assert json.loads(text)["closing"]["active_s"] == returned and "SETTLED" not in text and "RELEASED" not in text  # a report cannot claim post-close states
    assert op.close("ok", finalize) == returned and calls == [1]  # runs once


def test_a_failing_finalizer_still_settles_error_releases_the_disk_and_is_reraised_after(tmp_path):
    store, root = tmp_path / "st", tmp_path / "run"
    op = cpu_op(store, root, "p09-fin-fail")
    def boom(closing): raise OSError("report volume full")
    with pytest.raises(OSError, match="volume full"): op.close("ok", boom)
    lease, disk = canon(store, op)
    assert lease["state"] == "SETTLED" and lease["outcome"] == "error" and disk["state"] == "RELEASED" and disk["outcome"] == "error"
    assert RL.status(store)["physical_holds"] == []  # no stranded slot or bytes
    again = cpu_op(store, root, "p09-fin-fail-2"); again.close("ok")  # the same paths and the CPU slot admit again


def test_a_failing_finalizer_never_turns_an_unconfirmed_exit_into_a_release(tmp_path, monkeypatch):
    store, root = tmp_path / "st", tmp_path / "run"
    op, got = cpu_op(store, root, "p09-fin-unsure"), {}
    monkeypatch.setattr(op.job, "confirm_exited", lambda timeout=60: False)
    def boom(closing): got.update(closing); raise OSError("nope")
    with pytest.raises(OSError): op.close("ok", boom)
    lease, disk = canon(store, op)
    assert got["exited"] is False and got["outcome"] == "unknown"
    assert lease["state"] == "UNKNOWN" and disk["state"] == "UNCERTAIN" and op.lease["rid"] in RL.status(store)["physical_holds"]


def test_a_reused_settled_or_live_same_key_lease_is_refused_and_never_dispatched_on(tmp_path):
    store = tmp_path / "st"
    first = cpu_op(store, tmp_path / "run", "p09-rerun"); first.close("ok")
    before = canon(store, first)[0]["settled_at"]
    with pytest.raises(RL.Refused, match="reused"): AR.Operation("p09-rerun", demands(tmp_path / "run"), 600, store, hold_model=HOLD, physical_demand=CPU).__enter__()  # the expected retry path
    lease, _ = canon(store, first)
    assert lease["state"] == "SETTLED" and lease["settled_at"] == before  # the old lease is untouched
    ro = ReadOnlyStore(store)
    try: recs = [ro.get(DA.REC + rid) for rid in ro.get(DA.IDX)]
    finally: ro.close()
    assert [(r["state"], r["outcome"]) for r in recs] == [("RELEASED", "ok"), ("RELEASED", "error")]  # the second disk hold was released, not leaked
    assert RL.status(store)["physical_holds"] == []
    live = cpu_op(store, tmp_path / "run2", "p09-live")
    with pytest.raises(RL.Refused, match="already holds a live disk reservation"): AR.Operation("p09-live", demands(tmp_path / "run2"), 600, store, hold_model=HOLD, physical_demand=CPU).__enter__()
    lease, disk = canon(store, live)
    assert lease["state"] == "RESERVED" and disk["state"] == "RESERVED"  # a second entry neither joined nor released the live operation
    live.close("ok")


def child_of(op, store, key="p09-joined", settle=None):
    c = RL.reserve(store, key, 100, 50, 60, category="local_inference", hold_model=HOLD, physical_demand=ZERO_CPU, occupancy_parent=op.lease["rid"])
    if settle: RL.settle(store, c["rid"], 100, 50, 5, settle)
    return c


@pytest.mark.parametrize("how", ["timeout", "unknown", None])
def test_joined_children_unknown_or_reserved_are_settled_at_full_charge_before_the_parent(tmp_path, how):
    store = tmp_path / "st"
    op = cpu_op(store, tmp_path / "run", "p09-joined-parent")
    child = child_of(op, store, settle=how)  # None: still RESERVED when the job dies; timeout/unknown: UNKNOWN and holding the slot (G1)
    ro = ReadOnlyStore(store)
    try: assert ro.get(RL.FX.LEASE + child["rid"])["state"] == ("UNKNOWN" if how else "RESERVED")
    finally: ro.close()
    got = {}
    op.close("ok", got.update)
    ro = ReadOnlyStore(store)
    try: c = ro.get(RL.FX.LEASE + child["rid"])
    finally: ro.close()
    assert c["state"] == "SETTLED" and c["outcome"] == "error" and c["settled_usage"] == {"in": 100, "out": 50, "active_s": 60.0}  # the whole reservation, never a guess of less
    assert [x["rid"] for x in op.joined_settled] == [child["rid"]] and got["joined_children"] == op.joined_settled and got["joined_error"] is None
    lease, disk = canon(store, op)
    assert lease["state"] == "SETTLED" and lease["outcome"] == "ok" and disk["state"] == "RELEASED" and disk["outcome"] == "ok" and RL.status(store)["physical_holds"] == []


def test_a_foreign_joined_child_is_never_settled_here_and_holds_the_parent_unknown(tmp_path):
    from hive import operator_runtime as O
    store = tmp_path / "st"
    op = cpu_op(store, tmp_path / "run", "p09-foreign-parent")
    child = child_of(op, store)
    s = Store(store)
    try:
        with O._txn(s):
            l = s.get(RL.FX.LEASE + child["rid"]); s.set(RL.FX.LEASE + child["rid"], dict(l, pid=4, token="1"))  # test-only: make it another owner's request
    finally: s.close()
    got = {}
    op.close("ok", got.update)
    ro = ReadOnlyStore(store)
    try: c = ro.get(RL.FX.LEASE + child["rid"])
    finally: ro.close()
    assert c["state"] in ("RESERVED", "UNKNOWN") and "settled_usage" not in c  # untouched
    lease, disk = canon(store, op)
    assert lease["state"] == "UNKNOWN" and disk["state"] == "UNCERTAIN" and "not this operation's own" in got["joined_error"] and got["outcome"] == "unknown"
    assert op.lease["rid"] in RL.status(store)["physical_holds"] and any("joined settle" in p for p in op.problems)


def test_a_refused_parent_settle_falls_back_to_unknown_instead_of_stranding_or_freeing(tmp_path, monkeypatch):
    store = tmp_path / "st"
    op = cpu_op(store, tmp_path / "run", "p09-parent-refused")
    child_of(op, store)
    monkeypatch.setattr(op, "_settle_joined", lambda: [])  # a joined request the settle step missed: RL.settle refuses a positive parent settle
    op.close("ok")
    lease, disk = canon(store, op)
    assert lease["state"] == "UNKNOWN" and disk["state"] == "UNCERTAIN" and any("parent settle refused" in p for p in op.problems)


# ------------------------------------------------------------------------------------------------------------------------------ trainer stop logic (no torch)
def stepper(box, wall=10.0, greedy=lambda n: "nope", **over):
    def step(n):
        box["now"] += wall
        return dict({"loss_before_update": 2.0, "loss_after_update": 1.0, "grad_norm": 1.0, "update_l2": 0.1, "greedy": greedy(n), "wall_s": wall}, **over)
    return step


def lines(path): return [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines()]


def test_run_steps_stops_at_the_criterion_and_keeps_every_step_on_disk(tmp_path):
    box = {"now": 0.0}
    steps, status = AR.run_steps(stepper(box, greedy=lambda n: "T " if n == 3 else "x"), "T", tmp_path / "t" / "steps.jsonl", max_steps=None, deadline_epoch=10**9, clock=lambda: box["now"])
    assert status == "criterion_met" and [s["step"] for s in steps] == [1, 2, 3] and [r["step"] for r in lines(tmp_path / "t" / "steps.jsonl")] == [1, 2, 3]


def test_no_invented_step_cap_it_runs_past_48_until_the_criterion_and_a_missing_stop_is_refused(tmp_path):
    import inspect
    box = {"now": 0.0}
    steps, status = AR.run_steps(stepper(box, wall=0.01, greedy=lambda n: "T" if n == 61 else "x"), "T", tmp_path / "s.jsonl", max_steps=None, deadline_epoch=10**9, clock=lambda: box["now"])
    assert status == "criterion_met" and len(steps) == 61
    with pytest.raises(ValueError, match="deadline"): AR.run_steps(stepper(box), "T", tmp_path / "n.jsonl", max_steps=None, deadline_epoch=None)
    assert inspect.signature(AR.run_fixture).parameters["max_steps"].default is None and "default=48" not in inspect.getsource(AR.main) and "max_steps=48" not in inspect.getsource(AR)
    assert AR.run_steps(stepper(box), "T", tmp_path / "g.jsonl", max_steps=2)[1] == "guard_reached"  # only an explicit caller guard ends without a criterion


def test_run_steps_stops_before_a_step_that_could_not_finish_inside_the_lease_deadline(tmp_path):
    box = {"now": 0.0}
    steps, status = AR.run_steps(stepper(box, wall=10.0), "T", tmp_path / "d.jsonl", deadline_epoch=25.0, clock=lambda: box["now"])
    assert status == "lease_deadline" and len(steps) == 2 and len(lines(tmp_path / "d.jsonl")) == 2  # step 3 (20 + the slowest 10 >= 25) never started
    assert AR.run_steps(stepper(box), "T", tmp_path / "e.jsonl", deadline_epoch=box["now"] - 1, clock=lambda: box["now"])[1] == "lease_deadline"  # already past: no step at all


@pytest.mark.parametrize("over", [{"loss_before_update": float("nan")}, {"grad_norm": float("inf")}, {"loss_after_update": None, "update_l2": None, "skipped_update": True}, {"update_l2": float("nan")}])
def test_run_steps_stops_on_a_non_finite_loss_gradient_or_update_and_records_it(tmp_path, over):
    box = {"now": 0.0}
    steps, status = AR.run_steps(stepper(box, **over), "T", tmp_path / "x.jsonl", deadline_epoch=10**9, clock=lambda: box["now"])
    assert status == "diverged" and len(steps) == 1 and len(lines(tmp_path / "x.jsonl")) == 1


def test_run_steps_yields_on_the_flag_and_fsyncs_each_step_even_when_a_later_step_crashes(tmp_path):
    flag, box = tmp_path / "yield.flag", {"now": 0.0}
    def step(n):
        if n == 1: flag.write_text("{}")
        return stepper(box)(n)
    steps, status = AR.run_steps(step, "T", tmp_path / "y.jsonl", max_steps=None, deadline_epoch=10**9, yield_flag=flag, clock=lambda: box["now"])
    assert status == "yielded" and len(steps) == 1
    def crash(n):
        if n == 3: raise RuntimeError("OOM at step 3")
        return stepper(box)(n)
    with pytest.raises(RuntimeError, match="OOM"): AR.run_steps(crash, "T", tmp_path / "c.jsonl", max_steps=5, clock=lambda: box["now"])
    assert [r["step"] for r in lines(tmp_path / "c.jsonl")] == [1, 2]  # what finished before the crash survives it


# ------------------------------------------------------------------------------------------------------------------------------ watchdog (S2)
def test_the_lease_watchdog_trips_in_its_own_thread_even_when_the_main_thread_is_hung(tmp_path):
    killed = []
    fine = lambda: {"obs_running": False, "ram_available_mib": 9000}
    m = AR.YieldMonitor(tmp_path / "wd.flag", 2048, 600, sampler=fine, on_yield=killed.append, deadline=time.monotonic() + 0.5).start()
    assert not killed
    end = time.time() + 10
    while not killed and time.time() < end: time.sleep(0.05)  # the main thread is "hung" here; the 600 s sampling interval was cut short by the deadline
    rep = m.stop()
    assert killed == ["lease_deadline"] and json.loads((tmp_path / "wd.flag").read_text())["reason"] == "lease_deadline" and rep["triggered"]["reason"] == "lease_deadline" and rep["watchdog_armed"] is True
    late = AR.YieldMonitor(tmp_path / "wd2.flag", 2048, 60, sampler=fine, deadline=time.monotonic() - 1).start()
    assert late.triggered["reason"] == "lease_deadline" and late.samples == 0; late.stop()  # already past at start: tripped before any sampler call
    quiet = AR.YieldMonitor(tmp_path / "wd3.flag", 2048, 60, sampler=fine, deadline=time.monotonic() + 0.3).start()
    quiet.halt(); time.sleep(0.8)
    assert quiet.stop()["triggered"] is None  # the work finished: nothing trips a spurious yield afterwards


# ------------------------------------------------------------------------------------------------------------------------------ fixed-port listener ownership (S5)
def test_owned_listener_proof_accepts_only_the_runs_own_server_and_its_descendants():
    tok = {10: "100", 11: "200", 99: "50", 12: "300"}.get
    def mk(rows, parents, ready=11): return AR.owned_listener(5000, 10, "100", ready, listeners=rows, parents=parents, token_of=tok)
    ok = mk([("127.0.0.1:5000", 11)], {11: 10})  # a venv launcher spawned the real interpreter: the descendant listens
    assert ok["ok"] is True and ok["listeners"][0]["chain"] == [11, 10] and ok["listeners"][0]["owned"] is True
    assert mk([("127.0.0.1:5000", 10)], {}, ready=10)["ok"] is True
    imp = mk([("127.0.0.1:5000", 99)], {99: 1}, ready=99)
    assert imp["ok"] is False and "not this run's server" in imp["reason"]  # a same-user impostor on the fixed port
    assert mk([("127.0.0.1:5000", 11), ("0.0.0.0:5000", 99)], {11: 10, 99: 1})["ok"] is False  # one extra listener on any address fails the whole proof
    assert "reported pid" in mk([("127.0.0.1:5000", 11)], {11: 10}, ready=12)["reason"]
    assert "nothing is listening" in mk([], {})["reason"]
    assert AR.owned_listener(5000, 10, "wrong-token", 11, listeners=[("127.0.0.1:5000", 11)], parents={11: 10}, token_of=tok)["ok"] is False  # the pid was reused
    older = AR.owned_listener(5000, 10, "400", 11, listeners=[("127.0.0.1:5000", 11)], parents={11: 10}, token_of={10: "400", 11: "200"}.get)  # a "child" older than its ancestor
    assert older["ok"] is False
    assert imp["port"] == 5000 and set(imp) >= {"owner_pid", "owner_token", "ready_pid", "listeners", "at"}


def test_owned_listener_proof_fails_closed_when_the_listener_table_cannot_be_read(monkeypatch):
    def broken(port): raise OSError("netstat missing")
    monkeypatch.setattr(AR, "_netstat_listeners", broken)
    r = AR.owned_listener(5000, os.getpid(), _start_token(os.getpid()))
    assert r["ok"] is False and "unreadable" in r["reason"]


LISTEN = ("import socket,sys,time\ns=socket.socket();s.bind(('127.0.0.1',0));s.listen(5)\nopen(sys.argv[1],'w').write(str(s.getsockname()[1]))\ntime.sleep(120)\n")


def test_real_listener_is_proven_owned_by_its_job_child_and_an_impostor_in_this_process_is_not(tmp_path):
    import socket
    job, marker = AR.ChildJob(tmp_path / "ev.jsonl"), tmp_path / "port.txt"
    try:
        p, _ = job.start([PY, "-B", "-c", LISTEN, str(marker)], dict(os.environ, PYTHONDONTWRITEBYTECODE="1"), None, "serve")
        port, token = int(read_when_present(marker)), job.records()[0]["start_token"]
        proof = AR.owned_listener(port, p.pid, token)  # real netstat + real process table
        assert proof["ok"] is True and proof["listeners"][0]["owned"] is True
        squat = socket.socket(); squat.bind(("127.0.0.1", 0)); squat.listen(1)  # a different listener of THIS process: not the child, not its descendant
        try:
            other = AR.owned_listener(squat.getsockname()[1], p.pid, token)
            assert other["ok"] is False and other["listeners"][0]["pid"] == os.getpid() and p.poll() is None  # refused, and nothing was stopped
        finally: squat.close()
    finally: assert job.confirm_exited()


# ------------------------------------------------------------------------------------------------------------------------------ run_fixture orchestration (fake workers, real processes, real job)
FAKE_WORKER = r'''
import json, os, sys, time
from pathlib import Path
sys.path.insert(0, __SRC__)
from hive import adapter_runtime as AR, model_registry as MR
mode, spec = sys.argv[1], json.loads(Path(sys.argv[3]).read_text(encoding="utf-8"))
if mode == "train":
    how = os.environ.get("FAKE_TRAIN", "criterion_met")
    out = Path(spec["out"]); (out / "adapter").mkdir(parents=True, exist_ok=True)
    (out / "adapter" / "adapter_model.safetensors").write_bytes(b"fake-lora"); (out / "adapter" / "adapter_config.json").write_text("{}")
    if how == "crash":
        print("trainer exploded: simulated failure", file=sys.stderr); sys.exit(7)
    files = MR.file_entries(out / "adapter", ["adapter_model.safetensors", "adapter_config.json"])
    rt = {"python": "3.12.10", "packages": {"torch": "2.9.0"}, "device": "cpu", "dtype": "float32", "engine_sha256": MR.sha256_file(AR.__file__)}; rt["sha256"] = MR.digest(rt)
    step = {"step": 1, "loss_before_update": 2.0, "loss_after_update": 1.0, "grad_norm": 1.0, "update_l2": 0.1, "greedy": "x", "wall_s": 0.1}
    (out / "steps.jsonl").write_text(json.dumps(step) + "\n")
    res = {"status": how, "steps": [step], "step_count": 1, "adapter_files": files, "adapter_sha256": MR.digest(sorted(files, key=lambda f: f["name"])), "optimizer": {"name": "AdamW"},
           "runtime": rt, "lora_tensors_changed": 8, "base_weights_unchanged": True, "spec_max_steps": spec["max_steps"], "spec_deadline": spec["deadline_epoch"]}
    (out / "train_result.json").write_text(json.dumps(res)); sys.exit(0)
class E:
    def identity(self):
        return {"base_id": spec["expect"]["id"], "base_sha256": "1" * 64, "tokenizer_sha256": "2" * 64, "template_sha256": "3" * 64, "runtime_sha256": "4" * 64,
                "adapters": {a["id"]: a["adapter_sha256"] for a in spec["adapters"]}, "labels": {spec["label"]: None}, "dispatch_label": spec["dispatch_label"]}
    def state(self): return "base"
    def reset_base(self): pass
    def layers(self): return {"lora_layers": 8, "enabled": 0}
serving = AR.Serving(E()); server = AR.make_server(serving, port=spec["port"])
Path(spec["ready"]).write_text(json.dumps({"port": server.server_address[1], "pid": os.getpid(), "peak_rss_mib": 1.0, "identity": serving.ident}))
server.serve_forever()
'''
SAMPLE = {"obs_running": False, "ram_available_mib": 64000, "cpu_logical": 16, "cpu_busy": 0.0, "gpu_observed": {"used_mib": 1000}}


def fixture_run(tmp_path, monkeypatch, root=None, how="criterion_met", probe=None, store=None, **kw):
    snap = tmp_path / "rsnap"
    if not snap.exists(): snapshot(tmp_path, name="rsnap")
    script = tmp_path / "fake_worker.py"; script.write_text(FAKE_WORKER.replace("__SRC__", repr(SRC)), encoding="utf-8")
    monkeypatch.setenv("FAKE_TRAIN", how)
    monkeypatch.setattr(AR, "worker_argv", lambda python, args: [PY, "-B", "-X", "utf8", str(script)] + list(args))
    monkeypatch.setattr(AR, "probe_all", probe or (lambda url, ident, base, adapter, reg, root, M, W: {"probe_kind": "fake", "models": AR._get(url + "/v1/models")}))
    args = dict(store_root=store or tmp_path / "st", snapshot=str(snap), python="unused", sample=SAMPLE, timeout_s=300, margin_s=20, monitor_interval=0.2,
                monitor_sampler=lambda: {"obs_running": False, "ram_available_mib": 10 ** 6})
    return AR.run_fixture(root or tmp_path / "run", **dict(args, **kw))


def canonical_by_rid(store, lease_rid, disk_rid):
    ro = ReadOnlyStore(store)
    try: return ro.get(RL.FX.LEASE + lease_rid), ro.get(DA.REC + disk_rid)
    finally: ro.close()


def read_report(root): return json.loads((Path(root) / "out" / "report.json").read_text(encoding="utf-8"))


def test_run_fixture_finalizes_the_report_atomically_before_release_and_runs_the_gated_callback_in_process(tmp_path, monkeypatch):
    store, seen, calls = tmp_path / "st", {}, []
    real = AR._atomic_write_json
    def spy(path, obj):
        if Path(path).name == "report.json":
            lease, disk = canonical_by_rid(store, obj["admission"]["lease_rid"], obj["admission"]["disk_rid"])
            seen.update(lease=lease["state"], disk=disk["state"], active=obj["closing"]["active_s"], exited=[c["exit_code"] is not None for c in obj["children"]])
        return real(path, obj)
    monkeypatch.setattr(AR, "_atomic_write_json", spy)
    def gated(**kw):
        calls.append(dict(kw))
        alive = AR._get(f"http://127.0.0.1:{kw['ready']['port']}/hive/identity")  # the server is up while the callback runs
        return {"ok": True, "pid_is_owner": os.getpid() == kw["op"].lease["pid"], "lease_state": kw["op"].lease["state"], "closing_yet": "closing" in kw["report"], "state": alive["state"]}
    rep = fixture_run(tmp_path, monkeypatch, gated_probe=gated, store=store)
    assert set(calls[0]) == {"op", "base", "adapter", "ready", "root", "report"} and calls[0]["root"] == (tmp_path / "run").resolve()
    assert rep["stages"]["gated"]["result"] == {"ok": True, "pid_is_owner": True, "lease_state": "RESERVED", "closing_yet": False, "state": "base"} and rep["stages"]["gated"]["executed"] is True
    assert seen["lease"] == "RESERVED" and seen["disk"] == "RESERVED" and seen["exited"] == [True, True]  # written while held, after every child exited
    lease, disk = canonical_by_rid(store, rep["admission"]["lease_rid"], rep["admission"]["disk_rid"])
    assert lease["state"] == "SETTLED" and lease["outcome"] == "ok" and disk["state"] == "RELEASED" and disk["outcome"] == "ok"
    assert lease["settled_usage"]["active_s"] == seen["active"] == rep["closing"]["active_s"]
    on_disk = read_report(tmp_path / "run")
    assert on_disk["finalized_before_release"] is True and on_disk["closing"] == rep["closing"] and on_disk["failure"] is None and not list((tmp_path / "run" / "out").glob("*.tmp"))
    assert "SETTLED" not in json.dumps(on_disk) and "RELEASED" not in json.dumps(on_disk)
    checks = rep["stages"]["serve"]["listener_checks"]
    assert [c["label"] for c in checks] == ["ready", "after_stub_probes", "after_gated"] and all(c["ok"] for c in checks)
    spec = json.loads((tmp_path / "run" / "out" / "train_spec.json").read_text(encoding="utf-8"))
    assert spec["max_steps"] is None and spec["deadline_epoch"] > time.time() and rep["training"]["max_steps"] is None and rep["limits"]["margin_s"] == 20  # no invented target; a lease-derived deadline
    assert rep["stages"]["train"]["result"]["spec_max_steps"] is None and rep["stages"]["probes"]["probe_kind"] == "fake" and rep["yield_control"]["monitor"] == "active"
    assert rep["schema"] == "hive-p09-plumbing-report-v3" and rep["owner_pid"] == os.getpid()


def test_run_fixture_refuses_a_non_empty_out_and_a_reused_key_and_uses_a_fresh_key_by_default(tmp_path, monkeypatch):
    store = tmp_path / "st"
    dirty = tmp_path / "dirty"; (dirty / "out").mkdir(parents=True); (dirty / "out" / "old-evidence.json").write_text("{}")
    with pytest.raises(AR.Refused, match="not empty"): fixture_run(tmp_path, monkeypatch, root=dirty, store=store)
    assert not (dirty / "registry").exists() and (dirty / "out" / "old-evidence.json").read_text() == "{}"  # nothing booked, nothing overwritten
    one = fixture_run(tmp_path, monkeypatch, root=tmp_path / "a" / "run", store=store)
    two = fixture_run(tmp_path, monkeypatch, root=tmp_path / "b" / "run", store=store)  # same directory NAME, rerun after SETTLED: a fresh key, so it runs under its own live lease
    assert one["admission"]["op_key"] != two["admission"]["op_key"] and one["admission"]["lease_rid"] != two["admission"]["lease_rid"]
    assert canonical_by_rid(store, two["admission"]["lease_rid"], two["admission"]["disk_rid"])[0]["outcome"] == "ok"
    third = tmp_path / "c" / "run"
    with pytest.raises(RL.Refused, match="reused"): fixture_run(tmp_path, monkeypatch, root=third, store=store, op_key=one["admission"]["op_key"])  # explicit old key: never dispatched under the dead lease
    assert not (third / "out" / "children.jsonl").exists() and canonical_by_rid(store, one["admission"]["lease_rid"], one["admission"]["disk_rid"])[0]["state"] == "SETTLED"


@pytest.mark.parametrize("how", ["lease_deadline", "diverged", "guard_reached"])
def test_a_training_that_did_not_meet_the_criterion_is_kept_for_diagnosis_but_never_registered_or_served(tmp_path, monkeypatch, how):
    store = tmp_path / "st"
    with pytest.raises(RuntimeError, match=how): fixture_run(tmp_path, monkeypatch, how=how, store=store)
    root = tmp_path / "run"
    rep = read_report(root)  # the failure is a report, not a lost run
    assert rep["failure"]["type"] == "RuntimeError" and rep["stages"]["train"]["result"]["status"] == how and "adapter" not in rep["stages"] and "serve" not in rep["stages"]
    assert [c["role"] for c in rep["children"]] == ["train"] and (root / "out" / "train" / "adapter" / "adapter_model.safetensors").is_file() and (root / "out" / "train" / "steps.jsonl").is_file()
    assert MR.Registry(root / "registry").candidates() == []
    lease, disk = canonical_by_rid(store, rep["admission"]["lease_rid"], rep["admission"]["disk_rid"])
    assert lease["state"] == "SETTLED" and lease["outcome"] == "error" and disk["state"] == "RELEASED" and disk["outcome"] == "error" and rep["closing"]["outcome"] == "error"


def test_a_crashed_trainer_keeps_its_log_and_failure_in_the_report_and_releases_everything(tmp_path, monkeypatch):
    store = tmp_path / "st"
    with pytest.raises(RuntimeError, match="without a result"): fixture_run(tmp_path, monkeypatch, how="crash", store=store)
    rep = read_report(tmp_path / "run")
    assert rep["stages"]["train"]["returncode"] == 7 and "trainer exploded" in rep["failure"]["logs"]["train"] and rep["failure"]["message"]
    assert canonical_by_rid(store, rep["admission"]["lease_rid"], rep["admission"]["disk_rid"])[1]["state"] == "RELEASED" and RL.status(store)["physical_holds"] == []


def test_a_failing_report_writer_settles_error_and_releases_instead_of_stranding_the_run(tmp_path, monkeypatch):
    store = tmp_path / "st"
    def full(path, obj): raise OSError("report volume full")
    monkeypatch.setattr(AR, "_atomic_write_json", full)
    with pytest.raises(OSError, match="volume full"): fixture_run(tmp_path, monkeypatch, store=store)
    ro = ReadOnlyStore(store)
    try: leases = [ro.get(RL.FX.LEASE + rid) for rid in ro.get(RL.FX.IDX)]; disks = [ro.get(DA.REC + rid) for rid in ro.get(DA.IDX)]
    finally: ro.close()
    assert [(l["state"], l["outcome"]) for l in leases] == [("SETTLED", "error")] and [(d["state"], d["outcome"]) for d in disks] == [("RELEASED", "error")]
    assert not (tmp_path / "run" / "out" / "report.json").exists() and RL.status(store)["physical_holds"] == []


def test_a_failing_post_exit_sample_is_recorded_and_does_not_lose_a_successful_run(tmp_path, monkeypatch):
    store = tmp_path / "st"
    def no_sample(): raise OSError("tasklist failed")
    def no_gpu(): raise RuntimeError("nvidia-smi exploded")
    monkeypatch.setattr(AR, "quick_sample", no_sample); monkeypatch.setattr(AR, "gpu_observation", no_gpu)
    rep = fixture_run(tmp_path, monkeypatch, store=store)
    assert "tasklist failed" in rep["sample_after"]["sample_error"] and "nvidia-smi exploded" in rep["sample_after"]["gpu_observed"]["error"]
    lease, disk = canonical_by_rid(store, rep["admission"]["lease_rid"], rep["admission"]["disk_rid"])
    assert lease["outcome"] == "ok" and disk["outcome"] == "ok" and (tmp_path / "run" / "out" / "report.json").is_file()  # the report exists and the run is settled ok, not 'error'


def test_a_gated_callback_failure_is_recorded_and_fails_the_run_while_releasing(tmp_path, monkeypatch):
    store = tmp_path / "st"
    def gated(**kw): raise ValueError("gated request refused")
    with pytest.raises(ValueError, match="gated request refused"): fixture_run(tmp_path, monkeypatch, gated_probe=gated, store=store)
    rep = read_report(tmp_path / "run")
    assert rep["stages"]["gated"]["error"] == "ValueError: gated request refused" and rep["failure"]["type"] == "ValueError"
    lease, disk = canonical_by_rid(store, rep["admission"]["lease_rid"], rep["admission"]["disk_rid"])
    assert lease["outcome"] == "error" and disk["state"] == "RELEASED" and all(c["exit_code"] is not None for c in rep["children"])


def test_a_gated_timeout_leaves_a_joined_unknown_child_that_close_settles_so_the_parent_still_settles(tmp_path, monkeypatch):
    store = tmp_path / "st"
    def gated(**kw):
        op = kw["op"]
        c = RL.reserve(store, "p09-gated-child", 100, 50, 60, category="local_inference", hold_model=op.hold_model, physical_demand=ZERO_CPU, occupancy_parent=op.lease["rid"])
        RL.settle(store, c["rid"], 100, 50, 60, "timeout")  # the m2 timeout path: UNKNOWN, still holding the slot (G1)
        return {"child": c["rid"]}
    rep = fixture_run(tmp_path, monkeypatch, gated_probe=gated, store=store)
    child_rid = rep["stages"]["gated"]["result"]["child"]
    assert [x["rid"] for x in rep["closing"]["joined_children"]] == [child_rid] and rep["closing"]["joined_children"][0]["was"] == "UNKNOWN"
    ro = ReadOnlyStore(store)
    try: child = ro.get(RL.FX.LEASE + child_rid)
    finally: ro.close()
    lease, disk = canonical_by_rid(store, rep["admission"]["lease_rid"], rep["admission"]["disk_rid"])
    assert child["state"] == "SETTLED" and child["settled_usage"] == {"in": 100, "out": 50, "active_s": 60.0} and lease["state"] == "SETTLED" and lease["outcome"] == "ok" and disk["state"] == "RELEASED"
    assert RL.status(store)["physical_holds"] == []


def test_the_watchdog_kills_the_owned_job_at_the_lease_deadline_when_a_probe_hangs(tmp_path, monkeypatch):
    import socket
    store, entered = tmp_path / "st", []
    def hang(url, *a):
        entered.append(1)
        s = socket.create_connection(("127.0.0.1", int(url.rsplit(":", 1)[1])), timeout=120)
        try: s.sendall(b"POST /v1/chat/completions HTTP/1.1\r\nHost: x\r\nContent-Length: 100\r\n\r\n{"); s.recv(10)  # the server waits for the rest of the body: a hung request
        except OSError: pass
        return {"probe_kind": "hung"}
    t0 = time.monotonic()
    with pytest.raises(RuntimeError, match="lease_deadline"): fixture_run(tmp_path, monkeypatch, probe=hang, store=store, timeout_s=12, margin_s=2)
    assert entered and time.monotonic() - t0 < 12 + 15
    rep = read_report(tmp_path / "run")
    assert rep["yield_control"]["triggered"]["reason"] == "lease_deadline" and rep["yield_control"]["watchdog_armed"] is True and rep["failure"]["type"] == "RuntimeError"
    assert all(c["exit_code"] is not None for c in rep["children"]) and rep["children_exited"] is True and rep["limits"]["watchdog_in_s"] <= 12
    lease, disk = canonical_by_rid(store, rep["admission"]["lease_rid"], rep["admission"]["disk_rid"])
    assert lease["state"] == "SETTLED" and lease["outcome"] == "error" and disk["state"] == "RELEASED" and RL.status(store)["physical_holds"] == []  # killed, confirmed gone, then settled


def test_obs_before_native_work_is_a_refusal_with_a_wake_and_still_leaves_a_report(tmp_path, monkeypatch):
    store = tmp_path / "st"
    with pytest.raises(AR.Refused, match="obs_running") as e:
        fixture_run(tmp_path, monkeypatch, store=store, monitor_sampler=lambda: {"obs_running": True, "ram_available_mib": 10 ** 6})
    assert "OBS closed" in e.value.wake["wake"]
    rep = read_report(tmp_path / "run")
    assert rep["children"] == [] and rep["failure"]["wake"] and rep["yield_control"]["triggered"]["reason"] == "obs_running"
    assert canonical_by_rid(store, rep["admission"]["lease_rid"], rep["admission"]["disk_rid"])[0]["outcome"] == "error"
