"""Public dev cases and the shared deterministic image builder for image.asset-match.
Fixture author: a conductor-side agent, NOT Ian. Written independently of any adapter and of any candidate tool; ground truth is by construction
(which variants descend from which base picture), and every case is checked against the independent oracle before it is accepted."""
import base64
import io
import os
import random
import sys

from PIL import Image, ImageDraw, ImageEnhance, ImageOps

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import oracle  # noqa: E402

STEMS = ["IMG", "photo", "Scan", "asset", "DSC", "holiday", "Logo final", "banner", "tile", "screenshot"]


def scene(rng, w=112, h=84, cells=None):
    """A synthetic picture: a smooth random colour field (6x5 cells, bicubic) plus 3 large hard-edged shapes. Different seeds differ
    strongly; `cells` reuses another picture's cell colours in a new layout (a same-palette hard negative)."""
    if cells is None:
        cells = [tuple(rng.randint(0, 255) for _ in range(3)) for _ in range(30)]
    c = Image.new("RGB", (6, 5))
    c.putdata(cells)
    im = c.resize((w, h), Image.BICUBIC)
    d = ImageDraw.Draw(im)
    for k in range(3):
        x0, y0 = rng.randint(0, w - 40), rng.randint(0, h - 30)
        (d.rectangle if k % 2 else d.ellipse)([x0, y0, x0 + rng.randint(25, 45), y0 + rng.randint(18, 32)],
                                              fill=tuple(rng.randint(0, 255) for _ in range(3)))
    return im, cells


def variant(rng, base, kind):
    """kind: exact | rename | resize | jpeg | crop | bright | mixed. Returns (image, fmt)."""
    im, fmt = base.copy(), "PNG"
    if kind in ("resize", "mixed"):
        s = rng.uniform(0.6, 1.4)
        im = im.resize((max(24, round(im.width * s)), max(24, round(im.height * s))), Image.BICUBIC)
    if kind in ("crop", "mixed"):
        w, h = im.size
        l, t, r, b = (rng.uniform(0.0, 0.08) for _ in range(4))
        im = im.crop((round(w * l), round(h * t), w - round(w * r), h - round(h * b)))
    if kind in ("bright", "mixed"):
        im = ImageEnhance.Brightness(im).enhance(rng.uniform(0.85, 1.15))
    if kind in ("jpeg", "mixed"):
        fmt = "JPEG"
    return im, fmt


def encode(im, fmt, rng):
    buf = io.BytesIO()
    if fmt == "JPEG":
        im.convert("RGB").save(buf, "JPEG", quality=rng.randint(45, 90))
    else:
        im.save(buf, "PNG")
    return buf.getvalue()


def file_name(rng, fmt, used):
    while True:
        n = f"{rng.choice(STEMS)}_{rng.randint(1, 9999):04d}{rng.choice(['', ' copy', ' - Copy', '-final'])}"
        n += rng.choice([".jpg", ".jpeg", ".JPG"] if fmt == "JPEG" else [".png", ".PNG"])
        if n.lower() not in used:
            used.add(n.lower())
            return n


def build(rng, n_bases, hard=True, size=(112, 84)):
    """-> (env, truth_groups, sizes). Each base gets 1-4 files (exact copy under another name / resize / re-encode / crop / brightness / mixed);
    when hard, extra single files are a mirrored base and a same-colours different-layout picture (both must NOT match their source)."""
    used, files, groups, sizes = set(), [], [], {}
    made = [scene(rng, *size) for _ in range(n_bases)]
    bases = [m[0] for m in made]
    extra = []
    if hard:
        extra.append(ImageOps.mirror(bases[0]))
        cells = list(made[-1][1])
        rng.shuffle(cells)
        extra.append(scene(rng, *size, cells=cells)[0])
    for k, base in enumerate(bases + extra):
        grp = []
        for kind in rng.sample(["exact", "rename", "resize", "jpeg", "crop", "bright", "mixed"], rng.randint(1, 4) if k < len(bases) else 1):
            im, fmt = variant(rng, base, kind)
            raw = encode(im, fmt, rng)
            name = file_name(rng, fmt, used)
            files.append({"name": name, "format": "base64", "data": base64.b64encode(raw).decode("ascii")})
            sizes[name] = len(raw)
            grp.append(name)
        groups.append(grp)
    order = list(range(len(files)))
    rng.shuffle(order)
    return {"files": [files[i] for i in order]}, groups, sizes


def case(name, rng, n_bases, hard=True):
    env, groups, sizes = build(rng, n_bases, hard)
    return {"name": name, "env": env, "expected": oracle.render(groups, sizes)}  # truth by construction


def cases():
    rng = random.Random(20261126)
    return [case("two-copies-and-one-other", rng, 2, False), case("three-pictures", rng, 3, False), case("one-picture-and-lookalikes", rng, 1, True),
            case("mirror-is-not-a-match", rng, 2, True), case("many-variants", rng, 4, False), case("mixed-with-distractors", rng, 4, True)]
