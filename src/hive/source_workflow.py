"""Generalized source-editing workflow (B1/B2/B4): a typed contract -> isolated snapshot -> complete hashed packet -> local model proposes edits ->
validated edits in the isolated directory -> the project's EXISTING checks/build -> grounded behaviour evidence -> patch/source/preview/rollback/episode.

Everything durable lives in the existing Store: job record `source/job/<id>`, index `source/jobs`, content-addressed artifacts. Each step has an operation key and a
receipt persisted BEFORE completion is exposed; a fresh process resumes completed steps without redoing them. Model calls go through m2_model.source_call (gateway +
resource lease). Nothing here writes to the source repository: the delivery is a patch plus final files in <jobdir>/deliver; only an overseer commits/applies it.

Public (cross-lane contract): get_job(store_root, job_id), list_jobs(store_root), run_job(store_root, job_id), submit(store_root, contract)."""
from __future__ import annotations

import difflib, fnmatch, hashlib, json, os, re, shutil, subprocess, tarfile, time, uuid
from pathlib import Path

from . import operator_runtime as O
from . import resource_leases as RL
from .storage import Store, _lease_alive, _start_token

NL = chr(10)
SCHEMA = "hive-source-contract-v1"
JOB, IDX, EPI = "source/job/", "source/jobs", "source/episode/"
LEASE_S, MAX_IN, MAX_OUT = 1800, 4096, 2048
TERMINAL = {"DELIVERED", "FAILED", "ROLLED_BACK", "STOPPED"}
HELD = {"AWAITING_CHECK"}   # delivered package, contract-required visual result outstanding: never re-run, never verified, never captured
CORR, SKILLRUN = "source/correction/", "source/skillrun/"
DEFAULT_IGNORE = [".git", ".gradle", "build", "app/build", "node_modules", "local.properties", "__pycache__"]
SYSTEM = ("Reasoning: low\nYou edit source code. Reply with ONE JSON object and nothing else: "
          '{"edits":[{"file":"<allowed path>","find":"<exact existing text, copied WITHOUT the line-number prefix>","replace":"<new text>"}]}. '
          "Every find must occur exactly once in that file. Copy its source text exactly and preserve leading indentation in find and replace. "
          "Keep replacements syntactically valid. Edit only the allowed files. Make the smallest change that meets the objective.")


class PreparationRepairable(Exception):
    """The packet/inputs cannot be prepared yet; `.items` says exactly what to repair. This is NOT a model failure."""
    def __init__(self, reason, items=None, next_action=None): super().__init__(reason); self.items, self.next_action = items or [], next_action


class Blocked(Exception):
    def __init__(self, reason, next_action, kind="BLOCKED"): super().__init__(reason); self.next_action, self.kind = next_action, kind


class NeedsReconciliation(Exception):
    def __init__(self, reason, next_action): super().__init__(reason); self.next_action = next_action


class Paused(Exception): pass


class Busy(RuntimeError): """Another live process owns this job."""


def _sha(b): return hashlib.sha256(b if isinstance(b, bytes) else str(b).encode("utf-8")).hexdigest()
def _canon(x): return json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
def _now(): return O._now()
def _open(root): return root if hasattr(root, "db") else Store(root)
def _root(x): return x.root if hasattr(x, "db") else x   # NOT getattr(x, "root"): a pathlib.Path has a .root too


def _with(root, fn):
    s = _open(root)
    try: return fn(s)
    finally:
        if s is not root: s.close()


# ---------------------------------------------------------------- records
def get_job(store_root, job_id):
    def go(s):
        j = s.get(JOB + job_id)
        if j is None: raise KeyError(f"no such source job {job_id!r}")
        return j
    return _with(store_root, go)


def list_jobs(store_root):
    return _with(store_root, lambda s: [{k: j.get(k) for k in ("job_id", "state", "outcome", "objective", "blocker", "next_action", "episode_id")} for j in (s.get(JOB + i) for i in s.get(IDX, [])) if j])


def _mut(s, jid, fn):
    with O._txn(s):
        j = s.get(JOB + jid); fn(j); s.set(JOB + jid, j)
    return j


def _hist(j, state, detail=None): j["state"] = state; j["history"].append({"state": state, "at": _now(), "detail": detail})


# ---------------------------------------------------------------- contract
def contract_problems(c):
    bad = []
    if not isinstance(c, dict) or c.get("schema") != SCHEMA: return [f"schema must be {SCHEMA}"]
    for k in ("objective", "source_group"):
        if not isinstance(c.get(k), str) or not c[k].strip(): bad.append(f"{k} missing")
    if "collect_stats" in c and type(c["collect_stats"]) is not bool:
        bad.append("collect_stats must be boolean")
    if c.get("backend") is not None:
        from . import discovery, m2_model
        try:
            if not isinstance(c["backend"], str) or m2_model.is_hosted(c["backend"]):
                raise ValueError("must name a registered local model")
            m2_model.apply_backend(discovery.pol(), c["backend"])
        except (ValueError, m2_model.Refused, m2_model.Invalidated) as exc:
            bad.append(f"backend: {exc}")
    r = c.get("repository") or {}
    if not r.get("path") or not r.get("revision"): bad.append("repository.path and repository.revision are required")
    af = c.get("allowed_files")
    if not isinstance(af, list) or not af or not all(isinstance(x, str) for x in af): bad.append("allowed_files must be a non-empty list of relative paths")
    else:
        for x in af:
            if _unsafe(x): bad.append(f"allowed file {x!r} is not a safe relative path")
    if not c.get("regions"): bad.append("regions must name the source sections the packet contains")
    if not isinstance(c.get("checks"), list) or not c["checks"]: bad.append("checks must list the project's existing check/build commands")
    for k in c.get("checks") or []:
        if not (isinstance(k, dict) and k.get("name") and isinstance(k.get("argv"), list) and k["argv"] and isinstance(k.get("timeout_s"), int)): bad.append(f"check {k!r} needs name, argv, timeout_s")
    lim = c.get("limits") or {}
    if int(lim.get("in", MAX_IN)) > MAX_IN or int(lim.get("out", MAX_OUT)) > MAX_OUT: bad.append(f"limits above the hard runtime maximum {MAX_IN}/{MAX_OUT}")
    if "disk_bytes" in lim and (type(lim["disk_bytes"]) is not int or lim["disk_bytes"] < 0): bad.append("limits.disk_bytes must be a non-negative integer (incremental bytes this job may write)")
    return bad


def _unsafe(rel):
    p = Path(rel)
    return p.is_absolute() or ".." in p.parts or ":" in rel or rel.startswith(("/", "\\")) or not rel.strip()


def submit(store_root, contract, campaign_id=None):
    """Queue a contract. The job id is derived from the canonical contract, so re-submitting the same contract returns the existing job (never a duplicate run)."""
    bad = contract_problems(contract)
    if bad: raise ValueError("invalid source contract: " + "; ".join(bad))
    contract = _hydrate(store_root, contract)
    def go(s):
        ref = s.put_artifact(contract)
        jid = "sj-" + _sha(_canon(contract))[:12]
        with O._txn(s):
            if s.get(JOB + jid): return s.get(JOB + jid)
            try:
                from .supervisor import _campaign_id
                camp = campaign_id or _campaign_id()
            except Exception: camp = campaign_id or "c5d-20261128"
            j = {"job_id": jid, "kind": "source", "campaign_id": camp, "objective": contract["objective"], "source_group": contract["source_group"], "contract_ref": ref,
                 "background": RL._BACKGROUND.get(),
                 "state": "QUEUED", "outcome": None, "steps": {}, "attempts": 0, "usage": {"in": 0, "out": 0, "active_s": 0.0, "calls": 0}, "skills": {"retrieved": [], "invoked": contract.get("invoked_skill_id")},
                 "artifact_refs": {}, "episode_id": None, "blocker": None, "next_action": None, "work_lease": None, "lease": {"owner": None, "pid": None, "token": None, "generation": 0},
                 "history": [{"state": "QUEUED", "at": _now(), "detail": None}], "created_at": _now()}
            s.set(JOB + jid, j); s.set(IDX, s.get(IDX, []) + [jid])
            return j
    return _with(store_root, go)


def _skill_template(store_root, sid):
    """The full contract behind a retained skill's first episode (HOW to build/check/verify this repository), or None."""
    es, root = _lazy("executable_skills"), _root(store_root)
    if not (sid and es): return None
    try:
        doc, _ = es.get_skill(root, sid); ep_ref = doc["evidence"]["episode_refs"][0]
        return _with(root, lambda s: s.read_artifact(s.read_artifact(ep_ref)["provenance"]["contract_ref"]))
    except Exception: return None


def _hydrate(store_root, c):
    """A skill-dispatched contract (invoked_skill_id) carries WHAT to change from the caller; HOW to build/check/verify it (assets, ignore, preview, the REQUIRED visual check) comes from the
    retained procedure unless the caller states it. Current keys always win."""
    tpl = _skill_template(store_root, c.get("invoked_skill_id"))
    if not tpl: return c
    out = dict(c)
    for k in ("assets", "ignore", "workdir_root", "visual"):
        if k not in out and tpl.get(k) is not None: out[k] = tpl[k]
    art = dict(tpl.get("artifacts") or {}); art.update(out.get("artifacts") or {})
    if art: out["artifacts"] = art
    return out


# ---------------------------------------------------------------- git/snapshot
def _git(repo, *a, text=True):
    return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=text, timeout=120, check=True).stdout


def _jobdir(store_root, c, jid):
    placed = (_with(store_root, lambda s: s.get(JOB + jid)) or {}).get("placement") or {}   # a NEW job redirected by disk admission keeps its volume across restarts
    base = placed.get("base") or c.get("workdir_root") or os.environ.get("HIVE_SOURCE_ROOT") or str(Path(_root(store_root)) / "source")
    return Path(base) / jid


SOURCE_DISK_MARGIN = 64 << 20   # small-job scratch allowance; declared larger peaks raise this minimum


def _disk_demand(c, jd):
    """Incremental bytes this job still writes under jd: scratch/build/output margin, plus (until the snapshot exists) the git archive at its peak and the extracted tree + baseline copies."""
    lim = c.get("limits") or {}
    out = [{"path": str(jd), "bytes": SOURCE_DISK_MARGIN, "kind": "build"}]
    if not ((Path(jd) / "baseline.json").exists() and (Path(jd) / "work").is_dir()):
        n = size = 0
        try:
            for ln in _git(c["repository"]["path"], "ls-tree", "-r", "-l", c["repository"]["revision"]).splitlines():
                meta = ln.split("\t", 1)[0].split()
                n += 1; size += int(meta[3]) if len(meta) > 3 and meta[3].isdigit() else 0
        except (subprocess.SubprocessError, OSError): pass   # unreadable revision: preparation reports it precisely; only the margin is admitted here
        # Archive peak, extracted files, original/delivery/verification copies,
        # plus cluster overhead. Conservative until concrete build peaks exist.
        out += [{"path": str(jd), "bytes": size + 4096 * n, "kind": "temp"}, {"path": str(jd), "bytes": size * 4 + 16384 * n, "kind": "build"}]
    for asset in c.get("assets") or []:
        src = Path(c["repository"]["path"]) / asset["from"]
        if src.is_file(): out.append({"path": str(jd), "bytes": 4 * (src.stat().st_size + 4096), "kind": "output"})
    estimate = sum(x["bytes"] for x in out)
    if lim.get("disk_bytes", 0) > estimate:
        out.append({"path": str(jd), "bytes": lim["disk_bytes"] - estimate, "kind": "build"})
    return out


def _admit_disk(s, jid, c, fx):
    """Reserve this job's disk demand beside its model leases -> (reservation, jobdir). A NEW job whose default volume lacks headroom may be redirected to an HIVE_DISK_ALT_ROOTS
    volume that has it (persisted as job.placement); a contract workdir_root / HIVE_SOURCE_ROOT / existing job data is never moved. Raises disk_admission.DiskRefused."""
    from . import disk_admission as DA
    j = s.get(JOB + jid); placed = (j.get("placement") or {}).get("base")
    fixed = c.get("workdir_root") or os.environ.get("HIVE_SOURCE_ROOT")
    default = placed or fixed or str(Path(_root(s)) / "source")
    fresh = not (Path(default) / jid).exists() or not any((Path(default) / jid).iterdir())
    bases = [default] + ([] if placed or fixed or not fresh else [b for b in DA.alt_roots() if b != default])
    def demands(base):
        rows = _disk_demand(c, Path(base) / jid)
        rows.append({"path": str(s.root.resolve()), "bytes": 8 << 20, "kind": "output", "observe_growth": False})
        # Explicit temp overrides stay on their declared volume; otherwise the
        # check inherits a job-local temp directory already in the main demand.
        for spec in c["checks"]:
            for key in ("TEMP", "TMP", "TMPDIR"):
                value = (spec.get("env") or {}).get(key)
                if value and Path(value).is_absolute():
                    rows.append({"path": value, "bytes": max(SOURCE_DISK_MARGIN, c.get("limits", {}).get("disk_bytes", 0)), "kind": "temp", "observe_growth": False})
        return rows
    lease, base = DA.reserve_placed(s, f"{jid}:disk", demands, bases, fixture=fx)
    if base != default: lease["placement"] = {"base": base, "from": default, "at": _now(), "why": "default volume lacked disk headroom; alternate root has it"}
    return lease, Path(base) / jid


def _manifest(root, ignore):
    """{relpath: sha256} of every file under root except ignored paths (a pattern with no '/' matches any path component, one with '/' a path prefix)."""
    def skip(rel):
        parts = rel.split("/")
        return any((g in parts) if "/" not in g else (rel == g or rel.startswith(g + "/")) for g in ignore)
    rows, root = {}, Path(root)
    for dp, dn, fn in os.walk(root):
        d = Path(dp).relative_to(root).as_posix()
        d = "" if d == "." else d
        dn[:] = [x for x in dn if not skip((d + "/" + x).lstrip("/"))]
        for f in fn:
            rel = (d + "/" + f).lstrip("/")
            if not skip(rel): rows[rel] = hashlib.sha256((root / rel).read_bytes()).hexdigest()
    return rows


def _prepare(s, j, c, jd, ex):
    """Snapshot of the pinned revision (git archive, never the working tree), required assets, validation. Raises PreparationRepairable with every missing item."""
    repo, rev = Path(c["repository"]["path"]), c["repository"]["revision"]
    missing = []
    if not (repo / ".git").exists(): raise PreparationRepairable(f"repository {repo} is not a git checkout", [str(repo)], "fix repository.path in the contract and re-run")
    try: full = _git(repo, "rev-parse", "--verify", rev + "^{commit}").strip(); tree = _git(repo, "rev-parse", full + "^{tree}").strip()
    except subprocess.CalledProcessError: raise PreparationRepairable(f"revision {rev} not found in {repo}", [rev], "fix repository.revision (fetch it or name an existing commit)") from None
    work, orig = jd / "work", jd / "orig"
    if not (work.exists() and (jd / "baseline.json").exists()):
        shutil.rmtree(work, ignore_errors=True); work.mkdir(parents=True)
        arc = jd / "snapshot.tar"
        with open(arc, "wb") as f: subprocess.run(["git", "-C", str(repo), "archive", full], stdout=f, check=True, timeout=300)
        with tarfile.open(arc) as t:
            for m in t.getmembers():
                if _unsafe(m.name) or m.issym() or m.islnk(): raise PreparationRepairable(f"snapshot member {m.name!r} is unsafe", [m.name])
            t.extractall(work, filter="data")
        arc.unlink()
        bp = c.get("base_patch")   # related work stacked on a prior delivery: the same pinned revision plus that job's verified patch
        if bp:
            pf = Path(bp["path"])
            if not pf.is_file() or _sha(pf.read_bytes()) != bp["sha256"]: raise PreparationRepairable(f"base patch {pf} is missing or its sha256 differs from the contract", [str(pf)], "re-deliver the base job or correct base_patch in the contract")
            subprocess.run(["git", "-c", "core.autocrlf=false", "apply", str(pf)], cwd=work, check=True, capture_output=True, timeout=60, env=dict(os.environ, GIT_CEILING_DIRECTORIES=str(jd.parent)))
    for a in c.get("assets") or []:
        src, dst = repo / a["from"], work / a.get("to", a["from"])
        if not src.exists():
            if a.get("required", True): missing.append(f"asset {a['from']} not readable at {src}")
        elif not dst.exists(): dst.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(src, dst)
    for rel in c["allowed_files"] + [r["file"] for r in c["regions"] if r.get("file")] + c.get("context_files", []):
        if not (work / rel).is_file(): missing.append(f"source file {rel} is not in revision {full[:10]}")
    for k in c["checks"]:
        exe = k["argv"][0].replace("{work}", str(work))
        if not (Path(exe).exists() or shutil.which(exe)): missing.append(f"check {k['name']}: executable {k['argv'][0]} not found")
    if missing: raise PreparationRepairable("missing inputs: " + "; ".join(missing[:6]), missing, "restore the listed files/assets or amend the contract, then run the job again (preparation is re-checked)")
    ign = c.get("ignore", DEFAULT_IGNORE)
    if not (jd / "baseline.json").exists():
        base = _manifest(work, ign)
        for rel in c["allowed_files"]:
            (orig / rel).parent.mkdir(parents=True, exist_ok=True); shutil.copy2(work / rel, orig / rel)
        (jd / "baseline.json").write_text(json.dumps({"revision": full, "tree": tree, "files": base}), encoding="utf-8")
    b = json.loads((jd / "baseline.json").read_text(encoding="utf-8"))
    return {"revision": full, "tree": tree, "files": len(b["files"]), "baseline_sha256": _sha(_canon(b["files"])), "work": str(work), "base_patch": (c.get("base_patch") or {}).get("sha256")}


# ---------------------------------------------------------------- packet
_STOPW = set("this that with from into when then than also does have been they their where while should would could must keep make sits only each every other under over more most".split())


def _discover(work, c, spec):
    """Bounded discovery (B1): keyword windows from the objective over the explicitly allowed files only. Stops at max_windows windows / max_lines lines; the stopping
    condition is written into the packet. Never reads outside allowed_files."""
    words = sorted({w for w in re.findall(r"[A-Za-z][A-Za-z0-9]{3,}", c["objective"]) if w.lower() not in _STOPW}, key=str.lower)
    mw, ml, hits = int(spec.get("max_windows", 3)), int(spec.get("max_lines", 60)), []
    for rel in c["allowed_files"]:
        lines = (work / rel).read_text(encoding="utf-8").splitlines()
        for i, ln in enumerate(lines):
            sc = sum(1 for w in words if w.lower() in ln.lower())
            if sc: hits.append((-sc, rel, i, len(lines)))
    hits.sort()
    wins, used = [], 0
    for sc, rel, i, n in hits:
        a, b = max(0, i - int(spec.get("before", 3))), min(n, i + 1 + int(spec.get("after", 10)))
        if any(w[0] == rel and not (b < w[1] or a > w[2]) for w in wins): continue
        if used + (b - a) > ml or len(wins) >= mw: continue
        wins.append((rel, a, b, n)); used += b - a
    if not wins: raise PreparationRepairable(f"discovery found no line matching the objective keywords {words[:8]} in {c['allowed_files']}", c["allowed_files"], "name regions (file + anchor) in the contract")
    out = []
    for rel, a, b, n in sorted(wins):
        lines = (work / rel).read_text(encoding="utf-8").splitlines()
        om = [x for x in (f"1-{a}" if a else None, f"{b + 1}-{n}" if b < n else None) if x]
        head = f"=== {rel} (lines {a + 1}-{b} of {n}; omitted: {', '.join(om) or 'none'}; discovered by keyword match, stopped at {mw} windows / {ml} lines)"
        out.append((head + NL + NL.join(f"{i + 1:>5}| {lines[i]}" for i in range(a, b)) + NL, rel, a + 1, b))
    return out


def _regions(work, c):
    out = []
    for r in c["regions"]:
        if r.get("discover"): out += _discover(work, c, r); continue
        lines = (work / r["file"]).read_text(encoding="utf-8").splitlines()
        n = len(lines)
        if "anchor" in r:
            hit = next((i for i, ln in enumerate(lines) if r["anchor"] in ln), None)
            if hit is None: raise PreparationRepairable(f"region anchor {r['anchor']!r} not found in {r['file']}", [r["file"]], "update the region anchor to text that exists in the current source")
            a, b = max(0, hit - int(r.get("before", 0))), min(n, hit + 1 + int(r.get("after", 0)))
            if r.get("end_anchor"):
                ends = [i for i in range(hit + 1, n) if r["end_anchor"] in lines[i]]
                if len(ends) != 1:
                    raise PreparationRepairable(f"region end anchor {r['end_anchor']!r} must occur once after {r['anchor']!r}", [r["file"]], "choose a unique boundary that includes the complete edited block")
                b = ends[0] + 1
        else: a, b = max(0, int(r["start"]) - 1), min(n, int(r["end"]))
        om = [x for x in (f"1-{a}" if a else None, f"{b + 1}-{n}" if b < n else None) if x]
        body = "\n".join(f"{i + 1:>5}| {lines[i]}" for i in range(a, b))
        out.append((f"=== {r['file']} (lines {a + 1}-{b} of {n}; omitted: {', '.join(om) or 'none'})\n{body}\n", r["file"], a + 1, b))
    return out


def estimate_tokens(messages): return len(json.dumps(messages, ensure_ascii=True).encode("utf-8")) // 3 + 1 + 256   # same conservative rule as m2_model.source_call


def _packet(s, j, c, jd, n, diag):
    lim = c.get("limits") or {}
    cap_in, cap_out = min(int(lim.get("in", MAX_IN)), MAX_IN), min(int(lim.get("out", MAX_OUT)), MAX_OUT)
    work, secs = jd / "work", {}
    secs["objective"] = f"OBJECTIVE: {c['objective']}\n" + "".join(f"CONSTRAINT: {x}\n" for x in c.get("constraints", []))
    secs["allowed"] = "ALLOWED FILES: " + ", ".join(c["allowed_files"]) + "\nOmissions are marked; text outside the shown lines exists but is not shown.\n"
    rg = _regions(work, c)
    secs["source"] = "".join(r[0] for r in rg)
    for x in c.get("context_files", []): secs["context:" + x] = f"=== {x} (read-only)\n" + (work / x).read_text(encoding="utf-8") + "\n"
    if diag: secs["diagnostic"] = f"LAST DIAGNOSTIC (attempt {diag['attempt']}, {diag['kind']}): {diag['summary']}\n{diag['excerpt']}\nFull log: {diag.get('log') or '-'}\n"
    user = "".join(secs.values())
    msgs = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]
    est = estimate_tokens(msgs)
    if est > cap_in:
        sizes = sorted(((k, estimate_tokens([{"role": "user", "content": v}]) - 256) for k, v in secs.items()), key=lambda x: -x[1])
        raise PreparationRepairable(f"assembled packet is ~{est} tokens, over the {cap_in}-token input limit (nothing was clipped or sent)", [f"{k}: ~{t} tokens" for k, t in sizes],
                                    "narrow the contract regions (fewer lines or a smaller anchor window) or drop context_files, then run the job again")
    body = {"kind": "source_packet", "job_id": j["job_id"], "attempt": n, "messages": msgs, "est_in_tokens": est, "limits": {"in": cap_in, "out": cap_out}, "regions": [{"file": r[1], "start": r[2], "end": r[3]} for r in rg]}
    body["sha256"] = _sha(_canon(msgs))
    ref = s.put_artifact(body)
    (jd / "packets").mkdir(exist_ok=True)
    (jd / "packets" / f"packet-{n}.txt").write_text(f"# sha256 {body['sha256']}  est_in {est}  limits {cap_in}/{cap_out}\n\n--- system ---\n{SYSTEM}\n\n--- user ---\n{user}", encoding="utf-8")
    return {"packet_ref": ref, "packet_sha256": body["sha256"], "est_in_tokens": est, "limits": body["limits"], "path": str(jd / "packets" / f"packet-{n}.txt")}


# ---------------------------------------------------------------- model reply -> validated edits -> files
def _parse_edits(content):
    dec, found = json.JSONDecoder(), None
    for p, ch in enumerate(content or ""):
        if ch != "{": continue
        try: obj, _ = dec.raw_decode(content, p)
        except ValueError: continue
        if isinstance(obj, dict) and isinstance(obj.get("edits"), list): found = obj["edits"]
    return found


_NUM = re.compile(r"^\s*\d+\|\s?")


def _unnumber(t):
    ls = t.split("\n")
    return "\n".join(_NUM.sub("", ln, count=1) for ln in ls) if len(ls) and all(_NUM.match(ln) for ln in ls if ln.strip()) and any(_NUM.match(ln) for ln in ls) else t


def _locate(text, find):
    if find and text.count(find) == 1: return text.index(find), len(find)
    if find and text.count(find) > 1: return None
    fl, tl = [x.rstrip() for x in find.split("\n")], text.split("\n")
    hits = [i for i in range(len(tl) - len(fl) + 1) if [x.rstrip() for x in tl[i:i + len(fl)]] == fl] if find.strip() else []
    if len(hits) != 1: return None
    start = sum(len(x) + 1 for x in tl[:hits[0]]); return start, len("\n".join(tl[hits[0]:hits[0] + len(fl)]))


def _plan_edits(c, jd, edits):
    """-> {rel: new_text}; raises ValueError('EDIT_REJECTED: ...') on any boundary or match problem (nothing is written)."""
    work, allowed, new, original = jd / "work", set(c["allowed_files"]), {}, {}
    if not edits: raise ValueError("EDIT_REJECTED: the reply held no edits")
    if len(edits) > int((c.get("limits") or {}).get("max_edits", 8)): raise ValueError("EDIT_REJECTED: too many edits in one reply")
    for e in edits:
        if not (isinstance(e, dict) and all(isinstance(e.get(k), str) for k in ("file", "find", "replace"))): raise ValueError("EDIT_REJECTED: each edit needs string file, find and replace")
        rel = e["file"].replace("\\", "/")
        if _unsafe(rel) or rel not in allowed: raise ValueError(f"EDIT_REJECTED: {e['file']!r} is outside the allowed files {sorted(allowed)}")
        p = (work / rel).resolve()
        if not p.is_relative_to(work.resolve()) or p.is_symlink(): raise ValueError(f"EDIT_REJECTED: {rel} escapes the task directory")
        if rel not in original: original[rel] = p.read_bytes().decode("utf-8")
        cur = new.get(rel, original[rel]); crlf = "\r\n" in cur
        txt = cur.replace("\r\n", "\n")
        find, rep = _unnumber(e["find"].replace("\r\n", "\n")), _unnumber(e["replace"].replace("\r\n", "\n"))
        loc = _locate(txt, find)
        if loc is None: raise ValueError(f"EDIT_REJECTED: find text does not occur exactly once in {rel}: {find[:80]!r}")
        out = txt[:loc[0]] + rep + txt[loc[0] + loc[1]:]
        new[rel] = out.replace("\n", "\r\n") if crlf else out
    # Validate the final batch before the apply plan or any file writes. An
    # already-invalid source may be undergoing repair, so preserve that path.
    for rel, text in new.items():
        if Path(rel).suffix.lower() != ".py": continue
        try: compile(original[rel].encode("utf-8"), rel, "exec", dont_inherit=True)
        except SyntaxError: continue
        try: compile(text.encode("utf-8"), rel, "exec", dont_inherit=True)
        except SyntaxError as exc:
            raise ValueError(f"EDIT_REJECTED: {rel}:{exc.lineno or 1}:{exc.offset or 1}: replacement breaks previously valid Python: {exc.msg}; preserve source indentation and syntax") from None
    return new


def _write_atomic(p, text):
    tmp = p.with_name(p.name + ".hive-tmp"); tmp.write_bytes(text.encode("utf-8")); os.replace(tmp, p)


# ---------------------------------------------------------------- tools (existing project commands)
def _kill_tree(pid):
    if os.name == "nt": subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True)   # by PID only, never by image name
    else:
        try: os.killpg(pid, 9)
        except OSError: pass


def _excerpt(text, n=1400):
    keys = [i for i, ln in enumerate(text.splitlines()) if re.search(r"error|FAILED|Exception|e: |unresolved|expected", ln, re.I)]
    ls = text.splitlines()
    sel = ls[max(0, keys[0] - 1):keys[0] + 14] if keys else ls[-14:]
    return "\n".join(sel)[:n]


def _run_check(jd, c, spec, n, remaining_s):
    work, logd = jd / "work", jd / "logs"; logd.mkdir(exist_ok=True)
    argv = [a.replace("{work}", str(work)) for a in spec["argv"]]
    temp = jd / "tmp"; temp.mkdir(exist_ok=True)
    env = dict(os.environ, TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp)); env.update({k: str(v) for k, v in (spec.get("env") or {}).items()})
    log = logd / f"{n}-{spec['name']}.log"
    t0, to = time.monotonic(), max(1, min(int(spec["timeout_s"]), int(remaining_s)))
    res = {"name": spec["name"], "argv": spec["argv"], "attempt": n, "timeout_s": to}
    try:
        p = subprocess.Popen(argv, cwd=work / spec.get("cwd", "."), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, text=True, encoding="utf-8", errors="replace",
                             creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    except OSError as e:
        res.update(status="TOOL_MISSING", exit=None, summary=f"cannot start {argv[0]}: {e}", excerpt="")
        log.write_text(res["summary"], encoding="utf-8"); res.update(log=str(log), log_sha256=_sha(res["summary"])); return res
    try: out, _ = p.communicate(timeout=to); res["exit"] = p.returncode
    except subprocess.TimeoutExpired:
        _kill_tree(p.pid); out, _ = p.communicate(); res.update(exit=None, status="TOOL_TIMEOUT")
    log.write_text(out or "", encoding="utf-8")
    res.update(duration_s=round(time.monotonic() - t0, 2), clock="monotonic", log=str(log), log_sha256=_sha(out or ""), log_bytes=len((out or "").encode()))
    if "status" not in res: res["status"] = "PASS" if res["exit"] == 0 else "CHECK_FAILED"
    res["summary"] = f"{spec['name']} {res['status']} (exit {res['exit']}, {res['duration_s']}s)"
    res["excerpt"] = "" if res["status"] == "PASS" else _excerpt(out or "")
    return res


# ---------------------------------------------------------------- steps with operation keys and receipts
def _skey(jid, name): return f"{jid}:{name}"


def _step(s, jid, name, fn, reconcile=None, safe=True):
    """Run one step exactly once. DONE -> the stored receipt (never re-executed). STARTED (a previous process died inside it) -> reconcile() inspects the effect:
    receipt found => DONE; nothing changed and `safe` => run again; otherwise NEEDS_RECONCILIATION with a concrete next action."""
    j = s.get(JOB + jid); st = j["steps"].get(name)
    if st and st["state"] == "DONE": return st["receipt"]
    tries = (st or {}).get("tries", 0)
    if st and st["state"] in ("STARTED", "FAILED_RETRYABLE"):
        found = reconcile(st) if reconcile else None
        if found is not None:
            _mut(s, jid, lambda x: x["steps"][name].update(state="DONE", receipt=found, reconciled=True, finished_at=_now())); return found
        if st["state"] == "STARTED" and not safe:
            raise NeedsReconciliation(f"step {name} was interrupted and its effect cannot be determined", f"inspect the task directory for step {name}, then run `hive work reconcile {jid} --step {name} --accept|--redo`")
    op = f"{_skey(jid, name)}:{tries + 1}"
    _mut(s, jid, lambda x: x["steps"].__setitem__(name, {"op_key": op, "state": "STARTED", "tries": tries + 1, "started_at": _now(), "planned": (st or {}).get("planned")}))
    try: rcpt = fn(op)
    except BaseException as e:
        retryable = isinstance(e, (Blocked, PreparationRepairable, Paused))
        _mut(s, jid, lambda x: x["steps"][name].update(state="FAILED_RETRYABLE" if retryable else "FAILED", error=f"{type(e).__name__}: {str(e)[:300]}"))
        raise
    _mut(s, jid, lambda x: x["steps"][name].update(state="DONE", receipt=rcpt, finished_at=_now()))
    return rcpt


def _plan_mark(s, jid, name, planned):
    _mut(s, jid, lambda x: x["steps"][name].update(planned=planned))


def _claim(s, jid):
    me = {"owner": f"sw-{os.getpid()}-{uuid.uuid4().hex[:6]}", "pid": os.getpid(), "token": _start_token(os.getpid())}
    def f(j):
        lz = j["lease"]
        if lz.get("owner") and lz["owner"] != me["owner"] and _lease_alive(lz.get("pid"), lz.get("token"), j.get("heartbeat_at"), time.time(), 900): raise Busy(f"job {jid} is owned by live pid {lz['pid']}")
        if j["state"] in TERMINAL or j["state"] in HELD: raise Busy(f"job {jid} is already {j['state']}")
        j["lease"] = dict(me, generation=lz.get("generation", 0) + 1); j["heartbeat_at"] = time.time()
        if j["state"] != "RUNNING": _hist(j, "RUNNING", "claimed")
        else: j["history"].append({"state": "RUNNING", "at": _now(), "detail": "resumed from dead owner"})
        j["blocker"] = j["next_action"] = None
    with O._txn(s):
        j = s.get(JOB + jid); f(j); s.set(JOB + jid, j)
    return me


def _beat(s, jid):
    with O._txn(s):
        j = s.get(JOB + jid); j["heartbeat_at"] = time.time(); s.set(JOB + jid, j)


def _control_paused(store_root):
    try:
        from . import supervisor as SV
        s = Store(store_root)
        try: return bool((s.get(SV.CTL, {}) or {}).get("pause")) or (Path(store_root) / "STOP").exists()
        finally: s.close()
    except Exception: return False


def run_job(store_root, job_id, stub_endpoint=None, until=None):
    """Drive one job to a terminal or documented waiting state. Safe to call from a fresh process at any time: completed steps are kept, an interrupted step is
    reconciled, resource usage is read back from the durable lease ledger. Returns the job record. `until` stops before the named step (tests / pause)."""
    root = Path(_root(store_root)); s = _open(store_root)
    try:
        j = s.get(JOB + job_id)
        if j is None: raise KeyError(f"no such source job {job_id!r}")
        if j["state"] in TERMINAL or j["state"] in HELD: return j
        c = s.read_artifact(j["contract_ref"])
        try: _claim(s, job_id)
        except Busy: return s.get(JOB + job_id)
        from . import disk_admission as DA
        dlease, outcome, started = None, "error", False
        try:
            if stub_endpoint and j.get("data_kind") != "stub":
                _mut(s, job_id, lambda x: x.update(data_kind="stub"))
            fx = bool(stub_endpoint)
            RL.ensure_amendment(s, fixture=fx); RL.reconcile(s, fixture=fx)
            ok, why = RL.eligible(s, 1, 1, 1, category="local_inference", fixture=fx)
            wl = j.get("work_lease")
            now = time.time()
            if not wl or wl["expires_at"] <= now:
                if not ok: return _park(s, job_id, "BLOCKED", f"resource envelope: {why}", "wait for resource availability or inspect campaign authority (`hive work grant` when authorized)", "resource")
                _mut(s, job_id, lambda x: x.__setitem__("work_lease", {"started_at": now, "expires_at": now + LEASE_S, "renewals": (wl or {}).get("renewals", -1) + 1}))
            dlease, jd = _admit_disk(s, job_id, c, fx)
            _mut(s, job_id, lambda x: x.update(disk_wake=None, disk_lease=dlease["rid"], **({"placement": dlease["placement"]} if "placement" in dlease else {})))
            jd.mkdir(parents=True, exist_ok=True)
            outcome, started = "unknown", True
            _drive(s, job_id, c, jd, stub_endpoint, until)
            finalize(s, job_id)
            outcome = "ok"
        except DA.DiskRefused as e:
            _mut(s, job_id, lambda x: x.update(disk_wake=e.wake))
            return _park(s, job_id, "BLOCKED", f"disk admission: {e}", "automatic: recheck current free space and active reservations; uncertain writers need `hive work disk-release` evidence", "disk")
        except PreparationRepairable as e:
            outcome = "error"
            return _park(s, job_id, "PREPARATION_REPAIRABLE", str(e), e.next_action, "preparation", items=e.items)
        except Blocked as e:
            outcome = "error"  # resource/model refusals have no native disk writer
            return _park(s, job_id, "BLOCKED", str(e), e.next_action, e.kind)
        except NeedsReconciliation as e: return _park(s, job_id, "NEEDS_RECONCILIATION", str(e), e.next_action, "reconciliation")
        except Paused as e:
            outcome = "ok"
            return _park(s, job_id, "PAUSED", str(e) or "paused at a step boundary", "`hive work resume` then run again", None)
        except Exception as e:
            outcome = "unknown" if started else "error"
            return _park(s, job_id, "FAILED", f"{type(e).__name__}: {str(e)[:300]}", "inspect the job's steps and logs; a new contract is needed for a different approach", "failed", terminal=True)
        finally:
            if dlease: DA.release(s, dlease["rid"], outcome)
        return s.get(JOB + job_id)
    finally:
        if s is not store_root: s.close()


def _park(s, jid, state, reason, next_action, kind, items=None, terminal=False):
    def f(j):
        _hist(j, state, reason); j["blocker"] = {"kind": kind, "reason": reason, "items": items or []} if kind else None; j["next_action"] = next_action
        j["lease"]["owner"] = None
        if state == "FAILED": j["outcome"] = "FAILED"
    j = _mut(s, jid, f)
    if state in ("FAILED", "BLOCKED", "PREPARATION_REPAIRABLE", "NEEDS_RECONCILIATION"): _learn_failure(s, j)
    return s.get(JOB + jid)


def _left(j): return max(1, int(j["work_lease"]["expires_at"] - time.time()))


def _drive(s, jid, c, jd, stub, until):
    def stop_here(name):
        if until == name or _control_paused(s.root): raise Paused(f"paused before {name}")
        _beat(s, jid)
    stop_here("prepare")
    prep = _step(s, jid, "prepare", lambda op: _prepare(s, s.get(JOB + jid), c, jd, op), reconcile=lambda st: None)
    lim = c.get("limits") or {}
    j = s.get(JOB + jid)
    if not j["skills"]["retrieved"]: _retrieve(s, jid, c)
    diag, max_att = None, int(lim.get("max_repairs", 2)) + 1
    for n in range(1, max_att + 1):
        # resume: attempt n already finished its check with a failure => diagnostics for n+1
        j = s.get(JOB + jid)
        chk = j["steps"].get(f"check#{n}")
        if chk and chk["state"] == "DONE" and not chk["receipt"]["passed"]:
            diag = chk["receipt"]["diagnostic"]; continue
        rej = j["steps"].get(f"apply#{n}")
        if rej and rej["state"] == "DONE" and rej["receipt"].get("rejected"):
            diag = rej["receipt"]["diagnostic"]; continue
        stop_here(f"packet#{n}")
        pk = _step(s, jid, f"packet#{n}", lambda op: _packet(s, s.get(JOB + jid), c, jd, n, diag), reconcile=lambda st: None)
        stop_here(f"propose#{n}")
        pr = _step(s, jid, f"propose#{n}", lambda op: _propose(s, jid, c, jd, n, op, pk, stub), reconcile=lambda st: _recon_propose(s, jd, pk, st, stub))
        if not pr.get("edits"):
            diag = {"attempt": n, "kind": "MODEL_REPLY", "summary": pr["diagnostic"], "excerpt": (pr.get("reply_head") or "")[:600], "log": None}
            _mut(s, jid, lambda x: x["steps"].setdefault(f"apply#{n}", {"op_key": f"{jid}:apply#{n}:0", "state": "DONE", "tries": 0, "receipt": {"rejected": True, "diagnostic": diag}}))
            continue
        stop_here(f"apply#{n}")
        ap = _step(s, jid, f"apply#{n}", lambda op: _apply(s, jid, c, jd, n, pr), reconcile=lambda st: _recon_apply(jd, st), safe=True)
        if ap.get("rejected"): diag = ap["diagnostic"]; continue
        stop_here(f"check#{n}")
        ck = _step(s, jid, f"check#{n}", lambda op: _checks(s, jid, c, jd, n), reconcile=lambda st: _recon_check(jd, n), safe=True)
        if ck["passed"]: break
        diag = ck["diagnostic"]
    else:
        _mut(s, jid, lambda x: x.update(last_diag=diag))
        raise RuntimeError(f"no verified change after {max_att} attempts; last diagnostic: {diag['summary'] if diag else '-'}")
    stop_here("behavior")
    bh = _step(s, jid, "behavior", lambda op: _behavior(c, jd), reconcile=lambda st: None)
    if not bh["passed"]: raise RuntimeError("behaviour evidence failed: " + "; ".join(x["detail"] for x in bh["assertions"] if not x["passed"]))
    stop_here("deliver")
    _step(s, jid, "deliver", lambda op: _deliver(s, jid, c, jd, prep), reconcile=lambda st: _recon_deliver(jd), safe=True)


def _bump(s, jid, **u):
    def f(j):
        for k, v in u.items(): j["usage"][k] = round(j["usage"][k] + v, 3)
    _mut(s, jid, f)


def _propose(s, jid, c, jd, n, op, pk, stub):
    from . import m2_model as M
    pkt = s.read_artifact(pk["packet_ref"])
    lim, left = pk["limits"], _left(s.get(JOB + jid))
    to = min(int((c.get("limits") or {}).get("call_timeout_s", 240)), left)
    try: r = M.source_call(s, jd / "model", pkt["messages"], op, 2026112900 + n, lim["in"], lim["out"], to, stub_endpoint=stub,
                         backend=c.get("backend"), category="maintenance" if s.get(JOB + jid).get("background") else "local_inference",
                         collect_stats=c.get("collect_stats", False))
    except RL.Refused as e: raise Blocked(f"resource gate: {e}", "wait for the live lease to settle/expire, or ask the overseer for a `hive work grant`; nothing was sent to the model", "resource") from None
    except (M.Refused, M.Invalidated, M.CapReached) as e: raise Blocked(f"model gateway refused: {e}", "load openai/gpt-oss-20b in LM Studio (http://127.0.0.1:1234) and confirm the C3 approval; no hosted fallback is used", "model") from None
    identity = {"requested_model": r.get("requested_model") or c.get("backend"), "response_model": r.get("response_model"), "provider_request_id": r.get("provider_request_id")}
    _bump(s, jid, **{"in": r["usage"].get("prompt_tokens", r["est_in"]), "out": r["usage"].get("completion_tokens", 0), "active_s": r["active_s"], "calls": 1})
    if r["status"] != "ok":
        _mut(s, jid, lambda x: x["steps"][f"propose#{n}"].update(model_identity=identity))
        raise Blocked(f"local model call ended {r['outcome']} after {r['active_s']}s (lease {r['lease']} settled at the worst case)",
                      "check LM Studio is responsive (model loaded, GPU not saturated) and run the job again; the call is retried under a new operation key and a new lease", "model-timeout" if r["outcome"] == "timeout" else "model")
    rep = s.put_artifact({"kind": "source_reply", "job_id": jid, "attempt": n, "content": r["content"], "finish": r["finish"], "usage": r["usage"], "lease": r["lease"], **identity})
    edits = _parse_edits(r["content"])
    rc = {"reply_ref": rep, "lease": r["lease"], "usage": r["usage"], "finish": r["finish"], "active_s": r["active_s"], "edits": edits, "reply_head": r["content"][:600], **identity}
    if edits is None:
        why = "the reply was cut off at the output limit before the JSON closed" if r["finish"] == "length" else "the reply held no JSON object with an edits list"
        rc["diagnostic"] = why; rc["edits"] = None
    return rc


def _recover_reply(s, jd, pk):
    """Reconcile a propose step whose process died after the model answered but before the receipt: the Model's own call log kept the reply."""
    pkt = s.read_artifact(pk["packet_ref"]); p = jd / "model" / "model_calls.jsonl"
    if not p.exists(): return None
    for ln in reversed(p.read_text(encoding="utf-8").splitlines()):
        try: r = json.loads(ln)
        except ValueError: continue
        if r.get("status") == "ok" and json.loads(r["request_body"]).get("messages") == [dict(m) for m in pkt["messages"]]:
            data = json.loads(r["response_text"]); content = data["choices"][0]["message"].get("content") or ""
            edits = _parse_edits(content)
            ref = s.put_artifact({"kind": "source_reply", "recovered": True, "content": content})
            return {"reply_ref": ref, "lease": None, "usage": r.get("usage") or {}, "finish": data["choices"][0].get("finish_reason"), "active_s": r.get("latency_s", 0), "edits": edits,
                    "reply_head": content[:600], "recovered_from_call_log": True,
                    "requested_model": json.loads(r["request_body"]).get("model"), "response_model": data.get("model"), "provider_request_id": data.get("id"),
                    **({} if edits else {"diagnostic": "recovered reply held no edits"})}
    return None


def _recon_propose(s, jd, pk, st, stub):
    """Interrupted propose step: a reply the Model call log kept is recovered; otherwise a RESERVED/UNKNOWN lease means the request MAY have been sent, so it is never dispatched again
    here (operator: `work reconcile --redo` books the uncertain lease in full first). A lease already SETTLED (known failure) or none at all is safe to run again."""
    found = _recover_reply(s, jd, pk)
    if found is not None: return found
    try: l = RL.operation(s if stub else None, st["op_key"], fixture=bool(stub))
    except RL.Refused: return None   # no accounting: the next reserve is refused too, so nothing can be sent
    if l and l["state"] in ("RESERVED", "UNKNOWN"):
        raise NeedsReconciliation(f"the model call {st['op_key']} may have been sent (lease {l['rid']} is {l['state']}) and no reply was recovered: it is not dispatched again",
                                  "check the job's model/ log and LM Studio, then `hive work reconcile JOB --step STEP --redo` (the uncertain lease is booked in full) or --accept")
    return None


def _apply(s, jid, c, jd, n, pr):
    work = jd / "work"
    try: new = _plan_edits(c, jd, pr["edits"])
    except ValueError as e:
        return {"rejected": True, "diagnostic": {"attempt": n, "kind": "EDIT_REJECTED", "summary": str(e), "excerpt": "", "log": None}}
    pre = {rel: _sha((work / rel).read_bytes()) for rel in new}
    post = {rel: _sha(t.encode("utf-8")) for rel, t in new.items()}
    if pre == post: return {"rejected": True, "diagnostic": {"attempt": n, "kind": "NO_CHANGE", "summary": "the edits produced no change to the source", "excerpt": "", "log": None}}
    _plan_mark(s, jid, f"apply#{n}", {"pre": pre, "post": post})   # persisted BEFORE any file is written: the reconcile key
    for rel, t in new.items(): _write_atomic(work / rel, t)
    return {"rejected": False, "files": {rel: {"pre": pre[rel], "post": post[rel]} for rel in new}}


def _recon_apply(jd, st):
    pl = (st or {}).get("planned")
    if not pl: return None   # died before anything was planned: nothing was written, safe to run again
    cur = {rel: _sha((jd / "work" / rel).read_bytes()) for rel in pl["post"]}
    if cur == pl["post"]: return {"rejected": False, "files": {rel: {"pre": pl["pre"][rel], "post": pl["post"][rel]} for rel in pl["post"]}, "reconciled": "post-state hashes match"}
    if cur == pl["pre"]: return None
    raise NeedsReconciliation("apply was interrupted mid-write: the files match neither the planned pre- nor post-state", "restore the job's orig/ copies of the allowed files (or accept the current state) and re-run")


def _checks(s, jid, c, jd, n):
    rows = []
    for spec in c["checks"]:
        left = _left(s.get(JOB + jid))
        r = _run_check(jd, c, spec, n, left); rows.append(r); _beat(s, jid)
        if r["status"] == "TOOL_MISSING": raise Blocked(r["summary"], f"install or point `{spec['argv'][0]}` at an existing executable (contract check '{spec['name']}'), then run the job again", "tool")
        if r["status"] == "TOOL_TIMEOUT": raise Blocked(r["summary"] + f" (timeout {r['timeout_s']}s, bounded by the work lease)", "re-run: a fresh 30-minute lease starts; if the project check is simply slower, raise the check's timeout_s in a new contract", "tool-timeout")
        if r["status"] != "PASS": break
    ok = all(r["status"] == "PASS" for r in rows) and len(rows) == len(c["checks"])
    rc = {"passed": ok, "checks": rows}
    if not ok:
        bad = rows[-1]; rc["diagnostic"] = {"attempt": n, "kind": "CHECK_FAILED", "summary": bad["summary"], "excerpt": bad["excerpt"], "log": bad["log"]}
    (jd / "logs" / f"check-result-{n}.json").write_text(json.dumps(rc), encoding="utf-8")
    return rc


def _recon_check(jd, n):
    p = jd / "logs" / f"check-result-{n}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None   # checks are re-runnable in the isolated directory: no result => run again


def _behavior(c, jd):
    work, rows = jd / "work", []
    base = json.loads((jd / "baseline.json").read_text(encoding="utf-8"))["files"]
    cur = _manifest(work, c.get("ignore", DEFAULT_IGNORE))
    changed = sorted(k for k in set(base) | set(cur) if base.get(k) != cur.get(k))
    stray = [k for k in changed if k not in c["allowed_files"]]
    rows.append({"id": "boundary", "passed": not stray and bool(changed), "detail": f"changed files {changed}" + (f"; OUTSIDE the allowed set: {stray}" if stray else "" if changed else "; nothing changed")})
    for a in c.get("behavior", []):
        txt = (work / a["file"]).read_text(encoding="utf-8")
        hit = re.search(a["pattern"], txt, re.S) is not None
        ok = hit if a["kind"] in ("regex", "contains") else not hit
        rows.append({"id": a["id"], "passed": ok, "detail": f"{a['kind']} /{a['pattern']}/ in {a['file']}: {'found' if hit else 'not found'}"})
    return {"passed": all(r["passed"] for r in rows), "assertions": rows, "changed_files": changed}


# ---------------------------------------------------------------- delivery
def _diff(orig, final, rel):
    rd = lambda f: open(f, encoding="utf-8", newline="").read().splitlines(keepends=True)   # keep CRLF exactly: the patch must apply to the real bytes
    a, b = rd(orig), rd(final)
    return "".join(difflib.unified_diff(a, b, f"a/{rel}", f"b/{rel}", n=3))


def _deliver(s, jid, c, jd, prep):
    work, orig, dv = jd / "work", jd / "orig", jd / "deliver"
    shutil.rmtree(dv, ignore_errors=True); (dv / "final").mkdir(parents=True); (dv / "preview").mkdir()
    changed = s.get(JOB + jid)["steps"]["behavior"]["receipt"]["changed_files"]
    patch = "".join(_diff(orig / r, work / r, r) for r in changed)
    (dv / "change.patch").write_text(patch, encoding="utf-8", newline="")
    rb = "".join(_diff(work / r, orig / r, r) for r in changed)
    (dv / "rollback.patch").write_text(rb, encoding="utf-8", newline="")
    for r in changed: (dv / "final" / r).parent.mkdir(parents=True, exist_ok=True); shutil.copy2(work / r, dv / "final" / r)
    # the patch must apply to a pristine copy of the original files, and the rollback must undo it byte for byte
    vd = jd / "verify"; shutil.rmtree(vd, ignore_errors=True)
    for r in changed: (vd / r).parent.mkdir(parents=True, exist_ok=True); shutil.copy2(orig / r, vd / r)
    env = dict(os.environ, GIT_CEILING_DIRECTORIES=str(jd.parent))   # the job dir may sit inside some other git repo: apply as a plain directory
    # Apply against the exact snapshot bytes, independent of machine Git defaults.
    git = lambda *a: subprocess.run(["git", "-c", "core.autocrlf=false", "apply", *a], check=True, capture_output=True, cwd=vd, env=env, timeout=60)
    git("--check", str(dv / "change.patch")); git(str(dv / "change.patch"))
    ok_apply = all(_sha((vd / r).read_bytes()) == _sha((work / r).read_bytes()) for r in changed)
    git(str(dv / "rollback.patch"))
    ok_back = all(_sha((vd / r).read_bytes()) == _sha((orig / r).read_bytes()) for r in changed)
    shutil.rmtree(vd, ignore_errors=True)
    if not (ok_apply and ok_back): raise RuntimeError("delivered patch does not reproduce the final files / rollback does not restore the original")
    prev = []
    pv = (c.get("artifacts") or {}).get("preview")
    if pv:
        for f in sorted(work.glob(pv["glob"])):
            if f.is_file(): shutil.copy2(f, dv / "preview" / f.name); prev.append({"name": f.name, "sha256": _sha(f.read_bytes()), "bytes": f.stat().st_size})
        if not prev: raise RuntimeError(f"preview glob {pv['glob']} matched nothing after a passing build")
    j = s.get(JOB + jid)
    chk = [st["receipt"] for k, st in sorted(j["steps"].items()) if k.startswith("check#") and st["state"] == "DONE"][-1]
    ev = {"kind": "source_evidence", "job_id": jid, "source_revision": prep["revision"], "tree": prep["tree"], "changed_files": changed, "patch_sha256": _sha(patch), "rollback_sha256": _sha(rb),
          "patch_applies_to_pristine": ok_apply, "rollback_restores_original": ok_back, "checks": [{k: x.get(k) for k in ("name", "status", "exit", "duration_s", "log", "log_sha256")} for x in chk["checks"]],
          "behavior": j["steps"]["behavior"]["receipt"], "attempts": [k for k in j["steps"] if k.startswith("propose#")], "preview": prev, "usage": j["usage"],
          "visual_evidence": (c.get("artifacts") or {}).get("visual", "not required by the contract")}
    ev_ref = s.put_artifact(ev)
    readme = (f"# {c['objective']}\n\nSource: {c['repository']['path']} @ {prep['revision']}\n\n## What changed\n```\n{patch}```\n\n## How to run\n{(c.get('artifacts') or {}).get('how_to_run', 'see preview/')}\n\n"
              f"## Checks\n" + "".join(f"- {x['name']}: {x['status']} ({x.get('duration_s')}s) log {x['log']}\n" for x in chk["checks"]) +
              f"\n## Apply and rollback\nUse `git -c core.autocrlf=false apply change.patch` to preserve the verified bytes. "
              f"Roll back with `git -c core.autocrlf=false apply rollback.patch`; original files are in the job's orig/ directory. The source repository itself was never modified.\n\n"
              f"## Limitations\n{(c.get('artifacts') or {}).get('limitations', 'none recorded')}\n")
    (dv / "README.md").write_text(readme, encoding="utf-8")
    man = {f.relative_to(dv).as_posix(): _sha(f.read_bytes()) for f in sorted(dv.rglob("*")) if f.is_file()}
    man_ref = s.put_artifact({"kind": "source_delivery_manifest", "job_id": jid, "files": man, "dir": str(dv)})
    (dv / "manifest.json").write_text(json.dumps({"files": man, "evidence_ref": ev_ref}, indent=1), encoding="utf-8")
    return {"deliver_dir": str(dv), "patch": str(dv / "change.patch"), "rollback_patch": str(dv / "rollback.patch"), "preview": prev, "evidence_ref": ev_ref, "manifest_ref": man_ref, "patch_sha256": _sha(patch)}


def _recon_deliver(jd):
    return None   # delivery is rebuilt from the isolated directory every time: it has no external effect


# ---------------------------------------------------------------- learning hooks (lazy: the learning lane owns these modules)
def _lazy(name):
    try:
        import importlib
        return importlib.import_module("hive." + name)
    except ImportError: return None


def _learning_contract(c):
    return {"objective": c["objective"], "repository": c["repository"]["path"], "allowed_files": c["allowed_files"], "source_revision": c["repository"]["revision"],
            "source_group": c["source_group"], "checks": [k["name"] for k in c["checks"]]}


def _retrieve(s, jid, c):
    """Before executing: up to 3 retained skills for this contract, recorded (never silently applied: a skill is invoked only through executable_skills.execute_skill,
    which dispatches THIS workflow with a current contract). Retrieval trouble never blocks the job."""
    es, info = _lazy("executable_skills"), {"state": "learning lane absent", "ids": []}
    if es and hasattr(es, "retrieve_skills"):
        try:
            r = es.retrieve_skills(s.root, _learning_contract(c), limit=3)
            rows = r.get("candidates", []) if isinstance(r, dict) else list(r or [])
            info = {"state": r.get("state") if isinstance(r, dict) else "ok", "route": r.get("route") if isinstance(r, dict) else None,
                    "ids": [x["skill_id"] + ("" if x.get("ready") else ":declined") for x in rows if isinstance(x, dict)][:3]}
        except Exception as e: info = {"state": f"retrieval error {type(e).__name__}: {str(e)[:100]}", "ids": []}
    _mut(s, jid, lambda x: x["skills"].update(retrieved=info["ids"] or ["none"], retrieval=info))


def _episode_models(j, c):
    """Attribute new episodes from saved receipts; never resolve a historic default through current config."""
    calls = [{"step": key, **{field: (step.get("receipt") or step["model_identity"]).get(field) for field in ("requested_model", "response_model", "provider_request_id")}}
             for key, step in j["steps"].items() if key.startswith("propose#") and (step.get("receipt") or step.get("model_identity"))]
    requested = list(dict.fromkeys(x["requested_model"] for x in calls if isinstance(x["requested_model"], str) and x["requested_model"]))
    reported = list(dict.fromkeys(x["response_model"] for x in calls if isinstance(x["response_model"], str) and x["response_model"]))
    recorded_count = max(len(calls), j.get("usage", {}).get("calls", 0))
    reported_count = sum(isinstance(x["response_model"], str) and bool(x["response_model"]) for x in calls)
    missing_count = recorded_count - reported_count
    requested_source = "proposal receipts" if requested else "unknown"
    if not requested and c.get("backend"):
        requested, requested_source = [c["backend"]], "contract (requested only)"  # never evidence that inference occurred
    if j.get("data_kind") == "stub":
        model, source = "loopback stub (no live inference)", "loopback stub"
    elif reported and missing_count:
        model, source = "partial provider identity (remaining calls unknown)", "proposal receipts (partial)"
    elif reported:
        model, source = reported[0] if len(reported) == 1 else "multiple provider-reported models", "proposal receipts"
    else:
        called = bool(calls) or j.get("usage", {}).get("calls", 0) > 0
        model, source = "unknown (no provider-reported model identity)" if called else "none (no recorded model call)", "unknown"
    return {"model": model, "model_identity_source": source, "requested_models": requested, "requested_model_source": requested_source,
            "provider_reported_models": reported, "model_calls": calls,
            "model_identity_coverage": {"recorded_calls": recorded_count, "provider_reported_calls": reported_count, "missing_provider_identity_calls": missing_count}}


def _episode(s, j, c, outcome, failure_class=None, suffix=""):
    prep = (j["steps"].get("prepare") or {}).get("receipt") or {}
    chk = [st["receipt"] for k, st in sorted(j["steps"].items()) if k.startswith("check#") and st["state"] == "DONE" and st["receipt"].get("checks")]
    dl = (j["steps"].get("deliver") or {}).get("receipt") or {}
    inv, vis = j["skills"].get("invoked"), j.get("visual") or {}
    ep = {"job_id": j["job_id"] + suffix, "campaign_id": j["campaign_id"], "source_group": c["source_group"], "objective": c["objective"], "source_revision": prep.get("revision") or c["repository"]["revision"],
          "repository": c["repository"]["path"], "allowed_files": c["allowed_files"],
          "checks": [{"name": x["name"], "status": x["status"], "exit": x.get("exit"), "log": x.get("log")} for x in (chk[-1]["checks"] if chk else [])]
                    + ([{"name": "visual:" + r["id"], "status": "PASS", "exit": None, "log": vis["receipt_ref"]} for r in vis.get("checks", [])] if vis.get("passed") else []),
          "artifact_refs": {k: v for k, v in dl.items() if k.endswith("_ref") or k in ("deliver_dir", "patch", "rollback_patch")},
          "outcome": outcome, "provenance": {"workflow": "source_workflow", "contract_ref": j["contract_ref"], "retrieved_skills": j["skills"]["retrieved"], "invoked_skill": inv, **({"skill_id": inv} if inv else {}),
                                            **_episode_models(j, c),
                                            "data_kind": j.get("data_kind", "real"), "steps": {k: v["state"] for k, v in j["steps"].items()}, "reconciled_steps": [k for k, v in j["steps"].items() if v.get("reconciled")],
                                            **({"visual_receipt": {"ref": vis["receipt_ref"], "sha256": vis["receipt_sha256"]}} if vis.get("passed") else {})},
          "resource_usage": j["usage"]}
    if failure_class:
        ep["failure_class"] = failure_class
        ep["diagnostics"] = (j.get("blocker") or {}).get("reason") or (j.get("last_diag") or {}).get("summary")
    return ep


_FC = {"visual": "WRONG_OUTPUT", "preparation": "PREPARATION", "model-timeout": "TIMEOUT", "tool": "TOOL", "tool-timeout": "TOOL", "resource": "TOOL", "disk": "TOOL", "model": "TOOL", "reconciliation": "TOOL"}


def _failure_class(j):
    k = (j.get("blocker") or {}).get("kind")
    if k in _FC: return _FC[k]
    d = (j.get("last_diag") or {}).get("kind")
    return "WRONG_OUTPUT" if d in ("EDIT_REJECTED", "NO_CHANGE", "MODEL_REPLY") else "CHECK_FAILED"


def _learn_failure(s, j, force=False):
    """Each waiting/failed state is its own failure episode (job_id carries the state and history length, so it never shadows the later VERIFIED episode of the same job).
    A skill-dispatched job leaves the learning call to executable_skills.execute_skill, which owns attribution."""
    try:
        c = s.read_artifact(j["contract_ref"]); ep = _episode(s, j, c, "FAILED", _failure_class(j), f"!{j['state']}:{len(j['history'])}")
        ep = s.get(EPI + ep["job_id"]) or ep
        s.set(EPI + ep["job_id"], ep)
        _mut(s, j["job_id"], lambda x: x.update(episode=ep))
        es = _lazy("executable_skills")
        if es and hasattr(es, "record_failure") and (force or not j["skills"].get("invoked")): es.record_failure(s.root, ep)
    except Exception: pass


def capture(store_root, job_id, force=False):   # force: capture although execute_skill already returned (the visual gate resolved later)
    """After DELIVERED: build the VERIFIED episode (job_id exact) and hand it to the learning lane. Idempotent. A job dispatched by execute_skill is NOT captured here: that caller
    captures with skill attribution from the `episode` this record carries."""
    def go(s):
        j = s.get(JOB + job_id); c = s.read_artifact(j["contract_ref"])
        if j["state"] != "DELIVERED" or j.get("outcome") != "VERIFIED": raise ValueError(f"job {job_id} is {j['state']}/{j.get('outcome')}: only a VERIFIED delivery is captured")
        suf = "#visual" if j.get("corrections") else ""   # a reclassified job's earlier premature episode is never reused: the corrected one is a new, distinct episode
        ep = s.get(EPI + job_id + suf) or _episode(s, j, c, "VERIFIED", suffix=suf)
        s.set(EPI + job_id + suf, ep)
        es, note = _lazy("executable_skills"), None
        if j["skills"].get("invoked") and not force: note = {"state": "left to execute_skill", "skill_id": j["skills"]["invoked"]}
        elif es and hasattr(es, "capture_episode"):
            try: note = es.capture_episode(s.root, ep)
            except Exception as e: note = {"error": f"{type(e).__name__}: {str(e)[:200]}"}
        else: note = {"pending": "learning lane executable_skills.capture_episode is not present; the episode is stored at source/episode/" + job_id}
        _mut(s, job_id, lambda x: x.update(episode_id=ep["job_id"], episode=ep, capture=note if isinstance(note, dict) else {"result": str(note)[:200]}))
        return ep
    return _with(store_root, go)


def finalize(store_root, job_id):
    """DELIVERED only after the deliver receipt exists and every check + behaviour assertion passed; then capture the episode."""
    def go(s):
        j = s.get(JOB + job_id); st = j["steps"]
        ok = all((st.get(k) or {}).get("state") == "DONE" for k in ("prepare", "behavior", "deliver")) and st["behavior"]["receipt"]["passed"] and any(k.startswith("check#") and v["state"] == "DONE" and v["receipt"].get("passed") for k, v in st.items())
        if not ok: return j
        c = s.read_artifact(j["contract_ref"])
        if visual_required(c) and not (j.get("visual") or {}).get("passed"):
            def hold(x):
                x["visual"] = {"state": "AWAITING_CHECK", "required": visual_spec(c), "bound": _binding(s, x, c), "since": _now()}
                x["outcome"] = "PROVISIONAL"; x["blocker"] = None; x["lease"]["owner"] = None
                x["next_action"] = f"parent: capture the visual check on an emulator/device with the delivered preview APK, then `hive work visual {job_id} --receipt FILE` (`hive work visual {job_id}` prints what the receipt must bind)"
                _hist(x, "AWAITING_CHECK", "delivered; build + behaviour checks passed; the contract's REQUIRED visual check has no passing result receipt: not verified, no episode captured")
            _mut(s, job_id, hold)
            return s.get(JOB + job_id)
        def f(x):
            x["outcome"] = "VERIFIED"; x["artifact_refs"] = {k: v for k, v in st["deliver"]["receipt"].items() if k.endswith("_ref")}; x["blocker"] = x["next_action"] = None; x["lease"]["owner"] = None
            _hist(x, "DELIVERED", "verified by existing checks and behaviour assertions")
        _mut(s, job_id, f)
        return s.get(JOB + job_id)
    j = _with(store_root, go)
    if j["state"] == "DELIVERED" and not j.get("episode_id"): capture(store_root, job_id)
    return get_job(store_root, job_id)


def contract_from_spec(store_root, spec):
    """executable_skills' spec (objective, repository path, allowed_files, source_revision, checks, skill_id, operation_key ...) -> a complete contract. The retained procedure supplies
    HOW to build/check this repository (checks with argv, assets, ignore, preview, limits) from the skill's original contract; WHAT to change comes only from the CURRENT spec,
    and regions are rediscovered from it (never a replayed patch, never the old behaviour assertions)."""
    if spec.get("schema") == SCHEMA:   # already a full contract (executable_skills builds one): a missing region list means "discover them within the allowed files"
        return spec if spec.get("regions") else dict(spec, regions=[{"discover": True, "max_windows": 3, "max_lines": 60}])
    tpl, sid, es = None, spec.get("skill_id"), _lazy("executable_skills")
    if sid and es:
        try:
            doc, _ = es.get_skill(store_root, sid)
            ep_ref = doc["evidence"]["episode_refs"][0]
            tpl = _with(store_root, lambda s: s.read_artifact(s.read_artifact(ep_ref)["provenance"]["contract_ref"]))
        except Exception: tpl = None
    repo = spec["repository"]
    rev = spec.get("source_revision") or _git(repo, "rev-parse", "--short", "HEAD").strip()
    checks = [k for k in (spec.get("checks") or []) if isinstance(k, dict) and k.get("argv")] or (tpl or {}).get("checks")
    if not checks:
        msg = "no executable checks: the spec carries only check names and no retained contract supplies their commands"
        if es and hasattr(es, "ExecutorUnavailable"): raise es.ExecutorUnavailable(msg)
        raise ValueError(msg)
    t = tpl or {}
    art = t.get("artifacts") or {}
    c = {"schema": SCHEMA, "objective": spec["objective"], "source_group": spec.get("source_group") or t.get("source_group") or "unspecified", "repository": {"path": repo, "revision": rev},
         "allowed_files": list(spec["allowed_files"]), "constraints": list(spec.get("constraints") or []), "regions": [{"discover": True, "max_windows": 3, "max_lines": 60}], "behavior": list(spec.get("behavior") or []),
         "checks": checks, "assets": t.get("assets", []), "ignore": t.get("ignore", DEFAULT_IGNORE), "workdir_root": spec.get("workdir_root") or t.get("workdir_root"),
         "artifacts": {"how_to_run": art.get("how_to_run", "see preview/"), "visual": art.get("visual", "not required"),
                       "limitations": "dispatched from retained skill " + str(sid) + ": project checks + boundary only unless the spec supplied behaviour assertions"},
         "limits": t.get("limits") or {"in": MAX_IN, "out": MAX_OUT, "max_repairs": 2, "call_timeout_s": 240, "max_edits": 4}, "invoked_skill_id": sid, "skill_version": spec.get("skill_version"),
         "operation_key": spec.get("operation_key"), "campaign_id": spec.get("campaign_id")}
    if art.get("preview"): c["artifacts"]["preview"] = art["preview"]
    return {k: v for k, v in c.items() if v is not None}


def create_job(store_root, spec):
    """executable_skills' entrypoint: build the current contract from the spec, queue the job -> job_id (same operation_key = same job)."""
    return submit(store_root, contract_from_spec(store_root, spec), campaign_id=spec.get("campaign_id"))["job_id"]


def _disk_wake(j):
    from . import disk_admission as DA
    try: return DA.wake_ready(j.get("disk_wake"))
    except OSError: return False


def next_runnable(store_root):
    """A job the supervisor may drive now (queued/paused/lease-expired, or running under a dead owner). Waiting/blocked jobs are never auto-looped."""
    def go(s):
        for i in s.get(IDX, []):
            j = s.get(JOB + i)
            if j["state"] in ("QUEUED", "PAUSED", "LEASE_EXPIRED"): return i
            if j["state"] == "BLOCKED" and (j.get("blocker") or {}).get("kind") == "disk" and _disk_wake(j): return i   # woken only when the refused volume has the headroom now
            if j["state"] == "RUNNING" and not _lease_alive(j["lease"].get("pid"), j["lease"].get("token"), j.get("heartbeat_at"), time.time(), 900): return i
        return None
    return _with(store_root, go)


def rollback(store_root, job_id, reason):
    """Roll the delivery back: verify rollback.patch restores the original bytes, mark the job ROLLED_BACK with the reason. (The repo was never touched.)"""
    if not reason: raise ValueError("a rollback needs a reason")
    def go(s):
        j = s.get(JOB + job_id)
        if j["state"] not in ("DELIVERED", "AWAITING_CHECK"): raise ValueError(f"job {job_id} is {j['state']}: only a delivered (or awaiting-check) job can be rolled back")
        ev = s.read_artifact(j["artifact_refs"]["evidence_ref"])
        if not ev["rollback_restores_original"]: raise RuntimeError("recorded evidence says the rollback does not restore the original")
        _mut(s, job_id, lambda x: (_hist(x, "ROLLED_BACK", reason), x.update(outcome="ROLLED_BACK", rollback={"reason": reason, "at": _now(), "rollback_sha256": ev["rollback_sha256"]})))
        return s.get(JOB + job_id)
    return _with(store_root, go)


def reconcile_step(store_root, job_id, step, decision):
    """Operator resolution of a NEEDS_RECONCILIATION step: accept (treat as done with the current state) or redo (run it again). Recorded in history."""
    if decision not in ("accept", "redo"): raise ValueError("decision must be accept or redo")
    if decision == "redo" and step.startswith("propose#"): _book_uncertain(store_root, (get_job(store_root, job_id)["steps"].get(step) or {}).get("op_key"))   # outside the job txn
    def f(j):
        st = j["steps"][step]
        if decision == "redo": j["steps"][step] = {"op_key": st.get("op_key"), "state": "REDO", "tries": st.get("tries", 0), "redo_at": _now()}   # keeps the try count: the next attempt gets a NEW operation key (never the old lease's)
        else: st.update(state="DONE", receipt={"accepted_by_operator": True, "note": "state accepted without a receipt"}, reconciled=True)
        j["history"].append({"state": j["state"], "at": _now(), "detail": f"operator {decision} for step {step}"})
        if j["state"] == "NEEDS_RECONCILIATION": j["state"] = "QUEUED"; j["blocker"] = j["next_action"] = None
    return _with(store_root, lambda s: _mut(s, job_id, f))


def _book_uncertain(store_root, op_key):
    """--redo of a propose step whose send is uncertain: the earlier lease is booked IN FULL (settle 'unknown') before any new dispatch. A lease still held by a live process is refused."""
    if not op_key: return
    for fx in (False, True):
        try: l = RL.operation(store_root if fx else None, op_key, fixture=fx)
        except RL.Refused: continue
        if not l: continue
        if l["state"] == "RESERVED": raise ValueError(f"lease {l['rid']} for {op_key} is still held by a live process: wait for it to settle or expire")
        if l["state"] == "UNKNOWN": RL.settle(store_root if fx else None, l["rid"], 0, 0, 0, "unknown")
        return


def retry(store_root, job_id, why):
    """Requeue a FAILED job after its cause was repaired (an infrastructure bug, a fixed tool). Completed steps stay completed; the failed step runs again under a new
    operation key. The reason is recorded. A contract that simply cannot succeed needs a new contract, not a retry."""
    def f(j):
        if j["state"] != "FAILED": raise ValueError(f"job {j['job_id']} is {j['state']}, only FAILED jobs are retried")
        _hist(j, "QUEUED", "retry: " + why); j["outcome"] = None; j["blocker"] = j["next_action"] = None; j["work_lease"] = None
    return _with(store_root, lambda s: _mut(s, job_id, f))


def redeliver(store_root, job_id, why):
    """Rebuild the delivery package of a DELIVERED job from its isolated directory (every other step stays DONE; nothing is re-run on the model or the build).
    The stored episode is dropped and re-captured from the new delivery. The reason is recorded."""
    def go(s):
        def f(j):
            if j["state"] != "DELIVERED": raise ValueError(f"job {j['job_id']} is {j['state']}, only DELIVERED jobs are redelivered")
            j["steps"].pop("deliver", None); j["episode_id"] = None; j["outcome"] = None; _hist(j, "QUEUED", "redeliver: " + why)
        _mut(s, job_id, f)
        with O._txn(s): s.db.execute("DELETE FROM kv WHERE key=?", (EPI + job_id,))
    _with(store_root, go)
    return run_job(store_root, job_id)


def inspect(store_root, job_id):
    j = get_job(store_root, job_id)
    dl = (j["steps"].get("deliver") or {}).get("receipt") or {}
    c = _with(store_root, lambda s: s.read_artifact(j["contract_ref"]))
    return {"job_id": job_id, "state": j["state"], "outcome": j["outcome"], "objective": j["objective"], "blocker": j["blocker"], "next_action": j["next_action"],
            "steps": {k: {"state": v["state"], "op_key": v["op_key"], "tries": v["tries"]} for k, v in j["steps"].items()}, "usage": j["usage"], "skills": j["skills"],
            "episode_id": j["episode_id"], "deliver_dir": dl.get("deliver_dir"), "patch": dl.get("patch"), "rollback_patch": dl.get("rollback_patch"), "preview": dl.get("preview"),
            "evidence_ref": dl.get("evidence_ref"), "visual": j.get("visual"), "corrections": j.get("corrections"), "work_lease": j["work_lease"], "history": j["history"][-6:], "jobdir": str(_jobdir(store_root, c, job_id))}


# ---------------------------------------------------------------- visual gate (a contract-REQUIRED visual result is never self-attested)
FORBIDDEN_CHECKERS = {"source_workflow", "worker", "model", "automatic", "auto", "regex", "build", "gradle", "self", "test", "tests"}
IMG_MAGIC = ((b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpg"))


def visual_required(c):
    v = c.get("visual")
    if isinstance(v, dict): return bool(v.get("required"))
    return str((c.get("artifacts") or {}).get("visual", "")).strip().upper().startswith("REQUIRED")


def visual_spec(c):
    v = c.get("visual") if isinstance(c.get("visual"), dict) else {}
    checks = v.get("checks") or [{"id": "visual", "description": str((c.get("artifacts") or {}).get("visual") or "the task's required visual result")}]
    return {"required": visual_required(c), "checks": checks, "how_to_run": (c.get("artifacts") or {}).get("how_to_run")}


def _binding(s, j, c):
    """What a visual receipt must bind to: the delivered patch, the preview APK(s), the delivery evidence artifact, the passing check logs, the source revision."""
    dl = (j["steps"].get("deliver") or {}).get("receipt") or {}
    chk = [st["receipt"] for k, st in sorted(j["steps"].items()) if k.startswith("check#") and st["state"] == "DONE" and st["receipt"].get("passed")]
    return {"job_id": j["job_id"], "contract_ref": j["contract_ref"], "evidence_ref": dl.get("evidence_ref"), "patch_sha256": dl.get("patch_sha256"),
            "apk": [{"name": x["name"], "sha256": x["sha256"]} for x in dl.get("preview", [])], "source_revision": ((j["steps"].get("prepare") or {}).get("receipt") or {}).get("revision"),
            "check_logs": [{"name": x["name"], "log_sha256": x.get("log_sha256")} for x in (chk[-1]["checks"] if chk else [])]}


def visual_state(store_root, job_id):
    """What the gate needs for a job: required checks, the hashes a receipt must bind, a receipt template, and any recorded result."""
    def go(s):
        j = s.get(JOB + job_id)
        if j is None: raise KeyError(f"no such source job {job_id!r}")
        c = s.read_artifact(j["contract_ref"]); b = (j.get("visual") or {}).get("bound") or _binding(s, j, c)
        return {"job_id": job_id, "state": j["state"], "outcome": j.get("outcome"), "required": visual_required(c), "spec": visual_spec(c), "visual": j.get("visual"), "corrections": j.get("corrections"),
                "receipt_must_bind": b, "receipt_template": {"result": "pass|fail", "checker": "<who looked: parent/overseer/human>", "method": "emulator|device", "device": "<AVD name or phone + API level>",
                    "captured_at": "<iso time>", "checks": [{"id": x["id"], "result": "pass|fail", "note": ""} for x in visual_spec(c)["checks"]],
                    "evidence": [{"path": "<absolute path of a real screenshot (png/jpg)>", "note": ""}], "bound": {"patch_sha256": b["patch_sha256"], "apk_sha256": (b["apk"] or [{}])[0].get("sha256"), "evidence_ref": b["evidence_ref"]}, "note": ""}}
    return _with(store_root, go)


def _receipt_problems(r, spec, b):
    if not isinstance(r, dict): return ["receipt must be an object"]
    bad = []
    if r.get("result") not in ("pass", "fail"): bad.append("result must be pass or fail (an inconclusive run files no receipt)")
    ck = str(r.get("checker") or "").strip()
    if not ck or ck.lower() in FORBIDDEN_CHECKERS: bad.append("checker must name the parent/overseer/human who looked at the running app (not the workflow, a build or a regex)")
    if r.get("method") not in ("emulator", "device"): bad.append("method must be emulator or device")
    if not str(r.get("device") or "").strip(): bad.append("device (AVD name or phone + API level) is required")
    rows = {x.get("id"): x for x in r.get("checks") or [] if isinstance(x, dict)}
    for cid in (x["id"] for x in spec["checks"]):
        if rows.get(cid, {}).get("result") not in ("pass", "fail"): bad.append(f"checks must report a pass/fail for {cid!r}")
    ev = r.get("evidence") or []
    if r.get("result") == "pass":
        if any(x.get("result") != "pass" for x in rows.values()): bad.append("result pass but a check did not pass")
        if not ev: bad.append("a pass needs at least one real screenshot in evidence")
    elif not str(r.get("note") or "").strip(): bad.append("a fail needs a note saying what was seen")
    for e in ev:
        try: data = Path(e["path"]).read_bytes()
        except (OSError, KeyError, TypeError): bad.append(f"evidence file unreadable: {e!r}"); continue
        if not any(data.startswith(m) for m, _ in IMG_MAGIC): bad.append(f"evidence {e['path']} is not a png/jpg image")
        if e.get("sha256") and e["sha256"] != _sha(data): bad.append(f"evidence {e['path']} sha256 differs from the file")
    bd = r.get("bound") or {}
    if bd.get("patch_sha256") != b["patch_sha256"]: bad.append("bound.patch_sha256 must equal the delivered patch's hash " + str(b["patch_sha256"]))
    if b["apk"] and bd.get("apk_sha256") not in {x["sha256"] for x in b["apk"]}: bad.append("bound.apk_sha256 must equal the delivered preview APK's hash " + ", ".join(x["sha256"] for x in b["apk"]))
    if bd.get("evidence_ref") != b["evidence_ref"]: bad.append("bound.evidence_ref must equal the delivery evidence artifact " + str(b["evidence_ref"]))
    return bad


def submit_visual(store_root, job_id, receipt):
    """File the parent's visual result for an AWAITING_CHECK job. Validated against the job's own hashes; screenshots are copied into <jobdir>/visual and hashed; the receipt is a stored
    artifact bound to the patch/APK/evidence hashes. A PASS verifies the job and only then captures the episode (with visual check rows) and reinstates any provisional skill; a FAIL
    fails the job (a failure episode, never a VERIFIED capture)."""
    def go(s):
        j = s.get(JOB + job_id)
        if j is None: raise KeyError(f"no such source job {job_id!r}")
        if j["state"] != "AWAITING_CHECK": raise ValueError(f"job {job_id} is {j['state']}: a visual receipt is filed only for an AWAITING_CHECK job")
        c = s.read_artifact(j["contract_ref"]); b = j["visual"]["bound"]
        bad = _receipt_problems(receipt, visual_spec(c), b)
        if bad: raise ValueError("visual receipt refused: " + "; ".join(bad))
        vd = _jobdir(s, c, job_id) / "visual"; vd.mkdir(parents=True, exist_ok=True); ev = []
        for e in receipt.get("evidence") or []:
            data = Path(e["path"]).read_bytes(); h = _sha(data); dst = vd / f"{h[:16]}.{next(x for m, x in IMG_MAGIC if data.startswith(m))}"; dst.write_bytes(data)
            ev.append({"sha256": h, "bytes": len(data), "stored": str(dst), "note": e.get("note"), "source_path": e["path"]})
        rec = {"kind": "visual_receipt", "job_id": job_id, "result": receipt["result"], "checker": receipt["checker"], "method": receipt["method"], "device": receipt["device"], "captured_at": receipt.get("captured_at"),
               "checks": receipt["checks"], "evidence": ev, "bound": receipt["bound"], "binding": b, "note": receipt.get("note"), "filed_at": _now()}
        ref = s.put_artifact(rec); passed = receipt["result"] == "pass"
        def f(x):
            x["visual"].update(state="PASSED" if passed else "FAILED", passed=passed, receipt_ref=ref, receipt_sha256=_sha(_canon(rec)), checks=rec["checks"], at=_now())
            if passed:
                x["outcome"] = "VERIFIED"; x["artifact_refs"] = {k: v for k, v in x["steps"]["deliver"]["receipt"].items() if k.endswith("_ref")}; x["blocker"] = x["next_action"] = None
                _hist(x, "DELIVERED", f"visual receipt {ref} passed (checker {rec['checker']}, {rec['method']} {rec['device']})")
            else:
                x["outcome"] = "FAILED"; x["blocker"] = {"kind": "visual", "reason": "visual check failed: " + str(receipt.get("note"))[:300], "items": []}; x["next_action"] = "a new contract is needed; the delivered patch is not accepted"
                _hist(x, "FAILED", x["blocker"]["reason"])
        _mut(s, job_id, f)
        return s.get(JOB + job_id)
    j = _with(store_root, go)
    if j["state"] == "DELIVERED":
        capture(store_root, job_id, force=True); _skill_gate(store_root, job_id, release=True)
        return get_job(store_root, job_id)
    _with(store_root, lambda s: _learn_failure(s, s.get(JOB + job_id), force=True))
    return get_job(store_root, job_id)


def _skill_gate(store_root, job_id, release, reason=None):
    """Append-only trust marking of the skill a premature capture created: while the visual result is outstanding the skill is retired if ALL its evidence is provisional (the learning lane's
    own `retired` flag, so retrieval skips it); a passing visual receipt reinstates it. Evidence, versions and stats are never rewritten; every step is a history entry."""
    es = _lazy("executable_skills"); k_epi, k_rec = getattr(es, "K_EPI", "skill/episode/"), getattr(es, "K_REC", "skill/rec/")
    def go(s):
        m = s.get(k_epi + job_id)
        if not m or not s.get(k_rec + m["skill_id"]): return None
        with O._txn(s):
            rec = s.get(k_rec + m["skill_id"]); prov = rec.setdefault("provisional_evidence", [])
            if release:
                rec["provisional_evidence"] = prov = [p for p in prov if p["job_id"] != job_id]
                rec["history"].append({"event": "evidence_confirmed_by_visual", "job_id": job_id, "at": _now()})
                if rec.get("retired") and str(rec.get("retired_reason", "")).startswith("visual-gate") and not prov: rec["retired"] = False; rec["history"].append({"event": "reinstated", "at": _now()})
            else:
                if not any(p["job_id"] == job_id for p in prov): prov.append({"job_id": job_id, "episode_ref": m.get("episode_ref"), "reason": reason, "at": _now()})
                pj = {p["job_id"] for p in prov}
                if not [e for e in rec["evidence"] if e["job_id"] not in pj] and not rec.get("retired"):
                    rec["retired"] = True; rec["retired_reason"] = "visual-gate: every captured episode is awaiting its contract-required visual result"
                    rec["history"].append({"event": "retired_pending_visual", "job_id": job_id, "reason": reason, "at": _now()})
            s.set(k_rec + m["skill_id"], rec)
        return {"skill_id": m["skill_id"], "retired": rec.get("retired", False), "provisional": [p["job_id"] for p in rec["provisional_evidence"]]}
    return _with(store_root, go)


def reclassify_visual(store_root, job_id, reason, by):
    """Append-only correction of a job marked DELIVERED/VERIFIED before its REQUIRED visual result existed: the job becomes AWAITING_CHECK/PROVISIONAL, a correction record
    (source/correction/<job>) keeps the prior state, episode hash and capture result, the original episode record is left as it was, and the skill it created is retired pending the visual."""
    if not reason or not by: raise ValueError("a reclassification needs a reason and who made it")
    def go(s):
        j = s.get(JOB + job_id)
        if j is None: raise KeyError(f"no such source job {job_id!r}")
        c = s.read_artifact(j["contract_ref"])
        if not visual_required(c): raise ValueError(f"job {job_id}'s contract does not require a visual check")
        if j["state"] != "DELIVERED" or (j.get("visual") or {}).get("passed"): raise ValueError(f"job {job_id} is {j['state']}: only a DELIVERED job without a passing visual receipt is reclassified")
        old = s.get(EPI + job_id)
        corr = {"kind": "premature-verified", "job_id": job_id, "at": _now(), "by": by, "reason": reason, "prior": {"state": j["state"], "outcome": j["outcome"], "episode_id": j.get("episode_id"), "capture": j.get("capture")},
                "episode_key": EPI + job_id, "episode_sha256": _sha(_canon(old)) if old else None, "visual_required": visual_spec(c)}
        def f(x):
            x["corrections"] = x.get("corrections", []) + [corr]
            x["visual"] = {"state": "AWAITING_CHECK", "required": visual_spec(c), "bound": _binding(s, x, c), "since": _now(), "reclassified": True}
            x["outcome"] = "PROVISIONAL"
            x["next_action"] = f"parent: emulator/device visual check, then `hive work visual {job_id} --receipt FILE`"
            _hist(x, "AWAITING_CHECK", "reclassified: delivered with build/behaviour checks only; the contract's REQUIRED visual result was never filed (" + reason[:160] + ")")
        _mut(s, job_id, f)
        s.set(CORR + job_id, corr)
        return s.get(JOB + job_id)
    j = _with(store_root, go)
    return {"job": {"job_id": job_id, "state": j["state"], "outcome": j["outcome"]}, "skill": _skill_gate(store_root, job_id, release=False, reason=reason)}


# ---------------------------------------------------------------- skill selection + invocation (real transfer): retrieve -> select -> execute_skill (same executor, local model, canonical accounting)
def run_skill(store_root, contract, skill_id=None):
    """Retrieve retained skills for the CURRENT contract, record the selection, and INVOKE the chosen skill's entrypoint through executable_skills.execute_skill (never the normal
    executor path with retrieval ids merely noted). Refused while a job the contract builds on (`after_jobs`, `base_patch.from_job`) is not VERIFIED: an unresolved visual gate means no
    further expensive edit. Persisted receipt: source/skillrun/<operation_key>."""
    es = _lazy("executable_skills")
    if es is None or not hasattr(es, "execute_skill"): raise RuntimeError("executable_skills.execute_skill is not available")
    c = dict(contract); stub = c.pop("_stub_endpoint", None); root = _root(store_root)
    deps = list(c.get("after_jobs") or []) + ([c["base_patch"]["from_job"]] if (c.get("base_patch") or {}).get("from_job") else [])
    for d in dict.fromkeys(deps):
        j = get_job(store_root, d)
        if j["state"] != "DELIVERED" or j.get("outcome") != "VERIFIED":
            raise Blocked(f"job {d} is {j['state']}/{j.get('outcome')}: its required visual result is unresolved, so no further edit is run on top of it",
                          f"file the visual receipt: `hive work visual {d}` shows what it must bind, then `hive work visual {d} --receipt FILE`", "visual-gate")
    op = c.get("operation_key") or "skillrun-" + _sha(_canon(c))[:12]; c["operation_key"] = op
    prev = _with(store_root, lambda s: s.get(SKILLRUN + op))
    if prev and prev.get("result"):
        out = dict(prev, replay=True)
        jid = prev["result"].get("job_id")
        if jid:
            j = get_job(store_root, jid)
            out["job"] = dict(prev.get("job") or {}, state=j["state"], outcome=j.get("outcome"))
            if j.get("outcome") in ("VERIFIED", "FAILED"):
                out["result"] = dict(prev["result"], state=j["outcome"], capture=j.get("capture"))
        return out
    ready = es.retrieve_skills(root, c, limit=3)
    sel = next((r for r in ready if skill_id in (None, r["skill_id"])), None)
    rec = {"op": op, "at": _now(), "stub": bool(stub), "retrieved": [{"skill_id": r["skill_id"], "version": r.get("version"), "score": r.get("score")} for r in ready], "selected": sel["skill_id"] if sel else None}
    _with(store_root, lambda s: s.set(SKILLRUN + op, rec))
    if not sel:
        rec["result"] = {"state": "DECLINED", "route": "normal_executor", "note": "no retained skill is ready for this contract; nothing was run"}
        _with(store_root, lambda s: s.set(SKILLRUN + op, rec)); return rec
    res = es.execute_skill(root, sel["skill_id"], dict(c, **({"_stub_endpoint": stub} if stub else {})))
    rec["result"] = {k: res.get(k) for k in ("state", "job_id", "failure_class", "route", "reason", "capture", "resource_usage")}
    if res.get("job_id"):
        j = get_job(store_root, res["job_id"])
        rec["job"] = {"job_id": j["job_id"], "state": j["state"], "outcome": j.get("outcome"), "skills": j["skills"], "usage": j["usage"], "leases": [v["receipt"].get("lease") for k, v in j["steps"].items() if k.startswith("propose#") and v.get("receipt")]}
    _with(store_root, lambda s: s.set(SKILLRUN + op, rec))
    return rec


# ---------------------------------------------------------------- CLI
def cli(args):
    r, c = args.store, args.work_command
    from . import work_orders as WO
    if c in ("submit", "launch"):
        contract = json.loads(Path(args.contract).read_text(encoding="utf-8-sig"))
        ordered = contract.get("schema") == WO.SCHEMA or "steps" in contract and "goal" in contract
        job = WO.submit(r, contract, getattr(args, "registry", None)) if ordered else submit(r, contract)
        if c == "submit": return job
        from . import supervisor as SV
        try: SV.run(r, max_idle_s=None if args.watch else 0)
        except SV.AlreadyRunning as e: return {"job": job, "worker": str(e), "next_action": "the running supervisor will pick up the queued job"}
        return WO.inspect(r, job["job_id"]) if ordered else inspect(r, job["job_id"])
    if c == "workflows": return WO.workflows(r)
    if c == "recipes": return WO._with(r, WO.C.status)
    if c == "adapter-plan":
        from .adapter_learning import plan
        return plan(r)
    if c == "improve": return WO.C.improve(r, args.job, args.input)
    if c == "recipe-rollback": return WO.C.rollback(r, args.family, args.reason)
    if c == "reuse": return WO.reuse(r, args.name, args.input, args.goal)
    if c in ("run", "status", "inspect", "retry") and getattr(args, "job", None) and args.job.startswith("wo-"):
        if c == "run": return WO.run_job(r, args.job, max_steps=getattr(args, "max_steps", None))
        if c == "retry": return WO.retry(r, args.job, args.reason)
        return WO.inspect(r, args.job)
    if c == "run":
        if args.job: return run_job(r, args.job)
        from . import supervisor as SV
        return {"exit": SV.run(r, once=True)}
    if c == "status":
        if args.job: return {k: v for k, v in inspect(r, args.job).items() if k in ("job_id", "state", "outcome", "blocker", "next_action", "steps", "usage")}
        return {"jobs": list_jobs(r), "work_orders": WO.list_jobs(r), "work_orders_metrics": WO.metrics(r), "compositions": WO._with(r, WO.C.status), "resources": _res_brief(r)}
    if c == "inspect": return inspect(r, args.job)
    if c in ("pause", "resume"):
        from . import supervisor as SV
        return SV.control(r, pause=(c == "pause"))
    if c == "idle":
        from . import supervisor as SV
        return SV.idle(r)
    if c == "rollback": return rollback(r, args.job, args.reason)
    if c == "redeliver": return redeliver(r, args.job, args.reason)
    if c == "retry": return retry(r, args.job, args.reason)
    if c == "reconcile": return reconcile_step(r, args.job, args.step, "accept" if args.accept else "redo")
    if c == "visual":
        if not args.receipt: return visual_state(r, args.job)
        return submit_visual(r, args.job, json.loads(Path(args.receipt).read_text(encoding="utf-8-sig")))
    if c == "reclassify": return reclassify_visual(r, args.job, args.reason, args.by)
    if c == "skill-run":
        try: return run_skill(r, json.loads(Path(args.contract).read_text(encoding="utf-8-sig")), args.skill)
        except Blocked as e: return {"state": "BLOCKED", "kind": e.kind, "reason": str(e), "next_action": e.next_action, "model_calls": 0}
    if c == "resources-migrate": return RL.migrate(imports=args.imports or [])
    if c == "resources": return RL.status(r)
    if c == "disk-release":
        from .disk_admission import confirm_released
        return confirm_released(r, args.reservation, args.authority, args.evidence)
    if c == "authorize-campaign": return RL.authorize_campaign(r, args.authorization_id, args.authority, args.planning_target_s)
    if c == "close-campaign": return RL.close_campaign_authorization(r, args.authorization_id, args.reason)
    if c == "model-lifecycle":
        from .model_dispatch import lifecycle
        return lifecycle(args.operation, source=args.source, target=args.target, context=args.context, parallel=args.parallel,
                         timeout_s=args.timeout_s, operation_key=args.operation_key)
    if c == "model-reconcile":
        from .model_dispatch import reconcile_lifecycle
        return reconcile_lifecycle(args.operation_key, expected_sessions=json.loads(Path(args.expected_sessions).read_text(encoding="utf-8-sig")))
    if c == "validation-window": return RL.open_validation_window(r, args.authorization_id, args.seconds, args.tokens, args.authority)
    if c == "close-validation-window": return RL.close_validation_window(r, args.authorization_id, args.reason)
    if c == "grant": return RL.grant(r, active_s=args.active_s, in_tokens=args.in_tokens, out_tokens=args.out_tokens, authority=args.authority, basis=args.basis)
    if c == "start":
        from . import supervisor as SV
        return {"exit": SV.run(r, once=args.once, max_idle_s=args.max_idle_s)}
    raise ValueError(c)


def _res_brief(r):
    st = RL.status(r)
    return {"amendment": st["amendment"]["id"], "remaining": st["remaining"], "ceilings": st["ceilings"], "live_leases": st["live_leases"], "unknown_leases": st["unknown_leases"]}
