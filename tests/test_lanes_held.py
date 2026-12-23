"""The everyday model is never used beside a HexGenieOS engine that holds the card, also one started by hand. STUBBED: only state files."""
import copy
import json

import pytest

from hive import gpu_swap as GS, model_dispatch as MD, roster as R


@pytest.fixture
def card(monkeypatch):
    c = copy.deepcopy(MD.load(None))
    monkeypatch.setattr(GS, "possible", lambda cfg=None: True)
    monkeypatch.setattr(GS, "_big", lambda *a, **k: pytest.fail("nothing may be started, stopped or asked"))
    d = GS.state_dir(c)
    d.mkdir(parents=True, exist_ok=True)
    return c, d


@pytest.mark.parametrize("name", ["hexgenie-local-big.json", "hexgenie-lms-lane.json", "hexgenie-media-lane.json"])
def test_no_everyday_work_while_a_lane_holds_the_card(card, monkeypatch, name):
    c, d = card
    with GS.resident(c, wait_s=0):
        pass
    (d / name).write_text("{}")
    with pytest.raises(GS.SwapError, match=name), GS.resident(c, wait_s=0):
        pass
    monkeypatch.setattr(R, "problems", lambda *a, **k: [])
    monkeypatch.setattr(R, "fits_beside", lambda *a: True)
    monkeypatch.setitem(c["on_demand"], "resident_wait_s", 0)
    with pytest.raises(GS.SwapError, match=name), GS.beside("text-embedding-nomic-embed-text-v1.5", c):
        pass
    monkeypatch.setattr(GS, "_loaded", lambda *a: True)
    with GS.interactive("off", c) as choice:
        assert choice["model"] is None and choice["reason"] == "swap_in_progress"
    (d / name).unlink()
    with GS.resident(c, wait_s=0):
        pass


def test_a_borrowed_engine_that_still_holds_the_card_also_blocks(card):
    c, d = card
    (d / "swap.json").write_text(json.dumps({"backend": "ornith-1.0-9b", "phase": "ready", "borrowed": True}))
    (d / "hexgenie-lms-lane.json").write_text("{}")
    with pytest.raises(GS.SwapError), GS.resident(c, wait_s=0):
        pass


def test_a_cpu_media_engine_does_not_block(card):
    c, d = card
    (d / "hexgenie-media-triposr.json").write_text("{}")
    with GS.resident(c, wait_s=0):
        pass


def test_the_real_folder_is_configured(card, monkeypatch):
    monkeypatch.delenv("HIVE_SWAP_DIR")
    assert card[0]["on_demand"]["lane_state_dir"].endswith("/runtime/basalt") and GS.lanes_held(card[0]) is not None
