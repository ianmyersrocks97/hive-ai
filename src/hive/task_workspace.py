"""P1-3: one isolated git worktree per task; production and frozen roots are never writable from it.

Software guard: `assert_writable` (used by `write_text`). Optional OS guard: `deny_write` / `allow_write` (icacls deny ACE).
"""
from __future__ import annotations

import getpass
import json
import os
from pathlib import Path
import re
import subprocess

from .work_orders import IntegrityError, confined_output

ROOTS_FILE = Path(__file__).resolve().parents[2] / "configs" / "frozen_roots.json"
_TASK_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def load_roots(path=None):
    """Return the configured production + frozen roots (resolved, case-folded) as one list."""
    data = json.loads(Path(path or ROOTS_FILE).read_text(encoding="utf-8"))
    return [_norm(r) for r in (*data.get("frozen", []), *data.get("production", []))]


def _norm(p):
    # realpath follows symlinks/junctions and collapses `..`, even for paths that do not exist yet.
    return os.path.normcase(os.path.realpath(p))


def _inside(p, root):
    try:
        return os.path.commonpath([p, root]) == root
    except ValueError:  # different drives
        return False


def assert_writable(path, *, workspace=None, roots=None):
    """Raise PermissionError if `path` is inside a protected root; with `workspace`, also if it escapes the workspace."""
    real = _norm(path)
    for root in (roots if roots is not None else load_roots()):
        if _inside(real, _norm(root)):
            raise PermissionError(f"{path} is inside protected root {root}")
    if workspace is not None:
        try:
            confined_output(workspace, path)
        except IntegrityError as exc:
            raise PermissionError(f"{path} is outside the task workspace: {exc}") from None
    return Path(path)


def write_text(workspace, rel, text, *, roots=None):
    """The workspace write API: a checked write relative to the workspace."""
    target = Path(workspace) / rel
    assert_writable(target, workspace=workspace, roots=roots)
    target.parent.mkdir(parents=True, exist_ok=True)
    assert_writable(target, workspace=workspace, roots=roots)  # re-check after mkdir created any parents
    target.write_text(text, encoding="utf-8", newline="\n")
    return target


def _git(repo, *args):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=120)
    if r.returncode:
        raise RuntimeError(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout


def _paths(task_id, root):
    if not _TASK_ID.fullmatch(str(task_id)):
        raise ValueError(f"bad task id: {task_id!r}")
    return Path(root) / task_id, f"task/{task_id}"


def create(task_id, repo, base_ref, root, *, roots=None):
    """Worktree at <root>/<task_id> on new branch task/<task_id>. The workspace itself may not sit in a protected root."""
    path, branch = _paths(task_id, root)
    assert_writable(path, roots=roots)
    Path(root).mkdir(parents=True, exist_ok=True)
    _git(repo, "worktree", "add", "-b", branch, str(path), base_ref)
    return path


def _is_link(p):
    return os.path.islink(p) or bool(getattr(os.lstat(p), "st_file_attributes", 0) & 0x400)  # 0x400 = reparse point (junction)


def _unlink_links(path):
    """Remove every symlink/junction under `path` without following it, so a forced delete can never reach the target."""
    for d, dirs, files in os.walk(path, topdown=True):
        keep = []
        for name in dirs + files:
            p = os.path.join(d, name)
            if _is_link(p):
                os.rmdir(p) if os.path.isdir(p) else os.unlink(p)
            elif name in dirs:
                keep.append(name)
        dirs[:] = keep


def destroy(task_id, repo, root):
    """Remove the worktree and its branch; safe to call twice."""
    path, branch = _paths(task_id, root)
    if path.exists():
        _unlink_links(path)
        _git(repo, "worktree", "remove", "--force", str(path))
    _git(repo, "worktree", "prune")
    if _git(repo, "branch", "--list", branch).strip():
        _git(repo, "branch", "-D", branch)


def _acl(path, *args):
    p = Path(path)
    if not p.is_dir() or p.is_symlink() or p.parent == p:
        raise ValueError(f"deny_write needs a plain existing directory: {path}")
    r = subprocess.run(["icacls", str(p), *args], capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise RuntimeError(f"icacls failed: {r.stdout.strip()} {r.stderr.strip()}")


def deny_write(path):
    """Deny the current user create/write/delete on the directory tree (inherits to new children). Pair with allow_write in a finally."""
    _acl(path, "/deny", f"{getpass.getuser()}:(OI)(CI)(W,D,DC)")


def allow_write(path):
    """Remove the deny ACE added by deny_write."""
    _acl(path, "/remove:d", getpass.getuser())
