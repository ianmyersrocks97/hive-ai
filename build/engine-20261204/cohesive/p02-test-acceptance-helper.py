"""P02 acceptance helper: COORDINATOR-RUN ONLY, against the canonical Store and the ordinary registered supervisor.

This helper never starts a second supervisor and never edits the bound order. Mutating subcommands act only when
their explicit flag is passed. Run from C:/hive-work/cmp with PYTHONPATH=C:/hive-work/cmp/src and the pinned Python311.

  preflight                        bound order/input hashes, supervisor instance, P02 source present, no unresolved Body
  submit-mom                       ordinary `work submit` of the BOUND mom order + additive binding metadata (no order edit)
  submit-probe                     ordinary submit of the LABELLED lost-ack probe order (same input, distinct goal/save_as)
  fault --job J                    LABELLED controlled fault: suppress the Body acknowledgement after its effect, exact op only
  mind-replace --job J --kill      Case A: wait for a healthy native Blender handle, terminate ONLY the verified supervisor
                                   python (the designated Mind), prove the Body (runner + native) is still alive
                  [--restart]      then Start-ScheduledTask HIVE-supervisor-c5d (ordinary canonical supervisor)
  verify --job J --case A|B        identities, reattach/new generation, one native start, outputs, fresh observer, projection
  reopen --job J                   independent read-only reopen in this fresh process: Store + output manifest + PNG size
Case C (held pause across restart): `hive work pause J`, restart/resume the supervisor, `verify-held --job J`, then
`hive work resume J --intent <intent>`.
"""
import argparse, hashlib, json, os, struct, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
from hive import body_jobs as B, work_orders as W  # noqa: E402
from hive.storage import Store, _start_token  # noqa: E402

CANONICAL = Path("C:/hive-work/demo/c5d")
PY = "C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe"
REGISTRY = "configs/engine-tools.example.json"
TASK = "HIVE-supervisor-c5d"


def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def emit(x): print(json.dumps(x, indent=2, default=str)); return x


def hive(*args):
    p = subprocess.run([PY, "-m", "hive", "--store", str(CANONICAL), *args], cwd=ROOT, capture_output=True, text=True,
                       env=dict(os.environ, PYTHONPATH=str(ROOT / "src")), timeout=120)
    if p.returncode: raise SystemExit(p.stderr[-2000:])
    return json.loads(p.stdout)


def store(): return Store(CANONICAL)


def attempt(s, jid):
    j = s.get(W.JOB + jid)
    a = next((a for st in j["steps"] for a in st["attempts"][-1:]), None)
    return j, a, (B.get(s, a["invocation_id"]) if a and a.get("invocation_id") else None)


def preflight(_):
    binding = json.loads((OUT / "mom-task.acceptance.json").read_bytes())
    order = json.loads((OUT / binding["order"]).read_bytes())
    ok_inputs = all(sha(Path(order["input"]) / n) == e["sha256"] for n, e in binding["input_manifest"].items())
    s = store()
    try:
        inst = s.get("supervisor/instance") or {}
        unresolved = [k for k in [r["key"] for r in s.db.execute("SELECT key FROM kv WHERE key LIKE 'body/inv/%'")]
                      if s.get(k)["state"] not in ("EXITED", "RECONCILED", "ABANDONED")]
        reg = W._registry(REGISTRY)
        persistent = W._persistent('engine.blender.studio', reg, reg['capabilities']['engine.blender.studio'])
        return emit({"order_sha256_matches": sha(OUT / binding["order"]) == binding["order_sha256"], "inputs_match": ok_inputs,
                     "supervisor_instance": inst, "supervisor_control": s.get("supervisor/control"),
                     "instance_token_matches": bool(inst.get("pid")) and _start_token(inst["pid"]) == inst.get("token"),
                     "p02_source": (ROOT / "src/hive/body_jobs.py").is_file(), "unresolved_body_invocations": unresolved,
                     "registry_engine_persistent_body": persistent})
    finally:
        s.close()


def _binding_file(order_path=None):
    b = json.loads((OUT / "mom-task.acceptance.json").read_bytes())
    order_path = Path(order_path or OUT / b["order"])
    files = {p.relative_to(ROOT).as_posix(): sha(p) for p in sorted((ROOT / 'src/hive').rglob('*.py'))}
    meta = {"schema": "hive-p02-submission-binding-v1", "requirement_revision": b["requirement_revision"], "acceptance_version": b["acceptance_version"],
            "order_sha256": sha(order_path), "original_bound_order_sha256": b["order_sha256"],
            "acceptance_sha256": sha(OUT / 'mom-task.acceptance.json'),
            "input_manifest": b["input_manifest"], "required_checks": b["required_checks"],
            "registry": REGISTRY, "source_head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
            "source_files": files, "source_aggregate_sha256": hashlib.sha256(json.dumps(files, sort_keys=True, separators=(',', ':')).encode()).hexdigest()}
    p = OUT / "p02-test-binding.json"; p.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return p


def submit_mom(_):
    j = hive("work", "submit", "--contract", str(OUT / "mom-task.order.json"), "--registry", REGISTRY, "--binding", str(_binding_file()))
    return emit({"job_id": j["job_id"], "operation_id": f"{j['job_id']}/r1/step-1", "state": j["state"]})


def submit_probe(_):
    order = json.loads((OUT / "mom-task.order.json").read_bytes())
    order.update(goal="LABELLED P02 lost-acknowledgement probe: " + order["goal"][:900], save_as="p02-lostack-probe-r1")
    p = OUT / "p02-test-lostack.order.json"; p.write_text(json.dumps(order, indent=2), encoding="utf-8")
    j = hive("work", "submit", "--contract", str(p), "--registry", REGISTRY, "--binding", str(_binding_file(p)))
    return emit({"job_id": j["job_id"], "operation_id": f"{j['job_id']}/r1/step-1", "state": j["state"], "probe_order": p.name})


def fault(a):
    return emit(hive("work", "body-fault", "--operation", f"{a.job}/r1/step-1", "--label", "P02 acceptance: controlled lost acknowledgement after native effect (labelled injection)"))


def hold(a):
    s = store()
    try:
        before = s.get('supervisor/instance') or {}
        if B.identity_state(before) != 'alive':
            raise ValueError('hold requires an observed live supervisor before restart')
    finally:
        s.close()
    control = hive('work', 'pause', a.job, '--reason', 'P02 held-pause acceptance across registered-supervisor restart')
    result = {'supervisor_before_restart': before, 'control': control, 'at': time.time()}
    (OUT / f'p02-test-held-{a.job}.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    return emit(result)


def restart(_):
    """Cooperative replacement while globally paused, through the single registered task."""
    s = store()
    try:
        before = s.get('supervisor/instance') or {}
        if not (s.get('supervisor/control') or {}).get('pause'):
            raise ValueError('cooperative edit restart requires the existing global pause')
        if B.identity_state(before) != 'alive':
            raise ValueError('existing supervisor identity is not positively alive')
        cmd = subprocess.check_output(['powershell', '-NoProfile', '-Command', f"(Get-CimInstance Win32_Process -Filter 'ProcessId={before['pid']}').CommandLine"], text=True).strip()
        if 'supervisor run' not in cmd or 'c5d' not in cmd:
            raise ValueError('existing owner does not match the canonical supervisor command')
        active = [json.loads(row['value']) for row in s.db.execute("SELECT value FROM kv WHERE key LIKE 'body/inv/%'")]
        if any(B.identity_state(r.get('runner')) == 'alive' for r in active):
            raise ValueError('use designated Mind replacement when a Body is alive')
        control = hive('supervisor', 'stop')
        end = time.time() + 30
        while time.time() < end and B.identity_state(before) != 'dead': time.sleep(.2)
        if B.identity_state(before) != 'dead': raise TimeoutError('old owner has not exited; no new start')
        subprocess.run(['powershell', '-NoProfile', '-Command', f"Start-ScheduledTask -TaskName '{TASK}'"], check=True)
        end = time.time() + 30
        while time.time() < end:
            after = s.get('supervisor/instance') or {}
            if after.get('owner') != before.get('owner') and B.identity_state(after) == 'alive': break
            time.sleep(.2)
        else: raise TimeoutError('registered task has not produced a new live owner')
        return emit({'before': before, 'designated_command': cmd, 'control_ack': control,
                     'old_identity_observed_dead': True, 'after': after, 'new_identity_observed_alive': True,
                     'control_after': s.get('supervisor/control'), 'task': TASK})
    finally:
        s.close()


def mind_replace(a):
    s = store()
    try:
        if a.resume_queue:
            hive('supervisor', 'resume')
        end = time.time() + 600
        while time.time() < end:
            j, att, inv = attempt(s, a.job)
            if inv and inv.get("native") and B.identity_state(inv["native"]) == "alive":
                break
            time.sleep(0.2)
        else:
            raise SystemExit("no healthy native handle observed")
        inst = s.get("supervisor/instance")
        before = {"invocation_id": inv["invocation_id"], "runner": inv["runner"], "native": inv["native"], "job_generation": j["generation"],
                  "job_lease": j["lease"], "supervisor": inst, "at": time.time()}
        proc = subprocess.run(["powershell", "-NoProfile", "-Command", f"(Get-CimInstance Win32_Process -Filter 'ProcessId={inst['pid']}').CommandLine"],
                              capture_output=True, text=True).stdout.strip()
        designated = ("supervisor run" in proc and "c5d" in proc and _start_token(inst["pid"]) == inst["token"] and j["lease"]["pid"] == inst["pid"])
        before["designated_mind_cmdline"] = proc
        if not designated:
            raise SystemExit(emit({"refused": "supervisor instance is not the verified owner of this job", **before}) and 2)
        if not a.kill:
            return emit({"dry_run": True, **before})
        terminate_exact_process(inst['pid'], inst['token'])
        time.sleep(1.0)
        _, _, inv2 = attempt(s, a.job)
        after = {"mind_alive": B.identity_state({"pid": inst["pid"], "token": inst["token"]}),
                 "runner_alive": B.identity_state(inv2["runner"]), "native_alive": B.identity_state(inv2.get("native")),
                 "same_runner": inv2["runner"] == inv["runner"], "same_native": inv2.get("native") == inv["native"], "body_state": inv2["state"]}
        r = {"before": before, "after_mind_termination": after}
        if a.restart:
            subprocess.run(["powershell", "-NoProfile", "-Command", f"Start-ScheduledTask -TaskName '{TASK}'"], check=True)
            r["restart"] = {"task": TASK, "at": time.time()}
            if a.pause_after_reattach:
                end = time.time() + 30
                while time.time() < end:
                    fresh = s.get(W.JOB + a.job)
                    if fresh.get('generation', 0) > before['job_generation']: break
                    time.sleep(.1)
                else: raise TimeoutError('no new generation reattached after registered-task restart')
                r['reattached_before_queue_pause'] = {'generation': fresh['generation'], 'lease': fresh['lease']}
                r['queue_pause'] = hive('supervisor', 'pause')
        (OUT / f"p02-test-mind-replace-{a.job}.json").write_text(json.dumps(r, indent=2), encoding="utf-8")
        return emit(r)
    finally:
        s.close()


def terminate_exact_process(pid, expected_token):
    """Signal the already-verified designated Mind through a handle that cannot retarget a reused PID."""
    import ctypes
    from ctypes import wintypes as w
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    k.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]; k.OpenProcess.restype = w.HANDLE
    k.GetProcessTimes.argtypes = [w.HANDLE] + [ctypes.POINTER(w.FILETIME)] * 4
    k.TerminateProcess.argtypes = [w.HANDLE, w.UINT]
    k.CloseHandle.argtypes = [w.HANDLE]
    h = k.OpenProcess(0x1000 | 1, False, pid)
    if not h: raise OSError(ctypes.get_last_error(), 'cannot open designated Mind')
    try:
        stamps = [w.FILETIME() for _ in range(4)]
        if not k.GetProcessTimes(h, *(ctypes.byref(x) for x in stamps)):
            raise OSError(ctypes.get_last_error(), 'cannot verify designated Mind start token')
        actual = str((stamps[0].dwHighDateTime << 32) | stamps[0].dwLowDateTime)
        if actual != expected_token: raise ValueError('designated Mind start token moved; no signal sent')
        if not k.TerminateProcess(h, 1): raise OSError(ctypes.get_last_error(), 'designated Mind termination failed')
    finally:
        k.CloseHandle(h)


def _png(p):
    with open(p, "rb") as f: h = f.read(24)
    return list(struct.unpack(">II", h[16:24]))


def verify(a):
    s = store()
    try:
        j, att, inv = attempt(s, a.job)
        out = Path(att["artifact"]).parent
        attempts = [prior for step in j['steps'] for prior in step['attempts']]
        events = [json.loads(line) for prior in attempts
                  for line in (Path(prior['artifact']).parent / '.engine-control/events.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
        obs = att.get("observation") or {}
        r = {"job_state": j["state"], "requirement_revision": j["requirement_revision"], "event_cursor": j["event_cursor"], "binding_ref": j.get("binding_ref"),
             "operation_id": att["operation_id"], "invocation_id": att["invocation_id"], "body_state": inv["state"], "body_outcome": inv["outcome"],
             "runner": inv["runner"], "native": inv["native"], "reattached": att.get("reattached"), "generation": j["generation"],
             "attempt_count": len(attempts), "native_starts_execute": sum(e.get("event") == "native-start" and e.get("mode") == "execute" for e in events),
             "outputs": {n: sha(out / n) for n in ("scene.blend", "preview.png")}, "preview_px": _png(out / "preview.png"),
             "observer": {"ok": obs.get("ok"), "fresh_blender_process": (obs.get("facts") or {}).get("fresh_blender_process"),
                          "native_scene_sha256": (obs.get("facts") or {}).get("native_scene_sha256")},
             "projection": W.projection(s, a.job)}
        if a.case == "A":
            m = json.loads((OUT / f"p02-test-mind-replace-{a.job}.json").read_bytes())
            r["checks"] = {"verified": j["state"] == "VERIFIED", "same_invocation": inv["invocation_id"] == m["before"]["invocation_id"],
                           "healthy_same_body_after_mind_exit": m["after_mind_termination"]["mind_alive"] == "dead" and m["after_mind_termination"]["runner_alive"] == "alive" and m["after_mind_termination"]["native_alive"] == "alive" and m["after_mind_termination"]["same_runner"] and m["after_mind_termination"]["same_native"],
                           "same_runner": inv["runner"] == m["before"]["runner"], "same_native": inv["native"] == m["before"]["native"],
                           "body_ack_by_runner": inv["state"] == "EXITED" and inv["outcome"] == "ok",
                           "new_generation_reattached": bool(att.get("reattached")) and att["reattached"][0]["generation"] == m["before"]["job_generation"] + 1,
                           "one_native_start": r["native_starts_execute"] == 1, "preview_720x1280": r["preview_px"] == [720, 1280]}
        else:
            ev = s.read_artifact(inv["readback"])["evidence"] if inv.get("readback") else {}
            r["checks"] = {"verified": j["state"] == "VERIFIED", "reconciled_by_readback": inv.get("reconciled_by") == "native_readback",
                           "ack_never_written": inv["exit"] is None, "fault_labelled": bool((inv.get("fault") or {}).get("controlled_injection")),
                           "readback_proves": ev.get("proves_result"), "one_native_start": r["native_starts_execute"] == 1 and ev.get("native_starts_execute") == 1,
                           "preview_720x1280": r["preview_px"] == [720, 1280]}
        r['checks']['one_attempt_total'] = r['attempt_count'] == 1
        r['checks']['resources_released'] = bool(inv.get('disk_released')) and B.identity_state(inv.get('runner')) == 'dead'
        r["all_checks_pass"] = all(r["checks"].values())
        (OUT / f"p02-test-verify-{a.case}-{a.job}.json").write_text(json.dumps(r, indent=2, default=str), encoding="utf-8")
        return emit(r)
    finally:
        s.close()


def verify_held(a):
    s = store()
    try:
        j = s.get(W.JOB + a.job)
        inst = s.get("supervisor/instance") or {}
        anchor = json.loads((OUT / f'p02-test-held-{a.job}.json').read_bytes())
        before = anchor['supervisor_before_restart']
        restarted = (inst.get('pid'), inst.get('token')) != (before.get('pid'), before.get('token')) and B.identity_state(before) == 'dead' and B.identity_state(inst) == 'alive'
        held_intent = anchor['control']['intent_id']
        return emit({"state": j["state"], "desired_state": j.get("desired_state"), "held_pause": j.get("held_pause"),
                     "controls": j.get("controls"), "lease": j.get("lease"), "next_runnable_is_this_job": W.next_runnable(s) == a.job,
                     "supervisor_instance": inst, 'restart_observed': restarted, 'expected_held_intent': held_intent,
                     "held_ok": restarted and j["state"] == "PAUSED" and j.get("desired_state") == "PAUSED" and j.get('held_pause') == held_intent and W.next_runnable(s) != a.job})
    finally:
        s.close()


def resume_held(a):
    s = store()
    try:
        before = s.get(W.JOB + a.job)
        if before.get('desired_state') != 'PAUSED' or not before.get('held_pause'):
            raise ValueError('job is not held')
        try:
            hive('work', 'resume', a.job, '--intent', 'p02-labelled-stale-resume-probe')
        except (RuntimeError, SystemExit) as e:
            rejected = str(e)
        else: raise AssertionError('mismatched resume was accepted')
        unchanged = s.get(W.JOB + a.job) == before
        if not unchanged: raise AssertionError('stale resume changed the held job')
        matching = hive('work', 'resume', a.job, '--intent', before['held_pause'])
        hive('supervisor', 'resume')
        end = time.time() + 30
        while time.time() < end:
            after = s.get(W.JOB + a.job)
            if after['state'] == 'RUNNING' and after['generation'] > before['generation']: break
            time.sleep(.1)
        else: raise TimeoutError('matching resume did not reach execution')
        paused = hive('supervisor', 'pause')
        return emit({'stale_resume_rejected': rejected, 'stale_resume_kept_record_equal': unchanged,
                     'matching_resume': matching, 'claimed_generation': after['generation'], 'queue_paused_after_claim': paused})
    finally:
        s.close()


def reopen(a):
    s = store()
    try:
        j = s.get(W.JOB + a.job)
        st = j["steps"][0]
        folder = Path(st["accepted"]).parent
        receipt = json.loads(Path(st["accepted"]).read_bytes())
        saved = s.read_artifact(j['definition_ref'])
        packet = dict(s.read_artifact(st['attempts'][-1]['packet_ref'])['packet'], remaining_s=120)
        from hive import disk_admission as D
        lease = D.reserve(s, 'p02-reopen:' + a.job + ':' + str(time.time_ns()), [
            dict(path=str(folder), bytes=64 << 20, kind='temp')])
        outcome = 'unknown'
        try:
            from hive import engine_tools
            observer = engine_tools.observe(packet)  # existing observer; only hidden control files change
            outcome = 'ok'
        finally:
            released = D.release(s, lease['rid'], outcome)
        return emit({"fresh_process_pid": os.getpid(), "manifest_equal": W.manifest(folder) == st["output_manifest"],
                     "receipt_outputs_match": receipt["outputs"] == {n: sha(folder / n) for n in ("scene.blend", "preview.png")},
                     "preview_px": _png(folder / "preview.png"), "receipt_job_action": [receipt["job_id"], receipt["action_id"], receipt["args"]],
                     "fresh_observer": observer,
                     "native_observer_identity": json.loads((folder / '.engine-control/observe-native.json').read_bytes()),
                     "disk_release": {'rid': released['rid'], 'state': released['state']}})
    finally:
        s.close()


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    for name in ("preflight", "submit-mom", "submit-probe", "restart"): sp.add_parser(name)
    for name in ("fault", "reopen", "verify-held", "hold", "resume-held"): sp.add_parser(name).add_argument("--job", required=True)
    m = sp.add_parser("mind-replace"); m.add_argument("--job", required=True); m.add_argument("--kill", action="store_true"); m.add_argument("--restart", action="store_true")
    m.add_argument('--resume-queue', action='store_true'); m.add_argument('--pause-after-reattach', action='store_true')
    v = sp.add_parser("verify"); v.add_argument("--job", required=True); v.add_argument("--case", choices=("A", "B"), required=True)
    a = ap.parse_args()
    from hive import disk_admission as D
    lease = D.reserve(CANONICAL, 'p02-acceptance-receipt:' + a.cmd + ':' + str(time.time_ns()), [
        dict(path=str(OUT), bytes=8 << 20, kind='output', observe_growth=False),
        dict(path=str(CANONICAL), bytes=8 << 20, kind='output', observe_growth=False)])
    try:
        result = {"preflight": preflight, "submit-mom": submit_mom, "submit-probe": submit_probe, "fault": fault, 'hold': hold, 'restart': restart, "mind-replace": mind_replace,
                  "verify": verify, "verify-held": verify_held, 'resume-held': resume_held, "reopen": reopen}[a.cmd](a)
        path = OUT / ('p02-acceptance-' + a.cmd + '-' + str(time.time_ns()) + '.json')
        path.write_text(json.dumps({'command': vars(a), 'result': result, 'receipt_disk_rid': lease['rid']}, indent=2), encoding='utf-8')
        print(json.dumps({'receipt': str(path), 'sha256': sha(path)}))
    finally:
        D.release(CANONICAL, lease['rid'], 'ok')   # these demands cover only this process's receipt writes


if __name__ == "__main__":
    main()
