"""P2-8: model budget. Evict an out-of-rotation model to a pointer + scorecard, restore it on demand (hash-verified, timed).

Reuses graduate.pointer_text/parse_pointer (LFS 3-line), model_registry.sha256_file, maintenance._inside, dedup_pack.is_link.
Files written to pointer_dir for model NAME: NAME.pointer (LFS 3 lines; oid = model digest), NAME.pointer.json (name, quantization,
source_url, size, per-file list), NAME.scorecard.json (measured facts passed by the caller).
fetch(entry, dest_file): entry = {rel, size, oid, source}; must write the bytes to dest_file. Injected; never a real download here.
"""
import hashlib, json, os, shutil, time
from pathlib import Path

from . import dedup_pack as dp
from .graduate import parse_pointer, pointer_text
from .maintenance import _inside
from .model_registry import sha256_file


class ModelPointerError(RuntimeError):
    pass


def _files(model):
    """[(rel, abs)] sorted; a single file has rel = its name. Refuses links anywhere inside."""
    model = Path(model)
    if model.is_file():
        return [(model.name, model)]
    out = []
    for d, dirs, names in os.walk(model):
        for n in dirs + names:
            if dp.is_link(os.path.join(d, n)):
                raise ModelPointerError(f"link inside model: {os.path.join(d, n)}")
        out += [(Path(d, n).relative_to(model).as_posix(), Path(d, n)) for n in names]
    return sorted(out)


def _digest(entries):  # one oid for the whole model; for a single file it is the file's own sha256
    if len(entries) == 1:
        return entries[0]["oid"]
    return hashlib.sha256("".join(f"{e['rel']}\0{e['oid']}\n" for e in entries).encode()).hexdigest()


def _check_path(model_path, models_roots, not_managed):
    p = Path(os.path.abspath(model_path))
    if not os.path.lexists(p):
        raise ModelPointerError(f"no such model: {p}")
    if os.path.normcase(os.path.realpath(p)) != os.path.normcase(str(p)) or dp.is_link(p):
        raise ModelPointerError(f"refusing link or path through a link: {p}")
    real = Path(os.path.realpath(p))
    for nm in not_managed:
        nm = Path(os.path.realpath(nm))
        if real == nm or _inside(nm, real):
            raise ModelPointerError(f"refusing: {p} is in a not_managed folder ({nm})")
    if not any(real != r and _inside(Path(os.path.realpath(r)), real) for r in models_roots):
        raise ModelPointerError(f"refusing: {p} is not strictly inside a MODELS root")
    return real


def evict_model(model_path, *, models_roots, not_managed, pointer_dir, source_url, scorecard=None, quantization=None):
    real = _check_path(model_path, models_roots, not_managed)
    entries = []
    for rel, f in _files(real):
        entries.append({"rel": rel, "size": f.stat().st_size, "oid": sha256_file(f)})
    name, oid, size = real.name, _digest(entries), sum(e["size"] for e in entries)
    pd = Path(pointer_dir)
    pd.mkdir(parents=True, exist_ok=True)
    ptr = pd / f"{name}.pointer"
    meta = {"name": name, "quantization": quantization, "source_url": source_url, "size": size, "sha256": oid,
            "is_dir": real.is_dir(), "files": entries}
    ptr.write_text(pointer_text(oid, size), encoding="utf-8", newline="")
    Path(str(ptr) + ".json").write_text(json.dumps(meta, indent=1), encoding="utf-8", newline="\n")
    (pd / f"{name}.scorecard.json").write_text(json.dumps({"name": name, **(scorecard or {})}, indent=1), encoding="utf-8", newline="\n")
    got = _read(ptr)  # re-read before any delete
    if got["sha256"] != oid or got["size"] != size or got["files"] != entries:
        raise ModelPointerError("pointer re-read does not match; nothing deleted")
    shutil.rmtree(real) if real.is_dir() else real.unlink()
    return {"name": name, "pointer": str(ptr), "size": size, "sha256": oid, "freed_bytes": size}


def _read(pointer_path):
    ptr = Path(pointer_path)
    oid, size = parse_pointer(ptr.read_text(encoding="utf-8"))
    meta = json.loads(Path(str(ptr) + ".json").read_text(encoding="utf-8"))
    if meta["sha256"] != oid or meta["size"] != size:
        raise ModelPointerError("pointer and its .json disagree")
    return meta


def restore_model(pointer_path, dest, fetch):
    """Re-download into a .partial sibling, verify every file's size + sha256, then move into place. Mismatch: partial deleted, raise."""
    t0 = time.time()
    meta, dest = _read(pointer_path), Path(dest)
    if dest.exists():
        raise ModelPointerError(f"destination exists: {dest}")
    part = dest.with_name(dest.name + ".partial")
    shutil.rmtree(part, ignore_errors=True)
    try:
        for e in meta["files"]:
            f = part / e["rel"] if meta["is_dir"] else part
            f.parent.mkdir(parents=True, exist_ok=True)
            fetch({**e, "source": meta["source_url"]}, f)
            if not f.is_file() or f.stat().st_size != e["size"] or sha256_file(f) != e["oid"]:
                raise ModelPointerError(f"download of {e['rel']} does not match the pointer's sha256/size")
        if _digest(meta["files"]) != meta["sha256"]:
            raise ModelPointerError("pointer file list does not match its digest")
        os.replace(part, dest)
    except BaseException:
        shutil.rmtree(part, ignore_errors=True) if part.is_dir() else part.unlink(missing_ok=True)
        raise
    return {"event": "model_restore", "name": meta["name"], "sha256": meta["sha256"], "bytes": meta["size"],
            "dest": str(dest), "seconds": round(time.time() - t0, 2), "verified": True}


def run_with_model(pointer_path, dest, fetch, task):
    """W-4: restore if missing, run task(dest), return the restore row (or {restored: False}) plus the task result and total seconds."""
    t0 = time.time()
    row = {"restored": False} if Path(dest).exists() else {**restore_model(pointer_path, dest, fetch), "restored": True}
    return {**row, "result": task(dest), "total_seconds": round(time.time() - t0, 2)}


def plan_model_evictions(models_root_sizes, cap_bytes, rotation):
    """Dry run. models_root_sizes {name_or_path: bytes}; rotation = names/paths to keep. Largest-first among out-of-rotation:
    fewest evictions, so fewest later re-downloads."""
    total = sum(models_root_sizes.values())
    keep = set(rotation)
    plan, freed = [], 0
    for m, s in sorted(models_root_sizes.items(), key=lambda kv: -kv[1]):
        if total - freed <= cap_bytes:
            break
        if m not in keep and os.path.basename(str(m)) not in keep:
            plan.append({"model": m, "size": s})
            freed += s
    return {"total": total, "cap": cap_bytes, "evict": plan, "freed": freed, "under_cap": total - freed <= cap_bytes}
