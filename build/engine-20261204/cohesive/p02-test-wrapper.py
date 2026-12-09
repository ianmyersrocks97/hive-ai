"""P02 focused-test wrapper: admit bounded temp disk through P01, run pytest in a child, release after child exit.

Usage: python p02-test-wrapper.py <label> [--mib N] -- <pytest args...>
The hold is booked in the canonical accounting Store (the P01 admission authority) and owned by this wrapper process;
tests themselves use isolated fixture Stores (conftest sets HIVE_RESOURCE_FIXTURE=1). Evidence: p02-test-<label>.json/.xml.
"""
import hashlib, json, os, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
from hive import disk_admission as D  # noqa: E402
from hive.storage import Store  # noqa: E402

CANONICAL = Path("C:/hive-work/demo/c5d")
PY = "C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe"
SCRATCH = Path("C:/Users/ianmy/AppData/Local/Temp/hp02")   # short base: Windows MAX_PATH


def main():
    argv = sys.argv[1:]
    label, mib = argv[0], 128
    if "--mib" in argv[:argv.index("--")]:
        mib = int(argv[argv.index("--mib") + 1])
    args = argv[argv.index("--") + 1:]
    base = SCRATCH / label
    if base.exists():
        raise FileExistsError('preserve prior evidence; choose a new label: ' + str(base))
    base.parent.mkdir(parents=True, exist_ok=True)
    s = Store(CANONICAL)
    try:
        lease = D.reserve(s, f"cohesive-p02-tests-{label}-{int(time.time())}", [
            {"path": str(base), "bytes": mib << 20, "kind": "temp"},
            {"path": str(OUT), "bytes": 4 << 20, "kind": "output", "observe_growth": False},
            {"path": str(CANONICAL), "bytes": 4 << 20, "kind": "output", "observe_growth": False}])
    finally:
        s.close()
    xml = OUT / f"p02-test-{label}.xml"
    started = time.time()
    code, measured, outcome = None, None, "unknown"
    hashes = lambda: {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT / 'src/hive').rglob('*.py')}
    before = hashes()
    try:
        tmp = base / 'tmp'; tmp.mkdir(parents=True)
        p = subprocess.run([PY, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--basetemp={base / 'pytest'}", f"--junitxml={xml}", *args],
                           cwd=ROOT, env={**os.environ, "PYTHONPATH": os.environ.get("P02_PYTHONPATH", str(ROOT / "src")),
                           "PYTHONDONTWRITEBYTECODE": "1", "TEMP": str(tmp), "TMP": str(tmp), "TMPDIR": str(tmp)}, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=1800)
        code = p.returncode
        (OUT / f"p02-test-{label}.log").write_text(p.stdout[-60000:] + "\n--- stderr ---\n" + p.stderr[-20000:], encoding="utf-8")
        outcome = "ok"   # the child exited: no writer remains; measurement below is diagnostic only
        measured = sum(f.stat().st_size for f in base.rglob("*") if f.is_file()) if base.exists() else 0
    finally:
        s = Store(CANONICAL)
        try:
            released = D.release(s, lease["rid"], outcome)
        finally:
            s.close()
    report = {"label": label, "args": args, "exit_code": code, "elapsed_s": round(time.time() - started, 2), "junit": xml.name,
              "disk": {"rid": lease["rid"], "declared_bytes": mib << 20, "measured_basetemp_bytes": measured, "released_state": released["state"]},
              "basetemp": str(base), "source_before": before, "source_after": hashes()}
    (OUT / f"p02-test-{label}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if not k.startswith('source_')} | {'source_equal': report['source_before'] == report['source_after']}))
    return code or 0


if __name__ == "__main__":
    raise SystemExit(main())
