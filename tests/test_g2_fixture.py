"""G2 S1: the image.asset-match fixture suite. Written by the fixture author (a conductor-side agent, not Ian), independently of any adapter.
Checks the by-construction truth, the independent oracle and its measured threshold gap, determinism, bounds and that private cases never land in the repo."""
from __future__ import annotations

import json
import random
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT / "capabilities" / "image.asset-match" / "suite"
_BARE = ("baseline", "gen_private", "gen_public", "oracle")
_saved, _path = {n: sys.modules.pop(n) for n in _BARE if n in sys.modules}, list(sys.path)
sys.path.insert(0, str(SUITE))
import baseline  # noqa: E402
import gen_private as GP  # noqa: E402
import gen_public as P  # noqa: E402
import oracle  # noqa: E402
# The suite's bare module names are shared with evaluator/m1, m2 and c3: keep our module objects, but leave sys.modules and sys.path as
# they were, or a later test module's `import oracle` gets this suite's oracle (full-suite collection error at 9caa093).
for _n in _BARE:
    sys.modules.pop(_n, None)
sys.modules.update(_saved)
sys.path[:] = _path

NAME = re.compile(r"[A-Za-z0-9._ -]{1,128}")


def test_public_cases_deterministic_and_match_the_oracle():
    a, b = P.cases(), P.cases()
    assert a == b and len(a) == 6
    for c in a:
        assert oracle.expected(c["env"]) == c["expected"], c["name"]
        assert json.loads(c["expected"])["schema"] == "image-match-manifest-v1"


def test_truth_by_construction_equals_the_oracle_over_many_seeds():
    for seed in range(30):
        rng = random.Random(seed)
        env, groups, sizes = P.build(rng, rng.randint(1, 5), hard=seed % 2 == 0)
        assert oracle.expected(env) == oracle.render(groups, sizes), seed


def test_threshold_sits_inside_a_measured_wide_gap():
    rep = []
    cases = GP.generate(11, 24, rep)
    assert len(cases) == 24 and rep
    intra, inter = max(r[0] for r in rep), min(r[1] for r in rep)
    assert intra * 1.25 < oracle.THRESH < inter / 1.25  # the generator's own acceptance rule
    assert inter / intra > 1.5  # same-picture and different-picture distances are well separated
    print(f"GAP max_same_picture={intra:.3f} min_different_picture={inter:.3f} THRESH={oracle.THRESH}")


def test_private_generation_is_seeded_and_bounded():
    a, b, c = GP.generate(5, 6), GP.generate(5, 6), GP.generate(6, 6)
    assert a == b and GP.set_sha(a) == GP.set_sha(b) and GP.set_sha(a) != GP.set_sha(c)
    for case in GP.generate(21, 24):
        fs = case["env"]["files"]
        assert 2 <= len(fs) <= 20 and sum(len(f["data"]) * 3 // 4 for f in fs) <= 2 * 1024 * 1024
        assert all(len(f["data"]) * 3 // 4 <= 262144 and NAME.fullmatch(f["name"]) and f["format"] == "base64" for f in fs)
        assert len({f["name"].lower() for f in fs}) == len(fs)


def test_cli_writes_only_under_out_and_prints_hash_only(tmp_path):
    out = tmp_path / "priv"
    r = subprocess.run([sys.executable, "-I", str(SUITE / "gen_private.py"), "--out", str(out), "--seed", "3"], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout.strip().splitlines()[-1])
    assert set(got) == {"set_sha256", "n"} and got["n"] == 24
    cases = json.loads((out / got["set_sha256"] / "cases.json").read_text(encoding="utf-8"))
    assert GP.set_sha(cases) == got["set_sha256"]
    assert "expected" not in r.stdout and "base64" not in r.stdout
    assert not list(SUITE.glob("cases*")) and not (ROOT / ".hive" / "c3-private" / got["set_sha256"]).exists()


def test_oracle_is_order_and_name_invariant():
    c = P.cases()[5]
    env = c["env"]
    rev = {"files": list(reversed(env["files"]))}
    assert oracle.expected(rev) == c["expected"]
    # renaming files (keeping order) permutes names only: same group structure
    ren = {"files": [dict(f, name="Z%02d.png" % i) for i, f in enumerate(env["files"])]}
    a, b = json.loads(oracle.expected(env)), json.loads(oracle.expected(ren))
    assert sorted(len(g["members"]) for g in a["groups"]) == sorted(len(g["members"]) for g in b["groups"])
    assert len(a["singletons"]) == len(b["singletons"]) and len(a["groups"]) == len(b["groups"])


def test_mirror_and_lookalike_are_not_matches_but_variants_are():
    rng = random.Random(99)
    env, groups, _ = P.build(rng, 3, hard=True)
    out = json.loads(oracle.expected(env))
    grouped = {n for g in out["groups"] for n in g["members"]}
    # every hard negative (the last two groups, one file each) stays a singleton
    assert all(g[0] in out["singletons"] for g in groups[-2:])
    assert {n for g in groups[:-2] if len(g) > 1 for n in g} <= grouped


def test_every_name_appears_exactly_once_and_keeper_is_largest():
    for c in P.cases():
        o = json.loads(c["expected"])
        names = [n for g in o["groups"] for n in g["members"]] + o["singletons"]
        assert sorted(names) == sorted(f["name"] for f in c["env"]["files"])
        size = {f["name"]: len(f["data"]) * 3 // 4 for f in c["env"]["files"]}
        for g in o["groups"]:
            assert g["members"] == sorted(g["members"])
            assert g["keeper"] == sorted(g["members"], key=lambda n: (-oracle_size(c, n), n))[0]
        assert [g["id"] for g in o["groups"]] == ["g%03d" % (i + 1) for i in range(len(o["groups"]))]
        assert [g["members"][0] for g in o["groups"]] == sorted(g["members"][0] for g in o["groups"])
        assert size


def oracle_size(case, name):
    import base64
    return len(base64.b64decode(next(f for f in case["env"]["files"] if f["name"] == name)["data"]))


def test_scripted_baseline_finds_only_byte_identical_files():
    p = P.cases()
    assert sum(baseline.run(c["env"]) == c["expected"] for c in p) < len(p)  # it cannot see near-duplicates: expected to fail acceptance
    f = P.cases()[1]["env"]["files"]
    dup = {"files": [f[0], dict(f[0], name="copy of first.png"), f[1]]}
    o = json.loads(baseline.run(dup))
    assert o["groups"][0]["members"] == sorted([f[0]["name"], "copy of first.png"]) and o["singletons"] == [f[1]["name"]]


def test_oracle_rejects_non_base64_and_duplicate_names():
    f = P.cases()[0]["env"]["files"]
    with pytest.raises(ValueError):
        oracle.expected({"files": [dict(f[0], format="text"), f[1]]})
    with pytest.raises(ValueError):
        oracle.expected({"files": [f[0], dict(f[1], name=f[0]["name"])]})


def test_suite_never_names_a_tool_and_discloses_its_author():
    text = "".join(p.read_text(encoding="utf-8").lower() for p in SUITE.glob("*") if p.suffix in (".py", ".md"))
    assert not any(w in text for w in ("imagehash", "phash", "dhash", "opencv", "cv2", "skimage", "scikit"))
    assert "conductor-side agent" in (SUITE / "spec.md").read_text(encoding="utf-8") and "not ian" in text
    assert not (SUITE / "adapter.py").exists()
