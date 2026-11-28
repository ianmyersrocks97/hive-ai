"""c5d ops: submit manifest goals to the supervisor queue and score finished jobs against the manifest's answer sha256 (no private answer is read).

  python acceptance.py submit STORE MANIFEST LABEL ID [ID...]   -> writes runs/LABEL.json {id: job_id}
  python acceptance.py check  STORE MANIFEST LABEL              -> per id: job state, deliverable sha == answer sha, model calls; exit 1 unless all match
"""
import json, os, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENV = dict(os.environ, PYTHONPATH=str(HERE.parents[2] / "src"))


def entries(manifest):
    m = json.loads(Path(manifest).read_text(encoding="utf-8"))
    return {e["id"]: {"goal": m.get("goal"), **e} for e in (m.get("goals") or []) + (m.get("probes") or [])}


def hive(store, *args):
    r = subprocess.run([sys.executable, "-m", "hive", "--store", store, *args], capture_output=True, text=True, env=ENV, cwd=str(HERE.parents[2]))
    if r.returncode:
        raise SystemExit(f"hive {' '.join(args[:2])} failed: {r.stderr[-400:]}")
    return json.loads(r.stdout[r.stdout.index("{"):])


def submit(store, manifest, label, ids):
    es, runs = entries(manifest), {}
    for i in ids:
        e = es[i]
        srcs = []
        for inp, sc in zip(e["inputs"], e.get("scope_files") or [None] * len(e["inputs"])):
            srcs += [Path(inp).name] + ([Path(sc).name] if sc else [])
        args = ["job", "submit", e["goal"], *srcs, "--allowed-root", e.get("allowed_root") or str(Path(e["inputs"][0]).parent)]
        if e.get("deliverable"):
            args += ["--deliverable", e["deliverable"]]
        runs[i] = hive(store, *args)["job_id"]
    out = HERE / "runs" / f"{label}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"store": store, "manifest": manifest, "jobs": runs}, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(runs, indent=1))


def check(store, manifest, label):
    es, run = entries(manifest), json.loads((HERE / "runs" / f"{label}.json").read_text(encoding="utf-8"))
    rows, ok = [], True
    for i, jid in run["jobs"].items():
        r = hive(store, "job", "result", jid, "--json")
        want = es[i].get("answer_sha256")
        got = [d["sha256"] for d in r.get("deliverable") or [] if isinstance(d, dict)]
        match = want in got if want else None
        ok &= bool(match)
        rows.append({"id": i, "job": jid, "state": r["state"], "answer_match": match, "model_calls": (r.get("actual_usage") or {}).get("model_calls"),
                     "elapsed_s": (r.get("actual_usage") or {}).get("elapsed_s"), "reason": (r.get("reason") or "")[:160]})
    print(json.dumps(rows, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    cmd, *a = sys.argv[1:]
    sys.exit(submit(a[0], a[1], a[2], a[3:]) if cmd == "submit" else check(*a))
