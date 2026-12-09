"""Book surviving receipts from earlier deleted scratch attempts; never dispatch, renew or refund anything."""
import hashlib
import json
import math
from pathlib import Path
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))
from hive import resource_leases as R, m2_model as M
from hive.storage import Store
from hive.usage_ledger import HostedLedger

receipt_dir = ROOT / "build/function-first/receipts"
proposed = json.loads((receipt_dir / "older-scratch-reconciliation.proposed.json").read_text())
applied_path = receipt_dir / "older-scratch-reconciliation.applied.json"
if applied_path.exists():
    previous = json.loads(applied_path.read_text())
    assert all(R.operation(None, item["operation_key"])["state"] == "SETTLED" for item in proposed["rows"])
    print(json.dumps({"already_applied": True, "no_writes_or_model_calls": True,
                      "historical_attempts_booked": len(previous["gateway_bypass_attempts_booked"])}))
    raise SystemExit(0)
before = R.status(None)
booked = []
for item in proposed["rows"]:
    if R.operation(None, item["operation_key"]):
        continue
    raw = Path(item["log"]).read_text().splitlines()[item["row"]]
    evidence = json.loads(raw)
    assert evidence["request_sha256"] == item["request_sha256"]
    assert evidence["usage"]["prompt_tokens"] == item["prompt_tokens"]
    assert evidence["usage"]["completion_tokens"] == item["output_tokens"]
    lease = R.reserve(None, item["operation_key"], item["prompt_tokens"], item["output_tokens"],
                      math.ceil(item["active_seconds_upper_bound"]), category="local_inference")
    R.settle(None, lease["rid"], item["prompt_tokens"], item["output_tokens"],
             item["active_seconds_upper_bound"], "historical_reconciled")
    s = Store(R.canonical_root())
    try:
        record = s.get(R.LEASE + lease["rid"])
        record["historical_evidence"] = dict(item, log_row_sha256=hashlib.sha256(raw.encode()).hexdigest(),
                                           duration_kind="conservative upper bound", no_new_request=True)
        s.set(R.LEASE + lease["rid"], record)
    finally:
        s.close()
    booked.append(lease["rid"])

# Five old urllib calls were recorded by resource leases but bypassed Model.call's
# campaign-attempt ledger. Append them once; they consume the existing caps.
b2 = json.loads((receipt_dir / "B2_scratch_call_reconciliation.json").read_text())
scratch = Store(b2["scratch_store"])
try:
    missed = [scratch.get(R.LEASE + row["rid"]) for row in b2["bypassed_gateway"]]
finally:
    scratch.close()
missed.append(R.operation(None, "cap-continuation:cap-d-ad51df7f5198b8d4f166"))
assert all(row and row["state"] == "SETTLED" for row in missed)
limits = M.campaign_limits()
ledger = HostedLedger(limits["_path"], {})
attempts_before = M.campaign_attempts()
reconciled = []
with ledger.locked():
    ledger.check()
    rows = M._attempt_rows(ledger.path)
    known = {row.get("reconciled_resource_lease") for row in rows if row.get("kind") == "reserve"}
    for lease in missed:
        if lease["rid"] in known:
            continue
        aid = uuid.uuid5(uuid.NAMESPACE_URL, "hive-historical:" + lease["rid"]).hex
        day = max(0, int((lease["reserved_at"] - limits["_t0"]) // 86400))
        ledger.append({"kind": "reserve", "id": aid, "day": day, "ts": lease["reserved_at"],
                       "model": "openai/gpt-oss-20b", "reconciled_resource_lease": lease["rid"],
                       "historical_reconciliation": True, "recorded_at": time.time(),
                       "note": "Actual earlier local call; no new request, no new allowance, existing attempt caps consume this row"})
        ledger.append({"kind": "outcome", "id": aid, "status": "ok", "historical_reconciliation": True})
        known.add(lease["rid"])
        reconciled.append(aid)
    ledger.check()

after = R.status(None)
assert not after["live_leases"] and not after["unknown_leases"]
result = {"schema": "hive-historical-usage-reconciliation-v1", "no_new_model_calls": True,
          "resource_leases_booked": booked, "surviving_trace_totals": proposed["totals"],
          "active_time_is_conservative_upper_bound": True, "gateway_bypass_attempts_booked": reconciled,
          "before": before, "after": after, "attempts_before": attempts_before, "attempts_after": M.campaign_attempts()}
s = Store(R.canonical_root())
try:
    ref = s.put_artifact(result)
    s.set("resources/import/older-scratch-20261129", {"receipt_ref": ref, "booked": booked, "attempts": reconciled})
finally:
    s.close()
(receipt_dir / "older-scratch-reconciliation.applied.json").write_text(json.dumps(result, indent=2) + "\n")
print(json.dumps({"resource_calls_booked": len(booked), "historical_attempts_booked": len(reconciled),
                  "remaining": after["remaining"], "attempts": result["attempts_after"], "receipt_ref": ref}, indent=2))
