import sys, io, base64, json, random, math
sys.path.insert(0, "C:/hive-work/cmp/capabilities/image.asset-match/suite")
import gen_public as G
from PIL import Image

def truth_json(env, groups, sizes):
    # expected output from truth groups, per spec (own implementation)
    names = sorted(f["name"] for f in env["files"])
    gs = [sorted(g) for g in groups if len(g) >= 2]
    # merge duplicates of names? groups from build are disjoint
    gs.sort(key=lambda g: g[0])
    out = {"schema": "image-match-manifest-v1", "groups": [], "singletons": []}
    for i, g in enumerate(gs, 1):
        k = sorted(g, key=lambda n: (-sizes[n], n))[0]
        out["groups"].append({"id": "g%03d" % i, "keeper": k, "members": g})
    ing = {n for g in gs for n in g}
    out["singletons"] = sorted(n for n in names if n not in ing)
    return json.dumps(out, sort_keys=True, separators=(",", ":"))

def synth_cases(seed0, n_each=6):
    cs = []
    for s in range(n_each):
        rng = random.Random(seed0 + s)
        c = G.case("old%d" % (seed0 + s), rng, rng.randint(1, 5), rng.random() < .6)
        cs.append((c["name"], c["env"], c["expected"]))
        rng = random.Random(seed0 + 1000 + s)
        fam = rng.choice([("figure",), ("icon", "icon_rgba"), ("sparse",), ("figure", "icon", "icon_rgba", "sparse")])
        c = G.real_case("real%d" % (seed0 + s), rng, rng.randint(2, 5), rng.random() < .8, fam)
        cs.append((c["name"], c["env"], c["expected"]))
    return cs

def dev_cases():
    return [(c["name"], c["env"], c["expected"]) for c in G.cases()]

def score(run, cases, verbose=False):
    ok = 0; bad = []
    for name, env, exp in cases:
        try: out = run(env)
        except Exception as e: out = "ERR %r" % e
        if out == exp: ok += 1
        else: bad.append(name)
    return ok, len(cases), bad
