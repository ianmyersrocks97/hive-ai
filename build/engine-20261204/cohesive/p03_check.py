"""Run the scoped harness checks under a real canonical P01 disk reservation."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

from hive import disk_admission as D

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
STORE = "C:/hive-work/demo/c5d"
FILES = ("src/hive/harness_adapter.py", "src/hive/harness_proxy.py", "src/hive/bounded.py",
         "tests/test_harness_adapter.py", "tests/test_harness_proxy.py")


def hashes():
    return {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in FILES}


def main():
    tag = "p03-check-" + uuid.uuid4().hex[:10]
    target = OUT / tag
    lease = D.reserve(STORE, tag, [{"path": str(target), "bytes": 128 << 20, "kind": "temp"},
                                  {"path": STORE, "bytes": 4 << 20, "kind": "output", "observe_growth": False}])
    outcome, proc = "unknown", None
    try:
        before = hashes()
        target.mkdir()
        temp = target / "tmp"
        temp.mkdir()
        argv = [sys.executable, "-m", "pytest", "tests/test_harness_proxy.py", "tests/test_harness_adapter.py",
                "-q", "-p", "no:cacheprovider", "--basetemp", str(temp / "pytest"), "--junitxml", str(target / "checks.xml")]
        if "--select" in sys.argv:
            argv += ["-k", sys.argv[sys.argv.index("--select") + 1]]
        elif "--native" not in sys.argv:
            argv += ["-k", "not real_opencode and not isolation_proof"]
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONDONTWRITEBYTECODE="1",
                   TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp))
        started = time.time()
        with (target / "stdout.txt").open("w", encoding="utf-8") as so, (target / "stderr.txt").open("w", encoding="utf-8") as se:
            proc = subprocess.Popen(argv, cwd=ROOT, env=env, stdout=so, stderr=se)
            rc = proc.wait()
        after = hashes()
        rec = {"argv": argv, "start": started, "end": time.time(), "exit": rc, "disk_rid": lease["rid"],
               "source_before": before, "source_after": after, "same_source": before == after,
               "classification": "fixture checks; --native exercises installed OpenCode with a stub, never the resident model"}
        (target / "receipt.json").write_text(json.dumps(rec, indent=2), encoding="utf-8")
        outcome = "ok"
        print(json.dumps({"receipt": str(target / "receipt.json"), "exit": rc, "same_source": before == after,
                          "stdout": (target / "stdout.txt").read_text(encoding="utf-8")}))
        return rc if before == after else 2
    finally:
        # On interruption, an unobserved child exit retains the full physical disk hold.
        released = D.release(STORE, lease["rid"], outcome if proc is None or proc.poll() is not None else "unknown")
        print(json.dumps({"disk_rid": lease["rid"], "state": released["state"]}))


if __name__ == "__main__":
    raise SystemExit(main())
