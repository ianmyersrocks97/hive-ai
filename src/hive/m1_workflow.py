"""M1 declarative workflows (protocol §3.2): typed validation, enumeration, container compile, M0-style propose/refuse."""
from __future__ import annotations
import base64, hashlib, inspect, json, re
from itertools import product
from pathlib import Path
from . import experiment_compare as EC, lineage, m1_views as V, structured_verifier as SV
from .storage import _json

ROOT = Path(__file__).resolve().parents[2]
POLICY_PATH = ROOT / "configs" / "m1_campaign_policy.json"
PROTOCOL_PATH = ROOT / "docs" / "M1_PROTOCOL.md"
CAMP = "experiment/m1/campaign"
OP = {"class": "generated", "kind": "declarative_workflow"}
W_STRICT = ["parse_whole", "aggregate"]
STATS = {"docker_runs": 0}
_EACH = re.compile(r"each\(([a-z_]+)\)")


class PolicyViolation(ValueError):
    pass


def _sha(s): return hashlib.sha256(s if isinstance(s, bytes) else s.encode()).hexdigest()
def load_policy(): return json.loads(POLICY_PATH.read_text(encoding="utf-8"))
def policy_sha(): return _sha(POLICY_PATH.read_bytes())
def protocol_sha(): return _sha(PROTOCOL_PATH.read_bytes())
def canonical_digest(steps): return _sha(_json(steps))
def inventory(): return V.inventory()


def symbol_type(sym):
    """(in_type, out_type) of a symbol, or raise PolicyViolation (unknown, nested each, each of unknown)."""
    if not isinstance(sym, str):
        raise PolicyViolation(f"step must be a string, got {sym!r}")
    if sym in V.TYPES:
        return V.TYPES[sym]
    m = _EACH.fullmatch(sym)
    if m and m.group(1) in V.TYPES:
        return V.each_type(m.group(1))
    raise PolicyViolation(f"unknown or too deep symbol {sym!r}")


def validate(steps, policy=None):
    policy = policy or load_policy()
    if not isinstance(steps, list) or not policy["min_steps"] <= len(steps) <= policy["max_steps"]:
        raise PolicyViolation(f"steps must be a list of {policy['min_steps']}..{policy['max_steps']}")
    cur = policy["input_type"]
    for s in steps:
        i, o = symbol_type(s)
        if i != cur:
            raise PolicyViolation(f"type error at {s!r}: expected {i}, have {cur}")
        cur = o
    if cur != policy["output_type"]:
        raise PolicyViolation(f"workflow ends in {cur}, must end in {policy['output_type']}")


def symbols():
    return list(V.TYPES) + [f"each({n})" for n in V.TYPES]


def enumerate_legal(policy=None):
    policy = policy or load_policy()
    out = []
    for n in range(policy["min_steps"], policy["max_steps"] + 1):
        for steps in product(symbols(), repeat=n):
            try:
                validate(list(steps), policy)
            except PolicyViolation:
                continue
            out.append(list(steps))
    return sorted(out, key=lambda s: (len(s), s))  # ponytail: brute force over all 584 lists (spec-sized); prune by type if the space grows


def compile_source(steps):
    def body(mod):
        keep = [l for l in inspect.getsource(mod).splitlines()
                if not l.startswith("from __future__") and not l.rstrip().endswith("# inline-strip")]
        return "\n".join(keep) + "\n\n"
    return ("from __future__ import annotations\nimport base64, csv, hashlib, io, json, re\n\n" + body(SV) + body(V)
            + f"STEPS = {steps!r}\n\ndef apply(text, checks):\n    return container_apply(STEPS, text)\n")


def envelope(fmt, data):
    return json.dumps({"format": fmt, "source_b64": base64.b64encode(data).decode("ascii")})


def register_w_strict(store):
    prov = {"root": "P0", "incumbent": "W_strict", "steps": W_STRICT, "digest": canonical_digest(W_STRICT)}
    return lineage.register(store, compile_source(W_STRICT), [], {}, protocol_sha(), prov)


def _refuse(store, steps, reason):
    camp = store.get(CAMP)
    ref = store.put_artifact({"kind": "m1_refusal", "steps": steps, "reason": reason})
    camp["refusals"].append(ref); store.set(CAMP, camp)
    return ref


def propose(store, parent, steps):
    """Returns ('registered', genome_hash) or ('refused', artifact_ref). Refusals happen before any execution."""
    pol = load_policy()
    camp = store.get(CAMP) or {"digests": [], "proposals": 0, "refusals": []}
    camp["proposals"] += 1; store.set(CAMP, camp)
    try:
        if camp["proposals"] > pol["max_proposals"]: raise PolicyViolation("max_proposals exceeded")
        validate(steps, pol)
        d = canonical_digest(steps)
        if d in camp["digests"]: raise PolicyViolation(f"duplicate digest {d[:12]}")
    except PolicyViolation as e:
        return "refused", _refuse(store, steps, str(e))
    camp["digests"].append(d); store.set(CAMP, camp)
    prov = {"steps": steps, "digest": d, "inventory": inventory(), "policy_sha256": policy_sha(), "backend": "container",
            "limits": {"timeout_s": EC.TIMEOUT_S, "max_out": EC.MAX_OUT}, "protocol": pol["protocol"],
            "protocol_sha256": protocol_sha(), "parent": parent}
    return "registered", lineage.register(store, compile_source(steps), [parent], OP, protocol_sha(), prov, backend="container")


def execute(store, h, fmt, data):
    src = store.read_artifact(lineage.get(store, h)["body_ref"])["text"]
    STATS["docker_runs"] += 1
    return EC.run_isolated(src, envelope(fmt, data), {}, backend="container", operator_class="generated")
