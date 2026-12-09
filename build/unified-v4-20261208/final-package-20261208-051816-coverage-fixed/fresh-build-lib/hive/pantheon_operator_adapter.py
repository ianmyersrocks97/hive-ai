"""Thin registered-subprocess packet adapter for the six HIVE v4 deterministic operators.

This file is executed by the EXISTING work-order subprocess machinery (`work_orders._command`) as
``python -I pantheon_operator_adapter.py run|verify <tool_id> <operator source path>`` with the executor's packet on stdin.
It has no queue, state machine, lease, retry, clock or policy of its own. Standard library only (it must run under ``-I``
without the ``hive`` package); the operator module is loaded from the pinned source path named in the registry argv, never by
import search. Registry pins hash this file, that operator source and the Python executable; the descriptor therefore
changes (and dispatch refuses) when any of them drifts.

run     reads exactly one frozen payload ``<packet.input>/step-N.input.json`` (name fixed by the bound mapping, fixed
        pattern, no links, bounded), evaluates it with the operator's own command-line entry (so malformed JSON, floats and
        duplicate keys become explicit refusal envelopes) and writes the canonical ``envelope.json`` byte-for-byte as the
        operator emitted it. Operator refusal is exit 0 with a ``refused`` envelope: the OBSERVER, not the exit code, decides.
verify  the observer. Never accepts a refusal. Checks the envelope schema, tool identity, live module/spec fingerprints,
        that the recorded input hashes match the frozen payload, that ``result_sha256`` matches the recorded result, and that a
        fresh pure evaluation of the same payload reproduces the file exactly. Returns {ok, discrepancy, facts}.

No argument, environment variable or path from the caller selects anything: the operator, tool id and payload name come from
the registry argv and the bound step. Nothing here mints a claim, VER marker, grant or qualification.
"""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import re
import stat
import sys
import types
from pathlib import Path

SCHEMA = "hive-pantheon-adapter-v1"
ENVELOPE_FILE = "envelope.json"
INPUT_NAME = re.compile(r"step-[1-9][0-9]{0,1}\.input\.json")
TOOLS = ("pantheon.arith", "pantheon.pyast", "pantheon.lexrank", "pantheon.fields", "pantheon.contradict", "pantheon.docparse")
MAX_PAYLOAD = 2 * 64 * 1024   # same ceiling the operator's own file reader applies
MAX_PACKET = 64 * 1024
REGISTRY_DIR, REGISTRY_FILE = "pantheon-operators", "registry.json"


class AdapterRefused(Exception):
    """Packet/identity problem: exit 3, nothing written."""


def _canon(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _sha(data):
    return hashlib.sha256(data if isinstance(data, bytes) else _canon(data).encode("utf-8")).hexdigest()


def _linked(path):
    st = os.lstat(path)
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def _load(path):
    """Execute the pinned operator source exactly as hashed. A swap between hash and load is detected."""
    p = Path(path)
    if p.name != "pantheon_operators.py" or not p.is_file() or _linked(p):
        raise AdapterRefused("operator source must be the plain file pantheon_operators.py")
    digest = _sha(p.read_bytes())
    spec = importlib.util.spec_from_file_location("hive_pantheon_operators_pinned", p)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    if module.MODULE_SHA256 != digest:
        raise AdapterRefused("operator source changed while loading")
    return module


def _packet():
    raw = sys.stdin.buffer.read(MAX_PACKET + 1)
    if len(raw) > MAX_PACKET:
        raise AdapterRefused("packet exceeds bounded size")
    try:
        packet = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeError):
        raise AdapterRefused("packet is not JSON") from None
    if not isinstance(packet, dict) or not all(isinstance(packet.get(k), str) for k in ("input", "artifact", "action")):
        raise AdapterRefused("packet lacks input/artifact/action")
    args = packet.get("args")
    if not isinstance(args, dict) or set(args) != {"input"} or not isinstance(args["input"], str) or not INPUT_NAME.fullmatch(args["input"]):
        raise AdapterRefused("step args must be exactly {\"input\": \"step-N.input.json\"}; no other argument is accepted")
    if packet["action"] != "run":
        raise AdapterRefused("only the run action exists")
    artifact = Path(packet["artifact"])
    if artifact.name != ENVELOPE_FILE or not artifact.parent.is_dir():
        raise AdapterRefused("artifact must be envelope.json in the executor's attempt folder")
    return packet, artifact


def _payload(packet):
    root = Path(packet["input"])
    if not root.is_dir() or _linked(root):
        raise AdapterRefused("declared input scope must be a plain directory")
    path = root / packet["args"]["input"]
    try:
        if _linked(path) or not path.is_file() or path.resolve().parent != root.resolve():
            raise AdapterRefused("frozen input payload must be a plain file directly under the declared input scope")
        data = path.read_bytes()
    except OSError:
        raise AdapterRefused("frozen input payload is unreadable") from None
    if len(data) > MAX_PAYLOAD:
        raise AdapterRefused("frozen input payload exceeds the bounded size")
    return path, data


def _fresh(module, tool, path):
    """The operator's own command-line entry, stdout captured: the bytes a real operator process would emit."""
    sink, real = io.BytesIO(), sys.stdout
    sys.stdout = types.SimpleNamespace(buffer=sink, write=lambda _s: None)
    try:
        code = module.main([tool, str(path)])
    finally:
        sys.stdout = real
    if code != 0:
        raise AdapterRefused("operator entry failed")
    return sink.getvalue()


def run(tool, operator):
    if tool not in TOOLS:
        raise AdapterRefused("unknown tool")
    module = _load(operator)
    packet, artifact = _packet()
    path, _ = _payload(packet)
    if artifact.exists():
        raise AdapterRefused("envelope.json already exists; attempts never overwrite")
    data = _fresh(module, tool, path)
    with artifact.open("xb") as f:
        f.write(data)
    env = json.loads(data)
    return {"schema": SCHEMA, "tool_id": tool, "status": env["status"], "envelope_sha256": _sha(data), "input_name": packet["args"]["input"]}


def _observation(ok, discrepancy, facts):
    return {"ok": ok, "discrepancy": discrepancy, "facts": facts}


def verify(tool, operator):
    if tool not in TOOLS:
        raise AdapterRefused("unknown tool")
    module = _load(operator)
    packet, artifact = _packet()
    path, payload = _payload(packet)
    facts = {"adapter": SCHEMA, "tool_id": tool, "input_name": packet["args"]["input"], "input_file_sha256": _sha(payload)}
    try:
        raw = artifact.read_bytes()
        env = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, UnicodeError):
        return _observation(False, "envelope.json is missing or is not valid JSON", facts)
    facts["envelope_sha256"] = _sha(raw)
    meta = module.tool_metadata(tool)
    if not isinstance(env, dict) or env.get("schema") != module.ENVELOPE_SCHEMA or env.get("tool_id") != tool or env.get("status") not in ("ok", "refused"):
        return _observation(False, "envelope schema, tool identity or status is wrong", facts)
    man = env.get("manifest") if isinstance(env.get("manifest"), dict) else {}
    fp = man.get("fingerprint") if isinstance(man.get("fingerprint"), dict) else {}
    live = {"module_sha256": module.MODULE_SHA256, "spec_sha256": meta["spec_sha256"]}
    facts.update(operator=man.get("operator"), module_sha256=fp.get("module_sha256"), spec_sha256=fp.get("spec_sha256"), status=env["status"],
                 input_canonical_sha256=(man.get("input") or {}).get("canonical_sha256"), result_sha256=man.get("result_sha256"))
    if man.get("operator") != meta["operator"] or man.get("capability") != meta["capability"] or any(fp.get(k) != v for k, v in live.items()):
        return _observation(False, "envelope tool identity or fingerprint differs from the pinned operator", facts)
    body = env["result"] if env["status"] == "ok" else env["refusal"]
    if man.get("result_sha256") != _sha(body) or (env["status"] == "ok") != (env.get("refusal") is None and env.get("result") is not None):
        return _observation(False, "recorded result hash does not match the envelope body", facts)
    info = man.get("input") if isinstance(man.get("input"), dict) else {}
    if info.get("canonical_sha256") is None:
        # malformed input: the operator recorded the raw file hash instead
        raw_files = info.get("raw") if isinstance(info.get("raw"), list) else []
        if env["status"] != "refused" or not any(isinstance(r, dict) and r.get("sha256") == facts["input_file_sha256"] for r in raw_files):
            return _observation(False, "envelope does not bind the frozen input payload", facts)
    fresh = _fresh(module, tool, path)
    if fresh != raw:
        return _observation(False, "envelope differs from a fresh pure evaluation of the frozen payload", facts)
    if env["status"] == "refused":
        facts["refusal_code"] = env["refusal"]["code"]
        return _observation(False, "operator refused: %s: %s" % (env["refusal"]["code"], str(env["refusal"]["message"])[:300]), facts)
    return _observation(True, "", facts)


# ------------------------------------------------------------------ registry for the existing work-order registry loader
def operator_source():
    return Path(__file__).resolve().with_name("pantheon_operators.py")


def registry_document(adapter=None, operator=None):
    """The ordinary work-order registry JSON (capabilities + argv) with ABSOLUTE paths to this installation's adapter and operator
    source (checkout or installed package alike; nothing relative to a repository layout). The loader pins the registry file, this
    adapter, the operator source and Python."""
    adapter = Path(adapter or __file__).resolve()
    operator = Path(operator or operator_source()).resolve()
    spec = _load(operator)

    ref = str
    caps = {}
    for t in spec.list_tools():
        tool = t["tool_id"]
        argv = lambda verb: ["{python}", "-I", ref(adapter), verb, tool, ref(operator)]
        caps[tool] = {"file": ENVELOPE_FILE, "expect": "hive-pantheon-operator-result-v1 envelope for %s; observer rejects refusals" % tool,
                      "actions": {"run": argv("run")}, "verify": argv("verify"), "timeout_s": 30, "repeat_safe": True, "can_revise": False,
                      "pantheon_operator": {"operator": t["operator"], "capability": t["capability"], "spec_sha256": t["spec_sha256"]}}
    return {"schema": "hive-pantheon-operator-registry-v1", "capabilities": caps}


def ensure_registry(store_root):
    """Deterministically (re)write the Store-local registry the bound-job submit path uses. Idempotent: identical bytes are not
    rewritten. Content is derived from this checkout's adapter/operator paths only; no caller input."""
    folder = Path(store_root) / REGISTRY_DIR
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / REGISTRY_FILE
    data = (json.dumps(registry_document(), indent=1, sort_keys=True) + "\n").encode("utf-8")
    if not path.is_file() or path.read_bytes() != data:
        tmp = folder / (REGISTRY_FILE + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)
    return path


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    try:
        if len(argv) == 3 and argv[0] in ("run", "verify"):
            out = (run if argv[0] == "run" else verify)(argv[1], argv[2])
            sys.stdout.buffer.write((_canon(out) + "\n").encode("utf-8"))
            return 0
        if len(argv) == 2 and argv[0] == "write-registry":   # operator convenience: python -m hive.pantheon_operator_adapter write-registry DIR
            print(ensure_registry(argv[1]))
            return 0
    except AdapterRefused as exc:
        sys.stderr.write("adapter refused: %s\n" % exc)
        return 3
    sys.stderr.write("usage: pantheon_operator_adapter.py run|verify <tool_id> <operator source> | write-registry <dir>\n")
    return 2


if __name__ == "__main__":
    sys.exit(main())
