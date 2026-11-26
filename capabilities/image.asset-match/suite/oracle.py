"""Independent oracle for image.asset-match. Needs only the input env (so it also verifies unseen inputs at run time). Host side, Pillow + stdlib.
Algorithm: a perceptual distance of its own (central 84 percent of the picture, 24x24 grayscale, per-image mean/std normalised, mean absolute
difference) and union-find over pairs closer than THRESH. It shares no code with any candidate. THRESH sits inside a measured gap: the
generator refuses to write a case set unless the worst same-picture distance is below THRESH/1.25 and the best different-picture distance is
above THRESH*1.25 (see gen_private.py)."""
import base64
import io
import json

from PIL import Image

THRESH = 0.54
SIDE = 24


def decode(f):
    if f.get("format") != "base64":
        raise ValueError("input files must be base64")
    return base64.b64decode(f["data"], validate=True)


def signature(raw):
    im = Image.open(io.BytesIO(raw))
    im.load()
    im = im.convert("L")
    w, h = im.size
    box = (round(w * 0.08), round(h * 0.08), round(w * 0.92), round(h * 0.92))
    px = list(im.crop(box).resize((SIDE, SIDE), Image.BOX).tobytes())
    m = sum(px) / len(px)
    sd = (sum((p - m) ** 2 for p in px) / len(px)) ** 0.5
    return [0.0] * len(px) if sd < 1e-6 else [(p - m) / sd for p in px]


def distance(a, b):
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def render(groups, sizes):
    """Canonical manifest text. groups = lists of names (any order); sizes = {name: bytes}. Keeper = largest file, ties by smaller name."""
    gs = [sorted(g) for g in groups if len(g) > 1]
    gs.sort(key=lambda g: g[0])
    single = sorted(g[0] for g in groups if len(g) == 1)
    out = {"schema": "image-match-manifest-v1",
           "groups": [{"id": "g%03d" % (i + 1), "members": g, "keeper": sorted(g, key=lambda n: (-sizes[n], n))[0]} for i, g in enumerate(gs)],
           "singletons": single}
    return json.dumps(out, sort_keys=True, separators=(",", ":"))


def groups_of(env, thresh=THRESH):
    fs = env["files"]
    names = [f["name"] for f in fs]
    if len(set(names)) != len(names):
        raise ValueError("duplicate input names")
    raws = [decode(f) for f in fs]
    sig = [signature(r) for r in raws]
    par = list(range(len(fs)))

    def find(i):
        while par[i] != i:
            par[i] = par[par[i]]
            i = par[i]
        return i
    for i in range(len(fs)):
        for j in range(i + 1, len(fs)):
            if distance(sig[i], sig[j]) < thresh:
                par[find(i)] = find(j)
    by = {}
    for i, n in enumerate(names):
        by.setdefault(find(i), []).append(n)
    return list(by.values()), {n: len(r) for n, r in zip(names, raws)}, sig


def expected(env):
    g, sizes, _ = groups_of(env)
    return render(g, sizes)
