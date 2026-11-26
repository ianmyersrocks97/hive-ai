"""Scripted baseline for site.ref-extract: HAND-WRITTEN, stdlib only, not model output, not learned. It greps double-quoted href/src values, copies each raw
value as the target (no query/fragment strip, no ../ resolution, no classes beyond http), ignores srcset, CSS and comments, and never reports an error.
Expected to fail acceptance."""
import base64
import json
import re


def run(env):
    doc = json.loads(base64.b64decode(env["files"][0]["data"]))
    rows = []
    for p in sorted(doc["pages"], key=lambda q: q["path"]):
        for kind, raw in re.findall(r'(href|src)="([^"]*)"', p["text"]):
            ext = raw.startswith("http")
            rows.append({"class": "external" if ext else "local", "kind": kind, "page": p["path"], "raw": raw, "target": None if ext else raw})
    return json.dumps({"schema": "ref-table-v1", "commit": doc["commit"], "pages": len(doc["pages"]), "refs": rows}, sort_keys=True, separators=(",", ":"))
