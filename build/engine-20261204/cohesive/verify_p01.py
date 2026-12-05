"""Small P01 evidence checks; fixtures stay isolated, artifact checks are read-only."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from hive import disk_admission as D, work_orders as W
from hive.storage import Store

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    # Explicit isolated accounting; never use this env for the live smoke.
    os.environ["HIVE_RESOURCE_FIXTURE"] = "1"
    root = Path(tempfile.mkdtemp(prefix="hive-p01-cli-"))
    lease = D.reserve(root, "operator-release-check", [{"path": str(root / "out"), "bytes": 1024}])
    D.release(root, lease["rid"], "unknown")
    argv = [sys.executable, "-m", "hive", "--store", str(root), "work", "disk-release", lease["rid"],
            "--authority", "P01 fixture checker", "--evidence", "This isolated test never launched a native writer"]
    proc = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, timeout=30)
    if proc.returncode: raise RuntimeError(proc.stderr + proc.stdout)
    result = json.loads(proc.stdout)
    assert result["state"] == "RELEASED" and result["outcome"] == "confirmed"
    assert result["confirmation"]["evidence"] == argv[-1]
    preserved = []
    for name in ("artifact-a-v2-inspect.stdout.json", "artifact-b-inspect.stdout.json"):
        previous = json.loads((OUT.parent / name).read_bytes())
        for step in previous["steps"]:
            folder = Path(step["accepted"]).parent
            actual = W.manifest(folder)
            assert actual == step["output_manifest"], name
            preserved.append({"job": previous["job_id"], "accepted": step["accepted"],
                              "files": len(actual), "manifest_equal": True,
                              "native_sha256": digest(folder / "scene.blend"),
                              "preview_sha256": digest(folder / "preview.png")})
    report = {"at": datetime.now(timezone.utc).isoformat(), "fixture_store": str(root),
              "operator_cli": {"argv": argv, "returncode": proc.returncode, "result": result},
              "accepted_artifacts": preserved,
              "scope": "separate-process operator release on isolated fixture; read-only byte checks of accepted native artifacts, no new native reopen"}
    (OUT / "p01-preservation-and-cli.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"operator_cli": result["state"], "accepted_manifests_equal": len(preserved), "receipt": str(OUT / "p01-preservation-and-cli.json")}))


if __name__ == "__main__": main()
