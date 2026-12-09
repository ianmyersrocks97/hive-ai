"""P2-7 research/ collection cap and P2-10 COLD cap policy (build path §6.2, §6.3, W-6/W-9). Reuses task_budget (diagnosis shape), graduate (LFS pointer
rules, archive manifest check), footprint (_walk_bytes, GIB). Nothing here deletes an archive outright: COLD over cap moves the oldest archive off-machine
(hash-verified first) or parks and asks the founder (PHASE0: no external drive today)."""
import json, shutil, time
from datetime import datetime
from pathlib import Path

from . import task_budget as TB
from .footprint import _walk_bytes
from .graduate import ArchiveCorrupt, _check_manifest
from .model_registry import sha256_file

ASK_FOUNDER = ("COLD is over its cap and no off-machine destination is configured (no external drive today, PHASE0). Nothing was deleted or moved. "
               "Founder: attach a drive or name a folder and set offmachine_dir, or raise the COLD cap in budgets.yaml, then re-run.")


# ---------------------------------------------------------------- P2-7
def check_research(project_dir, cap_bytes, diagnosis_root=None):
    """Over cap -> {"decision": "park", ...} with a diagnosis.json written (task_budget.write_diagnosis, limit disk_bytes); else {"decision": "ok", ...}."""
    proj = Path(project_dir)
    used = _walk_bytes(proj / "research")
    if used <= cap_bytes:
        return {"decision": "ok", "measured": used, "allowed": cap_bytes}
    job = {"job_id": f"research-cap-{proj.name}", "goal": f"collect research for {proj.name}", "steps": []}
    breach = {"limit": "disk_bytes", "measured": used, "allowed": cap_bytes,
              "note": "research/ is over its collection cap; graduate the project (raw files with a known source become pointers, the rest stay archived) or raise the cap"}
    root = diagnosis_root or proj.parent
    reason = TB.write_diagnosis(root, job, breach)
    return {"decision": "park", "measured": used, "allowed": cap_bytes, "reason": reason,
            "diagnosis_path": str(Path(root).resolve() / "output" / "workorders" / job["job_id"] / "diagnosis.json")}


def research_to_pointers(project_dir, sources):
    """sources {relpath: {url, fetched_at}} (relpath from the project or from research/). Returns
    {"pointers": {rel: url}  -> pass as graduate(pointers=...) unchanged,
     "provenance": {rel: {url, fetched_at, sha256, size}}  -> record in the recipe/ledger,
     "archived": [rel...]  -> research files with no known origin: they stay in the archived column (never dropped)}."""
    proj = Path(project_dir)
    known = {}
    for rel, meta in (sources or {}).items():
        rel = rel.replace("\\", "/").lstrip("/")
        if not (proj / rel).is_file() and (proj / "research" / rel).is_file():
            rel = f"research/{rel}"
        if (proj / rel).is_file() and meta and meta.get("url"):
            known[rel] = meta
    pointers, prov, archived = {}, {}, []
    for p in sorted((proj / "research").rglob("*")) if (proj / "research").is_dir() else []:
        if not p.is_file() or p.is_symlink():
            continue
        rel = p.relative_to(proj).as_posix()
        if rel in known:
            m = known[rel]
            pointers[rel] = m["url"]
            prov[rel] = {"url": m["url"], "fetched_at": m.get("fetched_at"), "sha256": sha256_file(p), "size": p.stat().st_size}
        else:
            archived.append(rel)
    return {"pointers": pointers, "provenance": prov, "archived": archived}


# ---------------------------------------------------------------- P2-10
def _archives(cold):
    """Archive folders only: direct children holding manifest.json AND result.json. Anything else (LIBRARY, loose files) is never touched."""
    out = []
    for d in Path(cold).iterdir() if Path(cold).is_dir() else []:
        if d.is_dir() and not d.is_symlink() and (d / "manifest.json").is_file() and (d / "result.json").is_file():
            out.append((_archive_time(d), d))
    return [d for _, d in sorted(out, key=lambda t: (t[0], t[1].name))]


def _archive_time(d):
    try:
        return datetime.strptime(json.loads((d / "manifest.json").read_text(encoding="utf-8"))["created"], "%Y-%m-%dT%H:%M:%S").timestamp()
    except (OSError, ValueError, KeyError):
        return d.stat().st_mtime


def enforce_cold_cap(cold_root, cap_bytes, offmachine_dir=None):
    """Returns {"decision": "ok"|"moved"|"park", "moved": [names], "measured", "allowed", "message"}. Move = copy, verify the copy against its manifest
    (graduate._check_manifest + manifest.json sha256), only then remove the local copy. Oldest archive first, until under the cap."""
    cold = Path(cold_root)
    used = _walk_bytes(cold)
    res = {"decision": "ok", "moved": [], "measured": used, "allowed": cap_bytes}
    if used <= cap_bytes:
        return res
    if not offmachine_dir:
        return {**res, "decision": "park", "message": ASK_FOUNDER}
    off = Path(offmachine_dir)
    off.mkdir(parents=True, exist_ok=True)
    for d in _archives(cold):
        if used <= cap_bytes:
            break
        dest, size = off / d.name, _walk_bytes(d)
        if dest.exists():
            return {**res, "decision": "park", "measured": used, "message": f"off-machine already has {dest}; refusing to overwrite. Nothing deleted. Founder: clear or rename it."}
        try:
            shutil.copytree(d, dest)
            _check_manifest(dest)
            if sha256_file(dest / "manifest.json") != sha256_file(d / "manifest.json"):
                raise ArchiveCorrupt("manifest.json differs after the move")
        except (OSError, ArchiveCorrupt) as e:
            shutil.rmtree(dest, ignore_errors=True)
            return {**res, "decision": "park", "measured": used, "message": f"moving {d.name} off-machine failed verification ({e}); local copy kept, nothing deleted. Founder: check the destination drive."}
        shutil.rmtree(d)
        used -= size
        res["moved"].append(d.name)
    res.update(decision="moved" if used <= cap_bytes else "park", measured=used)
    if res["decision"] == "park":
        res["message"] = f"COLD still over cap after moving every archive ({res['moved']}); remaining content is not an archive. Founder: raise the cap or review COLD."
    return res
