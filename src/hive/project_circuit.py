"""Project capability circuit (amendment sec. 3/4/7): decompose -> eligible -> rank -> reroute -> retain.

Glue only. Reuses workflow_graph.validate_graph, resource_leases.eligible, capability_registry.revoked_impls,
learning_policy.Policy (greedy, v4) and memory_store.procedure_version / retrieve (the path compositions._capture_procedure uses).
No model calls, no store of its own, no task-specific names. Opt-in: nothing imports this unless project_run is given --circuit.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import capability_registry as CR
from . import memory_store as MS
from . import resource_leases as RL
from . import workflow_graph as WG
from .learning_policy import Policy

CONFIG = Path(__file__).resolve().parents[2] / "configs" / "project_circuit.json"
KEYWORDS = (("input", ("input", "tap", "key", "touch")), ("scoring", ("score", "stage", "win")), ("pause", ("pause",)),
            ("lifecycle", ("load", "start", "restart", "over")), ("physics", ("collision", "gravity", "bound", "edge")))


def threshold(path=CONFIG):
    """Exploration threshold (not a truth or safety threshold), default 0.70."""
    try:
        return float(json.loads(Path(path).read_text(encoding="utf-8"))["exploration_threshold"])
    except (OSError, ValueError, KeyError, TypeError):
        return 0.70


def decompose(packet_dir, manifest):
    """Frozen tests -> typed, independently checkable subtasks, validated as a workflow graph (t01-style test first, rest depend on it)."""
    names = sorted(k[:-3] if k.endswith(".py") else k for k in manifest if re.match(r"t\d\d_", k))
    subs = []
    for i, n in enumerate(names):
        kind = next((t for t, words in KEYWORDS if any(w in n.lower() for w in words)), "behaviour")
        subs.append({"id": n, "type": kind, "check": ["python", "-W", "ignore", f"tests/{n}.py", "{build_dir}"],
                     "depends_on": names[:1] if i else []})
    nodes = [{"id": s["id"], "type": "verify", "deps": s["depends_on"], "child": {"work_order": {"check": s["check"], "packet": str(packet_dir)}}} for s in subs]
    nodes.append({"id": "accept", "type": "combine", "deps": [s["id"] for s in subs]})
    return {"subtasks": subs, "graph": WG.validate_graph({"nodes": nodes})}


def eligible(candidates, arm, ctx):
    """Hard filters in order: arm permission, interface/type, resources, revocations. -> (eligible, [{route_id, filter, reason}]). No score is consulted here.
    ctx: {subtask_type, forbidden_by_arm{arm: [path prefixes]}, store_root, store, resource_check(optional override)}."""
    ok, rejected = [], []
    for c in candidates:
        why = None
        bad = [p for p in c.get("reads", []) if any(p.startswith(f) for f in ctx.get("forbidden_by_arm", {}).get(arm, []))]
        if arm not in c.get("arms_allowed", [arm]) or bad:
            why = ("arm", f"arm {arm} may not use {bad or c.get('arms_allowed')}")
        elif ctx.get("subtask_type") not in c.get("interface", [ctx.get("subtask_type")]):
            why = ("interface", f"interface {c.get('interface')} does not accept {ctx.get('subtask_type')}")
        else:
            r = c.get("resources", {})
            check = ctx.get("resource_check") or (lambda r: RL.eligible(ctx["store_root"], r.get("in", 0), r.get("out", 0), r.get("timeout_s", 0), r.get("category", "coding_harness")))
            good, reason = check(r)
            if not good:
                why = ("resources", reason)
            elif c.get("impl_sha256") and c["impl_sha256"] in CR.revoked_impls(c.get("cap_id"), ctx.get("store")):
                why = ("revoked", f"implementation {c['impl_sha256'][:12]} is revoked")
        (rejected.append({"route_id": c["route_id"], "filter": why[0], "reason": why[1]}) if why else ok.append(c))
    return ok, rejected


def rank(eligible_routes, outcomes, threshold_=None, *, category="project.execute", regime="default"):
    """p = (s+1)/(n+2) via the existing greedy v4 Policy; failed and abstained runs count as failures; n=0 is `uncalibrated`.
    -> {ranked, dream_queue, uncertain}. Routes under the threshold (or uncalibrated) are queued for sandbox dreaming; none qualify = best-known baseline, uncertain."""
    t = threshold() if threshold_ is None else threshold_
    pol = Policy("greedy", version=4)
    for o in outcomes:
        if o.get("regime", regime) == regime and o.get("category", category) == category:
            pol.observe(category, o["route_id"], 1 if o.get("result") == "PASSED" else 0, 1.0 if o.get("result") == "PASSED" else 0.0, partition_key=regime)
    pool, order = {c["route_id"]: c for c in eligible_routes}, []
    while len(order) < len(pool):  # order = repeated Policy.choose, so ranking is whatever the existing selector says
        left = [r for r in pool if r not in order]
        order.append(pol.choose(category, left, partition_keys={r: regime for r in left}))
    rows = []
    for r in order:
        pv = pol.confidence_provenance(category, r, regime)
        n = pv.get("observations", 0)
        s = round(pv.get("quality_rate", 0) * n)
        rows.append({"route_id": r, "kind": pool[r].get("kind"), "n": n, "s": s, "p": (s + 1) / (n + 2), "uncalibrated": n == 0})
    good = [x for x in rows if x["n"] and x["p"] >= t]
    if good:
        return {"ranked": good, "dream_queue": [x for x in rows if x not in good], "uncertain": False}
    return {"ranked": rows[:1], "dream_queue": rows[1:], "uncertain": True}


def next_route(history, ranked):
    """history: [{route_id, kind, fingerprint}]. After 2 identical fingerprints (no new evidence) on the last route, choose a different route id AND kind;
    None means park `fingerprint_exhausted`. Otherwise stay on the current route (or the top-ranked one at the start)."""
    cands = ranked["ranked"] + ranked["dream_queue"] if isinstance(ranked, dict) else list(ranked)
    if not history:
        return cands[0] if cands else None
    last = history[-1]
    if len(history) < 2 or history[-2].get("fingerprint") != last.get("fingerprint") or last.get("fingerprint") is None:
        return next((c for c in cands if c["route_id"] == last["route_id"]), None) or (cands[0] if cands else None)
    tried = {(h["route_id"], h.get("kind")) for h in history if h.get("fingerprint") == last["fingerprint"]}
    return next((c for c in cands if c["route_id"] != last["route_id"] and c.get("kind") != last.get("kind")
                 and (c["route_id"], c.get("kind")) not in tried), None)


def retain(store, recipe, evidence):
    """Retain an independently accepted recipe (steps/routes/components + the passing check refs) through memory_store.procedure_version.
    recipe: {family, subtask_types, routes_used, components, actions}; evidence: {job_id, check_refs, regime}. -> procedure head."""
    steps = sorted(recipe["subtask_types"])
    contract = {"procedure_id": "pr-" + MS._sha({"family": recipe["family"], "types": steps})[:20], "family": recipe["family"], "actions": recipe["actions"],
                "capabilities": recipe["routes_used"], "subtask_types": steps, "components": recipe.get("components", []),
                "preconditions": {"routes_registered": recipe["routes_used"]}, "tool_identity": recipe.get("tool_identity", {}),
                "failure_conditions": ["a routed tool is revoked or fails its contract"], "fallback": "decline reuse and route fresh"}
    app = {"job_id": evidence["job_id"], "episode_ref": store.put_artifact(evidence), "check_refs": evidence["check_refs"], "reuse_kind": "origin",
           "regime": evidence.get("regime")}
    return MS.procedure_version(store, contract, app)


def recipes_for(store, subtask_types, family=None):
    """Retained recipes whose subtask types cover the new task's types (held-out reuse); an exact family match is not required."""
    want = set(subtask_types)
    out = []
    for p in MS.retrieve(store, family=family)["procedures"]:
        have = set(store.read_artifact(p["ref"]).get("subtask_types", []))
        if have and have & want:
            out.append(dict(p, overlap=sorted(have & want)))
    return out
