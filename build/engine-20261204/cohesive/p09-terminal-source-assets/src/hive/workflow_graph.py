"""P07 workflow graph, typed recipes, supervisor-owned hooks and application target freshness.

Everything lives on records that already exist: the graph is additive metadata on ONE work order (`workorder/job/<id>`
field `graph`), child nodes are ordinary source/work-order jobs on the existing queues, native T3 work stays on the
harness bridge's HOST_PENDING path, and the parent work order's own steps are the single integrator ("combine").
No queue, task table, database, daemon or native-session owner is added here.

- advance(): only the CURRENT registered supervisor submits ready child nodes (existing SW/WO submit, idempotent ids),
  mirrors child state, freezes dependency heads when the combine is ready and marks dependents STALE (never rebases)
  when a completed child's head moves.
- dispatch_inputs()/combine_problems(): the integrator packet names the frozen heads; work_orders re-derives them live
  inside the dispatch and acceptance transactions, so a stale or superseded result never becomes the integrated head.
- ingest_hook()/consume_hooks(): native callbacks become immutable, digest-bound durable events. Identical redelivery
  is harmless; a changed payload under the same binding refuses. Only the registered supervisor consumes; a hook never
  accepts anything (the source job's own checks still decide delivery).
- compile_recipe()/submit_recipe()/stages(): proven workflow/procedure/job -> typed retrieve/reason/execute/verify/combine
  stages bound to tool descriptor, checker and input identity; execution is the existing work-order run (completed
  steps keep operation/invocation ids and are never repeated).
- read_batch(): identical reads coalesce, independent reads run as one batch, every failed read is preserved.
- targets: an operator-declared probe re-observes the application/device identity at the effect boundary; a changed
  target/session/build/reconnect generation refuses the stale action.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time

from . import operator_runtime as O
from .storage import Store, _start_token

SCHEMA, RECIPE_SCHEMA, HOOK_SCHEMA = "hive-workflow-graph-v1", "hive-typed-recipe-v1", "hive-workflow-hook-v1"
TYPES = ("retrieve", "reason", "execute", "verify", "combine")
GRAPHS, HOOK, HOOKS, WAKE, TGT = "workflow/graphs", "workflow/hook/", "workflow/hooks", "workflow/wake/", "app/target/"
HOOK_TYPES = ("host_result", "native_status")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
MAX_NODES = 16


class StaleTarget(ValueError):
    """The application/device target changed (target, session, build or reconnect generation) since the action was bound."""


def _canon(x): return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
def _sha(x): return hashlib.sha256(x if isinstance(x, bytes) else _canon(x).encode("utf-8")).hexdigest()
def _now(): return O._now()


def _with(root, fn):
    s = root if hasattr(root, "db") else Store(root)
    try:
        return fn(s)
    finally:
        if s is not root:
            s.close()


def _WO():
    from . import work_orders as WO
    return WO


def _SW():
    from . import source_workflow as SW
    return SW


# ---------------------------------------------------------------- reads
def read_batch(requests, *, workers=4):
    """requests: [{"path": str, "expect": sha256|None}]. Identical (path, expect) requests share ONE manifest read;
    unique reads run as one concurrent batch. -> list aligned with requests: {ok, path, sha256, manifest|error, coalesced}.
    A failed read is returned to every requester (never cached as success, never dropped)."""
    WO = _WO()
    keys = [(str(r["path"]), r.get("expect")) for r in requests]
    unique = list(dict.fromkeys(k[0] for k in keys))

    def one(path):
        try:
            m = WO.manifest(path)
            return {"ok": True, "path": path, "sha256": _sha(m), "manifest": m}
        except (OSError, ValueError) as e:
            return {"ok": False, "path": path, "error": f"{type(e).__name__}: {str(e)[:300]}"}

    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(unique) or 1))) as pool:
        got = dict(zip(unique, pool.map(one, unique)))
    out, seen = [], set()
    for path, expect in keys:
        r = dict(got[path], coalesced=path in seen)
        seen.add(path)
        if r["ok"] and expect is not None and r["sha256"] != expect:
            r = dict(r, ok=False, error=f"content changed: expected {expect[:12]}, read {r['sha256'][:12]}")
        out.append(r)
    return out


# ---------------------------------------------------------------- graph definition
def validate_graph(spec):
    """-> normalized graph spec. Typed nodes, existing deps, acyclic, exactly one sink combine node (the parent itself)."""
    if not isinstance(spec, dict) or not isinstance(spec.get("nodes"), list) or not 2 <= len(spec["nodes"]) <= MAX_NODES:
        raise ValueError(f"graph needs 2..{MAX_NODES} nodes")
    nodes = {}
    for n in spec["nodes"]:
        if not isinstance(n, dict) or not NAME.match(str(n.get("id", ""))) or n["id"] in nodes:
            raise ValueError("graph node ids must be unique simple names")
        if n.get("type") not in TYPES:
            raise ValueError(f"node {n['id']} type must be one of {TYPES}")
        deps = n.get("deps", [])
        if not isinstance(deps, list) or not all(isinstance(d, str) for d in deps):
            raise ValueError(f"node {n['id']} deps must be a list of node ids")
        child = n.get("child")
        if n["type"] == "combine":
            if child not in (None, "self"):
                raise ValueError("the combine node is the parent work order itself (child must be omitted or 'self')")
        elif not isinstance(child, dict) or (set(child) != {"job_id"} and set(child) - {"source_contract", "work_order", "registry"}) or not (
                child.get("job_id") or child.get("source_contract") or child.get("work_order")):
            raise ValueError(f"node {n['id']} child must be {{job_id}} or {{source_contract}} or {{work_order, registry?}}")
        if n["type"] != "combine" and child.get("job_id") and deps:
            raise ValueError(f"node {n['id']}: an existing job cannot be bound to dependency heads; give a definition the graph submits")
        nodes[n["id"]] = {"id": n["id"], "type": n["type"], "deps": list(deps), "child": child if n["type"] != "combine" else "self"}
    for n in nodes.values():
        if set(n["deps"]) - set(nodes) or n["id"] in n["deps"]:
            raise ValueError(f"node {n['id']} names an unknown dependency")
    sinks = [n for n in nodes.values() if n["type"] == "combine"]
    if len(sinks) != 1 or any(sinks[0]["id"] in n["deps"] for n in nodes.values()) or not sinks[0]["deps"]:
        raise ValueError("exactly one combine node with dependencies and no dependents is required")
    order, temp, done = [], set(), set()

    def visit(i):
        if i in done:
            return
        if i in temp:
            raise ValueError("graph has a dependency cycle")
        temp.add(i)
        for d in nodes[i]["deps"]:
            visit(d)
        temp.discard(i); done.add(i); order.append(i)
    for i in sorted(nodes):
        visit(i)
    return {"schema": SCHEMA, "nodes": [nodes[i] for i in order], "combine": sinks[0]["id"]}


def initial(spec):
    """Initial `graph` field for the parent work order record (spec already validated)."""
    nodes = {n["id"]: {"type": n["type"], "deps": n["deps"], "child": n["child"], "child_job_id": (n["child"] or {}).get("job_id") if n["child"] != "self" else None,
                       "state": "PENDING", "head": None, "producing": None, "invocation_ref": None, "input_manifest": None, "output_manifest": None, "reason": None}
             for n in spec["nodes"]}
    return {"schema": SCHEMA, "revision": 1, "state": "PENDING", "order": [n["id"] for n in spec["nodes"]], "combine": spec["combine"],
            "nodes": nodes, "expected_heads": None, "integrated": None, "history": [{"revision": 1, "state": "PENDING", "at": _now()}]}


def combine_blocked(j):
    """Why the parent's combine (its own work-order steps) may not run now (None = may run / no graph)."""
    g = (j or {}).get("graph")
    if not g:
        return None
    if g["state"] in ("READY", "COMBINING"):
        return None
    return f"workflow graph is {g['state']}: dependencies not complete and frozen"


# ---------------------------------------------------------------- child views
def _source_view(s, jid):
    from . import task_context as TC
    SW = _SW()
    j = s.get(SW.JOB + jid)
    if j is None:
        return {"status": "FAILED", "reason": f"source job {jid} is missing"}
    base = {"requirement_revision": j.get("requirement_revision", 1), "context_revision": TC.revision(j)}
    up = s.read_artifact(j["contract_ref"]).get("upstream")
    if j["state"] == "DELIVERED":
        rc = (j["steps"].get("deliver") or {}).get("receipt") or {}
        n = rc.get("attempt") or SW.producing_attempt(j)
        inv = (((j["steps"].get(f"propose#{n}") or {}).get("invocations")) or [{}])[-1].get("invocation_id") if n else None
        files = s.read_artifact(rc["manifest_ref"])["files"] if rc.get("manifest_ref") else None
        # the delivery manifest is the child's own acceptance record; manifest.json is written after it and excluded
        outputs = [(rc["deliver_dir"], files, ("manifest.json",))] if files is not None and rc.get("deliver_dir") else []
        deliverables = [(str(Path(rc["deliver_dir"]) / k), d) for k, d in sorted((files or {}).items()) if k.startswith("final/")]
        return {"status": "DONE", "path": rc.get("deliver_dir"), "state": "DELIVERED", "producing": base, "invocation_ref": inv,
                "input_manifest": j.get("contract_ref"), "output_ref": rc.get("manifest_ref"), "outputs": outputs, "deliverables": deliverables, "upstream": up}
    if j["state"] in ("FAILED", "ROLLED_BACK", "STOPPED"):
        return {"status": "FAILED", "reason": f"source job {jid} is {j['state']}", "upstream": up}
    reason = (j.get("blocker") or {}).get("reason") or j["state"]
    if j["state"] == "AWAITING_CHECK":
        reason = "awaiting its independent required check (never treated as complete)"
    return {"status": "WAITING" if j["state"] not in ("QUEUED", "RUNNING", "PAUSED") else "RUNNING", "reason": str(reason)[:300], "producing": base, "upstream": up}


def _order_view(s, jid):
    WO = _WO()
    j = s.get(WO.JOB + jid)
    if j is None:
        return {"status": "FAILED", "reason": f"work order {jid} is missing"}
    base = {"requirement_revision": j.get("requirement_revision", 1), "context_revision": None}
    if j["state"] == "VERIFIED":
        last = j["steps"][-1]
        inv = last["attempts"][-1].get("invocation_id") if last.get("attempts") else None
        outputs = [(str(Path(st["accepted"]).parent), st.get("output_manifest"), ()) for st in j["steps"]]   # every accepted step's own manifest
        deliverables = [(st["accepted"], (st.get("output_manifest") or {}).get(Path(st["accepted"]).name)) for st in j["steps"]]
        return {"status": "DONE", "path": str(Path(last["accepted"]).parent), "state": "VERIFIED", "producing": base, "invocation_ref": inv,
                "input_manifest": j.get("definition_ref"), "output_ref": None, "outputs": outputs, "deliverables": deliverables, "upstream": j.get("upstream")}
    if j["state"] == "BLOCKED":
        return {"status": "WAITING", "reason": str(j.get("blocker"))[:300], "producing": base, "upstream": j.get("upstream")}
    return {"status": "RUNNING", "reason": j["state"], "producing": base, "upstream": j.get("upstream")}


def _view(s, cid):
    return _source_view(s, cid) if cid.startswith("sj-") else _order_view(s, cid)


def _heads(s, jobs, _stack=()):
    """{key: child job id} -> (heads, errors, views, invalid). A head exists only for a complete child whose live bytes equal
    ITS OWN accepted manifest(s) (one coalesced read batch). The head digest is over the accepted manifests, so a rewrite of
    accepted bytes can never be blessed as a new head: it is INVALID until the child's own workflow re-accepts output."""
    views = {k: _view(s, cid) for k, cid in jobs.items()}
    reqs = [(k, path, acc, exc) for k, v in views.items() if v["status"] == "DONE" for path, acc, exc in v.get("outputs") or []]
    reads = read_batch([{"path": path} for _, path, _, _ in reqs])
    heads, errors, invalid = {}, {}, set()
    for (k, path, acc, exc), r in zip(reqs, reads):
        if k in errors:
            continue
        if not isinstance(acc, dict):
            errors[k] = f"accepted output under {path} has no recorded manifest"
        elif not r["ok"]:
            errors[k] = f"accepted output under {path} cannot be read: {r['error']}"
        elif {n: d for n, d in r["manifest"].items() if n not in exc} != acc:
            errors[k] = (f"accepted output under {path} no longer matches the child's accepted manifest (tampered or rewritten); "
                         "only the child's own workflow can re-accept output")
        else:
            continue
        invalid.add(k)
    for k, v in views.items():
        if v["status"] != "DONE":
            heads[k] = None
            errors.setdefault(k, v.get("reason") or "child is not complete")
        elif not v.get("outputs"):
            heads[k] = None
            errors.setdefault(k, "child has no accepted output manifest")
            invalid.add(k)
        elif k in errors:
            heads[k] = None
        else:
            heads[k] = {"job_id": jobs[k], "state": v["state"], "requirement_revision": v["producing"]["requirement_revision"],
                        "context_revision": v["producing"]["context_revision"], "path": v["path"],
                        "output_sha256": _sha([acc for _, acc, _ in v["outputs"]]), "upstream_sha256": _sha(v.get("upstream"))}
    # exact accepted ANCESTRY: a child produced from upstream heads is current only while every bound ancestor is still that
    # exact head, recursively (A -> B -> combine fails when A moves even though B's own bytes are untouched). Cycle-safe.
    for k, v in views.items():
        up = v.get("upstream")
        if heads.get(k) is None or not up:
            continue
        if jobs[k] in _stack:
            heads[k], errors[k] = None, f"cyclic upstream ancestry through {jobs[k]}"
            continue
        moved = upstream_problems(s, up, _stack + (jobs[k],))
        if moved:
            heads[k], errors[k] = None, f"ancestry of {jobs[k]} is no longer current: " + "; ".join(moved)[:400]
    return heads, errors, views, invalid


def upstream_problems(s, up, _stack=()):
    """Why a task's bound upstream heads are no longer the exact current accepted heads (recursively). Empty = current."""
    if not up:
        return []
    heads, errors, _, _ = _heads(s, {d: h["job_id"] for d, h in up["heads"].items()}, _stack)
    return [f"upstream {d} head moved ({errors.get(d) or 'state/revision/output changed'})" for d, h in sorted(up["heads"].items()) if heads.get(d) != h]


def upstream_context(s, up):
    """Packet section for a dependent SOURCE child: the exact bound heads and their accepted deliverable bytes (verified
    against the accepted manifests). Raises ValueError when the binding is no longer current."""
    stale = upstream_problems(s, up)
    if stale:
        raise ValueError("; ".join(stale))
    _, _, views, _ = _heads(s, {d: h["job_id"] for d, h in up["heads"].items()})
    lines = [f"UPSTREAM DEPENDENCIES (read-only inputs: exact accepted heads bound to this task by workflow graph {up['graph_job']} "
             f"node {up['node']} revision {up['graph_revision']}; do not edit them):"]
    budget = 12288
    for d, h in sorted(up["heads"].items()):
        lines.append(f"=== {d}: job {h['job_id']} {h['state']} r{h['requirement_revision']} output_sha256 {h['output_sha256']} path {h['path']}")
        for path, digest in views[d].get("deliverables") or []:
            data = Path(path).read_bytes()
            if _sha(data) != digest:
                raise ValueError(f"upstream {d} deliverable {path} differs from its accepted manifest")
            try:
                text = data.decode("utf-8") if len(data) <= min(4096, budget) else None
            except UnicodeDecodeError:
                text = None
            lines.append(f"--- {Path(path).name} sha256 {digest}" + (f"\n{text}" if text is not None else " (binary or large: read it at the path above)"))
            budget -= len(data) if text is not None else 0
    return "\n".join(lines) + "\n"


def _live_heads(s, g, ids):
    return _heads(s, {i: g["nodes"][i]["child_job_id"] for i in ids})


def _dependents(g, nid):
    out, frontier = set(), {nid}
    while frontier:
        nxt = {i for i, n in g["nodes"].items() for f in frontier if f in n["deps"]} - out
        out |= nxt
        frontier = nxt
    return out


# ---------------------------------------------------------------- supervisor ownership
def registered(s, owner):
    """True only for the CURRENT registered supervisor instance in this process (owner + pid + start token)."""
    inst = s.get("supervisor/instance") or {}
    return bool(owner) and inst.get("owner") == owner and inst.get("pid") == os.getpid() and inst.get("token") == _start_token(os.getpid())


def advance(s, owner):
    """One supervisor pass over open graphs. Submits ready child nodes through the existing queues, mirrors child state,
    freezes heads when the combine is ready, stales dependents of a moved head. -> {graphs: {jid: state}} or a refusal."""
    if not registered(s, owner):
        return {"advanced": False, "why": "only the current registered supervisor advances workflow graphs"}
    out = {}
    for jid in s.get(GRAPHS, []):
        j = s.get(_WO().JOB + jid)
        if j and j.get("graph") and j["graph"]["state"] not in ("DONE", "FAILED"):
            out[jid] = _advance_one(s, jid)
    return {"advanced": True, "graphs": out}


def _upstream(jid, nid, n, g):
    """The exact dependency heads a child is produced from. Part of the child's definition, so its content-derived job id
    (and therefore any reuse) requires the CURRENT inputs."""
    return {"graph_job": jid, "node": nid, "graph_revision": g["revision"], "heads": {d: g["nodes"][d]["head"] for d in n["deps"]}} if n["deps"] else None


def _submit_child(s, jid, nid, n, g):
    c, up = n["child"], _upstream(jid, nid, n, g)
    if c.get("source_contract"):
        contract = s.read_artifact(c["source_contract"])
        return _SW().submit(s, dict(contract, upstream=up) if up else contract)["job_id"]
    reg = s.read_artifact(c["registry"]) if c.get("registry") else None
    return _WO().submit(s, s.read_artifact(c["work_order"]), frozen_registry=reg, upstream=up)["job_id"]


def _advance_one(s, jid):
    WO = _WO()
    j = s.get(WO.JOB + jid)
    g0 = j["graph"]
    g = json.loads(_canon(g0))
    order = [i for i in g["order"] if i != g["combine"]]
    def mirror():
        ids = [i for i in order if g["nodes"][i]["child_job_id"]]
        heads, errors, views, invalid = _live_heads(s, g, ids)
        for i in ids:
            n, v = g["nodes"][i], views[i]
            if heads[i] is not None and n["deps"]:   # produced from the CURRENT live dependency heads, or not current
                bound = (v.get("upstream") or {}).get("heads")
                if bound != {d: heads.get(d) for d in n["deps"]}:
                    heads[i], errors[i] = None, "child was produced from dependency heads that are no longer current"
            if n["state"] in ("DONE", "STALE"):
                if n["state"] == "DONE" and heads[i] != n["head"]:
                    n.update(state="STALE", reason=f"completed head moved: {errors.get(i) or 'child state/revision/output changed'}")
                continue
            if heads[i] is not None:
                n.update(state="DONE", head=heads[i], producing=v["producing"], invocation_ref=v.get("invocation_ref"),
                         input_manifest=v.get("input_manifest"), output_manifest=heads[i]["output_sha256"], reason=None)
            elif i in invalid:
                n.update(state="INVALID", reason=errors.get(i))
            elif v["status"] == "FAILED":
                n.update(state="FAILED", reason=v.get("reason"))
            elif v["status"] == "DONE":
                n.update(state="STALE", reason=errors.get(i))
            else:
                n.update(state=v["status"], reason=errors.get(i))
    mirror()
    for _ in range(MAX_NODES):   # ready nodes are submitted in dependency order with their exact dependency heads
        new = [i for i in order if g["nodes"][i]["child_job_id"] is None and g["nodes"][i]["state"] == "PENDING"
               and all(g["nodes"][d]["state"] == "DONE" for d in g["nodes"][i]["deps"])]
        if not new:
            break
        for i in new:
            g["nodes"][i].update(child_job_id=_submit_child(s, jid, i, g["nodes"][i], g), state="SUBMITTED")
        mirror()   # an already-complete child is recognised in the same pass
    comb = g["nodes"][g["combine"]]
    stale = [i for i in order if g["nodes"][i]["state"] in ("STALE", "INVALID")]
    for i in stale:   # pending dependents become stale; nothing is rebased automatically
        for d in _dependents(g, i):
            if g["nodes"][d]["state"] != "DONE" or d == g["combine"]:
                g["nodes"][d].update(state="STALE", reason=f"dependency {i} moved; explicit rebind required")
    if any(g["nodes"][i]["state"] == "FAILED" for i in order):
        g["state"], comb["state"] = "FAILED", "FAILED"
    elif stale:
        g["state"] = "STALE"
    elif g["state"] == "PENDING" and all(g["nodes"][d]["state"] == "DONE" for d in comb["deps"]):
        g["expected_heads"] = {d: g["nodes"][d]["head"] for d in comb["deps"]}
        g["state"], comb["state"] = "READY", "READY"
    if g["state"] != g0["state"]:
        g["history"].append({"revision": g["revision"], "state": g["state"], "at": _now()})
    if _canon(g) == _canon(g0):
        return g["state"]

    def f(r):
        if _canon(r.get("graph")) != _canon(g0):   # compare-and-set: a concurrent change wins; recomputed next pass
            return
        r["graph"] = g
    WO._mut(s, jid, None, WO._ev("workflow.graph_advanced", f))
    return g["state"]


# ---------------------------------------------------------------- integrator fence (called by work_orders)
def dispatch_inputs(s, j):
    out, g, up = {}, (j or {}).get("graph"), (j or {}).get("upstream")
    if g:
        heads = g["expected_heads"] or {}
        out["graph"] = {"revision": g["revision"], "inputs": [{"node": i, "job_id": h["job_id"], "path": h["path"], "output_sha256": h["output_sha256"]} for i, h in sorted(heads.items())]}
    if up:   # a dependent child receives (and is fenced to) the exact heads it was produced from
        out["upstream"] = {"graph_job": up["graph_job"], "node": up["node"], "graph_revision": up["graph_revision"],
                           "inputs": [{"node": d, "job_id": h["job_id"], "path": h["path"], "output_sha256": h["output_sha256"]} for d, h in sorted(up["heads"].items())]}
    return out


def combine_problems(s, j, packet):
    """Why a dispatch/acceptance would be stale (empty = current). Re-derives every bound dependency head live, verified
    against the producing child's accepted manifests: graph inputs of an integrator and upstream inputs of a dependent child."""
    bad = []
    up = (j or {}).get("upstream")
    if up:
        bad += upstream_problems(s, up)
        pu = (packet or {}).get("upstream") or {}
        if {x["node"]: x["output_sha256"] for x in pu.get("inputs", [])} != {d: h["output_sha256"] for d, h in up["heads"].items()}:
            bad.append("packet upstream inputs differ from the bound dependency heads")
    g = (j or {}).get("graph")
    if not g:
        return bad
    if g.get("integrated"):
        bad.append(f"a newer integrated head already exists (graph revision {g['integrated']['graph_revision']})")
    if g["state"] not in ("READY", "COMBINING"):
        bad.append(f"graph is {g['state']}")
    pg = (packet or {}).get("graph") or {}
    if pg.get("revision") != g["revision"]:
        bad.append(f"integrator packet is for graph revision {pg.get('revision')}, current is {g['revision']}")
    want = g.get("expected_heads") or {}
    if {x["node"]: x["output_sha256"] for x in pg.get("inputs", [])} != {i: h["output_sha256"] for i, h in want.items()}:
        bad.append("integrator inputs differ from the frozen dependency heads")
    heads, errors, _, _ = _live_heads(s, g, sorted(want))
    for i, h in want.items():
        if heads.get(i) != h:
            bad.append(f"dependency {i} head moved ({errors.get(i) or 'state/revision/output changed'})")
    return bad


def final_problems(s, j):
    """The terminal recheck (before VERIFIED / the integrated head): EVERY accepted step's own packet must still be current
    for this graph revision and its live dependency heads. Catches changes after the last step boundary, side drains,
    restarts, and accepted step lineage from an older graph revision."""
    if not (j or {}).get("graph") and not (j or {}).get("upstream"):
        return []
    bad = []
    for k, st in enumerate(j.get("steps") or [], 1):
        if st.get("accepted"):
            pkt = s.read_artifact(st["attempts"][-1]["packet_ref"])["packet"]
            bad += [f"step {k}: {p}" for p in combine_problems(s, j, pkt)]
    return list(dict.fromkeys(bad))


def mark_combining(r):
    if r.get("graph") and r["graph"]["state"] == "READY":
        r["graph"]["state"] = "COMBINING"
        r["graph"]["nodes"][r["graph"]["combine"]]["state"] = "RUNNING"
        r["graph"]["history"].append({"revision": r["graph"]["revision"], "state": "COMBINING", "at": _now()})


def integrated(r):
    """Inside the parent's VERIFIED transaction: the accepted combine output becomes the integrated head."""
    g = r.get("graph")
    if not g:
        return
    last = r["steps"][-1]
    head = {"graph_revision": g["revision"], "dependency_heads": g["expected_heads"], "artifact": last.get("accepted"),
            "output_sha256": _sha(last.get("output_manifest") or {}), "operation_id": last.get("operation_id"),
            "invocation_id": (last.get("attempts") or [{}])[-1].get("invocation_id"), "at": _now()}
    g.update(state="DONE", integrated=head)
    g["nodes"][g["combine"]].update(state="DONE", head=head, output_manifest=head["output_sha256"])
    g["history"].append({"revision": g["revision"], "state": "DONE", "at": _now()})


# ---------------------------------------------------------------- operator surface
def submit(root, order, graph, registry=None):
    """Queue one parent work order whose own steps are the integrator, plus its typed dependency graph (atomic)."""
    spec = validate_graph(graph)

    def go(s):
        for n in spec["nodes"]:   # child definitions become immutable artifacts; the graph references them
            c = n["child"]
            if c == "self" or c.get("job_id"):
                continue
            if c.get("source_contract"):
                bad = _SW().contract_problems(c["source_contract"])
                if bad:
                    raise ValueError(f"node {n['id']} source contract: " + "; ".join(bad))
                n["child"] = {"source_contract": s.put_artifact(c["source_contract"])}
            else:
                reg = _WO()._registry(c.get("registry")) if c.get("registry") else None
                n["child"] = {"work_order": s.put_artifact(c["work_order"]), **({"registry": s.put_artifact(reg)} if reg else {})}
        return _WO().submit(s, order, registry, graph=spec)
    return _with(root, go)


def show(root, jid):
    def go(s):
        j = _WO().inspect(s, jid)
        if not j.get("graph"):
            raise ValueError(f"{jid} has no workflow graph")
        return {"job_id": jid, "state": j["state"], "graph": j["graph"]}
    return _with(root, go)


def rebind(root, jid, *, by, reason):
    """Explicit operator decision after a dependency moved: new graph revision; completed children re-derive their CURRENT
    heads, the combine returns to PENDING. Older integrator packets (older revision) can no longer be accepted."""
    if not (isinstance(by, str) and by.strip() and isinstance(reason, str) and reason.strip()):
        raise ValueError("rebind needs by and reason")
    WO = _WO()

    def go(s):
        j = WO.inspect(s, jid)
        g0 = j.get("graph")
        if not g0:
            raise ValueError(f"{jid} has no workflow graph")
        if g0["state"] == "DONE":
            raise ValueError("graph already integrated; its head is immutable (submit a new graph)")
        if j["state"] == "RUNNING" and WO._live(j):
            raise ValueError("the integrator is running; rebind at a committed boundary")
        accepted = [k for k, st in enumerate(j.get("steps") or [], 1) if st.get("accepted")]
        if accepted:   # their outputs were produced from graph revision g0 inputs: never reused under a new revision
            raise ValueError(f"integrator already accepted step(s) {accepted} under graph revision {g0['revision']}; that lineage cannot be "
                             "reused after a rebind (evidence and operation ids are kept) - submit a new parent graph")
        kept = {i: n["child_job_id"] for i, n in g0["nodes"].items() if n.get("child_job_id") and not n["deps"]}
        _, errors, _, invalid = _heads(s, kept)
        if invalid:
            raise ValueError("refused: " + "; ".join(f"{i}: {errors[i]}" for i in sorted(invalid)))

        def f(r):
            g = r["graph"]
            if _canon(g) != _canon(g0):
                raise ValueError("graph moved during rebind; retry")
            g["revision"] += 1
            for i, n in g["nodes"].items():
                if i == g["combine"]:
                    n.update(state="PENDING", head=None, reason=None)
                elif n["deps"]:   # produced from older heads: a NEW child bound to the new heads replaces it (old one kept as evidence)
                    if n["child_job_id"]:
                        n.setdefault("superseded_children", []).append({"child_job_id": n["child_job_id"], "graph_revision": g["revision"] - 1, "head": n.get("head")})
                    n.update(child_job_id=None, state="PENDING", head=None, reason=None)
                elif n["child_job_id"]:
                    n.update(state="SUBMITTED", head=None, reason=None)
                else:
                    n.update(state="PENDING", head=None, reason=None)
            g.update(state="PENDING", expected_heads=None)
            g["history"].append({"revision": g["revision"], "state": "PENDING", "at": _now(), "rebind": {"by": by, "reason": reason}})
        return WO._mut(s, jid, None, WO._ev("workflow.graph_rebound", f))["graph"]
    return _with(root, go)


def address(root, jid, node_id, request):
    """Route an addressed update to the child node's OWN task through the existing task facade (task_control.intent).
    The parent records evidence; dependents of a completed child go STALE on the next pass, never rebased."""
    from . import task_control as TCtl

    def go(s):
        n = (_WO().inspect(s, jid).get("graph") or {}).get("nodes", {}).get(node_id)
        if not n or not n.get("child_job_id"):
            raise ValueError(f"node {node_id} has no child task yet")
        return n["child_job_id"]
    child = _with(root, go)
    out = TCtl.intent(root, dict(request, task_id=child))
    _with(root, lambda s: s.record_evidence(jid, "workflow.addressed_update", {"node": node_id, "child": child, "request": request, "result": out}))
    return {"node": node_id, "child": child, "result": out}


# ---------------------------------------------------------------- hooks
def _hook_id(binding): return "hk-" + _sha(binding)[:24]


def ingest_hook(root, *, provider, task_id, invocation_id, cursor, hook_type, payload):
    """Persist one native callback as an immutable, digest-bound durable event. The id binds provider/task/invocation/
    cursor/type, so Store's global event dedup can never swallow a CHANGED payload: identical redelivery -> duplicate
    (no effect); a different payload under the same binding -> refused (kept as evidence). Ingestion is never acceptance."""
    if hook_type not in HOOK_TYPES:
        raise ValueError(f"hook_type must be one of {HOOK_TYPES}")
    for k, v in (("provider", provider), ("task_id", task_id), ("invocation_id", invocation_id)):
        if not isinstance(v, str) or not v.strip() or len(v) > 200:
            raise ValueError(f"{k} must be a non-empty string")
    if not isinstance(cursor, (int, str)) or isinstance(cursor, bool):
        raise ValueError("cursor must be the native event cursor (int or string)")
    if not isinstance(payload, dict) or len(_canon(payload).encode("utf-8")) > 262144:
        raise ValueError("payload must be a JSON object of at most 256 KiB")
    binding = {"provider": provider, "task_id": task_id, "invocation_id": invocation_id, "cursor": cursor, "type": hook_type}
    hid, digest = _hook_id(binding), _sha(payload)

    def go(s):
        from . import harness_bridge as HB
        inv = s.get(HB.INV + invocation_id)
        if hook_type == "host_result" and (inv is None or inv.get("task_id") != task_id):
            raise ValueError("host_result hook names no harness invocation of that task")
        ref = s.put_artifact({"kind": "workflow_hook_payload", "binding": binding, "payload": payload})
        with O._txn(s):
            cur = s.get(HOOK + hid)
            if cur is not None:
                if cur["payload_sha256"] == digest:
                    return dict(cur, duplicate=True)
                s.record_evidence(task_id, "workflow.hook_conflict", {"hook_id": hid, "binding": binding, "stored": cur["payload_sha256"], "offered": digest, "payload_ref": ref})
                conflict = True
            else:
                conflict = False
                rec = {"schema": HOOK_SCHEMA, "hook_id": hid, "binding": binding, "payload_sha256": digest, "payload_ref": ref, "state": "RECEIVED",
                       "received_at": _now(), "consumed_by": None, "outcome": None}
                s.commit_in_txn(HOOK + hid, fence=None, event_id="hook:" + hid, event_type="workflow.hook_received", mutate=lambda r: r.update(rec), create=True, job_id=hid)
                s.set(HOOKS, s.get(HOOKS, []) + [hid])
                s.record_evidence(task_id, "workflow.hook_received", {"hook_id": hid, "binding": binding, "payload_sha256": digest})
        if conflict:
            raise ValueError(f"hook {hid} was already delivered with a different payload; refused (evidence recorded)")
        return dict(s.get(HOOK + hid), duplicate=False)
    return _with(root, go)


def pending_hooks(s):
    return [h for h in (s.get(HOOK + i) for i in s.get(HOOKS, [])) if h and h["state"] == "RECEIVED"]


def consume_hooks(s, owner):
    """Registered supervisor only. host_result -> the bridge validates/persists the receipts (stale/late/invalid stay evidence)
    and, when the result is durably recorded, a wake marker lets the source job's normal run adopt and check it."""
    if not registered(s, owner):
        return {"consumed": 0, "why": "only the current registered supervisor consumes hooks"}
    from . import harness_bridge as HB
    n = 0
    for h in pending_hooks(s):
        b, payload = h["binding"], s.read_artifact(h["payload_ref"])["payload"]
        outcome = {"type": b["type"]}
        if b["type"] == "host_result":
            try:
                got = HB.supply_host_result(s, b["invocation_id"], payload.get("receipts"))
            except Exception as e:   # a refused callback is evidence; the hook is consumed, nothing is accepted
                got = {"accepted": False, "reason": f"{type(e).__name__}: {str(e)[:300]}"}
            outcome["bridge"] = {k: got.get(k) for k in ("accepted", "duplicate", "late", "reason", "result_ref", "status")}
            if got.get("accepted") or str(got.get("reason") or "").startswith("stale"):
                # recorded result -> the run adopts + checks it; stale (revision moved) -> the run parks NEEDS_RECONCILIATION with the exact operator next step
                s.set(WAKE + b["task_id"], b["invocation_id"])
                outcome["wake"] = b["task_id"]
        else:
            outcome["note"] = "native status observation recorded; graph state is derived from canonical child records"

        def f(r, outcome=outcome):
            if r["state"] != "RECEIVED":
                return
            r.update(state="CONSUMED", consumed_by=owner, consumed_at=_now(), outcome=outcome)
        with O._txn(s):
            s.commit_in_txn(HOOK + h["hook_id"], fence=None, event_id="hook-consumed:" + h["hook_id"], event_type="workflow.hook_consumed", mutate=f, job_id=h["hook_id"])
        n += 1
    return {"consumed": n}


def host_wake(s, j):
    """source_workflow.next_runnable: a BLOCKED(host) job is runnable once its supervisor-consumed host result is recorded."""
    from . import harness_bridge as HB
    iid = s.get(WAKE + j["job_id"])
    if not iid or (j.get("blocker") or {}).get("kind") != "host":
        return False
    for st in (j.get("steps") or {}).values():
        if st.get("state") == "FAILED_RETRYABLE" and ((st.get("invocations") or [{}])[-1]).get("invocation_id") == iid:
            inv = s.get(HB.INV + iid) or {}
            return inv.get("state") == "RESULT_RECORDED" or (inv.get("state") == "HOST_PENDING" and inv.get("requirement_revision") != j.get("requirement_revision", 1))
    return False


# ---------------------------------------------------------------- typed recipes
def _proven_job(s, ref):
    WO = _WO()
    flows = s.get(WO.FLOWS, {})
    if ref in flows:
        f = flows[ref]
        jid = f["evidence_jobs"][-1]
        src = {"kind": "workflow", "name": ref, "signature": f["signature"], "evidence_jobs": f["evidence_jobs"]}
    elif ref.startswith("wo-"):
        jid, src = ref, {"kind": "work_order", "job_id": ref}
    else:
        from . import memory_store as MS
        head = s.get(MS.PROCEDURES, {}).get(ref)
        if not head:
            raise KeyError(f"no proven workflow, work order or procedure {ref!r}")
        rec = s.read_artifact(head["current_ref"])
        jid, src = rec["source_job"], {"kind": "procedure", "procedure_id": ref, "procedure_ref": head["current_ref"], "version": rec["version"]}   # memory_store.procedure_version schema
    j = WO.inspect(s, jid)
    if j["state"] != "VERIFIED":
        raise ValueError(f"evidence job {jid} is {j['state']}: only a VERIFIED run is a proven procedure")
    return j, src


def compile_recipe(root, ref):
    """Compile a proven workflow / VERIFIED work order / retained procedure into typed stages bound to exact identities.
    Refuses when a used tool descriptor (spec, argv, checker, pins, implementation) is no longer current."""
    WO = _WO()
    from . import tool_descriptors as TD

    def go(s):
        j, src = _proven_job(s, ref)
        saved = s.read_artifact(j["definition_ref"])
        order, reg = saved["order"], saved["registry"]
        used = sorted({st["capability"] for st in order["steps"]})
        # the proven run's own frozen descriptors (legacy runs: the registry's historical snapshot) must still be current
        historical = s.read_artifact(j["tools"]["projection_ref"])["descriptors"] if j.get("tools") else WO.tool_snapshot(reg)["tools"]
        current = WO.current_snapshot(reg)
        for t in used:
            TD.assert_current(historical[t], current)
        stages = [{"id": "retrieve-input", "type": "retrieve", "deps": [], "reads": ["input manifest"], "effect": False}]
        stages += [{"id": f"retrieve-research-{k + 1}", "type": "retrieve", "deps": [], "reads": [src_], "effect": False} for k, src_ in enumerate(order.get("research_sources", []))]
        reads = [x["id"] for x in stages]
        prev = reads
        for i, st in enumerate(order["steps"], 1):
            d = current["tools"][st["capability"]]
            if order.get("composition"):
                stages.append({"id": f"reason-{i}", "type": "reason", "deps": prev, "effect": False, "role": "composition action choice"})
                prev = [f"reason-{i}"]
            action = j["steps"][i - 1]["attempts"][-1]["action"]
            stages.append({"id": f"execute-{i}", "type": "execute", "deps": prev, "effect": True, "capability": st["capability"], "action": action,
                           "repeat_safe": d["repeat_safe"], "descriptor_sha256": d["descriptor_sha256"]})
            stages.append({"id": f"verify-{i}", "type": "verify", "deps": [f"execute-{i}"], "effect": False, "checker": d["verify"] or f"builtin:{st['capability']}",
                           "descriptor_sha256": d["descriptor_sha256"]})
            prev = [f"verify-{i}"]
        stages.append({"id": "combine", "type": "combine", "deps": prev, "effect": False, "output": "accepted step artifacts + manifests"})
        recipe = {"schema": RECIPE_SCHEMA, "source": src, "evidence_job": j["job_id"], "goal": order["goal"], "steps": order["steps"],
                  "wall_s": order.get("wall_s", 600), "disk_bytes": order.get("disk_bytes", 0), "composition": order.get("composition"),
                  "research_sources": order.get("research_sources", []),   # composition.required_sources must keep its authorized sources
                  "registry_ref": s.put_artifact(reg),
                  "preconditions": {"tool_snapshot_revision": current["revision"], "tools": {t: current["tools"][t]["descriptor_sha256"] for t in used},
                                    "registry_pins": reg.get("pins", {}), "evidence_input_sha256": _sha(saved["input_manifest"]),
                                    "checkers": {t: current["tools"][t]["verify"] or f"builtin:{t}" for t in used}},
                  "stages": stages, "execution": "existing work-order queue: effects serialize step by step; completed steps keep operation/invocation ids"}
        return {"recipe_ref": s.put_artifact(recipe), "recipe": recipe}
    return _with(root, go)


def submit_recipe(root, recipe_ref, source, goal=None):
    """Queue a compiled recipe on an input through the ordinary work-order path, after re-checking its tool preconditions."""
    WO = _WO()
    from . import tool_descriptors as TD

    def go(s):
        r = s.read_artifact(recipe_ref)
        if r.get("schema") != RECIPE_SCHEMA:
            raise ValueError("not a typed recipe")
        reg = s.read_artifact(r["registry_ref"])
        current = WO.current_snapshot(reg)
        moved = sorted(t for t, d in r["preconditions"]["tools"].items() if (current["tools"].get(t) or {}).get("descriptor_sha256") != d)
        if moved:
            raise TD.DescriptorStale("recipe tool preconditions are no longer current: " + ", ".join(moved))
        order = {"goal": goal or r["goal"], "input": source, "steps": r["steps"], "wall_s": r["wall_s"], "disk_bytes": r["disk_bytes"],
                 **({"composition": r["composition"]} if r.get("composition") else {}),
                 **({"research_sources": r["research_sources"]} if r.get("research_sources") else {})}
        j = WO.submit(s, order, frozen_registry=reg, binding={"recipe_ref": recipe_ref})
        exact = _sha(s.read_artifact(j["definition_ref"])["input_manifest"]) == r["preconditions"]["evidence_input_sha256"]
        return {"job_id": j["job_id"], "recipe_ref": recipe_ref, "input_identity": "same as evidence (exact replay)" if exact else "new input (reuse)"}
    return _with(root, go)


def stages(root, jid):
    """Typed stage state of a recipe-run work order, derived from the canonical job record (never a second state)."""
    WO = _WO()

    def go(s):
        j = WO.inspect(s, jid)
        b = s.read_artifact(j["binding_ref"]) if j.get("binding_ref") else {}
        if not b.get("recipe_ref"):
            raise ValueError(f"{jid} was not submitted from a typed recipe")
        r = s.read_artifact(b["recipe_ref"])
        out = []
        for st in r["stages"]:
            row = {k: st[k] for k in ("id", "type", "deps", "effect")}
            if st["type"] == "retrieve":
                row["state"] = "DONE" if j["steps"] or j["state"] == "VERIFIED" else "PENDING"
            elif st["type"] in ("execute", "verify", "reason"):
                i = int(st["id"].rsplit("-", 1)[1]) - 1
                step = j["steps"][i] if i < len(j["steps"]) else None
                last = (step or {}).get("attempts", [None])[-1] if step and step.get("attempts") else None
                if step and step.get("accepted"):
                    row["state"] = "DONE"
                elif last:
                    row["state"] = {"RUNNING": "RUNNING", "REJECTED": "RETRYING", "INTERRUPTED": "INTERRUPTED"}.get(last["state"], last["state"])
                else:
                    row["state"] = "PENDING"
                if st["type"] == "execute" and last:
                    row.update(operation_id=last.get("operation_id"), invocation_id=last.get("invocation_id"), attempts=len(step["attempts"]))
                if st["type"] == "verify" and last:
                    row["observation_ref"] = last.get("observation_ref")
            else:
                row["state"] = "DONE" if j["state"] == "VERIFIED" else "PENDING"
            out.append(row)
        return {"job_id": jid, "state": j["state"], "recipe_ref": b["recipe_ref"], "stages": out}
    return _with(root, go)


# ---------------------------------------------------------------- application / device target freshness
def register_target(root, target_id, *, kind, probe, cwd=None, timeout_s=30):
    """Operator-declared target and the probe argv that re-observes it (stdout: one JSON identity object, e.g.
    {device, session, build, connection}). The probe is the family-specific check owned by the operator/coordinator."""
    if not NAME.match(str(target_id)) or not isinstance(kind, str) or not kind.strip():
        raise ValueError("target id must be a simple name and kind non-empty")
    if not isinstance(probe, list) or not probe or not all(isinstance(x, str) for x in probe) or not 1 <= timeout_s <= 120:
        raise ValueError("probe must be an argv list and timeout_s 1..120")
    rec = {"target_id": target_id, "kind": kind, "probe": probe, "cwd": str(Path(cwd).resolve()) if cwd else None, "timeout_s": timeout_s,
           "generation": 0, "identity": None, "identity_sha256": None, "observed_at": None}

    def go(s):
        with O._txn(s):
            cur = s.get(TGT + target_id)
            if cur is not None:
                if {k: cur[k] for k in ("kind", "probe", "cwd", "timeout_s")} != {k: rec[k] for k in ("kind", "probe", "cwd", "timeout_s")}:
                    raise ValueError(f"target {target_id} is already registered with another probe")
                return cur
            return s.commit_in_txn(TGT + target_id, fence=None, event_id="target:" + target_id + ":" + _sha(rec)[:16], event_type="app.target_registered",
                                   mutate=lambda r: r.update(rec), create=True, job_id="target-" + target_id)["record"]
    return _with(root, go)


def observe_target(s, target_id):
    """Run the target's probe now and commit the observation. A changed identity is a new reconnect generation."""
    t = s.get(TGT + target_id)
    if t is None:
        raise StaleTarget(f"target {target_id} is not registered")
    try:
        p = subprocess.run(t["probe"], cwd=t["cwd"], capture_output=True, timeout=t["timeout_s"],
                           creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        ident = json.loads(p.stdout.decode("utf-8")) if p.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, ValueError, UnicodeError) as e:
        raise StaleTarget(f"target {target_id} cannot be observed now: {type(e).__name__}: {str(e)[:200]}") from None
    if not isinstance(ident, dict) or not ident:
        raise StaleTarget(f"target {target_id} probe did not report an identity (exit {p.returncode})")
    digest = _sha(ident)

    def f(r):
        if r.get("identity_sha256") != digest:
            r["generation"] = r.get("generation", 0) + 1
            r.update(identity=ident, identity_sha256=digest)
        r["observed_at"] = time.time()
    with O._txn(s):
        out = s.commit_in_txn(TGT + target_id, fence=None, event_id="target-observed:" + os.urandom(8).hex(), event_type="app.target_observed",
                              mutate=f, job_id="target-" + target_id)["record"]
    return {k: out[k] for k in ("target_id", "kind", "generation", "identity", "identity_sha256", "observed_at")}


def target_binding(s, args):
    """At the effect boundary: re-observe the step's target. A pinned binding ({generation, identity_sha256}) that no longer
    matches refuses. -> binding for the packet, or None when the step names no target."""
    tid = (args or {}).get("target")
    if not tid:
        return None
    obs = observe_target(s, tid)
    pin = (args or {}).get("target_binding")
    b = {"target_id": tid, "generation": obs["generation"], "identity_sha256": obs["identity_sha256"]}
    if pin is not None and ({k: pin.get(k) for k in ("generation", "identity_sha256")} != {k: b[k] for k in ("generation", "identity_sha256")}):
        raise StaleTarget(f"target {tid} moved since the action was bound: generation {pin.get('generation')} -> {b['generation']}")
    return b


def assert_target(s, binding, *, reobserve):
    """reobserve=True: probe again right before the effect; False: compare with the committed observation (inside a txn)."""
    if not binding:
        return
    cur = observe_target(s, binding["target_id"]) if reobserve else s.get(TGT + binding["target_id"]) or {}
    if (cur.get("generation"), cur.get("identity_sha256")) != (binding["generation"], binding["identity_sha256"]):
        raise StaleTarget(f"target {binding['target_id']} reconnected/changed before the effect: generation {binding['generation']} -> {cur.get('generation')}")


# ---------------------------------------------------------------- CLI
def register(sub):
    w = sub.add_parser("workflow", help="P07: dependency graphs on work orders, typed recipes, native hooks, application targets")
    c = w.add_subparsers(dest="wf_command", required=True)
    p = c.add_parser("submit", help="queue a parent work order (the integrator) with its typed child graph"); p.add_argument("--order", required=True); p.add_argument("--graph", required=True); p.add_argument("--registry")
    c.add_parser("show", help="graph state, child jobs, frozen heads, integrated head (read-only)").add_argument("job")
    p = c.add_parser("rebind", help="explicit new graph revision after a dependency moved"); p.add_argument("job"); p.add_argument("--by", required=True); p.add_argument("--reason", required=True)
    p = c.add_parser("address", help="addressed update to a child node through the task facade"); p.add_argument("job"); p.add_argument("node"); p.add_argument("--request", required=True, help="task intent JSON file (task_id is filled)")
    p = c.add_parser("hook", help="ingest one native callback as a durable deduplicated event (never acceptance)")
    for a in ("--provider", "--task", "--invocation", "--cursor", "--type", "--payload"):
        p.add_argument(a, required=True)
    c.add_parser("hooks", help="hooks awaiting the registered supervisor (read-only)")
    c.add_parser("compile", help="compile a proven workflow / VERIFIED work order / procedure into typed stages").add_argument("ref")
    p = c.add_parser("run-recipe", help="queue a compiled recipe on an input"); p.add_argument("recipe_ref"); p.add_argument("input"); p.add_argument("--goal")
    c.add_parser("stages", help="typed stage state of a recipe-run job (read-only)").add_argument("job")
    p = c.add_parser("target-register", help="declare an app/device target and its identity probe"); p.add_argument("target"); p.add_argument("--kind", required=True)
    p.add_argument("--probe", required=True, help="JSON argv list"); p.add_argument("--cwd"); p.add_argument("--timeout-s", type=int, default=30)
    c.add_parser("target-observe", help="run the probe now; prints the binding to pin in a step's args").add_argument("target")
    p = c.add_parser("tools-expand", help="expand a work order's selected tool subset against the current descriptors"); p.add_argument("job"); p.add_argument("tools", nargs="+")


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def dispatch(args):
    r, c = args.store, args.wf_command
    if c == "submit":
        return submit(r, _load(args.order), _load(args.graph), args.registry)
    if c == "show":
        return show(r, args.job)
    if c == "rebind":
        return rebind(r, args.job, by=args.by, reason=args.reason)
    if c == "address":
        return address(r, args.job, args.node, _load(args.request))
    if c == "hook":
        cursor = int(args.cursor) if args.cursor.isdigit() else args.cursor
        return ingest_hook(r, provider=args.provider, task_id=args.task, invocation_id=args.invocation, cursor=cursor, hook_type=args.type, payload=_load(args.payload))
    if c == "hooks":
        return _with(r, pending_hooks)
    if c == "compile":
        return compile_recipe(r, args.ref)
    if c == "run-recipe":
        return submit_recipe(r, args.recipe_ref, args.input, args.goal)
    if c == "stages":
        return stages(r, args.job)
    if c == "target-register":
        return register_target(r, args.target, kind=args.kind, probe=json.loads(args.probe), cwd=args.cwd, timeout_s=args.timeout_s)
    if c == "target-observe":
        return _with(r, lambda s: observe_target(s, args.target))
    if c == "tools-expand":
        return _WO().expand_tools(r, args.job, args.tools)
    raise ValueError(c)
