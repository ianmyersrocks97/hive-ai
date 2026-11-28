"""Independent oracle for site.ref-resolve 1.1.0 (classify, percent-decode, resolve, honour <base href>). Needs only the input env. Pure stdlib, shares no code with any candidate.
Fixture author: a conductor-side agent, not Ian. The grammar is exactly what spec.md tells the proposer."""
import base64
import json
import re
from urllib.parse import unquote

SCHEMA_IN, SCHEMA_PAGES, SCHEMA_OUT = "raw-ref-table-v1", "site-pages-v1", "ref-table-v1"
SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")
WS = " \t\n\r\f"
S, I = re.S, re.I
COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", S)
SCRIPT = re.compile(r"(<script\b[^>]*>).*?(?:</script>|\Z)", S | I)
TAG = re.compile(r"<style\b[^>]*>.*?(?:</style>|\Z)|<([A-Za-z][^>]*)>", S | I)
HREF = re.compile(r"""(?<=[\s"'/])href\s*=\s*(?:"([^"]*)"|'([^']*)')""", I)


def render(doc):
    return json.dumps(doc, sort_keys=True, separators=(",", ":"))


def resolve(page, raw, base=None):
    """-> (class, target). class: local | external | scheme | anchor | escapes-root.
    base: None (no base), ("dir", [segments]) or ("class", "external" | "scheme" | "escapes-root")."""
    if raw.startswith("#"):
        return "anchor", None
    if raw.startswith("//"):
        return "external", None
    m = SCHEME.match(raw)
    if m:
        return ("external" if raw[:m.end() - 1].lower() in ("http", "https") else "scheme"), None
    p = re.split(r"[?#]", raw, 1)[0]
    if p == "":
        return "anchor", None
    p = unquote(p)
    if p.startswith("/"):
        segs = []
    elif base is not None and base[0] == "class":
        return base[1], None
    elif base is not None:
        segs = list(base[1])
    else:
        segs = page.split("/")[:-1]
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
    return "local", "/".join(segs) + ("/" if p.endswith("/") or parts[-1] in (".", "..") else "")


def base_of(page, text):
    """The base of HTML page `page` with source `text` (see spec.md): None | (kind, value, B) with kind "dir" (value = segments) or "class" (value = name); B = the trimmed href."""
    value = None
    for m in TAG.finditer(SCRIPT.sub(r"\1", COMMENT.sub("", text))):
        tag = m.group(1)
        if tag is None or re.match(r"[^ \t\n\r\f/>]*", tag).group(0).lower() != "base":
            continue
        h = HREF.search(tag)
        if h:
            value = (h.group(1) if h.group(1) is not None else h.group(2)).strip(WS)
            break
    if not value:
        return None
    cls, tgt = resolve(page, value)
    if cls == "anchor":
        return None
    if cls != "local":
        return "class", cls, value
    # a directory (ends in "/" or its last segment is "." / "..") has its target ending in "/": the base directory is the target itself
    segs = [x for x in tgt.split("/") if x]
    return "dir", (segs if tgt.endswith("/") or tgt == "" else segs[:-1]), value


def _load(f):
    return json.loads(base64.b64decode(f["data"], validate=True).decode("utf-8"))


def expected(env):
    fs = env["files"]
    try:
        docs = [_load(f) for f in fs] if len(fs) == 2 else []
        ts = [d for d in docs if isinstance(d, dict) and d.get("schema") == SCHEMA_IN]
        ps = [d for d in docs if isinstance(d, dict) and d.get("schema") == SCHEMA_PAGES]
        if len(ts) != 1 or len(ps) != 1:
            return "ERROR"
        t, pg = ts[0], ps[0]
        if not (isinstance(t.get("commit"), str) and t.get("commit") == pg.get("commit") and isinstance(t.get("refs"), list) and isinstance(pg.get("pages"), list)):
            return "ERROR"
        if type(t.get("pages")) is not int or not all(isinstance(r, dict) and all(isinstance(r.get(k), str) for k in ("kind", "page", "raw")) for r in t["refs"]):
            return "ERROR"
        if not all(isinstance(q, dict) and isinstance(q.get("path"), str) and isinstance(q.get("text"), str) for q in pg["pages"]):
            return "ERROR"
        texts = {q["path"]: q["text"] for q in pg["pages"]}
        if len(texts) != len(pg["pages"]):
            return "ERROR"
    except (ValueError, KeyError, TypeError):
        return "ERROR"
    bases, own = {}, set()
    rows = []
    for r in t["refs"]:
        p = r["page"]
        if p not in bases:
            bases[p] = base_of(p, texts[p]) if p.lower().endswith((".html", ".htm")) and p in texts else None
        b = bases[p]
        if b is not None and p not in own and r["kind"] == "href" and r["raw"] == b[2]:  # the base tag's own row: first href row equal to B, resolved without the base
            own.add(p)
            b = None
        cls, tgt = resolve(p, r["raw"], b)
        rows.append({"class": cls, "kind": r["kind"], "page": p, "raw": r["raw"], "target": tgt})
    return render({"schema": SCHEMA_OUT, "commit": t["commit"], "pages": t["pages"], "refs": rows})
