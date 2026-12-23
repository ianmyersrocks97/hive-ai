"""Media members of the local team: endpoint rule, routing, the run path and its owner token. STUBBED: a tiny fake lane, no engine, no GPU."""
import json
import sys

import pytest

from hive import gpu_swap as GS, m2_model as M, model_dispatch as MD, roster as R
from test_gpu_swap import BIG, GPT, big, config, join, team  # noqa: F401 - fixtures

IMAGE, OCR = "juggernaut-xl", "tesseract-5.4-eng"
LANE = '''import json, os, pathlib, sys
verb, engine, job = sys.argv[1:4]
work = json.loads(pathlib.Path(job).read_text())
if work.get("fail"): sys.exit("bad job")
out = pathlib.Path("made.txt"); out.write_text(json.dumps({"owner": os.environ.get("HIVE_SWAP_OWNER"), "work": work}))
print("noise"); print(json.dumps({"engine": work.get("as", engine), "output": work.get("out", str(out.resolve())), "ai_generated": True}))
'''


@pytest.fixture
def media(tmp_path, monkeypatch, big, team):  # noqa: F811
    lane = tmp_path / "scaffold" / "gateway"
    lane.mkdir(parents=True)
    (lane / "media_lane.py").write_text(LANE)
    monkeypatch.setenv("HIVE_HEXGENIE_ROOT", str(tmp_path))
    monkeypatch.setenv("HIVE_SWAP_OWNER", "someone else")
    return team(IMAGE, OCR, python=sys.executable)


def seen(result):
    return json.loads(open(result["output"]).read())


def test_a_card_job_runs_in_a_session_with_its_token_and_gives_the_card_back(media, big):  # noqa: F811
    got = seen(R.run({"task_type": "image-generate"}, {"prompt": "x"}, media))
    assert got["work"] == {"prompt": "x"} and len(got["owner"]) == 32 and got["owner"] == big.owner
    assert big.n("start") == 1 and big.everyday and not big.up


def test_a_cpu_job_never_touches_the_card(media, big):  # noqa: F811
    assert seen(R.run({"task_type": "ocr"}, {"image": "x"}, media))["owner"] is None and big.calls == []


@pytest.mark.parametrize("work", [{"fail": 1}, {"as": "other"}, {"out": "D:/no/such/file"}])
def test_a_failed_job_is_loud_and_restores_the_everyday_model(media, big, work):  # noqa: F811
    with pytest.raises(RuntimeError):
        R.run({"task_type": "image-generate"}, work, media)
    assert big.everyday and not big.up and not GS.holding()


def test_an_engine_started_by_hand_is_not_used(media, big):  # noqa: F811
    big.hand_start()
    with pytest.raises(M.Refused, match="someone else"):
        R.run({"task_type": "image-generate"}, {"prompt": "x"}, media)
    assert big.up


def test_unready_and_chat_jobs_are_refused(media):
    for task in ("video-generate", "hard-reasoning", None):
        with pytest.raises(M.Refused, match="nobody can do"):
            R.run({"task_type": task}, {}, media)


def test_media_members_are_never_chat_and_only_one_shot_engines_lack_an_endpoint(media, tmp_path):
    media["roster"]["models"][IMAGE]["endpoint"] = None
    assert "endpoint is not loopback" in R.problems(IMAGE, media)
    media["roster"]["models"][OCR]["endpoint"] = "http://example.com/"
    assert "endpoint is not loopback" in R.problems(OCR, media)
    media["roster"]["models"][OCR].update(endpoint=None, runner="os")
    assert "adapter is not a HexGenieOS module" in R.problems(OCR, media)
    chat = {GPT, BIG, "ornith-1.0-9b", "qwen35-9b-antidoom"}
    assert {e["role"] for i, e in media["roster"]["models"].items() if i not in chat} <= set(R.CHAT_ROLES_EXCLUDED)


def test_the_check_wants_the_expected_text(media):
    media["roster"]["models"][OCR]["check_job"] = {"image": "a sign"}
    media["roster"]["models"][OCR]["check_expect"] = "a sign"
    assert "loaded and answered" in R.check(OCR, media)
    media["roster"]["models"][OCR]["check_expect"] = "LANTERN"
    with pytest.raises(M.Refused, match="without 'LANTERN'"):
        R.check(OCR, media)


def test_pickle_members_wait_for_the_owner():
    for i in ("triposr", "voicebox-kokoro-82m"):
        assert any("Ian's ruling" in x for x in R.problems(i, MD.load(None)))
