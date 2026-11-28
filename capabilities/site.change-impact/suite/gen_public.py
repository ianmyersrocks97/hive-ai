"""Public dev cases and the shared deterministic builder for site.change-impact.
Fixture author: a conductor-side agent (Sol-B), NOT Ian. Written independently of any adapter and of any candidate tool. A change report (added, removed,
modified paths) is built first, then every broken-reference row is generated from a chosen page kind (added, modified, removed, plain) and target kind
(removed file, removed directory index, case-variant decoy, other missing path, escaping), so the expected report is known by construction.
Every case is also checked against the independent oracle by gen_private and the tests."""
import base64
import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import oracle  # noqa: E402

SECTIONS = ["", "apps", "play", "docs", "little-boyfriend", "vendor", "a b", "Apps"]
NAMES = ["about.html", "app.js", "style.css", "logo.png", "data.json", "readme.md", "x.svg", "café.png", "page.html"]
FILE_NAMES = ["broken.json", "changes.json", "broken-refs.json", "release-changes.json", "a.json", "b.json"]
KINDS = ["href", "src", "srcset", "css-url"]
RAWS = ["a.png", "../up.png", "./x.html?y=1#z", "/abs/p.png", "img/%20s.png", "sub/", "..", "x y.css"]


def paths(rng, k, taken=()):
    out = set()
    while len(out) < k:
        s = rng.choice(SECTIONS)
        sub = rng.choice(["", "", "x/", "x/y/"]) if s else ""
        p = (s + "/" if s else "") + sub + rng.choice(NAMES) + ("" if rng.random() < 0.6 else ".%d" % rng.randint(1, 9))
        if p not in taken and p.swapcase() not in taken:
            out.add(p)
    return sorted(out)


def build(rng, n, error=None):
    """-> (env, expected). n = about 2*n broken rows. error: None | 'wrong-schema' | 'commit-mismatch' | 'one-file' | 'two-broken' | 'bad-row' | 'bad-changes' | 'bad-json' -> 'ERROR'."""
    pool = paths(rng, 8 + 3 * n)
    k = max(2, len(pool) // 4)
    added, removed, modified, plain = pool[:k], pool[k:2 * k], pool[2 * k:3 * k], pool[3 * k:]
    # directory indexes among the removed files: a reference to the directory is then affected by the removal
    rdirs = sorted({"d%d" % i + ("/sub" if rng.random() < 0.3 else "") for i in range(rng.randint(0, 3))})
    removed = sorted(removed + [d + "/index.html" for d in rdirs] + (["index.html"] if rng.random() < 0.3 else []))
    taken = set(pool) | set(removed)
    rows, truth = [], []

    def target(kind):
        """-> (target, reason, removed?) for a target kind"""
        if kind == "removed-file":
            return rng.choice(removed), rng.choice(["missing", "missing", "case-mismatch"]), True
        if kind == "removed-dir" and (rdirs or "index.html" in removed):
            d = rng.choice(rdirs + (["/"] if "index.html" in removed else []))
            return (d if d == "/" else d + rng.choice(["/", "", "/"])), "missing", True
        if kind == "case-decoy":  # same path in another letter case: the exact removed path is not the target
            cands = [p for p in removed if p.swapcase() != p and p.swapcase() not in taken]
            if cands:
                return rng.choice(cands).swapcase(), "case-mismatch", False
        if kind == "kept-decoy":  # a file that was added or modified is not a removed one
            return rng.choice(added + modified), "missing", False
        return rng.choice(paths(rng, 3, taken)), "missing", False  # a path in no list

    for _ in range(2 * n):
        pk = rng.choice(["added", "modified", "removed", "plain", "plain"])
        page = rng.choice({"added": added, "modified": modified, "removed": removed, "plain": plain}[pk])
        tk = rng.choice(["removed-file", "removed-dir", "case-decoy", "kept-decoy", "other", "other", "escape"])
        if tk == "escape":
            row, t_removed = {"kind": rng.choice(KINDS), "page": page, "raw": "../" * rng.randint(2, 4) + "x.png", "reason": "escapes-root", "target": None}, False
        else:
            t, reason, t_removed = target(tk)
            row = {"kind": rng.choice(KINDS), "page": page, "raw": rng.choice(RAWS), "reason": reason, "target": t}
        by = (["page-added"] if pk == "added" else []) + (["page-modified"] if pk == "modified" else []) + (["target-removed"] if t_removed else [])
        rows.append(row)
        truth.append((row, sorted(by)))
        if rng.random() < 0.1:  # a duplicate row stays a duplicate
            rows.append(dict(row))
            truth.append((row, sorted(by)))
    counts = {"page-added": 0, "page-modified": 0, "target-removed": 0}
    aff = []
    for row, by in truth:
        if by:
            aff.append(dict(row, affected_by=by))
            for x in by:
                counts[x] += 1
    aff.sort(key=lambda a: (a["page"], a["target"] or "", a["raw"], a["kind"], a["reason"]))
    c_old, c_new = "%07x" % rng.getrandbits(28), "%07x" % rng.getrandbits(28)
    expected = oracle.render({"schema": oracle.OUT, "old_commit": c_old, "new_commit": c_new, "affected": aff, "unaffected_count": len(rows) - len(aff), "counts": counts})
    rng.shuffle(rows)  # the input order is not the output order
    broken = {"schema": oracle.BROKEN, "commit": c_new, "broken": rows,
              "totals": {"refs": len(rows) + rng.randint(0, 50), "not_local": 0, "local_ok": 0, "out_of_scope": 0, "broken": len(rows)}}
    ts = lambda base: "2026-%02d-%02dT%02d:00:00Z" % (base, rng.randint(1, 28), rng.randint(0, 23))
    changes = {"schema": oracle.CHANGES, "older": {"commit": c_old, "committed_at": ts(9)}, "newer": {"commit": c_new, "committed_at": ts(11)},
               "added": added, "removed": removed, "modified": modified, "unchanged": len(plain), "sections": [],
               "totals": {"added": len(added), "bytes_delta": 0, "modified": len(modified), "removed": len(removed), "unchanged": len(plain)}}
    raw_override = {}
    if error == "wrong-schema":
        broken["schema"] = "broken-refs-v2"
    elif error == "commit-mismatch":
        broken["commit"] = rng.choice([c_old, "%07x" % rng.getrandbits(28)])
    elif error == "two-broken":
        changes = dict(broken, commit=c_old)
    elif error == "bad-row":
        bad = {"kind": "href", "page": plain[0], "raw": "z.png", "reason": rng.choice(["unknown", "missing", "escapes-root"]), "target": None}
        if bad["reason"] == "escapes-root":
            bad["target"] = "some/path.png"  # a string target with escapes-root
        elif bad["reason"] == "unknown":
            bad["target"] = "a.png"
        broken["broken"].insert(rng.randint(0, len(rows)), bad)
    elif error == "bad-changes":
        if rng.random() < 0.5:
            changes["modified"] = "oops"
        else:
            changes["removed"] = changes["removed"] + [added[0]]  # a path in two lists
    elif error == "bad-json":
        raw_override = {"broken": b"{not json"}

    def f(name, doc, key):
        text = raw_override.get(key) or (json.dumps(doc, sort_keys=True, separators=(",", ":")) if rng.random() < 0.6 else json.dumps(doc, indent=rng.randint(1, 3))).encode("utf-8")
        return {"name": name, "format": "base64", "data": base64.b64encode(text).decode("ascii")}

    a, b = rng.sample(FILE_NAMES, 2)
    fs = [f(a, broken, "broken"), f(b, changes, "changes")]
    rng.shuffle(fs)  # the broken report is not reliably first
    if error == "one-file":
        fs = fs[:1]
    return {"files": fs}, ("ERROR" if error else expected)


def case(name, rng, n, error=None):
    env, expected = build(rng, n, error)
    return {"name": name, "env": env, "expected": expected}


def _env(broken, changes):
    enc = lambda d: {"name": "f.json", "format": "base64", "data": base64.b64encode(json.dumps(d, indent=1).encode()).decode("ascii")}
    return {"files": [enc(changes), enc(broken)]}


def hand_cases():
    """Two hand-written cases whose answers are written out by hand (not computed by the oracle)."""
    ch = {"schema": "release-changes-v1", "older": {"commit": "aaa1111", "committed_at": "2026-09-01T00:00:00Z"}, "newer": {"commit": "bbb2222", "committed_at": "2026-10-01T00:00:00Z"},
          "added": ["apps/new/index.html", "docs/n.html"], "removed": ["img/gone.png", "apps/old/index.html", "index.html", "old.html"], "modified": ["play/a.html"],
          "unchanged": 40, "sections": [], "totals": {}}
    def row(page, raw, reason, target, kind="href"):
        return {"kind": kind, "page": page, "raw": raw, "reason": reason, "target": target}
    rows = [row("docs/n.html", "x.png", "missing", "docs/x.png"),                # page added
            row("play/a.html", "../img/gone.png", "missing", "img/gone.png"),    # page modified AND target removed: two reasons
            row("docs/stay.html", "../img/gone.png", "missing", "img/gone.png"),  # target removed
            row("docs/stay.html", "../apps/old", "missing", "apps/old"),         # removed directory index, no trailing slash
            row("docs/stay.html", "../apps/old/", "missing", "apps/old/"),       # removed directory index, trailing slash
            row("docs/stay.html", "/", "missing", "/"),                          # the root: index.html removed
            row("docs/stay.html", "../IMG/Gone.png", "case-mismatch", "IMG/Gone.png"),  # other letter case: not the removed path
            row("docs/stay.html", "../nothing.png", "missing", "nothing.png"),   # not changed at all
            row("old.html", "q.png", "missing", "q.png"),                        # page only removed: not affected
            row("docs/stay.html", "../../../x.png", "escapes-root", None),       # escaping, page unchanged
            row("play/a.html", "../../../x.png", "escapes-root", None),          # escaping, modified page
            row("docs/n.html", "x.png", "missing", "docs/x.png")]                # duplicate of the first row
    bk = {"schema": "broken-refs-v1", "commit": "bbb2222", "broken": rows, "totals": {"refs": 500, "broken": 12}}
    A = lambda r, by: dict(r, affected_by=by)
    aff = [A(rows[3], ["target-removed"]), A(rows[4], ["target-removed"]), A(rows[5], ["target-removed"]), A(rows[2], ["target-removed"]),
           A(rows[0], ["page-added"]), A(rows[11], ["page-added"]), A(rows[1], ["page-modified", "target-removed"]), A(rows[10], ["page-modified"])]
    aff.sort(key=lambda a: (a["page"], a["target"] or "", a["raw"], a["kind"], a["reason"]))
    exp = json.dumps({"schema": "change-impact-v1", "old_commit": "aaa1111", "new_commit": "bbb2222", "affected": aff, "unaffected_count": 4,
                      "counts": {"page-added": 2, "page-modified": 2, "target-removed": 5}}, sort_keys=True, separators=(",", ":"))
    empty = json.dumps({"schema": "change-impact-v1", "old_commit": "aaa1111", "new_commit": "bbb2222", "affected": [], "unaffected_count": 0,
                        "counts": {"page-added": 0, "page-modified": 0, "target-removed": 0}}, sort_keys=True, separators=(",", ":"))
    return [{"name": "worked-example-all-rules", "env": _env(bk, ch), "expected": exp},
            {"name": "no-broken-refs", "env": _env(dict(bk, broken=[]), ch), "expected": empty}]


def cases():
    rng = random.Random(20261128)
    return ([case("small-release", rng, 4), case("several-pages", rng, 12), case("larger-release", rng, 30)] + hand_cases()
            + [case("commit-mismatch-is-an-error", rng, 4, "commit-mismatch"), case("one-file-is-an-error", rng, 3, "one-file"), case("bad-row-is-an-error", rng, 3, "bad-row"),
               case("wrong-schema-is-an-error", rng, 3, "wrong-schema"), case("two-broken-is-an-error", rng, 3, "two-broken"),
               case("bad-changes-is-an-error", rng, 3, "bad-changes"), case("bad-json-is-an-error", rng, 3, "bad-json")])
