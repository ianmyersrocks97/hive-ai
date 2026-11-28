"""Public dev cases and the shared deterministic builder for site.ref-resolve 1.1.0 (honours <base href>).
Fixture author: a conductor-side agent, NOT Ian. Written independently of any adapter and of any candidate tool. Every page is generated from a known base outcome
(none, a site directory, or a class such as external) and spelled with a known style, and every raw reference from a known target spelled from the page's START
directory (its base directory when it has one), so the expected table comes from construction, never from parsing; gen_private and the tests also check every case
against the independent oracle."""
import base64
import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import oracle  # noqa: E402

KINDS = ["href", "src", "srcset", "css-url"]
DIRS = ["", "a", "a/b", "a/b/c", "docs", "docs/guide", "img", "assets/css", "Play"]
BASEDIRS = DIRS + ["tv", "play/x", "tv/games", "Docs/Guide"]
NAMES = ["index.html", "about.html", "logo.png", "Logo.PNG", "app.js", "style.css", "my file.png", "café.png", "50%.png", "a b.html", "data.json", "font.woff2", "pic-1.jpg", "x.svg"]
EXTERNAL = ["https://example.com/x.png", "http://example.org/a/b.html", "HTTPS://CDN.example.com/lib.js", "//cdn.example.net/z.css", "https://fonts.example.com/css?family=A&display=swap"]
SCHEME = ["mailto:me@example.com", "tel:+15551234", "data:image/png;base64,iVBORw0KGgo=", "javascript:void(0)", "blob:https://example.com/1"]
ANCHOR = ["#", "#top", "#a/b", "?q=1", "?a=1#x", "#?x"]
SUFFIX = ["", "", "", "?v=3", "#top", "?a=1&b=2#frag", "?next=../a/b", "#frag?x"]
FILE_NAMES = ["raw-refs.json", "refs.json", "input.json", "export.json", "site-pages.json", "pages.json"]
EXT_BASES = [("https://cdn.example.com/x/", "external"), ("//cdn.example.net/z/", "external"), ("HTTP://a.example/", "external"), ("mailto:x@y.example", "scheme"), ("data:text/plain,hi", "scheme")]
DECOYS = ['<!-- <base href="zz/"> -->', "<script>document.write('<base href=\"yy/\">');</script>", '<style>/* <base href="xx/"> */ a{}</style>', '<basefont href="ww/">',
          '<base-x href="vv/">', '<base target="_blank">', "<base href=uu/>"]


def pct(s, rng):
    """Percent-encode space and non-ASCII bytes; the hex case varies. A bare % is left alone (it is not followed by two hex digits in NAMES)."""
    up = rng.random() < 0.5
    out = []
    for b in s.encode("utf-8"):
        out.append(("%%%02X" if up else "%%%02x") % b if b > 127 or b == 32 else chr(b))
    return "".join(out)


def rel(d, target):
    """Relative spelling of site path `target` (a file, or a directory ending '/') from the start directory `d` (list of segments)."""
    t = [x for x in target.split("/") if x]
    n = 0
    while n < len(d) and n < len(t) and d[n] == t[n]:
        n += 1
    isdir = target.endswith("/")
    if not isdir and n == len(t):
        n -= 1
    body = "/".join([".."] * (len(d) - n) + t[n:])
    return (body + "/" if body else "./") if isdir else body


def spell_local(rng, start, target):
    """A raw string whose resolution from the start directory `start` (list of segments) is `target`."""
    d = list(start)
    style = rng.choice(["rel", "rel", "root", "dot", "detour", "pct-dots"])
    r = rel(d, target)
    if style == "root":
        raw = "/" + target if target != "/" else "/"
    elif style == "dot" and not r.startswith("."):
        raw = "./" + r
    elif style == "detour":
        k = r.find("/")
        raw = (r[:k + 1] + "zz/../" + r[k + 1:]) if k >= 0 and not r.startswith("..") else "zz/../" + r
    elif style == "pct-dots" and d:
        raw = "%2e%2e/" + rel(d[:-1], target)
    else:
        raw = r
    if rng.random() < 0.7:
        raw = pct(raw, rng)
    return raw + rng.choice(SUFFIX)


def segs(path):
    return [x for x in path.split("/") if x]


def tag(rng, value, name="base"):
    """A base start tag with href=value in a random spelling (tag/attribute case, quote style, spaces around =)."""
    q = rng.choice(["\"", "'"])
    if q in value:
        q = "'" if q == "\"" else "\""
    n, a = (name.upper(), "HREF") if rng.random() < 0.25 else (name, "href")
    eq = rng.choice(["=", " = ", "= "])
    return "<%s%s%s%s%s%s%s>" % (n, rng.choice([" ", "  ", "\n"]), a, eq, q, value, q)


def make_page(rng, page):
    """-> (text, eff, own). eff = None | ("dir", [segments]) | ("class", "external"|"scheme"|"escapes-root"): the base of an HTML page `page` by construction.
    own = the table rows (raw, class, target) the page's base tags give, by construction: the decisive tag's own row (resolved with no base) first, then a later tag's row (resolved with the base)."""
    d = segs(page)[:-1]
    mode = rng.choice(["none", "none", "rel", "rel", "root", "nodrop", "empty", "external", "escape", "anchor"])
    value, eff, own = None, None, []
    if mode in ("rel", "root", "nodrop"):
        b = rng.choice(BASEDIRS)
        t = (b + "/") if b else "/"
        if mode == "nodrop":
            t = (b + "/" if b else "") + "leaf.html"
        value = ("/" + t if t != "/" else "/") if mode == "root" else rel(d, t)
        if mode == "rel" and rng.random() < 0.3:
            value = pct(value, rng)
        eff = ("dir", segs(b))
        own = [(value, "local", (t if mode == "nodrop" else (b + "/" if b else "/")))]
    elif mode == "empty":
        value = rng.choice(["", "   ", "\t"])
    elif mode == "external":
        value, c = rng.choice(EXT_BASES)
        eff = ("class", c)
        own = [(value, c, None)]
    elif mode == "escape":
        value, eff = "../" * (len(d) + 1) + "x/", ("class", "escapes-root")
        own = [(value, "escapes-root", None)]
    elif mode == "anchor":
        value = rng.choice(["#top", "?x", "#"])
        own = [(value, "anchor", None)]
    parts = [rng.choice(DECOYS) for _ in range(rng.choice([0, 0, 1, 2]))]
    if value is not None:
        parts.append(tag(rng, value))
        if mode == "empty" or rng.random() < 0.4:  # later base tags never matter, but their own rows are ordinary rows
            lv = rng.choice(["later/", "https://late.example/", "/late/"])
            parts.append(tag(rng, lv))
            start = eff[1] if eff and eff[0] == "dir" else d
            own.append((lv, "external", None) if lv[0] == "h" else (lv, "local", "late/") if lv[0] == "/" else
                       (lv, eff[1], None) if eff and eff[0] == "class" else (lv, "local", "/".join(start + ["later"]) + "/"))
    text = "<!doctype html><html><head>" + "".join(parts) + "</head><body><a href=\"x.html\">x</a></body></html>"
    return text, eff, own


def make_ref(rng, page, targets, eff):
    """-> (raw, class, target). eff is the page's base by construction (None for a CSS or ghost page)."""
    start = eff[1] if eff and eff[0] == "dir" else segs(page)[:-1]
    r = rng.random()
    if r < 0.55:
        t = rng.choice(targets)
        raw = spell_local(rng, start, t)
        if eff and eff[0] == "class" and not raw.startswith("/"):
            return raw, eff[1], None
        return raw, "local", t
    if r < 0.70:
        return rng.choice(EXTERNAL), "external", None
    if r < 0.78:
        return rng.choice(SCHEME), "scheme", None
    if r < 0.88:
        return rng.choice(ANCHOR), "anchor", None
    if rng.random() < 0.3:
        return "/../x.png" + rng.choice(SUFFIX), "escapes-root", None
    raw = "../" * (len(start) + 1) + "x.png" + rng.choice(SUFFIX)
    return (raw, eff[1], None) if eff and eff[0] == "class" else (raw, "escapes-root", None)


def doc_file(rng, doc):
    text = json.dumps(doc, sort_keys=True, separators=(",", ":")) if rng.random() < 0.5 else json.dumps(doc, indent=2)
    return {"name": rng.choice(FILE_NAMES), "format": "base64", "data": base64.b64encode(text.encode("utf-8")).decode("ascii")}


def build(rng, n, error=None):
    """-> (env, expected). Up to 12 rows per page over n pages (HTML pages with a base or none, CSS pages, a page absent from the pages document, a .txt page).
    error: None | 'wrong-schema' | 'one-file' | 'three-files' | 'commit-mismatch' | 'bad-row' | 'pages-not-int' | 'dup-page-path' | 'bad-page-entry' | 'two-tables' -> expected 'ERROR'."""
    pool = set()
    while len(pool) < 18:
        d = rng.choice(DIRS)
        pool.add((d + "/" if d else "") + rng.choice(NAMES))
    targets = sorted(pool) + ["docs/", "a/b/", "img/", "/", "assets/css/", "tv/", "tv/x.css"]
    paths = sorted({(rng.choice(DIRS) + "/" if rng.random() < 0.8 else "").lstrip("/") + "p%d.%s" % (i, rng.choice(["html", "html", "html", "htm", "HTML", "css", "txt"])) for i in range(n)})
    ghost = "g/ghost%d.html" % rng.randrange(10)
    entries, refs, rows = [], [], []
    for p in paths + [ghost]:
        if p.lower().endswith((".html", ".htm")):
            text, eff, own = make_page(rng, p)
        else:  # a CSS or other page never has a base, whatever its text says
            text, eff, own = 'a{background:url(x.png)} /* <base href="zz/"> */ <base href="yy/">', None, []
        if p != ghost:
            entries.append({"path": p, "text": text})
        else:
            eff, own = None, []  # absent from the pages document: no base
        if p == ghost and rng.random() < 0.5:
            continue
        for raw, cls, tgt in own:
            refs.append({"kind": "href", "page": p, "raw": raw})
            rows.append({"class": cls, "kind": "href", "page": p, "raw": raw, "target": tgt})
        for _ in range(rng.choice([0, 3, 6, 9, 12])):
            raw, cls, tgt = make_ref(rng, p, targets, eff)
            kind = rng.choice(KINDS)
            refs.append({"kind": kind, "page": p, "raw": raw})
            rows.append({"class": cls, "kind": kind, "page": p, "raw": raw, "target": tgt})
            if rng.random() < 0.1:  # duplicates are kept, one row each
                refs.append(dict(refs[-1]))
                rows.append(dict(rows[-1]))
    rng.shuffle(entries)
    commit = "%07x" % rng.getrandbits(28)
    expected = oracle.render({"schema": oracle.SCHEMA_OUT, "commit": commit, "pages": len(paths), "refs": rows})
    table = {"schema": oracle.SCHEMA_IN, "commit": commit, "pages": len(paths), "refs": refs}
    pages = {"schema": oracle.SCHEMA_PAGES, "commit": commit, "subset": {"dropped": []}, "pages": entries}
    if error == "wrong-schema":
        table["schema"] = "ref-table-v1"
    elif error == "pages-not-int":
        table["pages"] = "3"
    elif error == "bad-row":
        table["refs"] = refs + [{"kind": "href", "page": "a.html", "raw": 5}]
    elif error == "commit-mismatch":
        pages["commit"] = commit + "x"
    elif error == "dup-page-path":
        pages["pages"] = entries + [dict(entries[0], text="<base href='q/'>")] if entries else [{"path": "a.html", "text": ""}] * 2
    elif error == "bad-page-entry":
        pages["pages"] = entries + [{"path": "b.html", "text": 7}]
    elif error == "two-tables":
        pages = dict(table, commit=commit)
    files = [doc_file(rng, table), doc_file(rng, pages)]
    rng.shuffle(files)
    if error == "one-file":
        files = [doc_file(rng, table)]
    elif error == "three-files":
        files = files + [dict(files[0], name="third.json")]
    return {"files": files}, ("ERROR" if error else expected)


def hand(name, commit, pages):
    """A hand-written worked case. `pages` = [(path, text or None, [(raw, class, target), ...])]: text None means the page is absent from the pages document (rows still exist).
    Every class and target is written out by hand."""
    refs = [{"kind": "href", "page": p, "raw": r} for p, _, rs in pages for r, _, _ in rs]
    rows = [{"class": c, "kind": "href", "page": p, "raw": r, "target": t} for p, _, rs in pages for r, c, t in rs]
    table = {"schema": oracle.SCHEMA_IN, "commit": commit, "pages": len({p for p, _, _ in pages}), "refs": refs}
    doc = {"schema": oracle.SCHEMA_PAGES, "commit": commit, "pages": [{"path": p, "text": t} for p, t, _ in pages if t is not None][::-1]}
    f = lambda d, n: {"name": n, "format": "base64", "data": base64.b64encode(json.dumps(d).encode("utf-8")).decode("ascii")}
    return {"name": name, "env": {"files": [f(doc, "pages.json"), f(table, "raw-refs.json")]}, "expected": oracle.render({"schema": oracle.SCHEMA_OUT, "commit": commit, "pages": table["pages"], "refs": rows})}


def case(name, rng, n, error=None):
    env, expected = build(rng, n, error)
    return {"name": name, "env": env, "expected": expected}


def cases():
    rng = random.Random(20261202)
    L, A, E, X = "local", "anchor", "external", "escapes-root"
    play = hand("worked-real-play-base", "c0ffee1", [
        ("play/x/index.html", '<!doctype html><html><head><base href="../../tv/"><link rel="stylesheet" href="atmosphere.css"></head><body></body></html>', [
            ("../../tv/", L, "tv/"), ("atmosphere.css", L, "tv/atmosphere.css"), ("../games/fuel/", L, "games/fuel/"), ("/css/a.css", L, "css/a.css"), ("#top", A, None), ("../../x", X, None),
            ("./", L, "tv/"), ("https://e.com/a", E, None), ("mailto:a@b", "scheme", None), ("mbs-runtime.js?v=3", L, "tv/mbs-runtime.js"), ("%2e%2e/games/girlfriend/", L, "games/girlfriend/"),
            ("sub/../a%20b.js#h", L, "tv/a b.js")]),
        ("play/z/index.html", "<!doctype html><title>no base</title>", [("atmosphere.css", L, "play/z/atmosphere.css"), ("../games/fuel/", L, "play/games/fuel/")]),
        ("play/y/index.html", None, [("atmosphere.css", L, "play/y/atmosphere.css")]),
        ("tv/style.css", "a{background:url(x.png)}", [("x.png", L, "tv/x.png")])])
    forms = hand("base-forms", "c0ffee2", [
        ("docs/g.html", '<!-- <base href="zz/"> --><BASE target=_blank><base HREF = \'img/pic\'><base href="other/">', [("img/pic", L, "docs/img/pic"), ("a.png?v=1", L, "docs/img/a.png"), ("../b.png", L, "docs/b.png"), ("/r.png", L, "r.png"), ("./", L, "docs/img/")]),
        ("a/e.html", '<base href="/">', [("/", L, "/"), ("m.png", L, "m.png"), ("../m.png", X, None), ("sub/", L, "sub/")]),
        ("a/f.html", "<base href='/s/t/'>", [("m.png", L, "s/t/m.png"), ("../m.png", L, "s/m.png"), ("../../../m.png", X, None), ("..", L, "s/")]),
        ("a/i.html", '<base href="../x/y.html">', [("m.png", L, "x/m.png")]),
        ("a/j.html", '<base href="/p/q/.">', [("m.png", L, "p/q/m.png")]),
        ("a/k.html", '<base href="%2e%2e/w/">', [("m.png", L, "w/m.png")]),
        ("a/l.html", '<base href="/p/q/..">', [("m.png", L, "p/m.png")]),
        ("q/r.html", '<base href="x/">', [("x/", L, "q/x/"), ("x/", L, "q/x/x/"), ("x/y.png", L, "q/x/x/y.png")]),
        ("a/m.htm", '<base href="b/c/?v=1#f">', [("m.png", L, "a/b/c/m.png"), ("%2E%2E/n.png", L, "a/b/n.png")])])
    classes = hand("base-edge-rules", "c0ffee3", [
        ("a/b.html", '<base href="https://cdn.example.com/x/">', [("https://cdn.example.com/x/", E, None), ("m.png", E, None), ("/m.png", L, "m.png"), ("https://e.com/q", E, None), ("?q=1", A, None), ("../m.png", E, None), ("#t", A, None), ("mailto:z@y", "scheme", None)]),
        ("a/c.html", '<base href="../../up/">', [("../../up/", X, None), ("m.png", X, None), ("/m.png", L, "m.png"), ("#x", A, None), ("./", X, None), ("/../x", X, None)]),
        ("a/d.html", '<base href=""><base href="zz/">', [("m.png", L, "a/m.png")]),
        ("a/g.html", '<base href="mailto:x@y.z">', [("mailto:x@y.z", "scheme", None), ("m.png", "scheme", None), ("//cdn.example.org/a", E, None)]),
        ("a/h.html", '<base href="#top">', [("m.png", L, "a/m.png")]),
        ("a/n.html", '<base href="//cdn.example.com/">', [("m.png", E, None), ("/m.png", L, "m.png")]),
        ("a/o.html", '<base href="?x=1">', [("m.png", L, "a/m.png")]),
        ("a/p.html", '<base href="  \t">', [("m.png", L, "a/m.png")])])
    decoys = hand("decoys-and-first-wins", "c0ffee4", [
        ("p/one.html", '<!-- <base href="zz/"> --><script>document.write(\'<base href="yy/">\')</script><style>/* <base href="xx/"> */ a{}</style><basefont href="ww/"><base-x href="vv/"><base target="_blank"><base href=uu/><BASE   HREF = \'good/\' ><base href="late/">', [
            ("good/", L, "p/good/"), ("late/", L, "p/good/late/"), ("i.png", L, "p/good/i.png"), ("../j.png", L, "p/j.png"), ("/k.png", L, "k.png")]),
        ("p/two.html", '<!-- <base href="zz/"> --><basefont href="ww/"><base target="_blank"><base href=uu/>', [("i.png", L, "p/i.png")]),
        ("p/three.HTML", '<base href="../q/">', [("m.png", L, "q/m.png")]),
        ("p/four.htm", '<base href="aa/"><!-- <base href="bb/">', [("m.png", L, "p/aa/m.png")]),
        ("p/five.html", '<script> <base href="zz/">', [("m.png", L, "p/m.png")]),
        ("p/ghost.html", None, [("m.png", L, "p/m.png")]),
        ("p/seven.html", '<base href=" "><base href="zz/">', [("m.png", L, "p/m.png")]),
        ("p/style.css", '<base href="zz/"> a{background:url(img/a.png)}', [("img/a.png", L, "p/img/a.png")]),
        ("p/note.txt", '<base href="zz/">', [("m.png", L, "p/m.png")]),
        ("p/up.html", '<base href="../../../x/">', [("m.png", X, None)])])
    return [play, forms, classes, decoys, case("few-pages", rng, 3), case("many-pages", rng, 8), case("empty-and-dups", rng, 5),
            case("wrong-schema-is-an-error", rng, 2, "wrong-schema"), case("one-file-is-an-error", rng, 2, "one-file"), case("commit-mismatch-is-an-error", rng, 2, "commit-mismatch")]
