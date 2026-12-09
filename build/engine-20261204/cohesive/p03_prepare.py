"""Pinned source-only reproduction; no inference and no live-source regression."""
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile

from hive import disk_admission as D

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
HISTORY = OUT.parent / "autonomous"
BASE = "ce512f7b753b9b71bde61d92e40cc2f56b198d8b"
TARGET = OUT / "p03-frozen-baseline"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    if TARGET.exists():
        raise RuntimeError("Pinned baseline already exists; inspect its receipt instead of replacing it")
    lease = D.reserve("C:/hive-work/demo/c5d", "cohesive-p03-baseline-v1",
                      [{"path": str(TARGET), "bytes": 32 << 20, "kind": "build"}])
    outcome = "unknown"
    try:
        archive = subprocess.check_output(["git", "archive", BASE, "src", "configs"], cwd=ROOT)
        TARGET.mkdir()
        (TARGET / "tmp").mkdir()
        with tarfile.open(fileobj=io.BytesIO(archive)) as stream:
            for member in stream.getmembers():
                path = (TARGET / member.name).resolve()
                if not path.is_relative_to(TARGET.resolve()) or member.issym() or member.islnk():
                    raise ValueError("unsafe pinned archive member")
            stream.extractall(TARGET, filter="data")
        checker = HISTORY / "check_maintenance_history_source.py"
        env = dict(os.environ, PYTHONPATH=str(TARGET / "src"), PYTHONDONTWRITEBYTECODE="1",
                   TEMP=str(TARGET / "tmp"), TMP=str(TARGET / "tmp"), TMPDIR=str(TARGET / "tmp"))
        argv = [sys.executable, str(checker), str(TARGET)]
        result = subprocess.run(argv, cwd=TARGET, env=env, capture_output=True, text=True,
                                encoding="utf-8", timeout=40)
        parsed = json.loads(result.stdout)
        assert result.returncode == 1 and not parsed["passed"], result.stdout + result.stderr
        assert parsed["cases"][0]["passed"], "baseline source boundary mismatch"
        assert any("snapshot was lost" in c.get("error", "") for c in parsed["cases"]), parsed
        cohort_path = HISTORY / "source-workflow-outcomes-20-47.json"
        cohort = json.loads(cohort_path.read_bytes())
        assert cohort["states"] == {"DELIVERED": 3, "FAILED": 9}
        retained = {}
        for jid in ("sj-721dc158e657", "sj-8229c79e9709", "sj-f3b2b87dfb69", "sj-a2f73d47a37b"):
            calls = Path("C:/hive-jobs") / jid / "model/model_calls.jsonl"
            rows = [json.loads(line) for line in calls.read_text(encoding="utf-8").splitlines() if line.strip()]
            identities = []
            for row in rows:
                request = json.loads(row.get("request_body") or "{}")
                response = json.loads(row.get("response_text") or "{}")
                identities.append({"requested_model": request.get("model"), "response_model": response.get("model"),
                                   "provider_request_id": response.get("id"), "status": row.get("status"),
                                   "usage": row.get("usage")})
            retained[jid] = {"calls_file": str(calls), "sha256": sha(calls), "actual_gateway_identities": identities}
        files = {p.relative_to(TARGET).as_posix(): sha(p) for p in sorted(TARGET.rglob("*")) if p.is_file()}
        report = {"at": datetime.now(timezone.utc).isoformat(), "frozen_base": BASE,
                  "scope": "Pinned src/configs archive only; no live worktree regression, no model calls",
                  "argv": argv, "exit_code": result.returncode, "checker": str(checker),
                  "checker_sha256": sha(checker), "checker_result": parsed, "stderr": result.stderr,
                  "source_files": files, "archive_bytes": len(archive),
                  "logical_bytes": sum(p.stat().st_size for p in TARGET.rglob("*") if p.is_file()),
                  "cohort": {"path": str(cohort_path), "sha256": sha(cohort_path), "states": cohort["states"],
                             "job_ids": [r["job_id"] for r in cohort["rows"]]},
                  "historical_calls": retained,
                  "new_hypothesis": "Qualify structured read/edit/check with native executable feedback. Previous short JSON replacement attempts confused the old persisted object with the newly constructed record; never repeat an unchanged failed packet. Preserve old record before replacing its slot in the existing owner-fenced transaction.",
                  "classification": "Exposed development failure, not held-out evaluation or a runtime-generated repair"}
        path = OUT / "p03-baseline-reproduction.json"
        path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        outcome = "ok"
        print(json.dumps({"receipt": str(path), "baseline_failure_reproduced": True,
                          "cases": parsed["cases"], "logical_bytes": report["logical_bytes"],
                          "historical_states": cohort["states"], "retained_calls": len(retained)}))
    finally:
        D.release("C:/hive-work/demo/c5d", lease["rid"], outcome)


if __name__ == "__main__":
    main()
