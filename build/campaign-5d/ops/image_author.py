"""c5d ops: open + run the operator-authored image.asset-match experiment in the campaign store (EXTERNAL_DEVELOPER body, 0 model calls).
Stops at the gate result. The sealed real holdout and the signed admission are separate, explicit steps."""
import hashlib, json, sys
from hive import discovery as D
from hive.storage import Store

store, body_path = sys.argv[1], sys.argv[2]
body = D._read_lf(body_path)
s = Store(store)
try:
    env = next(e["frozen"]["environment"] for e in D.experiments(s) if e["exp_id"] == "d-8a53d5b33dda6d7f9991")
    exp = D.open_authored(s, "image.asset-match", "c5d WO-04 external developer", body, env)["exp_id"]
finally:
    s.close()
rec = D.run_experiment(store, exp)
print(json.dumps({"exp_id": exp, "state": rec["state"], "reason": rec.get("reason"), "body_sha256": hashlib.sha256(body.encode()).hexdigest(),
                  "environment_id": env["id"]}))
