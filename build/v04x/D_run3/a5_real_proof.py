"""D_run3: A5 + security follow-ups on the REAL pinned source (fresh store). Zero model calls.

Per experiment now: TWO real requests (trees-only commit fetch, then ONE explicit fetch of the path's blob oid) instead of one
`--filter=blob:limit` fetch that pulled every small blob. Anchored verify (`ooda verify --manifest`) is exercised for both runs.
The network block in the STOP/restart/replay phases uses the operator-explicit HIVE_GIT_PROXY dead port (ambient proxies are ignored by design).
The store under D_run3/store stays on disk but is git-ignored (D_REVIEW #11).
"""
import json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
OUT = REPO / "build/v04x/D_run3"
STORE = OUT / "store"
FAIL = REPO / "experiments/v04x/country-list-failpath.json"
PASS = REPO / "experiments/v04x/country-list-pass.json"
DEAD = {**os.environ, "HIVE_GIT_PROXY": "http://127.0.0.1:9"}
out = {}
assert not STORE.exists(), "fresh store required"


def cli(*a, env=DEAD, store=STORE):
    p = subprocess.run([sys.executable, "-m", "hive", "--store", str(store), *a], capture_output=True, text=True, cwd=REPO, env=env)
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


def repo_bytes(store):
    """Object data actually on disk per experiment repo (packs + idx + loose): the real fetched volume."""
    res = {}
    for repo in sorted(Path(store).glob("experiments/*/repo")):
        files = [f for f in (repo / "objects").rglob("*") if f.is_file()]
        res[repo.parent.name] = {"object_files": len(files), "pack_bytes": sum(f.stat().st_size for f in files if f.suffix == ".pack"),
                                 "all_object_bytes": sum(f.stat().st_size for f in files)}
    return res


sys.path.insert(0, str(REPO / "src"))
from importlib import import_module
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
p1 = subprocess.run([sys.executable, "-c", PH1, str(STORE), str(FAIL)], capture_output=True, text=True, cwd=REPO)  # REAL network: failpath source
out["phase1_failpath_real_fetch_then_STOP"] = json.loads(p1.stdout.strip().splitlines()[-1]) if p1.stdout.strip() else {"error": p1.stderr[-800:]}
rc, b = cli("ooda", "run", "--manifest", str(FAIL)); out["phase2_rerun_under_STOP_network_blocked"] = {"exit": rc, "status": b.get("status"), "net_calls": b.get("net_calls")}
rc, b = cli("resume"); out["phase3_resume_clears_STOP"] = {"exit": rc, "keys": sorted(b)[:3]}
rc, b = cli("ooda", "run", "--manifest", str(FAIL), "--report-dir", str(OUT / "failpath")); out["phase3_restart_network_blocked"] = summary(rc, b)
rc, b2 = cli("ooda", "run", "--manifest", str(FAIL))
out["phase4_replay_network_blocked"] = {**summary(rc, b2), "same_receipt": b2.get("receipt_ref") == b.get("receipt_ref")}
rc, b3 = cli("ooda", "run", "--manifest", str(PASS), "--report-dir", str(OUT / "pass"), env={**os.environ})  # REAL network: pass source, plain env
out["phase5_pass_real_fetch"] = summary(rc, b3)
rc, b4 = cli("ooda", "run", "--manifest", str(PASS))
out["phase6_pass_replay_network_blocked"] = {**summary(rc, b4), "same_receipt": b4.get("receipt_ref") == b3.get("receipt_ref")}

# anchored verify (DF #1 / D #8): the operator's own manifest files + the canonical allowlist
EXPS = {"exp-country-list-0c1a9b9": PASS, "exp-failpath-02b3e31": FAIL}
out["verify_unanchored"] = {e: {k: v for k, v in cli("ooda", "verify", "--experiment-id", e)[1].items() if k in ("ok", "anchored")} for e in EXPS}
av = {e: cli("ooda", "verify", "--experiment-id", e, "--manifest", str(m)) for e, m in EXPS.items()}
out["verify_anchored"] = {e: {"exit": rc, "ok": v.get("ok"), "anchored": v.get("anchored"), "all_checks": v.get("checks")} for e, (rc, v) in av.items()}
# control: a weakened manifest under the same id must NOT anchor
weak = json.loads(FAIL.read_text(encoding="utf-8-sig")); weak["checks"]["forbid_pattern"] = "(?!x)x"
wf = Path(tempfile.mkdtemp()) / "weak.json"; wf.write_text(json.dumps(weak), encoding="utf-8")
rc, wv = cli("ooda", "verify", "--experiment-id", "exp-failpath-02b3e31", "--manifest", str(wf))
out["verify_weakened_manifest_control"] = {"exit": rc, "ok": wv.get("ok"), "anchored": wv.get("anchored"),
                                          "failed_checks": [k for k, v in wv.get("checks", {}).items() if v is False]}

# repo-local git config (DF #2) on the REAL transport + real git: refused before any network request
scratch = Path(tempfile.mkdtemp()) / "hostile.git"
subprocess.run(["git", "init", "--bare", "-q", "--template=", str(scratch)], check=True, capture_output=True)
for k, v in (("http.https://github.com/.sslVerify", "false"), ("url.https://evil.example/.insteadOf", "https://github.com/")):
    subprocess.run(["git", f"--git-dir={scratch}", "config", "--local", k, v], check=True, capture_output=True)
t = GT()
try:
    t.fetch("https://github.com/datasets/country-list", "0c1a9b92ab08d49c2e5151e83184357e3cdd5e9a", scratch, 65536, path="data.csv")
    out["hostile_local_config"] = {"refused": False, "calls": t.calls}
except Exception as exc:  # noqa: BLE001
    out["hostile_local_config"] = {"refused": type(exc).__name__ == "PermanentFetchError", "calls": t.calls, "message": str(exc)[:200]}

# forged receipt copy still fails (regression of D_run2 check)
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
rc, fv = cli("ooda", "verify", "--experiment-id", "exp-failpath-02b3e31", "--manifest", str(FAIL), store=copy)
out["forged_receipt_copy_verify"] = {"exit": rc, "ok": fv["ok"], "anchored": fv["anchored"], "failed_checks": [k for k, v in fv["checks"].items() if v is False]}

# backward compatibility: the committed D_run2 store (frozen before module hashes existed) still verifies (on a copy)
old = Path(tempfile.mkdtemp()) / "store"
shutil.copytree(REPO / "build/v04x/D_run2/store", old)
out["old_D_run2_store_copy_verify"] = {e: {k: v for k, v in cli("ooda", "verify", "--experiment-id", e, store=old)[1].items() if k in ("ok", "anchored")} for e in EXPS}

# real fetched volume: old method (D_run2, blob:limit) vs new (D_run3, trees-only + one blob)
out["fetched_bytes_before_D_run2"] = repo_bytes(REPO / "build/v04x/D_run2/store")
out["fetched_bytes_after_D_run3"] = repo_bytes(STORE)
out["ledger_file_exists"] = (STORE / "usage-ledger.jsonl").exists()
(OUT / "a5_real_proof.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
print(json.dumps({k: v for k, v in out.items() if k not in ("verify_anchored",)}, indent=2))
