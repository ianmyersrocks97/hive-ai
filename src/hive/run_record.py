"""Project-run records (Tub Flight amendment 2026-12-10). Shared by the reconciliation report, HIVE Window and project_run's adaptive policy."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path


def failure_fingerprint(v):
    """Stable id of a verifier outcome: the failing test set plus each FAIL line with numbers masked. Same fingerprint = no new evidence."""
    if not v or not v.get("failed"):
        return None
    fails = sorted(re.sub(r"\d+(\.\d+)?", "#", ln.strip())[:160] for ln in (v.get("tail") or "").splitlines() if ln.startswith("FAIL "))
    return hashlib.sha256(json.dumps([sorted(v["failed"]), fails]).encode("utf-8")).hexdigest()[:12]


CONTEXT = 32768
UNAVAILABLE = "unavailable (endpoint does not report)"
DEFAULT_SEGMENT = {"name": "run", "from": 1, "to": None}


# ---------------------------------------------------------------- readers
def load_json(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return None


def read_jsonl(p, limit=None):
    """Rows of a .jsonl file; blank and corrupt lines are skipped."""
    out = []
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    out.append(json.loads(ln))
                except ValueError:
                    continue
                if limit and len(out) >= limit:
                    break
    except OSError:
        pass
    return out


def harness_root(run_dir):
    """Mirror of project_run.harness_root (kept here so readers never import the driver)."""
    run = Path(run_dir)
    return Path(os.environ.get("PROJECT_RUN_HARNESS", "D:/h")) / re.sub(r"[^A-Za-z0-9]", "", run.name.split("-")[-1])[:12]


def invocation_dir(run_dir, n, harness=None):
    base = Path(harness) if harness else harness_root(run_dir)
    inv = base / "inv"
    if not inv.is_dir():
        inv = base
    for c in sorted(inv.glob("i%d-*" % int(n))):
        if c.is_dir():
            return c
    return None


def ts_iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t)) if isinstance(t, (int, float)) else None


# ---------------------------------------------------------------- segments
def load_segments(run_dir):
    """segments.json = {"segments": [{name, from, to, ...}]}; absent = one segment covering the whole run."""
    d = load_json(Path(run_dir) / "segments.json")
    segs = d.get("segments") if isinstance(d, dict) else d
    if isinstance(segs, list) and segs and all(isinstance(x, dict) and "from" in x for x in segs):
        return sorted(segs, key=lambda x: x["from"])
    return [dict(DEFAULT_SEGMENT)]


def segment_for(segs, n):
    cur = segs[0]
    for sg in segs:
        if n >= sg["from"]:
            cur = sg
    return cur


# ---------------------------------------------------------------- invocation evidence
def permission_set(oc):
    """Candidate tool set from an opencode.json permission policy."""
    perm = (oc or {}).get("permission") or {}
    default = perm.get("*", "ask")
    tools = {t: perm.get(t, default) for t in ("read", "glob", "grep", "edit", "write", "bash", "webfetch", "task", "external_directory")}
    avail = sorted(t for t, v in tools.items() if t != "external_directory" and (v == "allow" or (isinstance(v, dict) and "allow" in v.values())))
    return {"default": default, "tools": tools, "available": avail}


def _target(tool, inp):
    inp = inp or {}
    if tool in ("read", "edit", "write"):
        return inp.get("filePath") or inp.get("path")
    if tool == "bash":
        return inp.get("command")
    if tool in ("grep", "glob"):
        return inp.get("pattern")
    return None


def _short(path):
    if not isinstance(path, str):
        return path
    m = re.search(r"[\\/]workspace[\\/](.+)$", path)
    return (m.group(1) if m else path).replace("\\", "/")[:200]


def tool_calls(inv):
    """Executed tool calls of one invocation, in order, from events.jsonl."""
    out = []
    for e in read_jsonl(Path(inv) / "events.jsonl"):
        if e.get("type") != "tool_use":
            continue
        part = e.get("part") or {}
        st = part.get("state") or {}
        err = st.get("error") if isinstance(st.get("error"), str) else None
        denied = bool(err and re.search(r"rejected permission|denied|external_directory|not allowed", err, re.I))
        out.append({"n": len(out) + 1, "tool": part.get("tool"), "target": _short(_target(part.get("tool"), st.get("input"))),
                    "status": "denied" if denied else st.get("status"), "denied": denied, "error": (err or "")[:200] or None})
    return out


def model_calls(inv):
    """One row per finished model call (proxy-ledger rows that are not DISPATCHED)."""
    out = []
    for r in read_jsonl(Path(inv) / "proxy-ledger.jsonl"):
        if r.get("state") == "DISPATCHED":
            continue
        u = r.get("usage") or {}
        pin = u.get("prompt_tokens")
        det = u.get("completion_tokens_details") or {}
        out.append({"call": r.get("ordinal"), "model": r.get("response_model") or r.get("model_id"), "in": pin,
                    "out": u.get("completion_tokens"), "reasoning": det.get("reasoning_tokens"),
                    "pct_context": round(100.0 * pin / CONTEXT, 1) if isinstance(pin, int) else None,
                    "active_s": r.get("active_s"), "finish": r.get("finish_reason"), "error": r.get("error"),
                    "cache": UNAVAILABLE, "load_time": UNAVAILABLE})
    return out


def load_invocation(inv):
    """Everything the record needs from one harness invocation dir (None if absent)."""
    if not inv:
        return None
    inv = Path(inv)
    res = load_json(inv / "result.json") or {}
    oc = load_json(inv / "opencode.json")
    calls = tool_calls(inv)
    mcalls = model_calls(inv)
    usage = res.get("usage") or {}
    counts = {}
    for c in calls:
        counts[c["tool"]] = counts.get(c["tool"], 0) + 1
    ins = [c["in"] for c in mcalls if isinstance(c["in"], int)]
    reasoning = (usage.get("harness_native") or {}).get("reasoning")
    if reasoning is None:
        rs = [c["reasoning"] for c in mcalls if isinstance(c["reasoning"], int)]
        reasoning = sum(rs) if rs else None
    return {"dir": str(inv), "status": res.get("status"), "route": res.get("route"), "actual": res.get("actual") or {},
            "diagnostics": res.get("diagnostics") or [], "started_at": res.get("started_at"), "ended_at": res.get("ended_at"),
            "permission": permission_set(oc) if oc else None, "tool_calls": calls, "tool_counts": counts,
            "model_calls": mcalls, "usage": usage, "reasoning": reasoning, "peak_in": max(ins) if ins else None,
            "patch": res.get("patch")}


def patch_stats(patch):
    if not patch:
        return None
    files, a, d = [], 0, 0
    for ln in patch.splitlines():
        if ln.startswith("+++ b/"):
            files.append(ln[6:])
        elif ln.startswith("+") and not ln.startswith("+++"):
            a += 1
        elif ln.startswith("-") and not ln.startswith("---"):
            d += 1
    return {"files": files, "added": a, "removed": d}


# ---------------------------------------------------------------- git
def git(cwd, *args, timeout=20):
    try:
        r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, timeout=timeout)
        return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def iteration_commits(ws):
    """{iteration: {sha, subject, ts}} from workspace commits named 'iter n: p/t'."""
    out = {}
    txt = git(ws, "log", "--format=%H%x09%ct%x09%s") if (Path(ws) / ".git").exists() else None
    for ln in (txt or "").splitlines():
        sha, ts, sub = (ln.split("\t", 2) + ["", ""])[:3]
        m = re.match(r"iter (\d+):", sub)
        if m and int(m[1]) not in out:
            out[int(m[1])] = {"sha": sha, "ts": int(ts) if ts.isdigit() else None, "subject": sub}
    return out


def commit_stat(ws, sha):
    txt = git(ws, "show", "--numstat", "--format=", sha, "--", "build")
    if txt is None:
        return None
    files = []
    for ln in txt.splitlines():
        p = ln.split("\t")
        if len(p) == 3:
            files.append({"file": p[2], "added": int(p[0]) if p[0].isdigit() else None, "removed": int(p[1]) if p[1].isdigit() else None})
    sizes = {}
    for f in ("index.html", "game.js", "style.css", "audio.js"):
        sz = git(ws, "cat-file", "-s", "%s:build/%s" % (sha, f))
        sizes["build/" + f] = int(sz.strip()) if sz and sz.strip().isdigit() else None
    return {"files": files, "added": sum(f["added"] or 0 for f in files), "removed": sum(f["removed"] or 0 for f in files), "sizes": sizes}


def commit_diff(ws, sha, limit=60000):
    if not re.fullmatch(r"[0-9a-f]{7,40}", sha or ""):
        return None
    txt = git(ws, "show", "--format=%s", sha, "--", "build")
    if txt is None:
        return None
    return txt[:limit] + ("\n... [truncated]" if len(txt) > limit else "")


# ---------------------------------------------------------------- run log / verdicts
LOG_ITER = re.compile(r"^(\S+) iter (\d+): builder (\S+), verifier exit (-?\d+), (\d+)/(\d+) pass, stall (\d+)")


def parse_log(run_dir):
    """Rows {ts, kind: iter|final|resume, ...} from run.log; unknown lines are ignored."""
    rows = []
    try:
        lines = (Path(run_dir) / "run.log").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return rows
    for ln in lines:
        m = LOG_ITER.match(ln)
        if m:
            rows.append({"ts": m[1], "kind": "iter", "n": int(m[2]), "builder": m[3], "exit": int(m[4]), "passed": int(m[5]), "total": int(m[6]), "stall": int(m[7])})
            continue
        m = re.match(r"^(\S+) final state (\S+): (.*)$", ln)
        if m:
            rows.append({"ts": m[1], "kind": "final", "state": m[2], "text": m[3]})
            continue
        m = re.match(r"^(\S+) resuming \S+ at iteration (\d+)", ln)
        if m:
            rows.append({"ts": m[1], "kind": "resume", "n": int(m[2])})
    return rows


def carried_verdicts(history):
    """Per row: best-so-far before it, and the verdict the NEXT iteration starts from (its own, or the best when it restored best)."""
    out, best = [], None
    for h in history:
        before = best
        mine = {"passed": list(h.get("passed") or []), "failed": list(h.get("failed") or [])}
        if best is None or len(mine["passed"]) > len(best["passed"]):
            best = mine
        out.append({"best_before": before, "carried": best if h.get("restored_best") else mine})
    return out


def focus_for(prev_carried):
    if not prev_carried:
        return {"subtask": "shell + game.js (index.html skeleton and first game logic)", "focus_test": None, "basis": "iteration 1"}
    f = sorted(prev_carried.get("failed") or [])
    return {"subtask": ("make %s pass" % f[0]) if f else "all tests passing", "focus_test": f[0] if f else None,
            "basis": "first failing test of the previous carried verdict"}


# ---------------------------------------------------------------- reconciliation record
def scope_table(ws):
    docs = {}
    for p in sorted((Path(ws) / "tests").glob("t*.py")):
        m = re.match(r'\s*"""(.*?)"""', p.read_text(encoding="utf-8", errors="replace"), re.S)
        docs[p.stem] = " ".join((m[1] if m else "").split())

    def cov(*ids):
        return [i for i in docs if any(i.startswith(x) for x in ids)]
    audio = Path(ws) / "build" / "audio.js"
    return [
        {"area": "mechanics", "covered_by": cov("t04", "t05", "t06", "t10"), "verified": True, "note": "physics, scoring, win, crash"},
        {"area": "visuals", "covered_by": cov("t01"), "verified": False, "note": "t01 only checks a 320x420 canvas and a non-blank frame; screenshots are in the packet but no test compares against them"},
        {"area": "audio", "covered_by": [], "verified": False, "note": "no frozen test; build/audio.js is %s bytes" % (audio.stat().st_size if audio.is_file() else "missing")},
        {"area": "interaction", "covered_by": cov("t02", "t03", "t07", "t08", "t09"), "verified": True, "note": "start, key/tap input, restart, pause, mobile touch"},
        {"area": "packaging", "covered_by": [], "verified": False, "note": "out of arm B scope (no packaging step or test)"},
        {"area": "browser playtest", "covered_by": [], "verified": False, "note": "no human playtest; frozen tests drive a headless browser with a virtual clock"},
    ], docs


def source_revision(repo="C:/hive-work/cmp"):
    head = (git(repo, "rev-parse", "HEAD") or "").strip() or None
    st = git(repo, "diff", "--stat", "--", "scripts/project_run.py")
    return {"repo": str(repo), "head": head, "project_run_diff_stat": (st or "").strip() or None,
            "note": "uncommitted working-tree changes are not part of HEAD"}


def build_record(run_dir, harness=None, repo="C:/hive-work/cmp"):
    run = Path(run_dir)
    st = load_json(run / "state.json") or {}
    hist = st.get("history") or []
    segs = load_segments(run)
    ws = run / "workspace"
    commits = iteration_commits(ws)
    log = parse_log(run)
    logrows = {r["n"]: r for r in log if r["kind"] == "iter"}
    car = carried_verdicts(hist)
    bv = st.get("best_verifier") or {}
    total = len(bv.get("passed", [])) + len(bv.get("failed", [])) or None
    rounds = []
    for i, h in enumerate(hist):
        n = h.get("n", i + 1)
        inv = load_invocation(invocation_dir(run, n, harness))
        bb = car[i]["best_before"]
        npass = len(h.get("passed") or [])
        tail = h.get("tail") or ""
        fp_row = h.get("fingerprint")
        fp = fp_row or failure_fingerprint({"failed": h.get("failed") or [], "tail": tail})
        cm = commits.get(n)
        applied = (h.get("status") == "OK") if h.get("status") else None
        calls = inv["tool_calls"] if inv else []
        sg = segment_for(segs, n)
        peak = inv["peak_in"] if inv else None
        stats, ps = (commit_stat(ws, cm["sha"]) if cm else None), (patch_stats(inv["patch"]) if inv else None)
        act = (inv or {}).get("actual") or {}
        rounds.append({
            "iteration": n, "segment": sg["name"], "role": "builder", "model": act.get("requested_model"), "response_models": act.get("response_models"),
            "subtask": focus_for(car[i - 1]["carried"] if i else None),
            "candidate_tools": (inv or {}).get("permission"), "route_candidates": ["opencode-local"], "registry_consulted": False,
            "denied_calls": [{"tool": c["tool"], "target": c["target"], "reason": c["error"]} for c in calls if c["denied"]] if inv else None,
            "errored_calls": [{"tool": c["tool"], "target": c["target"], "reason": c["error"]} for c in calls if c["status"] == "error"] if inv else None,
            "recipe": {"route": inv["route"], "model": act.get("requested_model")} if inv else None,
            "tool_counts": inv["tool_counts"] if inv else None,
            "tool_calls": [{"tool": c["tool"], "target": c["target"], "status": c["status"]} for c in calls] if inv else None,
            "code_change": {"applied": applied, "discarded": (not applied) if applied is not None else None,
                            "edit_calls": len([c for c in calls if c["tool"] in ("edit", "write")]) if inv else None,
                            "iteration_commit": cm and cm["sha"][:7], "commit_stat": stats, "patch_stat": ps,
                            "note": None if (cm or ps) else "no iteration commit and no applied patch (NO_CHANGE, FAILED or restored best)"},
            "verification": {"passed": npass, "failed": len(h.get("failed") or []), "total": total, "exit_code": h.get("exit_code"),
                             "failed_tests": h.get("failed"), "passed_tests": h.get("passed")},
            "score_delta_vs_best": npass - (len(bb["passed"]) if bb else 0),
            "failure_fingerprint": fp, "fingerprint_basis": "row" if fp_row else ("verifier tail" if tail else "failed-set only"),
            "tokens": {"in": h.get("tokens_in"), "out": h.get("tokens_out"), "reasoning": inv["reasoning"] if inv else None, "cache": UNAVAILABLE,
                       "calls": ((inv or {}).get("usage") or {}).get("calls"), "peak_single_call_in": peak,
                       "peak_pct_of_32768": round(100.0 * peak / CONTEXT, 1) if peak else None},
            "context_full": "context window full" in (h.get("note") or ""), "note": h.get("note") or None,
            "status": h.get("status"), "builder_exit": (inv or {}).get("status"), "elapsed_s": h.get("elapsed_s"),
            "log_ts": (logrows.get(n) or {}).get("ts"),
            "next_decision": {"restored_best": h.get("restored_best"), "stall": (logrows.get(n) or {}).get("stall"), "stall_cap": sg.get("stall_cap"), "parked": None},
        })
    for r in log:  # a park line follows the iteration that tripped the cap
        if r["kind"] == "final" and r["state"] == "parked":
            tgt = [x for x in rounds if x["log_ts"] and x["log_ts"] <= r["ts"]]
            if tgt:
                tgt[-1]["next_decision"]["parked"] = r["ts"]
    scope, _ = scope_table(ws) if ws.is_dir() else ([], {})
    try:
        from hive import test_freeze
        tampered = test_freeze.changed(ws / "tests", st.get("manifest") or {})
        frozen = {"intact": not tampered, "changes": tampered, "files_frozen": len(st.get("manifest") or {})}
    except Exception as e:
        frozen = {"intact": None, "reason": "could not check: %s" % e}
    seg_out = []
    for sg in segs:
        rs = [r for r in rounds if r["segment"] == sg["name"]]
        seg_out.append({**sg, "rounds": len(rs), "best_passed": max([r["verification"]["passed"] for r in rs], default=None), "total": total,
                        "tokens_in": sum(r["tokens"]["in"] or 0 for r in rs), "tokens_out": sum(r["tokens"]["out"] or 0 for r in rs),
                        "elapsed_s": round(sum(r["elapsed_s"] or 0 for r in rs), 1),
                        "context_full_rounds": sum(1 for r in rs if r["context_full"]),
                        "denied_calls": sum(len(r["denied_calls"] or []) for r in rs),
                        "peak_single_call_in": max([r["tokens"]["peak_single_call_in"] or 0 for r in rs], default=0) or None,
                        "rounds_raising_best": sum(1 for r in rs if r["score_delta_vs_best"] > 0)})
    files = sorted(str(p.relative_to(ws)).replace("\\", "/") for p in ws.rglob("*")
                   if p.is_file() and not ({".git", "screenshots"} & set(p.relative_to(ws).parts))) if ws.is_dir() else []
    return {"schema": "hive-run-reconciliation-v1", "generated_at": ts_iso(time.time()), "run_dir": str(run),
            "job_id": st.get("task_id"), "project": st.get("project"), "arm": "B" if st.get("run_type") == "recreation" else None,
            "arm_note": "run_type=%s" % st.get("run_type"), "state": st.get("state"),
            "driver_pid": st.get("driver_pid"), "invocations_started": st.get("invocations"), "history_rows": len(hist),
            "in_flight": st.get("in_flight"), "best_passed": st.get("best_passed"), "stall": st.get("stall"),
            "allowed_inputs": st.get("allowed"), "workspace_files": files, "frozen_manifest": frozen,
            "source_revision": source_revision(repo),
            "declared_caps": [{k: s_.get(k) for k in ("name", "stall_cap", "invocation_cap", "wall_cap", "deadline_s")} for s_ in segs],
            "harness_root": str(Path(harness) if harness else harness_root(run)),
            "segments": seg_out, "scope": scope, "rounds": rounds,
            "unknowns": {"cache": UNAVAILABLE, "model_load_time": UNAVAILABLE,
                         "verifier_tail": None if any(h.get("tail") for h in hist) else "per-iteration verifier tails were not retained in history; fingerprints use the failed set only",
                         "registry": "not consulted: project_run hard-wires route opencode-local"}}


def render_markdown(rec):
    fm = rec["frozen_manifest"]
    L = ["# Reconciliation: %s" % rec["job_id"], "",
         "Generated %s. Arm %s (%s). State: %s. History rows %s, invocations started %s." % (rec["generated_at"], rec["arm"], rec["arm_note"], rec["state"], rec["history_rows"], rec["invocations_started"]), "",
         "- Source revision `%s`; project_run.py vs HEAD: %s" % ((rec["source_revision"]["head"] or "?")[:9], (rec["source_revision"]["project_run_diff_stat"] or "no diff").replace("\n", " ")),
         "- Frozen manifest: %s" % ("intact" if fm.get("intact") else "CHANGED or unknown: %s" % (fm.get("changes") or fm.get("reason"))),
         "- Allowed inputs: %s" % ", ".join(rec["allowed_inputs"] or []), "", "## Segments (reported separately)", ""]
    for s_ in rec["segments"]:
        L += ["### %s%s" % (s_["name"], (": " + s_["label"]) if s_.get("label") else ""),
              "- iterations %s-%s (%d rounds): best %s/%s, tokens in/out %s/%s, builder time %.0f s" % (s_["from"], s_.get("to") or "current", s_["rounds"], s_["best_passed"], s_["total"], s_["tokens_in"], s_["tokens_out"], s_["elapsed_s"]),
              "- context-full rounds %d, denied calls %d, peak single-call input %s of 32768, rounds that raised best %d" % (s_["context_full_rounds"], s_["denied_calls"], s_["peak_single_call_in"], s_["rounds_raising_best"])]
        for k in ("prompt", "stall_cap", "invocation_cap", "wall_cap", "deadline_s", "parked", "resumed", "outcome"):
            if s_.get(k) is not None:
                L.append("- %s: %s" % (k, s_[k]))
        L.append("")
    L += ["## Scope: what the score covers", "", "| area | covered by | verified | note |", "|---|---|---|---|"]
    for r in rec["scope"]:
        L.append("| %s | %s | %s | %s |" % (r["area"], ", ".join(r["covered_by"]) or "none", "yes" if r["verified"] else "NOT VERIFIED", r["note"]))
    L += ["", "## Rounds", "", "| # | seg | focus | tools | denied/err | code | verdict | delta | fingerprint | in/out/reason | peak in | ctx full | s | next |", "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rec["rounds"]:
        v, t, cc, nx = r["verification"], r["tokens"], r["code_change"], r["next_decision"]
        if cc["commit_stat"]:
            code = "+%s/-%s" % (cc["commit_stat"]["added"], cc["commit_stat"]["removed"])
        elif cc["patch_stat"]:
            code = "+%s/-%s" % (cc["patch_stat"]["added"], cc["patch_stat"]["removed"])
        else:
            code = "none"
        if cc["discarded"] and cc["edit_calls"]:
            code += " discarded"
        L.append("| %s | %s | %s | %s | %d/%d | %s | %s/%s exit %s | %+d | %s (%s) | %s/%s/%s | %s (%s%%) | %s | %s | %s |" % (
            r["iteration"], r["segment"], (r["subtask"]["focus_test"] or "shell")[:24],
            " ".join("%s%d" % (k[0], c) for k, c in (r["tool_counts"] or {}).items()) or "-",
            len(r["denied_calls"] or []), len(r["errored_calls"] or []), code, v["passed"], v["total"], v["exit_code"], r["score_delta_vs_best"],
            r["failure_fingerprint"] or "-", r["fingerprint_basis"], t["in"], t["out"], t["reasoning"], t["peak_single_call_in"], t["peak_pct_of_32768"],
            "yes" if r["context_full"] else "no", r["elapsed_s"],
            ("restored best; " if nx["restored_best"] else "") + "stall %s%s" % (nx["stall"], "/%s" % nx["stall_cap"] if nx["stall_cap"] else "") + ("; PARKED" if nx["parked"] else "")))
    L += ["", "Cache: %s. Model load time: %s. Registry: %s." % (UNAVAILABLE, UNAVAILABLE, rec["unknowns"]["registry"])]
    if rec["unknowns"].get("verifier_tail"):
        L.append("Fingerprints: " + rec["unknowns"]["verifier_tail"] + ".")
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------- layers (HIVE Window)
def communication(run_dir):
    """State changes only, oldest first: new test passed, regression restored, park/resume/finish."""
    st = load_json(Path(run_dir) / "state.json") or {}
    logrows = {r["n"]: r for r in parse_log(run_dir) if r["kind"] == "iter"}
    ev, best = [], set()
    for h in st.get("history") or []:
        n = h.get("n")
        ts = (logrows.get(n) or {}).get("ts")
        passed = set(h.get("passed") or [])
        for t in sorted(passed - best):
            ev.append({"ts": ts, "iteration": n, "kind": "test_passed", "text": "%s passed for the first time (%d/%d)" % (t, len(passed), len(passed) + len(h.get("failed") or []))})
        if h.get("restored_best"):
            ev.append({"ts": ts, "iteration": n, "kind": "regression_restored", "text": "iteration %s regressed to %d passing; best build restored" % (n, len(passed))})
        if len(passed) > len(best):
            best = passed
    for r in parse_log(run_dir):
        if r["kind"] == "final":
            ev.append({"ts": r["ts"], "iteration": None, "kind": "park" if r["state"] == "parked" else "finish", "text": "run %s: %s" % (r["state"], r["text"])})
        elif r["kind"] == "resume":
            ev.append({"ts": r["ts"], "iteration": r["n"], "kind": "resume", "text": "resumed at iteration %d" % r["n"]})
    ev.sort(key=lambda e: (e["ts"] or "", e["iteration"] or 0))
    return ev


def work(run_dir, harness=None):
    run = Path(run_dir)
    st = load_json(run / "state.json") or {}
    hist = st.get("history") or []
    segs = load_segments(run)
    n_now = st.get("in_flight") or ((hist[-1].get("n") if hist else 0) + 1)
    car = carried_verdicts(hist)
    bv = st.get("best_verifier") or {}
    total = len(bv.get("passed", [])) + len(bv.get("failed", [])) or None
    sg = segment_for(segs, n_now)
    inv = invocation_dir(run, n_now, harness)
    started = None
    if inv:
        started = (load_json(inv / "result.json") or {}).get("started_at")
        if not started:
            rows = read_jsonl(inv / "proxy-ledger.jsonl", limit=1)
            started = rows[0].get("t0") if rows else None
        if not started:
            try:
                started = inv.stat().st_ctime  # directory creation time = invocation start
            except OSError:
                pass
    recorded = any(h.get("n") == n_now for h in hist)
    live = st.get("state") == "running" and not recorded
    cp = run / "checkpoints"
    cps = sorted(p.name for p in cp.iterdir()) if cp.is_dir() else None
    return {"objective": "%s %s until the frozen tests pass" % (st.get("project"), st.get("run_type")), "state": st.get("state"),
            "iteration": n_now, "iteration_recorded": recorded,
            "in_flight_elapsed_s": round(time.time() - started) if (live and started) else None,
            "invocation_started_at": ts_iso(started), "focus": focus_for(car[-1]["carried"] if car else None),
            "best_passed": len(st.get("best_passed") or []), "total": total, "stall": st.get("stall"), "stall_cap": sg.get("stall_cap"),
            "segment": sg["name"], "segment_label": sg.get("label"), "invocations": st.get("invocations"), "invocation_cap": sg.get("invocation_cap"),
            "checkpoints": ({"count": len(cps), "latest": cps[-12:]} if cps is not None else "none (no checkpoints/ directory)"),
            "remaining_failing": sorted(bv.get("failed") or [])}


def iter_numbers(run_dir):
    st = load_json(Path(run_dir) / "state.json") or {}
    ns = [h.get("n") for h in st.get("history") or []]
    if st.get("in_flight") and st["in_flight"] not in ns:
        ns.append(st["in_flight"])
    return ns


def tools_layer(run_dir, n, harness=None):
    inv = load_invocation(invocation_dir(run_dir, n, harness))
    if not inv:
        return None
    perm = inv["permission"] or {}
    cand = perm.get("available") or []
    return {"iteration": n, "invocation_status": inv["status"], "candidate_tools": cand, "policy": perm.get("tools"),
            "executed_counts": inv["tool_counts"], "executed_outside_candidates": sorted(set(inv["tool_counts"]) - set(cand)),
            "candidates_unused": sorted(set(cand) - set(inv["tool_counts"])), "route_candidates": ["opencode-local"],
            "registry": "not consulted", "calls": inv["tool_calls"]}


def tokens_layer(run_dir, n, harness=None):
    inv = load_invocation(invocation_dir(run_dir, n, harness))
    if not inv:
        return None
    u = inv["usage"] or {}
    return {"iteration": n, "context": CONTEXT, "cache": UNAVAILABLE, "model_load_time": UNAVAILABLE,
            "totals": {"in": u.get("in"), "out": u.get("out"), "reasoning": inv["reasoning"], "calls": u.get("calls")}, "calls": inv["model_calls"]}


def code_layer(run_dir, n=None, harness=None):
    run = Path(run_dir)
    st = load_json(run / "state.json") or {}
    commits = iteration_commits(run / "workspace")
    rows = []
    for h in st.get("history") or []:
        k = h.get("n")
        inv = load_invocation(invocation_dir(run, k, harness))
        cm = commits.get(k)
        edits = len([c for c in (inv["tool_calls"] if inv else []) if c["tool"] in ("edit", "write") and c["status"] == "completed"])
        ok = h.get("status") == "OK"
        rows.append({"iteration": k, "status": h.get("status"), "commit": cm and cm["sha"][:7], "subject": cm and cm["subject"],
                     "applied": ok, "edit_calls_completed": edits,
                     "state": "applied" if ok else ("DISCARDED (invocation %s)" % h.get("status") if edits else "no edits"),
                     "restored_best": h.get("restored_best")})
    out = {"iterations": rows}
    if n is not None:
        cm = commits.get(n)
        row = next((r for r in rows if r["iteration"] == n), None)
        if cm:
            out["diff"], out["diff_source"] = commit_diff(run / "workspace", cm["sha"]), "workspace commit " + cm["sha"][:7]
        else:
            inv = load_invocation(invocation_dir(run, n, harness))
            p = inv and inv["patch"]
            out["diff"], out["diff_source"] = (p[:60000] if p else None), ("invocation patch (result.json)" if p else None)
            if not p:
                out["diff_note"] = "no commit and no applied patch for this iteration"
        if row and row["state"].startswith("DISCARDED"):
            out["discarded"] = True
    return out


if __name__ == "__main__":
    a = {"failed": ["t06", "t09"], "tail": "FAIL t06: never completed; tried [(0.7, 6, 'crashed')]\nFAIL t09: tap did not start"}
    b = {"failed": ["t09", "t06"], "tail": "FAIL t06: never completed; tried [(0.68, 3, 'crashed')]\nFAIL t09: tap did not start"}
    c = {"failed": ["t06"], "tail": "FAIL t06: never completed"}
    assert failure_fingerprint(a) == failure_fingerprint(b) != failure_fingerprint(c)
    assert failure_fingerprint({"failed": [], "tail": ""}) is None
    print("ok")
