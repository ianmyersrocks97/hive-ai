"""A5 on the REAL pinned source: STOP mid-stage -> restart -> replay with the network physically blocked.

Phase 1 uses the real GitTransport (one real GitHub fetch) and raises STOP right after that fetch lands.
Every later phase runs with HTTPS_PROXY pointed at a dead port, so any attempted fetch would fail:
a completed/replayed run therefore proves zero duplicate network fetches.
"""
import json, os, subprocess, sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
STORE = REPO / "build/v04x/D_run/store"
MAN = REPO / "experiments/v04x/country-list-failpath.json"
PASS_MAN = REPO / "experiments/v04x/country-list-pass.json"
DEAD = {**os.environ, "HTTPS_PROXY": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9", "ALL_PROXY": "http://127.0.0.1:9"}
out = {}

def cli(*a, env=DEAD):
    p = subprocess.run([sys.executable, "-m", "hive", "--store", str(STORE), *a], capture_output=True, text=True, cwd=REPO, env=env)
    try:
        body = json.loads(p.stdout)
    except ValueError:
        body = {"stdout": p.stdout[-500:], "stderr": p.stderr[-500:]}
    return p.returncode, body

# control: the dead proxy really blocks the network
c = subprocess.run(["git", "ls-remote", "https://github.com/datasets/country-list", "HEAD"], capture_output=True, text=True, env=DEAD, timeout=60)
out["control_network_blocked"] = c.returncode != 0

PH1 = r"""
import sys, json
sys.path.insert(0, 'src')
from pathlib import Path
from hive.experiment_driver import ExperimentDriver, GitTransport
store = Path(sys.argv[1])
class StopAfterFetch(GitTransport):
    def fetch(self, *a, **k):
        n = super().fetch(*a, **k)
        (store / 'STOP').write_text('operator STOP while the stage was in flight')
        return n
t = StopAfterFetch()
r = ExperimentDriver(store, transport=t).run(sys.argv[2])
print(json.dumps({'status': r['status'], 'stage': r.get('stage'), 'net_calls': r.get('net_calls'), 'transport_calls': t.calls}))
"""
p1 = subprocess.run([sys.executable, "-c", PH1, str(STORE), str(MAN)], capture_output=True, text=True, cwd=REPO)  # REAL network, normal env
out["phase1_real_fetch_then_STOP"] = json.loads(p1.stdout.strip().splitlines()[-1]) if p1.stdout.strip() else {"error": p1.stderr[-800:]}
rc, b = cli("ooda", "run", "--manifest", str(MAN)); out["phase2_rerun_under_STOP_blocked_network"] = {"exit": rc, "status": b.get("status"), "net_calls": b.get("net_calls")}
rc, b = cli("resume"); out["phase3_resume_clears_STOP"] = {"exit": rc, "keys": sorted(b)[:3]}
rc, b = cli("ooda", "run", "--manifest", str(MAN), "--report-dir", str(REPO / "build/v04x/D_run/failpath"))
r = b.get("receipt", {})
out["phase3_restart_blocked_network"] = {"exit": rc, "status": b.get("status"), "failure_class": r.get("failure_class"), "net_calls": r.get("net_calls"),
    "fetch_attempts": r.get("fetch_attempts"), "model_dispatches": r.get("model_dispatches"), "consumption_unchanged": r.get("consumption_unchanged"),
    "effects_unknown": r.get("run_state", {}).get("effects_unknown"), "receipt_ref": b.get("receipt_ref")}
rc, b2 = cli("ooda", "run", "--manifest", str(MAN))
out["phase4_replay_blocked_network"] = {"exit": rc, "same_receipt": b2.get("receipt_ref") == b.get("receipt_ref"), "replay": {k: v for k, v in b2.get("replay", {}).items() if k != "evidence"},
    "evidence_ok": b2.get("replay", {}).get("evidence", {}).get("ok")}
rc, b3 = cli("ooda", "run", "--manifest", str(PASS_MAN))
out["phase5_pass_experiment_replay_blocked_network"] = {"exit": rc, "status": b3.get("status"), "replay": {k: v for k, v in b3.get("replay", {}).items() if k != "evidence"},
    "evidence_ok": b3.get("replay", {}).get("evidence", {}).get("ok"), "net_calls_in_receipt": b3.get("receipt", {}).get("net_calls")}
out["verify"] = {e: cli("ooda", "verify", "--experiment-id", e)[1].get("ok") for e in ("exp-country-list-0c1a9b9", "exp-failpath-02b3e31", "exp-country-list-02b3e31")}
out["ledger_file_exists"] = (STORE / "usage-ledger.jsonl").exists()
(REPO / "build/v04x/D_run/a5_real_proof.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
print(json.dumps(out, indent=2))
