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
from . import resource_leases as RL
from .context_policy import ContextPolicy
from .storage import Store, Fenced, _lease_alive, _start_token, check_fence, open_store
from contextvars import ContextVar
from contextlib import contextmanager

_EXEC_FENCE = ContextVar("hive_work_order_fence", default=None)
from . import body_jobs as B
from .task_packet import TaskPacketCompiler
from .usage_ledger import UsageLedger
from . import compositions as C
from . import tool_descriptors as TD
from . import workflow_graph as WG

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


class BodyPlumbingInterrupted(AdapterInterrupted):
    """Mind-side failure: preserve the existing Body invocation for reattachment."""


class BudgetBreach(IntegrityError):
    """A per-task budget limit (task_budget.LIMITS) was passed mid-attempt; the park carries a written diagnosis."""
    def __init__(self, limit, message):
        super().__init__(message)
        self.limit = limit


@contextmanager
def _body_boundary(enabled):
    try:
        yield
    except (Fenced, IntegrityError, B.BodyFailed, B.BodyUncertain, AdapterInterrupted):
        raise
    except Exception as e:
        if enabled:
            raise BodyPlumbingInterrupted(f'Body plumbing error; effect unresolved: {type(e).__name__}: {str(e)[:500]}') from e
        raise


def _json(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _sha(x):
    return hashlib.sha256(x if isinstance(x, bytes) else _json(x).encode("utf-8")).hexdigest()


def _with(root, fn, *, passphrase=None, recovery_code=None):
    s = root if isinstance(root, Store) else open_store(root, passphrase=passphrase, recovery_code=recovery_code)
    try:
        return fn(s)
    finally:
        if s is not root:
            s.close()


def _linked(path):
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def confined_output(root, path):
    """Reject lexical/physical escapes and every existing redirect before creating anything."""
    base, target = Path(root).absolute(), Path(path).absolute()
    if not target.is_relative_to(base):
        raise IntegrityError("output escapes Store")
    for part in (target, *target.parents):
        try:
            if _linked(part):
                raise IntegrityError("linked output ancestor is not supported")
        except FileNotFoundError:
            continue
    if not target.resolve().is_relative_to(base.resolve()):
        raise IntegrityError("physical output escapes Store")
    return target


def _pantheon_problems(s, j):
    from . import pantheon_runtime as P
    try:
        P.execution_binding(s, j)
        return []
    except (ValueError, KeyError, OSError) as exc:
        return ["Pantheon binding refused: " + str(exc)]


def _assert_execution(s, j):
    bad = _pantheon_problems(s, j)
    if bad:
        raise IntegrityError("; ".join(bad))


def _gate_effect(s, jid, step, *, issue):
    """S08 gate at the shared executor boundary. A Pantheon-bound job (always, including through the legacy `work run` entry) may
    start a new effect only with an applicable current policy receipt: `issue=True` derives, journals and revalidates it (call outside any open
    transaction), `issue=False` only verifies it (safe inside the dispatch/effect transaction). Ordinary legacy jobs pass untouched."""
    from . import pantheon_policy as PP, pantheon_runtime as P
    try:
        if P.execution_binding(s, inspect(s, jid)) is None:
            return None
        if issue:
            PP.issue(s, jid, step)
        return PP.require(s, jid, step)
    except PP.PolicyDenied as exc:
        raise IntegrityError("S08 policy refused the effect: " + str(exc)[:600]) from None
    except (ValueError, KeyError, OSError) as exc:
        raise IntegrityError("S08 policy could not authenticate the effect: " + str(exc)[:400]) from None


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


def _builtin_caps():
    """Built-in tool modules: site.* (site_tools) and speech.* (speech_tools: fixed local grammar recognizer)."""
    from .site_tools import CAPABILITIES as SITE
    from .speech_tools import CAPABILITIES as SPEECH
    return {**SITE, **SPEECH}


def _registry(path):
    if not path:
        return {"capabilities": {}, "pins": {}}
    p = Path(path).resolve(strict=True)
    obj = json.loads(p.read_text(encoding="utf-8-sig"))
    caps, pins = obj.get("capabilities"), {str(p): _sha(p.read_bytes())}
    if not isinstance(caps, dict) or len(caps) > 32:
        raise ValueError("registry needs at most 32 capabilities")
    CAPABILITIES = _builtin_caps()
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
    return {**_builtin_caps(), **BUILTINS, **reg["capabilities"]}[name]


# ---------------------------------------------------------------- P07 live tool descriptors
_BUILTIN_IMPL = {"hive.goal": ("goal_runner.py", "work_orders.py"),   # site.* tools execute and verify in site_tools.py
                 "speech.transcribe": ("speech_tools.py", "windows_speech.ps1")}


def builtin_identity():
    """Built-in specs plus the freshly hashed implementation files that actually execute/verify each of them."""
    here = Path(__file__).resolve().parent
    specs = {**_builtin_caps(), **BUILTINS}
    return specs, {t: {"hive/" + f: _sha((here / f).read_bytes()) for f in _BUILTIN_IMPL.get(t, ("site_tools.py",))} for t in specs}


def tool_snapshot(reg):
    """Descriptor snapshot of a (possibly frozen/historical) registry plus the CURRENT built-in implementations."""
    specs, pins = builtin_identity()
    return TD.snapshot({"capabilities": reg.get("capabilities", {}), "pins": reg.get("pins", {})}, specs, pins)


def _registry_path(reg):
    """The original authorized registry file of a frozen registry: the pinned JSON in its cwd that declares capabilities."""
    cwd = reg.get("cwd")
    for p in sorted(reg.get("pins", {})):
        q = Path(p)
        if cwd and q.suffix.lower() == ".json" and str(q.parent) == cwd:
            try:
                if isinstance(json.loads(q.read_text(encoding="utf-8-sig")).get("capabilities"), dict):
                    return p
            except (OSError, ValueError, AttributeError):
                return p   # unreadable now: the fresh reload reports it as stale
    return None


def current_snapshot(reg, registry_path=None):
    """Fresh reload of the ORIGINAL authorized registry file (re-resolving executables and re-hashing pins) and built-ins."""
    path = registry_path or _registry_path(reg)
    if reg.get("capabilities") and not path:
        raise TD.DescriptorStale("the original authorized registry file cannot be located for a fresh reload")
    try:
        fresh = _registry(path) if path else {"capabilities": {}, "pins": {}}
    except (OSError, ValueError) as e:
        raise TD.DescriptorStale(f"authorized registry no longer loads: {type(e).__name__}: {str(e)[:300]}") from None
    return tool_snapshot(fresh)


def _tool_binding(s, reg, registry, c):
    snap = tool_snapshot(reg)
    auth = sorted(snap["tools"])   # the operator-declared registry plus built-ins is the authorization; TD never decides it
    proj = TD.project(snap, auth, {st["capability"] for st in c["steps"]})
    return {"schema": TD.PROJECTION_SCHEMA, "snapshot_revision": snap["revision"], "projection_ref": s.put_artifact(proj), "authorized": auth,
            "registry_path": str(Path(registry).resolve()) if registry else _registry_path(reg), "expansions": []}


def _selected(s, j, name):
    proj = s.read_artifact(j["tools"]["projection_ref"])
    d = proj["descriptors"].get(name)
    if d is None:
        raise IntegrityError(f"tool {name} is not in this job's selected tool subset; expand it first")
    return proj, d


def _tools_now(s, j, reg, name):
    """Reload the authorized registry + built-ins and assert the selected descriptor. -> (current snapshot, descriptor) or None (legacy job)."""
    if not j.get("tools"):
        return None
    _, d = _selected(s, j, name)
    try:
        cur = current_snapshot(reg, j["tools"].get("registry_path"))
        TD.assert_current(d, cur)
    except ValueError as e:
        raise IntegrityError(f"tool descriptor stale at dispatch: {str(e)[:400]}") from None
    return cur, d


def expand_tools(root, jid, requested, *, passphrase=None, recovery_code=None):
    """Expand the selected subset against the CURRENT descriptors. The projection is bound to one snapshot revision: after
    any registry/built-in change it is re-projected (every prior descriptor must still be byte-identical) before expanding."""
    def go(s):
        j = inspect(s, jid)
        if not j.get("tools"):
            raise ValueError(f"{jid} predates live tool descriptors")
        reg = s.read_artifact(j["definition_ref"])["registry"]
        proj = s.read_artifact(j["tools"]["projection_ref"])
        cur = current_snapshot(reg, j["tools"].get("registry_path"))
        auth = sorted(set(j["tools"]["authorized"]) & set(cur["tools"]))
        if proj["snapshot_revision"] != cur["revision"]:
            for d in proj["descriptors"].values():
                TD.assert_current(d, cur)
            proj = TD.project(cur, auth, proj["tool_ids"])
        new = TD.expand(cur, proj, set(requested), auth)
        ref = s.put_artifact(new)
        def f(r):
            if r["tools"]["projection_ref"] != j["tools"]["projection_ref"]:
                raise ValueError("tool projection moved concurrently; retry")
            r["tools"]["expansions"].append({"from": r["tools"]["projection_ref"], "to": ref, "requested": sorted(requested), "at": O._now()})
            r["tools"].update(projection_ref=ref, snapshot_revision=cur["revision"])
        _mut(s, jid, None, _ev("workorder.tools_expanded", f))
        return {"job_id": jid, "snapshot_revision": cur["revision"], "tool_ids": new["tool_ids"], "projection_ref": ref}
    return _with(root, go, passphrase=passphrase, recovery_code=recovery_code)


def body_preflight(s, inv):
    """Authoritative last check INSIDE the persistent Body, after runner registration and before the adapter starts:
    fresh registry/built-in descriptor, re-observed target binding and live dependency heads. -> list of problems."""
    if not str(inv.get("job_key", "")).startswith(JOB):
        return []
    j = s.get(inv["job_key"])
    if j is None:
        return ["work order record is missing"]
    step = next((st for st in j["steps"] for a in st["attempts"] if a.get("invocation_id") == inv["invocation_id"]), None)
    if step is None:
        return ["invocation is not the work order's committed attempt"]
    packet = s.read_artifact(inv["request_ref"])["packet"]
    reg, bad = s.read_artifact(j["definition_ref"])["registry"], []
    try:
        _pins(reg)
        _tools_now(s, j, reg, step["capability"])
    except IntegrityError as e:
        bad.append(str(e))
    try:
        WG.assert_target(s, packet.get("target_binding"), reobserve=True)
    except WG.StaleTarget as e:
        bad.append(str(e))
    try:
        confined_output(s.root, packet["artifact"])
    except IntegrityError as exc:
        bad.append(str(exc))
    return bad + _pantheon_problems(s, j) + WG.combine_problems(s, j, packet)


def _app_target(s, args):
    try:
        return WG.target_binding(s, args)
    except WG.StaleTarget as e:
        raise IntegrityError(str(e)) from None


def submit(root, order, registry=None, *, frozen_registry=None, binding=None, intent_id=None, graph=None, upstream=None, passphrase=None, recovery_code=None):
    """`binding` is optional campaign submission metadata (requirement/acceptance/checker identities). It is stored as an
    additive job field and is NOT part of the order, registry or input manifest, so the job id and input identity are unchanged."""
    if binding is not None and (not isinstance(binding, dict) or len(_json(binding).encode("utf-8")) > 16384):
        raise ValueError("binding must be a JSON object of at most 16 KiB")
    if not isinstance(order, dict) or order.get("schema", SCHEMA) != SCHEMA:
        raise ValueError("invalid work order schema")
    if not isinstance(order.get("goal"), str) or not 1 <= len(order["goal"]) <= 1200:
        raise ValueError("goal must contain 1..1200 characters")
    c = json.loads(_json(order))
    C.validate(c)
    c["schema"] = SCHEMA
    c["input"] = str(Path(c["input"]).absolute())
    if (registry is None and frozen_registry is None and intent_id and intent_id.startswith("pantheon-")
            and any(isinstance(st, dict) and str(st.get("capability", "")).startswith("pantheon.") for st in c.get("steps") or [])):
        # Bound Pantheon jobs get the deterministic operator registry derived from this checkout (never a caller-supplied path).
        from . import pantheon_operator_adapter as PA
        registry = str(PA.ensure_registry(root.root if isinstance(root, Store) else root))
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
    from . import task_budget as TB
    TB.from_order(c)   # P1-4: reject a malformed per-task budget at submit
    inp = manifest(c["input"])
    def go(s):
        source = Path(c["input"]).resolve()
        if s.root.resolve().is_relative_to(source) or source.is_relative_to(s.root.resolve()):
            raise ValueError("input and state store must not overlap")
        # graph/upstream are part of the definition: a dependent child bound to other dependency heads is another job
        pending = None
        if intent_id and intent_id.startswith("pantheon-"):
            prepared = s.get("pantheon/submit/" + intent_id[len("pantheon-"):])
            if not prepared or not prepared.get("submission_ref"):
                raise IntegrityError("reserved Pantheon submission needs an immutable prepared contract")
            pending = prepared["submission_ref"]
            submitted = s.read_artifact(pending)  # never a mutable pending flag alone
            if submitted.get("digest") != prepared.get("digest"):
                raise IntegrityError("Pantheon prepared submission pin mismatch")
        definition = {"order": c, "registry": reg, "input_manifest": inp, **({"graph": graph} if graph else {}), **({"upstream": upstream} if upstream else {})}
        identity_ref = s.put_artifact(definition)
        ref = s.put_artifact(dict(definition, pantheon_submission_ref=pending)) if pending else identity_ref
        jid = "wo-" + _sha(identity_ref)[:16]
        tools = _tool_binding(s, reg, registry, c)
        with O._txn(s):
            submission_key = "task/submission/" + intent_id if intent_id else None
            if submission_key and s.get(submission_key):
                return s.get(JOB + s.get(submission_key))
            existing = s.get(JOB + jid)
            if existing:
                if pending and not s.get("pantheon/bind/" + jid) and not s.read_artifact(existing["definition_ref"]).get("pantheon_submission_ref"):
                    raise IntegrityError("existing unbound legacy order cannot be converted while runnable; submit a distinct order")
                if submission_key: s.set(submission_key, jid)
                return existing
            rec = {"job_id": jid, "kind": "work_order", "goal": c["goal"], "state": "QUEUED", "definition_ref": ref,
                   "cursor": 0, "steps": [], "lease": None, "blocker": None, "created_at": O._now(), "usage": {"model_calls": 0, "input_tokens": 0, "cached_tokens": 0, "output_tokens": 0, "active_s": 0.0}, "history": [],
                   # P02 additive fields. `cursor` stays the step index; `event_cursor` is the typed-history position.
                   "requirement_revision": 1, "amendments": [], "desired_state": "RUNNING", "generation": 0, "controls": [],
                   "binding_ref": s.put_artifact(binding) if binding is not None else None,
                   "tools": tools}   # P07: selected live descriptors; re-asserted against a fresh reload at every dispatch
            if upstream:
                rec["upstream"] = upstream
            if graph:
                rec["graph"] = WG.initial(graph)
                s.set(WG.GRAPHS, s.get(WG.GRAPHS, []) + [jid])
            C.attach(s, rec, c, reg)
            rec = s.commit_in_txn(JOB + jid, fence=None, event_id="submit:" + jid, event_type="workorder.submitted",
                                  mutate=lambda r: r.update(rec), create=True)["record"]
            s.set(INDEX, s.get(INDEX, []) + [jid])
            if submission_key: s.set(submission_key, jid)
        return rec
    return _with(root, go, passphrase=passphrase, recovery_code=recovery_code)


def inspect(root, jid, *, passphrase=None, recovery_code=None):
    def go(s):
        j = s.get(JOB + jid)
        if j is None:
            raise KeyError(jid)
        return j
    return _with(root, go, passphrase=passphrase, recovery_code=recovery_code)


def _not_side(j):
    if j.get("kind") == "side_question":
        raise ValueError("side questions are controlled through hive.task_control, not work-order execution/control")


def list_jobs(root, *, passphrase=None, recovery_code=None):
    return _with(root, lambda s: [{k: j[k] for k in ("job_id", "state", "goal", "cursor", "blocker", "usage")} for j in (s.get(JOB + x) for x in s.get(INDEX, []))],
                 passphrase=passphrase, recovery_code=recovery_code)


def metrics(root, *, passphrase=None, recovery_code=None):
    rows = [j for j in list_jobs(root, passphrase=passphrase, recovery_code=recovery_code) if not j["job_id"].startswith("sq-")]   # side questions are not work orders
    accepted = sum(j["state"] == "VERIFIED" for j in rows)
    known = all(j["usage"]["model_calls"] is not None for j in rows)
    tokens = sum(sum(j["usage"][k] for k in ("input_tokens", "cached_tokens", "output_tokens")) for j in rows) if known else None
    return {"accepted_jobs": accepted, "processed_tokens": tokens,
            "accepted_per_10000_tokens": accepted * 10000 / tokens if tokens else None,
            "note": "zero-token deterministic runs have no token-efficiency ratio" if tokens == 0 else "unmetered external adapters are excluded from efficiency claims" if tokens is None else "reported token usage"}


def _live(j):
    l = j.get("lease") or {}
    return bool(l) and _lease_alive(l["pid"], l.get("token"), l.get("at"), time.time(), 1800)


def _held(j):
    """An explicit operator pause/cancel is held across restarts; only a matching resume (or retry) releases it.
    A finite checkpoint or a global supervisor pause parks PAUSED with desired_state RUNNING and resumes normally."""
    return j.get("desired_state", "RUNNING") != "RUNNING" and j["state"] != "RUNNING"


def next_runnable(root, *, passphrase=None, recovery_code=None):
    return _with(root, lambda s: next((i for i in s.get(INDEX, []) if not i.startswith("sq-")   # side children run only via side_tasks.drain
        if ((j := s.get(JOB + i))["state"] in {"QUEUED", "PAUSED", "RUNNING"} or _disk_woken(j)) and not _live(j) and not _held(j) and not WG.combine_blocked(j) and not _pantheon_problems(s, j)), None),
                 passphrase=passphrase, recovery_code=recovery_code)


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


def _ev(event_type, fn):
    """Name the typed event a mutation commits (kept on the function so _mut keeps its 4-argument shape)."""
    fn.event_type = event_type
    return fn


def _mut(s, jid, owner, fn):
    """Fenced, typed commit of one work-order record. `owner` is None (operator/claim authority), a legacy owner string,
    or the full fence {owner, generation, requirement_revision} held by the current execution."""
    fence = owner if isinstance(owner, dict) or owner is None else {"owner": owner}
    with O._txn(s):
        try:
            out = s.commit_in_txn(JOB + jid, fence=fence, event_id=uuid.uuid4().hex,
                                  event_type=getattr(fn, "event_type", "workorder.mutated"), mutate=fn)
        except Fenced as e:
            if "owner" in str(e).split(":")[0]:
                raise IntegrityError("work order lease moved") from e
            raise
    return out["record"]


def _paused(s):
    return (s.root / "STOP").exists() or bool((s.get("supervisor/control") or {}).get("pause"))


def _park(s, jid, owner, state, reason):
    def f(j):
        j.update(state=state, blocker=reason, lease=None)
        j["history"].append({"state": state, "reason": reason, "at": O._now()})
        if state == "PAUSED" and j.get("desired_state") == "PAUSED":
            for ctl in j.get("controls", []):
                if ctl["intent_id"] == j.get("held_pause") and not ctl.get("acknowledged_at"):
                    ctl.update(acknowledged_at=O._now(), status="HELD")
        if state == "BLOCKED" and j.get("desired_state") == "CANCELLED":
            for ctl in j.get("controls", []):
                if ctl["kind"] == "cancel" and not ctl.get("acknowledged_at"):
                    ctl.update(acknowledged_at=O._now(), status="ACKNOWLEDGED")
        if state == "VERIFIED":
            saved = s.read_artifact(j["definition_ref"])
            final = WG.final_problems(s, j)   # atomic with the integrated head
            if final:
                raise IntegrityError("final integration recheck refused inside the VERIFIED transaction: " + "; ".join(final)[:500])
            _remember(s, j, saved["order"], saved["registry"])
            WG.integrated(j)
        C.terminal(s, j, state, reason)
    rec = _mut(s, jid, owner, _ev("workorder.parked." + state.lower(), f))
    if state in ("VERIFIED", "BLOCKED", "FAILED", "CANCELLED"):
        # P1-6 run ledger row. ponytail: one row per task, so a BLOCKED job resumed later keeps its first (parked) row.
        try:
            from . import run_ledger as RL
            RL.record_terminal(s, rec)
        except Exception:  # a ledger error must never fail the job; recover() backfills
            pass
    return rec


def _breach_park(s, jid, fence, breach):
    """P1-4: park BLOCKED with a written diagnosis file (task_budget.write_diagnosis) as the reason. Never an infinite loop."""
    from . import task_budget as TB
    return _park(s, jid, fence, "BLOCKED", TB.write_diagnosis(s.root, inspect(s, jid), breach))


def _budget_remaining_usd(s, j, c, policy):
    from . import task_budget as TB
    cap = TB.from_order(c).paid_usd
    return None if cap is None else max(0.0, cap - TB.measure(s.root, j, policy)["paid_usd"])


def approve(root, jid, approval_class, by, why=None, *, passphrase=None, recovery_code=None):
    """Operator approval of one class (DESTRUCTIVE, EXTERNAL_DEPLOY, SENSITIVE_DATA, OVERSPEND) for this job; then `retry` resumes it."""
    from .approval_classes import ApprovalClass
    cls = ApprovalClass(approval_class)
    if cls is ApprovalClass.ROUTINE or not isinstance(by, str) or not by.strip():
        raise ValueError("approve needs a non-routine class and an approver")
    def go(s):
        def f(j):
            _not_side(j)
            j["approvals"] = sorted(set(j.get("approvals", [])) | {cls.value})
            j["history"].append({"state": j["state"], "reason": f"approved {cls.value} by {by}" + (f": {why}" if why else ""), "at": O._now()})
        return _mut(s, jid, None, _ev("workorder.approved", f))
    return _with(root, go, passphrase=passphrase, recovery_code=recovery_code)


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
    confined_output(s.root, packet["artifact"])
    if name == "hive.goal":
        return _goal(s, packet, verify)
    if name in reg["capabilities"]:
        return _command(spec["verify"] if verify else spec["actions"][packet["action"]], packet, reg,
                        min(spec.get("timeout_s", 60), packet["remaining_s"]), lambda: (s.root / "STOP").exists())
    from . import site_tools, speech_tools
    mod = speech_tools if name.startswith("speech.") else site_tools
    return (mod.observe if verify else mod.execute)(name, dict(packet, store_output_root=str(s.root.absolute())))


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


def workflows(root, *, passphrase=None, recovery_code=None):
    return _with(root, lambda s: s.get(FLOWS, {}), passphrase=passphrase, recovery_code=recovery_code)


def reuse(root, name, source, goal=None, *, passphrase=None, recovery_code=None):
    f = workflows(root, passphrase=passphrase, recovery_code=recovery_code)[name]
    return submit(root, {"goal": goal or f["goal"], "input": source, "steps": f["steps"], "save_as": name, "wall_s": f["wall_s"], "disk_bytes": f.get("disk_bytes", 0)},
                  frozen_registry=f["registry"], passphrase=passphrase, recovery_code=recovery_code)


def _persistent(name, reg, spec):
    """Non-repeat-safe operator adapters run as a persistent Body (outlives the Mind); others keep the guarded _command."""
    return name in reg["capabilities"] and bool(spec.get("persistent_body", not spec.get("repeat_safe")))


def _stale(s, jid, owner, e):
    """A stale execution keeps its late result as immutable evidence; it never changes current state. If only the
    requirement revision moved under a still-current owner, that owner yields its lease so a fresh claim re-fences."""
    s.record_evidence(jid, "workorder.stale_writer", {"job_id": jid, "owner": owner, "error": str(e)[:300], "at": O._now()})
    try:
        def f(r):
            if (r.get("lease") or {}).get("owner") == owner:
                r["lease"] = None
                r["history"].append({"state": r["state"], "reason": "requirement revision changed; lease yielded for re-fencing", "at": O._now()})
        _mut(s, jid, None, _ev("workorder.lease_yielded", f))
    except Exception:
        pass
    return inspect(s, jid)


def run_job(root, jid, *, max_steps=None, passphrase=None, recovery_code=None):
    if max_steps is not None and (type(max_steps) is not int or max_steps < 1):
        raise ValueError("max_steps must be a positive integer")
    def go(s):
        j = inspect(s, jid)
        _not_side(j)
        if j["state"] == "VERIFIED" or (j["state"] == "BLOCKED" and not _disk_woken(j)) or _live(j) or _held(j):
            return j
        if _paused(s) or WG.combine_blocked(j):
            return j
        if _pantheon_problems(s, j):
            return j
        owner = uuid.uuid4().hex
        def claim(r):
            _assert_execution(s, r)
            if (r["state"] not in {"QUEUED", "PAUSED", "RUNNING"} and not _disk_woken(r)) or _live(r) or _held(r) or WG.combine_blocked(r):
                return
            previous = r["state"]
            r["generation"] = r.get("generation", 0) + 1
            r.update(state="RUNNING", lease={"owner": owner, "pid": os.getpid(), "token": _start_token(os.getpid()), "at": time.time(),
                                             "generation": r["generation"]}, blocker=None)
            r.setdefault("requirement_revision", 1)
            r["history"].append({"state": "RUNNING", "reason": f"execution claimed from {previous}",
                                 "at": O._now(), "lease": dict(r["lease"])})
        j = _mut(s, jid, None, _ev("workorder.claimed", claim))
        if (j.get("lease") or {}).get("owner") != owner:
            return j
        fence = {"owner": owner, "generation": j["lease"]["generation"], "requirement_revision": j["requirement_revision"]}
        first_cursor = j["cursor"]
        from . import disk_admission as DA
        disk_lease, disk_outcome = None, "unknown"
        execution_token = _EXEC_FENCE.set({"job_id": jid, **fence})
        def admit_disk(j, c, reg):
            nonlocal disk_lease
            try:
                disk_lease = DA.reserve(s, f"{jid}:disk", _disk_demand(s, j, c, reg))
            except DA.DiskRefused as e:
                _mut(s, jid, fence, _ev("workorder.disk_refused", lambda r: r.update(disk_wake=e.wake)))
                return f"disk admission: {e}"
            _mut(s, jid, fence, _ev("workorder.disk_admitted", lambda r: r.update(disk_wake=None, disk_lease=disk_lease["rid"])))
            return None
        try:
            saved = s.read_artifact(j["definition_ref"])
            c, reg = saved["order"], saved["registry"]
            _pins(reg)
            if manifest(c["input"]) != saved["input_manifest"]:
                raise IntegrityError("input changed since submission")
            # A live Body may own this job's disk hold: reserve again only after that invocation is resolved.
            pending = next((a for st in j["steps"] for a in st["attempts"][-1:] if a["state"] == "RUNNING" and a.get("invocation_id") and a.get("body")), None)
            if pending is None:
                refused = admit_disk(j, c, reg)
                if refused:
                    return _park(s, jid, fence, "BLOCKED", refused)
            disk_outcome = "ok"
            policy = ContextPolicy(store_root=s.root)
            from . import task_budget as TB, approval_classes as AC
            tb, meter = TB.from_order(c), ContextPolicy(store_root=s.root)   # separate instance: metering must not feed the dispatch gate's run ceiling
            route =(s.get(ROUTES + _signature(c, reg), {}).get("actions", [])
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
                # Committed step boundary: the registered supervisor may answer one side question (bounded, never nested);
                # this execution's own lease is re-checked around it.
                from . import side_tasks as ST
                remaining = c.get("wall_s", 600) - inspect(s, jid)["usage"]["active_s"]
                ST.drain(s, boundary="work_step", budget_s=remaining, guard=lambda: check_fence(s.get(JOB + jid), fence))
                j = inspect(s, jid)
                _assert_execution(s, j)
                i = j["cursor"]
                rev = j.get("requirement_revision", 1)
                reattach = None
                if i < len(j["steps"]) and j["steps"][i]["attempts"] and j["steps"][i]["attempts"][-1]["state"] == "RUNNING":
                    old = j["steps"][i]["attempts"][-1]
                    if old.get("invocation_id") and old.get("body"):
                        reattach = old   # committed Body invocation: re-attach, never relaunch
                if reattach is None:
                    if i == len(c["steps"]):
                        final = WG.final_problems(s, j)   # P07: after the last boundary / side drain / restart
                        if final:
                            s.record_evidence(jid, "workflow.stale_final", {"problems": final, "accepted": [st.get("accepted") for st in j["steps"]]})
                            return _park(s, jid, fence, "BLOCKED", "final integration recheck refused; accepted candidates kept as evidence: " + "; ".join(final)[:500])
                        return _park(s, jid, fence, "VERIFIED", None)
                    if j.get("desired_state") == "CANCELLED":
                        return _park(s, jid, fence, "BLOCKED", "operator cancel acknowledged at a committed step boundary")
                    if j.get("desired_state") == "PAUSED":
                        return _park(s, jid, fence, "PAUSED", "held operator pause acknowledged at a committed step boundary")
                    if max_steps is not None and i - first_cursor >= max_steps:
                        return _park(s, jid, fence, "PAUSED", "requested checkpoint reached")
                    if _paused(s):
                        return _park(s, jid, fence, "PAUSED", "paused at a committed step boundary")
                    breach = TB.check(tb, TB.measure(s.root, j, meter))   # P1-4: wall clock, tokens, paid USD, disk
                    if breach:
                        return _breach_park(s, jid, fence, breach)
                raw = c["steps"][i]
                name, spec = raw["capability"], _spec(raw["capability"], reg)
                external = name in reg["capabilities"]
                body = _persistent(name, reg, spec)
                operation_id = f"{jid}/r{rev}/step-{i + 1}"
                if reattach is None:
                    if len(j["steps"]) == i:
                        j = _mut(s, jid, fence, _ev("workorder.step_opened", lambda r: r["steps"].append({"capability": name, "attempts": [], "operation_id": operation_id})))
                    attempts = j["steps"][i]["attempts"]
                    if attempts and attempts[-1]["state"] == "RUNNING":
                        old = attempts[-1]
                        # A crash never grants a free attempt or refunds unknown time.
                        if external and not spec.get("repeat_safe"):
                            return _park(s, jid, fence, "BLOCKED", "interrupted adapter has unknown side effects; inspect before submitting another order")
                        _mut(s, jid, fence, _ev("workorder.attempt_interrupted", lambda r: r["steps"][i]["attempts"][-1].update(state="INTERRUPTED", observation={"ok": False, "discrepancy": "worker interrupted; previous candidate is retained", "facts": {}})))
                        continue
                    limit = TB.attempt_limit(tb, raw)   # P1-4: retries + 1; the durable attempt list is the retry counter
                    if len(attempts) >= limit:
                        return _breach_park(s, jid, fence, TB.retries_breach(tb, limit, len(attempts)))
                    needs = AC.approval_classes(AC.step_action(name, spec, raw, _budget_remaining_usd(s, j, c, meter)))   # P1-11
                    owed = sorted(x.value for x in needs if x is not AC.ApprovalClass.ROUTINE and x.value not in j.get("approvals", []))
                    if owed:
                        return _park(s, jid, fence, "BLOCKED", f"approval required ({', '.join(owed)}) for step {i + 1} {name}: `approve` it, then `retry`")
                    actions = list(spec["actions"])
                    preferred = route[i] if i < len(route) else raw.get("action", actions[0])
                    tried = {a["action"] for a in attempts if a["state"] not in ("INTERRUPTED", "NOT_STARTED")}
                    action = preferred if preferred not in tried else next((a for a in actions if a not in tried), preferred if spec.get("can_revise") else None)
                    if action is None:
                        return _breach_park(s, jid, fence, TB.retries_breach(tb, limit, len(attempts), "no untried method is left for this step"))
                    action = C.choose(s, jid, i, len(attempts) + 1, spec, action)
                    j = inspect(s, jid)
                    C.before_tool(s, jid)
                    _gate_effect(s, jid, i + 1, issue=True)   # S08: no directory, packet or tool starts without a current policy receipt
                    outdir = s.root.resolve() / "output" / "workorders" / jid / f"step-{i + 1}" / f"attempt-{len(attempts) + 1}"
                    confined_output(s.root, outdir)
                    outdir.mkdir(parents=True, exist_ok=True)
                    packet = {"goal": c["goal"], "input": c["input"], "args": raw.get("args", {}), "action": action, "expected": spec["expect"], "artifact": str(outdir / spec["file"]),
                              "prior_artifacts": [x["accepted"] for x in j["steps"] if x.get("accepted")],
                              "last_observation": {"discrepancy": attempts[-1].get("observation", {}).get("discrepancy", "")[:700], "evidence": str(s.root / attempts[-1]["observation_ref"])} if attempts and attempts[-1].get("observation_ref") else None,
                              "previous_attempt": attempts[-1]["artifact"] if attempts else None, "attempt": len(attempts) + 1, "remaining_attempts": limit - len(attempts) - 1}
                    packet.update(ST.dispatch_inputs(s, j))   # accepted amendments + promoted evidence pointers only; never side text
                    packet.update(C.dispatch_research(s, jid, i, len(attempts) + 1))   # P06: committed claim/support basis, re-hashed here
                    packet["remaining_s"] = c.get("wall_s", 600) - j["usage"]["active_s"]
                    packet.update(WG.dispatch_inputs(s, j))   # P07: frozen dependency heads for the single integrator
                    tools_now = _tools_now(s, j, reg, name)   # P07: fresh registry/built-in reload; changed/removed refuses
                    if tools_now:
                        proj = s.read_artifact(j["tools"]["projection_ref"])
                        packet["tools"] = {"snapshot_revision": tools_now[0]["revision"], "projection_ref": j["tools"]["projection_ref"],
                                           "selected": {t: d["descriptor_sha256"] for t, d in proj["descriptors"].items()}, "expandable": len(proj["expandable_ids"])}
                    target = _app_target(s, raw.get("args", {}))   # P07: re-observed target/session/build/reconnect generation
                    if target:
                        packet["target_binding"] = target
                    stale_graph = WG.combine_problems(s, j, packet)
                    if stale_graph:
                        s.record_evidence(jid, "workflow.stale_combine", {"phase": "dispatch", "problems": stale_graph, "graph": packet.get("graph")})
                        raise IntegrityError("stale integrator inputs refused before dispatch: " + "; ".join(stale_graph)[:500])
                    if len(_json(packet).encode("utf-8")) > PACKET_BYTES:
                        raise ValueError("work packet exceeds 8192 UTF-8 bytes; use artifact pointers")
                    compiled = TaskPacketCompiler(policy).compile(task_id=jid, user_input=_json(packet), max_tokens=4096)
                    gate = policy.preflight(task_id=jid, model_name="local-tool", requested_tokens=0, estimated_cost_usd=0)
                    if not gate["eligible"]:
                        return _park(s, jid, fence, "BLOCKED", "; ".join(gate["reasons"]))
                    packet_ref = s.put_artifact({"packet": packet, "compiled": compiled.as_dict(), "gate": gate})
                    reserve = min(spec.get("timeout_s", 60) * 2, c.get("wall_s", 600) - j["usage"]["active_s"])
                    invocation_id = uuid.uuid4().hex
                    input_digest = _sha(packet)
                    timeout = min(spec.get("timeout_s", 60), packet["remaining_s"])
                    if disk_lease is None or not DA.held_by_me(s, disk_lease["rid"]):
                        disk_lease = None   # a previous Body released/owns the old hold: admit this dispatch afresh
                        refused = admit_disk(inspect(s, jid), c, reg)
                        if refused:
                            return _park(s, jid, fence, "BLOCKED", refused)
                    if body:
                        request_path = outdir / ".body" / "request.json"
                        request_path.parent.mkdir(parents=True, exist_ok=True)
                        request_path.write_text(_json(packet), encoding="utf-8")
                    def begin(r):
                        _assert_execution(s, r)
                        _gate_effect(s, jid, i + 1, issue=False)
                        confined_output(s.root, packet["artifact"])
                        C.dispatch_research(s, jid, i, len(attempts) + 1)   # revalidate under the actual dispatch transaction/fence
                        if tools_now:   # selected descriptor re-checked inside the decision/dispatch transaction
                            try:
                                TD.assert_current(tools_now[1], tools_now[0])
                            except ValueError as e:
                                raise IntegrityError(f"tool descriptor stale at dispatch: {e}") from None
                        if r.get("graph") or r.get("upstream"):
                            if WG.combine_problems(s, r, packet):
                                raise IntegrityError("integrator inputs moved inside the dispatch transaction")
                            WG.mark_combining(r)
                        try:
                            WG.assert_target(s, target, reobserve=False)
                        except WG.StaleTarget as e:
                            raise IntegrityError(str(e)) from None
                        r["steps"][i].setdefault("operation_id", operation_id)
                        r["steps"][i]["attempts"].append({"action": action, "artifact": packet["artifact"], "packet_ref": packet_ref, "state": "RUNNING", "reserved_s": reserve,
                                                          "invocation_id": invocation_id, "operation_id": operation_id, "input_digest": input_digest, "request_ref": packet_ref,
                                                          "requirement_revision": rev, "generation": fence["generation"], "body": body,
                                                          "outbox_state": "PREPARED" if body else "DISPATCHED"})
                        r["usage"]["active_s"] += reserve
                        # Mark opaque usage before dispatch, including crashes/STOP.
                        if external:
                            r["usage"]["external_accounting"] = "see adapter receipts; not measured by the tool runner"
                            for key in ("model_calls", "input_tokens", "cached_tokens", "output_tokens"):
                                r["usage"][key] = None
                        if body:   # committed intent/outbox in the SAME transaction as the attempt; launch happens after commit
                            B.prepare_in_txn(s, job_key=JOB + jid, fence=fence, operation_id=operation_id, invocation_id=invocation_id,
                                             request_ref=packet_ref, input_digest=input_digest, argv=spec["actions"][action], cwd=reg["cwd"],
                                             packet_path=request_path, artifact=packet["artifact"], timeout_s=timeout,
                                             native_identity_path=outdir / ".engine-control" / "execute-native.json",
                                             disk_rid=disk_lease["rid"] if disk_lease else None, requirement_revision=rev)
                    _mut(s, jid, fence, _ev("workorder.dispatch_prepared", begin))
                    wall0, start = time.time(), time.monotonic()
                    attempt_no = len(attempts) + 1
                else:
                    packet = s.read_artifact(reattach["packet_ref"])["packet"]
                    packet_ref, reserve, invocation_id = reattach["packet_ref"], reattach["reserved_s"], reattach["invocation_id"]
                    operation_id = reattach["operation_id"]
                    outdir = Path(packet["artifact"]).parent
                    attempt_no = packet["attempt"]
                    inv = B.get(s, invocation_id)
                    wall0, start = inv["prepared_at"], time.monotonic()
                    _mut(s, jid, fence, _ev("workorder.body_reattached", lambda r: r["steps"][i]["attempts"][-1].setdefault("reattached", []).append(
                        {"generation": fence["generation"], "owner": owner, "at": O._now(), "body_state": inv["state"],
                         "runner": inv.get("runner"), "native": inv.get("native")})))
                available, fatal = packet["remaining_s"], False
                body_ref = None
                try:
                    with _body_boundary(body):
                        disk_outcome = "unknown"
                        _pins(reg)
                        _assert_execution(s, inspect(s, jid))
                        confined_output(s.root, packet["artifact"])
                        if reattach is None and (tools_now or target):   # immediately before the native effect
                            try:
                                _tools_now(s, j, reg, name)
                                WG.assert_target(s, target, reobserve=True)
                            except (IntegrityError, WG.StaleTarget) as e:
                                if body:
                                    B._abandon(s, invocation_id, launch_error="P07 pre-launch refusal: " + str(e)[:300])   # proven never started
                                raise IntegrityError(f"refused immediately before the effect: {e}") from None
                        if body:
                            if reattach is None:
                                _gate_effect(s, jid, i + 1, issue=False)
                                B.launch(s, invocation_id)
                                _mut(s, jid, fence, _ev("workorder.dispatched", lambda r: r["steps"][i]["attempts"][-1].update(outbox_state="DISPATCHED")))
                            inv = B.wait(s, job_key=JOB + jid, fence=fence, operation_id=operation_id, stopped=lambda: (s.root / "STOP").exists())
                            def acked(r):
                                a = r["steps"][i]["attempts"][-1]
                                a.update(outbox_state="UNKNOWN" if inv["state"] == "UNKNOWN" else "RECONCILED",
                                         body_handle={k: inv.get(k) for k in ("invocation_id", "operation_id", "state", "outcome", "launch", "runner", "adapter", "native", "readback", "result_ref", "cancel", "exit", "disk_released", "preflight")})
                                if inv["state"] == "ABANDONED":
                                    a["state"] = "NOT_STARTED"
                            _mut(s, jid, fence, _ev("workorder.body_resolved", acked))
                            if (inv.get("preflight") or {}).get("refused"):   # the Body's own boundary check refused: never started, recorded, not retried silently
                                raise IntegrityError("Body refused before the effect: " + "; ".join(inv["preflight"]["problems"])[:500])
                            if inv["state"] == "ABANDONED":
                                continue   # proven never started: the next loop opens a fresh invocation of the same operation
                            if reattach is not None and reattach.get('requirement_revision', 1) != rev:
                                evidence = s.put_artifact({'kind': 'body_result_from_superseded_requirement',
                                    'producing_revision': reattach.get('requirement_revision', 1), 'current_revision': rev,
                                    'operation_id': operation_id, 'invocation_id': invocation_id, 'body': inv})
                                s.record_evidence(jid, 'workorder.superseded_body_result', {'evidence_ref': evidence})
                                _mut(s, jid, fence, _ev('workorder.attempt_superseded', lambda r: r['steps'][i]['attempts'][-1].update(
                                    state='INTERRUPTED', observation_ref=evidence, body_ref=inv.get('result_ref'),
                                    observation={'ok': False, 'discrepancy': 'result belongs to an earlier requirement revision', 'facts': {'evidence_ref': evidence}})))
                                return _park(s, jid, fence, 'BLOCKED', 'earlier-revision Body result retained as evidence; submit an order bound to the amended requirement')
                            try:
                                body_result = B.result_of(s, inv)
                            except B.BodyUncertain as e:
                                raise AdapterInterrupted(str(e)) from e
                            if disk_lease is None or not DA.held_by_me(s, disk_lease["rid"]):
                                disk_lease = None
                                refused = admit_disk(inspect(s, jid), c, reg)   # observer/later steps need their own hold
                                if refused:
                                    return _park(s, jid, fence, "BLOCKED", refused)
                                disk_outcome = "unknown"
                            elapsed_body = time.time() - wall0
                        else:
                            if s.get("pantheon/bind/" + jid):
                                # Serialise a bounded deterministic effect with amendments. The
                                # same transaction authenticates the current revision at launch.
                                with O._txn(s):
                                    current_job = inspect(s, jid)
                                    check_fence(current_job, fence)
                                    _assert_execution(s, current_job)
                                    _gate_effect(s, jid, i + 1, issue=False)
                                    confined_output(s.root, packet["artifact"])
                                    body_result = _invoke(s, name, packet, reg, spec)
                            else:
                                body_result = _invoke(s, name, packet, reg, spec)
                            elapsed_body = time.monotonic() - start
                        body_ref = s.put_artifact(body_result or {})
                        packet["remaining_s"] -= elapsed_body
                        if packet["remaining_s"] <= 0:
                            raise BudgetBreach("wall_clock_s", "work order wall budget exhausted during body")
                        t_obs = time.monotonic()
                        observation = _invoke(s, name, packet, reg, spec, verify=True)
                        if (s.root / "STOP").exists():
                            raise AdapterInterrupted("STOP arrived during the attempt; candidate retained, not accepted")
                        if elapsed_body + time.monotonic() - t_obs > available:
                            raise BudgetBreach("wall_clock_s", "work order wall budget exhausted during observation")
                        if not isinstance(observation, dict) or type(observation.get("ok")) is not bool or not isinstance(observation.get("facts"), dict) or not isinstance(observation.get("discrepancy"), str):
                            raise ValueError("verifier must return ok, discrepancy and facts")
                        if observation["ok"] and not Path(packet["artifact"]).is_file():
                            raise ValueError("body did not write the declared artifact")
                        if manifest(c["input"]) != saved["input_manifest"]:
                            raise IntegrityError("input changed during execution")
                        disk_outcome = "ok"
                except (Fenced, IntegrityError) as e:
                    if isinstance(e, Fenced) or str(e) == "work order lease moved":
                        raise
                    fatal = True
                    disk_outcome = "unknown" if external else "error"
                    observation = {"ok": False, "discrepancy": str(e), "facts": {"integrity_failure": True, **({"budget_limit": e.limit} if isinstance(e, BudgetBreach) else {})}}
                except (AdapterInterrupted, B.BodyUncertain) as e:
                    observation = {"ok": False, "discrepancy": str(e), "facts": {"uncertain": True}, "artifact": packet["artifact"]}
                    ref = s.put_artifact(observation)
                    _mut(s, jid, fence, _ev("workorder.attempt_uncertain", lambda r: r["steps"][i]["attempts"][-1].update(
                        state="RUNNING" if isinstance(e, BodyPlumbingInterrupted) else "INTERRUPTED", outbox_state="UNKNOWN",
                        observation=observation, observation_ref=ref, body_ref=body_ref)))
                    known = None if external else 0
                    UsageLedger(s.root / "workorder-usage.jsonl", policy.pricing).append({"task_id": jid, "step": i, "attempt": attempt_no, "operation_id": operation_id, "invocation_id": invocation_id, "model": "operator-tool" if external else "local-tool", "model_calls": known,
                        "fresh_input_tokens": known, "cached_read_tokens": known, "cache_write_tokens": known, "output_tokens": known, "cost_usd": known, "active_s": time.time() - wall0, "reserved_s": reserve, "accepted": False, "interrupted": True, "observation_ref": ref})
                    return _park(s, jid, fence, "BLOCKED", str(e))
                except Exception as e:
                    # _command/the Body runner closed the process-tree guard and observed exit.
                    # Ordinary tool/check failures retain the repair loop; unconfirmed cleanup is typed AdapterInterrupted above.
                    disk_outcome = "error"
                    observation = {"ok": False, "discrepancy": f"{type(e).__name__}: {str(e)[:600]}", "facts": {}}
                elapsed = time.time() - wall0 if body else time.monotonic() - start
                observation["artifact"] = packet["artifact"]
                ref = s.put_artifact(observation)
                hashes = manifest(outdir)
                if observation["ok"] and (inspect(s, jid).get("graph") or inspect(s, jid).get("upstream")):   # a stale result never becomes accepted/integrated
                    stale_graph = WG.combine_problems(s, inspect(s, jid), packet)
                    if stale_graph:
                        s.record_evidence(jid, "workflow.stale_combine", {"phase": "accept", "problems": stale_graph, "observation_ref": ref, "artifact": packet["artifact"]})
                        observation = dict(observation, ok=False, discrepancy="stale integrator result kept as evidence: " + "; ".join(stale_graph)[:500],
                                           facts=dict(observation["facts"], integrity_failure=True))
                        ref = s.put_artifact(observation)
                        fatal = True
                # An operator-registered subprocess is opaque. Never invent
                # zero model cost/tokens for it: preserve reported usage or
                # explicitly mark accounting unknown. Inference adapters must
                # still use HIVE's existing governed gateway and UsageLedger.
                def finish(r):
                    st = r["steps"][i]
                    st["attempts"][-1].update(state="ACCEPTED" if observation["ok"] else "REJECTED", observation=observation, observation_ref=ref, body_ref=body_ref)
                    r["usage"]["active_s"] += elapsed - reserve
                    if observation["ok"]:
                        if (r.get("graph") or r.get("upstream")) and WG.combine_problems(s, r, packet):
                            raise IntegrityError("integrator inputs moved inside the acceptance transaction")
                        st.update(accepted=packet["artifact"], output_manifest=hashes)
                        r["cursor"] += 1
                _mut(s, jid, fence, _ev("workorder.attempt_observed", finish))
                known = None if external else 0
                UsageLedger(s.root / "workorder-usage.jsonl", policy.pricing).append({"task_id": jid, "step": i, "attempt": attempt_no, "operation_id": operation_id, "invocation_id": invocation_id, "model": "operator-tool" if external else "local-tool", "model_calls": known,
                    "fresh_input_tokens": known, "cached_read_tokens": known, "cache_write_tokens": known, "output_tokens": known, "cost_usd": known, "active_s": elapsed, "accepted": observation["ok"], "observation_ref": ref})
                if fatal:
                    if observation["facts"].get("budget_limit"):   # mid-attempt breach: same written diagnosis as a boundary breach
                        now = inspect(s, jid)
                        return _breach_park(s, jid, fence, TB.check(tb, TB.measure(s.root, now, meter)) or
                                            {"limit": observation["facts"]["budget_limit"], "measured": now["usage"]["active_s"], "allowed": tb.wall_clock_s})
                    return _park(s, jid, fence, "BLOCKED", observation["discrepancy"])
                C.observe(s, jid, i, attempt_no, observation)
        except (Fenced, IntegrityError) as e:
            if isinstance(e, Fenced) or str(e) == "work order lease moved":
                return _stale(s, jid, owner, e)
            try:
                return _park(s, jid, fence, "BLOCKED", f"{type(e).__name__}: {str(e)[:700]}")
            except (Fenced, IntegrityError) as e2:
                return _stale(s, jid, owner, e2)
        except Exception as e:
            try:
                return _park(s, jid, fence, "BLOCKED", f"{type(e).__name__}: {str(e)[:700]}")
            except (Fenced, IntegrityError) as e2:
                return _stale(s, jid, owner, e2)
        finally:
            # Never release a reservation the persistent Body now owns (or any hold this process no longer owns).
            try:
                if disk_lease is not None and DA.held_by_me(s, disk_lease["rid"]):
                    try:
                        DA.release(s, disk_lease["rid"], disk_outcome)
                    except RL.Refused:
                        # The Body may have taken ownership after held_by_me. Its hold remains charged.
                        if DA.held_by_me(s, disk_lease['rid']): raise
            finally:
                _EXEC_FENCE.reset(execution_token)
    return _with(root, go, passphrase=passphrase, recovery_code=recovery_code)


def retry(root, jid, reason, *, passphrase=None, recovery_code=None):
    def go(s):
        def f(j):
            _not_side(j)
            if _live(j) or j["state"] != "BLOCKED":
                raise ValueError("only an unowned blocked order can be retried")
            j.update(state="QUEUED", blocker=None)
            if j.get("desired_state") == "CANCELLED":
                j["desired_state"] = "PAUSED" if j.get("held_pause") else "RUNNING"
            j["history"].append({"state": "QUEUED", "reason": reason, "at": O._now()})
        return _mut(s, jid, None, _ev("workorder.retried", f))
    return _with(root, go, passphrase=passphrase, recovery_code=recovery_code)


# ---------------------------------------------------------------- typed operator intents and amendments (P02)
def control(root, jid, kind, *, intent_id=None, reason=None, invocation_id=None, requirement_revision=None, control_id=None, passphrase=None, recovery_code=None):
    """Persist an addressed operator intent. pause = held (survives restart, released only by the matching resume);
    resume = must name the held pause intent; cancel = request the current Body invocation to stop. Request, boundary
    acknowledgement, observed exit and resource release are recorded as separate facts. A control addressed to an
    older revision or invocation is kept as STALE evidence and never applied to the newer turn."""
    if kind not in ("pause", "resume", "cancel"):
        raise ValueError("control kind must be pause, resume or cancel")
    def go(s):
        j = inspect(s, jid)
        _not_side(j)
        cur_inv = next((a.get("invocation_id") for st in j["steps"] for a in st["attempts"][-1:] if a["state"] == "RUNNING"), None)
        target = {"requirement_revision": j.get("requirement_revision", 1) if requirement_revision is None else requirement_revision, "invocation_id": invocation_id or cur_inv}
        new_id = control_id or ("ctl-" + uuid.uuid4().hex[:12] if kind == "resume" else (intent_id or "ctl-" + uuid.uuid4().hex[:12]))
        stale = target["requirement_revision"] != j.get("requirement_revision", 1) or (invocation_id is not None and invocation_id != cur_inv)
        if kind == "resume" and (not intent_id or intent_id != j.get("held_pause")):
            stale = True
        if stale:
            s.record_evidence(jid, "workorder.control_stale", {"kind": kind, "intent_id": new_id, "target": target, "reason": reason,
                                                               "current": {"requirement_revision": j.get("requirement_revision", 1), "invocation_id": cur_inv, "held_pause": j.get("held_pause")}})
            raise ValueError(f"{kind} intent is stale or does not match the held pause; recorded as evidence and not applied")
        def f(r):
            current_attempt = next((a for st in r['steps'] for a in st['attempts'][-1:] if a['state'] == 'RUNNING'), None)
            current_inv = (current_attempt or {}).get('invocation_id')
            if (r['state'] == 'VERIFIED' or target['requirement_revision'] != r.get('requirement_revision', 1)
                    or target['invocation_id'] != current_inv
                    or (kind == 'resume' and intent_id != r.get('held_pause'))):
                raise ValueError('control target moved or order is already VERIFIED')
            if any(x.get("intent_id") == new_id for x in r.get("controls", [])):
                raise ValueError(f"control intent {new_id} is already committed; not applied twice")
            ctl = {"intent_id": new_id, "kind": kind, "target": target, "reason": reason, "requested_at": O._now(),
                   "acknowledged_at": None, "exit_observed_at": None, "resource_released_at": None, "status": "REQUESTED"}
            if kind == "pause":
                r.update(desired_state="PAUSED", held_pause=new_id)
                if r["state"] in ("QUEUED", "PAUSED"):
                    r["state"] = "PAUSED"
                if r["state"] != "RUNNING":   # nothing executing: held immediately (BLOCKED stays BLOCKED)
                    ctl.update(acknowledged_at=O._now(), status="HELD")
            elif kind == "resume":
                for x in r["controls"]:
                    if x["intent_id"] == intent_id and x["kind"] == "pause":
                        x["status"] = "RELEASED"
                ctl.update(acknowledged_at=O._now(), status="APPLIED", releases=intent_id)
                r.update(desired_state="RUNNING", held_pause=None)
            else:
                r["desired_state"] = "CANCELLED"
                if r["state"] != "RUNNING":
                    if r['state'] != 'BLOCKED': r.update(state="BLOCKED", blocker="operator cancel")
                    ctl.update(acknowledged_at=O._now(), status="ACKNOWLEDGED")
                if current_attempt and current_attempt.get('body'):
                    B.cancel_in_txn(s, operation_id=current_attempt['operation_id'], invocation_id=current_inv, intent_id=new_id)
            r.setdefault("controls", []).append(ctl)
            r["history"].append({"state": r["state"], "reason": f"operator {kind} intent {new_id}" + (f": {reason}" if reason else ""), "at": O._now()})
        try:
            rec = _mut(s, jid, None, _ev("workorder.control." + kind, f))
        except (ValueError, Fenced) as e:
            s.record_evidence(jid, 'workorder.control_stale', {'kind': kind, 'intent_id': new_id, 'target': target, 'reason': str(e)})
            raise
        return {"intent_id": new_id, "job": {k: rec.get(k) for k in ("job_id", "state", "desired_state", "held_pause", "requirement_revision")}}
    return _with(root, go, passphrase=passphrase, recovery_code=recovery_code)


def amend(root, jid, note, by, *, passphrase=None, recovery_code=None):
    """Append an immutable requirement amendment and advance requirement_revision. Executions fenced to the older
    revision can no longer commit; their late results remain evidence. The submitted order itself stays immutable."""
    if not isinstance(note, str) or not note.strip() or not isinstance(by, str) or not by.strip():
        raise ValueError("an amendment needs a note and an author")
    def go(s):
        def f(r):
            _not_side(r)
            rev = r.get("requirement_revision", 1) + 1
            r.setdefault("amendments", []).append({"revision": rev, "note_ref": s.put_artifact({"note": note, "by": by}), "by": by, "at": O._now()})
            r["requirement_revision"] = rev
            r["history"].append({"state": r["state"], "reason": f"requirement amended to revision {rev} by {by}", "at": O._now()})
        rec = _mut(s, jid, None, _ev("workorder.amended", f))
        return {k: rec.get(k) for k in ("job_id", "state", "requirement_revision", "amendments")}
    return _with(root, go, passphrase=passphrase, recovery_code=recovery_code)


def body(root, jid, *, passphrase=None, recovery_code=None):
    """Body handles for this job's operations (read-only observation: identities, liveness, cancel/exit/resource facts)."""
    def go(s):
        j = inspect(s, jid)
        out = []
        for st in j["steps"]:
            for a in st["attempts"]:
                if a.get("body") and a.get("operation_id"):
                    inv = B.get(s, a["invocation_id"])
                    out.append(dict(inv or {}, liveness={k: B.identity_state((inv or {}).get(k)) for k in ("launch", "runner", "adapter", "native")}))
        return {"job_id": jid, "requirement_revision": j.get("requirement_revision"), "event_cursor": j.get("event_cursor"), "body": out}
    return _with(root, go, passphrase=passphrase, recovery_code=recovery_code)


def projection(root, jid, *, passphrase=None, recovery_code=None):
    """Isolated projection check: rebuild from typed history only and compare with the current record (no writes)."""
    def go(s):
        p = s.project_job(jid)
        cur = s.get(JOB + jid)
        return {"job_id": jid, "event_cursor": p["event_cursor"], "typed_events": p["typed_events"], "gaps": p["gaps"],
                "matches_current": p["record"] == cur, "current_event_cursor": (cur or {}).get("event_cursor")}
    return _with(root, go, passphrase=passphrase, recovery_code=recovery_code)
