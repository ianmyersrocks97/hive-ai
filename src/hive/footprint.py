"""Build Path P2-1 `hive footprint` and P2-6 `hive cache cap` (plan 6.1, 6.3).

footprint(config)  sizes per tier (MODELS/CACHE/COLD/HOT/SLACK), per folder, per project, drive free space against the reserve; delta(prev, cur) between two snapshots.
enforce_cap(dir, cap_bytes, apply=False, store=None)  least-recently-used trim of one cache folder; dry run by default.

Config = the parsed budgets.yaml (load_config) plus two optional keys it does not carry yet:
  tiers:    {MODELS: {lmstudio: "D:/LMStudio", hf_cache: {path: "D:/hf-cache", kind: hf}}, CACHE: {...}, COLD: {...}, HOT: {...}}
  projects: {name: path}
caps come from `caps_gib` (bytes override: `caps_bytes`); reserve from `reserve_pct`. Sizes reuse disk_admission (tree_bytes / free_bytes / volume_id).
"""
from __future__ import annotations

import os
import shutil
import time
from datetime import datetime
from pathlib import Path

import yaml

from . import disk_admission as DA
from . import maintenance as M
from .storage import Store

GIB = 1024 ** 3
TIERS = ("MODELS", "CACHE", "COLD", "HOT", "SLACK")
DEFAULT_BUDGETS = Path(__file__).resolve().parents[2] / "build" / "build-path-20261208" / "budgets.yaml"
QUARANTINE = ".hive-quarantine"


def load_config(path=DEFAULT_BUDGETS):
    return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}


# ---------------------------------------------------------------- sizes
def _walk_bytes(path):
    """Unbounded logical size for real caches (disk_admission.tree_bytes is bounded to 10k entries/0.25 s and raises past that). Links are skipped, not followed."""
    total, stack = 0, [str(path)]
    while stack:
        try:
            with os.scandir(stack.pop()) as it:
                for e in it:
                    try:
                        st = e.stat(follow_symlinks=False)
                        if e.is_symlink() or getattr(st, "st_file_attributes", 0) & 0x400: continue
                        if e.is_dir(follow_symlinks=False): stack.append(e.path)
                        elif e.is_file(follow_symlinks=False): total += st.st_size
                    except OSError: pass  # ponytail: unreadable entries count as 0; the report would need a "partial" flag if that matters
        except OSError: pass
    return total


def _size(path, kind=None):
    p = Path(path)
    if kind == "hf":
        try:
            from huggingface_hub import scan_cache_dir  # optional: used only if already installed
            info = scan_cache_dir(p)
            if info.repos: return int(info.size_on_disk)
        except Exception: pass  # not importable / not an HF cache layout (no repos found): plain walk below
    try: return DA.tree_bytes(p)
    except OSError: return _walk_bytes(p) if p.is_dir() and not p.is_symlink() else 0


def _entries(spec):
    """tiers[T] -> {name: (path, kind)}; a value is a path string or {path, kind}."""
    out = {}
    for name, v in (spec or {}).items():
        out[name] = (v["path"], v.get("kind")) if isinstance(v, dict) else (v, None)
    return out


def _drive(path):
    ex = DA._existing(path)
    total, _, free = shutil.disk_usage(ex)
    return DA._label(ex), total, free, DA.volume_id(ex)


# ---------------------------------------------------------------- P2-1
def footprint(config, now=None):
    """Snapshot dict. Keys: at, drives{label:{total,free,free_pct,reserve_bytes,below_reserve}}, tiers{T:{bytes,cap_bytes,over_cap,folders{name:{path,bytes}}}}, projects{name:bytes}, flags[str]."""
    reserve_pct = float(config.get("reserve_pct", 15))
    caps = {t: int(v * GIB) for t, v in (config.get("caps_gib") or {}).items()}
    caps.update({t: int(v) for t, v in (config.get("caps_bytes") or {}).items()})
    tiers, paths = {}, []
    for t in TIERS:
        folders = {}
        for name, (p, kind) in _entries((config.get("tiers") or {}).get(t)).items():
            folders[name] = {"path": str(p), "bytes": _size(p, kind) if Path(p).exists() else 0}
            paths.append(p)
        total = sum(f["bytes"] for f in folders.values())
        cap = caps.get(t)
        tiers[t] = {"bytes": total, "cap_bytes": cap, "over_cap": cap is not None and total > cap, "folders": folders}
    projects = {}
    for name, p in (config.get("projects") or {}).items():
        projects[name] = _size(p) if Path(p).exists() else 0
        paths.append(p)
    drives, seen = {}, set()
    for label in (config.get("drives") or {}): paths.append(label + "/")
    for p in paths:
        label, total, free, vid = _drive(p)
        if vid in seen: continue
        seen.add(vid)
        reserve = int(total * reserve_pct / 100)
        drives[label] = {"total": total, "free": free, "free_pct": round(100 * free / total, 2) if total else 0.0, "reserve_bytes": reserve, "below_reserve": free < reserve}
    flags = [f"drive {l} below the {reserve_pct:g}% reserve: free {d['free'] / GIB:.1f} GiB < {d['reserve_bytes'] / GIB:.1f} GiB" for l, d in drives.items() if d["below_reserve"]]
    flags += [f"tier {t} over its cap: {v['bytes'] / GIB:.2f} GiB > {v['cap_bytes'] / GIB:.2f} GiB" for t, v in tiers.items() if v["over_cap"]]
    return {"kind": "footprint", "at": datetime.fromtimestamp(time.time() if now is None else now).isoformat(timespec="seconds"), "reserve_pct": reserve_pct,
            "drives": drives, "tiers": tiers, "projects": projects, "flags": flags}


def _flat(snap):
    out = {}
    for t, v in snap.get("tiers", {}).items():
        out[f"tier/{t}"] = v["bytes"]
        for n, f in v["folders"].items(): out[f"tier/{t}/{n}"] = f["bytes"]
    for n, b in snap.get("projects", {}).items(): out[f"project/{n}"] = b
    for l, d in snap.get("drives", {}).items(): out[f"drive/{l}/free"] = d["free"]
    return out


def delta(prev, cur):
    """{key: {before, after, delta}} for every size that changed (a key missing on one side counts as 0)."""
    a, b = _flat(prev), _flat(cur)
    return {k: {"before": a.get(k, 0), "after": b.get(k, 0), "delta": b.get(k, 0) - a.get(k, 0)} for k in sorted(set(a) | set(b)) if a.get(k, 0) != b.get(k, 0)}


# ---------------------------------------------------------------- P2-6
def _last_used(st):
    return max(st.st_atime, st.st_mtime)  # atime can be stale/disabled on NTFS; a file is never less recently used than its last write


def _files(base):
    """(path, size, last_used) for regular, non-link files that resolve inside base, skipping the quarantine folder."""
    out, stack, q = [], [base], base / QUARANTINE
    while stack:
        with os.scandir(stack.pop()) as it:
            for e in it:
                p = Path(e.path)
                st = e.stat(follow_symlinks=False)
                if e.is_symlink() or getattr(st, "st_file_attributes", 0) & 0x400 or p == q: continue
                if e.is_dir(follow_symlinks=False): stack.append(p)
                elif e.is_file(follow_symlinks=False) and M._inside(base, p): out.append((p, st.st_size, _last_used(st)))
    return out


def enforce_cap(dir, cap_bytes, apply=False, store=None, quarantine=False, now=None):
    """Trim `dir` to cap_bytes, least-recently-used file first. Dry run unless apply=True; apply refuses (deletes nothing) while `store` has work in flight (maintenance._active_work)
    or when no store is given (cannot prove quiet). Only regular non-link files inside `dir` are ever touched. quarantine=True moves victims to dir/.hive-quarantine/<stamp>/ (reversible,
    purged after maintenance.QUARANTINE_KEEP_S, not counted against the cap) instead of deleting; default deletes, since a cache is disposable and the point is free space.
    Returns {status, cap_bytes, before_bytes, after_bytes, victims:[{path,bytes}], blocked_by}."""
    base, now = Path(dir).resolve(), time.time() if now is None else now
    if not base.is_dir() or base.is_symlink(): raise ValueError(f"not a cache directory: {dir}")
    files = sorted(_files(base), key=lambda f: (f[2], str(f[0])))
    before = sum(f[1] for f in files)
    victims, left = [], before
    for p, n, _ in files:
        if left <= cap_bytes: break
        victims.append((p, n)); left -= n
    res = {"kind": "cache_cap", "dir": str(base), "cap_bytes": cap_bytes, "before_bytes": before, "after_bytes": before if not apply else left,
           "victims": [{"path": p.relative_to(base).as_posix(), "bytes": n} for p, n in victims], "blocked_by": [], "status": "DRY_RUN" if not apply else "APPLIED"}
    if not apply or not victims and not (base / QUARANTINE).is_dir(): return res
    if store is None: blocked = ["no store given: cannot prove no work is in flight"]
    else:
        s = Store(store)
        try: blocked = M._active_work(s)
        finally: s.close()
    if blocked:
        return res | {"status": "REFUSED_ACTIVE_WORK", "blocked_by": blocked, "after_bytes": before}
    qroot, stamp = base / QUARANTINE, datetime.fromtimestamp(now).strftime("%Y%m%dT%H%M%S")
    for p, _ in victims:
        if quarantine:
            dest = qroot / stamp / p.relative_to(base)
            dest.parent.mkdir(parents=True, exist_ok=True)
            os.replace(p, dest)
        else: p.unlink()
    if qroot.is_dir() and not qroot.is_symlink():  # purge quarantine older than the cleanup_dev window, by the stamp in its name
        for d in sorted(qroot.iterdir()):
            ts = M._stamp_ts(d.name)
            if ts is not None and d.is_dir() and not d.is_symlink() and now - ts > M.QUARANTINE_KEEP_S: shutil.rmtree(d)
    return res
