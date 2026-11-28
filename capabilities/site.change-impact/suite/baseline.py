"""Scripted baseline for site.change-impact: HAND-WRITTEN, stdlib only, not model output, not learned. Positional (first file = broken report), calls a row
affected only when its page was added or modified (a removed target is never noticed, no directory or case handling), keeps no affected_by, no errors.
Expected to fail acceptance."""
import base64
import json


def run(env):
    b, c = (json.loads(base64.b64decode(f["data"])) for f in env["files"][:2])
    ch = set(c["added"]) | set(c["modified"])
    aff = [r for r in b["broken"] if r["page"] in ch]
    return json.dumps({"schema": "change-impact-v1", "old_commit": c["older"]["commit"], "new_commit": c["newer"]["commit"], "affected": aff,
                       "unaffected_count": len(b["broken"]) - len(aff), "counts": {"page-added": 0, "page-modified": len(aff), "target-removed": 0}}, sort_keys=True, separators=(",", ":"))
