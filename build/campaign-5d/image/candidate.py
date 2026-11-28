import base64
import io
import json

from PIL import Image

# EXTERNAL_DEVELOPER body (WO-04), not learned. Same picture = a coarse colour-layout gate over the white AND black composites, then an alignment
# search over small crops (ordinary pictures) or no search (thin-line pictures, where a crop would shift a hairline off itself), then a structure check.
BOX = Image.Resampling.BOX
WHITE, BLACK = (255, 255, 255, 255), (0, 0, 0, 255)


def _load(f):
    raw = base64.b64decode(f["data"])
    try:
        im = Image.open(io.BytesIO(raw))
        im.load()
        im = im.convert("RGBA")
    except Exception:
        return {"n": len(raw), "raw": raw, "c": None}
    comps = []
    for bg in (WHITE, BLACK):
        b = Image.new("RGBA", im.size, bg)
        b.alpha_composite(im)
        comps.append(b.convert("RGB"))
    return {"n": len(raw), "raw": raw, "c": comps, "cache": {}, "ink": _ink(comps)}


def _tile(F, m, g):
    """Both composites over the window with margins m=(l,t,r,b) (fractions), box-averaged to g x g: [[(r,g,b)...] per composite]."""
    k = (m, g)
    if k not in F["cache"]:
        out = []
        for c in F["c"]:
            w, h = c.size
            t = c.resize((g, g), BOX, box=(m[0] * w, m[1] * h, (1 - m[2]) * w, (1 - m[3]) * h)).tobytes()
            out.append(list(zip(t[0::3], t[1::3], t[2::3])))
        F["cache"][k] = out
    return F["cache"][k]


def _ink(comps):
    """Largest share of the picture a viewer sees as not-background (distance from white on the white composite, from black on the black one)."""
    worst = 0.0
    for c, bg in zip(comps, (255, 0)):
        t = c.resize((64, 64), BOX).tobytes()
        n = sum(1 for i in range(0, len(t), 3) if abs(t[i] - bg) + abs(t[i + 1] - bg) + abs(t[i + 2] - bg) > 48)
        worst = max(worst, n / 4096)
    return worst


def _pearson(a, b):
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    va, vb = sum((x - ma) ** 2 for x in a), sum((y - mb) ** 2 for y in b)
    if va < 1e-9 and vb < 1e-9:
        return 1.0
    if va < 1e-9 or vb < 1e-9:
        return 0.0
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (va * vb) ** 0.5


def _coarse(A, B):
    """1 - Pearson of the 8 x 8 colour layout, worse of the two composites (tolerates brightness, resize and recompression, not layout or mirroring)."""
    m = (0.06,) * 4
    return max(1 - _pearson([v for p in ta for v in p], [v for p in tb for v in p]) for ta, tb in zip(_tile(A, m, 8), _tile(B, m, 8)))


def _bad(ta, tb):
    """Share of cells (over both composites) whose colour differs by more than a brightness change allows."""
    t = c = 0
    for ca, cb in zip(ta, tb):
        for p, q in zip(ca, cb):
            c += 1
            if any(abs(a - b) > 0.2 * max(a, b) + 14 for a, b in zip(p, q)):
                t += 1
    return t / c


def _ink_mask(t, thr):
    ref = [sorted(p[i] for p in t)[len(t) // 2] for i in range(3)]  # the picture's own plate / background colour
    return [sum(abs(p[i] - ref[i]) for i in range(3)) > thr for p in t]


def _dilate(m, g):
    o = [False] * (g * g)
    for y in range(g):
        for x in range(g):
            if m[y * g + x]:
                for yy in range(max(0, y - 1), min(g, y + 2)):
                    for xx in range(max(0, x - 1), min(g, x + 2)):
                        o[yy * g + xx] = True
    return o


def _structure(ta, tb, g, thr):
    """Share of 'ink' cells (cells unlike the picture's own plate colour) with no ink within one cell in the other picture; 0 = same shapes."""
    na = nb = ma = mb = 0
    for p, q in zip(ta, tb):
        ia, ib = _ink_mask(p, thr), _ink_mask(q, thr)
        da, db = _dilate(ia, g), _dilate(ib, g)
        na += sum(ia)
        nb += sum(ib)
        ma += sum(1 for a, d in zip(ia, db) if a and d)
        mb += sum(1 for b, d in zip(ib, da) if b and d)
    return 1 - (ma + mb) / (na + nb) if na + nb else 0.0


def _align(A, B):
    """Best crop alignment (coordinate descent over relative margins, +-8 percent in steps of 2): returns (windows A, windows B) as margin tuples."""
    def margins(d):
        return (tuple(0.02 + max(x, 0) for x in d), tuple(0.02 + max(-x, 0) for x in d))
    d = [0.0] * 4
    ma, mb = margins(d)
    best = _bad(_tile(A, ma, 16), _tile(B, mb, 16))
    for _ in range(2):
        for s in range(4):
            for v in (-0.08, -0.06, -0.04, -0.02, 0.0, 0.02, 0.04, 0.06, 0.08):
                dd = list(d)
                dd[s] = v
                ma, mb = margins(dd)
                e = _bad(_tile(A, ma, 16), _tile(B, mb, 16))
                if e < best - 1e-12:
                    best, d = e, dd
    return margins(d)


COARSE, COARSE_FAR, BAD, STRUCT_THIN, STRUCT = 0.2, 0.4, 0.17, 0.03, 0.07  # dev-tuned cut-offs (WO04_METHODS.md); a layout this far off the coarse gate must agree almost exactly in detail


def _ink_colour(F):
    """Mean colour of the brightest quarter of the ink cells on the black composite (what the thin lines are painted in)."""
    if "col" not in F:
        t = _tile(F, (0.0,) * 4, 64)[1]
        v = sorted((p for p in t if sum(p) > 36), key=sum, reverse=True)
        v = v[:max(1, len(v) // 4)]
        F["col"] = [sum(p[i] for p in v) / len(v) for i in range(3)]
    return F["col"]


def _same(A, B):
    if A["raw"] == B["raw"]:
        return True
    if A["c"] is None or B["c"] is None:
        return False
    co = _coarse(A, B)
    if co > COARSE_FAR:
        return False
    if A["ink"] < 0.15 and B["ink"] < 0.15:  # thin-line pictures: size families and resizes only, compared at 64 x 64 with no crop search
        m = (0.0,) * 4
        ca, cb = _ink_colour(A), _ink_colour(B)
        return all(abs(a - b) <= 0.2 * max(a, b) + 14 for a, b in zip(ca, cb)) and _structure(_tile(A, m, 64), _tile(B, m, 64), 64, 36) <= STRUCT_THIN
    ma, mb = _align(A, B)
    bad, st = _bad(_tile(A, ma, 16), _tile(B, mb, 16)), _structure(_tile(A, ma, 32), _tile(B, mb, 32), 32, 18)
    return (bad <= BAD and st <= STRUCT) if co <= COARSE else (bad <= 0.03 and st <= 0.04)


def run(env):
    fs = env["files"]
    F = [_load(f) for f in fs]
    n = len(fs)
    par = list(range(n))

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    for i in range(n):
        for j in range(i + 1, n):
            if find(i) != find(j) and _same(F[i], F[j]):
                par[find(i)] = find(j)
    gr = {}
    for i in range(n):
        gr.setdefault(find(i), []).append(i)
    groups, sing = [], []
    for g in gr.values():
        names = sorted(fs[i]["name"] for i in g)
        if len(g) < 2:
            sing.append(names[0])
        else:
            keeper = sorted(g, key=lambda i: (-F[i]["n"], fs[i]["name"]))[0]
            groups.append((names, fs[keeper]["name"]))
    groups.sort(key=lambda t: t[0][0])
    return json.dumps({"schema": "image-match-manifest-v1", "groups": [{"id": "g%03d" % (k + 1), "keeper": kp, "members": m} for k, (m, kp) in enumerate(groups)],
                       "singletons": sorted(sing)}, sort_keys=True, separators=(",", ":"))
