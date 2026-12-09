"""P09 base-only CPU source service: ONE finite, supervisor-owned Qwen base-only server for ONE ordinary queued source job.

Why this exists: an ordinary queued source job runs inline in the supervisor process (supervisor.run_source_job -> source_workflow.run_job), and the joined-CPU lease rule
(resource_leases._occupancy_parent) lets a request join only the CPU service parent reserved by THIS very process (pid + start token). So the service must be started, used and
closed by that process around exactly one selected job. Nothing here is a daemon, a second governor or a registry: it composes the existing frozen lifecycle primitives
(adapter_runtime.Operation / ChildJob / YieldMonitor / owned_listener / worker_argv / child_env / serve_worker) and the existing lease gate.

* `job_service(store, job_id)` (the supervisor's wrapper) is a no-op unless the job's contract backend declares adapter_scope=base_only_baseline. Then it reserves the CPU parent
  (hold peft:<base id>, until_completion, zero tokens) under disk admission, starts the CPU-only offline server with adapters=[] in the operation's kill-on-close job, proves the
  listener and the served base/tokenizer/template/runtime against the approved slot pin, and exposes a process-local `ServiceContext`.
* `service_for(...)` hands that context to the source job only when it is bound to this job, backend, owner, generation and requirement revision (first use binds, any later change
  refuses). m2_model.source_call then books ONE joined foreground lease per actual request and calls `before_call` / `finish_call`.
* Closing (always, at the job boundary: done, waiting, yield or error) kills the job, confirms every child exited, settles joined requests, writes the report while the disk hold
  is still held and settles the parent; an unconfirmed exit leaves everything held (UNKNOWN / UNCERTAIN). Nothing is released by guessing.
Nothing here trains, calls run_fixture, loads an adapter or touches the GPU (children get CUDA_VISIBLE_DEVICES=-1 from child_env)."""
from __future__ import annotations

import contextlib, contextvars, json, os, time, types, uuid
from pathlib import Path
from urllib.parse import urlparse

from . import adapter_runtime as AR, m2_model as M, model_registry as MR
from .storage import _start_token

SCHEMA, CALL_SCHEMA = "hive-base-only-service-v1", "hive-base-only-call-v1"
BIND_KEYS = ("base_id", "base_sha256", "tokenizer_sha256", "template_sha256", "runtime_sha256")
FENCE_KEYS = ("owner", "pid", "token", "generation", "requirement_revision")
CURRENT = contextvars.ContextVar("hive_base_only_service", default=None)   # process-local: set only inside job_service, never serialized
DEFAULT_MARGIN_S, DEFAULT_MONITOR_S = 30, 5.0


class ServiceContext:
    """The live service of ONE job in ONE process. Every public check refuses (never degrades) when anything about it is unproven."""

    def __init__(self, job_id, backend):
        self.job_id, self.backend = job_id, backend
        self.pid, self.token = os.getpid(), _start_token(os.getpid())
        self.fence = self.pin = self.base_id = self.parent_rid = self.op = self.monitor = self.ready = self.log = self.out = None
        self.port = self.server_pid = self.server_token = self.ready_pid = self.last_before = None
        self.deadline = 0.0
        self.unavailable = self.wake = self.poisoned = None
        self.closed = False
        self.checks, self.calls = [], []

    # -- liveness / ownership ------------------------------------------------------------------------------------------------------
    def _alive(self):
        if self.unavailable: raise M.ServiceRequired(f"base-only CPU service unavailable: {self.unavailable}")
        if self.closed: raise M.ServiceRequired("base-only CPU service is closed at its job boundary")
        if self.poisoned: raise M.ServiceError(f"base-only CPU service is poisoned: {self.poisoned}")
        if (os.getpid(), _start_token(os.getpid())) != (self.pid, self.token): raise M.ServiceRequired("the base-only CPU service context belongs to another process")
        if self.op is None or self.op.closed or self.op.job is None or self.op.job.closed: raise M.ServiceRequired("the base-only CPU service operation is not open")
        if self.monitor is not None and self.monitor.triggered: raise M.ServiceRequired("the base-only CPU service yielded to the host monitor: " + str(self.monitor.triggered.get("reason")))
        if time.monotonic() >= self.deadline: raise M.ServiceRequired("the base-only CPU service reached its own deadline")

    def bind(self, job_id, backend, fence, job):
        """Exact job + backend + owner + generation + requirement revision. The first use records the fence; any later difference refuses."""
        if (job_id, backend) != (self.job_id, self.backend): raise M.ServiceRequired(f"this service is bound to job {self.job_id} / backend {self.backend}, not {job_id} / {backend}")
        self._alive()
        if not isinstance(fence, dict) or fence.get("jid") != job_id or any(fence.get(k) is None for k in FENCE_KEYS): raise M.ServiceRequired("no claimed source-job ownership to bind the service to")
        if (fence["pid"], fence["token"]) != (self.pid, self.token): raise M.ServiceRequired("the claimed source job is owned by another process")
        lease = (job or {}).get("lease") or {}
        if (lease.get("owner"), lease.get("generation"), (job or {}).get("requirement_revision", 1)) != (fence["owner"], fence["generation"], fence["requirement_revision"]):
            raise M.ServiceRequired("the source job's owner/generation/requirement revision moved: this service does not serve it")
        now = {k: fence[k] for k in FENCE_KEYS}
        if self.fence is None: self.fence = now
        elif self.fence != now: raise M.ServiceRequired("this service is bound to another owner, generation or requirement revision")

    def _listener(self, label):
        c = dict(AR.owned_listener(self.port, self.server_pid, self.server_token, self.ready_pid), label=label)
        self.checks.append(c)
        if not c["ok"]:
            self.poisoned = "listener ownership not proven at %s: %s" % (label, c.get("reason"))
            raise M.ServiceError(self.poisoned)
        return {"ok": True, "label": label, "pids": [x["pid"] for x in c["listeners"]], "at": c["at"]}

    def before_call(self, backend):
        """Before any lease or send: same process, open, inside its deadline, the listener on the port is exactly this run's own server."""
        if backend != self.backend: raise M.ServiceRequired(f"this service serves {self.backend}, not {backend}: nothing was sent")
        self._alive()
        self.last_before = self._listener("before")

    # -- identity --------------------------------------------------------------------------------------------------------------------
    def check_pin(self, pin):
        """The Model's pin is the exact immutable base, adapter None, and equals what the live service physically holds."""
        if not (isinstance(pin, dict) and pin.get("adapter_id") is None and pin.get("adapter_sha256") is None and all(pin.get(k) == self.pin[k] for k in BIND_KEYS)):
            raise M.Refused("the request's base binding differs from the live service's verified base/tokenizer/template/runtime (or carries an adapter): nothing was sent")

    def snapshot(self):
        return {"schema": SCHEMA, "job_id": self.job_id, "backend": self.backend, "base_id": self.base_id, "binding": self.pin, "parent_lease": self.parent_rid,
                "owner": {"pid": self.pid, "token": self.token}, "fence": self.fence, "server": {"pid": self.server_pid, "token": self.server_token, "port": self.port, "ready_pid": self.ready_pid},
                "ready_identity_sha256": MR.digest(self.ready["identity"]) if self.ready else None, "limits": {"in": M.BASE_ONLY_IN, "out": M.BASE_ONLY_OUT}}

    def finish_call(self, model, last, res, call_lease):
        """After the request settled: re-prove the listener, then bind the verified request/response identity into one receipt. A failure raises ServiceError (the reply is discarded)."""
        after = self._listener("after")
        rec = {**self.snapshot(), "schema": CALL_SCHEMA, "call_lease": call_lease, "listener": {"before": self.last_before, "after": after}, "adapter": None,
               "request_sha256": last.get("request_sha256"), "response_sha256": last.get("response_sha256"), "status": res.get("status"), "binding_verified": False}
        if res.get("status") == "ok":
            req, resp = json.loads(last["request_body"]), json.loads(last["response_text"])
            pin, echo, eng = req.get("hive_binding"), resp.get("hive_binding"), res.get("hive_engine")
            try: self.check_pin(pin)
            except M.Refused as e: raise M.ServiceError(str(e)) from None
            if echo != pin or res.get("adapter_binding_verified") is not True: raise M.ServiceError("the response binding differs from the request's pinned base/tokenizer/template/runtime")
            if req.get("model") != self.backend or resp.get("model") != self.backend: raise M.ServiceError("the request/response model id is not the base-only backend")
            if not (isinstance(eng, dict) and eng.get("adapter_state_before") == "base" and eng.get("adapter_state_after") == "base"): raise M.ServiceError("the engine did not report base state before and after the request")
            rec.update(requested_model=req["model"], response_model=resp["model"], request_binding=pin, response_binding=echo, binding_verified=True, engine=eng,
                       cache=res.get("hive_cache"), usage=res.get("usage"))
        self.calls.append(rec)
        return rec


def service_for(job_id, backend, fence, job):
    """The live context for this source job, or None for every path that is not a base-only baseline (those keep their exact call). Refuses a context bound to anything else."""
    ctx = CURRENT.get()
    if ctx is None or not M._base_only_backend(backend): return None
    ctx.bind(job_id, backend, fence, job)
    return ctx


def recovered(model_dir, row, body, data):
    """Receipt for a reply recovered from the Model's call log after the owning process died: the request pin and the echoed response binding come from the durable log; the live
    service proof is attached only when an `after` event for this exact request digest was written (otherwise it is stated absent, never assumed)."""
    pin, echo = body.get("hive_binding"), data.get("hive_binding")
    try: events = [json.loads(x) for x in (Path(model_dir) / "service_calls.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    except (OSError, ValueError): events = []
    after = [e for e in events if e.get("event") == "after" and e.get("request_sha256") == row.get("request_sha256") and e.get("response_sha256") == row.get("response_sha256")
             and e.get("binding_verified") is True and e.get("request_binding") == pin]   # a live proof is this exact request, this exact reply, verified, under this exact pin
    before = [e for e in events if e.get("event") == "before"]
    return {"schema": CALL_SCHEMA, "recovered": True, "requested_model": body.get("model"), "response_model": data.get("model"), "adapter": None,
            "request_binding": pin, "response_binding": echo, "binding_verified": pin is not None and pin == echo and pin.get("adapter_id") is None,
            "engine": data.get("hive_engine"), "cache": data.get("hive_cache"), "request_sha256": row.get("request_sha256"), "response_sha256": row.get("response_sha256"),
            "live_service_proof": bool(after), "service_event": (after or before or [None])[-1]}


# -- lifecycle ------------------------------------------------------------------------------------------------------------------------
def _resolve(backend):
    """Everything the service needs comes from the approved backend entry and its slot (no hardcoded task, job, window or port)."""
    from . import discovery as D
    pol = M.apply_backend(D.pol(), backend)
    m = pol["model"]
    if m.get("adapter_scope") != M.BASE_ONLY_SCOPE or not m.get("adapter_slot"): raise M.Refused(f"{backend} is not a base-only baseline bound to its adapter slot")
    bad = M.approval_problems(M.ROOT / pol["approval_path"], pol)
    if bad: raise M.Refused("operator approval gate refused: " + "; ".join(bad))
    pin = M.Model._adapter_binding(types.SimpleNamespace(pol=pol, hosted=False, stub=False, evaluation_candidate=None))   # the existing guarded resolver: exact base, adapter None
    port = urlparse(m["endpoint"]).port
    if type(port) is not int or not 1 <= port <= 65535: raise M.Refused("the base-only backend endpoint needs an explicit loopback port")
    return pol, pin, port, Path(m["file"]).parent, int(m["bytes"])


def _launch(ctx, job, margin_s, interval, sample, python):
    """Reserve, start and prove the service. Sets ctx fields as soon as each exists so a failure at any later step still closes everything it opened."""
    from . import source_workflow as SW
    pol, pin, port, snapshot, weight_bytes = _resolve(ctx.backend)
    ctx.pin, ctx.base_id = pin, pin["base_id"]
    sample = sample or AR.host_sample()
    ram_need = int(weight_bytes * 2 * AR.RAM_FACTOR / AR.MIB)
    plan = AR.cpu_plan(sample, ram_need)   # AR.Refused: OBS / RAM / idle CPU, with its wake
    demand = {"device": "cpu", "ram_mib": ram_need, "cpu_threads": plan["threads"]}
    if AR._netstat_listeners(port): raise M.Refused(f"port {port} already has a listener: it is never reused or killed by name")
    root = Path(pol["model"]["adapter_slot"]["store"]).parent / f"service-{uuid.uuid4().hex[:10]}"
    wl = (job or {}).get("work_lease") or {}
    left = wl["expires_at"] - time.time() if wl.get("expires_at") and wl["expires_at"] > time.time() else SW.LEASE_S   # an expired/absent work lease is renewed to LEASE_S by _run_claimed
    timeout_s = int(min(SW.LEASE_S, max(1.0, left)))
    op = AR.Operation(f"p09-base-service-{ctx.job_id}-{uuid.uuid4().hex[:8]}", AR._demands(root), timeout_s, None, hold_model="peft:" + ctx.base_id, physical_demand=demand, evidence_path=root / "out" / "children.jsonl")
    op.__enter__()   # RL.Refused / DiskRefused here: nothing was written
    ctx.op, ctx.out, ctx.parent_rid, ctx.port = op, root / "out", op.lease["rid"], port
    out = ctx.out; out.mkdir(parents=True, exist_ok=True)
    hard = time.monotonic() + max(1.0, min(op.t0 + timeout_s - time.monotonic(), op.lease["expires_at"] - time.time()))
    ctx.deadline = hard - margin_s
    if ctx.deadline <= time.monotonic() + 1: raise M.Refused("the service lease is too short to serve a request")
    ctx.monitor = AR.YieldMonitor(out / "yield.flag", plan["ram_reserve_mib"], interval, on_yield=lambda reason: op.job.kill(), deadline=hard)
    ctx.monitor.start()
    if ctx.monitor.triggered: raise AR.Refused("the host monitor yielded at start: " + str(ctx.monitor.triggered["reason"]), {"wake": "OBS closed and host RAM above the reserve"})
    spec = {"snapshot": str(snapshot), "model_id": AR.MODEL_ID, "revision": snapshot.name, "expect": {"id": ctx.base_id}, "threads": plan["threads"], "template_kwargs": dict(AR.TEMPLATE_KWARGS),
            "label": "qwen3-0.6b", "dispatch_label": ctx.backend, "allow_faults": False, "ready": str(out / "ready.json"), "port": port, "adapters": []}
    (out / "serve_spec.json").write_text(json.dumps(spec, indent=1), encoding="utf-8")
    proc, ctx.log = op.job.start(AR.worker_argv(python or AR.SOUP_PYTHON, ["serve", "--spec", str(out / "serve_spec.json")]), AR.child_env(root, plan["threads"]), out / "serve.log", "serve")
    ctx.server_pid, ctx.server_token = proc.pid, next(r["start_token"] for r in op.job.records() if r["pid"] == proc.pid)
    ready = None
    while ready is None:
        if proc.poll() is not None or time.monotonic() > hard or ctx.monitor.triggered: raise RuntimeError("the base-only server did not become ready (see out/serve.log)")
        try: ready = json.loads((out / "ready.json").read_text(encoding="utf-8"))
        except (OSError, ValueError): time.sleep(0.5)   # not written yet / mid-write
    ident = ready["identity"]
    bad = AR.binding_mismatch(pin, ident, ident["adapters"])
    if bad or ident["adapters"] or ident.get("dispatch_label") != ctx.backend or ident.get("loaded_template_matches") is not True or ready.get("port") != port:
        raise RuntimeError(f"the live server's identity differs from the approved base-only slot pin ({bad or 'adapters/label/template/port'})")
    ctx.ready, ctx.ready_pid = ready, ready.get("pid")
    ctx._listener("ready")


def _finalize(ctx, closing):
    """Runs inside Operation.close: every child is gone, the disk hold is still held and the parent lease is not yet settled."""
    rep = {**ctx.snapshot(), "closing": closing, "unavailable": ctx.unavailable, "poisoned": ctx.poisoned, "calls": ctx.calls, "listener_checks": ctx.checks,
           "yield_control": AR._guard(ctx.monitor.stop) if ctx.monitor else {"monitor": "not_started"}, "children": ctx.op.job.records(), "finalized_before_release": True}
    if ctx.unavailable and ctx.out: rep["serve_log_tail"] = AR._tail(ctx.out / "serve.log")
    AR._atomic_write_json(ctx.out / "report.json", rep)


def _close(s, ctx, outcome):
    ctx.closed = True   # no new request can start from here
    op = ctx.op
    if op is None or op.lease is None: return
    if ctx.monitor: ctx.monitor.halt()
    try: op.close(outcome, lambda closing: _finalize(ctx, closing))
    except Exception as e:   # a failed finalizer/settle leaves the lease/disk held for reconciliation; it never crashes the supervisor loop
        with contextlib.suppress(Exception): s.record_evidence(ctx.job_id, "source.cpu_service_close_error", {"job_id": ctx.job_id, "error": f"{type(e).__name__}: {str(e)[:300]}", "parent_lease": ctx.parent_rid})
    finally:
        if ctx.log:
            with contextlib.suppress(OSError): ctx.log.close()


@contextlib.contextmanager
def job_service(s, job_id, *, margin_s=DEFAULT_MARGIN_S, interval=DEFAULT_MONITOR_S, sample=None, python=None, launcher=None):
    """Own one base-only CPU service around exactly one selected source job (yields the ServiceContext, or None when the job's backend is not a base-only baseline). A start refusal
    (OBS, RAM, idle CPU, disk, lease, approval, identity) does NOT fall back to anything: the context is marked unavailable and the job parks with that reason when it asks."""
    from . import source_workflow as SW
    job = s.get(SW.JOB + job_id)
    contract = s.read_artifact(job["contract_ref"]) if job else None
    backend = (contract or {}).get("backend")
    if not (contract and M._base_only_backend(backend)) or contract.get("harness"):
        yield None
        return
    ctx = ServiceContext(job_id, backend)
    token, outcome = CURRENT.set(ctx), "error"
    try:
        try: (launcher or _launch)(ctx, job, margin_s, interval, sample, python)
        except Exception as e:
            ctx.unavailable, ctx.wake = f"{type(e).__name__}: {str(e)[:400]}", getattr(e, "wake", None)
        try:
            yield ctx
            outcome = "ok" if not ctx.unavailable and not ctx.poisoned else "error"
        except BaseException:
            outcome = "error"; raise
    finally:
        try: _close(s, ctx, outcome)
        finally: CURRENT.reset(token)
