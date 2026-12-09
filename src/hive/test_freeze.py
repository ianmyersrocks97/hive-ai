"""Freeze + hash the tests dir before a build, verify after; verdict from the test command's exit code only (P1-5).

Pin pattern = m1_workflow._pin / capcontract.lf_sha (sha256 over LF-normalised bytes). The command runs in a
separate `python -I` process by default, like scripts/hive_admission.py. Agent self-report is never read.
"""
from __future__ import annotations
import hashlib
import subprocess
import sys
from pathlib import Path

_SKIP_DIRS = {'__pycache__', '.pytest_cache'}


def _sha(b: bytes) -> str:
    return hashlib.sha256(b.replace(b'\r\n', b'\n')).hexdigest()


def freeze(tests_dir) -> dict:
    """{relative posix path: sha256} for every file under tests_dir (caches skipped)."""
    root = Path(tests_dir)
    if not root.is_dir():
        raise FileNotFoundError(f'tests dir not found: {root}')
    return {p.relative_to(root).as_posix(): _sha(p.read_bytes())
            for p in sorted(root.rglob('*'))
            if p.is_file() and not (set(p.relative_to(root).parts) & _SKIP_DIRS) and p.suffix != '.pyc'}


def changed(tests_dir, manifest: dict) -> list:
    """Sorted 'added:/removed:/changed:' entries versus the frozen manifest; empty = intact."""
    now = freeze(tests_dir)
    return sorted([f'added:{p}' for p in now.keys() - manifest.keys()]
                  + [f'removed:{p}' for p in manifest.keys() - now.keys()]
                  + [f'changed:{p}' for p in now.keys() & manifest.keys() if now[p] != manifest[p]])


def run_frozen(tests_dir, cmd=None, cwd=None, timeout=600) -> dict:
    """Freeze, run the test command, verify. PASS only if exit code 0 AND no test file moved.

    Returns {verdict, exit_code, tampered, manifest}. A timeout or launch failure is FAILED (fail closed).
    """
    manifest = freeze(tests_dir)
    cmd = cmd or [sys.executable, '-I', '-m', 'pytest', str(tests_dir), '-q', '-p', 'no:cacheprovider']
    try:
        code = subprocess.run(cmd, cwd=cwd, timeout=timeout, capture_output=True).returncode
    except (OSError, subprocess.TimeoutExpired):
        code = -1
    tampered = changed(tests_dir, manifest)
    return {'verdict': 'PASS' if code == 0 and not tampered else 'FAILED',
            'exit_code': code, 'tampered': tampered, 'manifest': manifest}
