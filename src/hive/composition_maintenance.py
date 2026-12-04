"""Bounded deterministic housekeeping on public work-order composition records."""
from . import compositions as C, operator_runtime as O

KEY = C.PREFIX + "maintenance"


def episodes(s):
    return [j for jid in s.get("workorder/jobs", [])
            if (j := s.get("workorder/job/" + jid)) and
            j.get("composition", {}).get("episode_ref") and j.get("state") in {"VERIFIED", "BLOCKED"}]


def run_cycle(s, ctx):
    """One proposal at most; no model calls, private memories or second scheduler."""
    if ctx["queue_waiting"]():
        return {"yielded": True}
    now = ctx["clock"]()
    state = s.get(KEY, {"processed": [], "attempts": {}})
    jobs = episodes(s)
    report = {"consolidated": 0, "expired": [], "processed": 0}
    with O._txn(s):
        for family in sorted({j["composition"]["family"] for j in jobs}):
            key = C.PREFIX + "family/" + family
            record = s.get(key)
            if not record:
                continue
            refs = record.get("procedures", [])
            unique = list(dict.fromkeys(refs))
            if unique != refs:
                report["consolidated"] += len(refs) - len(unique)
                record["procedures"] = unique
                s.set(key, record)
        cycles = s.get(C.PREFIX + "cycles", {})
        for cid, cycle in cycles.items():
            if cycle.get("status") == "EVALUATING" and now > cycle.get("deadline", now):
                cycle.update(status="REJECTED", reason="bounded comparison window expired")
                report["expired"].append(cid)
        if report["expired"]:
            s.set(C.PREFIX + "cycles", cycles)
        for job in jobs:
            ref = job["composition"]["episode_ref"]
            if ref not in state["processed"]:
                state["processed"].append(ref)
                report["processed"] += 1
        s.set(KEY, state)
    # Definitions are immutable authorizations, not arbitrary disk exploration.
    eligible = []
    for job in jobs:
        if job["state"] != "VERIFIED":
            continue
        definition = s.read_artifact(job["definition_ref"])
        if definition["order"].get("research_sources") or definition["registry"].get("capabilities"):
            continue
        if s.read_artifact(job["composition"]["recipe_ref"]).get("cycle_id"):
            continue  # never improve an automatic comparison recursively
        eligible.append((job, definition))
    for origin, saved in eligible:
        if not (origin["composition"]["usage"].get("model_calls") or
                any(len(step["attempts"]) > 1 for step in origin["steps"])):
            continue
        for fresh, definition in eligible:
            if origin["composition"]["family"] != fresh["composition"]["family"] or saved["input_manifest"] == definition["input_manifest"]:
                continue
            pair = C.digest([origin["composition"]["episode_ref"], definition["input_manifest"]])
            if pair in state["attempts"]:
                continue
            if ctx["queue_waiting"]():
                return {**report, "yielded": True}
            ok, why = ctx["resources"].eligible(s, category="maintenance", now=now)
            if not ok:
                report["blocked"] = why
                return report
            # Claim before submitting: interruption cannot cause an endless proposal loop.
            state["attempts"][pair] = {"at": now, "state": "attempted"}
            s.set(KEY, state)
            try:
                cycle = C.improve(s.root, origin["job_id"], definition["order"]["input"])
                state["attempts"][pair].update(state="queued", cycle_id=cycle["id"])
                report["improvement"] = cycle["id"]
            except (ValueError, OSError, KeyError) as exc:
                state["attempts"][pair].update(state="rejected", reason=str(exc)[:300])
                report["rejected"] = str(exc)[:300]
            s.set(KEY, state)
            return report
    return report if any(report.values()) else None
