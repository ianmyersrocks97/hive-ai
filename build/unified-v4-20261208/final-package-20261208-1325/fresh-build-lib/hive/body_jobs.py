"""Persistent Body: one trusted, already-committed native operation that outlives the replaceable Mind (P02).

The runner executes exactly ONE committed invocation; it never selects or schedules work. It is started from the existing
supervisor/work-order path with an ordinary Popen and is NOT placed in the Mind's kill-on-close guard (no breakaway flag,
no guard disabled). The runner then owns its own kill-on-close guard over the adapter -> native tree, the deadline, the
64 KiB response bound, stdio logs and cancellation. Records live in the existing Store:

  body/inv/<invocation_id>   one actual call (handle, identities, cancel facts, exit, receipt)
  body/op/<operation_id>     ordered invocation ids for one stable semantic operation
  body/fault/<operation_id>  LABELLED deterministic fault control, confined to that exact operation (acceptance only)

Every change is a typed, fenced commit (Store.commit_in_txn). A missing or inaccessible identity stays uncertain:
a dead Mind, a cancel request or a PID alone never proves exit. Native readback is the only thing that turns a lost
acknowledgement into a known result, and an unknown effect never authorizes another native start.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

from . import operator_runtime as O
from .storage import Store, _alive, _start_token, Fenced

INV, OPS, FAULT = "body/inv/", "body/op/", "body/fault/"
SRC = str(Path(__file__).resolve().parents[1])
LAUNCH_GRACE_S = 60      # a launched runner must register within this window before the Mind may fence the launch out
CANCEL_GRACE_S = 30
MAX_OUT = 65536
FAULTS = {"suppress_ack_after_effect"}


class BodyUncertain(RuntimeError):
    """The effect may or may not have happened; it stays charged and blocks another native start until reconciled."""


class BodyFailed(RuntimeError):
    """Known, observed failure: the native tree exited and its guard closed."""


def _json(x): return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
def _txn(s): return O._txn(s)
def _me(): return {"pid": os.getpid(), "token": _start_token(os.getpid())}


def identity_state(ident):
    """'alive' | 'dead' | 'unknown'. Dead only on positive evidence: the PID is gone, or its start token differs (PID reuse).
    An inaccessible process whose token cannot be read is 'unknown', never dead."""
    if not ident or not isinstance(ident.get("pid"), int):
        return "unknown"
    if not _alive(ident["pid"]):
        return "dead"
    cur = _start_token(ident["pid"])
    if cur is None or not ident.get("token"):
        return "unknown"
    return "alive" if cur == ident["token"] else "dead"


def _commit(s, iid, event_type, mutate, runner=None, in_txn=False, evidence_ref=None):
    fence = None if runner is None else {"runner": runner}
    kw = dict(fence=fence, event_id=uuid.uuid4().hex, event_type=event_type, mutate=mutate, evidence_ref=evidence_ref,
              fence_of=lambda r: {"runner": ((r or {}).get("runner") or {}).get("nonce")})
    return (s.commit_in_txn(INV + iid, **kw) if in_txn else s.commit_record(INV + iid, **kw))["record"]


def latest(s, operation_id):
    ids = s.get(OPS + operation_id) or []
    return s.get(INV + ids[-1]) if ids else None


def get(s, invocation_id):
    return s.get(INV + invocation_id)


# ---------------------------------------------------------------- fault control (labelled, exact operation only)
def set_fault(store_root, operation_id, kind, label):
    if kind not in FAULTS or not isinstance(label, str) or not label.strip():
        raise ValueError(f"fault kind must be one of {sorted(FAULTS)} with a non-empty label")
    s = store_root if isinstance(store_root, Store) else Store(store_root)
    try:
        with _txn(s):
            if s.get(OPS + operation_id):
                raise ValueError("operation already has an invocation; a fault cannot be attached retroactively")
            rec = {"operation_id": operation_id, "kind": kind, "label": label, "controlled_injection": True, "at": O._now()}
            s.set(FAULT + operation_id, rec)
        return rec
    finally:
        if s is not store_root: s.close()


# ---------------------------------------------------------------- Mind side
def prepare_in_txn(s, *, job_key, fence, operation_id, invocation_id, request_ref, input_digest, argv, cwd, packet_path,
                   artifact, timeout_s, native_identity_path=None, disk_rid=None, requirement_revision=None):
    """Write the committed intent (state PREPARED) inside the caller's job transaction. Nothing is launched here.
    Refuses when the operation still has an unresolved invocation: an unknown effect cannot authorize another start."""
    prior = latest(s, operation_id)
    if prior and prior["state"] not in ("EXITED", "RECONCILED", "ABANDONED"):
        raise BodyUncertain(f"operation {operation_id} has unresolved invocation {prior['invocation_id']} ({prior['state']})")
    if prior and prior.get("outcome") == "unknown":
        raise BodyUncertain(f"operation {operation_id} has an unknown effect from {prior['invocation_id']}; reconcile first")
    fault = s.get(FAULT + operation_id) if not prior else None
    d = Path(artifact).parent / ".body"
    rec = {"schema": "hive-body-invocation-v1", "operation_id": operation_id, "invocation_id": invocation_id, "job_key": job_key,
           "requirement_revision": requirement_revision, "submit_fence": fence, "request_ref": request_ref, "input_digest": input_digest,
           "argv": list(argv), "cwd": str(cwd), "packet_path": str(packet_path), "artifact": str(artifact), "timeout_s": timeout_s,
           "paths": {"dir": str(d), "stdout": str(d / "stdout"), "stderr": str(d / "stderr"), "log": str(d / "runner.log")},
           "native_identity_path": str(native_identity_path) if native_identity_path else None,
           "submitter": _me(), "disk_rid": disk_rid, "state": "PREPARED", "prepared_at": time.time(),
           "launch": None, "runner": None, "adapter": None, "native": None, "cancel": None, "exit": None, "outcome": None,
           "result_ref": None, "fault": fault, "readback": None}
    if s.get(INV + invocation_id):
        raise ValueError("invocation id already used: " + invocation_id)
    s.commit_in_txn(INV + invocation_id, fence=None, event_id=uuid.uuid4().hex, event_type="body.prepared", mutate=lambda r: r.update(rec), create=True)
    s.set(OPS + operation_id, (s.get(OPS + operation_id) or []) + [invocation_id])
    return rec


def launch(s, invocation_id):
    """Start the runner through the ordinary supervisor path (plain Popen, outside any HIVE guard). The runner's own
    registration, not this call, is the authority that the operation began."""
    rec = get(s, invocation_id)
    if rec["state"] != "PREPARED":
        return rec
    d = Path(rec["paths"]["dir"]); d.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PYTHONPATH=SRC + os.pathsep + os.environ.get("PYTHONPATH", ""))
    flags = (subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else 0
    try:
        with open(rec["paths"]["log"], "ab") as log:
            proc = subprocess.Popen([sys.executable, "-m", "hive.body_jobs", "run", str(s.root.resolve()), invocation_id],
                                    stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, cwd=SRC, env=env,
                                    creationflags=flags, start_new_session=os.name != "nt", close_fds=True)
        ident = {"pid": proc.pid, "token": _start_token(proc.pid), "at": time.time()}
        def f(r):
            r["launch"] = ident
            if r["state"] == "PREPARED": r["state"] = "DISPATCHED"
        return _commit(s, invocation_id, "body.dispatched", f)
    except Exception as e:
        # Registration CAS either fences out a late runner or returns the registered
        # Body, which wait will observe. This never authorizes a duplicate native start.
        return _abandon(s, invocation_id, launch_error=f'{type(e).__name__}: {str(e)[:500]}')


def submit(s, *, job_key, fence, operation_id, request_ref, **kw):
    """Standalone form of prepare + launch (own transaction). Work orders use prepare_in_txn inside their job commit."""
    iid = kw.pop("invocation_id", None) or uuid.uuid4().hex
    with _txn(s):
        prepare_in_txn(s, job_key=job_key, fence=fence, operation_id=operation_id, invocation_id=iid, request_ref=request_ref, **kw)
    return launch(s, iid)


def observe(s, *, operation_id):
    rec = latest(s, operation_id)
    if rec is None:
        return None
    return dict(rec, liveness={k: identity_state(rec.get(k)) for k in ("launch", "runner", "adapter", "native")})


def cancel_in_txn(s, *, operation_id, intent_id, invocation_id=None):
    """Record an addressed cancel inside the caller's transaction; never retarget a newer invocation."""
    rec = latest(s, operation_id)
    if rec is None: raise KeyError(operation_id)
    if invocation_id is not None and rec['invocation_id'] != invocation_id:
        raise Fenced('cancel target invocation moved')
    if rec['state'] in ('EXITED', 'RECONCILED', 'ABANDONED') or rec.get('cancel'): return rec
    return s.commit_in_txn(INV + rec['invocation_id'], fence=None, event_id=uuid.uuid4().hex,
        event_type='body.cancel_requested', mutate=lambda r: r.update(cancel={
            'intent_id': intent_id, 'requested_at': time.time(), 'acknowledged_at': None,
            'exit_observed_at': None, 'resource_released_at': None}))['record']


def cancel(s, *, operation_id, fence, intent_id, invocation_id=None):
    """Record a cancel REQUEST against the current invocation. The runner acknowledges, kills its guarded tree and records
    exit and resource release as separate facts. A request alone proves nothing about exit."""
    from .storage import check_fence
    with _txn(s):
        rec = latest(s, operation_id)
        if rec is None: raise KeyError(operation_id)
        check_fence(s.get(rec['job_key']), fence)
        return cancel_in_txn(s, operation_id=operation_id, intent_id=intent_id, invocation_id=invocation_id)


def _abandon(s, iid, launch_error=None):
    """Fence out a launch that never registered: after this commit a late runner refuses to start the native tree."""
    def f(r):
        if r["state"] not in ("PREPARED", "DISPATCHED") or r.get("runner"):
            raise Fenced("runner registered first")
        r.update(state="ABANDONED", outcome="not_started", abandoned_at=time.time())
        if launch_error: r['launch_error'] = launch_error
    try:
        rec = _commit(s, iid, "body.launch_abandoned", f)
    except Fenced:
        return get(s, iid)
    # The CAS prevents a native effect, but an unrecorded launched runner could still
    # write refusal evidence. A dead submitter alone cannot release its disk hold.
    return rec


def _native_starts(control):
    p = Path(control) / "events.jsonl"
    if not p.is_file():
        return None
    n = 0
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        n += ev.get("event") == "native-start" and ev.get("mode") == "execute"
    return n


def _readback(rec):
    """External/native evidence for an unacknowledged runner. Returns (result, evidence) or (None, evidence)."""
    import hashlib
    ev = {"at": time.time()}
    out = Path(rec["paths"]["stdout"])
    art = Path(rec["artifact"])
    control = art.parent / ".engine-control"
    marker = control / "body-started.json"
    ev["native_starts_execute"] = _native_starts(control)
    try:
        data = out.read_bytes()[:MAX_OUT + 1] if out.is_file() else b""
        ev["stdout_sha256"] = hashlib.sha256(data).hexdigest() if data else None
        parsed = json.loads(data) if data.strip() and len(data) <= MAX_OUT else None
    except (OSError, ValueError, UnicodeError):
        parsed = None
    ev["artifact_sha256"] = hashlib.sha256(art.read_bytes()).hexdigest() if art.is_file() else None
    try:
        ev["marker"] = json.loads(marker.read_text(encoding="utf-8")) if marker.is_file() else None
    except (OSError, ValueError):
        ev["marker"] = "unreadable"
    ok = (isinstance(parsed, dict) and not (isinstance(parsed.get("facts"), dict) and parsed["facts"].get("outcome_unknown"))
          and parsed.get("ok") is not False and ev["artifact_sha256"] is not None
          and (ev["marker"] is None or (isinstance(ev["marker"], dict) and ev["marker"].get("state") == "COMPLETED"))
          and ev["native_starts_execute"] in (None, 1))
    if parsed and parsed.get('provider') == 'native-blender-studio':
        # The production Blender path must supply its complete native proof, not the
        # generic adapter fallback used by simple operators/fixtures.
        ok = ok and isinstance(ev['marker'], dict) and ev['marker'].get('state') == 'COMPLETED' and ev['native_starts_execute'] == 1
        try:
            receipt = json.loads(art.read_bytes())
            outputs = receipt['outputs']
            ok = ok and set(outputs) == {'scene.blend', 'preview.png'} and all(
                hashlib.sha256((art.parent / name).read_bytes()).hexdigest() == digest for name, digest in outputs.items())
        except (OSError, ValueError, KeyError, TypeError):
            ok = False
    ev["proves_result"] = bool(ok)
    return (parsed if ok else None), ev


def reconcile(s, *, job_key, fence, operation_id):
    """Resolve the current invocation without re-running anything. -> record (state RUNNING/DISPATCHED = still live,
    EXITED/RECONCILED = known, UNKNOWN = genuinely uncertain, ABANDONED = proven never started)."""
    rec = latest(s, operation_id)
    if rec is not None and rec["state"] == "EXITED" and rec.get("outcome") != "unknown" and rec.get("disk_owner") == "body" \
            and not rec.get("disk_released") and identity_state(rec.get("runner")) == "dead":
        # The runner observed exit and closed its guard, then died before releasing: release with that evidence.
        from . import disk_admission as DA
        DA.confirm_released(s, rec["disk_rid"], "body-reconcile:" + rec["invocation_id"], "runner recorded exit " + _json(rec["exit"]) + " and is dead")
        rec = _commit(s, rec["invocation_id"], "body.resources_released",
                      lambda r: r.update(disk_released={"at": time.time(), "outcome": "confirmed-after-runner-exit"}))
    if rec is None or rec["state"] in ("EXITED", "RECONCILED", "ABANDONED"):
        return rec
    if not rec.get("runner"):
        if rec.get('launch') is None:
            if time.time() - rec['prepared_at'] < LAUNCH_GRACE_S and identity_state(rec.get('submitter')) != 'dead':
                return rec
            return _abandon(s, rec['invocation_id'])
        launch_state = identity_state(rec.get("launch"))
        if rec["state"] == "PREPARED" and rec.get("launch") is None and time.time() - rec["prepared_at"] < LAUNCH_GRACE_S and \
                identity_state(rec.get("submitter")) == "alive":
            return rec   # the submitting Mind is still between commit and launch
        if launch_state == "alive" and time.time() - rec["prepared_at"] < LAUNCH_GRACE_S:
            return rec
        if launch_state in ("alive", "unknown"):
            return rec   # a live/inaccessible launched process might still register: never fence it out blindly
        return _abandon(s, rec["invocation_id"])
    states = {k: identity_state(rec.get(k)) for k in ("runner", "adapter", "native")}
    if "alive" in states.values() or states["runner"] == "unknown" or (rec.get("adapter") and states["adapter"] == "unknown") \
            or (rec.get("native") and states["native"] == "unknown"):
        return rec   # some part of the Body may still be writing: stay attached / uncertain
    result, ev = _readback(rec)
    ev["liveness"] = states
    ref = s.put_artifact({"kind": "body_readback", "invocation_id": rec["invocation_id"], "evidence": ev, "result": result})
    def f(r):
        if r["state"] in ("EXITED", "RECONCILED", "ABANDONED"):
            return
        r["readback"] = ref
        if result is not None:
            r.update(state="RECONCILED", outcome="ok", result_ref=s.put_artifact(result), reconciled_by="native_readback")
        else:
            r.update(state="UNKNOWN", outcome="unknown")
    rec = _commit(s, rec["invocation_id"], "body.reconciled", f, evidence_ref=ref)
    if rec["state"] == "RECONCILED" and rec.get("disk_owner") == "body" and rec.get("disk_rid"):
        # Every Body identity is positively dead and native readback proved the result: that is the writer-stopped
        # evidence the disk policy requires. An UNKNOWN outcome keeps its full charge.
        from . import disk_admission as DA
        DA.confirm_released(s, rec["disk_rid"], "body-reconcile:" + rec["invocation_id"], "readback " + ref + "; liveness " + _json(states))
        rec = _commit(s, rec["invocation_id"], "body.resources_released",
                      lambda r: r.update(disk_released={"at": time.time(), "outcome": "confirmed-by-readback", "evidence_ref": ref}))
    return rec


def result_of(s, rec):
    """Translate a terminal invocation into the adapter-call contract used by work orders."""
    if rec["state"] == "ABANDONED":
        raise BodyFailed("runner never registered; launch fenced out, native operation did not start")
    if rec["state"] == "UNKNOWN" or rec.get("outcome") == "unknown":
        why = (rec.get("exit") or {}).get("reason") or "runner ended without acknowledgement and readback could not prove the effect"
        raise BodyUncertain("body outcome unknown: " + why)
    if rec.get("outcome") == "ok":
        return s.read_artifact(rec["result_ref"]) if rec.get("result_ref") else {}
    raise BodyFailed((rec.get("exit") or {}).get("reason") or "body failed")


def wait(s, *, job_key, fence, operation_id, stopped=lambda: False, poll_s=0.2):
    """Attach to (or re-attach to) the current invocation until it is terminal, then return its result. A stop request
    becomes a recorded cancel intent; uncertainty is raised, never guessed away."""
    rec = latest(s, operation_id)
    limit = rec["prepared_at"] + rec["timeout_s"] + LAUNCH_GRACE_S + CANCEL_GRACE_S
    cancelled = False
    while True:
        rec = reconcile(s, job_key=job_key, fence=fence, operation_id=operation_id)
        if rec["state"] in ("EXITED", "RECONCILED", "ABANDONED", "UNKNOWN"):
            settling = rec['state'] == 'EXITED' and rec.get('disk_owner') == 'body' and not rec.get('disk_released') and not rec.get('disk_held')
            if not settling: return rec
            if time.time() > limit:
                raise BodyUncertain('Body exit recorded, but resource settlement is unconfirmed; hold retained')
        if not cancelled and (stopped() or time.time() > limit):
            cancel(s, operation_id=operation_id, fence=fence, intent_id="mind-stop-" + uuid.uuid4().hex[:8], invocation_id=rec['invocation_id'])
            cancelled, limit = True, time.time() + CANCEL_GRACE_S
        elif cancelled and time.time() > limit:
            raise BodyUncertain("cancel requested but the runner did not confirm exit; Body may still be writing")
        # Prove the Mind still owns the job; a stale Mind stops waiting and leaves the Body to the new owner.
        from .storage import check_fence
        check_fence(s.get(job_key), fence)
        if not cancelled and not stopped():
            # Native Body polling boundary: the registered supervisor may answer one side question that fits the remaining
            # deadline (never nested); the Mind's fence is re-checked around it and the Body is reconciled next loop.
            from . import side_tasks as ST
            ST.drain(s, boundary="body_wait", budget_s=limit - time.time() - CANCEL_GRACE_S, guard=lambda: check_fence(s.get(job_key), fence))
        time.sleep(poll_s)


# ---------------------------------------------------------------- the runner (Body)
def _guard():
    if os.name != "nt":
        return None
    from .experiment_compare import _new_job
    return _new_job()


def run_committed(store_root, invocation_id):
    """Execute the one committed invocation. Exit code 0 means this process did its part (including a refusal recorded
    as evidence); it never starts anything that was not committed before it was launched."""
    s = Store(store_root)
    try:
        return _run(s, invocation_id)
    finally:
        s.close()


def _run(s, iid):
    nonce = uuid.uuid4().hex
    me = dict(_me(), nonce=nonce, at=time.time())
    def register(r):
        if r.get("state") not in ("PREPARED", "DISPATCHED") or r.get("runner") or r.get("cancel"):
            raise Fenced("invocation is not launchable: " + str(r.get("state")))
        r.update(state="RUNNING", runner=me)
    try:
        rec = _commit(s, iid, "body.runner_registered", register)
    except (Fenced, KeyError) as e:
        s.record_evidence(iid, "body.runner_refused", {"invocation_id": iid, "runner": me, "reason": str(e)})
        return {"refused": str(e)}
    # P07: the authoritative effect-boundary check runs HERE, in the Body, after registration and before the adapter exists.
    try:
        from . import work_orders as W
        problems = W.body_preflight(s, rec)
    except Exception as e:   # an unverifiable boundary is a refusal, never a launch
        problems = [f"preflight could not verify the boundary: {type(e).__name__}: {str(e)[:300]}"]
    pre = {"refused": bool(problems), "problems": problems, "at": time.time(), "runner": nonce}
    if problems:
        pre["evidence_ref"] = s.put_artifact({"kind": "body_preflight_refusal", "invocation_id": iid, "operation_id": rec["operation_id"], **pre})
        _commit(s, iid, "body.preflight_refused", lambda r: r.update(state="ABANDONED", outcome="not_started", abandoned_at=time.time(), preflight=pre), runner=nonce)
        return {"refused": "; ".join(problems)}
    _commit(s, iid, "body.preflight_passed", lambda r: r.update(preflight=pre), runner=nonce)
    # Disk handoff: the Body now owns the reservation independently of the Mind.
    if rec.get("disk_rid"):
        from . import disk_admission as DA
        try:
            DA.transfer_owner(s, rec["disk_rid"], expected_owner=rec["submitter"], new_owner={"pid": me["pid"], "token": me["token"]},
                              operation_id=rec["operation_id"], evidence_ref=s.put_artifact({"invocation_id": iid, "runner": me}))
            _commit(s, iid, "body.disk_owned", lambda r: r.update(disk_owner="body"), runner=nonce)
        except Exception as e:  # Mind keeps the hold; if it dies the hold becomes UNCERTAIN (conservative), never released
            _commit(s, iid, "body.disk_transfer_refused", lambda r: r.update(disk_owner="mind", disk_transfer_error=str(e)[:300]), runner=nonce)
    d = Path(rec["paths"]["dir"]); d.mkdir(parents=True, exist_ok=True)
    temp = Path(rec["artifact"]).parent / "tmp"; temp.mkdir(parents=True, exist_ok=True)
    guard, proc, reason, outcome = _guard(), None, None, None
    cleanup_confirmed = False
    stop_file = s.root / "STOP"
    native_seen = False
    try:
        with open(rec["packet_path"], "rb") as fi, open(rec["paths"]["stdout"], "wb") as fo, open(rec["paths"]["stderr"], "wb") as fe:
            proc = subprocess.Popen(rec["argv"], cwd=rec["cwd"], stdin=fi, stdout=fo, stderr=fe, start_new_session=os.name != "nt",
                                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                                    env=dict(os.environ, TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp)))
            if guard and not guard[0](proc):
                proc.kill()
                raise BodyUncertain("could not attach adapter to the Body's process-tree guard")
            adapter = {"pid": proc.pid, "token": _start_token(proc.pid), "at": time.time()}
            _commit(s, iid, "body.adapter_started", lambda r: r.update(adapter=adapter), runner=nonce)
            deadline = time.monotonic() + rec["timeout_s"]
            while proc.poll() is None:
                if not native_seen and rec.get("native_identity_path") and Path(rec["native_identity_path"]).is_file():
                    try:
                        native = json.loads(Path(rec["native_identity_path"]).read_text(encoding="utf-8"))
                        _commit(s, iid, "body.native_started", lambda r: r.update(native=native), runner=nonce)
                        native_seen = True
                    except (OSError, ValueError):
                        pass
                cur = get(s, iid)
                if cur.get("cancel") and not cur["cancel"].get("acknowledged_at"):
                    _commit(s, iid, "body.cancel_acknowledged", lambda r: r["cancel"].update(acknowledged_at=time.time()), runner=nonce)
                    raise BodyUncertain("cancel acknowledged; native tree stopped mid-operation, partial candidate retained")
                if stop_file.exists():
                    raise BodyUncertain("global STOP; native tree stopped mid-operation, partial candidate retained")
                if time.monotonic() > deadline:
                    raise BodyUncertain("body deadline exceeded; native tree stopped, partial candidate retained")
                if max(Path(rec["paths"]["stdout"]).stat().st_size, Path(rec["paths"]["stderr"]).stat().st_size) > MAX_OUT:
                    raise BodyUncertain("adapter exceeded the 64 KiB response limit; partial candidate retained")
                time.sleep(0.1)
    except BodyUncertain as e:
        reason, outcome = str(e), "unknown"
    except Exception as e:
        reason, outcome = f"runner error before confirmed exit: {type(e).__name__}: {str(e)[:300]}", "unknown"
    finally:
        try:
            if guard:
                if guard[1]() == 0:
                    raise OSError("process-tree guard did not close")
            elif proc and proc.poll() is None:
                import signal
                os.killpg(proc.pid, signal.SIGKILL)
            if proc:
                proc.wait(timeout=5)
            native = (get(s, iid) or {}).get('native')
            native_deadline = time.monotonic() + 5
            while native and identity_state(native) != 'dead' and time.monotonic() < native_deadline:
                time.sleep(0.05)
            if native and identity_state(native) != 'dead':
                raise OSError('native identity has not confirmed exit')
            cleanup_confirmed = True
        except (OSError, subprocess.TimeoutExpired) as e:
            reason, outcome = f"native exit is unconfirmed: {e}", "unknown"
    exited_at = time.time()
    parsed = None
    if outcome is None:
        data = Path(rec["paths"]["stdout"]).read_bytes()[:MAX_OUT + 1]
        try:
            parsed = json.loads(data) if data.strip() else {}
        except (ValueError, UnicodeError):
            parsed = None
        if isinstance(parsed, dict) and isinstance(parsed.get("facts"), dict) and parsed["facts"].get("outcome_unknown") is True:
            reason, outcome = "adapter outcome unknown: " + str(parsed.get("discrepancy", "inspect retained candidate"))[:500], "unknown"
        elif proc.returncode:
            err = Path(rec["paths"]["stderr"]).read_bytes()[:2000].decode("utf-8", errors="replace")[:500]
            reason, outcome = f"adapter exit {proc.returncode}: {err}", "error"
        elif parsed is None:
            reason, outcome = "adapter response is not JSON", "error"
        else:
            outcome = "ok"
    fault = rec.get("fault") or {}
    if fault.get("kind") == "suppress_ack_after_effect" and outcome == "ok":
        # LABELLED CONTROLLED INJECTION: the native effect completed; the acknowledgement is deliberately never written.
        os._exit(0)
    result_ref = s.put_artifact(parsed) if outcome == "ok" else None
    def exited(r):
        r.update(state="EXITED" if cleanup_confirmed else "UNKNOWN", outcome=outcome, result_ref=result_ref,
                 exit={"code": proc.returncode if proc else None, "at": exited_at, "reason": reason, 'confirmed': cleanup_confirmed})
        if r.get("cancel") and cleanup_confirmed:
            r["cancel"]["exit_observed_at"] = exited_at
    rec = _commit(s, iid, "body.exited" if cleanup_confirmed else "body.exit_unconfirmed", exited, runner=nonce)
    if rec.get("disk_owner") == "body":
        from . import disk_admission as DA
        settled = DA.release(s, rec["disk_rid"], outcome if outcome in DA.OUTCOMES else "unknown")
        def released(r):
            if settled["state"] == "RELEASED":
                r["disk_released"] = {"at": time.time(), "outcome": outcome}
                if r.get("cancel"): r["cancel"]["resource_released_at"] = r["disk_released"]["at"]
            else:   # unknown effect: the hold stays UNCERTAIN and fully charged until reconciled with evidence
                r["disk_held"] = {"at": time.time(), "state": settled["state"], "outcome": outcome}
        _commit(s, iid, "body.resources_settled", released, runner=nonce)
    return {"state": rec["state"], "outcome": outcome}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 3 or argv[0] != "run":
        print("usage: python -m hive.body_jobs run <store> <invocation_id>", file=sys.stderr)
        return 2
    print(_json(run_committed(argv[1], argv[2])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
