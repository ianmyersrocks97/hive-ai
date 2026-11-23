"""Run one HIVE CLI command with all network and model dispatch hard-blocked.

Usage: python guarded_replay.py <out.json> <hive cli args...>
Any socket connect / DNS lookup / Ollama adapter call raises and is counted.
Subprocess launches are logged (docker/git are not model calls).
"""
import io, json, socket, subprocess, sys, contextlib

out_path, argv = sys.argv[1], sys.argv[2:]
log = {"socket_attempts": [], "model_attempts": [], "subprocesses": []}


def _block(kind):
    def f(*a, **k):
        log["socket_attempts"].append([kind, repr(a)[:200]])
        raise OSError("REVIEW GUARD: network blocked")
    return f


socket.socket.connect = _block("connect")
socket.socket.connect_ex = _block("connect_ex")
socket.create_connection = _block("create_connection")
socket.getaddrinfo = _block("getaddrinfo")

_popen_init = subprocess.Popen.__init__


def _logged(self, args, *a, **k):
    log["subprocesses"].append(args if isinstance(args, str) else [str(x) for x in args])
    return _popen_init(self, args, *a, **k)


subprocess.Popen.__init__ = _logged

import hive.adapters.ollama as ollama  # noqa: E402

for name in dir(ollama):
    obj = getattr(ollama, name)
    if isinstance(obj, type):
        for meth in ("generate", "chat", "complete", "run", "__call__", "infer"):
            if meth in vars(obj):
                def trap(*a, _n=f"{name}.{meth}", **k):
                    log["model_attempts"].append(_n)
                    raise RuntimeError("REVIEW GUARD: model dispatch blocked")
                setattr(obj, meth, trap)

from hive.cli import main  # noqa: E402

buf = io.StringIO()
code = None
try:
    with contextlib.redirect_stdout(buf):
        code = main(argv)
except SystemExit as e:
    code = e.code
except Exception as e:  # record, do not hide
    log["exception"] = f"{type(e).__name__}: {e}"
log["exit_code"] = code
log["stdout"] = buf.getvalue()
with open(out_path, "w", encoding="utf-8") as fh:
    json.dump(log, fh, indent=1)
print(json.dumps({k: v for k, v in log.items() if k != "stdout"}, indent=1))
