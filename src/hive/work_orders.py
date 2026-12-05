"""Ordered, observed tool work on the existing Store and supervisor.

The mind selects from operator-declared actions. The body writes a private
candidate; the observer reopens it. Only whole, verified jobs teach a route.
Optional compositions use the existing local inference/resource gateway.
No new resource allowance, model loading or capability admission.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import time
import uuid

from . import operator_runtime as O
from .context_policy import ContextPolicy
from .storage import Store, _lease_alive, _start_token
from .task_packet import TaskPacketCompiler
from .usage_ledger import UsageLedger
from . import compositions as C

SCHEMA = "hive-work-order-v1"
JOB, INDEX, FLOWS, ROUTES = "workorder/job/", "workorder/jobs", "workorder/workflows", "workorder/routes/"
MAX_BYTES, MAX_FILES, PACKET_BYTES = 128 << 20, 4096, 8192
BUILTINS = {
    "hive.goal": {"file": "goal.json", "expect": "Admitted capabilities produce an independently verified deliverable.", "actions": {"run": None}},
}


class IntegrityError(ValueError):
    pass


class AdapterInterrupted(RuntimeError):
    pass


def _json(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _sha(x):
    return hashlib.sha256(x if isinstance(x, bytes) else _json(x).encode("utf-8")).hexdigest()


def _with(root, fn):
    s = root if isinstance(root, Store) else Store(root)
    try:
        return fn(s)
    finally:
        if s is not root:
            s.close()


def _linked(path):
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def manifest(root):
    """Bounded fingerprint of agreed inputs/outputs; hidden paths are excluded."""
    root = Path(root)
    if _linked(root):
        raise IntegrityError("linked input/output roots are not supported")
    root = root.resolve(strict=True)
    found, total = {}, 0
    if root.is_file():
        paths = [root]
    else:
        paths = []
        for dp, dirs, names in os.walk(root, followlinks=False):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            if any(_linked(Path(dp) / d) for d in dirs):
                raise IntegrityError("linked directories are not supported")
            paths.extend(Path(dp) / n for n in sorted(names) if not n.startswith("."))
            if len(paths) > MAX_FILES:
                raise ValueError("input/output exceeds 4096 files")
    for p in paths:
        if _linked(p) or not p.is_file() or (root.is_dir() and not p.resolve().is_relative_to(root)):
            raise IntegrityError("input/output contains an unsafe file")
        size = p.stat().st_size
        total += size
        if total > MAX_BYTES:
            raise ValueError("input/output exceeds 128 MiB")
        with p.open("rb") as stream:
            data = stream.read(size + 1)
        if len(data) != size:
            raise IntegrityError("file changed while being read")
        found[p.name if root.is_file() else p.relative_to(root).as_posix()] = _sha(data)
    return found


def _safe_name(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", value)) and value not in {".", ".."}


def _registry(path):
    if not path:
        return {"capabilities": {}, "pins": {}}
    p = Path(path).resolve(strict=True)
    obj = json.loads(p.read_text(encoding="utf-8-sig"))
    caps, pins = obj.get("capabilities"), {str(p): _sha(p.read_bytes())}
    if not isinstance(caps, dict) or len(caps) > 32:
        raise ValueError("registry needs at most 32 capabilities")
    from .site_tools import CAPABILITIES
    for name, spec in caps.items():
        if not _safe_name(name) or name in BUILTINS or name in CAPABILITIES:
            raise ValueError("registry cannot replace a built-in capability")
        if not _safe_name(spec.get("file")) or not isinstance(spec.get("expect"), str):
            raise ValueError("capability needs a simple output filename and expectation")
        actions = spec.get("actions")
        if not isinstance(actions, dict) or not 1 <= len(actions) <= 8 or not all(_safe_name(a) for a in actions):
            raise ValueError("capability needs 1..8 named actions")
        for argv in [*actions.values(), spec.get("verify")]:
            if not isinstance(argv, list) or not argv or not all(isinstance(x, str) for x in argv):
                raise ValueError("actions and verify must be argument lists")
            for i, arg in enumerate(argv):
                if arg == "{python}":
                    argv[i] = sys.executable
                elif (p.parent / arg).is_file():
                    local = (p.parent / arg).resolve()
                    argv[i], pins[str(local)] = str(local), _sha(local.read_bytes())
            exe = shutil.which(argv[0])
            if not exe:
                raise ValueError("adapter executable is unavailable: " + argv[0])
            exe = str(Path(exe).resolve(strict=True))
            argv[0], pins[exe] = exe, _sha(Path(exe).read_bytes())
        if not 1 <= spec.get("timeout_s", 60) <= 300:
            raise ValueError("adapter timeout_s must be 1..300")
    return {"capabilities": caps, "pins": pins, "cwd": str(p.parent)}


def _pins(reg):
    for name, digest in reg["pins"].items():
        if _sha(Path(name).read_bytes()) != digest:
            raise IntegrityError("registered tool changed since submission: " + name)


def _spec(name, reg):
    from .site_tools import CAPABILITIES
    return {**CAPABILITIES, **BUILTINS, **reg["capabilities"]}[name]


def submit(root, order, registry=None, *, frozen_registry=None):
    if not isinstance(order, dict) or order.get("schema", SCHEMA) != SCHEMA:
        raise ValueError("invalid work order schema")
    if not isinstance(order.get("goal"), str) or not 1 <= len(order["goal"]) <= 1200:
        raise ValueError("goal must contain 1..1200 characters")
    c = json.loads(_json(order))
    C.validate(c)
    c["schema"] = SCHEMA
    c["input"] = str(Path(c["input"]).absolute())
    reg = frozen_registry if frozen_registry is not None else _registry(registry)
    _pins(reg)
    if not isinstance(c.get("steps"), list) or not 1 <= len(c["steps"]) <= 12:
        raise ValueError("steps must contain 1..12 capabilities")
    for st in c["steps"]:
        spec = _spec(st["capability"], reg)
        if not isinstance(st.get("args", {}), dict) or len(_json(st.get("args", {})).encode("utf-8")) > 2048:
            raise ValueError("step args must be an object of at most 2048 UTF-8 bytes")
        if type(st.get("attempts", 3)) is not int or not 1 <= st.get("attempts", 3) <= 8:
            raise ValueError("step attempts must be 1..8")
        if st.get("action") and st["action"] not in spec["actions"]:
            raise ValueError("unknown initial action")
    if c.get("save_as") and not _safe_name(c["save_as"]):
        raise ValueError("save_as must be a simple workflow name")
    if type(c.get("wall_s", 600)) is not int or not 1 <= c.get("wall_s", 600) <= 1800:
        raise ValueError("wall_s must be 1..1800")
    if "disk_bytes" in c and (type(c["disk_bytes"]) is not int or c["disk_bytes"] < 0):
        raise ValueError("disk_bytes must be a non-negative incremental byte estimate")
    inp = manifest(c["input"])
    def go(s):
        source = Path(c["input"]).resolve()
        if s.root.resolve().is_relative_to(source) or source.is_relative_to(s.root.resolve()):
            raise ValueError("input and state store must not overlap")
        ref = s.put_artifact({"order": c, "registry": reg, "input_manifest": inp})
        jid = "wo-" + _sha(ref)[:16]
        with O._txn(s):
            existing = s.get(JOB + jid)
            if existing:
                return existing
            rec = {"job_id": jid, "kind": "work_order", "goal": c["goal"], "state": "QUEUED", "definition_ref": ref,
                   "cursor": 0, "steps": [], "lease": None, "blocker": None, "created_at": O._now(), "usage": {"model_calls": 0, "input_tokens": 0, "cached_tokens": 0, "output_tokens": 0, "active_s": 0.0}, "history": []}
            C.attach(s, rec, c, reg)
            s.set(JOB + jid, rec)
            s.set(INDEX, s.get(INDEX, []) + [jid])
        return rec
    return _with(root, go)


def inspect(root, jid):
    def go(s):
        j = s.get(JOB + jid)
        if j is None:
            raise KeyError(jid)
        return j
    return _with(root, go)


def list_jobs(root):
    return _with(root, lambda s: [{k: j[k] for k in ("job_id", "state", "goal", "cursor", "blocker", "usage")} for j in (s.get(JOB + x) for x in s.get(INDEX, []))])


def metrics(root):
    rows = list_jobs(root)
    accepted = sum(j["state"] == "VERIFIED" for j in rows)
    known = all(j["usage"]["model_calls"] is not None for j in rows)
    tokens = sum(sum(j["usage"][k] for k in ("input_tokens", "cached_tokens", "output_tokens")) for j in rows) if known else None
    return {"accepted_jobs": accepted, "processed_tokens": tokens,
            "accepted_per_10000_tokens": accepted * 10000 / tokens if tokens else None,
            "note": "zero-token deterministic runs have no token-efficiency ratio" if tokens == 0 else "unmetered external adapters are excluded from efficiency claims" if tokens is None else "reported token usage"}


def _live(j):
    l = j.get("lease") or {}
    return bool(l) and _lease_alive(l["pid"], l.get("token"), l.get("at"), time.time(), 1800)


def next_runnable(root):
    return _with(root, lambda s: next((i for i in s.get(INDEX, [])
        if ((j := s.get(JOB + i))["state"] in {"QUEUED", "PAUSED", "RUNNING"} or _disk_woken(j)) and not _live(j)), None))


def _disk_woken(j):
    from . import disk_admission as DA
    try:
        return j["state"] == "BLOCKED" and DA.wake_ready(j.get("disk_wake"))
    except OSError:
        return False


def _disk_demand(s, j, c, reg):
    """Reserve all remaining attempts before composition/tool execution.

    Bounds include output, tool temp files and per-job metadata on the Store's
    volume. Metadata outside the job output path receives no growth credit.
    External tools are trusted, so these are conservative planning estimates,
    not an OS quota; an operator declaration may increase, never lower, them.
    """
    source = Path(c["input"])
    files = manifest(source)  # same hidden-path and size boundary as the submitted input
    size = sum((source / name).stat().st_size for name in files) if source.is_dir() else source.stat().st_size
    total = 8 << 20  # retained request/check/usage evidence, including shared Store metadata
    for i, step in enumerate(c["steps"]):
        if i < j["cursor"]:
            continue
        used = len(j["steps"][i]["attempts"]) if i < len(j["steps"]) else 0
        attempts = max(0, step.get("attempts", 3) - used)
        # Native output/temp demand is larger than deterministic audit/ZIP work.
        margin = 64 << 20 if step["capability"] in reg["capabilities"] or step["capability"] == "hive.goal" else 4 << 20
        total += attempts * (size * 2 + margin)
    return [{"path": str(s.root.resolve() / "output" / "workorders" / j["job_id"]),
             "bytes": max(total, c.get("disk_bytes", 0)), "kind": "output"}]


def _mut(s, jid, owner, fn):
    with O._txn(s):
        j = s.get(JOB + jid)
        if owner is not None and (j.get("lease") or {}).get("owner") != owner:
            raise IntegrityError("work order lease moved")
        fn(j)
        s.set(JOB + jid, j)
    return j


def _paused(s):
    return (s.root / "STOP").exists() or bool((s.get("supervisor/control") or {}).get("pause"))


def _park(s, jid, owner, state, reason):
    def f(j):
        j.update(state=state, blocker=reason, lease=None)
        j["history"].append({"state": state, "reason": reason, "at": O._now()})
        if state == "VERIFIED":
            saved = s.read_artifact(j["definition_ref"])
            _remember(s, j, saved["order"], saved["registry"])
        C.terminal(s, j, state, reason)
    return _mut(s, jid, owner, f)


def _command(argv, packet, reg, timeout, stopped):
    """Trusted operator tools only. File stdio avoids inherited-pipe hangs."""
    from .experiment_compare import _new_job
    outdir = Path(packet["artifact"]).parent
    tag = uuid.uuid4().hex[:8]
    request, output, err = [outdir / (tag + n) for n in (".request.json", ".stdout", ".stderr")]
    request.write_text(_json(packet), encoding="utf-8")
    guard, proc = _new_job() if os.name == "nt" else None, None
    temp = outdir / "tmp"
    temp.mkdir(exist_ok=True)
    try:
        with request.open("rb") as fi, output.open("wb") as fo, err.open("wb") as fe:
            proc = subprocess.Popen(argv, cwd=reg["cwd"], stdin=fi, stdout=fo, stderr=fe, start_new_session=os.name != "nt",
                                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                                    env=dict(os.environ, TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp)))
            if guard and not guard[0](proc):
                proc.kill()
                raise AdapterInterrupted("could not attach adapter to process-tree guard; child outcome unknown")
            deadline = time.monotonic() + timeout
            while proc.poll() is None:
                if stopped() or time.monotonic() > deadline or max(output.stat().st_size, err.stat().st_size) > 65536:
                    raise AdapterInterrupted("adapter stopped, timed out or exceeded 64 KiB response limit; partial candidate retained")
                time.sleep(0.05)
        with output.open("rb") as stream:
            data = stream.read(65537)
        if len(data) > 65536:
            raise ValueError("adapter response exceeds 64 KiB")
        parsed = None
        try:
            parsed = json.loads(data) if data.strip() else {}
        except (ValueError, UnicodeError):
            pass
        if isinstance(parsed, dict) and isinstance(parsed.get("facts"), dict) and parsed["facts"].get("outcome_unknown") is True:
            raise AdapterInterrupted("adapter outcome unknown: " + str(parsed.get("discrepancy", "inspect retained candidate before retry"))[:500])
        if proc.returncode:
            with err.open("rb") as stream:
                error = stream.read(2000).decode("utf-8", errors="replace")[:500]
            raise RuntimeError("adapter exit " + str(proc.returncode) + ": " + error)
        return json.loads(data) if data.strip() else {}
    finally:
        try:
            if guard:
                if guard[1]() == 0:
                    raise OSError("process-tree guard did not close")
            elif proc:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            if proc:
                proc.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise AdapterInterrupted("adapter exit is unconfirmed: " + str(e)) from e


def _goal(s, packet, verify=False):
    from . import goal_runner as G
    p, a = Path(packet["artifact"]), packet["args"]
    sources = a.get("sources", ["."])
    contract, inputs = G.prepare(s.root, packet["input"], packet["goal"], sources, deliverable=a.get("deliverable"))
    if verify:
        saved = json.loads(p.read_text(encoding="utf-8"))
        contract = s.read_artifact(saved["contract_ref"])
        # Revalidate the current signed registry, including revocations and pins.
        problems = G.validate_plan(s, contract, saved["plan"])
        if problems:
            raise IntegrityError("admitted plan no longer eligible: " + "; ".join(problems))
        good = saved.get("state") == "VERIFIED" and bool(saved.get("deliverable"))
        for art in saved.get("deliverable") or []:
            registered = G.goal_artifact(s.root, art["ref"]) or O.task_artifact(s.root, art["ref"])
            if registered != art:
                raise IntegrityError("goal artifact no longer registered")
            path = (s.root / art["ref"]).resolve(strict=True)
            if not path.is_relative_to(s.root.resolve()):
                raise IntegrityError("goal artifact escapes state store")
            data = path.read_bytes()
            good = good and _sha(data) == art["sha256"]
        # Fresh observer execution reopens saved results through their pinned
        # independent oracle; a plan or receipt alone is not acceptance.
        replay = G.run_goal(s.root, contract, inputs, sources=sources, stored_plan=saved["plan"], timeout_cap=min(packet["remaining_s"], contract["budget"]["wall_s"]))
        good = good and replay.get("state") == "VERIFIED" and replay.get("deliverable") == saved.get("deliverable")
        return {"ok": good, "discrepancy": "" if good else "retained goal did not deliver verified artifacts", "facts": {"goal_id": saved.get("goal_id"), "state": replay.get("state"), "artifacts": saved.get("deliverable")}}
    rec = G.run_goal(s.root, contract, inputs, sources=sources, timeout_cap=min(packet["remaining_s"], contract["budget"]["wall_s"]))
    p.write_text(_json(rec), encoding="utf-8")
    if rec["state"] != "VERIFIED":
        raise IntegrityError("admitted goal refused: " + str(rec.get("reason") or rec["state"]))
    return rec


def _invoke(s, name, packet, reg, spec, verify=False):
    if name == "hive.goal":
        return _goal(s, packet, verify)
    if name in reg["capabilities"]:
        return _command(spec["verify"] if verify else spec["actions"][packet["action"]], packet, reg,
                        min(spec.get("timeout_s", 60), packet["remaining_s"]), lambda: (s.root / "STOP").exists())
    from . import site_tools
    return (site_tools.observe if verify else site_tools.execute)(name, packet)


def _signature(c, reg):
    return _sha({"steps": c["steps"], "registry": reg})


def _remember(s, j, c, reg):
    """Record successful evidence inside the terminal job transaction."""
    sig = _signature(c, reg)
    prior = s.get(ROUTES + sig, {"inputs": [], "jobs": []})
    inp = _sha(s.read_artifact(j["definition_ref"])["input_manifest"])
    prior["inputs"] = sorted(set(prior["inputs"] + [inp]))
    prior["jobs"] = sorted(set(prior["jobs"] + [j["job_id"]]))
    prior["actions"] = [st["attempts"][-1]["action"] for st in j["steps"]]
    s.set(ROUTES + sig, prior)
    name = c.get("save_as") or ("workflow-" + sig[:12] if len(prior["inputs"]) >= 2 else None)
    if name:
        flows = s.get(FLOWS, {})
        existing = flows.get(name)
        if existing and existing["signature"] != sig:
            raise ValueError("workflow name already has another definition")
        flows[name] = {"signature": sig, "goal": c["goal"], "steps": c["steps"], "wall_s": c.get("wall_s", 600), "registry": reg,
                       "disk_bytes": max(c.get("disk_bytes", 0), (existing or {}).get("disk_bytes", 0)),
                       "successful_inputs": len(prior["inputs"]), "evidence_jobs": prior["jobs"], "provenance": "repeated-verified-sequence" if len(prior["inputs"]) >= 2 else "operator-named-sequence"}
        s.set(FLOWS, flows)


def workflows(root):
    return _with(root, lambda s: s.get(FLOWS, {}))


def reuse(root, name, source, goal=None):
    f = workflows(root)[name]
    return submit(root, {"goal": goal or f["goal"], "input": source, "steps": f["steps"], "save_as": name, "wall_s": f["wall_s"], "disk_bytes": f.get("disk_bytes", 0)}, frozen_registry=f["registry"])


def run_job(root, jid, *, max_steps=None):
    if max_steps is not None and (type(max_steps) is not int or max_steps < 1):
        raise ValueError("max_steps must be a positive integer")
    def go(s):
        j = inspect(s, jid)
        if j["state"] == "VERIFIED" or (j["state"] == "BLOCKED" and not _disk_woken(j)) or _live(j):
            return j
        if _paused(s):
            return j
        owner = uuid.uuid4().hex
        def claim(r):
            if (r["state"] not in {"QUEUED", "PAUSED", "RUNNING"} and not _disk_woken(r)) or _live(r):
                return
            previous = r["state"]
            r.update(state="RUNNING", lease={"owner": owner, "pid": os.getpid(), "token": _start_token(os.getpid()), "at": time.time()}, blocker=None)
            r["history"].append({"state": "RUNNING", "reason": f"execution claimed from {previous}",
                                 "at": O._now(), "lease": dict(r["lease"])})
        j = _mut(s, jid, None, claim)
        if (j.get("lease") or {}).get("owner") != owner:
            return j
        first_cursor = j["cursor"]
        from . import disk_admission as DA
        disk_lease, disk_outcome = None, "unknown"
        try:
            saved = s.read_artifact(j["definition_ref"])
            c, reg = saved["order"], saved["registry"]
            _pins(reg)
            if manifest(c["input"]) != saved["input_manifest"]:
                raise IntegrityError("input changed since submission")
            try:
                disk_lease = DA.reserve(s, f"{jid}:disk", _disk_demand(s, j, c, reg))
            except DA.DiskRefused as e:
                _mut(s, jid, owner, lambda r: r.update(disk_wake=e.wake))
                return _park(s, jid, owner, "BLOCKED", f"disk admission: {e}")
            _mut(s, jid, owner, lambda r: r.update(disk_wake=None, disk_lease=disk_lease["rid"]))
            disk_outcome = "ok"
            policy = ContextPolicy(store_root=s.root)
            route = (s.get(ROUTES + _signature(c, reg), {}).get("actions", [])
                     if c.get("composition", {}).get("use_memory", True) else [])
            # Completed outputs remain immutable across workers/restarts.
            for st in j["steps"]:
                if st.get("accepted") and manifest(Path(st["accepted"]).parent) != st["output_manifest"]:
                    raise IntegrityError("a completed step artifact changed")
            # An interrupted checker resumes from the persisted observation;
            # it never repeats an already completed body action.
            for step_index, st in enumerate(j["steps"]):
                for attempt_index, prior in enumerate(st["attempts"]):
                    if prior["state"] in {"ACCEPTED", "REJECTED"}:
                        C.observe(s, jid, step_index, attempt_index + 1, prior["observation"])
            while True:
                j = inspect(s, jid)
                i = j["cursor"]
                if i == len(c["steps"]):
                    return _park(s, jid, owner, "VERIFIED", None)
                if max_steps is not None and i - first_cursor >= max_steps:
                    return _park(s, jid, owner, "PAUSED", "requested checkpoint reached")
                if _paused(s):
                    return _park(s, jid, owner, "PAUSED", "paused at a committed step boundary")
                if j["usage"]["active_s"] >= c.get("wall_s", 600):
                    return _park(s, jid, owner, "BLOCKED", "work order wall budget exhausted")
                raw = c["steps"][i]
                name, spec = raw["capability"], _spec(raw["capability"], reg)
                if len(j["steps"]) == i:
                    j = _mut(s, jid, owner, lambda r: r["steps"].append({"capability": name, "attempts": []}))
                attempts = j["steps"][i]["attempts"]
                if attempts and attempts[-1]["state"] == "RUNNING":
                    old = attempts[-1]
                    # A crash never grants a free attempt or refunds unknown time.
                    if name in reg["capabilities"] and not spec.get("repeat_safe"):
                        return _park(s, jid, owner, "BLOCKED", "interrupted adapter has unknown side effects; inspect before submitting another order")
                    _mut(s, jid, owner, lambda r: r["steps"][i]["attempts"][-1].update(state="INTERRUPTED", observation={"ok": False, "discrepancy": "worker interrupted; previous candidate is retained", "facts": {}}))
                    continue
                limit = raw.get("attempts", 3)
                if len(attempts) >= limit:
                    return _park(s, jid, owner, "BLOCKED", "step attempt budget exhausted: " + attempts[-1]["observation"]["discrepancy"])
                actions = list(spec["actions"])
                preferred = route[i] if i < len(route) else raw.get("action", actions[0])
                tried = {a["action"] for a in attempts if a["state"] != "INTERRUPTED"}
                action = preferred if preferred not in tried else next((a for a in actions if a not in tried), preferred if spec.get("can_revise") else None)
                if action is None:
                    return _park(s, jid, owner, "BLOCKED", "no remaining action: " + attempts[-1]["observation"]["discrepancy"])
                action = C.choose(s, jid, i, len(attempts) + 1, spec, action)
                j = inspect(s, jid)
                C.before_tool(s, jid)
                outdir = s.root.resolve() / "output" / "workorders" / jid / f"step-{i + 1}" / f"attempt-{len(attempts) + 1}"
                outdir.mkdir(parents=True, exist_ok=True)
                packet = {"goal": c["goal"], "input": c["input"], "args": raw.get("args", {}), "action": action, "expected": spec["expect"], "artifact": str(outdir / spec["file"]),
                          "prior_artifacts": [x["accepted"] for x in j["steps"] if x.get("accepted")],
                          "last_observation": {"discrepancy": attempts[-1].get("observation", {}).get("discrepancy", "")[:700], "evidence": str(s.root / attempts[-1]["observation_ref"])} if attempts and attempts[-1].get("observation_ref") else None,
                          "previous_attempt": attempts[-1]["artifact"] if attempts else None, "attempt": len(attempts) + 1, "remaining_attempts": limit - len(attempts) - 1}
                packet["remaining_s"] = c.get("wall_s", 600) - j["usage"]["active_s"]
                if len(_json(packet).encode("utf-8")) > PACKET_BYTES:
                    raise ValueError("work packet exceeds 8192 UTF-8 bytes; use artifact pointers")
                compiled = TaskPacketCompiler(policy).compile(task_id=jid, user_input=_json(packet), max_tokens=4096)
                gate = policy.preflight(task_id=jid, model_name="local-tool", requested_tokens=0, estimated_cost_usd=0)
                if not gate["eligible"]:
                    return _park(s, jid, owner, "BLOCKED", "; ".join(gate["reasons"]))
                packet_ref = s.put_artifact({"packet": packet, "compiled": compiled.as_dict(), "gate": gate})
                reserve = min(spec.get("timeout_s", 60) * 2, c.get("wall_s", 600) - j["usage"]["active_s"])
                external = name in reg["capabilities"]
                def begin(r):
                    r["steps"][i]["attempts"].append({"action": action, "artifact": packet["artifact"], "packet_ref": packet_ref, "state": "RUNNING", "reserved_s": reserve})
                    r["usage"]["active_s"] += reserve
                    # Mark opaque usage before dispatch, including crashes/STOP.
                    if external:
                        r["usage"]["external_accounting"] = "see adapter receipts; not measured by the tool runner"
                        for key in ("model_calls", "input_tokens", "cached_tokens", "output_tokens"):
                            r["usage"][key] = None
                _mut(s, jid, owner, begin)
                start = time.monotonic()
                available, fatal = packet["remaining_s"], False
                body_ref = None
                try:
                    disk_outcome = "unknown"
                    _pins(reg)
                    body_result = _invoke(s, name, packet, reg, spec)
                    body_ref = s.put_artifact(body_result or {})
                    packet["remaining_s"] -= time.monotonic() - start
                    if packet["remaining_s"] <= 0:
                        raise IntegrityError("work order wall budget exhausted during body")
                    observation = _invoke(s, name, packet, reg, spec, verify=True)
                    if (s.root / "STOP").exists():
                        raise AdapterInterrupted("STOP arrived during the attempt; candidate retained, not accepted")
                    if time.monotonic() - start > available:
                        raise IntegrityError("work order wall budget exhausted during observation")
                    if not isinstance(observation, dict) or type(observation.get("ok")) is not bool or not isinstance(observation.get("facts"), dict) or not isinstance(observation.get("discrepancy"), str):
                        raise ValueError("verifier must return ok, discrepancy and facts")
                    if observation["ok"] and not Path(packet["artifact"]).is_file():
                        raise ValueError("body did not write the declared artifact")
                    if manifest(c["input"]) != saved["input_manifest"]:
                        raise IntegrityError("input changed during execution")
                    disk_outcome = "ok"
                except AdapterInterrupted as e:
                    observation = {"ok": False, "discrepancy": str(e), "facts": {"uncertain": True}, "artifact": packet["artifact"]}
                    ref = s.put_artifact(observation)
                    _mut(s, jid, owner, lambda r: r["steps"][i]["attempts"][-1].update(state="INTERRUPTED", observation=observation, observation_ref=ref, body_ref=body_ref))
                    known = None if external else 0
                    UsageLedger(s.root / "workorder-usage.jsonl", policy.pricing).append({"task_id": jid, "step": i, "attempt": packet["attempt"], "model": "operator-tool" if external else "local-tool", "model_calls": known,
                        "fresh_input_tokens": known, "cached_read_tokens": known, "cache_write_tokens": known, "output_tokens": known, "cost_usd": known, "active_s": time.monotonic() - start, "reserved_s": reserve, "accepted": False, "interrupted": True, "observation_ref": ref})
                    return _park(s, jid, owner, "BLOCKED", str(e))
                except IntegrityError as e:
                    fatal = True
                    disk_outcome = "unknown" if external else "error"
                    observation = {"ok": False, "discrepancy": str(e), "facts": {"integrity_failure": True}}
                except Exception as e:
                    # _command has closed its process-tree guard and observed
                    # exit. Ordinary tool/check failures retain the repair loop;
                    # unconfirmed cleanup is typed AdapterInterrupted above.
                    disk_outcome = "error"
                    observation = {"ok": False, "discrepancy": f"{type(e).__name__}: {str(e)[:600]}", "facts": {}}
                elapsed = time.monotonic() - start
                observation["artifact"] = packet["artifact"]
                ref = s.put_artifact(observation)
                hashes = manifest(outdir)
                # An operator-registered subprocess is opaque. Never invent
                # zero model cost/tokens for it: preserve reported usage or
                # explicitly mark accounting unknown. Inference adapters must
                # still use HIVE's existing governed gateway and UsageLedger.
                def finish(r):
                    st = r["steps"][i]
                    st["attempts"][-1].update(state="ACCEPTED" if observation["ok"] else "REJECTED", observation=observation, observation_ref=ref, body_ref=body_ref)
                    r["usage"]["active_s"] += elapsed - reserve
                    if observation["ok"]:
                        st.update(accepted=packet["artifact"], output_manifest=hashes)
                        r["cursor"] += 1
                _mut(s, jid, owner, finish)
                known = None if external else 0
                UsageLedger(s.root / "workorder-usage.jsonl", policy.pricing).append({"task_id": jid, "step": i, "attempt": packet["attempt"], "model": "operator-tool" if external else "local-tool", "model_calls": known,
                    "fresh_input_tokens": known, "cached_read_tokens": known, "cache_write_tokens": known, "output_tokens": known, "cost_usd": known, "active_s": elapsed, "accepted": observation["ok"], "observation_ref": ref})
                if fatal:
                    return _park(s, jid, owner, "BLOCKED", observation["discrepancy"])
                C.observe(s, jid, i, packet["attempt"], observation)
        except Exception as e:
            return _park(s, jid, owner, "BLOCKED", f"{type(e).__name__}: {str(e)[:700]}")
        finally:
            if disk_lease is not None:
                DA.release(s, disk_lease["rid"], disk_outcome)
    return _with(root, go)


def retry(root, jid, reason):
    def go(s):
        def f(j):
            if _live(j) or j["state"] != "BLOCKED":
                raise ValueError("only an unowned blocked order can be retried")
            j.update(state="QUEUED", blocker=None)
            j["history"].append({"state": "QUEUED", "reason": reason, "at": O._now()})
        return _mut(s, jid, None, f)
    return _with(root, go)
