"""Pure, read-only sources for the portable task context (Prompt 05, R3.1).

Two functions, no Store, no model call, no index/database, no file writes:

``resolve_instructions`` resolves the instruction files that apply to the
actual worktree and touched paths. ``retrieve_current`` returns evidence read
from *current* bytes: exact references first, then revalidated index hints,
then lexical search inside the allowed paths. Everything returned is a plain
JSON-serialisable dictionary; callers persist or render it.

Authority: instruction entries come from ``resolve_instructions`` only. A cached
or indexed source can never override them; ``retrieve_current`` entries are
evidence, never instructions.

Limits (deliberate, no arbitrary caps are applied): files are read whole, so a
huge file costs its size once per call (``stats`` reports it); lexical search is
substring/AND matching, not ranking by meaning; binary or non-UTF-8 files are
skipped by search (and returned as hash/size only when asked for exactly).
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import stat
import time

INSTRUCTIONS_SCHEMA = "hive-context-instructions-v1"
EVIDENCE_SCHEMA = "hive-context-evidence-v1"
INSTRUCTION_NAMES = ("AGENTS.md", "CLAUDE.md")  # probed in every directory, in this order
SKILL_FILE = "SKILL.md"
_SKIP_DIRS = frozenset({".git", "__pycache__"})
_REPARSE = 0x400  # FILE_ATTRIBUTE_REPARSE_POINT: junctions and symlinks on Windows
_HEX = frozenset("0123456789abcdef")


class ContextSourceError(ValueError):
    """Unusable arguments (a root that is not a directory, wrong argument types)."""


class _Refuse(Exception):
    def __init__(self, kind, detail):
        super().__init__(detail)
        self.kind, self.detail = kind, detail


# ---------------------------------------------------------------- path helpers

def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _fp(obj):
    return _sha(json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii"))


def _posix(path):
    return str(path).replace("\\", "/")


def _real(path):
    return os.path.realpath(path)


def _key(path):
    return os.path.normcase(os.path.normpath(path))


def _within(path, root):
    """Both arguments are already real paths."""
    try:
        return os.path.commonpath([_key(path), _key(root)]) == _key(root)
    except ValueError:  # different drives
        return False


def _is_link(path):
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & _REPARSE)


def _decode(data):
    try:
        return data.decode("utf-8")  # strict and exact: no newline translation, BOM kept
    except UnicodeDecodeError:
        return None


def _root(path, label):
    try:
        raw = os.fspath(path)
    except TypeError:
        raw = None
    if not isinstance(raw, str) or not raw or "\x00" in raw:
        raise ContextSourceError(f"{label} must be a non-empty path string")
    real = _real(raw)
    if not os.path.isdir(real):
        raise ContextSourceError(f"{label} is not a directory: {raw}")
    return real


def _inside(root_real, raw):
    """Real path of ``raw`` (relative to the root or absolute), proven to stay inside it."""
    if isinstance(raw, os.PathLike):
        raw = os.fspath(raw)
    if not isinstance(raw, str) or not raw or "\x00" in raw:
        raise _Refuse("invalid", "path must be a non-empty string without NUL")
    if ".." in raw.replace("\\", "/").split("/"):
        raise _Refuse("traversal", "path contains a '..' segment")
    full = raw if os.path.isabs(raw) else os.path.join(root_real, raw)
    real = _real(full)
    if not _within(real, root_real):
        raise _Refuse("outside_root", "path resolves outside the root (link or absolute path)")
    return real


def _rel(real, root_real):
    rel = _posix(os.path.relpath(real, root_real))
    return rel


# ----------------------------------------------------------------- instructions

def _entry(kind, origin, scope, data, text, ref, source):
    return {"kind": kind, "origin": origin, "scope": scope, "applies_to": [], "sha256": _sha(data),
            "bytes": len(data), "content": text, "ref": ref, "source": source, "aliases": []}


def _chain(anchor, directory):
    rel = _rel(directory, anchor)
    parts = [] if rel == "." else rel.split("/")
    return ["."] + ["/".join(parts[:i]) for i in range(1, len(parts) + 1)]


def _probe(anchor, rel_dir, name):
    """One presence/absence probe. Returns (discovery record, entry or None)."""
    rel = name if rel_dir == "." else rel_dir + "/" + name
    full = os.path.join(anchor, *([] if rel_dir == "." else rel_dir.split("/")), name)
    rec = {"path": rel, "directory": rel_dir, "state": "absent"}
    if not os.path.lexists(full):
        return rec, None
    real = _real(full)
    rec["origin"] = "file:" + _posix(real)
    if not _within(real, anchor):
        rec.update(state="unsafe", detail="instruction file resolves outside the project root")
        return rec, None
    if not os.path.exists(real):
        rec.update(state="unreadable", detail="dangling link")
        return rec, None
    if not os.path.isfile(real):
        rec.update(state="not_file", detail="instruction path is not a regular file")
        return rec, None
    try:
        with open(real, "rb") as handle:
            data = handle.read()
    except OSError as exc:
        rec.update(state="unreadable", detail=str(exc))
        return rec, None
    text = _decode(data)
    if text is None:
        rec.update(state="undecodable", detail="not valid UTF-8", sha256=_sha(data))
        return rec, None
    rec.update(state="present", sha256=_sha(data), bytes=len(data))
    return rec, _entry("root" if rel_dir == "." else "nested", rec["origin"], rel_dir, data, text, rel, "file")


def _explicit(raw, kind, wt, contain):
    """User/project/skill reference -> entry. ``contain`` is the root a project ref must stay in."""
    if isinstance(raw, os.PathLike):
        raw = os.fspath(raw)
    spec = {"path": raw} if isinstance(raw, str) else dict(raw) if isinstance(raw, dict) else None
    if spec is None:
        raise _Refuse("invalid", "reference must be a path string or {path, content, scope}")
    path, content = spec.get("path"), spec.get("content")
    if path is None and content is None:
        raise _Refuse("invalid", "reference needs a path or content")
    if path is not None and (not isinstance(path, str) or not path or "\x00" in path):
        raise _Refuse("invalid", "path must be a non-empty string")
    if content is not None and not isinstance(content, str):
        raise _Refuse("invalid", "content must be a string")
    scope = spec.get("scope") or "explicit"
    if not isinstance(scope, str):
        raise _Refuse("invalid", "scope must be a string")
    real = None
    if path is not None:
        if kind == "project":
            # relative -> against the worktree (like every explicit ref); absolute or relative, the real
            # path (links resolved) must stay inside the project root or the worktree root
            if not os.path.isabs(path):
                real = _inside(wt, path)  # a relative ref may not escape the worktree (links included)
            else:
                real = _inside(contain[0], path) if _within(_real(path), contain[0]) else _inside(contain[1], path)
        else:  # selected user/skill references keep their own identity, wherever they live
            real = _real(path if os.path.isabs(path) else os.path.join(wt, path))
            if kind == "skill" and os.path.isdir(real):
                real = os.path.join(real, SKILL_FILE)
    if content is not None:
        try:
            data = content.encode("utf-8")
        except UnicodeEncodeError:
            raise _Refuse("invalid", "content is not encodable as UTF-8")
        text, source = content, "inline"
    else:
        if not os.path.exists(real):
            raise _Refuse("missing", "required instruction file does not exist: " + _posix(real))
        if not os.path.isfile(real):
            raise _Refuse("not_file", "required instruction is not a regular file: " + _posix(real))
        try:
            with open(real, "rb") as handle:
                data = handle.read()
        except OSError as exc:
            raise _Refuse("unreadable", str(exc))
        text = _decode(data)
        if text is None:
            raise _Refuse("undecodable", "required instruction is not valid UTF-8: " + _posix(real))
        source = "file"
    origin = ("file:" + _posix(real)) if real else "inline:" + _sha(data)[:16]
    return _entry(kind, origin, scope, data, text, _posix(real) if real else None, source)


def _touched(wt, paths, errors):
    if paths is None:
        paths = ()
    elif isinstance(paths, (str, os.PathLike)):
        paths = (paths,)
    found = {}
    for raw in paths:
        try:
            real = _inside(wt, raw)
        except _Refuse as exc:
            errors.append({"kind": exc.kind, "path": str(raw), "detail": exc.detail, "required": True})
            continue
        is_dir = os.path.isdir(real) or (isinstance(raw, str) and raw.endswith(("/", "\\")))
        found[_rel(real, wt)] = (real, is_dir)
    return found


def resolve_instructions(project_root, worktree_root, touched_paths, user_refs=(), project_refs=(), skill_refs=()):
    """Resolve the instructions that apply to ``touched_paths`` of the actual worktree.

    Reference shape (user_refs, project_refs, skill_refs): each item is a path string or
    ``{"path": str?, "content": str?, "scope": str?}``. With ``content`` the given text is the
    instruction (``path`` then only names its origin); with only ``path`` the file is read.
    ``scope`` is a free label (default ``"explicit"``); an explicit reference applies to every
    touched path. Relative paths resolve against ``worktree_root``. User and skill references may
    live anywhere because the caller selected them. A project reference is worktree-relative like
    the others (never project-relative: project=repo, worktree=repo/src, ref ``hive/x.md`` is
    ``repo/src/hive/x.md``); a relative one must stay inside the worktree, an absolute one inside the
    project or worktree root (real path, links included). A skill path that is a directory means
    its ``SKILL.md``.

    Discovery: ``AGENTS.md`` and ``CLAUDE.md`` are probed in every directory from the anchor down
    to each touched path's directory (the anchor is ``project_root`` when the worktree lives inside
    it, else ``worktree_root``). Nothing outside that chain is read, so sibling directories and
    other projects are isolated. Every probe, including absent ones, is part of ``discovery`` and
    the fingerprint, so adding or deleting a nested file changes the fingerprint.

    Returns ``{schema, status ('resolved'|'refused'), ok, roots, touched_paths, entries,
    applicability, discovery, errors, effective_fingerprint}``. ``entries`` are ordered by
    authority, highest first (``precedence`` 0): user, nested (deepest first), root, project, skill.
    Entry: ``{kind, origin, scope, applies_to, sha256, bytes, content, ref, source, aliases,
    precedence}``; identical content (same sha256) is deduped PER touched path: the highest-precedence
    copy for that path wins and the lower copies are its ``aliases``; a copy that wins some path stays
    its own entry with ``applies_to`` limited to those paths, so no copy gains authority over a path
    it does not apply to. Any required file that exists but cannot
    be read (unreadable, directory, invalid UTF-8, link out of the root), a missing explicit
    reference or a touched path outside the worktree makes ``status`` ``'refused'`` and
    ``effective_fingerprint`` ``None``; it is never treated as absent.
    """
    proj, wt = _root(project_root, "project_root"), _root(worktree_root, "worktree_root")
    in_project = _key(wt) != _key(proj) and _within(wt, proj)
    anchor = proj if in_project else wt
    errors = []
    touched = _touched(wt, touched_paths, errors)
    chains = {}
    for rel, (real, is_dir) in touched.items():
        chains[rel] = _chain(anchor, real if is_dir else os.path.dirname(real))
    all_touched = sorted(touched)
    dirs = sorted({d for c in chains.values() for d in c} | {"."},
                  key=lambda d: (0, "") if d == "." else (d.count("/") + 1, d))

    discovery, nested, root_entries = [], [], []
    for rel_dir in dirs:
        applies = all_touched if rel_dir == "." else sorted(t for t, c in chains.items() if rel_dir in c)
        for index, name in enumerate(INSTRUCTION_NAMES):
            rec, entry = _probe(anchor, rel_dir, name)
            discovery.append(rec)
            if rec["state"] not in ("absent", "present"):
                errors.append({"kind": rec["state"], "path": rec["path"], "detail": rec.get("detail", ""), "required": True})
            if entry is None:
                continue
            entry["applies_to"] = list(applies) or ["."]
            (root_entries if rel_dir == "." else nested).append((-rel_dir.count("/"), rel_dir, index, entry))
    nested.sort(key=lambda item: item[:3])
    root_entries.sort(key=lambda item: item[:3])

    groups = {"user": [], "project": [], "skill": []}
    for kind, refs in (("user", user_refs), ("project", project_refs), ("skill", skill_refs)):
        if isinstance(refs, (str, bytes, os.PathLike, dict)):
            refs = (refs,)
        for raw in refs or ():
            try:
                entry = _explicit(raw, kind, wt, (proj, wt))
            except _Refuse as exc:
                errors.append({"kind": exc.kind, "path": raw if isinstance(raw, str) else str(raw)[:200],
                               "detail": exc.detail, "required": True, "reference": kind})
                continue
            entry["applies_to"] = list(all_touched) or ["."]
            groups[kind].append(entry)

    ordered = (groups["user"] + [i[3] for i in nested] + [i[3] for i in root_entries]
               + groups["project"] + groups["skill"])
    # Dedup is PER TOUCHED PATH: for each path the highest-precedence copy of a text wins and lower copies
    # become its aliases. A copy that wins no path is dropped; one that wins some path stays an entry
    # restricted to those paths, so a nested copy never leaks its precedence onto a sibling path.
    entries, winner = [], {}
    for entry in ordered:
        won = []
        for path in entry["applies_to"]:
            kept = winner.get((path, entry["sha256"]))
            if kept is None:
                winner[(path, entry["sha256"])] = entry
                won.append(path)
            elif kept is not entry:
                alias = {"origin": entry["origin"], "kind": entry["kind"], "scope": entry["scope"]}
                if alias not in kept["aliases"]:
                    kept["aliases"].append(alias)
        if won:
            entry["applies_to"] = won
            entries.append(entry)
    for precedence, entry in enumerate(entries):
        entry["precedence"] = precedence
    applicability = {t: [e["origin"] for e in entries if t in e["applies_to"]] for t in all_touched}

    refused = bool(errors)
    fingerprint = None
    if not refused:
        fingerprint = _fp({
            "schema": INSTRUCTIONS_SCHEMA,
            "roots": {"project": _posix(proj), "worktree": _posix(wt), "anchor": _posix(anchor)},
            "touched": all_touched,
            "discovery": [[d["path"], d["state"], d.get("sha256")] for d in discovery],
            "entries": [[e["kind"], e["origin"], e["scope"], e["sha256"], e["precedence"], e["applies_to"],
                         sorted(a["origin"] for a in e["aliases"])] for e in entries]})
    return {
        "schema": INSTRUCTIONS_SCHEMA,
        "status": "refused" if refused else "resolved",
        "ok": not refused,
        "roots": {"project_root": {"requested": os.fspath(project_root), "real": _posix(proj)},
                  "worktree_root": {"requested": os.fspath(worktree_root), "real": _posix(wt)},
                  "anchor": _posix(anchor), "worktree_in_project": in_project},
        "touched_paths": all_touched,
        "entries": entries,
        "applicability": applicability,
        "discovery": discovery,
        "errors": errors,
        "effective_fingerprint": fingerprint,
    }


# -------------------------------------------------------------------- retrieval

class _Allowed:
    """Allowed current paths: relative files, directories (prefix) or globs; empty = whole root."""

    def __init__(self, root_real, raw_items, errors):
        self.rules = []
        for raw in (raw_items or ()):
            try:
                if isinstance(raw, os.PathLike):
                    raw = os.fspath(raw)
                if not isinstance(raw, str) or not raw or "\x00" in raw:
                    raise _Refuse("invalid", "allowed path must be a non-empty string")
                text = raw.replace("\\", "/")
                if ".." in text.split("/"):
                    raise _Refuse("traversal", "allowed path contains '..'")
                if os.path.isabs(raw):
                    if not _within(_real(raw), root_real):
                        raise _Refuse("outside_root", "allowed path is outside the root")
                    text = _rel(_real(raw), root_real)
                text = text.strip("/") or "."
                self.rules.append((self._norm(text), any(c in text for c in "*?[")))
            except _Refuse as exc:
                errors.append({"kind": exc.kind, "path": str(raw), "detail": exc.detail})
        self.unrestricted = not (raw_items or ())

    @staticmethod
    def _norm(rel):
        return rel.lower() if os.name == "nt" else rel

    def ok(self, rel):
        if self.unrestricted:
            return True
        rel = self._norm(rel)
        for rule, glob in self.rules:
            if rule == "." or rel == rule or rel.startswith(rule + "/") or (glob and fnmatch.fnmatchcase(rel, rule)):
                return True
        return False

    def may_contain(self, rel_dir):
        if self.unrestricted:
            return True
        rel_dir = self._norm(rel_dir)
        return any(glob or rule == "." or rule == rel_dir or rule.startswith(rel_dir + "/") or rel_dir.startswith(rule + "/")
                   for rule, glob in self.rules)


class _Run:
    def __init__(self, root_real, allowed, errors):
        self.root, self.allowed, self.errors = root_real, allowed, errors
        self.stats = dict.fromkeys(("exact_refs", "indexed_candidates", "files_read", "bytes_read", "cache_hits",
                                    "files_scanned", "skipped_binary", "skipped_links", "skipped_unsafe",
                                    "lexical_hits", "duplicates_merged", "revalidated"), 0)
        self._data, self._hashes, self._files = {}, {}, None

    def read(self, real):
        """Cached read for evidence entries."""
        cached = self._data.get(_key(real))
        if cached:
            self.stats["cache_hits"] += 1
            return cached
        with open(real, "rb") as handle:
            data = handle.read()
        self.stats["files_read"] += 1
        self.stats["bytes_read"] += len(data)
        self._data[_key(real)] = rec = (data, _sha(data))
        return rec

    def files(self):
        """Every allowed regular file, real paths, deterministic order, links never escaping."""
        if self._files is not None:
            return self._files
        found, seen = [], set()

        def onerror(exc):
            self.errors.append({"kind": "unreadable_dir", "path": _posix(getattr(exc, "filename", "") or ""),
                                "detail": str(exc)})

        for dirpath, dirnames, filenames in os.walk(self.root, followlinks=False, onerror=onerror):
            keep = []
            for name in sorted(dirnames):
                full = os.path.join(dirpath, name)
                if name in _SKIP_DIRS:
                    continue
                if _is_link(full):
                    self.stats["skipped_links"] += 1
                    continue
                if self.allowed.may_contain(_rel(full, self.root)):
                    keep.append(name)
            dirnames[:] = keep
            for name in sorted(filenames):
                full = os.path.join(dirpath, name)
                real = _real(full) if _is_link(full) else full
                if not _within(real, self.root):
                    self.stats["skipped_unsafe"] += 1
                    continue
                if not os.path.isfile(real) or _key(real) in seen:
                    continue
                rel = _rel(real, self.root)
                if self.allowed.ok(rel):
                    seen.add(_key(real))
                    found.append((rel, real))
        self._files = sorted(found)
        return self._files

    def scan_bytes(self, real):
        """Uncached read used while scanning (the bytes are not retained)."""
        try:
            with open(real, "rb") as handle:
                data = handle.read()
        except OSError as exc:
            self.errors.append({"kind": "unreadable", "path": _posix(real), "detail": str(exc)})
            return None
        self.stats["files_read"] += 1
        self.stats["bytes_read"] += len(data)
        self.stats["files_scanned"] += 1
        return data

    def hash_matches(self, sha):
        hits = []
        for rel, real in self.files():
            digest = self._hashes.get(_key(real))
            if digest is None:
                data = self.scan_bytes(real)
                if data is None:
                    continue
                digest = self._hashes[_key(real)] = _sha(data)
            if digest == sha:
                hits.append(rel)
        return hits


def _hint(raw):
    spec = {"path": raw} if isinstance(raw, str) else dict(raw) if isinstance(raw, dict) else None
    if isinstance(raw, os.PathLike):
        spec = {"path": os.fspath(raw)}
    if spec is None or not isinstance(spec.get("path"), str) or not spec["path"]:
        raise _Refuse("invalid", "reference must be a path string or {path, sha256?, bytes?, origin_id?}")
    sha, size, origin = spec.get("sha256"), spec.get("bytes"), spec.get("origin_id")
    if sha is not None and not (isinstance(sha, str) and len(sha) == 64 and set(sha.lower()) <= _HEX):
        raise _Refuse("invalid", "sha256 hint must be 64 hex characters")
    if size is not None and (isinstance(size, bool) or not isinstance(size, int) or size < 0):
        raise _Refuse("invalid", "bytes hint must be a non-negative integer")
    if origin is not None and not isinstance(origin, str):
        raise _Refuse("invalid", "origin_id hint must be a string")
    return spec["path"], (sha.lower() if sha else None), size, origin


def _evidence(requested, status, method, **extra):
    base = {"requested_ref": requested, "resolved_path": None, "rel_path": None, "sha256": None, "bytes": None,
            "origin_id": None, "method": method, "revalidated": True, "status": status, "content": None,
            "ref": None, "aliases": []}
    base.update(extra)
    return base


def _found(run, requested, method, real, expected_sha, expected_bytes, origin_hint, status=None, **extra):
    try:
        data, sha = run.read(real)
    except OSError as exc:
        return _evidence(requested, "error", method, detail=str(exc), resolved_path=_posix(real),
                         rel_path=_rel(real, run.root))
    run.stats["revalidated"] += 1
    if expected_sha is not None:
        match = sha == expected_sha
    elif expected_bytes is not None and expected_bytes != len(data):
        match = False
    else:
        match = None
    text = _decode(data)
    if text is not None and b"\x00" in data[:8192]:
        text = None
    rel = _rel(real, run.root)
    return _evidence(
        requested, status or ("refreshed" if match is False else "current"), method,
        resolved_path=_posix(real), rel_path=rel, sha256=sha, bytes=len(data),
        origin_id=origin_hint or "file:" + _posix(real), content=text, ref=rel,
        content_encoding="utf-8" if text is not None else "binary",
        hint_match=match, expected_sha256=expected_sha, expected_bytes=expected_bytes, **extra)


def _by_reference(run, raw, method):
    try:
        path, sha, size, origin = _hint(raw)
        real = _inside(run.root, path)
        rel = _rel(real, run.root)
        if not run.allowed.ok(rel):
            raise _Refuse("not_allowed", "path is outside allowed_paths")
    except _Refuse as exc:
        return _evidence(raw if isinstance(raw, str) else str(raw)[:200], "refused", method,
                         error_kind=exc.kind, detail=exc.detail)
    if os.path.lexists(real) and not os.path.exists(real):
        return _evidence(path, "error", method, detail="dangling link", resolved_path=_posix(real), rel_path=rel)
    if os.path.isdir(real):
        return _evidence(path, "error", method, detail="not a regular file", resolved_path=_posix(real), rel_path=rel)
    if os.path.exists(real):
        return _found(run, path, method, real, sha, size, origin)
    # Gone from the claimed place: look for a same-content rename, otherwise say so explicitly.
    moved = run.hash_matches(sha) if sha else []
    if len(moved) == 1:
        return _found(run, path, method, os.path.join(run.root, *moved[0].split("/")), sha, size, origin,
                      status="renamed", moved_from=_posix(rel))
    base = os.path.basename(real).lower()
    candidates = [r for r, _ in run.files() if os.path.basename(r).lower() == base]
    return _evidence(path, "missing", method, rel_path=rel, expected_sha256=sha, expected_bytes=size,
                     origin_id=origin, detail="not present in the current tree; no current claim made",
                     same_content_paths=moved, same_name_paths=candidates)


def _lexical(run, query):
    terms = [t for t in query.lower().split() if t]
    hits = []
    if not terms:
        return hits
    for rel, real in run.files():
        data = run.scan_bytes(real)
        if data is None:
            continue
        if b"\x00" in data[:8192] or _decode(data) is None:
            run.stats["skipped_binary"] += 1
            continue
        lowered, name = _decode(data).lower(), rel.lower()
        if not all(t in lowered or t in name for t in terms):
            continue
        lines = [n for n, line in enumerate(lowered.split("\n"), 1) if any(t in line for t in terms)]
        hits.append((-sum(lowered.count(t) for t in terms), rel, real, lines))
    hits.sort(key=lambda h: h[:2])
    out = []
    for _, rel, real, lines in hits:
        out.append(_found(run, rel, "lexical", real, None, None, None, match_lines=lines, query=query))
    run.stats["lexical_hits"] = len(out)
    return out


def retrieve_current(root, exact_refs=(), query="", indexed_candidates=(), allowed_paths=()):
    """Evidence read from current bytes under ``root``; never writes and never infers.

    ``exact_refs`` and ``indexed_candidates`` items are a path or ``{path, sha256?, bytes?,
    origin_id?}`` (relative to ``root`` or absolute inside it, never ``..``, never through a link
    out of the root). ``query`` is whitespace-separated terms; a file is a lexical hit when every
    term appears (case-insensitive) in its text or its path. ``allowed_paths`` limits every method
    (files, directory prefixes or globs relative to the root; empty means the whole root, minus
    ``.git``, ``__pycache__`` and linked directories). Index content is never trusted: a hint is
    only compared with the file's current hash.

    Order: exact references, index candidates, lexical hits (sorted by term count, then path).
    Entry: ``{requested_ref, resolved_path, rel_path, sha256, bytes, origin_id, method,
    revalidated, status, content, ref, aliases, ...}``. ``status``: ``current`` (hint absent or
    equal), ``refreshed`` (hint stale, content is the *current* bytes), ``renamed`` (hint hash found
    at one other path; ``moved_from``), ``missing`` (no current claim; ``same_name_paths`` and
    ``same_content_paths`` are only candidates), ``error`` (exists but unreadable/not a file),
    ``refused`` (invalid, traversal, outside root, not allowed). ``content`` is ``None`` with
    ``content_encoding == 'binary'`` for non-UTF-8 files. Entries with the same real file and hash,
    or the same hinted ``origin_id`` and hash, are merged into the first with the others in
    ``aliases`` (``requested_ref``/``method``).

    Result: ``{schema, status, ok, root, query, entries, unresolved, errors, stats}`` where status is
    ``ok`` (everything resolved, possibly an empty valid result), ``partial`` (something is
    missing/error/refused or part of the tree was unreadable) or ``refused`` (invalid arguments).
    """
    started = time.perf_counter()
    root_real = _root(root, "root")
    errors = []
    allowed = _Allowed(root_real, allowed_paths, errors)
    run = _Run(root_real, allowed, errors)
    for name, refs in (("exact_refs", exact_refs), ("indexed_candidates", indexed_candidates)):
        if isinstance(refs, (str, bytes, os.PathLike, dict)):
            refs = (refs,)
        if refs is None:
            refs = ()
        refs = list(refs)
        run.stats[name] = len(refs)
        if name == "exact_refs":
            exact = refs
        else:
            candidates = refs
    if query is None:
        query = ""
    if not isinstance(query, str):
        errors.append({"kind": "invalid", "path": "query", "detail": "query must be a string"})
        query = ""
    if errors:  # invalid allowed_paths/query: search nothing rather than search a wider tree
        status, entries = "refused", []
    else:
        entries = [_by_reference(run, r, "exact") for r in exact]
        entries += [_by_reference(run, r, "index") for r in candidates]
        entries += _lexical(run, query)
        status = "ok"

    merged, seen = [], {}
    for entry in entries:
        keys = ([("file", _key(entry["resolved_path"]), entry["sha256"])] if entry["sha256"] else
                [("ref", entry["status"], entry["rel_path"] or entry["requested_ref"])])
        if entry["sha256"] and entry["origin_id"] and not entry["origin_id"].startswith("file:"):
            keys.append(("origin", entry["origin_id"], entry["sha256"]))
        kept = next((seen[k] for k in keys if k in seen), None)
        if kept is None:
            merged.append(entry)
            for k in keys:
                seen[k] = entry
            continue
        run.stats["duplicates_merged"] += 1
        kept["aliases"].append({"requested_ref": entry["requested_ref"], "method": entry["method"],
                                "origin_id": entry["origin_id"]})
    unresolved = [{"requested_ref": e["requested_ref"], "status": e["status"], "detail": e.get("detail", "")}
                  for e in merged if e["status"] in ("missing", "error", "refused")]
    if status == "ok" and (unresolved or errors):
        status = "partial"
    run.stats["elapsed_seconds"] = round(time.perf_counter() - started, 6)
    return {"schema": EVIDENCE_SCHEMA, "status": status, "ok": status == "ok",
            "root": {"requested": os.fspath(root), "real": _posix(root_real)}, "query": query,
            "entries": merged, "unresolved": unresolved, "errors": errors, "stats": run.stats,
            "authority": "evidence only; never overrides resolve_instructions()"}
