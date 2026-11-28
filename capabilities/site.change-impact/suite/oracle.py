"""Independent oracle for site.change-impact. Needs only the input env. Pure stdlib, shares no code with any candidate.
The two input files are told apart by their "schema" field, never by name or position. Fixture author: a conductor-side agent (Sol-B), not Ian."""
import base64
import json

BROKEN, CHANGES, OUT = "broken-refs-v1", "release-changes-v1", "change-impact-v1"
REASONS = {"missing", "case-mismatch", "escapes-root"}


def render(doc):
    return json.dumps(doc, sort_keys=True, separators=(",", ":"))


def _doc(f):
    try:
        return json.loads(base64.b64decode(f["data"], validate=True).decode("utf-8"))
    except (ValueError, KeyError, TypeError):
        return None


def candidates(target):
    """The manifest paths that would satisfy a local target (as site.ref-check step 2)."""
    d = target[:-1] if target.endswith("/") else target
    return ([target] if not target.endswith("/") else []) + [(d + "/" if d else "") + "index.html"]


def expected(env):
    fs = env["files"]
    docs = [_doc(f) for f in fs]
    bs = [d for d in docs if isinstance(d, dict) and d.get("schema") == BROKEN]
    cs = [d for d in docs if isinstance(d, dict) and d.get("schema") == CHANGES]
    if len(fs) != 2 or len(bs) != 1 or len(cs) != 1:
        return "ERROR"
    b, c = bs[0], cs[0]
    try:
        old, new = c["older"], c["newer"]
        if not (isinstance(old, dict) and isinstance(new, dict) and isinstance(old["commit"], str) and isinstance(new["commit"], str)):
            return "ERROR"
        lists = {k: c[k] for k in ("added", "removed", "modified")}
        seen = []
        for v in lists.values():
            if not isinstance(v, list) or not all(isinstance(p, str) for p in v):
                return "ERROR"
            seen += v
        if len(set(seen)) != len(seen):
            return "ERROR"
        if not isinstance(b["commit"], str) or b["commit"] != new["commit"] or not isinstance(b["broken"], list):
            return "ERROR"
        added, removed, modified = set(lists["added"]), set(lists["removed"]), set(lists["modified"])
        affected, counts = [], {"page-added": 0, "page-modified": 0, "target-removed": 0}
        for r in b["broken"]:
            if not isinstance(r, dict) or not all(isinstance(r[k], str) for k in ("kind", "page", "raw", "reason")) or r["reason"] not in REASONS:
                return "ERROR"
            t = r["target"]
            if (r["reason"] == "escapes-root") != (t is None) or not (t is None or isinstance(t, str)):
                return "ERROR"
            by = []
            if r["page"] in added:
                by.append("page-added")
            if r["page"] in modified:
                by.append("page-modified")
            if t is not None and any(x in removed for x in candidates(t)):
                by.append("target-removed")
            if by:
                for x in by:
                    counts[x] += 1
                affected.append({"affected_by": sorted(by), "kind": r["kind"], "page": r["page"], "raw": r["raw"], "reason": r["reason"], "target": t})
        total = len(b["broken"])
    except (KeyError, TypeError):
        return "ERROR"
    affected.sort(key=lambda a: (a["page"], a["target"] or "", a["raw"], a["kind"], a["reason"]))
    return render({"schema": OUT, "old_commit": old["commit"], "new_commit": new["commit"], "affected": affected, "unaffected_count": total - len(affected), "counts": counts})
