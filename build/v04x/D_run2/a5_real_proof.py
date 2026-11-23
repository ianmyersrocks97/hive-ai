"""D_run2: A5 on the REAL pinned source with the hardened driver (fresh store). One real fetch per experiment, zero model calls.

Network blocking is done with the operator-explicit proxy knob (HIVE_GIT_PROXY -> dead port): ambient HTTPS_PROXY is now ignored by design.
The pass experiment's real fetch runs under a HOSTILE ambient git environment (TLS off, github.com redirected, proxy) to show it is scrubbed.
"""
import json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
OUT = REPO / "build/v04x/D_run2"
STORE = OUT / "store"
FAIL = REPO / "experiments/v04x/country-list-failpath.json"
PASS = REPO / "experiments/v04x/country-list-pass.json"
DEAD = {**os.environ, "HIVE_GIT_PROXY": "http://127.0.0.1:9"}
HOSTILE_CFG = Path(tempfile.mkdtemp()) / "hostile.gitconfig"
HOSTILE_CFG.write_text('[url "https://evil.example/"]\n\tinsteadOf = https://github.com/\n[http]\n\tsslVerify = false\n')
HOSTILE = {**os.environ, "GIT_CONFIG_GLOBAL": str(HOSTILE_CFG), "GIT_SSL_NO_VERIFY": "1", "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.sslVerify",
           "GIT_CONFIG_VALUE_0": "false", "HTTPS_PROXY": "http://127.0.0.1:9", "ALL_PROXY": "http://127.0.0.1:9", "GIT_ASKPASS": "echo"}
out = {}


def cli(*a, env=DEAD):
    p = subprocess.run([sys.executable, "-m", "hive", "--store", str(STORE), *a], capture_output=True, text=True, cwd=REPO, env=env)
    try:
        body = json.loads(p.stdout)
    except ValueError:
        body = {"stdout": p.stdout[-500:], "stderr": p.stderr[-500:]}
    return p.returncode, body


def summary(rc, b):
    r = b.get("receipt", {})
    return {"exit": rc, "status": b.get("status"), "failure_class": r.get("failure_class"), "net_calls": r.get("net_calls", b.get("net_calls")),
            "fetch_attempts": r.get("fetch_attempts"), "model_dispatches": r.get("model_dispatches"), "consumption_unchanged": r.get("consumption_unchanged"),
            "effects_unknown": r.get("run_state", {}).get("effects_unknown"), "receipt_ref": b.get("receipt_ref"),
            "replay": {k: v for k, v in b.get("replay", {}).items() if k != "evidence"} or None,
            "evidence_ok": b.get("replay", {}).get("evidence", {}).get("ok")}


# control: the explicit dead proxy really blocks the (scrubbed-env) transport
from importlib import import_module
sys.path.insert(0, str(REPO / "src"))
GT = import_module("hive.experiment_driver").GitTransport
c = subprocess.run(["git", "-c", "http.proxy=http://127.0.0.1:9", "ls-remote", "https://github.com/datasets/country-list", "HEAD"],
                   capture_output=True, text=True, env=GT.clean_env(), timeout=60)
out["control_network_blocked_by_HIVE_GIT_PROXY"] = c.returncode != 0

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
p1 = subprocess.run([sys.executable, "-c", PH1, str(STORE), str(FAIL)], capture_output=True, text=True, cwd=REPO)  # REAL network #1 (failpath source)
out["phase1_failpath_real_fetch_then_STOP"] = json.loads(p1.stdout.strip().splitlines()[-1]) if p1.stdout.strip() else {"error": p1.stderr[-800:]}
rc, b = cli("ooda", "run", "--manifest", str(FAIL)); out["phase2_rerun_under_STOP_network_blocked"] = {"exit": rc, "status": b.get("status"), "net_calls": b.get("net_calls")}
rc, b = cli("resume"); out["phase3_resume_clears_STOP"] = {"exit": rc, "keys": sorted(b)[:3]}
rc, b = cli("ooda", "run", "--manifest", str(FAIL), "--report-dir", str(OUT / "failpath")); out["phase3_restart_network_blocked"] = summary(rc, b)
rc, b2 = cli("ooda", "run", "--manifest", str(FAIL))
out["phase4_replay_network_blocked"] = {**summary(rc, b2), "same_receipt": b2.get("receipt_ref") == b.get("receipt_ref")}
# pass experiment: REAL network #2, under a hostile ambient git environment (must be ignored)
rc, b3 = cli("ooda", "run", "--manifest", str(PASS), "--report-dir", str(OUT / "pass"), env=HOSTILE); out["phase5_pass_real_fetch_under_hostile_env"] = summary(rc, b3)
rc, b4 = cli("ooda", "run", "--manifest", str(PASS))
out["phase6_pass_replay_network_blocked"] = {**summary(rc, b4), "same_receipt": b4.get("receipt_ref") == b3.get("receipt_ref")}
out["verify"] = {e: cli("ooda", "verify", "--experiment-id", e)[1] for e in ("exp-country-list-0c1a9b9", "exp-failpath-02b3e31")}
out["verify_ok"] = {e: v.get("ok") for e, v in out["verify"].items()}

# forgery attempt on a COPY of the finished store: REJECT -> ACCEPT with recomputed body hash must now fail verify
copy = Path(tempfile.mkdtemp()) / "store"
shutil.copytree(STORE, copy)
FORGE = r"""
import sys, json
sys.path.insert(0, 'src')
from hive.storage import Store
from hive.experiment_driver import _sha
s = Store(sys.argv[1]); exp = 'exp-failpath-02b3e31'
r = dict(s.read_artifact(s.get(f'exp:{exp}:receipt')))
r.update(verdict='ACCEPT', failure_class=None, diagnosis=None); r['artifacts'] = {k: v for k, v in r['artifacts'].items() if k != 'diagnosis_ref'}
r.pop('receipt_body_sha256'); r['receipt_body_sha256'] = _sha(r)
s.set(f'exp:{exp}:receipt', s.put_artifact(r)); s.close()
"""
subprocess.run([sys.executable, "-c", FORGE, str(copy)], cwd=REPO, check=True)
p = subprocess.run([sys.executable, "-m", "hive", "--store", str(copy), "ooda", "verify", "--experiment-id", "exp-failpath-02b3e31"], capture_output=True, text=True, cwd=REPO)
fv = json.loads(p.stdout)
out["forged_receipt_copy_verify"] = {"exit": p.returncode, "ok": fv["ok"], "failed_checks": [k for k, v in fv["checks"].items() if v is False]}
out["ledger_file_exists"] = (STORE / "usage-ledger.jsonl").exists()
(OUT / "a5_real_proof.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
print(json.dumps({k: v for k, v in out.items() if k != "verify"}, indent=2))
