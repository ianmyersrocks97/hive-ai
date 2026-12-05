"""Independent behavioral check for the observed occupied-slot readiness defect."""
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(sys.argv[1]).resolve() / "src"))
from hive import resource_leases as R
from hive.storage import Store

checks = []
for campaign in (False, True):
    with tempfile.TemporaryDirectory(prefix="hive-readiness-check-") as folder:
        store = Store(folder)
        try:
            R.ensure_amendment(store, fixture=True)
            if campaign:
                R.authorize_campaign(store, "source-check", "isolated executable verification", fixture=True)
            lease = R.reserve(store, "running", 10, 10, 10, fixture=True)
            baseline = R.status(store, fixture=True)
            assert baseline.get("gpu_concurrency") == 1, "operator status must expose the configured slot count"
            for category in R.LOCAL:
                ok, reason = R.eligible(store, 1, 1, 1, category=category, fixture=True)
                assert not ok and reason, f"busy readiness incorrectly accepted {category}, campaign={campaign}"
            after = R.status(store, fixture=True)
            assert after["reserved"] == baseline["reserved"] and after["settled"] == baseline["settled"], "readiness changed accounting"
            try:
                R.reserve(store, "second", 1, 1, 1, fixture=True)
            except R.Refused:
                pass
            else:
                raise AssertionError("concurrent exclusive reservation was accepted")
            assert R.reserve(store, "running", 10, 10, 10, fixture=True)["reused"]
            R.settle(store, lease["rid"], 5, 5, .1, "ok")
            assert R.eligible(store, 1, 1, 1, fixture=True)[0], "settled slot did not become ready"
            assert not R.eligible(store, 1, 1, 1, category="hosted_inference", fixture=True)[0]
            checks.append({"authorized_campaign": campaign, "passed": True})
        finally:
            store.close()
print(json.dumps({"passed": True, "checks": checks}))
