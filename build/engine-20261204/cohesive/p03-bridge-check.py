"""Run the P03 bridge tests under a REAL canonical P01 disk reservation (<= 64 MiB), held by this wrapper until pytest exits. Evidence: p03-bridge-check-<id>/."""
import hashlib, json, os, subprocess, sys, time, uuid
from pathlib import Path
from hive import disk_admission as D

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
STORE = "C:/hive-work/demo/c5d"
FILES = ("src/hive/harness_bridge.py", "tests/test_harness_bridge.py", "src/hive/harness_adapter.py", "src/hive/harness_proxy.py", "src/hive/source_workflow.py",
         "src/hive/storage.py", "src/hive/resource_leases.py", "src/hive/disk_admission.py", "src/hive/operator_runtime.py")


def hashes(): return {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in FILES}


def main():
    tag = "p03-bridge-check-" + uuid.uuid4().hex[:10]; target = OUT / tag
    lease = D.reserve(STORE, tag, [{"path": str(target), "bytes": 56 << 20, "kind": "temp"}, {"path": STORE, "bytes": 4 << 20, "kind": "output", "observe_growth": False}])
    outcome, proc = "unknown", None
    try:
        before = hashes(); target.mkdir(); temp = target / "tmp"; temp.mkdir()
        argv = [sys.executable, "-m", "pytest", "tests/test_harness_bridge.py", "-q", "-p", "no:cacheprovider", "--basetemp", str(temp / "pytest"), "--junitxml", str(target / "checks.xml")] + sys.argv[1:]
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONDONTWRITEBYTECODE="1", TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp))
        started = time.time()
        with (target / "stdout.txt").open("w", encoding="utf-8") as so, (target / "stderr.txt").open("w", encoding="utf-8") as se:
            proc = subprocess.Popen(argv, cwd=ROOT, env=env, stdout=so, stderr=se); rc = proc.wait()
        after = hashes()
        rec = {"argv": argv, "start": started, "end": time.time(), "exit": rc, "disk_rid": lease["rid"], "disk_bytes_reserved": 60 << 20, "source_before": before, "source_after": after, "same_source": before == after,
               "classification": "fixture checks: injected native runner, no OpenCode/model/T3 process; real Store, real source request/receipt helpers"}
        (target / "receipt.json").write_text(json.dumps(rec, indent=2), encoding="utf-8"); outcome = "ok"
        print(json.dumps({"receipt": str(target / "receipt.json"), "exit": rc, "same_source": before == after, "stdout": (target / "stdout.txt").read_text(encoding="utf-8", errors="replace")[-3000:]}))
        return rc
    finally:
        released = D.release(STORE, lease["rid"], outcome if proc is None or proc.poll() is not None else "unknown")
        print(json.dumps({"disk_rid": lease["rid"], "state": released["state"]}))


if __name__ == "__main__":
    raise SystemExit(main())
