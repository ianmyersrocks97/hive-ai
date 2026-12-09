"""Process-safe identity probe for a staged local web app (register with `hive workflow target-register`).

argv: <staged_dir> [<server_pid_file>]
stdout: {"target", "build", "session"} where build = sha256 over the staged files (path + bytes) and session = the
serving process pid + its Windows/POSIX start token (hive.storage._start_token; never os.kill(pid, 0)). A rebuilt
bundle or a restarted/replaced server is a new reconnect generation, so an action bound to the old one refuses.
Exit 1 (no identity) when the staged dir is missing or the recorded server is not alive with that start token.
"""
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[5] / "src"))   # C:/hive-work/cmp/src, independent of the caller's env
from hive.storage import _start_token  # noqa: E402

root = Path(sys.argv[1]).resolve()
if not root.is_dir():
    sys.exit(1)
h = hashlib.sha256()
for f in sorted(p for p in root.rglob("*") if p.is_file()):
    h.update(f.relative_to(root).as_posix().encode() + b"\0" + hashlib.sha256(f.read_bytes()).digest())
ident = {"target": str(root), "build": h.hexdigest(), "session": None}
if len(sys.argv) > 2:
    rec = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))   # {"pid": int, "token": str} written by the server launcher
    if _start_token(rec["pid"]) != rec["token"]:
        sys.exit(1)
    ident["session"] = {"pid": rec["pid"], "token": rec["token"]}
print(json.dumps(ident, sort_keys=True))
