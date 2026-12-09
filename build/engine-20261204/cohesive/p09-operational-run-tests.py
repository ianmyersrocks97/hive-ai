"""P09 lane F focused-test runner: reserves disk under the canonical Store (scratch dir + canonical record growth), runs ONLY tests/test_operational_learning.py (or the files named in $P09_TESTS) with every
temp path redirected to the admitted scratch directory, then releases. Usage:
  PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=C:/hive-work/cmp/src python -B -X utf8 build/engine-20261204/cohesive/p09-operational-run-tests.py [extra pytest args]"""
import os
import subprocess
import sys
import time

from hive import disk_admission as DA

CAN, MIB = "C:/hive-work/demo/c5d", 1 << 20
U = "operational-" + time.strftime("%Y%m%dT%H%M%S")
base = "C:/hive-work/p09-checks/" + U
lease = DA.reserve(CAN, "p09-laneF-" + U, [{"path": base, "bytes": 256 * MIB, "kind": "temp"}, {"path": CAN, "bytes": 16 * MIB, "kind": "output", "observe_growth": False}])
print("reserved", lease["rid"], lease["state"], base, flush=True)
outcome = "error"
try:
    os.makedirs(base + "/tmp")
    env = dict(os.environ, TEMP=base + "/tmp", TMP=base + "/tmp", TMPDIR=base + "/tmp", PYTHONDONTWRITEBYTECODE="1", PYTHONPATH="C:/hive-work/cmp/src", PYTHONUTF8="1")
    env.pop("HIVE_RESOURCE_FIXTURE", None)
    t = time.time()
    r = subprocess.run([sys.executable, "-B", "-X", "utf8", "-m", "pytest", *os.environ.get("P09_TESTS", "tests/test_operational_learning.py").split(), "-p", "no:cacheprovider", "--basetemp", base + "/pytest", "--durations=0", "-q",
                        "--junitxml", base + "/junit.xml", "-o", "junit_family=xunit2", *sys.argv[1:]], cwd="C:/hive-work/cmp", env=env, capture_output=True, text=True, timeout=1500)
    open(base + "/pytest.log", "w", encoding="utf-8").write(r.stdout + "\n--- stderr ---\n" + r.stderr)
    print("rc", r.returncode, "elapsed_s", round(time.time() - t, 1), "log", base + "/pytest.log")
    print(r.stdout[-7000:])
    outcome = "ok" if r.returncode == 0 else "error"
finally:
    print("release", DA.release(CAN, lease["rid"], outcome).get("state"))
sys.exit(r.returncode)
