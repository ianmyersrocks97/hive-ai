"""Offline tutorial contract: stable identity, cosmetic packs, no setup side effects."""
import json
import os
import subprocess
import sys
from pathlib import Path

from hive import pantheon_guide as G
from hive import slot_registry as SR


ROOT = Path(__file__).resolve().parents[1]
EXPECTED = (
    ("intro", ("slot:place:P01",)),
    ("operator", ("slot:position:S01",)),
    ("permission_request", ("slot:place:P11",)),
    ("resources", ("slot:position:S07", "slot:place:P12")),
    ("continuation", ("slot:place:P02",)),
    ("questions", ("slot:place:P03",)),
    ("memory", ("slot:place:P05",)),
    ("recently_removed", ("slot:place:P07",)),
    ("background_learning", ("slot:place:P13",)),
    ("first_quest", ("slot:position:S01", "slot:position:S05", "slot:place:P06")),
    ("permissions_review", ("slot:place:P10",)),
    ("nightfall", ("slot:position:S12", "slot:place:P13")),
)


def test_twelve_acts_all_eighteen_presentations():
    registry = SR.load_registry()
    authority = None
    names = {}
    count = 0
    for pack in ("plain", "greek", "starship"):
        for edition, ceiling in registry.editions.items():
            for level in registry.levels:
                if registry.level_order(level) > registry.level_order(ceiling):
                    continue
                guide = G.build_guide(edition, level, pack)
                acts = guide["tutorial"]["acts"]
                assert len(acts) == 12
                assert [(a["id"], tuple(a["slot_ids"])) for a in acts] == list(EXPECTED)
                assert [a["number"] for a in acts] == list(range(12))
                authority = authority or guide["authority"]
                assert guide["authority"] == authority
                assert [c["id"] for c in guide["controls"]] == list(SR.CONTROL_IDS)
                pk = SR.load_pack(pack, registry)
                for act in acts:
                    assert act["teaches"] and act["plain_name"]
                    for slot in act["slots"]:
                        source = registry.slot(slot["id"])
                        assert source.plain_name in slot["label"]
                        assert (pk.display_name(slot["id"]) or source.plain_name) in slot["label"]
                        assert slot["label"] in act["name"]
                        if source.kind == "place":
                            assert slot["reach"]
                # Guide access must retain even P08/P09/P14 absent from the act itinerary.
                places = guide["tutorial"]["places"]
                assert {p["id"] for p in places} == {s.canonical for s in registry.of_kind("place")}
                assert all(p["label"] and p["reach"] for p in places)
                text = G.render_text(guide)
                for act in acts:
                    assert f'Act {act["number"]} [{act["id"]}]' in text
                    assert all(ref in text for ref in act["slot_ids"])
                assert all(p["label"] in text for p in places)
                names.setdefault(pack, [a["name"] for a in acts])
                count += 1
    assert count == 18
    assert len({tuple(value) for value in names.values()}) == 3


def test_instructions_never_claim_completion_or_unsupported_execution():
    guide = G.build_guide()
    acts = {a["id"]: a for a in guide["tutorial"]["acts"]}
    assert all(a["completion"] == "not-tracked" and a["stop_control"] == "stop" for a in acts.values())
    for key in ("intro", "operator", "questions", "memory", "recently_removed", "background_learning"):
        assert acts[key]["support"] == "instruction-only"
        assert acts[key]["commands"] == []
    assert all(a["support"] != "supported" for a in acts.values())
    for key in ("permission_request", "permissions_review"):
        assert all(" pantheon inspect " in command for command in acts[key]["commands"])
        assert "unsupported" in acts[key]["teaches"]
    assert acts["first_quest"]["commands"] == guide["first_run"]["commands"]
    commands = "\n".join(acts["first_quest"]["commands"])
    assert "restore the exact $S and $j" in commands
    assert "HIVE_RESOURCE_FIXTURE" in commands
    assert not guide["progress"]["completed"]


def test_fresh_cli_guide_has_no_writes_or_store_creation(tmp_path):
    store = tmp_path / "must-not-exist"
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    for command, fmt in (("guide", "json"), ("tutorial", "text")):
        result = subprocess.run([sys.executable, "-B", "-m", "hive", "--store", str(store),
                                 "pantheon", command, "--format", fmt], cwd=tmp_path,
                                env=env, capture_output=True, text=True, timeout=30)
        assert result.returncode == 0, (result.stdout, result.stderr)
        assert not list(tmp_path.iterdir())
        if fmt == "json":
            assert len(json.loads(result.stdout)["tutorial"]["acts"]) == 12
        else:
            assert "Act 11 [nightfall]" in result.stdout

    # An existing Store path is also inert when no bound job is requested.
    store.mkdir()
    sentinel = store / "untouched.bin"
    sentinel.write_bytes(b"existing-state")
    before = {p.relative_to(store): (p.read_bytes(), p.stat().st_mtime_ns)
              for p in store.rglob("*") if p.is_file()}
    result = subprocess.run([sys.executable, "-B", "-m", "hive", "--store", str(store),
                             "pantheon", "guide"], cwd=tmp_path, env=env,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert {p.relative_to(store): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in store.rglob("*") if p.is_file()} == before


def test_existing_read_only_progress_remains_separate(monkeypatch):
    monkeypatch.setattr(G.R, "inspect_bound", lambda store, job: {
        "bound": True, "steps": [{"step": 1, "verified_on_disk": True, "observation_ok": True}],
        "canonical": {"state": "VERIFIED"}, "problems": []})
    guide = G.build_guide(store="not-opened", job="real-bound-job")
    assert guide["progress"]["completed"] and guide["progress"]["accepted_steps"] == [1]
    assert all(a["completion"] == "not-tracked" for a in guide["tutorial"]["acts"])
