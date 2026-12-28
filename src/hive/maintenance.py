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
import re
import shutil
import time
from datetime import datetime
from collections import Counter
from pathlib import Path

from . import acquire as A
from . import capability_registry as CR
from . import capcontract as CC
from . import discovery as D
from . import m2_model as M2
from . import resource_leases as RL
from .memory_store import MemoryStore
from .operator_runtime import Refused, _json, _now, _sha, _txn
from .storage import Store

QUAL, DEVC, IMPR, LAST = "maintenance/qualification/", "maintenance/devcases/", "maintenance/improvement/", "maintenance/last"
PROMO_ON, ACQ = "maintenance/promote_enabled_at", "maintenance/acquisition/"
MODEL = "openai/gpt-oss-20b"  # the local proposer; a hosted backend is refused at the model layer (WO-01)
OBJECTIVE = {"kind": "failure_class", "value": "wrong_output"}
TMP_AGE_S = 3600
RETIRED_CAPS = {"model_using_improvement_experiments_per_day": 4, "improvement_experiments_per_incumbent": 2, "min_campaign_attempts_today": 6}  # history only; eligibility is the resource lease (B6)
IMPROVE_NEED = (24000, 6000, 300)  # in tokens, out tokens, timeout_s one improvement experiment reserves (history: 22.5k in / 6k out / ~80 s)
AMEND_B6, LEARN_LAST = "maintenance/amendment/B6-leases", "maintenance/learning/last"
STATUSES = ("READY", "ACTIVE", "NEEDS_INPUT", "NO_NEW_EVIDENCE", "LOCAL_RESOURCE_LIMIT", "PAID_RESERVE_PROTECTED", "AWAITING_CHECK")
ACQ_ATTEMPTS = 9  # one acquisition campaign: 3 experiments x 3 calls (g3_qualify.EXP_BUDGET)
ACQ_NEED = (ACQ_ATTEMPTS * 8000, ACQ_ATTEMPTS * 2000, 900)  # the same campaign as a lease reservation


# ---------------------------------------------------------------- operator registration (explicit CLI only)
def register_qualification(store_root, cap_id, private_dir, set_sha, source="operator-cli"):
    """Verify D/SHA/cases.json hashes to SHA (the suite's own gen_private.set_sha) and record where it lives. Stores no case content."""
    c = CC.get(cap_id)
    if c is None:
        raise Refused(f"unknown capability {cap_id!r}")
    D.check_qual_pin(cap_id, set_sha)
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
    if c is None:
        raise Refused(f"unknown capability {cap_id!r}")
    cases = D.check_extra_dev(devcases_from_file(cap_id, path), D._load("gen_public", c).cases())
    oracle = D._load("oracle", c)
    if any(oracle.expected(k["env"]) != k["expected"] for k in cases):
        raise Refused("a dev case's expected answer is not the oracle's")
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


def _day_start(day):
    return M2.campaign_limits()["_t0"] + day * 86400


def improvements_today(s, day):
    """Improvement experiments of THIS store opened in the current campaign day, counted from the experiment records themselves (no separate counter).
    Per store: the global cap across stores is the campaign attempt ledger."""
    t0 = _day_start(day)
    return sum(1 for x in D.experiments(s) if x["frozen"].get("improve") and datetime.fromisoformat(x["opened_at"]).timestamp() >= t0)


def acquisitions_today(s, day):
    """Acquisition campaigns (acq_run experiments grouped by gap = one campaign of up to 3 experiments) of THIS store opened today, from the experiment records."""
    t0 = _day_start(day)
    gaps = {x["gap_key"] for x in D.experiments(s) if x["frozen"].get("acq_run") and datetime.fromisoformat(x["opened_at"]).timestamp() >= t0}
    for (k,) in s.db.execute("SELECT key FROM kv WHERE key LIKE ?", (ACQ + "%",)).fetchall():  # a claim counts from the moment it is written (a crash before open_experiment keeps its slot)
        c = s.get(k)
        at = isinstance(c, dict) and (c.get("at") or c.get("recorded_at"))  # the claim's "at", or the final record that replaced it
        if at and datetime.fromisoformat(at).timestamp() >= t0:
            gaps.add(c.get("gap_key") or k[len(ACQ):])
    return len(gaps)


def _day():
    try:
        return _today()[0]
    except Refused:
        return None  # the retired attempt ledger is history now: its absence no longer blocks anything


def allowance(s, need=IMPROVE_NEED):
    """(ok, why, day). The finite resource lease envelope (A1-resource-leases) replaces the retired 4/day, 2/incumbent and 6-attempt gates: ok only when the envelope has room for `need`
    (in tokens, out tokens, timeout_s). The historical counters stay readable via improvements_today / status; they no longer decide anything. Never call inside a store transaction."""
    ok, why = RL.eligible(s, *need, category="maintenance")
    return ok, why, _day()


def gate_status(why):
    """Map a lease refusal to the surfaced status: paid/hosted work is PAID_RESERVE_PROTECTED, anything else about the envelope is LOCAL_RESOURCE_LIMIT."""
    return "PAID_RESERVE_PROTECTED" if why and "paid" in why.lower() else "LOCAL_RESOURCE_LIMIT"


def ensure_amendment(store_root):
    """Persist (once, idempotent) the maintenance side of the amendment BEFORE the retired caps stop gating: what was retired, the historical counters as they stood, and the gate that replaces them."""
    RL.ensure_amendment(store_root)
    s = Store(store_root)
    try:
        with D._txn(s):
            cur = s.get(AMEND_B6)
            if cur:
                return cur
            exps = D.experiments(s)
            per_base = Counter(f"{(x['frozen'].get('improve') or {}).get('cap_id')}@{x['frozen']['improve']['base_version']}" for x in exps if x["frozen"].get("improve"))
            rec = {"amendment": "B6-maintenance-leases", "at": _now(), "retired_caps": RETIRED_CAPS, "gate": "resource_leases.eligible (category maintenance)",
                   "historical_counters": {"improvement_experiments": sum(per_base.values()), "improvements_per_incumbent": dict(per_base), "acquisition_experiments": sum(1 for x in exps if x["frozen"].get("acq_run"))},
                   "repeat_rule": "an incumbent is re-attempted only with a failure episode no earlier improvement of it was motivated by (evidence, not a count)", "no_self_renew": True}
            s.set(AMEND_B6, rec)
            return rec
    finally:
        s.close()


def _pending(s, cap, version, upgrade=False):
    """The target's non-terminal improvement experiment of the SAME kind (qualified or upgrade) whose frozen contract is the one that kind needs now: the repo's
    current contract (an upgrade's own to_contract_sha, a qualified repair's admitted == repo contract). Anything else is never resumed (it could only fail again)."""
    want = CC.sha(CC.get(cap))
    def ok(x):
        i = x["frozen"].get("improve") or {}
        return (x.get("state") not in D.TERMINAL and i.get("cap_id") == cap and i["base_version"] == version and bool(i.get("upgrade")) == upgrade
                and (upgrade or i.get("qualification")) and (x["frozen"].get("contract") or {}).get("sha256") == want)
    return next((x["exp_id"] for x in D.experiments(s) if ok(x)), None)


def _target(s, row):
    """-> (None, why) or ({cap, version, qual, cases}, None) for one ranked signature."""
    cap = row["capability"]
    if not cap:
        return None, "no capability is named by the failure"
    try:
        cur = CR.resolve_discovered(s, cap)
    except Refused:
        return None, f"{cap} has no admitted active version"
    try:  # a repo contract newer than the admitted one: the only improvement that can still be opened is an upgrade, and it needs no qualification set
        D.upgrade_of(CC.normalize(cur["statement"]), CC.get(cap))
        upgrade = True
    except (Refused, KeyError, TypeError):
        upgrade = False
    q, cases = s.get(QUAL + cap), _devcases(s, cap)
    if not upgrade and (not q or not cases):
        return None, f"{cap} has no registered qualification set and dev cases"
    prior = [x for x in D.experiments(s) if (x["frozen"].get("improve") or {}).get("cap_id") == cap and x["frozen"]["improve"]["base_version"] == cur["version"]]
    seen = {e for x in prior for e in ((s.get(IMPR + x["exp_id"]) or {}).get("motivating_episode_ids") or [])}
    if prior and not (set(row.get("episode_ids") or []) - seen):
        return None, f"NO_NEW_EVIDENCE: {cap} version {cur['version']} was already improved from every failure episode that names it ({len(prior)} earlier experiments)"
    return {"cap": cap, "version": cur["version"], "qual": q, "cases": cases, **({"upgrade": True} if upgrade else {})}, None


# ---------------------------------------------------------------- tmp cleanup
def cleanup(store_root, now=None):
    """Report the store's bytes; delete only files (and then-empty dirs) under <store>/tmp older than one hour. Nothing outside that dir is ever touched."""
    root, now = Path(store_root).resolve(), time.time() if now is None else now
    size = sum(f.stat().st_size for f in root.rglob("*") if f.is_file() and not f.is_symlink())
    tmp, gone, emptied = root / "tmp", 0, set()
    if tmp.is_dir() and not tmp.is_symlink() and tmp.resolve().is_relative_to(root):  # a Windows junction is not a symlink: resolve it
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
    """One sleep cycle = at most ONE actual bounded unit of work, then a checkpoint and a yield. Priority: active/recovery (yield) -> relevant blocked learning (promote, resume a
    lease-blocked improvement, verify a candidate) -> skills/partials (consolidate episodes, capability acquisition, ranked capability repair) -> train/rehearse (the skill ranker)
    -> cleanup of unreferenced duplicate/temp development material. Eligibility is the resource lease envelope, not the retired 4/day and 2/incumbent caps. Idle checks are
    deterministic: no model runs unless a unit that needs one is eligible."""
    waiting = ctx["queue_waiting"]
    if waiting():
        return {"yielded": True, "status": "ACTIVE", "at_step": "rank", "next_action": "none: interactive/recovery work has priority; maintenance resumes when the queue is empty"}
    ensure_amendment(store_root)  # the amendment is persisted before any lease replaces a cap
    promoted = []
    if promote(store_root, waiting, promoted) is None:
        return {"yielded": True, "at_step": "promote", **({"promoted": promoted} if promoted else {})}
    skill = None if promoted else learning_unit(store_root, ctx, tiers=(1, 2))
    if skill is None and not promoted:  # a queued job asked the learning unit to yield
        return {"yielded": True, "at_step": "learn"}
    acq = {} if (promoted or skill.get("did_work")) else acquire(store_root, ctx, waiting)
    if acq is None:
        return {"yielded": True, "at_step": "acquire", **({"promoted": promoted} if promoted else {})}
    s = Store(store_root)
    target = row = ranking = None
    try:
        ranking = rank(s, ctx.get("episodes") or [])
        ok, why, day = allowance(s)
        if not ranking:
            why = "no failure episodes"
        elif ok and not promoted and not acq and not (skill or {}).get("did_work"):
            with D._txn(s):  # the decision is read in one transaction (the experiment records themselves are the history)
                for row in ranking:
                    target, why = _target(s, row)
                    if target:
                        target["pending"] = _pending(s, target["cap"], target["version"], bool(target.get("upgrade")))
                        break
        elif not ok and ranking:
            why = why  # the lease gate's reason, surfaced as is
        out = {"ranking": ranking, "decision": "no justified change", "why": why, **({"promoted": promoted} if promoted else {}), **({"acquisition": acq} if acq else {}),
               **({"unit": skill} if skill and skill.get("kind") else {})}
        if not ok and ranking:
            out["status"] = gate_status(why)
        if target and waiting():
            return {"yielded": True, "at_step": "improve", **({"promoted": promoted} if promoted else {}), **({"acquisition": acq} if acq else {})}
    finally:
        s.close()
    if target:
        out.update(decision="improvement attempted", why=None, target={"capability": target["cap"], "base_version": target["version"], "signature": row["signature"]})
        try:
            qual = None if target.get("upgrade") else {"private_dir": target["qual"]["private_dir"], "set_sha": target["qual"]["set_sha"]}
            res = (_resume(store_root, target["pending"], qual) if target["pending"] else
                   A.improve(store_root, target["cap"], OBJECTIVE, admit=_admit(), requested_model=MODEL, **({"upgrade": True} if qual is None else {"qualification": qual, "extra_dev": target["cases"]})))
            out["improvement"] = {k: res.get(k) for k in ("state", "exp_id", "version", "active_version")}
            out["improvement_record"] = _record(store_root, res, row)
        except (Refused, M2.Refused, RuntimeError, OSError, ValueError) as e:
            out.update(decision="no justified change", why=f"improvement refused: {type(e).__name__}: {str(e)[:160]}")
    did = bool(promoted or acq or target or (skill or {}).get("did_work"))
    if not did and not waiting():  # tier 3 then tier 4: only when nothing above did work, so a cycle stays ONE unit
        for tier_fn in (train_unit, cleanup_unit):
            u = tier_fn(store_root, ctx)
            if u:
                if u.get("did_work") or "unit" not in out:
                    out["unit"] = u
                else:
                    out.setdefault("also_considered", []).append(u)
                if u.get("did_work"):
                    did = True
                    break
    if not waiting():
        from . import sleep_cycle as SC
        try:
            out["sleep"] = SC.run(store_root, ranking or [], waiting, ctx.get("now"))
        except Exception as e:  # visible, never fatal to the cycle that already did its work
            out["sleep"] = {"error": f"{type(e).__name__}: {str(e)[:160]}"}
    out["cleanup"] = cleanup(store_root, ctx.get("now"))
    out["storage_bytes"] = out["cleanup"]["store_bytes"]
    out["learning_status"] = learning_status(store_root, ctx)
    s = Store(store_root)
    try:
        s.set(LAST, {"at": _now(), "decision": out["decision"], "why": out.get("why"), "target": out.get("target"), "ranked": len(ranking or [])})
        s.set(LEARN_LAST, {"at": _now(), "did_work": did, "unit": (out.get("unit") or {}).get("kind"), "episodes_seen": len(ctx.get("episodes") or []), "status": out["learning_status"]["status"]})
    finally:
        s.close()
    return out


# ---------------------------------------------------------------- gap acquisition (c5d WO-10)
def _g3():
    """scripts/g3_qualify.py (the production campaign driver), loaded by path, never copied."""
    import importlib.util
    import sys
    if "g3_qualify" not in sys.modules:
        spec = importlib.util.spec_from_file_location("g3_qualify", Path(__file__).resolve().parents[2] / "scripts" / "g3_qualify.py")
        m = sys.modules["g3_qualify"] = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(m)
        except BaseException:
            sys.modules.pop("g3_qualify", None)
            raise
    return sys.modules["g3_qualify"]


def _acq_gaps(s, g3):
    """[(gap_key, contract, jobs)] in gap-key order: gaps a supervisor job recorded, with a repo contract, nothing retained for it, no acquisition record or acq_run
    experiment, and no ad-hoc experiment still open or passed (promote() owns a passed one)."""
    out = []
    for (k,) in s.db.execute("SELECT key FROM kv WHERE key LIKE 'operator/gap/%' ORDER BY key").fetchall():
        gap = s.get(k)
        try:
            c = CC.contract_for_gap(gap["missing_step"])
        except (KeyError, TypeError, AttributeError):
            continue
        jobs = _gap_jobs(s, gap)
        if not c or not jobs or s.get(ACQ + k) or any(x["frozen"].get("acq_run") or x.get("state") not in D.TERMINAL or x["state"] == "CANDIDATE_PASSED" for x in D.experiments(s, k)):
            continue
        if not g3.retained(s.root, c["capability_id"]):
            out.append((k, c, jobs))
    return out


def _acq_inputs(gap, jobs):
    """(job, inputs) of the first recorded job whose permitted inputs are unchanged and whose goal text still makes this gap's deliverable, else None."""
    from . import goal_runner as G
    from . import supervisor as SV
    for j in jobs:
        try:
            sc = j["scope"]
            if SV.manifest_hash(sc["allowed_root"], j["sources"]) != j["input_manifest_hash"]:
                continue
            ins = G.load_inputs(sc["allowed_root"], j["sources"])
            if G.make_contract(j["goal"], ins).get("deliverable") == gap["unmet_type"]:
                return j, ins
        except (Refused, ValueError, OSError, KeyError):
            continue
    return None


def _acq_room(s):
    """None when one acquisition campaign fits the lease envelope, else the {"skipped": why} summary. Never inside a store transaction."""
    ok, why = RL.eligible(s, *ACQ_NEED, category="maintenance")
    return None if ok else {"skipped": why, "status": gate_status(why)}


def _gap_mismatch(s, key, job, ins):
    """None when the recorded job still re-derives the recorded gap (key and missing_step), else the reason."""
    from . import goal_runner as G
    try:
        con = G.make_contract(job["goal"], ins, allow_discovery=False)
        ms = G.missing_step(s, con)
        k = "operator/gap/" + G._sha(G._json([con["deliverable"], sorted(i["type"] for i in con["inputs"])] + ([ms[0]] if ms else [])))[:16]
    except (Refused, ValueError, KeyError, TypeError) as e:
        return f"gap recompute failed: {type(e).__name__}: {str(e)[:120]}"
    if k != key or not ms or ms[0] != s.get(key).get("missing_step"):
        return f"gap mismatch: the recorded job now yields {k}, not {key}"
    return None


def acquire(store_root, ctx, waiting):
    """Sleep-cycle step after promote, before ranking: AT MOST ONE gap recorded by a supervisor job goes through the production acquisition driver
    (g3_qualify.acquire_gap: its own frozen per-experiment budget, <= 3 experiments, admission with the default key). Deterministic until that call; resource_leases.eligible
    decides admission, with historical day/attempt counters retained only for reporting. A refused or failed campaign is recorded once (the ACQ claim is written BEFORE
    the call) and never retried. -> None when a queued job asks the cycle to yield, {} when there is nothing to do, else {"skipped": why} or the record summary."""
    g3 = _g3()
    s = Store(store_root)
    try:
        cands = _acq_gaps(s, g3)
        if not cands:
            return {}
        if waiting():
            return None
        if skip := _acq_room(s):
            return skip
        if why := _preflight():
            return {"skipped": why}  # nothing recorded: retried next cycle
        pick = next(((k, c, jobs, got) for k, c, jobs in cands if (got := _acq_inputs(s.get(k), jobs))), None)
        if not pick:
            return {"skipped": "no recorded job has unchanged permitted inputs and a goal text that still makes the gap's deliverable"}
        key, c, jobs, (job, ins) = pick
        if why := _gap_mismatch(s, key, job, ins):
            return {"skipped": why}
        if waiting():
            return None
        with D._txn(s):  # the claim is written before the call (idempotent); the envelope was checked above and every model call reserves its own lease
            if s.get(ACQ + key):
                return {}
            s.set(ACQ + key, {"state": "ATTEMPTING", "gap_key": key, "capability": c["capability_id"], "pid": os.getpid(), "at": _now()})
    finally:
        s.close()
    from types import SimpleNamespace
    from . import cap_cli
    a = SimpleNamespace(private=None, model="auto", stub_endpoint=ctx.get("stub_endpoint"), admit_key=str(cap_cli._admission().DEFAULT_KEY), manifest=None)
    try:
        res = g3.acquire_gap(a, str(store_root), "maintenance", c["capability_id"], job["goal"], ins)
    except Exception as e:  # experiments may be open and nothing admitted: the record says so and nothing re-runs the campaign
        res = {"state": "ACQUISITION_ERROR", "reason": f"{type(e).__name__}: {str(e)[:200]}"}
        s = Store(store_root)
        try:
            last = next(iter([x for x in D.experiments(s, key) if x["frozen"].get("acq_run")][-1:]), None)
        finally:
            s.close()
        if last and last["state"] == "CANDIDATE_PASSED":  # passed, admission failed: the operator admits by hand, nothing retries
            res.update(state="CANDIDATE_PASSED_UNADMITTED", next=f"python scripts/hive_admission.py admit --store {store_root} --exp {last['exp_id']} --key {a.admit_key}")
    else:
        if "gap_ref" in res and res["gap_ref"] != key:
            res = dict(res, state="ACQUISITION_ERROR", reason=f"gap mismatch: acquire_gap worked on {res.get('gap_ref')}, not {key}")
    return _acq_record(store_root, key, c, jobs, res)


def _acq_record(store_root, key, c, jobs, res):
    s = Store(store_root)
    try:
        exps = [x for x in D.experiments(s, key) if x["frozen"].get("acq_run")]
        last = exps[-1] if exps else None
        model = ((last or {}).get("frozen") or {}).get("proposer", {}).get("model")
        att = res.get("attempts") or []
        r = {"improvement_id": "imp-" + (last["exp_id"] if last else "acq-" + key.rsplit("/", 1)[-1]), "exp_id": last and last["exp_id"], "gap_key": key, "capability": c["capability_id"],
             "producer_model": model, "assistance_level": "MIXED" if model and M2.is_hosted(model) else "LOCAL_HIVE", "parent_version": None,
             "motivating_job_ids": sorted(j["job_id"] for j in jobs), "motivating_episode_ids": sorted(j["episode_id"] for j in jobs),
             "change_type": "new capability (composition)" if len(set(c["inputs"]["types"])) > 1 else "new capability",
             "candidate_hash": last and last.get("candidate_sha256"), "attempts": att, "cost": res.get("cost"), "experiments": [x["exp_id"] for x in exps],
             "admission_receipt": {"state": res.get("state"), "reason": res.get("reason"), "admission": res.get("admission"), "next": res.get("next")},
             "rollback_target": None, "recorded_at": _now()}
        ref = s.put_artifact(r)
        s.set(ACQ + key, dict(r, state=res.get("state") or "UNKNOWN", artifact_ref=ref))
        if last:
            s.set(IMPR + last["exp_id"], dict(r, artifact_ref=ref))  # beside the other improvement records (status lists them)
        return {"gap_key": key, "capability": c["capability_id"], "state": res.get("state"), "improvement_id": r["improvement_id"], "artifact_ref": ref, "attempts": len(att), "cost": res.get("cost")}
    finally:
        s.close()


def _unadmitted_gap_passes(s):
    """This store's own gap-discovery experiments (not improvements, authored or sealed) that passed and were never put to the admission authority: no promotion record
    and no admit/rejected event for them on the capability's chain. One malformed or old-format record is skipped, never fatal."""
    out = []
    for x in D.experiments(s):
        try:
            fz = x["frozen"]
            if x.get("state") != "CANDIDATE_PASSED" or fz.get("improve") or fz.get("authored") or fz.get("sealed_final") or fz.get("eval_policy") or s.get(IMPR + x["exp_id"]):
                continue
            seen = any(e.get("exp_id") == x["exp_id"] for e in CR.history(s, D.contract_of(x)["capability_id"]))  # old records (no frozen.contract) resolve by gap signature
        except (Refused, KeyError, TypeError, AttributeError):
            continue  # a broken chain or an unreadable record is the operator's problem, not something to admit onto
        if not seen:
            out.append(x)
    return out


def _gap_jobs(s, gap):
    from . import supervisor as SV
    return [j for j in (SV.get_job(s, i) for i in SV.job_ids(s)) if j.get("goal_id") in (gap or {}).get("goal_ids", []) and j.get("episode_id")]


def _promotable(s):
    """Narrowed (WO-09b): not an acquisition run's own experiment (its driver waits for the key holder on purpose), at least one supervisor job recorded on the gap,
    and opened after promotion was first enabled (stored once in kv)."""
    on = s.get(PROMO_ON)
    if on is None:
        s.set(PROMO_ON, on := _now())
    return [x for x in _unadmitted_gap_passes(s) if not x["frozen"].get("acq_run") and str(x.get("opened_at")) > on and _gap_jobs(s, s.get(x.get("gap_key")))]


def _preflight():
    """None when an admission can be attempted, else the reason: default key file, ssh-keygen, container runtime (the checks admission itself would hit later)."""
    import subprocess
    try:
        from . import cap_cli
        key = cap_cli._admission().DEFAULT_KEY
    except Refused as e:
        return str(e)[:160]
    if not Path(key).is_file():
        return f"admission key missing: {key}"
    if not CR.keygen():
        return "ssh-keygen not available"
    try:
        if subprocess.run(["docker", "info"], capture_output=True, timeout=30).returncode:
            return "container runtime does not answer"
    except (OSError, subprocess.SubprocessError):
        return "container runtime does not answer"
    return None


def _alive(pid):
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except OSError:
            return True
    import ctypes
    h = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))  # QUERY_LIMITED_INFORMATION; os.kill would terminate on Windows
    if not h:
        return False
    code = ctypes.c_ulong()
    ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(h)
    return code.value == 259  # STILL_ACTIVE


def _chain_admit(s, exp):
    for cid in CR.cap_ids(s):
        try:
            for e in CR.history(s, cid):
                if e.get("type") == "admit" and e.get("exp_id") == exp:
                    return e
        except Refused:
            continue
    return None


def _settle(store_root, exp, err=None):
    """What happened to exp at the authority, from the chain only: an admit event = ADMITTED; a plain refusal = ADMISSION_REFUSED; else ADMISSION_UNKNOWN. Never re-admits."""
    s = Store(store_root)
    try:
        e = _chain_admit(s, exp)
    finally:
        s.close()
    if e:
        return {"state": "ADMITTED", **{k: e.get(k) for k in ("version", "statement_sha")}}
    if isinstance(err, (Refused, M2.Refused)):
        return {"state": "ADMISSION_REFUSED", "reason": f"{type(err).__name__}: {str(err)[:240]}"}
    return {"state": "ADMISSION_UNKNOWN", "reason": "no admit event on the chain; check by hand before any retry" + (f" ({type(err).__name__}: {str(err)[:160]})" if err else "")}


def _claim(store_root, exp):
    """Write the ATTEMPTING placeholder before admit, inside one transaction; False when any record (a live claim, a leftover, a final record) already exists."""
    s = Store(store_root)
    try:
        with D._txn(s):
            if s.get(IMPR + exp):
                return False
            s.set(IMPR + exp, {"state": "ATTEMPTING", "exp_id": exp, "pid": os.getpid(), "at": _now()})
        return True
    finally:
        s.close()


def _leftovers(store_root):
    s = Store(store_root)
    try:
        rows = [(k, s.get(k)) for (k,) in s.db.execute("SELECT key FROM kv WHERE key LIKE ?", (IMPR + "%",)).fetchall()]
        return [k[len(IMPR):] for k, v in rows if isinstance(v, dict) and v.get("state") == "ATTEMPTING" and v.get("pid") != os.getpid() and not _alive(v.get("pid") or 0)]
    finally:
        s.close()


def _promote_one(store_root, exp, res):
    try:
        return dict(_new_capability_record(store_root, exp, res), state=res["state"])
    except Exception as e:  # the placeholder stays ATTEMPTING: the next cycle finishes it from the chain
        return {"exp_id": exp, "state": res["state"], "record_error": f"{type(e).__name__}: {str(e)[:160]}"}


def promote(store_root, waiting, done=None):
    """Sleep-cycle step before ranking (plan 3.3): put each passed, unadmitted gap-discovery experiment to the existing admission authority, ONCE (an ATTEMPTING
    placeholder is written first; a crash leaves it for the next cycle to settle from the chain, never to re-admit). No inference. Returns the list of {exp_id, state, ...}
    (also appended to `done` as it goes), or None when a queued job asks the cycle to yield."""
    out = done if done is not None else []
    for exp in _leftovers(store_root):
        out.append(_promote_one(store_root, exp, _settle(store_root, exp)))
    s = Store(store_root)
    try:
        todo = [x["exp_id"] for x in _promotable(s)]
    finally:
        s.close()
    why = _preflight() if todo else None
    for exp in todo:
        if waiting():
            return None
        if why:
            out.append({"exp_id": exp, "state": "PREFLIGHT_FAILED", "reason": why})  # nothing recorded: retryable next cycle
            continue
        if not _claim(store_root, exp):
            continue
        try:
            res = dict(_admit()(str(store_root), exp), state="ADMITTED")
        except Exception as e:
            res = _settle(store_root, exp, e)
        out.append(_promote_one(store_root, exp, res))
    return out


def _new_capability_record(store_root, exp_id, res):
    """The improvement record of a learned NEW capability (no parent version, so no rollback target). Motivating episodes = the supervisor jobs whose goals recorded the gap."""
    s = Store(store_root)
    try:
        rec = s.get(D.KEY + exp_id)
        fz, gap = rec["frozen"], s.get(rec["gap_key"]) or {}
        jobs = _gap_jobs(s, gap)
        best = next((p for p in reversed(rec["proposals"]) if p.get("acceptance")), None) or (rec["proposals"] or [None])[-1]
        r = {"improvement_id": "imp-" + exp_id, "exp_id": exp_id, "producer_model": fz["proposer"]["model"],
             "assistance_level": "MIXED" if M2.is_hosted(fz["proposer"]["model"]) else "LOCAL_HIVE", "parent_version": None,
             "motivating_episode_ids": sorted(j["episode_id"] for j in jobs), "hypothesis": gap.get("desired_behavior"), "change_type": "new capability (composition)" if len(set(gap.get("input_types") or [])) > 1 else "new capability",
             "candidate_hash": rec.get("candidate_sha256") or (best or {}).get("sha256"),
             "development_evidence": {"gap_key": rec["gap_key"], "capability_id": D.contract_of(rec)["capability_id"], "proposals": [{"n": p["n"], "sha256": p["sha256"], "dev": p.get("dev")} for p in rec["proposals"]]},
             "qualification_evidence": None, "retention_evidence": None,
             "resource_delta": {k: rec["ledger"].get(k) for k in ("calls", "in_tokens", "out_tokens", "wall_s", "container_runs")},
             "admission_receipt": {k: res.get(k) for k in ("state", "version", "statement_sha", "event_ref", "reason")},
             "rollback_target": None, "recorded_at": _now()}
        ref = s.put_artifact(r)
        s.set(IMPR + exp_id, dict(r, artifact_ref=ref))
        return {"improvement_id": r["improvement_id"], "exp_id": exp_id, "artifact_ref": ref}
    finally:
        s.close()


def _resume(store_root, exp_id, qual):
    """Run an unfinished experiment on (resumes; opens nothing). Mirrors the tail of acquire.improve for the qualified path."""
    done = D.run_experiment(store_root, exp_id, requested_model=MODEL, qualification_dir=qual["private_dir"] if qual else None)
    s = Store(store_root)
    try:
        cap, out = done["frozen"]["improve"]["cap_id"], {"cap_id": done["frozen"]["improve"]["cap_id"], "exp_id": exp_id, "version": None, "reason": done.get("reason")}
        if done["state"] not in D.TERMINAL:
            return dict(out, state=done["state"], active_version=A._active(s, cap))
        if done["state"] == "CANDIDATE_PASSED":
            s.close()
            try:
                res = _admit()(str(store_root), exp_id, **({"qualification_dir": qual["private_dir"]} if qual else {}))
            except Refused as e:
                s = Store(store_root)
                return dict(out, state="ADMISSION_REFUSED", reason=str(e)[:240], active_version=A._active(s, cap))
            s = Store(store_root)
            r, ref = D.comparison(s, s.get(D.KEY + exp_id), admitted=res)
            return dict(out, state="ADMITTED", version=res["version"], active_version=A._active(s, cap), comparison={"ref": ref, "receipt_sha256": r["receipt_sha256"]})
        r, ref = D.comparison(s, done, reason=done.get("reason") or done["state"])
        CR.append(s, cap, "rejected", exp_id=exp_id, reason=f"improvement {done['state']}: {str(done.get('reason'))[:200]}")
        return dict(out, state="REJECTED", active_version=A._active(s, cap), comparison={"ref": ref, "receipt_sha256": r["receipt_sha256"]})
    finally:
        s.close()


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
             "motivating_episode_ids": row["episode_ids"], "hypothesis": imp.get("hypothesis"), "change_type": "contract upgrade" if imp.get("upgrade") else "implementation repair",
             "candidate_hash": rec.get("candidate_sha256") or (best or {}).get("sha256"),
             "development_evidence": {"extra_dev_sha": imp.get("extra_dev_sha"), "proposals": [{"n": p["n"], "sha256": p["sha256"], "dev": p.get("dev")} for p in rec["proposals"]],
                                      "regression": (rec.get("improve_eval") or {}).get("regression")},
             "qualification_evidence": {"set_sha": imp["qualification"]["set_sha"], "n": imp["qualification"]["n"], **{k: att[k] for k in ("met", "previous_pass", "candidate_pass", "gained", "regressed")}} if att else None,
             "retention_evidence": None,
             "resource_delta": {k: rec["ledger"].get(k) for k in ("calls", "in_tokens", "out_tokens", "wall_s", "container_runs")},
             "admission_receipt": {"state": res["state"], "version": res.get("version"), "comparison": res.get("comparison"), "reason": res.get("reason")},
             "rollback_target": imp["base_version"], "recorded_at": _now(), **({"upgrade": imp["upgrade"]} if imp.get("upgrade") else {})}
        ref = s.put_artifact(r)
        s.set(IMPR + res["exp_id"], dict(r, artifact_ref=ref))
        return {"improvement_id": r["improvement_id"], "artifact_ref": ref}
    finally:
        s.close()


# ---------------------------------------------------------------- skill learning units (B3/B5/B7 under the B6 priority order)
def _skills():
    from . import executable_skills as ES
    return ES


def _executor_present():
    import importlib.util
    try:
        return importlib.util.find_spec(_skills().EXECUTOR_MODULE) is not None
    except (ImportError, ValueError):
        return False


def _source_episodes(store_root, ctx):
    """Episodes of finished source-workflow jobs (kv source/episode/*, where source_workflow stores them before handing them to the learning lane); ctx['source_episodes'] overrides.
    Normally source_workflow has already captured/recorded each one: this is the crash-safe backfill."""
    if ctx.get("source_episodes") is not None:
        return list(ctx["source_episodes"])
    s = Store(store_root)
    try:
        return [e for e in (s.get(r[0]) for r in s.db.execute("SELECT key FROM kv WHERE key LIKE 'source/episode/%' ORDER BY key").fetchall()) if isinstance(e, dict)]
    finally:
        s.close()


def _cap_candidates(store_root):
    """[(exp_id, improvement record)] of rejected capability improvements whose qualification evidence shows real gain and no continuation record yet."""
    ES, out, s = _skills(), [], Store(store_root)
    try:
        for (k,) in s.db.execute("SELECT key FROM kv WHERE key LIKE ? ORDER BY key", (IMPR + "%",)).fetchall():
            r, q = s.get(k), (s.get(k) or {}).get("qualification_evidence") or {}
            exp_id = k[len(IMPR):]
            if q.get("gained", 0) > 0 and not q.get("met") and (r.get("admission_receipt") or {}).get("state") == "REJECTED" and not s.get(ES.K_IMP + "cap-" + exp_id) and s.get(D.KEY + exp_id):
                out.append((exp_id, r))
    finally:
        s.close()
    return out


def _skill_units(store_root, ctx):
    ES = _skills()
    units, s = [], Store(store_root)
    try:
        seen = {r[0][len(ES.K_EPI):] for r in s.db.execute("SELECT key FROM kv WHERE key LIKE ?", (ES.K_EPI + "%",)).fetchall()}
    finally:
        s.close()
    for imp in ES.improvements(store_root, {"QUEUED", "RETRY_READY"}):  # tier 1: blocked learning that can resume
        b = imp["bounds"]
        units.append({"tier": 1, "kind": "run_improvement", "id": imp["imp_id"], "need": (b["in_tokens"], b["out_tokens"], b["timeout_s"]), "category": "maintenance"})
    for imp in ES.improvements(store_root, {"CANDIDATE"}):
        units.append({"tier": 1, "kind": "verify_candidate", "id": imp["imp_id"], "need": (0, 0, 120), "category": "maintenance", "needs_executor": True})
    for exp_id, r in _cap_candidates(store_root):  # tier 1: a capability candidate that nearly worked (gained, but regressed): narrow it, never regenerate it
        units.append({"tier": 1, "kind": "cap_continuation", "id": exp_id, "need": (3072, 1024, 120), "category": "maintenance"})
    for ep in _source_episodes(store_root, ctx):  # tier 2: a finished source job not yet consolidated into a skill / failure record
        if ep.get("job_id") and ep["job_id"] not in seen:
            units.append({"tier": 2, "kind": "consolidate_episode", "id": ep["job_id"], "need": (0, 0, 0), "category": "maintenance", "episode": ep})
    import importlib.util  # P09 lane F: registered operational-learning hypotheses are ordinary maintenance units (submit / watch / evaluate / observe)
    if importlib.util.find_spec("hive.operational_learning"):
        try:
            from . import operational_learning as OL
            units += OL.units(store_root)
        except Exception as e:  # visible, never silent and never fatal to the other learning units
            units.append({"tier": 1, "kind": "oplearn_unavailable", "id": "!error", "need": (0, 0, 0), "category": "maintenance", "error": f"{type(e).__name__}: {str(e)[:160]}"})
    try:  # P11: registered installed-component upstream watches are ordinary tier-2 units (one per supervisor-numbered cycle)
        if importlib.util.find_spec("hive.upstream_learning"):
            from . import upstream_learning as UL
            units += UL.units(store_root)
    except Exception as e:  # visible, never silent and never fatal; a failed module is NOT imported again by the dispatch below
        units.append({"tier": 2, "kind": "upstream_inspect", "id": "!error", "need": (0, 0, 0), "category": "maintenance", "error": f"{type(e).__name__}: {str(e)[:160]}"})
    return sorted(units, key=lambda u: (u["tier"], u["id"]))


# ---------------------------------------------------------------- P11: restrictive maintenance scope (supervisor control key `maintenance_scope`)
SCOPE_KINDS = ("upstream_watch", "oplearn_evaluate", "oplearn_observe")
SCOPE_VISIBLE = ("oplearn_unavailable", "upstream_inspect")   # enumeration-failure reports: they never do work, so a scoped cycle still shows a broken enumerator


def maintenance_scope(value):
    """Validate the control value. -> (tuple of kinds | None, problem | None). None (absent/null) = the unchanged complete cycle; anything else must be a non-empty list of
    unique kinds from SCOPE_KINDS. A scope can only RESTRICT what maintenance does; it grants nothing."""
    if value is None: return None, None
    if type(value) is not list or not value: return None, "maintenance_scope must be a non-empty list of unit kinds " + repr(SCOPE_KINDS)
    if any(type(x) is not str for x in value): return None, "maintenance_scope entries must be strings"
    unknown = [x for x in value if x not in SCOPE_KINDS]
    if unknown: return None, "maintenance_scope names unknown kinds: " + repr(unknown)[:200]
    if len(set(value)) != len(value): return None, "maintenance_scope kinds must be unique"
    return tuple(value), None


def _scoped_units(store_root, kinds):
    """Only the requested kinds, read from their own owners' enumerators; the skill/improvement/episode/cap-candidate enumeration is never read."""
    import importlib.util
    units, want_ol = [], [k for k in kinds if k.startswith("oplearn_")]
    if want_ol:
        try:
            if importlib.util.find_spec("hive.operational_learning"):
                from . import operational_learning as OL
                units += OL.units(store_root, kinds=want_ol)
        except Exception as e:
            units.append({"tier": 1, "kind": "oplearn_unavailable", "id": "!error", "need": (0, 0, 0), "category": "maintenance", "error": f"{type(e).__name__}: {str(e)[:160]}"})
    if "upstream_watch" in kinds:
        try:
            if importlib.util.find_spec("hive.upstream_learning"):
                from . import upstream_learning as UL
                units += UL.units(store_root)
        except Exception as e:
            units.append({"tier": 2, "kind": "upstream_inspect", "id": "!error", "need": (0, 0, 0), "category": "maintenance", "error": f"{type(e).__name__}: {str(e)[:160]}"})
    return sorted([u for u in units if u["kind"] in kinds or u["kind"] in SCOPE_VISIBLE], key=lambda u: (u["tier"], u["id"]))


def run_scoped_cycle(store_root, ctx, kinds):
    """One RESTRICTED maintenance cycle: at most one existing unit of the requested kinds through learning_unit (-> OL.run_unit / UL.run_unit), then return. No composition cycle,
    promote, acquisition, capability repair, ranker, cleanup or learning-status write happens here, and no quota, timer or task authority is added: the supervisor still owns the
    numbering, cadence, yield and its own record. -> the cycle result (did_work False for an unchanged watch) or {yielded: True, ...} while foreground work waits."""
    scope, bad = maintenance_scope(list(kinds) if isinstance(kinds, (list, tuple)) else kinds)
    if bad or scope is None: raise ValueError(bad or "a scoped cycle needs a scope")
    base = {"scope": list(scope)}
    if ctx["queue_waiting"]():
        return {**base, "yielded": True, "at_step": "rank", "next_action": "none: interactive/recovery work has priority; the scoped cycle stays due"}
    unit = learning_unit(store_root, ctx, tiers=(1, 2), kinds=scope)
    if unit is None: return {**base, "yielded": True, "at_step": "learn"}
    return {**base, "decision": "scoped maintenance", "did_work": bool(unit.get("did_work")), "unit": unit or None}


def learning_unit(store_root, ctx, tiers=(1, 2), kinds=None):
    """Run the first eligible skill-learning unit of the given tiers. -> {kind, id, did_work, outcome, ...}; {} when none; None when the queue asked us to yield. `kinds` (the scoped cycle) enumerates ONLY those kinds."""
    ES, blocked = _skills(), None
    for u in [x for x in (_skill_units(store_root, ctx) if kinds is None else _scoped_units(store_root, kinds)) if x["tier"] in tiers]:
        if ctx["queue_waiting"]():
            return None
        base = {"tier": u["tier"], "kind": u["kind"], "id": u["id"], "did_work": False}
        if u.get("needs_executor") and not _executor_present():  # a blocked unit never starves the units behind it
            blocked = blocked or dict(base, status="AWAITING_CHECK", outcome="source executor unavailable: nothing verified", next_action="run verify_candidate when hive.source_workflow is available")
            continue
        if any(u["need"]):
            ok, why = RL.eligible(store_root, *u["need"], category=u["category"])
            if not ok:
                blocked = blocked or dict(base, status=gate_status(why), outcome=why, next_action="wait for a new resource lease or an explicit grant")
                continue
        if u["kind"].startswith("oplearn_"):
            if u["kind"] == "oplearn_unavailable":
                blocked = blocked or dict(base, status="NEEDS_INPUT", outcome=u["error"], next_action="operational_learning could not read its records")
                continue
            from . import operational_learning as OL
            r = dict(base, **OL.run_unit(store_root, u, ctx))
            if r["did_work"]:
                return r
            if r.get("yielded"):
                return None
            blocked = blocked or r
            continue
        if u["kind"].startswith("upstream_"):  # P11: a failing, unchanged or unimportable watch reports did_work False and never aborts or starves the units behind it
            try:
                if u["kind"] == "upstream_inspect":  # local: this unit exists BECAUSE importing/enumerating the module failed; it is never imported again here
                    r = dict(base, outcome=u.get("error", "upstream watch enumeration failed"), status="NEEDS_INPUT", next_action="repair hive.upstream_learning; other maintenance continues")
                else:
                    from . import upstream_learning as UL
                    r = dict(base, **UL.run_unit(store_root, u, ctx))
            except Exception as e:  # an import or dispatch failure is visible, did_work False, and never aborts later units
                r = dict(base, outcome=f"upstream watch dispatch failed: {type(e).__name__}: {str(e)[:160]}", status="NEEDS_INPUT", next_action="repair hive.upstream_learning; other maintenance continues")
            if r["did_work"]:
                return r
            if r.get("yielded"):
                return None
            blocked = blocked or r
            continue
        if u["kind"] == "cap_continuation":
            r = ES.open_capability_continuation(store_root, u["id"])
            return dict(base, did_work=True, outcome=r["status"], status="AWAITING_CHECK", detail={"improvement": r["imp_id"], "remaining_failures": r["remaining_failures"], "variants": len(r["delta"]["variants"]),
                        "ranked_by": r["delta"].get("ranked_by"), "resource_delta": r["resource_delta"]}, next_action=r["continuation"]["next_action"])
        if u["kind"] == "consolidate_episode":
            ep = u["episode"]
            r = ES.capture_episode(store_root, ep) if ep.get("outcome") == "VERIFIED" else ES.record_failure(store_root, ep)
            return dict(base, did_work=r.get("state") != "REFUSED", outcome=r.get("state"), detail={k: r.get(k) for k in ("skill_id", "improvement_id", "reasons") if r.get(k)})
        if u["kind"] == "run_improvement":
            r = ES.run_improvement(store_root, u["id"])
            return dict(base, did_work=r["status"] in ("CANDIDATE", "NO_DELTA"), outcome=r["status"], detail={"resource_delta": r.get("resource_delta"), "delta": r.get("delta"), "note": r.get("note")},
                        status="NEEDS_INPUT" if r["status"] == "NO_DELTA" else "AWAITING_CHECK" if r["status"] == "CANDIDATE" else "LOCAL_RESOURCE_LIMIT", next_action=(r.get("continuation") or {}).get("next_action"))
        if u["kind"] == "verify_candidate":
            r = ES.verify_candidate(store_root, u["id"])
            res = dict(base, did_work=r["status"] != "AWAITING_CHECK", outcome=r["status"], detail={"why": r.get("why")}, status="AWAITING_CHECK" if r["status"] == "AWAITING_CHECK" else None,
                       next_action="promote_candidate" if r["status"] == "VERIFIED" else "narrow again from remaining_failures" if r["status"] == "REJECTED" else "run the check when the executor is available")
            if res["did_work"]:
                return res
            blocked = blocked or res
            continue
    return blocked or {}


def train_unit(store_root, ctx):
    """Tier 3: train the skill ranker when its data is ready and stale/missing; COLLECTING_DATA surfaces the concrete data to gather. None when there is nothing to do."""
    from . import skill_specialist as SS
    st = SS.status(store_root)
    if st["state"] == "TRAINED" and not st["stale"]:
        return None
    rd = st["readiness"]
    if not rd["ready"]:
        if not (rd["n"] or st["excluded"] or _skills().list_skills(store_root)):
            return None  # no skills, no data: nothing to collect toward yet
        return {"tier": 3, "kind": "train_ranker", "did_work": False, "status": "NEEDS_INPUT", "outcome": "COLLECTING_DATA", "detail": {"gaps": rd["gaps"], "desired_work": SS.desired_work(store_root, rd)},
                "next_action": "; ".join(rd["gaps"][:2])}
    ok, why = RL.eligible(store_root, 0, 0, 60, category="local_training")
    if not ok:
        return {"tier": 3, "kind": "train_ranker", "did_work": False, "status": gate_status(why), "outcome": why, "next_action": "wait for a new resource lease or an explicit grant"}
    r = SS.train(store_root)
    return {"tier": 3, "kind": "train_ranker", "did_work": r["status"] == "TRAINED", "outcome": r["status"],
            "detail": {k: r.get(k) for k in ("checkpoint_ref", "dataset_version", "loss_before", "loss_after", "weight_delta_l2", "reload", "validation", "evidence_class", "reason")},
            "next_action": "shadow decisions now accumulate beside the deterministic prior"}


# ---------------------------------------------------------------- tier 4: cleanup of unreferenced duplicate/temp development material
ART_RE = re.compile(r"artifacts/[0-9a-f]{64}\.json")
QUARANTINE_KEEP_S, ORPHAN_MIN_AGE_S = 7 * 86400, 48 * 3600


def _referenced(s):
    """(artifact refs, free text) reachable from any kv value or job: the protected set. Artifacts are followed transitively (current, rollback and provenance chains are all reachable).
    Cleanup receipts are protected themselves but never count as a reference to what they list (otherwise a dry run would protect its own candidates)."""
    rows = s.db.execute("SELECT key,value FROM kv").fetchall()
    own = [v for k, v in rows if k.startswith("maintenance/cleanup/")]
    texts = [v for k, v in rows if not k.startswith("maintenance/cleanup/")] + [f"{r[0]} {r[1] or ''}" for r in s.db.execute("SELECT spec,result FROM jobs").fetchall()]
    blob, refs, todo = "\n".join(texts), set(), []
    for m in ART_RE.findall("\n".join(own)):
        refs.add(m)  # receipts stay; their bodies are not scanned
    for m in ART_RE.findall(blob):
        if m not in refs:
            refs.add(m)
            todo.append(m)
    while todo:
        ref = todo.pop()
        try:
            body = (s.root / ref).read_text(encoding="utf-8")
        except OSError:
            continue
        if '"kind":"cleanup_receipt"' in body:
            continue
        blob += "\n" + body
        for m in ART_RE.findall(body):
            if m not in refs:
                refs.add(m)
                todo.append(m)
    return refs, blob


SRC_TERMINAL = {"DELIVERED", "FAILED", "ROLLED_BACK", "STOPPED", "AWAITING_CHECK"}   # source-workflow states that are finished or held (not progressing)
SUP_ACTIVE = ("QUEUED", "RUNNING", "VERIFYING", "REVIEWING", "RETRY_READY")


def _active_work(s):
    """Why this store must not be cleaned right now: queued/in-flight supervisor or source-workflow work, live or unreconciled resource leases. [] = quiet."""
    why = []
    n = s.db.execute(f"SELECT count(*) FROM jobs WHERE state IN ({','.join('?' * len(SUP_ACTIVE))})", SUP_ACTIVE).fetchone()[0]
    if n:
        why.append(f"{n} queued/in-flight supervisor job(s)")
    live = [i for i in s.get("source/jobs", []) if (s.get("source/job/" + i) or {}).get("state") not in SRC_TERMINAL]
    if live:
        why.append(f"{len(live)} source-workflow job(s) not finished ({live[0]}...)")
    held = [r for pre in ("resources/", "resources/fx/") for r in s.get(pre + "index", []) if (s.get(pre + "lease/" + r) or {}).get("state") in ("RESERVED", "UNKNOWN")]
    try:  # the canonical accounting store (live leases are booked there whatever store is being cleaned)
        if RL.gate_state() == "active":
            st = RL.status(s)
            held += list(st["live_leases"]) + list(st["unknown_leases"])
    except Exception as e:
        why.append(f"resource accounting unreadable ({type(e).__name__}): not cleaning blind")
    if held:
        why.append(f"{len(held)} resource lease(s) live or unreconciled ({held[0]}...)")
    return why


def _inside(base, p):
    try:
        return Path(p).resolve().is_relative_to(base)
    except (OSError, ValueError):
        return False


def _scan(root, refs, blob, now):
    """Candidates [(kind, path)]: only regular, non-symlink files whose resolved location is inside the store's own artifacts/ or acquisition/images/ directory."""
    found = []
    art = root / "artifacts"
    if art.is_dir() and not art.is_symlink() and _inside(root, art):
        for f in sorted(art.iterdir()):
            if f.is_symlink() or not f.is_file() or not _inside(art.resolve(), f):
                continue
            age = now - f.stat().st_mtime
            if f.suffix == ".tmp" and age > TMP_AGE_S:
                found.append(("temp", f))
            elif ART_RE.fullmatch("artifacts/" + f.name) and "artifacts/" + f.name not in refs and age > ORPHAN_MIN_AGE_S:
                found.append(("orphan_artifact", f))
    img = root / "acquisition" / "images"
    if img.is_dir() and not img.is_symlink() and _inside(root, img):
        for f in sorted(img.glob("*.tar")):
            if not f.is_symlink() and f.is_file() and _inside(img.resolve(), f) and f.stem not in blob and now - f.stat().st_mtime > ORPHAN_MIN_AGE_S:
                found.append(("unreferenced_image_tar", f))
    return found


def _stamp_ts(name):
    try:
        return datetime.strptime(name, "%Y%m%dT%H%M%S").timestamp()
    except ValueError:
        return None


def cleanup_dev(store_root, apply=False, now=None):
    """Find (and with apply=True quarantine, reversibly) development material nothing references: orphan artifacts older than 48 h, stale *.tmp, acquisition image tars no record names.
    Referenced = reachable from any kv/job (so active, rollback, candidate and provenance artifacts are all kept). Conservative by construction:
      * apply REFUSES (moves nothing) while supervisor/source work is queued or in flight or any resource lease is live/unreconciled;
      * the reachability snapshot is retaken under the store's write lock immediately before moving, and re-checked after: anything that became referenced (or any work that started)
        since is restored from quarantine (`restored_after_race`);
      * every candidate and quarantine path must resolve inside the store; symlinks are never followed, moved or purged;
      * quarantine is purged only after 7 days by the directory's own timestamp name, and a still-referenced artifact is restored instead of deleted.
    A dry run writes nothing and claims nothing."""
    root, now = Path(store_root).resolve(), time.time() if now is None else now
    s = Store(root)
    try:
        refs, blob = _referenced(s)
        found = _scan(root, refs, blob, now)
        blocked = _active_work(s)
        stamp = datetime.fromtimestamp(now).strftime("%Y%m%dT%H%M%S")
        rule = "only unreferenced duplicate/temp development material; anything reachable from a kv record or job (active, rollback, candidate, provenance) is kept"
        if not apply or blocked:
            size = sum(f.stat().st_size for _, f in found)
            listing = [{"kind": k, "path": str(f.relative_to(root)).replace("\\", "/"), "bytes": f.stat().st_size} for k, f in found]
            return {"kind": "cleanup_receipt", "at": _now(), "dry_run": not apply, "status": "REFUSED_ACTIVE_WORK" if apply and blocked else "DRY_RUN", "blocked_by": blocked, "protected_artifacts": len(refs),
                    "candidates": len(found), "candidate_bytes": size, "quarantined": [], "would_quarantine": listing, "purged_from_quarantine": [], "restored_after_race": [], "quarantine_dir": None,
                    "receipt_ref": None, "rule": rule}
        moved, restored, size = [], [], 0
        qroot = root / "quarantine"
        with _txn(s):  # the write lock: no kv/job write can interleave with the fresh snapshot + moves
            refs, blob = _referenced(s)
            blocked = _active_work(s)
            found = [] if blocked or (qroot.exists() and (qroot.is_symlink() or not _inside(root, qroot))) else _scan(root, refs, blob, now)
            for kind, f in found:
                dest = qroot / stamp / f.relative_to(root)
                dest.parent.mkdir(parents=True, exist_ok=True)
                if not _inside(qroot.resolve(), dest.parent) or dest.is_symlink() or dest.parent.is_symlink():
                    continue
                n = f.stat().st_size
                os.replace(f, dest)
                moved.append({"kind": kind, "path": str(f.relative_to(root)).replace("\\", "/"), "bytes": n, "_dest": dest, "_src": f})
        refs2, blob2 = _referenced(s)  # anything that became referenced (or any work that began) after the snapshot puts its file back
        late = _active_work(s)
        keep = []
        for m in moved:
            ref_now = (m["kind"] == "orphan_artifact" and m["path"] in refs2) or (m["kind"] == "unreferenced_image_tar" and Path(m["path"]).stem in blob2)
            if (ref_now or late) and not m["_src"].exists():
                os.replace(m["_dest"], m["_src"]); restored.append({k: m[k] for k in ("kind", "path", "bytes")} | {"why": "referenced after the snapshot" if ref_now else "work started during cleanup"})
            else:
                keep.append(m)
        moved = [{k: v for k, v in m.items() if not k.startswith("_")} for m in keep]
        size = sum(m["bytes"] for m in moved)
        purged = []
        if qroot.is_dir() and not qroot.is_symlink() and _inside(root, qroot):
            for d in sorted(qroot.iterdir()):
                ts = _stamp_ts(d.name)
                if ts is None or d.is_symlink() or not d.is_dir() or not _inside(qroot.resolve(), d) or now - ts <= QUARANTINE_KEEP_S:
                    continue
                files = list(d.rglob("*"))
                if any(x.is_symlink() for x in files):
                    purged.append({"dir": d.name, "skipped": "contains a symlink: left for the operator"})
                    continue
                for x in files:  # a quarantined artifact that is referenced again is restored, not deleted
                    rel = x.relative_to(d).as_posix()
                    if x.is_file() and ART_RE.fullmatch(rel) and rel in refs2 and not (root / rel).exists():
                        os.replace(x, root / rel)
                purged.append({"dir": d.name, "bytes": sum(x.stat().st_size for x in d.rglob("*") if x.is_file() and not x.is_symlink())})
                shutil.rmtree(d)
        receipt = {"kind": "cleanup_receipt", "at": _now(), "dry_run": False, "status": "APPLIED" if not blocked else "REFUSED_ACTIVE_WORK", "blocked_by": blocked or late, "protected_artifacts": len(refs),
                   "candidates": len(found), "candidate_bytes": size, "quarantined": moved, "would_quarantine": [], "purged_from_quarantine": purged, "restored_after_race": restored,
                   "quarantine_dir": f"quarantine/{stamp}" if moved else None, "rule": rule}
        ref = s.put_artifact(receipt)
        s.set("maintenance/cleanup/last", {"ref": ref, "at": receipt["at"], "dry_run": False, "candidates": len(moved), "bytes": size, "restored": len(restored)})
        return dict(receipt, receipt_ref=ref)
    finally:
        s.close()


def cleanup_unit(store_root, ctx):
    """Tier 4: only when there is something to do and the store is quiet (a deterministic dry look first, no model)."""
    look = cleanup_dev(store_root, apply=False, now=ctx.get("now"))
    if not look["candidates"] or look["blocked_by"]:
        return None
    r = cleanup_dev(store_root, apply=True, now=ctx.get("now"))
    if r["status"] != "APPLIED":
        return None
    return {"tier": 4, "kind": "cleanup", "did_work": bool(r["quarantined"]), "outcome": f"quarantined {len(r['quarantined'])} items, {r['candidate_bytes']} bytes",
            "detail": {"receipt_ref": r["receipt_ref"], "protected_artifacts": r["protected_artifacts"], "quarantine_dir": r["quarantine_dir"], "restored_after_race": len(r["restored_after_race"])},
            "next_action": "quarantine is purged after 7 days; restore by moving files back"}


# ---------------------------------------------------------------- the surfaced state
def learning_status(store_root, ctx=None):
    """Deterministic (no model, no write except the amendment on first use): READY / ACTIVE / NEEDS_INPUT / NO_NEW_EVIDENCE / LOCAL_RESOURCE_LIMIT / PAID_RESERVE_PROTECTED /
    AWAITING_CHECK plus the concrete next action."""
    ctx = ctx or default_ctx(store_root)
    if ctx["queue_waiting"]():
        return {"status": "ACTIVE", "next_action": "interactive/recovery work is queued; maintenance yields", "units": []}
    try:
        st = RL.status(store_root)
        if st["live_leases"]:
            return {"status": "ACTIVE", "next_action": f"lease {st['live_leases'][0]} is live (one local workload at a time)", "units": []}
    except Exception as e:
        return {"status": "LOCAL_RESOURCE_LIMIT", "next_action": f"resource envelope unreadable: {type(e).__name__}: {str(e)[:100]}", "units": []}
    units = _skill_units(store_root, ctx)
    brief = [{"tier": u["tier"], "kind": u["kind"], "id": u["id"]} for u in units]
    for u in units:
        if u.get("needs_executor") and not _executor_present():
            return {"status": "AWAITING_CHECK", "next_action": "candidate verification needs hive.source_workflow", "units": brief}
        if any(u["need"]):
            ok, why = RL.eligible(store_root, *u["need"], category=u["category"])
            if not ok:
                return {"status": gate_status(why), "next_action": why, "units": brief}
        return {"status": "READY", "next_action": f"{u['kind']} {u['id']}", "units": brief}
    vf = _skills().improvements(store_root, {"VERIFIED"})
    if vf:
        return {"status": "NEEDS_INPUT", "next_action": f"promote_candidate {vf[0]['imp_id']} (verified, checks unchanged; promotion is an explicit decision, never automatic)", "units": brief}
    aw = _skills().improvements(store_root, {"AWAITING_CHECK"})
    if aw:
        return {"status": "AWAITING_CHECK", "next_action": f"{aw[0]['imp_id']}: " + str((aw[0].get("continuation") or {}).get("next_action"))[:240], "units": brief}
    from . import skill_specialist as SS
    sp = SS.status(store_root)
    if sp["state"] == "COLLECTING_DATA" or sp["stale"]:
        rd = sp["readiness"]
        if rd["ready"]:
            ok, why = RL.eligible(store_root, 0, 0, 60, category="local_training")
            return {"status": "READY" if ok else gate_status(why), "next_action": "train_ranker" if ok else why, "units": brief}
        if rd["n"] or sp["excluded"] or _skills().list_skills(store_root):
            return {"status": "NEEDS_INPUT", "next_action": "; ".join(rd["gaps"][:2]) or "more labelled skill executions", "units": brief}
    if cleanup_dev(store_root, apply=False, now=ctx.get("now"))["candidates"]:
        return {"status": "READY", "next_action": "cleanup (unreferenced development material)", "units": brief}
    return {"status": "NO_NEW_EVIDENCE", "next_action": "wait for a new episode, a failure, or a lease/grant change", "units": brief}


# ---------------------------------------------------------------- CLI
def default_ctx(store_root):
    from . import supervisor as SV
    def waiting():  # a live look at the queue every time it is asked, never a snapshot
        s = Store(store_root)
        try:
            return any(SV.get_job(s, j)["state"] == "QUEUED" for j in SV.job_ids(s))
        finally:
            s.close()
    s = Store(store_root)
    try:
        eps = s.get(SV.EPI, [])
    finally:
        s.close()
    return {"episodes": eps, "queue_waiting": waiting}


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
                "improvements_today": improvements_today(s, day) if day is not None else None, "improvements": rows(IMPR), "last_cycle": s.get(LAST)}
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
