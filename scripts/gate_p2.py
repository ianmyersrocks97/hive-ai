"""Gate P2 driver (Build Path section 6): a dummy project graduates on the real tiers, the footprint check passes, it rehydrates and passes its
smoke test, and W-5 passes (graduation killed during the archive step: no data lost, re-run resumes to completion).

  python scripts/gate_p2.py [--hot D:/hive-work/tasks] [--cold D:/Archive/hive-cold] [--out C:/hive-work/demo/gate-p2]

Writes <out>/gate_p2_receipt.json (named boolean checks + "passed"); exit 0 only if all pass. Archives stay in COLD as evidence unless over 50 MB.
Starts no model, service or Docker. The W-5 kill targets only the child PID this driver spawned."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from hive import footprint as F  # noqa: E402
from hive import graduate as G  # noqa: E402

POINTER_BYTES = hashlib.sha256(b"gate-p2").digest() * 4096  # 128 KiB "downloaded" research source
POINTER_REL, POINTER_SRC = "research/source.bin", "https://example.test/gate-p2/source.bin"
SMOKE = [sys.executable, "-c", "import os,sys; ok=os.path.getsize('research/source.bin')==%d and open('src/app.py').read().strip().endswith('42') and os.path.isfile('.git/HEAD') and os.path.isfile('node_modules/ok.txt'); sys.exit(0 if ok else 1)" % len(POINTER_BYTES)]
REBUILD = [[sys.executable, "-c", "import os; os.makedirs('node_modules',exist_ok=True); open('node_modules/ok.txt','w').write('rebuilt')"]]
DELETE = G.DELETE_DEFAULT + ("build",)
KILL_SENTINEL = "killme"


def _rm(func, path, _exc=None):
    os.chmod(path, stat.S_IWRITE)
    func(path)


def rmtree(p):
    if Path(p).exists():
        shutil.rmtree(p, onerror=_rm)


def make_project(proj, junk_mb=3):
    proj = Path(proj)
    rmtree(proj)
    for d in ("src", "node_modules/lib", "build", "research"):
        (proj / d).mkdir(parents=True)
    (proj / "src" / "app.py").write_text("ANSWER = 42\n", newline="\n")
    (proj / "src" / "util.py").write_text("def twice(x):\n    return 2 * x\n", newline="\n")
    (proj / "node_modules" / "lib" / "junk.bin").write_bytes(os.urandom(junk_mb * 1024 * 1024))
    (proj / "build" / "out.bin").write_bytes(os.urandom(junk_mb * 1024 * 1024))
    (proj / POINTER_REL).write_bytes(POINTER_BYTES)
    git = lambda *a: subprocess.run(["git", "-C", str(proj), "-c", "user.name=gate", "-c", "user.email=gate@example.test", *a], check=True, capture_output=True)
    git("init", "-q")
    git("add", "src")
    git("commit", "-q", "-m", "gate-p2 dummy")


def snap(root, skip=("node_modules", "build")):
    out = {}
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in skip]
        for f in files:
            p = Path(d, f)
            out[p.relative_to(root).as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def fetch(entry):
    assert entry["source"] == POINTER_SRC
    return POINTER_BYTES


def grad_kwargs(hot, receipt, protected, baseline):
    return dict(hot_roots=[hot], protected=protected, receipt=receipt, recipe={"smoke": SMOKE, "rebuild": REBUILD, "versions": {"python": sys.version.split()[0]}},
                pointers={POINTER_REL: POINTER_SRC}, delete=DELETE, family="gate-p2", footprint_root=hot, baseline_bytes=baseline, measure=F._walk_bytes)


def hotcache(cfg):
    s = F.footprint(cfg)
    return s["tiers"]["HOT"]["bytes"] + s["tiers"]["CACHE"]["bytes"], s


def within(base, now):
    return now <= base * 1.05 + 1  # plan: back within 5% of baseline


def child(a):
    """Subprocess: graduate, but stop dead inside step 4 (after the pack is written to pack.partial, before it is renamed)."""
    real = G.dp.pack

    def pack_then_hang(*x, **k):
        real(*x, **k)
        Path(a.sentinel).write_text("packed-partial", encoding="utf-8")
        time.sleep(600)

    G.dp.pack = pack_then_hang
    G.graduate(a.project, a.cold, a.state, **grad_kwargs(a.hot, a.receipt, json.loads(a.protected), a.baseline))


def run_gate(cfg, hot, cold, out, protected=(), junk_mb=3):
    hot, cold, out = Path(hot), Path(cold), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    hot.mkdir(parents=True, exist_ok=True)
    cold.mkdir(parents=True, exist_ok=True)
    checks, info = {}, {"started": time.strftime("%Y-%m-%dT%H:%M:%S"), "hot": str(hot), "cold": str(cold)}
    receipt = out / "test_receipt.json"
    receipt.write_text(json.dumps({"passed": True, "tests": "gate-p2 dummy precondition", "at": info["started"]}), encoding="utf-8")
    base_total, base_snap = hotcache(cfg)
    hot_base = base_snap["tiers"]["HOT"]["bytes"]
    info["baseline_hot_cache_bytes"] = base_total
    created = []
    try:
        # ---- 1. graduate -> footprint -> rehydrate + smoke
        p1 = hot / "gate-p2-dummy"
        make_project(p1, junk_mb)
        created.append(p1)
        before = snap(p1)
        st1 = out / "state-gate-p2-dummy.json"
        st1.unlink(missing_ok=True)
        shutil.rmtree(cold / p1.name, ignore_errors=True)
        row = G.graduate(p1, cold, st1, **grad_kwargs(hot, receipt, protected, hot_base))
        checks["graduated"] = row["outcome"] in ("graduated", "graduated-probe-skipped")
        checks["workspace_evicted"] = not p1.exists()
        after_total, _ = hotcache(cfg)
        info.update(after_graduate_hot_cache_bytes=after_total, ledger_row=row)
        checks["footprint_within_5pct"] = within(base_total, after_total)
        r1 = G.rehydrate(cold / p1.name, hot / "gate-p2-rehydrated", fetch=fetch)
        created.append(hot / "gate-p2-rehydrated")
        info["rehydrate"] = {k: r1[k] for k in ("ok", "files", "pointers_resolved", "pointers_failed", "rebuild", "smoke", "seconds")}
        checks["rehydrated_smoke_passes"] = bool(r1["ok"])
        checks["rehydrated_identical"] = snap(hot / "gate-p2-rehydrated") == before
        rmtree(hot / "gate-p2-rehydrated")
        # ---- 2. W-5: kill inside the archive step
        p2 = hot / "gate-p2-dummy-w5"
        make_project(p2, junk_mb)
        created.append(p2)
        h2 = snap(p2, skip=())
        before2 = snap(p2)
        st2, sent = out / "state-gate-p2-dummy-w5.json", out / KILL_SENTINEL
        st2.unlink(missing_ok=True)
        sent.unlink(missing_ok=True)
        shutil.rmtree(cold / p2.name, ignore_errors=True)
        proc = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--child", "--project", str(p2), "--cold", str(cold), "--state", str(st2), "--hot", str(hot),
                                 "--receipt", str(receipt), "--sentinel", str(sent), "--baseline", str(hot_base), "--protected", json.dumps([str(x) for x in protected])])
        t0 = time.time()
        while not sent.exists() and proc.poll() is None and time.time() - t0 < 120:
            time.sleep(0.2)
        killed_mid_archive = sent.exists() and proc.poll() is None
        proc.kill()  # our own child PID only
        proc.wait(30)
        checks["killed_during_archive_step"] = killed_mid_archive and (cold / p2.name / "pack.partial").exists() and "4" not in json.loads(st2.read_text())["done"]
        checks["no_data_lost_after_kill"] = snap(p2, skip=()) == h2
        row2 = G.graduate(p2, cold, st2, **grad_kwargs(hot, receipt, protected, hot_base))
        checks["resumed_to_completion"] = row2["outcome"] in ("graduated", "graduated-probe-skipped") and not p2.exists()
        r2 = G.rehydrate(cold / p2.name, hot / "gate-p2-rehydrated-w5", fetch=fetch)
        created.append(hot / "gate-p2-rehydrated-w5")
        checks["w5_rehydrated_identical_and_smoke"] = bool(r2["ok"]) and snap(hot / "gate-p2-rehydrated-w5") == before2
        info["w5"] = {"kill_pid_was_child": proc.pid, "ledger_row": row2}
    finally:
        for p in created:
            rmtree(p)
    end_total, _ = hotcache(cfg)
    checks["footprint_back_to_baseline_after_cleanup"] = within(base_total, end_total)
    sizes = {d.name: sum(f.stat().st_size for f in d.rglob("*") if f.is_file()) for d in (cold / "gate-p2-dummy", cold / "gate-p2-dummy-w5") if d.exists()}
    info.update(archive_bytes=sizes, final_hot_cache_bytes=end_total, finished=time.strftime("%Y-%m-%dT%H:%M:%S"))
    if sum(sizes.values()) > 50 * 1024 * 1024:
        for n in sizes:
            rmtree(cold / n)
        info["archives_removed_over_50MB"] = True
    rec = {"gate": "P2", "checks": checks, "passed": all(checks.values()), **info}
    (out / "gate_p2_receipt.json").write_text(json.dumps(rec, indent=2), encoding="utf-8")
    return rec


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--hot", default="D:/hive-work/tasks")
    ap.add_argument("--cold", default="D:/Archive/hive-cold")
    ap.add_argument("--out", default="C:/hive-work/demo/gate-p2")
    ap.add_argument("--budgets", default=str(REPO / "build/build-path-20261208/budgets.yaml"))
    ap.add_argument("--frozen", default=str(REPO / "configs/frozen_roots.json"))
    ap.add_argument("--child", action="store_true")
    for k in ("project", "state", "receipt", "sentinel", "baseline", "protected"):
        ap.add_argument("--" + k)
    a = ap.parse_args(argv)
    if a.child:
        a.baseline = int(a.baseline)
        return child(a)
    fz = json.loads(Path(a.frozen).read_text(encoding="utf-8"))
    rec = run_gate(F.load_config(a.budgets), a.hot, a.cold, a.out, protected=fz["frozen"] + fz["production"])
    print(json.dumps({"passed": rec["passed"], "checks": rec["checks"]}, indent=2))
    return 0 if rec["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
