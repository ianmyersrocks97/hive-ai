"""Read-only: tie the earlier B-lane scratch run (store C:/hive-work/demo/b-learning, ~100 active s) to its actual leases and split stub from real local-model calls, so the runtime lane can
migrate the real numbers into canonical accounting. Opens the stores with sqlite mode=ro; writes only the receipt JSON. Usage: python scripts/b2_reconcile_scratch.py"""
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRATCH, C5D = Path("C:/hive-work/demo/b-learning"), Path("C:/hive-work/demo/c5d")
OUT = ROOT / "build" / "function-first" / "receipts" / "B2_scratch_call_reconciliation.json"


def ro(path):
    db = sqlite3.connect(f"file:{(path / 'hive.sqlite3').as_posix()}?mode=ro", uri=True, timeout=10)
    return lambda k: (lambda r: json.loads(r[0]) if r else None)(db.execute("SELECT value FROM kv WHERE key=?", (k,)).fetchone()), db


def leases(get, prefix="resources/"):
    return [get(prefix + "lease/" + r) for r in (get(prefix + "index") or [])]


def classify(l):
    """stub = the loopback stub model (its usage is the constant 700/90 the stub reports, and it answers in ~0.03 s); real_gateway = a source_call lease answered by gpt-oss;
    real_direct = a skill-improve lease whose model call went straight to LM Studio over urllib (leased but outside the m2_model gateway); training = local_training (no model)."""
    u = l["settled_usage"]
    if l["category"] == "local_training":
        return "training_no_model"
    if l["op_key"].startswith("skill-improve:") or l["op_key"].startswith("cap-continuation:"):
        return "real_direct_urllib_bypassed_gateway"
    if (u["in"], u["out"]) == (700, 90) and u["active_s"] < 1:
        return "stub"
    return "real_gateway"


def total(rows):
    return {"leases": len(rows), "in": sum(r["settled_usage"]["in"] for r in rows), "out": sum(r["settled_usage"]["out"] for r in rows), "active_s": round(sum(r["settled_usage"]["active_s"] for r in rows), 3)}


def main():
    get, db = ro(SCRATCH)
    ls = [l for l in leases(get) if l and l["state"] == "SETTLED"]
    groups = {}
    for l in ls:
        groups.setdefault(classify(l), []).append(l)
    usage = get("resources/usage")
    c5, c5db = ro(C5D)
    c5leases = [l for l in leases(c5) if l]
    rcpt = {"kind": "B2_scratch_call_reconciliation", "source": "read-only sqlite (mode=ro) of the scratch store and of the c5d store",
            "scratch_store": str(SCRATCH), "scratch_settled_total": usage["settled"], "scratch_leases_total": len(ls), "by_class": {k: total(v) for k, v in sorted(groups.items())},
            "check": {"sum_of_classes_active_s": round(sum(total(v)["active_s"] for v in groups.values()), 3), "store_settled_active_s": usage["settled"]["active_s"]},
            "real_local_model_total": total(groups.get("real_gateway", []) + groups.get("real_direct_urllib_bypassed_gateway", [])),
            "stub_total": total(groups.get("stub", [])),
            "bypassed_gateway": [{"op_key": l["op_key"], "rid": l["rid"], "usage": l["settled_usage"], "reservation": {"in": l["in"], "out": l["out"], "timeout_s": l["timeout_s"]}}
                                 for l in groups.get("real_direct_urllib_bypassed_gateway", [])],
            "real_gateway_leases": [{"op_key": l["op_key"], "rid": l["rid"], "usage": l["settled_usage"]} for l in groups.get("real_gateway", [])],
            "note": ("These leases were booked on the scratch store's OWN pre-canonical amendment, so none of it is in the canonical c5d envelope. real_local_model_total is the exact amount of real "
                     "gpt-oss work (in tokens, out tokens, active seconds) the runtime lane can migrate if the overseer decides that scratch work counts against the campaign; stub_total is "
                     "loopback-stub usage and must stay separate. The 4 'bypassed' leases were real LM Studio calls made with urllib around m2_model (no attempt log, no weight/loaded check); "
                     "their usage was leased and settled but not gateway-logged. That path is removed in B2."),
            "c5d_learning_lease": [{"op_key": l["op_key"], "rid": l["rid"], "state": l["state"], "usage": l.get("settled_usage"), "category": l["category"]} for l in c5leases if l["op_key"].startswith(("cap-continuation", "skill-improve"))],
            "c5d_note": "the cap continuation ranking call on c5d (781 in / 82 out, 0.78 s) also went through the old urllib path but under a real lease in the c5d store; it is already inside c5d accounting."}
    OUT.write_text(json.dumps(rcpt, indent=1), encoding="utf-8")
    print(json.dumps({k: rcpt[k] for k in ("by_class", "check", "real_local_model_total", "stub_total")}, indent=1))


if __name__ == "__main__":
    sys.exit(main())
