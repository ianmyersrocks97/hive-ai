"""Durable supervisor: one deterministic loop that owns a job queue, leases, restart recovery, verified episodes and the maintenance cadence.

Job records live in kv (`supervisor/job/<id>`, ordered index `supervisor/jobs`) and change only by compare-and-set inside one BEGIN IMMEDIATE.
The existing `jobs` table and its state machine are untouched. Waiting never calls a model: the loop only reads kv and the disk."""
from __future__ import annotations

import hashlib, importlib, importlib.util, json, os, re, shutil, time, uuid
from pathlib import Path

from . import capcontract as CC
from . import goal_runner as G
from . import operator_runtime as O
from .memory_store import MemoryStore
from .storage import Store, _alive, _lease_alive, _start_token, open_store

CAMPAIGN = "c5d-20261128"
TRANS = {"QUEUED": {"RUNNING", "WAITING_RESOURCE", "STOPPED"},
         "WAITING_RESOURCE": {"WAITING_RESOURCE", "RUNNING", "FAILED", "STOPPED"},
         "RUNNING": {"VERIFYING", "FAILED", "STOPPED"},
         "VERIFYING": {"COMPLETE", "FAILED", "STOPPED"},
         "MAINTENANCE": {"COMPLETE", "FAILED"}}  # MAINTENANCE is a supervisor record state (supervisor/maintenance/<n>), not a job state
TERMINAL = {"COMPLETE", "FAILED", "STOPPED"}
LEASED = ("RUNNING", "VERIFYING")
PREF_KEYS = {"report_format": ("json", "markdown"), "max_job_wall_s": None}
IDX, EPI, CTL, SUP, MAINT, INST = "supervisor/jobs", "supervisor/episodes", "supervisor/control", "supervisor/state", "supervisor/maint", "supervisor/instance"
EVERY_N, EVERY_S = 8, 4 * 3600
UNCERTAIN = "uncertain side effect: needs reconciliation"
BUSY = "another discovery/GPU job is active"  # a wait for this does not count against max_waits (disk-floor waits do)


class AlreadyRunning(RuntimeError):
    """Another live supervisor holds the singleton lease (kv supervisor/instance)."""


class Stale(Exception):
    """The caller no longer owns the job (stale lease generation, or the job already left the leased states)."""


def execute_goal(store_root, contract, inputs, **kw):  # seam: tests replace this
    return G.run_goal(store_root, contract, inputs, **kw)


def run_discovery(store_root, exp_id, stop_path=None):  # seam: same call the operator CLI makes, plus the job's stop file
    from . import discovery as D
    from . import model_choice as M
    D.recover(store_root)
    return D.run_experiment(store_root, exp_id, stop_path=stop_path, requested_model=M.frozen_route(store_root, exp_id), private_blobs=[])


def _obs_active():  # seam: tests replace this
    from . import local_profile as LP
    try:
        return LP.obs_running()
    except Exception:
        return True  # cannot tell = assume a recording is running


def _idle_jobs():  # seam: tests replace this
    from . import idle_jobs as IJ
    return IJ.load()


def _source():
    from . import source_workflow as SW
    return SW


def _orders():
    from . import work_orders as WO
    return WO


def _rl():
    from . import resource_leases as RL
    return RL


def _now(): return O._now()
def _key(jid): return "supervisor/job/" + jid
def _sha(x): return hashlib.sha256(x if isinstance(x, bytes) else x.encode()).hexdigest()
def _missing_cap(receipt):
    """The capability a gap goal is missing (the repo contract matching its typed gap), else '-': the episode signature then says why the goal failed."""
    try:
        return CC.contract_for_gap(receipt["missing_step"])["capability_id"]
    except (KeyError, TypeError, AttributeError):
        return "-"


def _norm(text): return re.sub(r"[0-9a-f]{8,}|\d+", "#", str(text or ""))[:100]


def _campaign_id():
    try:
        from .m2_model import campaign_limits
        return f"{CAMPAIGN}@{campaign_limits()['t0']}"
    except Exception:
        return CAMPAIGN


def manifest_hash(allowed_root, sources):
    """sha256 over sorted (relpath, file sha256) of every listed source; a folder contributes its files."""
    root, rows = Path(allowed_root).resolve(), []
    for src in sources:
        p = (root / src).resolve()
        for f in ([p] if p.is_file() else sorted(x for x in p.rglob("*") if x.is_file())):
            rows.append((f.relative_to(root).as_posix(), hashlib.sha256(f.read_bytes()).hexdigest()))
    return _sha(json.dumps(sorted(rows)))


def baseline_versions(store_root):
    try:
        from . import cap_cli
        return {r["id"]: r["version"] for r in cap_cli.capabilities(store_root) if r.get("lifecycle") == "active"}
    except Exception:
        return {}


def family(ops):
    return "A" if any("site.ref-check" in o for o in ops) else "B" if any("site.release-diff" in o for o in ops) else "C" if any(o.startswith("image.") for o in ops) else "other"


# ---------------------------------------------------------------- record access
def get_job(s, jid):
    rec = s.get(_key(jid))
    if rec is None:
        raise KeyError(f"no such job {jid!r}")
    return rec


def job_ids(s): return s.get(IDX, [])


def _mut(s, jid, fn, gen=None):
    """Atomic compare-and-set of one job record. With gen, the caller must still hold that lease generation on a leased job."""
    with O._txn(s):
        rec = get_job(s, jid)
        if gen is not None and (rec["lease"].get("generation") != gen or rec["state"] not in LEASED):
            raise Stale(jid)
        fn(rec)
        s.set(_key(jid), rec)
    return rec


def _move(rec, state, detail=None, **upd):
    if state not in TRANS.get(rec["state"], ()):
        raise Stale(f"{rec['state']} -> {state} is not an allowed transition")
    rec.update(upd)
    rec["state"] = state
    rec["history"].append({"state": state, "at": _now(), "detail": detail})


# ---------------------------------------------------------------- run ledger hooks (P1-6/P1-7); a failed write never breaks a job: recover() backfills a missing row
def _ledger_row(s, rec, receipt=None):
    try:
        from . import run_ledger as RL
        RL.record_terminal(s, rec, receipt, family=family(rec.get("selected_recipe") or [x["op"] for x in (receipt or {}).get("plan", {}).get("steps", [])]))
    except Exception:
        pass


def _ledger_touch(s, what, why, task_id=None):
    try:
        from . import run_ledger as RL
        RL.record_intervention(s, what, why, task_id)
    except Exception:
        pass


def _ledger_sample(root):
    try:
        from . import run_ledger as RL
        return RL.sample(root)
    except Exception:
        return None


def _add_sample(rec, smp):
    if smp:
        rec.setdefault("ledger_samples", []).append(smp)


# ---------------------------------------------------------------- operator surface
def prefs(s):
    return dict(s.get("operator/preferences") or {})


def set_pref(s, key, value):
    if key not in PREF_KEYS:
        raise ValueError(f"unknown preference {key!r}; allowed: {', '.join(PREF_KEYS)}")
    if key == "report_format":
        if value not in PREF_KEYS[key]:
            raise ValueError("report_format must be json or markdown")
    else:
        try:
            value = int(value)
        except (TypeError, ValueError):
            raise ValueError("max_job_wall_s must be a whole number of seconds") from None
        if value < 1:
            raise ValueError("max_job_wall_s must be at least 1")
    with O._txn(s):
        p = prefs(s); p[key] = value; s.set("operator/preferences", p)
    return p


def submit(store_root, text, sources, allowed_root, deliverable=None, allow_discovery=False, *, passphrase=None, recovery_code=None):
    contract, _ = G.prepare(store_root, allowed_root, text, list(sources), deliverable, allow_discovery=allow_discovery)  # fail fast, same refusals as `operator goal`
    if contract.get("state") == "NEEDS_CLARIFICATION":
        raise ValueError("NEEDS_CLARIFICATION: " + str(contract.get("reason")))
    s, jid = open_store(store_root, passphrase=passphrase, recovery_code=recovery_code), "j-" + uuid.uuid4().hex[:12]
    try:
        rec = {"job_id": jid, "campaign_id": _campaign_id(), "scope": {"allowed_root": str(Path(allowed_root).resolve()), "allow_discovery": bool(allow_discovery)},
               "goal": text, "sources": list(sources), "deliverable": deliverable, "input_manifest_hash": manifest_hash(allowed_root, sources),
               "baseline_version": baseline_versions(store_root), "selected_recipe": [], "capability_versions": {}, "state": "QUEUED", "checkpoint": None,
               "lease": {"owner": None, "pid": None, "generation": 0, "heartbeat_at": None}, "reservations": {"gpu": bool(allow_discovery)},
               "actual_usage": {"model_calls": 0, "elapsed_s": 0.0}, "output_manifest_hash": None, "verification_result": None, "episode_id": None,
               "prefs_used": None, "reason": None, "waits": 0, "resumed": False, "goal_id": None, "contract_ref": None, "receipt_ref": None,
               "history": [{"state": "QUEUED", "at": _now(), "detail": None}]}
        with O._txn(s):
            s.set(_key(jid), rec); s.set(IDX, job_ids(s) + [jid])
        return rec
    finally:
        s.close()


def _with(store_root, fn, *, passphrase=None, recovery_code=None):
    s = open_store(store_root, passphrase=passphrase, recovery_code=recovery_code)
    try:
        return fn(s)
    finally:
        s.close()


def _summary(r):
    return {k: r[k] for k in ("job_id", "state", "goal", "checkpoint", "reason", "goal_id", "episode_id", "resumed")}


def status(store_root, jid=None, *, passphrase=None, recovery_code=None):
    def go(s):
        if jid:
            return get_job(s, jid)
        return {"jobs": [_summary(get_job(s, j)) for j in job_ids(s)], "supervisor": supervisor_status(s)}
    return _with(store_root, go, passphrase=passphrase, recovery_code=recovery_code)


def result(store_root, jid, as_json=False, *, passphrase=None, recovery_code=None):
    def go(s):
        r = get_job(s, jid)
        out = {k: r[k] for k in ("job_id", "state", "reason", "goal", "goal_id", "episode_id", "verification_result", "output_manifest_hash", "actual_usage", "prefs_used", "resumed")}
        try:
            out["deliverable"] = s.read_artifact(r["receipt_ref"]).get("deliverable") if r["receipt_ref"] else None
        except (OSError, ValueError, KeyError):
            out["deliverable"] = None
        if as_json or prefs(s).get("report_format", "json") == "json":
            return out
        lines = [f"# Job {out['job_id']}: {out['state']}", "", f"Goal: {out['goal']}", f"Reason: {out['reason'] or '-'}", f"Episode: {out['episode_id'] or '-'}",
                 f"Verified: {bool((out['verification_result'] or {}).get('verified'))}", f"Usage: {json.dumps(out['actual_usage'], sort_keys=True)}", "", "Deliverable:"]
        lines += [f"- {a['name']} ({a['sha256'][:12]})" for a in out["deliverable"] or []] or ["- none"]
        return "\n".join(lines)
    return _with(store_root, go, passphrase=passphrase, recovery_code=recovery_code)


def stop_job(store_root, jid, *, passphrase=None, recovery_code=None):
    def go(s):
        r = get_job(s, jid)
        if r["state"] in TERMINAL:
            raise ValueError(f"job {jid} is already {r['state']}")
        if r["state"] in LEASED:  # the goal stop file ends the run at its next step; the job record flips now
            p = Path(store_root) / "supervisor" / "stop" / jid
            p.parent.mkdir(parents=True, exist_ok=True); p.write_text("stop", encoding="utf-8")
        done = _mut(s, jid, lambda x: _move(x, "STOPPED", "operator stop", reason="stopped by operator"))
        _ledger_touch(s, "stop job", "operator stop", jid)  # a human touch on this task, counted in its row
        _ledger_row(s, done)
        return _summary(get_job(s, jid))
    return _with(store_root, go, passphrase=passphrase, recovery_code=recovery_code)


def feedback(store_root, jid, capability, verdict, evidence, *, passphrase=None, recovery_code=None):
    """Operator-reported weakness: a job VERIFIED but its result was wrong (the defect is only visible against external truth). Appends the failure-history episode
    `episode:fb-<job>` (metadata kind operator_feedback, source operator, signature OPERATOR:<cap>:wrong) and links it in the supervisor episode index, so the
    sleep cycle ranks it like any other failure. Read-only on the job: its own record, episode and receipt are never touched. One feedback per job."""
    if verdict != "wrong":
        raise ValueError("verdict must be 'wrong'")
    if not isinstance(capability, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,80}", capability):
        raise ValueError("capability must be a capability id")
    text = str(evidence)[:2000]  # the text as given, capped; a path string is stored as that string (no file is ever read)
    fid, eid = "fb-" + jid, f"episode:fb-{jid}"

    def go(s):
        r = get_job(s, jid)
        if r["state"] != "COMPLETE" or not (r.get("verification_result") or {}).get("verified"):
            raise ValueError(f"job {jid} is not a COMPLETE verified job: feedback reports a verified-but-wrong result")
        if capability not in (r["selected_recipe"] or []):
            raise ValueError(f"{capability} is not a step of job {jid}")
        sig = f"OPERATOR:{capability}:wrong"
        value = {"job_id": fid, "feedback_for": jid, "goal": r["goal"], "family": family(r["selected_recipe"] or [capability]), "outcome": "FAILED", "verified": False,
                 "failed_step": {"step_id": None, "capability": capability, "version": (r.get("capability_versions") or {}).get(capability), "failure_class": "OPERATOR", "signature": sig},
                 "evidence": {"sha256": _sha(text), "text": text[:2000]}, "verdict": verdict}
        mem = MemoryStore(s)
        if mem.get(eid) is not None:
            return {"duplicate": True}  # one feedback per job: nothing is stored
        mem.store_verified(key=eid, value=value, source="operator", verified=False, metadata={"kind": "operator_feedback"})
        with O._txn(s):
            idx = s.get(EPI, [])
            if all(e["job_id"] != fid for e in idx):
                s.set(EPI, idx + [{"job_id": fid, "outcome": "FAILED", "family": value["family"], "signature": sig, "at": time.time()}])
        return {"episode_id": eid, "signature": sig, "job_id": jid}
    return _with(store_root, go, passphrase=passphrase, recovery_code=recovery_code)


def control_flags(s, **flags):
    with O._txn(s):
        c = s.get(CTL, {}); c.update(flags); s.set(CTL, c)


def control(store_root, *, passphrase=None, recovery_code=None, **flags):
    def go(s):
        control_flags(s, **flags)
        return supervisor_status(s)
    return _with(store_root, go, passphrase=passphrase, recovery_code=recovery_code)


def supervisor_status(s):
    st = s.get(SUP) or {}
    return {"control": s.get(CTL, {}), "pid": st.get("pid"), "alive": bool(st.get("pid")) and _alive(st["pid"]), "heartbeat_at": st.get("heartbeat_at"),
            "episodes": len(s.get(EPI, [])), "maintenance_runs": (s.get(MAINT) or {}).get("n", 0), "source_jobs": len(s.get("source/jobs", []))}


def idle(store_root, *, passphrase=None, recovery_code=None):
    """Run ONE idle (maintenance) cycle now, through the same gate and cadence record the supervisor uses. Refuses while another supervisor owns the store
    or a job is waiting (idle work yields to interactive work); returns the maintenance record or the reason nothing ran."""
    sv = Supervisor(store_root, passphrase=passphrase, recovery_code=recovery_code)
    try:
        sv._hold()
        _rl().ensure_amendment(sv.s)
        if sv.next_job() or _source().next_runnable(sv.s) or _orders().next_runnable(sv.s):
            return {"ran": False, "why": "a job is waiting: idle work yields to it"}
        if sv._obs():
            return {"ran": False, "why": "OBS is open (or could not be checked): background work yields to it"}
        return {"ran": True, "maintenance": sv.maintenance()}
    except AlreadyRunning as e:
        return {"ran": False, "why": str(e)}
    finally:
        sv.close()


# ---------------------------------------------------------------- the loop
class Supervisor:
    def __init__(self, store_root, clock=time.time, sleep=time.sleep, disk_floor=1 << 30, max_waits=20, wait_s=30, *, passphrase=None, recovery_code=None):
        self.root, self.clock, self.sleep, self.floor, self.max_waits, self.wait_s = Path(store_root), clock, sleep, disk_floor, max_waits, wait_s
        self.s, self.owner, self.poll_s = open_store(store_root, passphrase=passphrase, recovery_code=recovery_code), f"sup-{os.getpid()}-{uuid.uuid4().hex[:6]}", 2

    def close(self):
        try:
            with O._txn(self.s):
                if (self.s.get(INST) or {}).get("owner") == self.owner:
                    self.s.set(INST, None)
        except Exception:
            pass  # a stale instance record is taken over once its pid dies
        self.s.close()

    def _live(self, lease):
        """Lease/instance liveness: pid alive and start-time token matches; an unconfirmable token falls back to heartbeat_at <= 10 x poll interval."""
        return _lease_alive(lease.get("pid"), lease.get("token"), lease.get("heartbeat_at"), self.clock(), 10 * self.poll_s)

    def _hold(self):
        """Take or refresh the singleton lease (CAS in one txn). A live holder that is not us refuses; a dead one is taken over."""
        with O._txn(self.s):
            cur = self.s.get(INST)
            if cur and cur.get("owner") != self.owner and self._live(cur):
                raise AlreadyRunning(f"another supervisor is already running (pid {cur.get('pid')}); this one exits")
            self.s.set(INST, {"owner": self.owner, "pid": os.getpid(), "token": _start_token(os.getpid()), "heartbeat_at": self.clock()})

    def _inst_set(self, *pairs):
        """Write kv pairs only while we still hold the singleton lease (fenced to the instance)."""
        with O._txn(self.s):
            if (self.s.get(INST) or {}).get("owner") != self.owner:
                raise Stale("supervisor instance")
            for k, v in pairs:
                self.s.set(k, v)

    def run(self, once=False, max_idle_s=None, poll_s=2):
        self.poll_s = poll_s
        idle_since = self.clock()
        try:
            from . import run_ledger as RL
            RL.note_supervisor_start(self.s)  # manual start = intervention; HIVE_STARTED_BY=scheduler|watchdog = recovery event
        except Exception:
            pass
        try:
            while True:
                what = self.step()
                if what == "stop" or once:
                    return what
                if what in ("ran", "maintenance"):
                    idle_since = self.clock()
                elif max_idle_s is not None and self.clock() - idle_since >= max_idle_s:
                    return "idle-timeout"
                if what not in ("ran", "maintenance"):
                    self.sleep(poll_s)
        finally:
            self.close()

    def step(self):
        from . import side_tasks as ST
        with ST.supervising(self.owner):   # side questions run only inside this registered owner, at its boundaries
            return self._step()

    def _step(self):
        from . import side_tasks as ST
        self._hold()
        self.s.set(SUP, {"pid": os.getpid(), "owner": self.owner, "heartbeat_at": self.clock()})
        c = self.s.get(CTL, {})
        if c.get("stop"):
            control_flags(self.s, stop=False)
            return "stop"
        if c.get("pause") or (self.root / "STOP").exists():  # a global STOP file also holds new claims; paused or stopped never recovers, re-runs or resumes anything
            return "paused"
        self.recover()
        from . import workflow_graph as WG   # P07: this registered owner alone consumes native hooks and advances graphs
        WG.consume_hooks(self.s, self.owner)
        WG.advance(self.s, self.owner)
        jid = self.next_job()
        if jid:
            try:
                gen = self.claim(jid)
            except Stale:
                return "idle"
            self.drive(jid, gen); return "ran"
        if self.run_source_job():
            return "ran"
        order = _orders().next_runnable(self.s)
        if order:
            _orders().run_job(self.s, order)
            return "ran"
        if (ST.drain(self.s, boundary="idle") or {}).get("ran"):   # idle selection of one side question
            return "ran"
        if self._operational_cycle():
            return "maintenance"
        if self.s.get(CTL, {}).get("maintenance_hold"):
            return "idle"
        scope, bad = self._maintenance_scope()
        if bad:   # an invalid restrictive scope is recorded once and idles: nothing is numbered, composed or dispatched
            self._scope_refused(bad)
            return "idle"
        if self.maintenance_due() and not self._obs():   # checked before the cycle is numbered: a long recording leaves no record per poll
            try:
                self.maintenance()
            except Stale:
                return "idle"  # the instance lease moved: another supervisor owns maintenance now
            return "maintenance"
        if not scope and self._idle_job():   # a scope only restricts, so it leaves no room for idle jobs
            return "maintenance"
        return "idle"

    def _idle_job(self):
        """One due idle job. These carry their own OBS rule (light sleep may run beside it), so only the queue, pause and STOP are asked here, and the owner's switch while a job runs."""
        from . import idle_jobs as IJ
        held_or_waiting = lambda: bool(self.s.get(CTL, {}).get("maintenance_hold")) or self._queue_waiting()   # a hold set during a job ends it too

        def switched_off():
            try:
                return not _idle_jobs()["enabled"]
            except Exception:   # a switch that cannot be read is off
                return True
        try:
            return IJ.run_one(self.s, _idle_jobs(), held_or_waiting, self.clock, switched_off) is not None
        except Exception as e:  # one visible record per distinct error: a bad manifest never ends the supervisor
            error = f"{type(e).__name__}: {str(e)[:300]}"
            key = "supervisor/idle-errors/" + _sha(error)
            try:
                if self.s.get(key) is None:
                    self._inst_set((key, {"owner": self.owner, "at": self.clock(), "error": error}))
            except Exception:
                pass
            return False

    def _operational_cycle(self):
        """Advance registered repairs at idle boundaries without waking unrelated maintenance.

        The readiness seam borrows this Store and performs only key reads. Running the
        unit happens outside any transaction; the source job retains its own admission.
        """
        try:
            from . import operational_learning as OL
            if not OL.actionable(self.s):
                return False
            result = OL.tick(self.root, {"queue_waiting": self._background_waiting}, observe=False, kinds=("oplearn_submit", "oplearn_watch"))
            if result and result.get("did_work"):
                self._inst_set(("supervisor/operational-last", {"owner": self.owner, "at": self.clock(), "result": result}))
                return True
        except Stale:
            return False
        except Exception as e:
            # A malformed unit must not terminate the registered supervisor or
            # grow an identical error record at every idle poll.
            error = f"{type(e).__name__}: {str(e)[:300]}"
            key = "supervisor/operational-errors/" + _sha(error)
            try:
                if self.s.get(key) is None:
                    self._inst_set((key, {"owner": self.owner, "at": self.clock(), "error": error}))
            except Exception:
                pass  # stale ownership or unavailable storage must not turn diagnostic logging into another runtime failure
        return False

    # ---- admission and claiming
    def _refuse_reason(self, rec):
        free = shutil.disk_usage(self.root).free
        if free < self.floor:
            return f"free disk {free} bytes is below the {self.floor} byte floor"
        if rec["scope"]["allow_discovery"] and any(o["scope"]["allow_discovery"] and o["state"] in LEASED and self._live(o["lease"])
                                                   for o in (get_job(self.s, j) for j in job_ids(self.s)) if o["job_id"] != rec["job_id"]):
            return BUSY
        return None

    def next_job(self):
        for jid in job_ids(self.s):
            rec = get_job(self.s, jid)
            if rec["state"] == "QUEUED" or (rec["state"] == "WAITING_RESOURCE" and rec.get("retry_after", 0) <= self.clock()):
                why = self._refuse_reason(rec)
                if not why:
                    return jid
                self._wait(jid, why)
        return None

    def _wait(self, jid, why):
        def f(r):
            r["waits"] += why != BUSY  # waiting for another discovery/GPU job is not a resource failure
            if r["waits"] > self.max_waits:
                _move(r, "FAILED", why, reason=f"resource wait limit ({self.max_waits}) exceeded: {why}")
            else:
                _move(r, "WAITING_RESOURCE", why, retry_after=self.clock() + self.wait_s)
        try:
            r = _mut(self.s, jid, f)
        except Stale:
            return
        if r["state"] == "FAILED":
            self._episode(r, None)
            _ledger_row(self.s, r)

    def claim(self, jid, takeover=False):
        smp = _ledger_sample(self.root)
        def f(r):
            _add_sample(r, smp)
            if takeover:
                if r["state"] not in LEASED or self._live(r["lease"]):
                    raise Stale(jid)
                r["history"].append({"state": r["state"], "at": _now(), "detail": f"lease of pid {r['lease']['pid']} was dead; taken over"})
            else:
                _move(r, "RUNNING", "claimed", checkpoint="claimed", prefs_used=None)
            r["lease"] = {"owner": self.owner, "pid": os.getpid(), "generation": r["lease"]["generation"] + 1, "heartbeat_at": self.clock(), "token": _start_token(os.getpid())}
        return _mut(self.s, jid, f)["lease"]["generation"]

    def recover(self):
        for jid in job_ids(self.s):
            r = get_job(self.s, jid)
            if r["state"] in LEASED and not self._live(r["lease"]):
                try:
                    self.drive(jid, self.claim(jid, takeover=True), recovering=True)
                except Stale:
                    continue
            elif r["state"] in TERMINAL:  # _finish commits the job first, the episode second: a crash between leaves a terminal job with no episode
                rcpt = self.s.read_artifact(r["receipt_ref"]) if r.get("receipt_ref") else None
                if r["state"] != "STOPPED" and MemoryStore(self.s).get("episode:" + jid) is None:
                    self._episode(r, rcpt)
                _ledger_row(self.s, r, rcpt)  # idempotent: appends only when the task has no row yet

    # ---- one job, checkpoint by checkpoint
    def drive(self, jid, gen, recovering=False):
        try:
            r = get_job(self.s, jid)
            if recovering and r["checkpoint"] == "executing":
                self._resume_executing(r, gen)
            elif recovering:  # claimed / prepared / executed: nothing ran, or the receipt is stored
                _mut(self.s, jid, lambda x: x.update(resumed=True), gen)
            for cp, step in (("claimed", self._prepare), ("prepared", self._execute), ("executed", self._record)):
                r = get_job(self.s, jid)
                if r["state"] in TERMINAL:
                    return
                if r["checkpoint"] == cp:
                    step(r, gen)
        except Stale:
            return  # another owner or the operator took the job; their record stands
        except Exception as e:
            try:
                self._finish(get_job(self.s, jid), gen, "FAILED", f"{type(e).__name__}: {str(e)[:300]}", None)
            except Stale:
                pass

    def _prepare(self, r, gen):
        p, dflt = prefs(self.s), G.types()["default_budget"]["wall_s"]
        wall = p.get("max_job_wall_s")
        budget = {"wall_s": wall} if isinstance(wall, int) and 0 < wall < dflt else None  # tighten-only: never above the contract default
        sc = r["scope"]
        if manifest_hash(sc["allowed_root"], r["sources"]) != r["input_manifest_hash"]:
            raise ValueError("inputs changed since submit (manifest hash differs)")
        contract, _ = G.prepare(self.root, sc["allowed_root"], r["goal"], r["sources"], r["deliverable"], budget=budget, allow_discovery=sc["allow_discovery"])
        if contract.get("state") == "NEEDS_CLARIFICATION":
            raise ValueError("NEEDS_CLARIFICATION: " + str(contract.get("reason")))
        ref = self.s.put_artifact(contract)
        used = {"report_format": p.get("report_format", "json"), "max_job_wall_s": wall, "effective_wall_s": contract["budget"]["wall_s"]}
        _mut(self.s, r["job_id"], lambda x: x.update(checkpoint="prepared", contract_ref=ref, goal_id=contract["contract_id"], prefs_used=used), gen)

    def _run(self, r, gen, stored_plan=None):
        sc, contract = r["scope"], self.s.read_artifact(r["contract_ref"])
        inputs = G.load_inputs(sc["allowed_root"], r["sources"])
        stop = self.root / "supervisor" / "stop" / r["job_id"]
        t0, c0 = time.monotonic(), O._counters(self.s)
        receipt = execute_goal(self.root, contract, inputs, stop_path=stop, stored_plan=stored_plan, sources=r["sources"])
        self._executed(r, gen, receipt, time.monotonic() - t0, O._counters(self.s)["model_calls"] - c0["model_calls"])

    def _execute(self, r, gen):
        _mut(self.s, r["job_id"], lambda x: x.update(checkpoint="executing", executing_at=_now()), gen)
        self._run(r, gen)

    def _executed(self, r, gen, receipt, elapsed, calls):
        ref = self.s.put_artifact(receipt)
        steps = receipt.get("steps") or []
        smp = _ledger_sample(self.root)
        def f(x):
            _add_sample(x, smp)
            u = x["actual_usage"]
            u["elapsed_s"] = round(u["elapsed_s"] + elapsed, 3)
            u["model_calls"] += max(calls, (receipt.get("usage") or {}).get("model_calls", 0))
            x["selected_recipe"] = [st["op"] for st in (receipt.get("plan") or {}).get("steps", [])]
            x["capability_versions"] = {st["op"]: st.get("genome") for st in steps}
            _move(x, "VERIFYING", f"goal {receipt.get('state')}", checkpoint="executed", receipt_ref=ref)
        _mut(self.s, r["job_id"], f, gen)

    def _resume_executing(self, r, gen):
        """Crash between 'executing' and 'executed': adopt a terminal goal, re-run only a provably side-effect-free one, otherwise FAIL explicitly."""
        g = self.s.get("operator/goal/" + str(r["goal_id"]))
        if g and g.get("state") not in ("PLANNING", "RUNNING", "PLANNED") and r.get("executing_at") and g.get("submitted_at") and str(g["submitted_at"]) < r["executing_at"]:
            g = None  # the goal key is content-derived: a terminal record older than this job's executing checkpoint belongs to some other run
        _mut(self.s, r["job_id"], lambda x: x.update(resumed=True), gen)
        if g and g.get("state") not in ("PLANNING", "RUNNING", "PLANNED"):  # terminal (DISCOVERY_QUEUED included: _record resumes its experiment)
            self._executed(r, gen, g, 0.0, 0)
            return
        perm = self.s.read_artifact(r["contract_ref"])["permissions"]
        if g and (perm.get("discovery") or perm.get("acquisition")):
            self._finish(r, gen, "FAILED", UNCERTAIN, g)
            return
        self._run(r, gen, stored_plan=(g or {}).get("plan"))  # no goal record: nothing ran. A stored plan of retained capabilities re-runs with 0 model calls, same as run_plan

    def _record(self, r, gen):
        receipt = self.s.read_artifact(r["receipt_ref"])
        note = None
        if receipt.get("state") == "DISCOVERY_QUEUED" and receipt.get("experiment_id"):
            _mut(self.s, r["job_id"], lambda x: None, gen)  # still the lease holder? (Stale propagates; nothing starts for a stopped or taken-over job)
            try:  # run_experiment owns its at-most-once guards, so a repeat after a crash is safe
                c0 = O._counters(self.s)["model_calls"]
                out = run_discovery(self.root, receipt["experiment_id"], stop_path=self.root / "supervisor" / "stop" / r["job_id"])
                note = f"discovery experiment {receipt['experiment_id']}: {(out or {}).get('state')}"
                _mut(self.s, r["job_id"], lambda x: x["actual_usage"].update(model_calls=x["actual_usage"]["model_calls"] + O._counters(self.s)["model_calls"] - c0), gen)
            except Stale:
                raise
            except Exception as e:
                note = f"discovery experiment failed: {type(e).__name__}: {str(e)[:160]}"
        st = receipt.get("state")
        why = f"goal {st}: {receipt.get('reason') or '-'}" + (f"; {note}" if note else "")
        self._finish(r, gen, "COMPLETE" if st == "VERIFIED" else "STOPPED" if st == "STOPPED" else "FAILED", None if st == "VERIFIED" else why, receipt)

    def _finish(self, r, gen, final, reason, receipt):
        vr = {"verified": bool(receipt) and receipt.get("state") == "VERIFIED", "goal_state": (receipt or {}).get("state"),
              "steps": [{k: x.get(k) for k in ("step_id", "op", "state", "verdict")} for x in (receipt or {}).get("steps", [])]}
        art = [{"name": a["name"], "sha256": a["sha256"]} for a in (receipt or {}).get("deliverable") or [] if isinstance(a, dict) and "sha256" in a]
        eid = "episode:" + r["job_id"] if final in ("COMPLETE", "FAILED") else None
        smp = _ledger_sample(self.root)
        def f(x):
            _add_sample(x, smp)
            if x["state"] == "RUNNING":
                _move(x, "VERIFYING", "finishing")  # a failure before execution still passes RUNNING -> VERIFYING -> final
            _move(x, final, reason, reason=reason, checkpoint="recorded", verification_result=vr, episode_id=eid, output_manifest_hash=_sha(json.dumps(sorted(a["sha256"] + a["name"] for a in art))) if art else None)
        done = _mut(self.s, r["job_id"], f, gen)  # fenced CAS first: a stale or stopped job raises here and writes no episode
        if eid:
            self._episode(done, receipt)  # a crash before this line is backfilled by recover()
        _ledger_row(self.s, done, receipt)  # same: recover() backfills the row

    # ---- episodes
    def _episode(self, r, receipt):
        eid, ok = "episode:" + r["job_id"], r["state"] == "COMPLETE"
        mem = MemoryStore(self.s)
        steps, receipt = (receipt or {}).get("steps") or [], receipt or {}
        bad = next((x for x in steps if x.get("state") != G.STEP_OK), None)
        ops = r.get("selected_recipe") or [x["op"] for x in (receipt.get("plan") or {}).get("steps", [])]
        cls = bad["state"] if bad else receipt.get("state") or "SUPERVISOR"
        sig = f"{cls}:{bad['op'] if bad else _missing_cap(receipt)}:{_norm(bad.get('reason') if bad else r.get('reason'))}"
        usage = receipt.get("usage") or {}
        value = {"job_id": r["job_id"], "goal": r["goal"], "family": family(ops), "outcome": r["state"], "verified": ok,
                 "failed_step": None if ok else {"step_id": bad and bad["step_id"], "capability": bad and bad["op"], "version": bad and bad.get("genome"),
                                                 "failure_class": cls, "signature": sig},
                 "capability_versions": {x["op"]: x.get("genome") for x in steps}, "calls": max(usage.get("model_calls", 0), r["actual_usage"]["model_calls"]),
                 "elapsed_s": r["actual_usage"]["elapsed_s"], "verification_result": r["verification_result"]}
        if mem.get(eid) is None:
            mem.store_verified(key=eid, value=value, source="supervisor", verified=ok, metadata={"kind": "episode" if ok else "failure_history"})
        with O._txn(self.s):
            idx = self.s.get(EPI, [])
            if all(e["job_id"] != r["job_id"] for e in idx):
                self.s.set(EPI, idx + [{"job_id": r["job_id"], "outcome": r["state"], "family": value["family"], "signature": None if ok else sig, "at": self.clock()}])
        return eid

    # ---- maintenance cadence
    def _due(self):
        m = self.s.get(MAINT)
        if m is None:
            m = {"n": 0, "last_at": self.clock(), "last_count": 0}; self.s.set(MAINT, m)
        from .composition_maintenance import episodes
        scope = self._maintenance_scope()[0]   # an invalid scope is refused in _step/_maintenance; here it just reads the full-cycle fields
        sc = m.get("scoped") or {}
        base = sc if scope and sc.get("scope") == list(scope) else m   # a valid scope keeps its OWN counters; a different or first scope starts from the full fields
        new = len(self.s.get(EPI, [])) - base["last_count"]
        new += max(0, len(episodes(self.s)) - base.get("last_composition_count", 0))
        expired = not scope and any(c.get("status") == "EVALUATING" and self.clock() > c.get("deadline", self.clock())
                                    for c in self.s.get("composition/cycles", {}).values())   # a scope cannot resolve composition cycles, so they never trigger it
        return m, expired or new >= EVERY_N or (new >= 1 and self.clock() - base["last_at"] >= EVERY_S)

    def maintenance_due(self):
        return self._due()[1]

    def _maintenance_scope(self):
        """-> (scope tuple | None, problem | None) from the control key `maintenance_scope`. Absent/null = the unchanged complete cycle (hive.maintenance is not even consulted); a present
        value is validated by maintenance.maintenance_scope. A scope only restricts maintenance: pause/stop/STOP/maintenance_hold/foreground work and instance ownership still decide first."""
        raw = (self.s.get(CTL, {}) or {}).get("maintenance_scope")
        if raw is None: return None, None
        return importlib.import_module("hive.maintenance").maintenance_scope(raw)

    def _scope_refused(self, bad):
        key = "supervisor/maintenance-scope-errors/" + _sha(bad)   # one visible record per distinct refusal, never one per poll
        try:
            if self.s.get(key) is None: self._inst_set((key, {"owner": self.owner, "at": self.clock(), "error": bad}))
        except Stale: pass
        return {"n": (self.s.get(MAINT) or {}).get("n", 0), "state": "REFUSED_SCOPE", "error": bad}

    def _queue_waiting(self):
        # Maintenance uses this callback between bounded units. Leave stop
        # consumption to step(), after the current unit has returned safely.
        controls = self.s.get(CTL, {})
        if controls.get("pause") or controls.get("stop") or (self.root / "STOP").exists():
            return True
        from . import side_tasks as ST
        from . import workflow_graph as WG
        if WG.pending_hooks(self.s):
            return True
        return any(get_job(self.s, j)["state"] in ("QUEUED", "WAITING_RESOURCE") for j in job_ids(self.s)) or _source().next_runnable(self.s) is not None or _orders().next_runnable(self.s) is not None or ST.runnable(self.s)

    def _obs(self):
        """Background work yields to OBS. Asked between every bounded unit, so the answer is reused for a second."""
        at, busy = getattr(self, "_obs_seen", (None, False))
        t = time.monotonic()
        if at is None or t - at > 1:
            busy = _obs_active()
            self._obs_seen = (t, busy)
        return busy

    def _background_waiting(self):
        return self._queue_waiting() or self._obs()

    def run_source_job(self):
        """One source-editing job (hive.source_workflow): queued, paused, lease-expired, or running under a dead owner (steps resume, completed ones are kept).
        The job's own claim fences it against a live CLI run; waiting/blocked jobs are never re-run by the loop. Needs the resource amendment (persisted first)."""
        RL = _rl()
        try: RL.ensure_amendment(self.s)   # canonical accounting must be migrated (never created here); until then no source job is started
        except RL.Refused: return False
        jid = _source().next_runnable(self.s)
        if not jid:
            return False
        from . import source_model_service as SMS
        with SMS.job_service(self.s, jid):   # a no-op unless the job's backend is a base-only CPU baseline: then THIS process owns one finite service for exactly this run, closed at its boundary
            _source().run_job(self.s, jid)
        return True

    def maintenance(self):
        from . import resource_leases as RL
        with RL.background_work():
            return self._maintenance()

    def _maintenance(self):
        scope, bad = self._maintenance_scope()   # restrictive optional control scope: an invalid one is refused visibly before numbering, CM or any unit
        if bad: return self._scope_refused(bad)
        with O._txn(self.s):  # number the record and write it in one txn, fenced to the instance lease
            if (self.s.get(INST) or {}).get("owner") != self.owner:
                raise Stale("supervisor instance")
            prior = self._due()[0]
            n = prior["n"] + 1
            key = f"supervisor/maintenance/{n}"
            previous = self.s.get(key)
            if previous is not None:
                # Yield keeps the cadence due, so its ordinal is reused. Archive
                # the prior snapshot atomically before replacing that slot.
                self.s.set(key + "/history", self.s.get(key + "/history", []) + [previous])
            rec = {"n": n, "state": "MAINTENANCE", "started_at": self.clock(), "episodes": len(self.s.get(EPI, [])), **({"scope": list(scope)} if scope else {})}
            self.s.set(key, rec)
        ctx = {"clock": self.clock, "queue_waiting": self._background_waiting, "episodes": self.s.get(EPI, []), "resources": _rl()}  # maintenance draws on the same lease gate (resource_leases.eligible/reserve)
        try:
            from . import composition_maintenance as CM
            composition = None if scope else CM.run_cycle(self.s, ctx)   # a scoped cycle never runs the composition comparison cycle
            if scope:
                out = importlib.import_module("hive.maintenance").run_scoped_cycle(self.root, ctx, scope)
            elif (composition and composition.get("yielded")) or self._queue_waiting():
                out = {"yielded": True, "composition": composition}
            elif importlib.util.find_spec("hive.maintenance"):
                out = importlib.import_module("hive.maintenance").run_cycle(self.root, ctx)
            else:
                out = self._default_cycle(ctx)
            if composition:
                out = {**(out or {}), "composition": composition}
            rec.update(state="YIELDED" if (out or {}).get("yielded") else "COMPLETE", result=out, finished_at=self.clock())
        except Exception as e:  # a broken cycle must not crash-loop the supervisor: record it and count it as run
            rec.update(state="FAILED", error=f"{type(e).__name__}: {str(e)[:300]}", finished_at=self.clock())
        pairs = [(key, rec)]
        if rec["state"] != "YIELDED":  # a yielded cycle stays due and runs at the next empty-queue boundary
            pairs.append((MAINT, {"n": n, "last_at": self.clock(), "last_count": len(ctx["episodes"]),
                                  "last_composition_count": len(CM.episodes(self.s))}))
            if scope:   # a completed scoped cycle shares n but consumes ONLY its own scoped counters; every full-cycle field is preserved
                pairs[-1] = (MAINT, {**prior, "n": n, "scoped": {"scope": list(scope), "last_at": self.clock(), "last_count": len(ctx["episodes"]), "last_composition_count": len(CM.episodes(self.s))}})
        self._inst_set(*pairs)
        return rec

    def _default_cycle(self, ctx):
        """Deterministic, no inference: rank failure signatures by frequency x impact / repair cost, record 'no justified change'. Yields to a queued job between steps."""
        if ctx["queue_waiting"]():
            return {"yielded": True, "at_step": "rank"}
        counts = {}
        for e in ctx["episodes"]:
            if e["outcome"] == "FAILED" and e.get("signature"):
                c = counts.setdefault(e["signature"], {"frequency": 0, "jobs": set()})
                c["frequency"] += 1; c["jobs"].add(e["job_id"])
        rank = sorted(({"signature": k, "frequency": v["frequency"], "impact": len(v["jobs"]), "repair_cost": 1,
                        "priority": v["frequency"] * len(v["jobs"]) / (1 + 1e-9)} for k, v in counts.items()), key=lambda x: (-x["priority"], x["signature"]))
        if ctx["queue_waiting"]():
            return {"yielded": True, "at_step": "storage"}
        size = sum(f.stat().st_size for f in self.root.rglob("*") if f.is_file())
        return {"decision": "no justified change", "ranking": rank, "storage_bytes": size}


def run(store_root, once=False, max_idle_s=None, poll_s=2, **kw):
    return Supervisor(store_root, **kw).run(once=once, max_idle_s=max_idle_s, poll_s=poll_s)


def cli(args):
    r = args.store
    if args.command == "supervisor":
        c = args.sup_command
        if c == "run":
            return {"exit": run(r, once=args.once, max_idle_s=args.max_idle_s)}
        if c == "status":
            return _with(r, supervisor_status)
        return control(r, **({"pause": True} if c == "pause" else {"pause": False} if c == "resume" else {"stop": True}))
    c = args.job_command
    if c == "submit":
        return submit(r, args.text, args.sources, args.allowed_root, args.deliverable, args.allow_discovery)
    if c == "status":
        return status(r, args.job)
    if c == "result":
        return result(r, args.job, args.json)
    if c == "stop":
        return stop_job(r, args.job)
    if c == "feedback":
        return feedback(r, args.job, args.capability, args.verdict, args.evidence)
    if args.prefs_command == "set":
        return _with(r, lambda s: set_pref(s, args.key, args.value))
    return _with(r, lambda s: prefs(s) if not args.key else {args.key: prefs(s).get(args.key)})
