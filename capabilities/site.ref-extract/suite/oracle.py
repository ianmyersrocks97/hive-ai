"""Independent oracle for site.ref-extract. Needs only the input env (so it also verifies unseen inputs at run time). Pure stdlib, shares no code with any candidate.
Fixture author: a conductor-side agent (Sol-B), not Ian. The grammar below is exactly what spec.md tells the proposer."""
import base64
import json
import re

SCHEMA_IN, SCHEMA_OUT = "site-pages-v1", "ref-table-v1"
WS = " \t\n\r\f"
TAG = re.compile(r"<([A-Za-z][A-Za-z0-9:-]*)")
ATTR = re.compile(r"[^\s\"'<>/=]+")
CSSURL = re.compile(r"""url\(\s*(?:"([^"]*)"|'([^']*)'|([^)"'\s]*))\s*\)""", re.I)
SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")
PCT = re.compile(rb"%([0-9A-Fa-f]{2})")


def render(doc):
    return json.dumps(doc, sort_keys=True, separators=(",", ":"))


def css_urls(text):
    out, i = [], 0
    while True:  # comments are removed first; an unterminated comment runs to the end
        a = text.find("/*", i)
        if a < 0:
            out.append(text[i:])
            break
        out.append(text[i:a])
        b = text.find("*/", a + 2)
        if b < 0:
            break
        i = b + 2
    text = "".join(out)
    res = []
    for m in CSSURL.finditer(text):
        v = next(g for g in m.groups() if g is not None)
        res.append(v.strip(WS))
    return res


def html_refs(text):
    """[(kind, raw)] in source order."""
    ev, pos, n, low = [], 0, len(text), text.lower()
    while True:
        i = text.find("<", pos)
        if i < 0:
            return ev
        if text.startswith("<!--", i):
            j = text.find("-->", i + 4)
            pos = n if j < 0 else j + 3
            continue
        m = TAG.match(text, i)
        if not m:
            pos = i + 1
            continue
        name, j = m.group(1).lower(), m.end()
        while j < n:
            while j < n and (text[j] in WS or text[j] == "/"):
                j += 1
            if j >= n or text[j] == ">":
                break
            am = ATTR.match(text, j)
            if not am:
                j += 1
                continue
            an, j, val = am.group(0).lower(), am.end(), ""
            k = j
            while k < n and text[k] in WS:
                k += 1
            if k < n and text[k] == "=":
                k += 1
                while k < n and text[k] in WS:
                    k += 1
                if k < n and text[k] in "\"'":
                    e = text.find(text[k], k + 1)
                    e = n if e < 0 else e
                    val, j = text[k + 1:e], min(e + 1, n)
                else:
                    e = k
                    while e < n and text[e] not in WS and text[e] != ">":
                        e += 1
                    val, j = text[k:e], e
            val = val.strip(WS)
            if an in ("href", "src") and val:
                ev.append((an, val))
            elif an == "srcset":
                for c in val.split(","):
                    c = c.strip(WS)
                    u = re.split(r"[ \t\n\r\f]+", c)[0] if c else ""
                    if u:
                        ev.append(("srcset", u))
            elif an == "style":
                ev += [("css-url", u) for u in css_urls(val) if u]
        pos = j + 1 if j < n else n
        if name in ("script", "style"):
            e = low.find("</" + name, pos)
            e = n if e < 0 else e
            if name == "style":
                ev += [("css-url", u) for u in css_urls(text[pos:e]) if u]
            pos = e


def resolve(page, raw):
    """-> (class, target). class: local | external | scheme | anchor | escapes-root."""
    if raw.startswith("#"):
        return "anchor", None
    if raw.startswith("//"):
        return "external", None
    m = SCHEME.match(raw)
    if m:
        return ("external" if raw[:m.end() - 1].lower() in ("http", "https") else "scheme"), None
    cut = min([x for x in (raw.find("?"), raw.find("#")) if x >= 0] or [len(raw)])
    p = raw[:cut]
    if p == "":
        return "anchor", None
    p = PCT.sub(lambda g: bytes([int(g.group(1), 16)]), p.encode("utf-8")).decode("utf-8", "replace")
    segs = [] if p.startswith("/") else (page.split("/")[:-1])
    parts = p.split("/")
    for s in parts:
        if s in ("", "."):
            continue
        if s == "..":
            if not segs:
                return "escapes-root", None
            segs.pop()
        else:
            segs.append(s)
    isdir = p.endswith("/") or parts[-1] in (".", "..")
    return "local", "/".join(segs) + ("/" if isdir else "")


def expected(env):
    fs = env["files"]
    try:
        doc = json.loads(base64.b64decode(fs[0]["data"], validate=True).decode("utf-8")) if len(fs) == 1 else None
        if not (isinstance(doc, dict) and doc.get("schema") == SCHEMA_IN and isinstance(doc.get("commit"), str) and isinstance(doc.get("pages"), list)):
            return "ERROR"
        seen = set()
        for p in doc["pages"]:
            if not (isinstance(p, dict) and isinstance(p.get("path"), str) and isinstance(p.get("text"), str)) or p["path"] in seen:
                return "ERROR"
            seen.add(p["path"])
    except (ValueError, KeyError, TypeError):
        return "ERROR"
    rows = []
    for p in sorted(doc["pages"], key=lambda q: q["path"]):
        low = p["path"].lower()
        if low.endswith((".html", ".htm")):
            ev = html_refs(p["text"])
        elif low.endswith(".css"):
            ev = [("css-url", u) for u in css_urls(p["text"]) if u]
        else:
            continue
        for kind, raw in ev:
            cls, tgt = resolve(p["path"], raw)
            rows.append({"class": cls, "kind": kind, "page": p["path"], "raw": raw, "target": tgt})
    return render({"schema": SCHEMA_OUT, "commit": doc["commit"], "pages": len(doc["pages"]), "refs": rows})
