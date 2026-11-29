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
from datetime import datetime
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

QUAL, DEVC, IMPR, LAST = "maintenance/qualification/", "maintenance/devcases/", "maintenance/improvement/", "maintenance/last"
PROMO_ON, ACQ = "maintenance/promote_enabled_at", "maintenance/acquisition/"
MODEL = "openai/gpt-oss-20b"  # the local proposer; a hosted backend is refused at the model layer (WO-01)
OBJECTIVE = {"kind": "failure_class", "value": "wrong_output"}
MAX_PER_BASE, MAX_PER_DAY, MIN_ATTEMPTS, TMP_AGE_S = 2, 4, 6, 3600
ACQ_ATTEMPTS = 9  # one acquisition campaign: 3 experiments x 3 calls (g3_qualify.EXP_BUDGET)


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


def allowance(s):
    """(ok, why, day). Campaign attempts only; the per-day improvement count (`day_full`) and the per-base-version limit are checked per target."""
    try:
        day, left = _today()
    except Refused as e:
        return False, f"campaign attempts unavailable: {str(e)[:120]}", None
    if left < MIN_ATTEMPTS:
        return False, f"fewer than {MIN_ATTEMPTS} campaign attempts remain today", day
    return True, None, day


def day_full(s, day):
    return improvements_today(s, day) + acquisitions_today(s, day) >= MAX_PER_DAY and f"{MAX_PER_DAY} model-using improvement experiments already ran this campaign day"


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
    if sum(1 for x in D.experiments(s) if (x["frozen"].get("improve") or {}).get("cap_id") == cap and x["frozen"]["improve"]["base_version"] == cur["version"]) >= MAX_PER_BASE:
        return None, f"{cap} version {cur['version']} already had {MAX_PER_BASE} improvement experiments"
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
    waiting = ctx["queue_waiting"]
    if waiting():
        return {"yielded": True, "at_step": "rank"}
    promoted = []
    if promote(store_root, waiting, promoted) is None:
        return {"yielded": True, "at_step": "promote", **({"promoted": promoted} if promoted else {})}
    acq = acquire(store_root, ctx, waiting)
    if acq is None:
        return {"yielded": True, "at_step": "acquire", **({"promoted": promoted} if promoted else {})}
    s = Store(store_root)
    try:
        ranking = rank(s, ctx.get("episodes") or [])
        ok, why, day = allowance(s)
        target = row = None
        if not ranking:
            why = "no failure episodes"
        elif ok:
            with D._txn(s):  # the day count and the decision are read together (the experiment record itself is the count)
                for row in ranking:
                    target, why = _target(s, row)
                    if target:
                        target["pending"] = _pending(s, target["cap"], target["version"], bool(target.get("upgrade")))
                        if not target["pending"] and (full := day_full(s, day)):  # a resume burns no new slot, so it is allowed past the limit
                            target, why = None, full
                    if target:
                        break
        out = {"ranking": ranking, "decision": "no justified change", "why": why, **({"promoted": promoted} if promoted else {}), **({"acquisition": acq} if acq else {})}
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
    out["cleanup"] = cleanup(store_root, ctx.get("now"))
    out["storage_bytes"] = out["cleanup"]["store_bytes"]
    s = Store(store_root)
    try:
        s.set(LAST, {"at": _now(), "decision": out["decision"], "why": out.get("why"), "target": out.get("target"), "ranked": len(ranking)})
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
    """None when a campaign fits today, else the {"skipped": why} summary."""
    try:
        day, left = _today()
    except Refused as e:
        return {"skipped": f"campaign attempts unavailable: {str(e)[:120]}"}
    if full := day_full(s, day):
        return {"skipped": full}
    if left < ACQ_ATTEMPTS:
        return {"skipped": f"fewer than {ACQ_ATTEMPTS} campaign attempts remain today (one acquisition campaign needs {ACQ_ATTEMPTS})"}
    return None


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
    (g3_qualify.acquire_gap: its own frozen per-experiment budget, <= 3 experiments, admission with the default key). Deterministic until that call; it needs room in the
    day (acquisitions + improvements < MAX_PER_DAY) and >= ACQ_ATTEMPTS campaign attempts. A refused or failed campaign is recorded once (the ACQ claim is written BEFORE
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
        with D._txn(s):  # day limit, attempt reserve and claim are one decision
            if s.get(ACQ + key):
                return {}
            if skip := _acq_room(s):
                return skip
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
