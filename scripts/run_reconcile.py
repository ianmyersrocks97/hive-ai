#!/usr/bin/env python3
"""Write <run_dir>/reconciliation.json + RECONCILIATION.md from a project run's evidence. Read-only on evidence; safe to re-run."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from hive import run_record as RR  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir")
    ap.add_argument("--harness", help="harness dir (default: derived like project_run.harness_root)")
    a = ap.parse_args(argv)
    run = Path(a.run_dir)
    if not (run / "state.json").is_file():
        sys.exit("no state.json in %s" % run)
    rec = RR.build_record(run, a.harness)
    (run / "reconciliation.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")
    (run / "RECONCILIATION.md").write_text(RR.render_markdown(rec), encoding="utf-8")
    print("wrote %s: %d rounds, %d segments" % (run, len(rec["rounds"]), len(rec["segments"])))


if __name__ == "__main__":
    main()
