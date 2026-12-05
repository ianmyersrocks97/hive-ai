"""Bind exact working source and test evidence without changing runtime state."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent


def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def git(*args): return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def main():
    paths = set(git("ls-files", "src/hive").splitlines()) | {"src/hive/disk_admission.py"}
    files = {p: sha(ROOT / p) for p in sorted(paths)}
    identity = hashlib.sha256(json.dumps(files, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    tests = {p.as_posix().removeprefix(ROOT.as_posix()+"/"): sha(p) for p in sorted((ROOT / "tests").glob("test_*disk*.py"))}
    evidence = {p.name: sha(p) for p in OUT.glob("p01-*.xml")}
    for name in ("e2e-p01-final/report.json", "p01-preservation-and-cli.json", "p01-disk-review.md", "p01-disk-acceptance.md", "P01_REVIEW_RESOLUTION.md"):
        evidence[name] = sha(OUT / name)
    report = {"at": datetime.now(timezone.utc).isoformat(), "branch": git("branch", "--show-current"),
              "git_head_at_capture": git("rev-parse", "HEAD"), "source_tree_sha256": identity,
              "source_files": files, "disk_test_files": tests, "evidence_sha256": evidence,
              "scope": "all tracked src/hive plus new disk_admission.py; hashes are actual bytes read by Python, not normalized Git blob bytes"}
    (OUT / "p01-source-manifest.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({"source_files": len(files), "source_tree_sha256": identity, "manifest": str(OUT / "p01-source-manifest.json")}))


if __name__ == "__main__": main()
