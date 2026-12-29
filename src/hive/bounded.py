"""Bounded host-side process runs (G1 deadlines): the whole process tree dies at the deadline, never only the direct child.

Windows: the child is created inside a kill-on-close Job Object (source_workflow._CheckJob); POSIX: own session + killpg. Output goes to temp files, not
pipes, so a grandchild that inherited the handles can neither stall the read nor outlive the run. Stdlib only."""
from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

MAX_OUT = 1 << 20


def _kill_tree(p, job):
    """job = the Windows job p was created in, else None (POSIX)."""
    if job:
        if not job.stop():   # terminates every member; closing the handle was the last resort
            try:
                p.wait(5)   # while it lives it holds our temp files open, and they could not be deleted
            except subprocess.TimeoutExpired:
                pass
            raise OSError("the end of the run's processes is not confirmed: its job object did not read back empty")
    else:
        try:
            os.killpg(p.pid, 9)
        except OSError:
            pass
    p.wait()


def run_bounded(argv, *, timeout, cwd=None, input=None, max_out=MAX_OUT, temp_dir=None):
    """Run argv; returns (returncode, stdout, stderr, timed_out). On timeout, or any exit, the whole tree is killed and joined.
    Fails closed (OSError) when the child cannot be created inside its job object (nothing started), or when the end of the tree is not confirmed."""
    job = None
    if os.name == "nt":
        from .source_workflow import _CheckJob
        job = _CheckJob()
    try:
        with tempfile.TemporaryDirectory(dir=temp_dir, ignore_cleanup_errors=True) as tmp:
            t = Path(tmp)
            (t / "in").write_bytes((input or "").encode("utf-8"))
            with open(t / "in", "rb") as fi, open(t / "out", "wb") as fo, open(t / "err", "wb") as fe:
                kw = dict(stdin=fi, stdout=fo, stderr=fe, cwd=cwd)
                p = job.popen(argv, **kw) if job else subprocess.Popen(argv, start_new_session=True, **kw)
                timed_out = False
                try:
                    p.wait(max(0.01, timeout))
                except subprocess.TimeoutExpired:
                    timed_out = True
                finally:
                    _kill_tree(p, job)
            rd = lambda n: (t / n).read_bytes()[:max_out].decode("utf-8", "replace")
            return p.returncode, rd("out"), rd("err"), timed_out
    finally:
        if job:
            job.close()   # never leak the job handle (nothing was started)
