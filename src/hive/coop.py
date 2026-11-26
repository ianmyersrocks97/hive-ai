"""Cooperative round ("coop"): pure helpers. No store, no model, no container; discovery._loop owns every call and every ledger charge.
A recipe fixes how many independent candidates one round samples; selection uses ONLY public dev results and differential agreement on
generator-made inputs (never the hidden acceptance cases, never the proposer)."""
import hashlib
import inspect
import json
import random
import re

DIFF_SEED = 2026500000  # frozen into the experiment; distinct from every proposer seed (2026300000+) and the smoke range
SELECT = "dev>agree>dev_ms>sha"
LINES = {
    "A": "Method A: write the most direct solution that follows the spec section by section.",
    "B": "Method B: before writing code, list every rule and edge case the spec names as comments at the top, then write code that handles each one.",
    "C": ("Method C: use a different technique from the obvious one (for example an explicit character scanner or step-by-step normalization "
          "instead of one big regular expression) and validate every input rule before producing output."),
}
RECIPES = {"sample3": None, "diverse3": [LINES["A"], LINES["B"], LINES["C"]]}
SIZES = [2, 4, 6, 8, 3, 5, 3, 2]  # pages/rows per differential input; the last three also carry an error kind (mirrors gen_public.cases(): mostly valid, a few errors)


def frozen(recipe, diff_seed=DIFF_SEED):
    """The dict frozen into the experiment (every value binds the exp_id)."""
    if recipe not in RECIPES:
        raise ValueError(f"unknown coop recipe {recipe!r} (known: {sorted(RECIPES)})")
    return {"recipe": recipe, "branches": 3, "temperature": 0.7, "instructions": RECIPES[recipe], "select": SELECT, "diff_seed": diff_seed, "diff_inputs": 8}


def instruction(cp, branch):
    """The one extra final user-message line of this branch, or None."""
    return (cp["instructions"] or [None] * cp["branches"])[branch]


def diff_envs(gen_public, diff_seed, k):
    """k extra input envs from the capability's PUBLIC generator case(name, rng, n[, error]); `expected` is dropped here. None when it has no such generator."""
    case = getattr(gen_public, "case", None)
    if case is None or "rng" not in inspect.signature(case).parameters:
        return None
    doc = getattr(getattr(gen_public, "build", None), "__doc__", None) or ""
    errors = re.findall(r"'([a-z][a-z-]*)'", doc.partition("error:")[2])
    out = []
    for i in range(k):
        err = errors[i - (k - 3)] if i >= k - 3 and i - (k - 3) < len(errors) else None
        c = case(f"diff-{i}", random.Random(diff_seed + i), SIZES[i % len(SIZES)], *([err] if err else []))
        out.append(c["env"])
    return out


def digest(envs):
    return hashlib.sha256(json.dumps(envs, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def canon(raw, n):
    """Per-input canonical result of one candidate run (the run_isolated JSON): the output string, or the error class when it raised / returned a non-string."""
    out, errs = (raw["out"], raw["err"]) if isinstance(raw, dict) else (raw, [None] * n)
    return [("ERR:" + str(e).split(":")[0]) if e else ("ERR" if o is None else "OUT:" + str(o)) for o, e in zip(out, errs)]


def agreement(outs):
    """{sha: canonical outputs} -> {sha: sum over inputs of how many OTHER distinct candidates gave the identical result}. A crashed run (None) votes for nothing."""
    ok = {h: o for h, o in outs.items() if o is not None}
    return {h: sum(sum(1 for g, p in ok.items() if g != h and p[i] == o[i]) for i in range(len(o))) if h in ok else 0 for h, o in outs.items()}


def key(c):
    return [-c["dev_pass"], -(c.get("agreement") if isinstance(c.get("agreement"), int) else 0), c.get("dev_ms") or 0.0, c["sha"]]


def select(cands):
    """The winner of a round: dev pass desc, agreement desc, dev_ms asc, sha asc. Reads nothing else (no acceptance, no hidden result). None for no candidates."""
    return min(cands, key=key) if cands else None
