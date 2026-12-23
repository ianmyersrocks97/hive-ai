"""The local model team (configs/model_dispatch.json "roster"): who is in it, which role a job needs, and which member does it.

A member is READY when its file pins check out, its roster approval is active and bound by sha256, and one load-and-answer check passed
(`python -m hive.roster check <id> --live`, run by the overseer; the receipt is kept beside the GPU swap state). The incumbent default is already
running and needs neither. Nothing here compares models or reads a score.

  python -m hive.roster status                 read-only table
  python -m hive.roster check <id> [--live]    without --live: only what is missing, nothing is loaded
  python -m hive.roster run <task type> <job.json>   one picture, video, music, speech, OCR, 3D, vision or rerank job on the member the roster picks"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

from . import m2_model as M
from . import model_dispatch as MD

ROOT = Path(__file__).resolve().parents[2]
_ADAPTER = re.compile(r"^scaffold(\.[a-z0-9_]+)+$")   # a HexGenieOS module with the start|stop|status contract
CHAT_ROLES_EXCLUDED = ("embed", "vision", "design", "image", "video", "music", "speech", "ocr", "mesh", "rerank")   # never picked for a plain chat request
ONE_SHOT = ("wan2gp", "triposr", "tesseract", "transformers-cpu")   # engines that run one job as a process: they have no endpoint


def block(cfg=None):
    return MD.load(cfg).get("roster") or {}


def entry(model_id, cfg=None):
    """The roster entry merged over its backends.list pins (roster fields win), or None."""
    cfg = MD.load(cfg)
    r = (cfg.get("roster") or {}).get("models", {}).get(model_id)
    if r is None:
        return None
    base = next((e for e in cfg["backends"]["list"] if e["id"] == model_id), {})
    out = dict(base, **r, id=model_id)
    if r.get("incumbent"):  # the default's pins live in the M2 policy, which approvals already bind
        from . import m2_workflow as W
        out = dict(W.load_policy()["model"], **out)
    return out


def ids(cfg=None):
    return list(block(cfg).get("models", {}))


def joined(model_id, cfg=None):
    """True once the roster approval of this member has a bound sha256: only then does the team treat it differently."""
    e = block(cfg).get("models", {}).get(model_id) or {}
    if "approval_sha256" in e:
        return bool(e["approval_sha256"])
    return any(b["id"] == model_id and b.get("approval_sha256") for b in MD.load(cfg)["backends"]["list"]) if e else False


def is_swap(model_id, cfg=None):
    """True for a joined member that needs the card to itself (hive.gpu_swap loads it and puts the everyday model back)."""
    return (block(cfg).get("models", {}).get(model_id) or {}).get("placement") == "swap" and joined(model_id, cfg)


def receipt_path(model_id, cfg=None):
    from . import gpu_swap
    return gpu_swap.state_dir(cfg) / "checks" / (re.sub(r"[^A-Za-z0-9._-]", "_", model_id) + ".json")


def _approval_problems(e):
    path = e.get("approval_path")
    if not (path and e.get("approval_sha256")):
        return ["approval not activated"]
    try:
        raw = (ROOT / path).read_bytes()
        a = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError) as exc:
        return [f"approval file unreadable ({type(exc).__name__})"]
    bad = []
    if hashlib.sha256(raw).hexdigest() != e["approval_sha256"]:
        bad.append("approval file differs from the bound sha256")
    for key, want in (("status", "active"), ("model_id", e["id"]), ("model_file_sha256", e.get("sha256")), ("endpoint", e.get("endpoint"))):
        if a.get(key) != want:
            bad.append(f"approval {key}")
    return bad


def problems(model_id, cfg=None, check=True):
    """Everything that keeps `model_id` out of the team (empty = ready). check=False: pins and approval only (what the load check itself needs)."""
    cfg = MD.load(cfg)
    e = entry(model_id, cfg)
    if e is None:
        return ["not in the roster"]
    if e.get("incumbent"):
        return []
    bad = [e["blocked"]] if e.get("blocked") else []
    for f in [e, *e.get("extra_files", [])]:
        if not (f.get("file") and f.get("sha256") and f.get("bytes")):
            bad.append("pins missing (file, bytes, sha256)")
            continue
        try:
            if os.path.getsize(f["file"]) != f["bytes"]:
                bad.append(f"file size differs from the pin: {Path(f['file']).name}")
        except OSError:
            bad.append(f"file missing: {Path(f['file']).name}")
    one_shot = e.get("engine") in ONE_SHOT and e.get("runner") and e.get("endpoint") is None
    if not one_shot and not re.match(r"^http://(127\.0\.0\.1|localhost|\[::1\]):\d+/", str(e.get("endpoint"))):
        bad.append("endpoint is not loopback")
    if any(e.get(k) and not _ADAPTER.match(e[k]) for k in ("adapter", "runner")):
        bad.append("adapter is not a HexGenieOS module")
    bad += _approval_problems(e)
    if not bad and any(b["id"] == model_id for b in cfg["backends"]["list"]):  # the chat client's own gate must pass too
        from . import discovery as D
        try:
            bad += [f"client approval: {x}" for x in M.approval_problems(None, M.apply_backend(D.pol(), model_id, cfg))]
        except (M.Refused, M.Invalidated) as exc:
            bad.append(str(exc)[:160])
    if check and not bad:
        try:
            got = json.loads(receipt_path(model_id, cfg).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            got = {}
        if not (got.get("ok") is True and got.get("sha256") == e["sha256"] and got.get("approval_sha256") == e["approval_sha256"]):
            bad.append("load check not passed")
    return bad


def ready(model_id, cfg=None):
    return not problems(model_id, cfg)


def ready_ids(cfg=None):
    return [i for i in ids(cfg) if ready(i, cfg)]


def joined_ids(cfg=None):
    """Ready members other than the incumbent: these need no measured score. The default keeps whatever rule it already had."""
    return [i for i in ready_ids(cfg) if not entry(i, cfg).get("incumbent")]


# ---------------------------------------------------------------- routing
def classify(job, cfg=None):
    """(role, why). `job` = {role?, task_type?, input_tokens?, needs_vision?, needs_embeddings?}. A declared role wins; then the config rules in order."""
    r = block(cfg)
    if job.get("role") in r.get("roles", {}):
        return job["role"], "declared by the job"
    for rule in r.get("rules", []):
        if rule.get("needs") and job.get("needs_" + rule["needs"]):
            return rule["role"], f"needs {rule['needs']}"
        if job.get("task_type") in rule.get("task_types", ()):
            return rule["role"], f"task type {job['task_type']}"
        over = rule.get("over_input_tokens")
        if over and (job.get("input_tokens") or 0) > over:
            return rule["role"], f"input of ~{job['input_tokens']} tokens is over {over}"
    return r.get("default_role"), "nothing special: everyday work"


def chain(job, cfg=None, usable=None):
    """{"role", "why", "chain": [ids that can do it, best first], "skipped": [{"backend", "missing"}]}. `usable` limits to ids the caller can call."""
    cfg = MD.load(cfg)
    role, why = classify(job, cfg)
    out, skipped = [], []
    for i in block(cfg).get("roles", {}).get(role, []):
        bad = problems(i, cfg)
        e = entry(i, cfg) or {}
        need = (job.get("input_tokens") or 0) + (job.get("output_tokens") or 0)
        if not bad and need and e.get("context") and need > e["context"]:
            bad = [f"job of ~{need} tokens does not fit context {e['context']}"]
        if not bad and usable is not None and i not in usable:
            bad = ["not usable by this caller"]
        if bad:
            skipped.append({"backend": i, "missing": bad})
        else:
            out.append(i)
    return {"role": role, "why": why, "chain": out, "skipped": skipped}


def fits_beside(model_id, cfg=None):
    """Whether this member may be loaded next to the everyday model, by the recorded memory numbers."""
    cfg = MD.load(cfg)
    r, e = block(cfg), entry(model_id, cfg)
    everyday = entry(cfg["backends"]["default"], cfg)
    return bool(e and everyday and e.get("placement") == "beside" and e.get("gpu_mib") and everyday.get("gpu_mib")
                and e["gpu_mib"] + everyday["gpu_mib"] + r["card_margin_mib"] <= r["card_mib"])


def status(cfg=None):
    """Read-only rows: [{"id", "role", "description", "engine", "state": "ready"|"running"|"not_ready", "missing": [...]}]."""
    from . import gpu_swap
    cfg = MD.load(cfg)
    swapped = gpu_swap.running(cfg)
    rows = []
    for i in ids(cfg):
        e, bad = entry(i, cfg), problems(i, cfg)
        up = i == swapped or (swapped is None and bool(e.get("incumbent")))
        rows.append({"id": i, "role": e["role"], "description": e["description"], "engine": e["engine"],
                     "state": "running" if up else "not_ready" if bad else "ready", "missing": bad})
    return rows


# ---------------------------------------------------------------- per-request limits and labelled HIVE jobs
def everyday_limits():
    from . import resource_leases as RL
    return RL.ROLE_IN, RL.ROLE_OUT


def limits(model_id, cfg=None):
    """(max_in, max_out) tokens of ONE request. Everybody has the runtime role caps. Only an approved swap member whose roster entry declares
    max_in/max_out gets those instead (its server reports the real context, which resource_leases checks again before every send)."""
    cfg = MD.load(cfg)
    e = block(cfg).get("models", {}).get(model_id) or {}
    want = (e.get("max_in"), e.get("max_out"))
    if want == (None, None) or e.get("engine") not in ("basalt", "lmstudio") or not is_swap(model_id, cfg):
        return everyday_limits()
    context = (entry(model_id, cfg) or {}).get("context")
    if any(type(v) is not int or v < 1 for v in (*want, context)) or sum(want) > context or problems(model_id, cfg, check=False):
        return everyday_limits()
    return want


# job source -> what that caller already knows about its own work. `no_swap`: the job has a short deadline or a resident-only rule, so it never moves the card.
LABELS = {
    "source_edit": {"task_type": "code-edit"},          # a bounded edit of named regions
    "source_edit_large": {"task_type": "big-code"},     # the same, but its packet or reply is over the everyday caps
    "discovery": {"task_type": "small-code"},           # write one small function
    "composition": {"role": "medium", "no_swap": True},   # proposer/checker step of a work order, at most 120 s
    "learning": {"role": "medium"},                     # smallest repair of a skill record, ranking of code hunks
    "side_task": {"role": "medium", "no_swap": True},     # read-only question beside running work: resident model only
}


def labelled(source, input_tokens=None, output_tokens=None, **extra):
    """The routing job of a HIVE caller."""
    return dict(LABELS[source], source=source, input_tokens=input_tokens, output_tokens=output_tokens, **extra)


def everyday_can(job, cfg=None):
    """Whether the everyday model may take this job: the role caps, or for a resident-context job the context LM Studio really runs it at."""
    i, o = job.get("input_tokens") or 0, job.get("output_tokens") or 0
    if job.get("resident_context"):
        e = entry(MD.load(cfg)["backends"]["default"], cfg) or {}
        return i + o <= (e.get("live_context") or e.get("context") or sum(everyday_limits()))
    return i <= everyday_limits()[0] and o <= everyday_limits()[1]


def route(job, cfg=None):
    """Which member a labelled HIVE job goes to: {"backend", "role", "why", "reason"}. backend None = the everyday model by the caller's unchanged path.
    A swap costs a load plus the everyday model's absence, so a member that needs the card is used only when (first match)
      already_loaded            it is on the card now
      everyday_cannot           the everyday model cannot take the job within its limits
      worth_a_swap              the job's input + output tokens reach that member's `min_swap_tokens`
    otherwise the everyday model does it. Work that nobody in the role can hold goes to the large role."""
    from . import gpu_swap
    cfg = MD.load(cfg)
    i, o = job.get("input_tokens") or 0, job.get("output_tokens") or 0
    everyday, can = cfg["backends"]["default"], everyday_can(job, cfg)

    def fits(model_id):
        if model_id == everyday:
            return can
        top = limits(model_id, cfg)
        return i <= top[0] and o <= top[1]

    team = chain(job, cfg)
    out = {"backend": None, "role": team["role"], "why": team["why"]}
    if job.get("no_swap"):
        return dict(out, reason="this job never moves the card")
    able = [m for m in team["chain"] if fits(m)]
    if not able and not can:
        able = [m for m in chain(dict(job, role="large"), cfg)["chain"] if fits(m)]
    if not able or able[0] == everyday:
        return dict(out, reason="everyday_model" if able else "nobody_fits")
    pick = able[0]
    least = (entry(pick, cfg) or {}).get("min_swap_tokens")
    if not is_swap(pick, cfg) or gpu_swap.running(cfg) == pick:
        reason = "already_loaded"
    elif not can:
        reason = "everyday_cannot"
    elif least and i + o >= least:
        reason = "worth_a_swap"
    else:
        return dict(out, reason="too_small_for_a_swap", preferred=pick)
    return dict(out, backend=pick, reason=reason)


# ---------------------------------------------------------------- media jobs
def _run(model_id, work, cfg):
    """One `runner` job. A member that needs the card gets it through the same swap session as every other member; the others run on the CPU beside it."""
    from . import gpu_swap
    if entry(model_id, cfg)["placement"] != "swap":
        return gpu_swap.run_job(model_id, work, cfg)
    with gpu_swap.session(model_id, cfg):   # ponytail: the job is validated by the lane after the load; a bad one costs a load
        if gpu_swap.borrowed(cfg):
            raise M.Refused(f"{model_id} was started by someone else: unload it first")
        return gpu_swap.run_job(model_id, work, cfg)


def run(job, work, cfg=None):
    """Do `work` (the engine's own job fields, e.g. {"prompt": ...}) for a job like {"task_type": "image-generate"} on the first ready member of its role.
    Returns {"engine", "output": file, "ai_generated", "load_s", "run_s"}."""
    cfg = MD.load(cfg)
    team = chain(job, cfg)
    pick = next((i for i in team["chain"] if team["role"] in CHAT_ROLES_EXCLUDED and entry(i, cfg).get("runner")), None)   # some of them also chat
    if pick is None:
        raise M.Refused(f"nobody can do this {team['role']} job: {team['skipped'] or 'it is not a media job'}")
    return _run(pick, work, cfg)


# ---------------------------------------------------------------- the load check (overseer only)
def _embed_once(e):
    req = urllib.request.Request(e["endpoint"].rstrip("/") + "/embeddings", data=json.dumps({"model": e["id"], "input": "ready"}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    reply = json.loads(M._local_response(req, 120))
    if not reply["data"][0]["embedding"]:
        raise RuntimeError("empty embedding")


def check(model_id, cfg=None):
    """Load the member, prove it answers, write the receipt, give the everyday model back. The adapter's `start` asks for one real completion."""
    from . import gpu_swap
    cfg = MD.load(cfg)
    bad = problems(model_id, cfg, check=False)
    if bad:
        raise M.Refused(f"{model_id}: {'; '.join(bad)}")
    e = entry(model_id, cfg)
    if e.get("incumbent"):
        return "the everyday model needs no check"
    for f in [e, *e.get("extra_files", [])]:
        if M.weight_sha(f["file"]) != f["sha256"]:
            raise M.Refused(f"{model_id}: sha256 differs from the pin: {f['file']}")
    if e.get("runner"):   # these engines load inside the job, so only a real small job proves them
        made = Path(_run(model_id, e["check_job"], cfg)["output"])
        want = e.get("check_expect")
        if want and want not in made.read_text(encoding="utf-8", errors="replace"):
            raise M.Refused(f"{model_id} answered without {want!r}: {made}")
    elif e["placement"] == "beside":
        with gpu_swap.beside(model_id, cfg):
            _embed_once(e)
    else:
        with gpu_swap.session(model_id, cfg):   # raises unless the adapter reports it up and healthy
            if gpu_swap.borrowed(cfg):   # loaded by hand: the adapter never asked it anything
                raise M.Refused(f"{model_id} was already loaded by someone else: unload it, then check again")
    path = receipt_path(model_id, cfg)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"id": model_id, "ok": True, "sha256": e["sha256"], "approval_sha256": e["approval_sha256"],
                                "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}) + "\n", encoding="utf-8")
    return f"{model_id}: loaded and answered; receipt {path}"


def main(argv=None):
    a = sys.argv[1:] if argv is None else argv
    if a == ["status"]:
        for r in status():
            print(f"{r['role']:7} {r['id']:40} {r['state']:9} {'; '.join(r['missing'])}")
        return 0
    if len(a) >= 2 and a[0] == "check":
        if "--live" not in a:
            print(f"{a[1]}: missing before a live check: {problems(a[1], check=False) or 'nothing'} (nothing was loaded)")
            return 0
        print(check(a[1]))
        return 0
    if len(a) == 3 and a[0] == "run":
        if Path(a[2]).stat().st_size > 100000:   # this check was written by flint-v1.1, its first job for the hive
            print(f"{a[2]}: job file exceeds 100000 bytes", file=sys.stderr)
            return 1
        print(json.dumps(run({"task_type": a[1]}, json.loads(Path(a[2]).read_text(encoding="utf-8")))))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
