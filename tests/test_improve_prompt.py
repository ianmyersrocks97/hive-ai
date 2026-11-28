"""WO-05: improvement prompt shows the whole parent body and the decoded public dev inputs; other prompts are untouched. No model, no network."""
import base64
import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from hive import capcontract as CC  # noqa: E402
from hive import discovery as D  # noqa: E402

EXT = "site.ref-extract"
DEV = D._load("gen_public", CC.get(EXT)).cases()
BODY = "# parent\n" + "x = 1\n" * 1330 + "#" * 3  # 7992 chars
OBJ = {"kind": "failure_class", "value": "wrong_output"}
GOLD_LEGACY = "645c8874e3a5fa14e73817ca7be39d6ad193f9e331e72f991623f9cfd5416a6d"
GOLD_SEALED = "22ad54f744f4c14d86617842006edfae776a4aa2a57ccff019269886b0213275"


def rec(improve=None, **fz):
    r = {"frozen": {"contract": {"capability_id": EXT}, "budget": {}, **fz}, "feedback": None}
    if improve:
        r["frozen"]["improve"] = {"base_body": improve, "objective": OBJ}
    return r


def user(r):
    return D.prompt(r, DEV)[1]["content"]


def test_non_improvement_prompts_are_byte_identical():
    # sha256 of the pre-change output on these fixed records (legacy placeholder view, and sealed decoded view)
    assert hashlib.sha256(user(rec()).encode()).hexdigest() == GOLD_LEGACY
    assert hashlib.sha256(user(rec(eval_policy=D.SEALED_POLICY)).encode()).hexdigest() == GOLD_SEALED


def test_improvement_prompt_has_whole_body_and_decoded_dev_text_and_no_qualification():
    assert len(BODY) == 7992
    t = user(rec(BODY))
    assert BODY in t and "truncated" not in t and "<base64 " not in t
    f0 = DEV[0]["env"]["files"][0]
    assert base64.b64decode(f0["data"]).decode()[:200].replace('"', '\\"').replace("\n", "\n") in t
    assert "qualif" not in t.lower()


def test_long_body_is_cut_at_the_named_cap_and_marked():
    t = user(rec("y" * (D.IMPROVE_BODY_MAX + 50)))
    assert "y" * D.IMPROVE_BODY_MAX in t and "y" * (D.IMPROVE_BODY_MAX + 1) not in t and f"truncated, {D.IMPROVE_BODY_MAX + 50} chars" in t


def test_prompt_fits_max_prompt_tokens():
    r = rec(BODY)
    r["frozen"]["budget"]["max_prompt_tokens"] = 8000
    msgs = D.prompt(r, DEV)
    assert sum(len(m["content"]) for m in msgs) // 4 + 1 <= 8000


# ---- WO-08: the improvement prompt fits the 8000-token request budget
RES = "site.ref-resolve"
RC = CC.get(RES)  # the repo contract (1.1.0)
RDEV = D._load("gen_public", RC).cases()
V1 = (Path(__file__).resolve().parents[1] / "capabilities" / RES / "suite" / "baseline.py").read_text(encoding="utf-8")
V1_BODY = V1 + "# pad\n" * 500  # a resolve v1 body of ~4 kB, the size the sleep cycle saw


def rrec(body=V1_BODY, previous_passes=(), feedback=None, best=None):
    r = {"frozen": {"contract": {"capability_id": RES}, "budget": {}, "improve": {"base_body": body, "objective": OBJ, "upgrade": {}}},
         "feedback": feedback, "baselines": {"previous": {"regression": list(previous_passes)}}}
    if best:
        r["best"] = best
    return r


def est(msgs):
    return sum(len(m["content"]) for m in msgs) // 4 + 1


def test_real_upgrade_prompt_fits_budget_first_and_feedback_call():
    first = D.prompt(rrec(), RDEV)
    assert est(first) <= D.IMPROVE_PROMPT_TOKENS and len(RDEV) > 5
    fb = D.prompt(rrec(feedback="first diff: case x expected A got B " * 20, best={"dev_pass": 3, "body": "z = 1\n" * 900}), RDEV)
    assert est(fb) <= D.IMPROVE_PROMPT_TOKENS
    print("tokens", est(first), est(fb))


def test_parent_failing_cases_come_first_and_whole():
    passes = [k["name"] for k in RDEV[:-3]]  # the parent fails only the last three
    t = D.prompt(rrec(previous_passes=passes), RDEV)[1]["content"]
    pos = [t.index("- " + k["name"] + "\n") for k in RDEV[-3:]]
    assert pos == sorted(pos) and all(p < t.index("- " + RDEV[0]["name"] + "\n") for p in pos)
    for k in RDEV[-3:]:  # whole: the full expected text is there
        assert str(k["expected"]) in t


def test_feedback_and_best_body_are_kept_and_omitted_cases_named():
    fbk = "FIRSTDIFF-MARK " * 30
    t = D.prompt(rrec(feedback=fbk, best={"dev_pass": 1, "body": "BESTBODY = 1\n" * 100}), RDEV)[1]["content"]
    assert fbk in t and "BESTBODY" in t
    assert all(("- " + k["name"] + "\n") in t for k in RDEV)  # every case at least by name
    assert "omitted for length; your code is still checked on it" in D.prompt(rrec("q = 1\n" * 3000, feedback=fbk), RDEV)[1]["content"]


def test_no_qualification_data_never_mentions_qualification():
    assert "qualif" not in D.prompt(rrec(), RDEV)[1]["content"].lower()
