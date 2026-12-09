"""`hive graduate PROJECT` / `hive rehydrate ARCHIVE DEST` (build path §6.4, P2-3, P2-4).

Ten resumable steps, state in a JSON file written after every step (re-run = continue from the last completed step):
  1 precondition  2 distill (hook)  3 recipe  4 archive  5 verify  6 de-index (hook)  7 evict  8 footprint  9 retention probe (hook)  10 ledger row
HARD RULE: nothing is deleted before step 5 passes; step 7 re-checks the archive hashes immediately before deleting. A failed step 5 drops steps 4+5 so the archive is rebuilt.

Archive layout, <archive_root>/<name>/: pack/ (dedup_pack pack.bin + index.json), git.tar.gz (every .git dir; dedup_pack skips them), pointers/<rel> (Git LFS 3-line
pointer files), recipe.json, manifest.json (sha256 of every file above + pointer sources), result.json (ledger-style row).
Hooks owned by other lanes take a callback and default to a no-op: distill (L8 card + lint), deindex (L8), probe (needs a model), trim_cache (L7), unload_models, busy (supervisor work in flight).
"""
import contextlib, fnmatch, hashlib, io, json, os, shutil, stat, subprocess, tarfile, tempfile, time, zlib
from pathlib import Path

from . import dedup_pack as dp
from .disk_admission import tree_bytes
from .maintenance import _inside
from .model_registry import sha256_file

STEPS = ("precondition", "distill", "recipe", "archive", "verify", "deindex", "evict", "footprint", "probe", "ledger")
# Rebuildable column (§6.2). Deliberately NOT "build"/"dist": a final release build is archived, not deleted. Callers add patterns (name or rel-path globs).
DELETE_DEFAULT = ("node_modules", "__pycache__", ".gradle", ".pytest_cache", "*.pyc", "*.tmp")
LFS_HEAD = "version https://git-lfs.github.com/spec/v1"


class GraduationError(RuntimeError):
    pass


class ArchiveCorrupt(RuntimeError):
    pass


# ---------------------------------------------------------------- small helpers
def _save(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, sort_keys=True), encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def _quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **k)


def _du(path):
    """Plain logical size incl. .git, links not followed (tree_bytes is a bounded admission probe and raises on big trees)."""
    n = 0
    for d, dirs, files in os.walk(path):
        dirs[:] = [x for x in dirs if not dp.is_link(os.path.join(d, x))]
        n += sum(os.path.getsize(os.path.join(d, f)) for f in files if not dp.is_link(os.path.join(d, f)))
    return n


def pointer_text(oid, size):
    return f"{LFS_HEAD}\noid sha256:{oid}\nsize {size}\n"


def parse_pointer(text):
    lines = text.splitlines()
    if len(lines) != 3 or lines[0] != LFS_HEAD or not lines[1].startswith("oid sha256:") or not lines[2].startswith("size "):
        raise ValueError("not a Git LFS pointer")
    return lines[1][len("oid sha256:"):], int(lines[2][5:])


def _gone(rel, patterns):
    return any(fnmatch.fnmatch(part, pat) for pat in patterns for part in rel.split("/")) or any(fnmatch.fnmatch(rel, pat) for pat in patterns)


def _rm_readonly(func, path, _exc):  # .git object files are read-only on Windows
    os.chmod(path, stat.S_IWRITE)
    func(path)


def _tree_names(root, arc):
    out = [arc]
    for d, dirs, files in os.walk(root):
        out += [f"{arc}/{os.path.relpath(os.path.join(d, x), root)}".replace(os.sep, "/") for x in dirs + files]
    return out


def _classify(proj, patterns, pointer_rels):
    """Sort the project into the §6.2 columns: delete (rebuildable, sized), pointer (re-downloadable), git dirs, archived (everything else)."""
    out = {"delete": [], "pointer": sorted(pointer_rels), "git": [], "archived_files": 0, "archived_bytes": 0}
    for d, dirs, files in os.walk(proj):
        rel_d = os.path.relpath(d, proj).replace(os.sep, "/")
        rel = lambda x: x if rel_d == "." else f"{rel_d}/{x}"
        keep = []
        for x in sorted(dirs):
            p = os.path.join(d, x)
            if dp.is_link(p):
                continue
            if x == ".git":
                out["git"].append(rel(x))
            elif _gone(rel(x), patterns):
                out["delete"].append((rel(x), _du(p)))
            else:
                keep.append(x)
        dirs[:] = keep
        for f in files:
            p = os.path.join(d, f)
            if dp.is_link(p) or f == ".git":
                continue
            if rel(f) in pointer_rels:
                continue
            if _gone(rel(f), patterns):
                out["delete"].append((rel(f), os.path.getsize(p)))
            else:
                out["archived_files"] += 1
                out["archived_bytes"] += os.path.getsize(p)
    return out


def _manifest_files(arch):
    """{relpath: sha256} of everything the manifest vouches for."""
    skip = {"manifest.json", "result.json"}
    out = {}
    for p in sorted(Path(arch).rglob("*")):
        rel = p.relative_to(arch).as_posix()
        if p.is_file() and rel not in skip and not rel.endswith(".tmp"):
            out[rel] = sha256_file(p)
    return out


def _check_manifest(arch):
    arch = Path(arch)
    try:
        man = json.loads((arch / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ArchiveCorrupt(f"manifest unreadable: {e}")
    have = _manifest_files(arch)
    for rel, sha in man["files"].items():
        if have.get(rel) != sha:
            raise ArchiveCorrupt(f"archive file {rel} is missing or its sha256 changed")
    for rel in have:
        if rel not in man["files"]:
            raise ArchiveCorrupt(f"archive has an unlisted file {rel}")
    return man


# ---------------------------------------------------------------- rehydrate (P2-4) and the shared restore used by graduate step 5
def _run(argv, cwd, timeout):
    t = time.time()
    try:
        r = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return {"argv": argv, "passed": r.returncode == 0, "returncode": r.returncode, "seconds": round(time.time() - t, 2), "tail": (r.stdout + r.stderr)[-500:]}
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"argv": argv, "passed": False, "returncode": None, "seconds": round(time.time() - t, 2), "tail": f"{type(e).__name__}: {e}"}


def _materialize(arch, dest, fetch, run_smoke=True, timeout=900):
    arch, dest = Path(arch), Path(dest)
    t0 = time.time()
    man = _check_manifest(arch)
    pack = str(arch / "pack")
    try:
        idx = dp.verify_blobs(pack)
        _quiet(dp.restore, pack, str(dest))
        for rel, sha, _size, _mt in idx["files"]:
            if sha256_file(dest / rel) != sha:
                raise ValueError(f"restored file {rel} does not match its hash")
    except (ValueError, OSError, zlib.error) as e:
        raise ArchiveCorrupt(str(e))
    for rel, text in idx.get("gitPointers", []):  # worktree .git files: dedup_pack records but does not restore them
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        (dest / rel).write_text(text, encoding="utf-8", newline="")
    if (arch / "git.tar.gz").exists():
        with tarfile.open(arch / "git.tar.gz") as t:
            t.extractall(dest, filter="data")
    resolved, failed = 0, []
    for e in man["pointers"]:
        try:
            parse_pointer((arch / "pointers" / e["path"]).read_text(encoding="utf-8"))
            if fetch is None:
                raise LookupError("no fetch function supplied")
            data = fetch(dict(e))
            if len(data) != e["size"] or hashlib.sha256(data).hexdigest() != e["oid"]:
                raise ValueError("downloaded bytes do not match the pointer's sha256/size")
            (dest / e["path"]).parent.mkdir(parents=True, exist_ok=True)
            (dest / e["path"]).write_bytes(data)
            resolved += 1
        except Exception as ex:  # W-8: log the failure, keep going; that item should be archived instead from then on
            failed.append({"path": e["path"], "source": e["source"], "error": f"{type(ex).__name__}: {ex}"})
    recipe = json.loads((arch / "recipe.json").read_text(encoding="utf-8"))
    rebuild = [_run(c, dest, timeout) for c in recipe.get("rebuild", [])]
    smoke = None
    if run_smoke and recipe.get("smoke") and not failed and all(r["passed"] for r in rebuild):
        smoke = _run(recipe["smoke"], dest, timeout)
    ok = not failed and all(r["passed"] for r in rebuild) and (smoke["passed"] if smoke else not (run_smoke and recipe.get("smoke")))
    return {"ok": ok, "dest": str(dest), "files": len(idx["files"]), "pointers_resolved": resolved, "pointers_failed": failed,
            "rebuild": rebuild, "smoke": smoke, "seconds": round(time.time() - t0, 2)}


def rehydrate(archive_dir, dest, fetch=None, run_smoke=True, timeout=900):
    """Restore a graduated project from its archive into an empty DEST: verify every hash, resolve pointers through
    fetch(entry) -> bytes (entry = {path, source, oid, size}; bytes must match the pointer's sha256/size), run the recipe's rebuild commands then its smoke command.
    Raises ArchiveCorrupt if the archive does not match its manifest; pointer/rebuild/smoke failures are reported (ok False), not raised."""
    dest = Path(dest)
    if dest.exists() and any(dest.iterdir()):
        raise ValueError(f"rehydrate destination {dest} is not empty")
    dest.mkdir(parents=True, exist_ok=True)
    return _materialize(archive_dir, dest, fetch, run_smoke, timeout)


# ---------------------------------------------------------------- graduate (P2-3)
def graduate(project_dir, archive_root, state_file, *, hot_roots=None, protected=(), receipt=None, recipe=None, pointers=None, delete=DELETE_DEFAULT,
             family="", name=None, footprint_root=None, baseline_bytes=None, measure=tree_bytes, smoke_extract=True, timeout=900, dry_run=False,
             distill=None, deindex=None, busy=None, trim_cache=None, unload_models=None, probe=None, after_step=None):
    """Graduate PROJECT_DIR into ARCHIVE_ROOT/<name>, resumable through STATE_FILE; returns the ledger-style row (also written to result.json).

    hot_roots   allow-list of workspace roots; the project must sit strictly inside one (step 7 deletes only there). protected: roots that are never in scope.
    receipt     path to the independent-test receipt file (step 1 fails closed without it).
    recipe      {"smoke": argv, "rebuild": [argv...], "versions": {...}, "commands": [...]}; smoke is required while smoke_extract is on.
    pointers    {rel_path: source} files to replace by an LFS pointer (source = URL/model id the caller's fetch understands).
    delete      name/rel-path globs of rebuildable items (sized into the recipe, never archived).
    baseline_bytes  footprint_root size before the project existed; default = measure(footprint_root) - project size, taken at step 1.
    measure     footprint meter, default disk_admission.tree_bytes (bounded: 10000 entries / 0.25 s, raises on links; pass L7's walker for real roots).
    hooks       distill(project)->card info, deindex(name), busy()->[reasons], trim_cache(), unload_models(), probe(name, archive_dir)->bool|(bool, detail), after_step(n) (fault injection).
    dry_run     returns the plan (columns, sizes) and touches nothing."""
    proj, root = Path(project_dir).resolve(), Path(archive_root).resolve()
    name = name or proj.name
    arch = root / name
    patterns, pointers = tuple(delete), {k.replace("\\", "/"): v for k, v in (pointers or {}).items()}
    sf = Path(state_file)
    st = json.loads(sf.read_text(encoding="utf-8")) if sf.exists() else {"version": 1, "project": str(proj), "archive": str(arch), "done": {}}
    if st["project"] != str(proj):
        raise GraduationError(f"state file belongs to {st['project']}, not {proj}")
    gone = not proj.exists() and "5" in st["done"]  # resuming after step 7 already deleted the workspace: the archive is the only copy, nothing to classify
    bad = [r for r in pointers if not (proj / r).is_file()]
    if not gone and (not proj.is_dir() or bad):
        raise GraduationError(f"project missing or pointer file(s) not found: {bad or proj}")
    if _inside(proj, arch) or _inside(proj, Path(state_file).resolve()):
        raise GraduationError("archive and state file must live outside the project (evict would delete them)")
    plan = {} if gone else _classify(proj, patterns, set(pointers))
    if dry_run:
        return {"dry_run": True, "project": str(proj), "archive": str(arch), "receipt_present": bool(receipt and Path(receipt).is_file()), **plan}
    roots = [Path(r).resolve() for r in (hot_roots or [])]
    if not any(_inside(r, proj) and proj != r for r in roots):
        raise GraduationError("project is not strictly inside an allow-listed hot root: refusing to graduate (step 7 would delete it)")
    for p in map(Path, protected):
        if _inside(p.resolve(), proj) or _inside(proj, p.resolve()):
            raise GraduationError(f"{proj} overlaps protected root {p}: never in scope")
    fp_root = Path(footprint_root or roots[0])
    skip = lambda rel: _gone(rel, patterns) or rel in pointers

    def s_precondition():
        if not receipt or not Path(receipt).is_file() or not Path(receipt).stat().st_size:
            raise GraduationError("step 1: no independent-test receipt (receipt file missing or empty)")
        before, size = measure(fp_root), _du(proj)
        return {"receipt": str(receipt), "receipt_sha256": sha256_file(receipt), "disk_before": before, "project_bytes": size,
                "baseline": baseline_bytes if baseline_bytes is not None else max(0, before - size)}

    def s_distill():
        return {"card": distill(proj) if distill else None, "hook": "distill" if distill else "no-op (L8 owns card + lint)"}

    def s_recipe():
        rec = dict(recipe or {})
        if smoke_extract and not rec.get("smoke"):
            raise GraduationError("step 3: recipe has no smoke command (needed for the step-5 test-extract)")
        rec.update({"name": name, "family": family, "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "toolchain_sizes": dict(plan["delete"]),
                    "pointer_sources": pointers})
        _save(arch / "recipe.json", rec)
        return {"recipe": "recipe.json", "toolchain_bytes": sum(b for _, b in plan["delete"])}

    def s_archive():
        for d in ("pack", "pack.partial"):  # a crash mid-pack leaves only .partial; pack itself does not resume
            shutil.rmtree(arch / d, ignore_errors=True)
        (arch / "git.tar.gz").unlink(missing_ok=True)
        _quiet(dp.pack, str(proj), str(arch / "pack.partial"), skip)
        os.replace(arch / "pack.partial", arch / "pack")
        if plan["git"]:
            with tarfile.open(arch / "git.tar.gz.partial", "w:gz") as t:
                for g in plan["git"]:
                    t.add(proj / g, arcname=g, recursive=True)
            os.replace(arch / "git.tar.gz.partial", arch / "git.tar.gz")
        shutil.rmtree(arch / "pointers", ignore_errors=True)
        entries = []
        for rel, source in sorted(pointers.items()):
            oid, size = sha256_file(proj / rel), (proj / rel).stat().st_size
            (arch / "pointers" / rel).parent.mkdir(parents=True, exist_ok=True)
            (arch / "pointers" / rel).write_text(pointer_text(oid, size), encoding="utf-8", newline="\n")
            entries.append({"path": rel, "source": source, "oid": oid, "size": size})
        man = {"source": str(proj), "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "files": _manifest_files(arch), "pointers": entries,
               "git_dirs": plan["git"], "sizes": {"project_bytes": st["done"]["1"]["project_bytes"], "archive_bytes": sum(f.stat().st_size for f in arch.rglob("*") if f.is_file()),
                                                  "archived_bytes": plan["archived_bytes"], "toolchain_bytes": sum(b for _, b in plan["delete"])}}
        _save(arch / "manifest.json", man)
        return {"manifest_sha256": sha256_file(arch / "manifest.json"), **man["sizes"]}

    def s_verify():
        try:
            man = _check_manifest(arch)
            _quiet(dp.verify, str(proj), str(arch / "pack"), skip)  # every blob re-hashed, every source file matches the index
            if plan["git"]:
                with tarfile.open(arch / "git.tar.gz") as t:
                    names = set(t.getnames())
                    want = {n for g in plan["git"] for n in _tree_names(proj / g, g)}
                    if names != want:
                        raise ValueError("git archive member list differs from the source .git dirs")
                    for m in t.getmembers():
                        if m.isfile() and hashlib.sha256(t.extractfile(m).read()).hexdigest() != sha256_file(proj / m.name):
                            raise ValueError(f"git archive member {m.name} differs from source")
            for e in man["pointers"]:
                if sha256_file(proj / e["path"]) != e["oid"]:
                    raise ValueError(f"pointer source {e['path']} changed since the pointer was written")
            smoke = None
            if smoke_extract:
                with tempfile.TemporaryDirectory(dir=root) as td:
                    rep = _materialize(arch, Path(td) / "x", lambda e: (proj / e["path"]).read_bytes(), True, timeout)
                    smoke = {k: rep[k] for k in ("ok", "smoke", "rebuild", "pointers_failed")}
                    if not rep["ok"]:
                        raise ValueError(f"test-extract smoke failed: {json.dumps(smoke)[:600]}")
        except Exception as e:  # nothing was deleted; drop the archive steps so a re-run rebuilds it
            for k in ("4", "5"):
                st["done"].pop(k, None)
            raise GraduationError(f"step 5: archive verification failed ({type(e).__name__}: {e}); nothing was deleted") from e
        return {"verified": True, "smoke_extract": smoke}

    def s_deindex():
        return {"hook": deindex(name) if deindex else "no-op (L8 owns de-index)"}

    def s_evict():
        if "5" not in st["done"]:
            raise GraduationError("step 7: refusing to delete, step 5 has not passed")
        _check_manifest(arch)  # re-read the archive hashes immediately before deleting
        if busy and (why := busy()):
            raise GraduationError(f"step 7: work in flight, not evicting: {why}")
        if proj.exists():
            shutil.rmtree(proj, onerror=_rm_readonly)
        if trim_cache:
            trim_cache()
        if unload_models:
            unload_models()
        return {"deleted": str(proj)}

    def s_footprint():
        after, base = measure(fp_root), st["done"]["1"]["baseline"]
        if after > base * 1.05:
            raise GraduationError(f"step 8: footprint {after} B is more than 5% over the baseline {base} B")
        return {"disk_after": after, "baseline": base, "within_5pct": True}

    def s_probe():
        if not probe:
            return {"passed": None, "detail": "no-op (needs a model: retention probe not run)"}
        r = probe(name, str(arch))
        ok, detail = r if isinstance(r, tuple) else (bool(r), "")
        return {"passed": ok, "detail": detail}

    def s_ledger():
        d = st["done"]
        p = d["9"]["passed"]
        outcome = "graduated" if p else "graduated-probe-skipped" if p is None else "probe-failed-rehydrate"
        row = {"task_id": f"graduate-{name}", "project_id": name, "family": family, "run_type": "graduate", "outcome": outcome,
               "start": st["started"], "end": time.strftime("%Y-%m-%dT%H:%M:%S"), "wall_clock_s": round(sum(v["seconds"] for v in d.values()), 2),
               "disk_before": d["1"]["disk_before"], "disk_after": d["8"]["disk_after"], "baseline": d["1"]["baseline"],
               "project_bytes": d["1"]["project_bytes"], "archive_bytes": d["4"]["archive_bytes"], "toolchain_bytes": d["4"]["toolchain_bytes"],
               "manifest_sha256": d["4"]["manifest_sha256"], "probe": d["9"], "step_seconds": {STEPS[int(k) - 1]: v["seconds"] for k, v in sorted(d.items(), key=lambda kv: int(kv[0]))}}
        _save(arch / "result.json", row)
        return {"row": row}

    fns = (s_precondition, s_distill, s_recipe, s_archive, s_verify, s_deindex, s_evict, s_footprint, s_probe, s_ledger)
    st.setdefault("started", time.strftime("%Y-%m-%dT%H:%M:%S"))
    for n, fn in enumerate(fns, 1):
        if str(n) in st["done"]:
            continue
        t = time.time()
        try:
            res = fn()
        except Exception as e:
            st["failed"] = {"step": n, "name": STEPS[n - 1], "error": f"{type(e).__name__}: {e}"}
            _save(sf, st)
            raise
        st["done"][str(n)] = {**(res if isinstance(res, dict) else {"result": res}), "seconds": round(time.time() - t, 3)}
        st.pop("failed", None)
        _save(sf, st)
        if after_step:
            after_step(n)
    return st["done"]["10"]["row"]
