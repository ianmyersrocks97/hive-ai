"""SHA-256 manifest of frozen originals (Build Path P0-3).

usage: python scripts/freeze_manifest.py OUT.jsonl ROOT [ROOT ...]
       python scripts/freeze_manifest.py --verify OUT.jsonl
One JSON row per file: path, bytes, mtime_ns, sha256. --verify re-hashes and
prints every changed/missing file; exit 1 if any.
"""
import hashlib, json, os, sys


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def build(out, roots):
    n = 0
    with open(out, "w", encoding="utf-8", newline="\n") as w:
        for root in roots:
            for d, _, files in os.walk(root):
                for name in sorted(files):
                    p = os.path.join(d, name)
                    try:
                        st = os.stat(p)
                        row = {"path": p.replace("\\", "/"), "bytes": st.st_size,
                               "mtime_ns": st.st_mtime_ns, "sha256": sha(p)}
                    except OSError as e:
                        row = {"path": p.replace("\\", "/"), "error": str(e)}
                    w.write(json.dumps(row) + "\n")
                    n += 1
    print(f"{n} files -> {out}")


def verify(out):
    bad = 0
    for line in open(out, encoding="utf-8"):
        r = json.loads(line)
        if "sha256" not in r:
            continue
        p = r["path"]
        if not os.path.exists(p):
            print("MISSING", p); bad += 1
        elif os.path.getsize(p) != r["bytes"] or sha(p) != r["sha256"]:
            print("CHANGED", p); bad += 1
    print("changed/missing:", bad)
    return bad


if __name__ == "__main__":
    if sys.argv[1] == "--verify":
        sys.exit(1 if verify(sys.argv[2]) else 0)
    build(sys.argv[1], sys.argv[2:])
