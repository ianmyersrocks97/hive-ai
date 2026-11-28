"""Sleep cycle (WO-03): `run_cycle(store_root, ctx)` is called by the supervisor between jobs. Deterministic until the single improvement call.

Rank failure signatures (frequency x impact / repair cost), pick AT MOST ONE target that has an admitted active version, a registered sealed qualification
set plus public dev cases, and remaining allowance; improve it through the qualification-gated `acquire.improve`; write the improvement record; report and
trim the store's tmp dir. Anything else is the decision "no justified change" and costs no inference.

The qualification registry is written only by the operator CLI below (`hive maintenance register-*`); a cycle never writes it and never prints,
logs or returns anything of a qualification set beyond the operator-side improvement record."""
from __future__ import annotations

import base64
import json
import os
import time
from collections import Counter
from pathlib import Path

from . import acquire as A
from . import capability_registry as CR
from . import capcontract as CC
from . import discovery as D
from . import m2_model as M2
from .memory_store import MemoryStore
from .operator_runtime import Refused, _json, _now, _sha
from .storage import Store

QUAL, DEVC, IMPR, DAY, LAST = "maintenance/qualification/", "maintenance/devcases/", "maintenance/improvement/", "maintenance/day/", "maintenance/last"
MODEL = "openai/gpt-oss-20b"  # the local proposer; a hosted backend is refused at the model layer (WO-01)
OBJECTIVE = {"kind": "failure_class", "value": "wrong_output"}
MAX_PER_BASE, MAX_PER_DAY, MIN_ATTEMPTS, TMP_AGE_S = 2, 4, 6, 3600


# ---------------------------------------------------------------- operator registration (explicit CLI only)
def register_qualification(store_root, cap_id, private_dir, set_sha, source="operator-cli"):
    """Verify D/SHA/cases.json hashes to SHA (the suite's own gen_private.set_sha) and record where it lives. Stores no case content."""
    c = CC.get(cap_id)
    if c is None:
        raise Refused(f"unknown capability {cap_id!r}")
    n = len(D.qualification_hashes(c, private_dir, set_sha))
    rec = {"private_dir": str(Path(private_dir).resolve()), "set_sha": set_sha, "n": n, "registered_at": _now(), "source": source}
    s = Store(store_root)
    try:
        s.set(QUAL + cap_id, rec)
    finally:
        s.close()
    return {"cap_id": cap_id, "set_sha": set_sha, "n": n}


def devcases_from_file(cap_id, path):
    """FILE = a list of {name, env} or one repro object ({name?, env} or {name?, pages_decoded}); `expected` is ALWAYS computed here by the contract's own oracle."""
    c = CC.get(cap_id)
    if c is None:
        raise Refused(f"unknown capability {cap_id!r}")
    raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    items = raw if isinstance(raw, list) else [raw]
    oracle, out = D._load("oracle", c), []
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            raise Refused("a dev case must be an object")
        env = it.get("env")
        if isinstance(it.get("pages_decoded"), dict):  # a decoded pages document becomes a files-v2 base64 env exactly like gen_public builds it (it wins over a stored env)
            data = base64.b64encode(json.dumps(it["pages_decoded"], sort_keys=True, separators=(",", ":")).encode("utf-8")).decode("ascii")
            env = {"files": [{"name": "site-pages.json", "format": "base64", "data": data}]}
        if not isinstance(env, dict):
            raise Refused("a dev case needs env or pages_decoded")
        out.append({"name": str(it.get("name") or ("repro" if len(items) == 1 else f"repro-{i}")), "env": env, "expected": oracle.expected(env)})
    return out


def register_devcases(store_root, cap_id, path):
    c = CC.get(cap_id)
    cases = D.check_extra_dev(devcases_from_file(cap_id, path), D._load("gen_public", c).cases()) if c else None
    s = Store(store_root)
    try:
        ref = s.put_artifact({"schema": "hive-devcases-v1", "cap_id": cap_id, "cases": cases})
        s.set(DEVC + cap_id, {"ref": ref, "sha": _sha(_json(cases)), "n": len(cases), "registered_at": _now()})
    finally:
        s.close()
    return {"cap_id": cap_id, "n": len(cases), "names": [k["name"] for k in cases]}


def _devcases(s, cap_id):
    reg = s.get(DEVC + cap_id)
    if not reg:
        return None
    cases = s.read_artifact(reg["ref"]).get("cases")
    return cases if isinstance(cases, list) and _sha(_json(cases)) == reg["sha"] else None


# ---------------------------------------------------------------- ranking
def rank(s, episodes):
    """frequency x impact / (repair_cost + 1e-9) per failure signature. frequency = failed episodes with it, impact = distinct failed jobs with it, repair_cost = 1 +
    earlier improvement experiments on the capability it names (from the verified failure-history episode). Highest first, ties by signature."""
    mem, groups = MemoryStore(s), {}
    for e in episodes:
        if e.get("outcome") != "FAILED" or not e.get("signature"):
            continue
        g = groups.setdefault(e["signature"], {"jobs": [], "caps": Counter()})
        g["jobs"].append(e["job_id"])
        ent = mem.get("episode:" + e["job_id"])
        cap = (((ent or {}).get("value") or {}).get("failed_step") or {}).get("capability")
        if cap:
            g["caps"][cap] += 1
    prior = Counter((x["frozen"].get("improve") or {}).get("cap_id") for x in D.experiments(s))
    rows = []
    for sig, g in groups.items():
        cap = sorted(g["caps"].items(), key=lambda kv: (-kv[1], kv[0]))[0][0] if g["caps"] else None
        freq, impact, cost = len(g["jobs"]), len(set(g["jobs"])), 1 + (prior[cap] if cap else 0)
        jobs = sorted(set(g["jobs"]))
        rows.append({"signature": sig, "capability": cap, "frequency": freq, "impact": impact, "repair_cost": cost, "priority": freq * impact / (cost + 1e-9),
                     "samples": jobs[:3], "episode_ids": ["episode:" + j for j in jobs]})
    return sorted(rows, key=lambda r: (-r["priority"], r["signature"]))


# ---------------------------------------------------------------- allowance
def _today():
    a = M2.campaign_attempts()
    day = a["today"]
    left = a["per_day"][day]["remaining"] if 0 <= day < len(a["per_day"]) else 0
    return day, min(left, a["remaining"])


def allowance(s):
    """(ok, why, day). Campaign attempts and the per-day model-using improvement counter; the per-base-version limit is checked per target."""
    try:
        day, left = _today()
    except Refused as e:
        return False, f"campaign attempts unavailable: {str(e)[:120]}", None
    if left < MIN_ATTEMPTS:
        return False, f"fewer than {MIN_ATTEMPTS} campaign attempts remain today", day
    if (s.get(DAY + str(day)) or {}).get("n", 0) >= MAX_PER_DAY:
        return False, f"{MAX_PER_DAY} model-using improvement experiments already ran this campaign day", day
    return True, None, day


def _target(s, row):
    """-> (None, why) or ({cap, version, qual, cases}, None) for one ranked signature."""
    cap = row["capability"]
    if not cap:
        return None, "no capability is named by the failure"
    try:
        cur = CR.resolve_discovered(s, cap)
    except Refused:
        return None, f"{cap} has no admitted active version"
    q, cases = s.get(QUAL + cap), _devcases(s, cap)
    if not q or not cases:
        return None, f"{cap} has no registered qualification set and dev cases"
    if sum(1 for x in D.experiments(s) if (x["frozen"].get("improve") or {}).get("cap_id") == cap and x["frozen"]["improve"]["base_version"] == cur["version"]) >= MAX_PER_BASE:
        return None, f"{cap} version {cur['version']} already had {MAX_PER_BASE} improvement experiments"
    return {"cap": cap, "version": cur["version"], "qual": q, "cases": cases}, None


# ---------------------------------------------------------------- tmp cleanup
def cleanup(store_root, now=None):
    """Report the store's bytes; delete only files (and then-empty dirs) under <store>/tmp older than one hour. Nothing outside that dir is ever touched."""
    root, now = Path(store_root).resolve(), time.time() if now is None else now
    size = sum(f.stat().st_size for f in root.rglob("*") if f.is_file() and not f.is_symlink())
    tmp, gone, emptied = root / "tmp", 0, set()
    if tmp.is_dir() and not tmp.is_symlink():
        tr = tmp.resolve()
        for f in sorted(tmp.rglob("*"), key=lambda p: -len(p.parts)):
            try:
                if f.is_symlink() or not f.resolve().is_relative_to(tr):
                    continue
                old = f.stat().st_mtime < now - TMP_AGE_S
                if f.is_file() and old:
                    f.unlink(); gone += 1; emptied.add(f.parent)
                elif f.is_dir() and (old or f in emptied) and not any(f.iterdir()):  # a dir we just emptied goes too (its mtime is now)
                    f.rmdir(); emptied.add(f.parent)
            except OSError:
                continue
    return {"store_bytes": size, "tmp_files_deleted": gone}


# ---------------------------------------------------------------- the cycle
def _admit():
    from . import cap_cli as K
    H = K._admission()
    return lambda root, exp, **kw: H.admit(root, exp, None, **kw)  # the default admission key


def run_cycle(store_root, ctx):
    waiting = ctx["queue_waiting"]
    if waiting():
        return {"yielded": True, "at_step": "rank"}
    s = Store(store_root)
    try:
        ranking = rank(s, ctx.get("episodes") or [])
        ok, why, day = allowance(s)
        target = row = None
        if not ranking:
            why = "no failure episodes"
        elif ok:
            for row in ranking:
                target, why = _target(s, row)
                if target:
                    break
        out = {"ranking": ranking, "decision": "no justified change", "why": why}
        if target:
            if waiting():
                return {"yielded": True, "at_step": "improve"}
            with D._txn(s):  # counted BEFORE the call: a crash still used the day's allowance
                k = DAY + str(day)
                s.set(k, {"n": (s.get(k) or {}).get("n", 0) + 1})
    finally:
        s.close()
    if target:
        out.update(decision="improvement attempted", why=None, target={"capability": target["cap"], "base_version": target["version"], "signature": row["signature"]})
        try:
            res = A.improve(store_root, target["cap"], OBJECTIVE, admit=_admit(), requested_model=MODEL,
                            qualification={"private_dir": target["qual"]["private_dir"], "set_sha": target["qual"]["set_sha"]}, extra_dev=target["cases"])
            out["improvement"] = {k: res.get(k) for k in ("state", "exp_id", "version", "active_version")}
            out["improvement_record"] = _record(store_root, res, row)
        except (Refused, M2.Refused, RuntimeError, OSError, ValueError) as e:
            out.update(decision="no justified change", why=f"improvement refused: {type(e).__name__}: {str(e)[:160]}")
    out["cleanup"] = cleanup(store_root, ctx.get("now"))
    out["storage_bytes"] = out["cleanup"]["store_bytes"]
    s = Store(store_root)
    try:
        s.set(LAST, {"at": _now(), "decision": out["decision"], "why": out.get("why"), "target": out.get("target"), "ranked": len(ranking)})
    finally:
        s.close()
    return out


def _record(store_root, res, row):
    """The improvement record (plan 3.4): operator-side, in kv + a store artifact. Counts of the sealed set live here and nowhere a proposer can read."""
    s = Store(store_root)
    try:
        rec = s.get(D.KEY + res["exp_id"])
        fz, imp = rec["frozen"], rec["frozen"]["improve"]
        best = next((p for p in reversed(rec["proposals"]) if p.get("acceptance")), None) or (rec["proposals"] or [None])[-1]
        qe = rec.get("qualification_eval") or {}
        att = (qe.get("attempts") or [None])[-1]
        r = {"improvement_id": "imp-" + res["exp_id"], "exp_id": res["exp_id"], "producer_model": fz["proposer"]["model"],
             "assistance_level": "MIXED" if M2.is_hosted(fz["proposer"]["model"]) else "LOCAL_HIVE", "parent_version": imp["base_version"],
             "motivating_episode_ids": row["episode_ids"], "hypothesis": imp.get("hypothesis"), "change_type": "implementation repair",
             "candidate_hash": rec.get("candidate_sha256") or (best or {}).get("sha256"),
             "development_evidence": {"extra_dev_sha": imp.get("extra_dev_sha"), "proposals": [{"n": p["n"], "sha256": p["sha256"], "dev": p.get("dev")} for p in rec["proposals"]],
                                      "regression": (rec.get("improve_eval") or {}).get("regression")},
             "qualification_evidence": {"set_sha": imp["qualification"]["set_sha"], "n": imp["qualification"]["n"], **{k: att[k] for k in ("met", "previous_pass", "candidate_pass", "gained", "regressed")}} if att else None,
             "retention_evidence": None,
             "resource_delta": {k: rec["ledger"].get(k) for k in ("calls", "in_tokens", "out_tokens", "wall_s", "container_runs")},
             "admission_receipt": {"state": res["state"], "version": res.get("version"), "comparison": res.get("comparison"), "reason": res.get("reason")},
             "rollback_target": imp["base_version"], "recorded_at": _now()}
        ref = s.put_artifact(r)
        s.set(IMPR + res["exp_id"], dict(r, artifact_ref=ref))
        return {"improvement_id": r["improvement_id"], "artifact_ref": ref}
    finally:
        s.close()


# ---------------------------------------------------------------- CLI
def default_ctx(store_root):
    from . import supervisor as SV
    s = Store(store_root)
    try:
        eps = s.get(SV.EPI, [])
        waiting = any(SV.get_job(s, j)["state"] == "QUEUED" for j in SV.job_ids(s))
    finally:
        s.close()
    return {"episodes": eps, "queue_waiting": lambda: waiting}


def status(store_root):
    s = Store(store_root)
    try:
        rows = lambda p: [r[0][len(p):] for r in s.db.execute("SELECT key FROM kv WHERE key LIKE ? ORDER BY key", (p + "%",)).fetchall()]
        try:
            day, left = _today()
        except Refused:
            day = left = None
        return {"qualification_registered": {c: {"set_sha": s.get(QUAL + c)["set_sha"], "n": s.get(QUAL + c)["n"]} for c in rows(QUAL)},
                "devcases_registered": {c: s.get(DEVC + c)["n"] for c in rows(DEVC)}, "campaign_day": day, "attempts_left_today": left,
                "improvements_today": (s.get(DAY + str(day)) or {}).get("n", 0) if day is not None else None, "improvements": rows(IMPR), "last_cycle": s.get(LAST)}
    finally:
        s.close()


def cli(args):
    c, r = args.maint_command, args.store
    if c == "register-qualification":
        return register_qualification(r, args.cap_id, args.private_dir, args.set)
    if c == "register-devcases":
        return register_devcases(r, args.cap_id, args.file)
    if c == "status":
        return status(r)
    out = run_cycle(r, dict(default_ctx(r), now=time.time()))
    if args.json:
        return out
    return f"maintenance: {out.get('decision') or 'yielded'}" + (f" ({out['why']})" if out.get("why") else "") + f"; ranked {len(out.get('ranking') or [])} signatures"
