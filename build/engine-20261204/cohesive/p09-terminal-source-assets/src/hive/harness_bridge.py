"""P03 source<->harness bridge: the thin, durable seam behind `harness_adapter.propose/recover`.

The ordinary source job (`source_workflow._propose/_recon_propose`) stays the ONLY owner of apply / checks / delivery / rollback and of the invocation identity. This module reads the
canonical source job + its immutable contract, never writes the job record, and adds no queue, scheduler, database or hidden callback state. Its durable state is ONE Store KV record
per invocation (`harness/inv/<invocation_id>`), a per-operation index (`harness/op/<operation_id>`), content-addressed artifacts, and evidence-only typed events.

Three digests are preserved SEPARATELY and never merged: source_request_digest (source packet), harness_request_digest (the source's full request dict) and native_request_digest
(`HarnessRequest.digest`, the native-bound request). The source's int requirement_revision maps explicitly to the adapter's string `r<int>`; the fence comparison stays on the int.

Crash model: request + dispatch intent commit atomically (source fence re-checked in the same transaction) BEFORE any effect. A result is durable the moment it is recorded (artifact + KV)
or, earlier, in the route's own result.json. recover() re-reads that exact invocation and hash-checks it against the immutable request; it never mints an invocation or starts a native
run. An intent with no provably completed result is NeedsReconciliation. `recover` returns None ONLY when no intent exists / the invocation was provably refused before any model call.

T3-owned routes have no HIVE-callable authenticated endpoint: the bridge persists a host-callback request (brief + digest). The coordinator performs the native delegate/read/control and
hands back receipts with `supply_host_result`; this module never launches T3, a CLI or a thread."""
from __future__ import annotations

import base64, hashlib, json, os, re, socket, subprocess, sys, time
from pathlib import Path

from . import disk_admission as DA
from . import harness_adapter as HA
from . import operator_runtime as O
from . import resource_leases as RL
from . import source_workflow as SW
from .storage import Fenced, Store, check_fence

INV, OPS = "harness/inv/", "harness/op/"
SCHEMA_REC, SCHEMA_REQ, SCHEMA_RES = "hive-harness-bridge-record-v1", "hive-harness-bridge-request-v1", "hive-harness-bridge-result-v1"
UNRESOLVED = {"DISPATCHED", "UNKNOWN", "HOST_PENDING", "RESULT_RECORDED"}   # a same-operation invocation in these states blocks another invocation
HEX64 = re.compile(r"^[0-9a-f]{64}$")
PATH_TOKEN = re.compile(r"[A-Za-z0-9_./\\-]+\.(?:py|js|ts|json|md|kt|java|cs|html|css|txt|toml|yaml|yml)\b")


def _canon(x): return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False)   # identical to source_workflow._canon (a test pins that)
def _sha(b): return hashlib.sha256(b if isinstance(b, bytes) else str(b).encode("utf-8")).hexdigest()
def _now(): return time.time()
def rev_str(rev): return f"r{rev}"
def _inv_dir(state_root, invocation_id): return Path(state_root) / "inv" / re.sub(r"[^A-Za-z0-9._-]", "_", invocation_id)   # same formula as OpenCodeRoute


def _blocked(reason, nxt, kind="model"): return SW.Blocked(reason, nxt, kind)
def _needs(reason, nxt): return SW.NeedsReconciliation(reason, nxt)


class _Open:
    def __init__(self, store): self.s, self.own = (store, False) if hasattr(store, "db") else (Store(store), True)
    def __enter__(self): return self.s
    def __exit__(self, *a):
        if self.own: self.s.close()


# ------------------------------------------------------------------ records
def _evidence(s, rec_or_jid, event, payload):
    jid = rec_or_jid["task_id"] if isinstance(rec_or_jid, dict) else rec_or_jid
    return s.record_evidence(jid, event, dict(payload, schema="hive-harness-bridge-evidence-v1", at=_now()))


def _update(s, iid, fn, event=None, payload=None):
    """Read-modify-write one invocation record (+ optional evidence event) in one transaction. History is append-only; an existing result_ref is never replaced."""
    with O._txn(s):
        rec = s.get(INV + iid)
        before = rec.get("result_ref")
        fn(rec)
        if before and rec.get("result_ref") != before: raise RuntimeError("a recorded native result is immutable")
        s.set(INV + iid, rec)
        if event: _evidence(s, rec, event, dict(payload or {}, invocation_id=iid, operation_id=rec["operation_id"], state=rec["state"]))
    return rec


def _state(rec, state, detail=None):
    rec["state"] = state; rec["history"].append({"state": state, "at": _now(), "detail": detail})


def _jobfence(job):
    lz = (job or {}).get("lease") or {}
    return {"owner": lz.get("owner"), "generation": lz.get("generation"), "requirement_revision": (job or {}).get("requirement_revision", 1)}


def _identity_problems(job, rec):
    """Why this invocation can no longer be adopted by the CURRENT source job (empty = adoptable). Generation/owner are deliberately NOT here: a fresh generation may adopt."""
    if not job: return ["source job is gone"]
    bad = []
    if job.get("requirement_revision", 1) != rec["requirement_revision"]: bad.append(f"requirement revision moved {rec['requirement_revision']} -> {job.get('requirement_revision', 1)}")
    st = (job.get("steps") or {}).get(rec["operation_id"].rsplit("/", 1)[-1]) or {}
    if st.get("operation_id") != rec["operation_id"]: bad.append(f"step operation is {st.get('operation_id')!r}, not {rec['operation_id']!r}")
    last = (st.get("invocations") or [{}])[-1].get("invocation_id")
    if last != rec["invocation_id"]: bad.append(f"current source invocation is {last!r}, not {rec['invocation_id']!r}")
    return bad


def _effective(job, c):
    from . import task_context as TC
    try: return TC.effective_harness(job, c)
    except ValueError: return None


def _context_problems(s, job, packet_ref):
    """Live P05 readback: a packet built with a context basis is current only if re-capturing NOW yields the same basis (empty = current or no context)."""
    from . import task_context as TC
    basis = TC.packet_basis(s, packet_ref)
    return TC.live_problems(s, job, basis) if basis else []


def _caller_fence(job):
    """The running source caller (if any) must still own the job: a stale caller is evidence only."""
    f = SW._FENCE.get()
    if f and f.get("jid") == (job or {}).get("job_id"):
        check_fence(job, {"generation": f["generation"], "requirement_revision": f["requirement_revision"]})


def _load(s, rec):
    """-> (HarnessRequest, base_texts, request artifact). Re-verifies the immutable request digests."""
    art = s.read_artifact(rec["request_ref"])
    body = dict(art["native_request"], allowed_files=tuple(art["native_request"]["allowed_files"]))
    ha = HA.HarnessRequest(**body)
    if ha.digest != rec["native_request_digest"] or art["native_request_digest"] != ha.digest: raise _needs(f"stored native request of {rec['invocation_id']} no longer matches its digest", "inspect the Store artifact; the invocation is not dispatched again")
    return ha, s.read_artifact(art["base_texts_ref"])["files"], art


# ------------------------------------------------------------------ request shaping
def _shape_problems(r):
    bad = []
    if not isinstance(r, dict) or r.get("schema") != "hive-harness-request-v1": return ["request is not a hive-harness-request-v1 object"]
    for k in ("task_id", "operation_id", "invocation_id", "packet_ref"):
        if not isinstance(r.get(k), str) or not r[k].strip(): bad.append(f"{k} missing")
    if r.get("operation_id") == r.get("invocation_id"): bad.append("operation and invocation identities must differ")
    if type(r.get("requirement_revision")) is not int or r["requirement_revision"] < 1: bad.append("requirement_revision must be a positive int")
    for k in ("source_request_digest", "harness_request_digest"):
        if not HEX64.match(str(r.get(k))): bad.append(f"{k} must be a sha256 hex digest")
    f = r.get("fence")
    if not (isinstance(f, dict) and isinstance(f.get("owner"), str) and f["owner"] and type(f.get("generation")) is int and f.get("requirement_revision") == r.get("requirement_revision")): bad.append("fence needs owner, int generation and the same requirement_revision")
    if not (isinstance(r.get("base"), dict) and r["base"].get("workspace") and r["base"].get("commit")): bad.append("base.workspace and base.commit required")
    if not isinstance(r.get("allowed_files"), list) or not r["allowed_files"]: bad.append("allowed_files required")
    if not isinstance(r.get("deadline_unix"), (int, float)) or isinstance(r.get("deadline_unix"), bool): bad.append("deadline_unix required")
    if not (isinstance(r.get("harness"), dict) and r["harness"].get("route")): bad.append("harness.route required")
    return bad


def _relfiles(work, limit=20000):
    out = []
    for dp, dns, fns in os.walk(work):
        if Path(dp) == Path(work): dns[:] = [d for d in dns if d != ".git"]
        out += [(Path(dp) / f).relative_to(work).as_posix() for f in fns]
        if len(out) > limit: break
    return out


def read_only_files(c, work, extra=()):
    """Read-only API files named by the TASK (contract objective/constraints/context_files + explicit harness.read_files), existing in the staged tree and not editable."""
    files, allowed, seen = _relfiles(work), set(c["allowed_files"]), []
    by_base = {}
    for f in files: by_base.setdefault(f.rsplit("/", 1)[-1], []).append(f)
    text = " ".join([c.get("objective", "")] + [str(x) for x in c.get("constraints", [])])
    cands = list(c.get("context_files", [])) + list(extra) + [t.replace("\\", "/") for t in PATH_TOKEN.findall(text)]
    for t in cands:
        hit = t if t in files else (by_base[t][0] if "/" not in t and len(by_base.get(t, [])) == 1 else None)
        if hit and hit not in allowed and hit not in seen: seen.append(hit)
    return seen[:12]


def check_commands(c):
    """The declared check commands, for the STAGED workspace: `{work}` -> '.', cwd is the workspace root. A check the staged sandbox cannot reproduce faithfully is refused, not approximated."""
    out = []
    for k in c["checks"]:
        if (k.get("cwd") or ".") not in (".", ""): raise _blocked(f"check {k['name']} needs its own cwd, which the isolated harness workspace cannot reproduce", "run the check through the ordinary source path or simplify the contract check", "model")
        argv = [a.replace("{work}", ".") for a in k["argv"]]
        if k.get("env"):
            # Encode data, never interpolate environment values into a shell command.
            payload = base64.b64encode(_canon({"argv": argv, "env": {key: str(value) for key, value in k["env"].items()}}).encode("utf-8")).decode("ascii")
            wrapper = "import base64,json,os,subprocess,sys;c=json.loads(base64.b64decode(sys.argv[1]));raise SystemExit(subprocess.call(c['argv'],env=dict(os.environ,**c['env'])))"
            argv = [sys.executable, "-B", "-X", "utf8", "-c", wrapper, payload]
        out.append(subprocess.list2cmdline(argv))
    return out


def packet_text(c, pkt, jid, op, rev, cmds, readonly):
    """The task for a READ/EDIT/CHECK harness, from the source packet's USER message. The old SYSTEM text demands a JSON-only reply, which contradicts tool use, so it is not passed."""
    user = next((m.get("content") for m in pkt["messages"] if m.get("role") == "user"), None)
    if not isinstance(user, str) or not user.strip(): raise _blocked("the source packet has no user task", "rebuild the packet", "model")
    head = [f"HIVE source task: job {jid}, operation {op}, requirement revision {rev}, pinned base {c['repository']['revision']}.",
            "Work directly in this workspace with the read, grep, glob and edit tools. Do NOT reply with JSON edits; change the file with the edit tool, keeping it syntactically valid.",
            "Editable files (only these): " + ", ".join(c["allowed_files"]) + "."]
    if readonly: head.append("Read these API files BEFORE editing (read-only, never edit them): " + ", ".join(readonly) + ".")
    head += ["After editing, run EXACTLY the declared check command(s), from the workspace root, and use the output as feedback; fix and re-run until it passes:"] + [f"    {x}" for x in cmds]
    head.append("Do not modify the checker or any other file. The 'N| ' prefixes in the source excerpt below are display-only line numbers, not file text.")
    return "\n".join(head) + "\n\n--- SOURCE PACKET ---\n" + user


def _cfg(c, op):
    h = c.get("harness") or {}
    return {"route": h.get("route"), "model": h.get("model") or HA.MODEL, "state_root": h.get("state_root"), "exe": h.get("exe"), "sdk_root": h.get("sdk_root") or os.environ.get("HIVE_LMSTUDIO_SDK_ROOT"), "upstream": tuple(h.get("upstream") or ("127.0.0.1", 1234)),
            "context_length": int(h.get("context_length", 32768)), "max_out": int(h.get("max_out", 4096)), "call_timeout_s": float(h.get("call_timeout_s", 180)),
            "timeout_s": float(h["timeout_s"]) if h.get("timeout_s") is not None else None, "global_paths": tuple(h.get("global_paths") or ()), "read_files": list(h.get("read_files") or [])}


def _probe_endpoint(host, port):
    with socket.create_connection((host, port), timeout=2): return True


def _preflight_default(cfg, probe):
    """Concrete refusals for a missing real boundary, BEFORE any intent exists (nothing is sent)."""
    from . import resource_leases as RL
    if not (hasattr(RL, "reserve_harness") and hasattr(RL, "settle_harness")):
        raise _blocked("resource_leases.reserve_harness/settle_harness are missing: no harness request can be admitted", "install the shared admission API; nothing was sent", "resource")
    try: HA.opencode_exe(cfg["exe"])
    except (FileNotFoundError, HA.RequestInvalid) as e: raise _blocked(f"native OpenCode executable unavailable: {e}", "install OpenCode natively or set contract.harness.exe; nothing was sent", "model") from None
    try: probe(*cfg["upstream"])
    except OSError as e: raise _blocked(f"pinned local endpoint {cfg['upstream'][0]}:{cfg['upstream'][1]} is not reachable ({e}); nothing was sent", "load openai/gpt-oss-20b in LM Studio and run the job again", "model") from None
    # Configuration is validated before native intent. Exact live identity/config is still checked under every model lease.
    sdk = cfg.get("sdk_root")
    try:
        pkg = json.loads((Path(sdk) / "node_modules/@lmstudio/sdk/package.json").read_bytes()) if sdk else {}
    except (OSError, ValueError): pkg = {}
    if pkg.get("version") != "2.1.0":
        raise _blocked("the installed pinned @lmstudio/sdk 2.1.0 capture bridge is not configured", "set contract.harness.sdk_root to the existing installation; nothing was sent", "resource")


def _default_runner(s, cfg, text, cmds):
    from . import harness_proxy as HP
    from . import resource_leases as RL
    fx = bool(RL._is_fx(None)) if hasattr(RL, "_is_fx") else os.environ.get("HIVE_RESOURCE_FIXTURE") == "1"
    adm = HP.ResourceAdmission(str(s.root), model_id=HA.MODEL_ID, context_length=cfg["context_length"], fixture=True if fx else None, sdk_root=cfg.get("sdk_root"))
    return HA.OpenCodeRoute(state_root=cfg["state_root"], admission=adm, packet_text=text, check_commands=tuple(cmds), exe=cfg["exe"], upstream=cfg["upstream"], context_length=cfg["context_length"],
                            max_out=cfg["max_out"], call_timeout_s=cfg["call_timeout_s"], disk=(str(s.root), True if fx else None), global_paths=cfg["global_paths"])


# ------------------------------------------------------------------ propose
def propose(store, source_request, *, runner=None, clock=_now, probe=_probe_endpoint):
    """The source caller's single bridge. `runner(HarnessRequest, source_dir=...) -> HA result dict` is an injectable native seam (tests); the default is the pinned OpenCodeRoute.
    Returns the raw bridge result accepted by source_workflow._harness_receipt, or raises SW.Blocked / SW.NeedsReconciliation / storage.Fenced."""
    with _Open(store) as s: return _propose(s, source_request, runner, clock, probe)


def _propose(s, req, runner, clock, probe):
    bad = _shape_problems(req)
    if bad: raise _blocked("malformed harness request: " + "; ".join(bad), "fix the source caller; nothing was sent", "model")
    body = {k: v for k, v in req.items() if k != "harness_request_digest"}
    if _sha(_canon(body)) != req["harness_request_digest"]: raise _blocked("harness_request_digest does not match the request body", "inspect the source request; nothing was sent", "model")
    iid, op, jid = req["invocation_id"], req["operation_id"], req["task_id"]
    ident = {k: req[k] for k in ("operation_id", "invocation_id", "source_request_digest", "harness_request_digest")}
    if s.get(INV + iid) is not None: return _recover(s, ident, clock, reentry=True)     # an invocation is never dispatched twice
    job = s.get(SW.JOB + jid)
    if job is None: raise _blocked(f"no source job {jid!r}", "check the task id; nothing was sent", "model")
    _caller_fence(job); check_fence(job, req["fence"])
    st = (job.get("steps") or {}).get(op.rsplit("/", 1)[-1]) or {}
    if st.get("operation_id") != op or (st.get("invocations") or [{}])[-1].get("invocation_id") != iid or job.get("requirement_revision", 1) != req["requirement_revision"]:
        raise _blocked("request identity is not the source job's current operation/invocation/revision", "re-run the job; nothing was sent", "model")
    c = s.read_artifact(job["contract_ref"])                                            # canonical source contract: read only
    eff = _effective(job, c)                                                            # contract harness or the context's revision-bound authorized selection
    if not eff or req["harness"] != eff or req["allowed_files"] != c["allowed_files"] or req.get("execution_owner") != eff["route"] or req["base"]["commit"] != c["repository"]["revision"]:
        raise _blocked("the request's harness/allowed files/base differ from the canonical source contract and current route selection", "inspect the contract; nothing was sent", "model")
    c = dict(c, harness=eff)
    pkt = s.read_artifact(req["packet_ref"])
    if _sha(_canon({"messages": pkt["messages"], "limits": pkt["limits"]})) != req["source_request_digest"]: raise _blocked("source_request_digest does not match the packet artifact", "rebuild the packet; nothing was sent", "model")
    if pkt.get("route") is not None and pkt["route"] != eff["route"]: raise _blocked(f"packet was built for route {pkt['route']!r}, current selection is {eff['route']!r}", "rebuild the packet; nothing was sent", "model")
    stale = _context_problems(s, job, req["packet_ref"])
    if stale: raise _blocked("current context moved since the packet was built: " + "; ".join(stale), "run the job again so the packet is rebuilt at a fresh boundary; nothing was sent", "context")
    cfg = _cfg(c, op); route = cfg["route"]
    if route not in HA.ROUTES: raise _blocked(f"unknown harness route {route!r}", f"use one of {sorted(HA.ROUTES)}; nothing was sent", "model")
    work = Path(req["base"]["workspace"])
    if not work.is_dir(): raise _blocked(f"pinned workspace {work} is missing", "re-prepare the job; nothing was sent", "preparation")
    if route == "opencode-local":
        if not cfg["state_root"]: raise _blocked("contract.harness.state_root is required for the local route", "set an admitted staging root in the contract; nothing was sent", "resource")
        if runner is None: _preflight_default(cfg, probe)
    cmds, readonly = check_commands(c), read_only_files(c, work, cfg["read_files"])
    text = packet_text(c, pkt, jid, op, req["requirement_revision"], cmds, readonly)
    deadline = req["deadline_unix"] if cfg["timeout_s"] is None else min(req["deadline_unix"], clock() + cfg["timeout_s"])
    try:
        ha = HA.request_from_source(task_id=jid, requirement_revision=rev_str(req["requirement_revision"]), operation_id=op, source_dir=work, allowed_files=c["allowed_files"], packet_ref=req["packet_ref"],
                                    packet_text=text, route=route, fence=req["fence"], deadline_ts=deadline, invocation_id=iid, model=cfg["model"])
        base_texts = {r: (work / r).read_bytes().decode("utf-8") for r in ha.allowed_files}
    except (HA.RequestInvalid, OSError, UnicodeError) as e: raise _blocked(f"cannot bind the native request: {e}", "fix the deadline/workspace; nothing was sent", "model") from None
    host = HA.build_t3_brief(ha, packet_text=text) if route in HA.T3_PROVIDER else None   # carries the exact digest-bound packet text
    inv_dir = _inv_dir(cfg["state_root"], iid) if cfg["state_root"] else None
    request_ref = s.put_artifact({"kind": "harness_bridge_request", "schema": SCHEMA_REQ, "source_request": req, "native_request": ha.body(), "native_request_digest": ha.digest,
                                  "requirement_revision": req["requirement_revision"], "requirement_revision_harness": ha.requirement_revision, "source_tree_hash": ha.source_tree_hash,
                                  "packet_text_ref": s.put_artifact({"kind": "harness_packet_text", "text": text, "sha256": _sha(text)}), "packet_text_sha256": _sha(text), "source_packet_ref": req["packet_ref"],
                                  "base_texts_ref": s.put_artifact({"kind": "harness_base_texts", "files": base_texts}), "check_commands": cmds, "read_only_files": readonly,
                                  "native_config": {k: v for k, v in cfg.items() if k != "exe"}, "contract_ref": job["contract_ref"]})
    rec = {"schema": SCHEMA_REC, "state": "HOST_PENDING" if host else "DISPATCHED", "task_id": jid, "operation_id": op, "invocation_id": iid, "requirement_revision": req["requirement_revision"],
           "requirement_revision_harness": ha.requirement_revision, "route": route, "execution_owner": HA._exec_owner(ha), "source_request_digest": req["source_request_digest"],
           "harness_request_digest": req["harness_request_digest"], "native_request_digest": ha.digest, "request_ref": request_ref, "fence": {k: req["fence"][k] for k in ("owner", "generation", "requirement_revision")},
           "state_root": cfg["state_root"], "inv_dir": str(inv_dir) if inv_dir else None, "result_path": str(inv_dir / "result.json") if inv_dir else None, "result_ref": None, "result_digest": None, "result_status": None,
           "origin": None, "host_request": host, "reattachments": [], "history": [{"state": "HOST_PENDING" if host else "DISPATCHED", "at": _now(), "detail": "request and dispatch intent committed before any effect"}], "created_at": _now()}
    with O._txn(s):                                                                     # source-fence check + same-operation guard + immutable intent: ONE transaction
        job = s.get(SW.JOB + jid); check_fence(job, req["fence"])
        if _identity_problems(job, rec): raise _blocked("source identity moved before dispatch: " + "; ".join(_identity_problems(job, rec)), "re-run the job; nothing was sent", "model")
        if s.get(INV + iid) is not None: raise _needs(f"invocation {iid} already has an intent", "recover it; it is not dispatched again")
        prior = [(i, (s.get(INV + i) or {}).get("state")) for i in s.get(OPS + op, [])]
        held = [f"{i} is {st}" for i, st in prior if st in UNRESOLVED]
        if held: raise _needs(f"operation {op} already has an unresolved invocation ({'; '.join(held)}): another invocation is never started", "resolve it (recover / supply_host_result), or `supersede` it with evidence the native work stopped")
        s.set(INV + iid, rec); s.set(OPS + op, s.get(OPS + op, []) + [iid])
        _evidence(s, rec, "harness.intent", {"invocation_id": iid, "operation_id": op, "native_request_digest": ha.digest, "request_ref": request_ref, "state": rec["state"], "fence": rec["fence"]})
    if host:
        raise _blocked(f"T3-owned route {route}: no HIVE-callable authenticated subagent endpoint exists; a host-callback request is pending (invocation {iid})",
                       "coordinator: read harness_bridge.pending_requests(store), run the native delegate/read/control, then supply_host_result(store, invocation_id, receipts); nothing was launched", "host")
    runner = runner or _default_runner(s, cfg, text, cmds)
    try: res = runner(ha, source_dir=str(work))
    except Exception as exc: res = _after_runner_error(s, rec, exc)
    return _finish(s, rec, ha, base_texts, res, "bridge", clock, recovered=False)


def _native_started(rec):
    from . import harness_proxy as HP
    if not rec.get("inv_dir"): return False
    d = Path(rec["inv_dir"])
    if (d / "events.jsonl").exists() or (d / "result.json").exists(): return True
    return any(r.get("state") not in (None, "REFUSED", "NOT_SENT") for r in HP.read_ledger(d / "proxy-ledger.jsonl"))


def _after_runner_error(s, rec, exc):
    """A runner exception: a completed route result.json still counts; a KNOWN refusal (HA.RequestInvalid or RL.Refused, which includes DA.DiskRefused) before any native/model effect is a
    provable refusal; anything else is UNKNOWN (never redispatched). A disk refusal is re-raised as itself so the ordinary source parks BLOCKED(disk) with its wake."""
    got = _read_route_output(rec)
    if got is not None:
        _update(s, rec["invocation_id"], lambda r: None, "harness.runner_exception_after_result", {"error": f"{type(exc).__name__}: {str(exc)[:200]}"})
        return got
    if isinstance(exc, (HA.RequestInvalid, RL.Refused)) and not _native_started(rec):
        _update(s, rec["invocation_id"], lambda r: _state(r, "REFUSED", f"{type(exc).__name__}: {str(exc)[:200]}"), "harness.refused_before_effect", {"error": str(exc)[:300], "kind": type(exc).__name__})
        if isinstance(exc, DA.DiskRefused): raise exc
        raise _blocked(f"the native route refused before any model or native effect: {exc}", "fix the cause and run the job again; a fresh invocation is allowed because nothing ran", "model") from None
    _update(s, rec["invocation_id"], lambda r: _state(r, "UNKNOWN", f"{type(exc).__name__}: {str(exc)[:200]}"), "harness.runner_failed_unknown", {"error": f"{type(exc).__name__}: {str(exc)[:300]}"})
    raise _needs(f"native route for {rec['invocation_id']} ended abnormally ({type(exc).__name__}) and may have run: it is not dispatched again", "inspect the native state dir and proxy ledger, then reconcile with operator evidence") from None


def _read_route_output(rec):
    p = rec.get("result_path")
    if not p or not os.path.isfile(p): return None
    try: return json.loads(Path(p).read_bytes())
    except (OSError, ValueError): return None


# ------------------------------------------------------------------ judging, recording, delivering
def _finish(s, rec, ha, base_texts, res, origin, clock, *, recovered, ident=None):
    """Validate a native result against its OWN immutable request, record it durably (immutable), then adopt it into the live source job if the identity still matches."""
    iid = rec["invocation_id"]
    verdict, why = HA.check_result(ha, res, HA.current_of(ha), base_texts=base_texts)
    ref = s.put_artifact({"kind": "harness_native_result", "invocation_id": iid, "native_request_digest": ha.digest, "origin": origin, "result": res})
    if verdict != "CURRENT":
        _update(s, iid, lambda r: (r.update(evidence_result_ref=ref), _state(r, "INVALID", "; ".join(why)[:300])), "harness.invalid_result", {"reasons": why, "result_ref": ref})
        raise _needs(f"native result for {iid} does not match its own request ({'; '.join(why)[:200]}); kept as evidence, not accepted and not re-run", "inspect the result evidence; --redo only after the native work is confirmed stopped")
    if res.get("status") == "UNKNOWN":
        _update(s, iid, lambda r: (r.update(result_ref=ref, result_digest=_sha(_canon(res)), result_status="UNKNOWN", origin=origin), _state(r, "UNKNOWN", "native outcome unknown; hold retained")), "harness.result_unknown", {"result_ref": ref})
        raise _needs(f"native outcome of {iid} is UNKNOWN (an upstream call or evidence writer is unresolved); the disk/model holds stay charged and it is never replayed", "confirm the model call and native tree finished, then reconcile with evidence")
    def keep(r):
        if r.get("result_ref"):
            if r["result_digest"] != _sha(_canon(res)): r.setdefault("conflicting_results", []).append(ref)   # the original stays immutable
            return
        r.update(result_ref=ref, result_digest=_sha(_canon(res)), result_status=res["status"], origin=origin); _state(r, "RESULT_RECORDED", origin)
    rec = _update(s, iid, keep, "harness.result_recorded", {"result_ref": ref, "status": res["status"], "origin": origin, "native_request_digest": ha.digest})
    if rec["result_ref"] != ref: res = s.read_artifact(rec["result_ref"])["result"]
    return _adopt(s, rec, ha, base_texts, res, recovered=recovered)


def _adopt(s, rec, ha, base_texts, res, *, recovered):
    jid, iid = rec["task_id"], rec["invocation_id"]
    job = s.get(SW.JOB + jid)
    bad = _identity_problems(job, rec)
    if not bad: bad = _context_problems(s, job, rec.get("source_packet_ref") or s.read_artifact(rec["request_ref"]).get("source_packet_ref"))
    if bad:
        _update(s, iid, lambda r: _state(r, "LATE", "; ".join(bad)[:300]) if r["state"] == "RESULT_RECORDED" else None, "harness.late_result", {"reasons": bad, "result_ref": rec["result_ref"]})
        raise Fenced(f"native result for {iid} is late evidence only: {'; '.join(bad)}")
    cur = _jobfence(job); was = rec["fence"]
    moved = (cur["owner"], cur["generation"]) != (was["owner"], was["generation"])
    if not recovered and moved:   # the producing owner was displaced while the native run finished: keep the result for the fresh generation to adopt
        _evidence(s, rec, "harness.completed_displaced", {"invocation_id": iid, "from": was, "current": cur, "result_ref": rec["result_ref"]})
        raise Fenced(f"owner/generation moved from {was['generation']} to {cur['generation']} while {iid} ran: the result is recorded and adoptable by the current generation")
    if recovered:
        _caller_fence(job)
        if moved and not any(x["to_generation"] == cur["generation"] for x in rec["reattachments"]):
            _update(s, iid, lambda r: r["reattachments"].append({"at": _now(), "from_generation": was["generation"], "from_owner": was["owner"], "to_generation": cur["generation"], "to_owner": cur["owner"],
                                                                    "requirement_revision": rec["requirement_revision"], "operation_id": rec["operation_id"], "current_invocation": iid}),
                    "harness.reattached", {"from_generation": was["generation"], "to_generation": cur["generation"], "result_ref": rec["result_ref"]})
    return _shape(s, rec, ha, res, job, recovered=recovered)


def _usage(res):
    u, st = res.get("usage") or {}, res.get("status")
    out = {"in": None, "out": None, "coverage": "unknown", "semantics": u.get("semantics") or u.get("authoritative"), "calls": u.get("calls"), "known_in": u.get("known_in"), "known_out": u.get("known_out"), "added_to_gateway": False}
    if res.get("route") in HA.T3_PROVIDER:
        out.update(semantics="t3_thread_usage_not_booked_as_local_model_usage", t3_reported=u.get("raw"))
        return out
    ok = lambda v: type(v) is int and v >= 0
    if u.get("coverage") == "complete" and ok(u.get("in")) and ok(u.get("out")): out.update(coverage="complete", **{"in": u["in"], "out": u["out"]})
    elif u.get("coverage") == "none" and u.get("calls") == 0 and not u.get("frozen") and st in ("OK", "NO_CHANGE", "FAILED", "VIOLATION", "TIMEOUT"): out.update(coverage="complete", **{"in": 0, "out": 0})   # proxy ledger proves no model call
    else: out.update(coverage=u.get("coverage") or "unknown")
    return out


def _plan_preview(s, rec, res, job):
    """Label (never replace) the source's own newline-preserving planned hashes against the native hashes. Read-only; the ordinary apply path stays authoritative."""
    if res.get("status") != "OK" or not res.get("edits"): return None
    try:
        c = s.read_artifact(job["contract_ref"]); jd = Path(s.read_artifact(rec["request_ref"])["source_request"]["base"]["workspace"]).parent
        new = SW._plan_edits(c, jd, res["edits"])
    except Exception as e: return {"available": False, "error": f"{type(e).__name__}: {str(e)[:200]}"}
    planned, native = {r: _sha(t.encode("utf-8")) for r, t in new.items()}, {e["file"]: _sha(e["replace"].encode("utf-8")) for e in res["edits"]}
    return {"available": True, "planned_sha256": planned, "native_sha256": native, "differs_from_native": planned != native,
            "note": "planned = what source _plan_edits will write (it preserves CRLF); native = the harness output. The native resulting_hash is NOT the delivered source hash when these differ."}


def lease_facts(s, ids):
    """Exact canonical-ledger facts for the harness lease ids a result names. Read-only; fixture rf- ids read the caller's store. A T3/fixture result with no leases -> []. A lease that cannot be read is
    reported with its error rather than hiding the provenance gap."""
    out = []
    for rid in dict.fromkeys(i for i in (ids or []) if isinstance(i, str)):
        try:
            st, owned, k = RL._anchor(s, rid.startswith("rf-"))
            try: l = st.get(k.LEASE + rid)
            finally: RL._release(st, owned)
        except (RL.Refused, OSError, KeyError, ValueError) as e:
            out.append({"rid": rid, "found": False, "error": f"{type(e).__name__}: {str(e)[:160]}"}); continue
        if not l: out.append({"rid": rid, "found": False, "error": "no such lease in the accounting ledger"}); continue
        out.append({"rid": rid, "found": True, **{k2: l.get(k2) for k2 in ("op_key", "state", "category", "model_id", "context_length", "parallel", "resident_identity_sha256", "resident_config_sha256", "resident_capture_ref", "invocation_id", "completion_observed")}})
    return out


def _shape(s, rec, ha, res, job, *, recovered):
    act, nat = res.get("actual") or {}, res.get("native") or {}
    lease_ids = [i for i in dict.fromkeys(act.get("lease_ids") or []) if isinstance(i, str)]
    leases = lease_facts(s, lease_ids)
    ok = res["status"] == "OK"; sid = nat.get("session_id")
    models = act.get("response_models") or []
    started, ended = res.get("started_at"), res.get("ended_at")
    shape = {"schema": SCHEMA_RES, "task_id": rec["task_id"], "operation_id": rec["operation_id"], "invocation_id": rec["invocation_id"], "book_once_key": rec["invocation_id"],
             "requirement_revision": rec["requirement_revision"], "requirement_revision_harness": rec["requirement_revision_harness"],
             "source_request_digest": rec["source_request_digest"], "harness_request_digest": rec["harness_request_digest"], "native_request_digest": rec["native_request_digest"],
             "route": rec["route"], "execution_owner": rec["execution_owner"], "finish": "stop" if res["status"] in ("OK", "NO_CHANGE") else res["status"].lower(),
             "lease_ids": lease_ids, "leases": leases,
             "resident_identity_sha256": list(dict.fromkeys(l["resident_identity_sha256"] for l in leases if l.get("resident_identity_sha256"))),
             "model": (models[0] if len(models) == 1 else None) or act.get("actual_model") or act.get("requested_model"), "provider": act.get("provider_label_original"),
             "native": {"turn_id": f"{sid}:{nat.get('turn')}" if sid else None, "session_id": sid, "turn": nat.get("turn"), "cursor": res.get("event_cursor"), "task_id": nat.get("task_id"),
                        "provider_request_ids": act.get("provider_request_ids") or []},
             "usage": _usage(res), "active_s": round(ended - started, 3) if isinstance(started, (int, float)) and isinstance(ended, (int, float)) and ended >= started else None,
             "edits": res.get("edits") if ok else None, "diagnostic": None if ok else "; ".join(map(str, res.get("diagnostics") or [])) or f"harness {res['status']}: no edits",
             "output_refs": list(res.get("output_refs") or []), "check_refs": list(res.get("check_refs") or []), "patch_ref": None, "native_resulting_hash": res.get("resulting_hash"),
             "source_plan_preview": _plan_preview(s, rec, res, job), "result_ref": rec["result_ref"], "request_ref": rec["request_ref"], "origin": rec["origin"], "recovered": recovered,
             "fence_at_dispatch": rec["fence"], "reattachments": list(rec["reattachments"]), "ha_result": res, "ha_result_digest": rec["result_digest"]}
    if res["status"] == "NO_CHANGE": shape["diagnostic"] = "harness made no change"
    return shape


# ------------------------------------------------------------------ recover
def recover(store, source_identity, *, clock=_now):
    """-> the SAME raw result shape for the exact earlier invocation (hash-checked), None when no intent exists / the invocation was provably refused before any effect, or raises
    SW.NeedsReconciliation. Never mints an invocation, never starts a native run."""
    with _Open(store) as s: return _recover(s, source_identity, clock)


def _recover(s, ident, clock, reentry=False):
    need = ("operation_id", "invocation_id", "source_request_digest", "harness_request_digest")
    if not isinstance(ident, dict) or any(not isinstance(ident.get(k), str) or not ident[k] for k in ("operation_id", "invocation_id", "source_request_digest")): raise _blocked("malformed recovery identity", "fix the source caller", "model")
    rec = s.get(INV + ident["invocation_id"])
    if rec is None: return None                                                         # no durable intent: nothing was dispatched by this bridge
    for k in need:
        if ident.get(k) is not None and ident[k] != rec[k]:
            _evidence(s, rec, "harness.identity_mismatch", {"field": k, "stored": rec[k], "claimed": ident.get(k)})
            raise _needs(f"recovery identity mismatch on {k} for {rec['invocation_id']}: another call with similar text is never accepted", "inspect the invocation record and source step")
    iid, state = rec["invocation_id"], rec["state"]
    if state == "REFUSED": return None
    if state in ("SUPERSEDED", "LATE", "INVALID", "UNKNOWN"): raise _needs(f"invocation {iid} is {state} and is not dispatched again", "inspect its evidence; reconcile with operator evidence")
    ha, base_texts, _ = _load(s, rec)
    if state == "HOST_PENDING": raise _needs(f"invocation {iid} awaits a T3 host callback (request {rec['native_request_digest'][:12]}) and is not dispatched again", "coordinator: supply_host_result(store, invocation_id, receipts)")
    if state == "DISPATCHED":
        got = _read_route_output(rec)
        if got is None:
            _evidence(s, rec, "harness.lost_result", {"result_path": rec["result_path"], "reentry": reentry})
            raise _needs(f"harness invocation {iid} was dispatched and no durable result is provable: it is not dispatched again", "inspect the native state dir/proxy ledger/native session; reconcile with operator evidence")
        return _finish(s, rec, ha, base_texts, got, "route_output", clock, recovered=True)
    res = s.read_artifact(rec["result_ref"])["result"]
    if _sha(_canon(res)) != rec["result_digest"]: raise _needs(f"recorded result of {iid} fails its digest", "inspect the Store artifact")
    return _adopt(s, rec, ha, base_texts, res, recovered=True)


# ------------------------------------------------------------------ host callbacks (T3-owned routes) and operator supersede
def pending_requests(store):
    """Read-only list of host-callback requests awaiting the coordinator. Not a scheduler: it launches nothing."""
    with _Open(store) as s:
        out = []
        for row in s.db.execute("SELECT value FROM kv WHERE key LIKE ? ORDER BY key", (INV + "%",)).fetchall():
            r = json.loads(row["value"])
            if r.get("state") == "HOST_PENDING": out.append({k: r[k] for k in ("invocation_id", "operation_id", "task_id", "route", "requirement_revision", "native_request_digest", "request_ref", "host_request", "created_at")})
        return out


def supply_host_result(store, invocation_id, receipts, *, clock=_now):
    """Validate + persist the parent's delegate/read/control receipts for a pending host request. Stale (revision/operation/invocation moved), conflicting or LATE (received after the native
    request's deadline_ts) callbacks are evidence only. A result already durably recorded on time stays valid and recoverable after the deadline."""
    with _Open(store) as s:
        rec = s.get(INV + invocation_id)
        if rec is None or not rec.get("host_request"): raise HA.RequestInvalid(f"no host-callback request {invocation_id!r}")
        rd = _sha(_canon(receipts))
        if rec["state"] != "HOST_PENDING":
            same = rec.get("host_receipts_digest") == rd
            _evidence(s, rec, "harness.host_callback_ignored", {"state": rec["state"], "same_receipts": same, "receipts_digest": rd})
            return {"accepted": same, "duplicate": same, "reason": None if same else f"invocation is {rec['state']}; its original result is immutable", "result_ref": rec.get("result_ref")}
        job = s.get(SW.JOB + rec["task_id"])
        bad = _identity_problems(job, rec)
        if not bad and job: bad = _context_problems(s, job, s.read_artifact(rec["request_ref"]).get("source_packet_ref"))   # live basis, not echoed hashes alone
        if bad:
            ref = s.put_artifact({"kind": "harness_host_receipts_stale", "invocation_id": invocation_id, "receipts": receipts, "reasons": bad})   # the payload itself is immutable evidence
            _evidence(s, rec, "harness.stale_host_callback", {"reasons": bad, "receipts_digest": rd, "receipts_ref": ref})
            return {"accepted": False, "reason": "stale: " + "; ".join(bad), "result_ref": None, "receipts_ref": ref}
        ha, base_texts, _ = _load(s, rec)
        if clock() > ha.deadline_ts:
            ref = s.put_artifact({"kind": "harness_host_receipts_late", "invocation_id": invocation_id, "receipts": receipts, "deadline_ts": ha.deadline_ts})
            _update(s, invocation_id, lambda r: r.setdefault("late_host_receipts", []).append({"ref": ref, "digest": rd, "at": clock()}), "harness.late_host_callback",
                    {"deadline_ts": ha.deadline_ts, "received_at": clock(), "receipts_digest": rd, "receipts_ref": ref})
            return {"accepted": False, "late": True, "reason": f"late: received after the request deadline {ha.deadline_ts}; kept as evidence only (the invocation stays HOST_PENDING until superseded with evidence)", "result_ref": None, "receipts_ref": ref}
        res = HA.result_from_t3(ha, receipts, base_texts)                               # HostCallbackRequired if receipts are absent: nothing persisted
        verdict, why = HA.check_result(ha, res, HA.current_of(ha), base_texts=base_texts)
        ref = s.put_artifact({"kind": "harness_native_result", "invocation_id": invocation_id, "native_request_digest": ha.digest, "origin": "host", "result": res, "receipts_ref": s.put_artifact({"kind": "harness_host_receipts", "receipts": receipts})})
        if verdict != "CURRENT":
            _evidence(s, rec, "harness.invalid_host_result", {"reasons": why, "result_ref": ref})
            return {"accepted": False, "reason": "invalid: " + "; ".join(why), "result_ref": ref}
        def keep(r):
            r.update(result_ref=ref, result_digest=_sha(_canon(res)), result_status=res["status"], origin="host", host_receipts_digest=rd); _state(r, "RESULT_RECORDED", "host receipts validated")
        _update(s, invocation_id, keep, "harness.host_result_recorded", {"result_ref": ref, "status": res["status"], "receipts_digest": rd})
        return {"accepted": True, "duplicate": False, "result_ref": ref, "status": res["status"]}


PROOF_SCHEMA = "hive-harness-native-proof-v1"
NATIVE_TERMINAL = ("completed", "interrupted", "cancelled")
NATIVE_ID_KEYS = ("task_id", "session_id", "thread_id", "child_thread_id", "run_id")


def proof_template(rec):
    """What an operator/T3 parent must file (JSON) to retire an unresolved invocation: the observed TERMINAL native state, bound to this exact invocation and request."""
    nat = {"task_id": "<native task / session / thread id>", "terminal_state": "completed|interrupted|cancelled", "active_run_id": None, "cursor": "<last event cursor> or use \"ref\": \"<terminal receipt ref>\""}
    if rec["route"] in HA.T3_PROVIDER: nat.update(request_digest_echo=rec["native_request_digest"], provider=HA.T3_PROVIDER[rec["route"]])
    out = {"schema": PROOF_SCHEMA, "invocation_id": rec["invocation_id"], "task_id": rec["task_id"], "operation_id": rec["operation_id"], "route": rec["route"], "native_request_digest": rec["native_request_digest"],
           "native": nat, "observed_by": "<who observed it>", "observed_at": "<unix seconds>"}
    if rec["route"] not in HA.T3_PROVIDER: out.update(inv_dir=rec.get("inv_dir"), writers={"exited": True, "evidence": "<what shows the native tree and result writers exited>"})
    return out


def _provably_safe(s, rec):
    """Retiring needs NO native-exit proof only when a durable TERMINAL result already exists: a recorded result or a finished (non-UNKNOWN) route result.json. Nothing else is safe: a missing invocation
    dir, a parked job or a dead-looking owner do not prove the dispatching caller cannot still start the route (lease owner=None is not process death; the dispatcher's pid/start token is not
    persisted at intent, so a legacy/unknown dispatcher can never be proven dead). Everything else needs validated structured native exit proof."""
    if rec["state"] == "RESULT_RECORDED": return True
    if rec["route"] in HA.T3_PROVIDER: return False
    got = _read_route_output(rec)
    return got is not None and got.get("status") != "UNKNOWN"


def _known_host_ids(s, rec):
    ids = {}
    for late in rec.get("late_host_receipts", []):
        try: d = s.read_artifact(late["ref"])["receipts"].get("delegate") or {}
        except (KeyError, OSError, ValueError, AttributeError): continue
        for k in ("task_id", "child_thread_id"):
            if d.get(k): ids.setdefault(k, set()).add(d[k])
    return ids


def validate_native_proof(s, rec, proof):
    """-> normalized proof; raises ValueError listing every problem. A string, a bare claim, another invocation's proof, a non-terminal or still-active native run, or an identity that contradicts a
    receipt the bridge already holds is refused. Structure is verified here; the observation itself is the operator's / T3 parent's (it is persisted and hashed, never self-certifying)."""
    bad = []
    if isinstance(proof, list): proof = next((p for p in proof if isinstance(p, dict) and p.get("invocation_id") == rec["invocation_id"]), None)
    if not isinstance(proof, dict): raise ValueError(f"{rec['invocation_id']} is {rec['state']} and its native work is not proven stopped: file structured native exit proof (--native-proof FILE.json), e.g. {json.dumps(proof_template(rec))}")
    if proof.get("schema") != PROOF_SCHEMA: bad.append(f"schema must be {PROOF_SCHEMA}")
    for k in ("invocation_id", "task_id", "operation_id", "route", "native_request_digest"):
        if proof.get(k) != rec[k]: bad.append(f"{k} must be {rec[k]!r} (this invocation), not {proof.get(k)!r}")
    n = proof.get("native")
    if not isinstance(n, dict): bad.append("native object required")
    else:
        if n.get("terminal_state") not in NATIVE_TERMINAL: bad.append(f"native.terminal_state must be one of {NATIVE_TERMINAL}")
        if "active_run_id" not in n or n["active_run_id"] is not None: bad.append("native.active_run_id must be present and null (no run still active)")
        if not ((type(n.get("cursor")) is int and n["cursor"] >= 0) or (isinstance(n.get("ref"), str) and n["ref"].strip())): bad.append("native.cursor (int) or native.ref (terminal receipt ref) required")
        if not any(isinstance(n.get(k), str) and n[k].strip() for k in NATIVE_ID_KEYS): bad.append(f"native identity required: one of {NATIVE_ID_KEYS}")
        if rec["route"] in HA.T3_PROVIDER:
            if n.get("request_digest_echo") != rec["native_request_digest"]: bad.append("native.request_digest_echo must be this request's native digest (binds the T3 child to this invocation)")
            if n.get("provider") != HA.T3_PROVIDER[rec["route"]]: bad.append(f"native.provider must be {HA.T3_PROVIDER[rec['route']]!r}")
            for k, known in _known_host_ids(s, rec).items():   # every identity the bridge already holds must be named, and match: omitting one in favour of another does not bind
                if len(known) != 1: bad.append(f"host receipts already held name several {k} values {sorted(known)}: ambiguous, so no single proof can bind them")
                elif n.get(k) not in known: bad.append(f"native.{k} {n.get(k)!r} contradicts or omits the host receipt already held ({sorted(known)})")
        else:
            d = Path(rec["inv_dir"]) if rec.get("inv_dir") else None
            if proof.get("inv_dir") != rec.get("inv_dir"): bad.append(f"inv_dir must be {rec.get('inv_dir')!r}")
            w = proof.get("writers")
            if not (isinstance(w, dict) and w.get("exited") is True and isinstance(w.get("evidence"), str) and w["evidence"].strip()): bad.append("writers.exited must be true with writers.evidence naming what shows the native tree and result writers exited")
            if d and (d / "events.jsonl").is_file():
                try: sid = HA.parse_events((d / "events.jsonl").read_text(encoding="utf-8")).get("session_id")
                except (OSError, ValueError, KeyError): sid = None
                if sid and n.get("session_id") != sid: bad.append(f"native.session_id must be the retained native session {sid!r}")
    ob, at = proof.get("observed_by"), proof.get("observed_at")
    if not (isinstance(ob, str) and ob.strip()): bad.append("observed_by required")
    if not (isinstance(at, (int, float)) and not isinstance(at, bool) and 0 < at <= time.time() + 60): bad.append("observed_at must be unix seconds, not in the future")
    if bad: raise ValueError(f"native proof for {rec['invocation_id']} refused: " + "; ".join(bad))
    return proof


def _retire(s, rec, authority, evidence, proof, via, extra=None):
    """Mark ONE unresolved invocation SUPERSEDED, persisting + hashing the validated native proof. Evidence and history only: no hold is released and nothing is stopped."""
    info = {"authority": authority, "evidence": evidence, "via": via, **(extra or {})}
    if proof is not None:
        info.update(native_proof_sha256=_sha(_canon(proof)), native_proof_ref=s.put_artifact({"kind": "harness_native_proof", "invocation_id": rec["invocation_id"], "proof": proof, "sha256": _sha(_canon(proof))}))
    def f(r):
        _state(r, "SUPERSEDED", f"{authority}: {evidence}"[:300])
        if proof is not None: r.update(native_proof_ref=info["native_proof_ref"], native_proof_sha256=info["native_proof_sha256"])
    return _update(s, rec["invocation_id"], f, "harness.superseded", info)


def supersede(store, invocation_id, *, authority, evidence, native_proof=None):
    """Operator: abandon an invocation so another may start for the same operation. Records evidence only; it does NOT release disk/model holds or stop native work. An UNRESOLVED invocation
    (DISPATCHED/UNKNOWN/HOST_PENDING) needs validated structured native exit proof AND all its model/disk holds already settled/released; only a recorded result, a finished route output, or a local
    invocation that provably never started (or one already REFUSED/LATE/INVALID) is retired on authority + evidence alone."""
    if not (isinstance(authority, str) and authority.strip() and isinstance(evidence, str) and evidence.strip()): raise ValueError("supersede needs authority and evidence")
    with _Open(store) as s:
        rec = s.get(INV + invocation_id)
        if rec is None: raise KeyError(invocation_id)
        proof = None
        if rec["state"] in UNRESOLVED and not _provably_safe(s, rec):
            proof = validate_native_proof(s, rec, native_proof)
            h = open_holds(s, [invocation_id])
            if h["unreadable"]: raise ValueError("the resource ledger cannot be read, so the holds cannot be proven resolved: " + "; ".join(h["unreadable"]))
            if h["model"] or h["disk"]: raise ValueError("model/disk holds are still unresolved: " + "; ".join(f"{x['rid']} {x['state']} -> {x['next']}" for x in h["model"] + h["disk"]))
        return _retire(s, rec, authority, evidence, proof, "supersede")


def status(store, invocation_id):
    with _Open(store) as s: return s.get(INV + invocation_id)


# ------------------------------------------------------------------ operator controls: open holds, redo gate, hold reconciliation
def open_holds(store, invocation_ids, job_id=None):
    """-> {"model": [...], "disk": [...], "unreadable": [...]}: every UNSETTLED model lease / uncertain-or-live disk hold that belongs to these invocations in the canonical accounting ledger (a
    fixture store in fixture mode), plus the source job's own `<job>:disk` hold when `job_id` is given. A T3-owned invocation owns no local lease. Read-only. An unreadable ledger is reported, never treated as 'no holds'."""
    with _Open(store) as s:
        ids = [i for i in dict.fromkeys(invocation_ids) if (s.get(INV + i) or {}).get("route") not in HA.T3_PROVIDER]
        out = {"model": [], "disk": [], "unreadable": []}
        if not ids and not job_id: return out
        disk_ops = {f"harness-disk:{i}" for i in ids} | ({f"{job_id}:disk"} if job_id else set())
        try: st, owned, k = RL._anchor(s, None)
        except (RL.Refused, OSError, ValueError) as e:
            out["unreadable"].append(f"resource ledger: {type(e).__name__}: {str(e)[:200]}"); return out
        try:
            now = time.time()
            for rid in st.get(k.IDX, []):
                l = st.get(k.LEASE + rid)
                if l and l.get("category") == "coding_harness" and l["state"] != "SETTLED" and (l.get("invocation_id") in ids or any(str(l.get("op_key", "")).startswith(f"harness:{i}:") for i in ids)):
                    out["model"].append({"rid": rid, "state": l["state"], "op_key": l.get("op_key"), "completion_observed": l.get("completion_observed"),
                                         "next": f"hive --store <canonical-store> work harness-reconcile {rid} --authority <who> --evidence <completion proof>"})
            for rid in st.get(DA.IDX, []):
                l = st.get(DA.REC + rid)
                if l and str(l.get("op_key", "")) in disk_ops and DA._state(l, now) in DA.ACTIVE:
                    out["disk"].append({"rid": rid, "state": DA._state(l, now), "op_key": l["op_key"], "pid": l.get("pid"),
                                        "next": f"after verifying the native writer tree stopped: hive --store <canonical-store> work disk-release {rid} --authority <who> --evidence <proof>"})
        finally: RL._release(st, owned)
        return out


def redo_gate(store, job, step, *, decision, authority=None, evidence=None, native_proof=None):
    """Operator `work reconcile --redo|--accept` of a harness propose step. The old invocation's native/result writers and model/disk holds must be POSITIVELY resolved before new model work:
    - an invocation still unresolved (DISPATCHED/UNKNOWN/HOST_PENDING/RESULT_RECORDED), or any unsettled lease / uncertain disk hold of this operation, needs explicit operator authority + evidence;
    - and the holds themselves must already be settled/released through their own evidence paths (a dead Mind, a cancel request or this bare claim never release them);
    - an invocation whose native work is not provably stopped also needs validated structured native exit proof (`validate_native_proof`): a string never retires it, T3 or local;
    - only then are the unresolved bridge records SUPERSEDED (history, results and effects retained). -> report. Raises ValueError with the exact next command while anything is unresolved."""
    with _Open(store) as s:
        op = ((job.get("steps") or {}).get(step) or {}).get("operation_id")
        iids = list(s.get(OPS + op, [])) if op else []
        recs = [s.get(INV + i) for i in iids if s.get(INV + i)]
        unresolved = [r for r in recs if r["state"] in UNRESOLVED]
        holds = open_holds(s, iids, job["job_id"])
        report = {"operation_id": op, "decision": decision, "invocations": {r["invocation_id"]: r["state"] for r in recs}, "open_holds": holds, "superseded": []}
        if not unresolved and not (holds["model"] or holds["disk"] or holds["unreadable"]): return dict(report, gate="clear")
        cmd = f"hive --store {s.root} work reconcile {job['job_id']} --step {step} --{decision} --authority <who> --evidence <what proves the native work stopped> --native-proof <proof.json>"
        what = ", ".join(r["invocation_id"] + " is " + r["state"] for r in unresolved) or "open holds"
        if not (isinstance(authority, str) and authority.strip() and isinstance(evidence, str) and evidence.strip()):
            raise ValueError(f"{step} has an unresolved harness invocation or hold ({what}): a dead Mind or a bare request does not prove it stopped. "
                             f"Verify the native tree/session and result writers are stopped, settle the holds, then run: {cmd}")
        proofs = {r["invocation_id"]: validate_native_proof(s, r, native_proof) for r in unresolved if not _provably_safe(s, r)}
        if holds["unreadable"]: raise ValueError("the resource ledger cannot be read, so the holds cannot be proven resolved: " + "; ".join(holds["unreadable"]))
        if holds["model"] or holds["disk"]:
            raise ValueError("model/disk holds are still unresolved, so no new model work starts: " + "; ".join(f"{h['rid']} {h['state']} -> {h['next']}" for h in holds["model"] + holds["disk"]) + f". Then repeat: {cmd}")
        for r in unresolved:
            _retire(s, r, authority, evidence, proofs.get(r["invocation_id"]), f"reconcile --{decision}", {"holds_at_gate": "none open"})
            report["superseded"].append(r["invocation_id"])
        return dict(report, gate="authorized", authority=authority, evidence=evidence)


def reconcile_hold(store, rid, *, authority, evidence, input_tokens=None, output_tokens=None, active_seconds=None):
    """Operator: record completion evidence for one UNKNOWN coding_harness lease (existing resource_leases.reconcile_harness). Unmeasured usage stays booked at the full reservation."""
    if not (isinstance(authority, str) and authority.strip() and isinstance(evidence, str) and evidence.strip()): raise ValueError("harness-reconcile needs authority and evidence")
    with _Open(store) as s:
        l = RL.reconcile_harness(s, rid, evidence={"authority": authority, "evidence": evidence}, input_tokens=input_tokens, output_tokens=output_tokens, active_seconds=active_seconds)
        return {k: l.get(k) for k in ("rid", "state", "outcome", "op_key", "invocation_id", "completion_observed", "completion_evidence", "settled_usage")}


def inspect_invocation(store, invocation_id):
    """Record + the holds it still owns (read-only)."""
    with _Open(store) as s:
        rec = s.get(INV + invocation_id)
        if rec is None: raise KeyError(invocation_id)
        return {"invocation": rec, "open_holds": open_holds(s, [invocation_id], rec.get("task_id"))}
