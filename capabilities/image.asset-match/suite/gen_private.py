"""Acceptance cases for image.asset-match from a random seed, written ONLY under --out (gitignored) with their answers.
Prints just {"set_sha256","n"}. Every case is accepted only if (1) the independent oracle equals the by-construction truth and
(2) the measured distance gap is wide: worst same-picture distance < THRESH/1.25 and best different-picture distance > THRESH*1.25."""
import argparse
import hashlib
import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gen_public  # noqa: E402
import oracle  # noqa: E402


def gap(env, groups):
    """(max distance inside a truth group, min distance between pictures of different groups)."""
    names = [f["name"] for f in env["files"]]
    sig = [oracle.signature(oracle.decode(f)) for f in env["files"]]
    grp = {n: i for i, g in enumerate(groups) for n in g}
    intra, inter = 0.0, 9e9
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            d = oracle.distance(sig[i], sig[j])
            if grp[names[i]] == grp[names[j]]:
                intra = max(intra, d)
            else:
                inter = min(inter, d)
    return intra, inter


def generate(seed, n=24, report=None):
    rng, cases = random.Random(seed), []
    while len(cases) < n:
        env, groups, sizes = gen_public.build(rng, rng.randint(2, 5), hard=rng.random() < 0.6)
        if len(env["files"]) > 20:
            continue
        intra, inter = gap(env, groups)
        if intra * 1.25 >= oracle.THRESH or inter <= oracle.THRESH * 1.25:
            continue  # ambiguous picture pair: regenerate, never score it
        truth = oracle.render(groups, sizes)
        if oracle.expected(env) != truth:  # a wide gap yet a different answer can only be a bug in the oracle or the builder
            raise SystemExit("oracle disagrees with the by-construction truth: fixture rejected")
        if report is not None:
            report.append((intra, inter))
        cases.append({"name": f"random-{len(cases)}", "env": env, "expected": truth})
    return cases


def set_sha(cases):
    return hashlib.sha256(json.dumps(cases, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int)
    a = ap.parse_args(argv)
    cases = generate(random.SystemRandom().randrange(2**62) if a.seed is None else a.seed)
    sha = set_sha(cases)
    d = os.path.join(a.out, sha)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "cases.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(cases, f, sort_keys=True, separators=(",", ":"))
    print(json.dumps({"set_sha256": sha, "n": len(cases)}))


if __name__ == "__main__":
    main()
