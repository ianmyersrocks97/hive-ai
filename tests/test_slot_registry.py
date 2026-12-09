"""T51 ID integrity, T52 composition lock, T55 edition parity for hive.slot_registry (zero model calls)."""
import copy
import re
import shutil
from pathlib import Path

import pytest
import yaml

from hive import slot_registry as sr

ROOT = Path(__file__).resolve().parents[1]
CFG = ROOT / "configs"


@pytest.fixture(scope="module")
def reg():
    return sr.load_registry()


@pytest.fixture
def cfg(tmp_path):
    """Writable copy of slots.yaml + theme-packs for mutation tests."""
    shutil.copy(CFG / "slots.yaml", tmp_path / "slots.yaml")
    shutil.copytree(CFG / "theme-packs", tmp_path / "theme-packs")
    return tmp_path


def mutate(path, fn):
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    fn(data)
    path.write_text(yaml.safe_dump(data, sort_keys=False, width=1000), encoding="utf-8")


# ---------------------------------------------------------------- registry shape
def test_registry_has_44_stable_slots(reg):
    assert [len(reg.of_kind(k)) for k in ("position", "place", "domain")] == [21, 14, 9]
    assert len(reg.slots) == 44 and len({s.canonical for s in reg.slots}) == 44
    pos = {s.id: (s.key, s.lock) for s in reg.of_kind("position")}
    assert pos["S01"] == ("LEAD", "open") and pos["S02"] == ("CONTINUITY", "locked")
    assert pos["S05"] == ("JUDGE", "split") and pos["S13"] == ("ROUTER", "split") and pos["S16"] == ("MENDER", "open")
    assert [i for i, (_, lock) in pos.items() if lock == "open"] == ["S01", "S10", "S11", "S16", "S17"]
    assert [i for i, (_, lock) in pos.items() if lock == "split"] == ["S04", "S05", "S12", "S13", "S18"]
    assert reg.slot("slot:place:P09").tab_in == "P04" and reg.slot("slot:place:P12").tab_in == "P01"


def test_registry_theme_neutral_and_no_pack_strings_outside_packs(reg):
    names = set()
    for pk in ("greek", "starship"):
        p = sr.load_pack(pk, reg)
        names |= {n for n in p.names.values()} | {l for ls in p.member_labels.values() for l in ls}
    for f in (CFG / "slots.yaml", ROOT / "src" / "hive" / "slot_registry.py"):
        text = f.read_text(encoding="utf-8").casefold()
        hits = [n for n in names if re.search(r"(?<![a-z])" + re.escape(n.casefold()) + r"(?![a-z])", text)]
        assert not hits, (f.name, hits)


# ---------------------------------------------------------------- T51 namespaces
@pytest.mark.parametrize("bad", ["S01", "D6", "P13", "X12", "C01", "T51", "", " slot:position:S01", "slot:position:S1", "slot:position:S22",
                                 "slot:position:S001", "slot:place:S01", "slot:position:s01", "slot:domain:D10", "hive:sys:S03", "hive:cap:C27",
                                 "slot:position", "nope:thing:S01", "inv:ext:X13", "hive:gap:CGX38", None, 5, "slot:position:S01\n"])
def test_bare_and_out_of_range_references_rejected(bad):
    with pytest.raises(ValueError):
        sr.validate_reference(bad)


@pytest.mark.parametrize("ok", ["slot:position:S01", "slot:place:P14", "slot:domain:D09", "hive:cap:C26", "hive:sys:SYS11", "hive:gap:CGX37",
                                "hive:gap:N13", "hive:family:numeric@v1", "hive:work:W15b-A", "hive:rtx:RT-X07", "inv:cap:F48", "inv:ext:X14",
                                "web:chapter:S00", "web:demo:D23", "v2:D17", "edition.pantheon", "profile.gpu_large", "device.role.phone", "PRIO2",
                                "hive:lane:L0", "hive:risk:R3", "note:COHESIVE"])
def test_valid_references_round_trip(ok):
    assert sr.validate_reference(ok) == ok


def test_v3_read_alias_maps_to_hive_without_cross_namespace_joins():
    assert sr.validate_reference("v3:cap:C05") == "hive:cap:C05"
    assert sr.validate_reference("v3:sys:S07") == "hive:sys:SYS07"  # V3 wrote system areas as S01-S11
    for bad in ("v3:slot:position:S01", "v3:S01", "v3:sys:S12"):
        with pytest.raises(ValueError):
            sr.validate_reference(bad)


def test_planted_short_id_collisions_cannot_join(reg):
    """S/D/P/X letters recur across namespaces; the qualified forms never compare equal."""
    same_local = ["slot:position:S01", "hive:sys:SYS01", "web:chapter:S01"]
    d = ["slot:domain:D01", "web:demo:D01", "v2:D1"]
    p = ["slot:place:P01", "inv:principle:P01"]
    x = ["inv:ext:X12", "hive:gap:CGX12"]
    for group in (same_local, d, p, x):
        assert len({sr.validate_reference(v) for v in group}) == len(group)
    for kind_ref in ("slot:place:D01", "slot:domain:P01", "slot:position:D01"):
        with pytest.raises(ValueError):
            sr.validate_reference(kind_ref)


def test_namespace_range_and_prefix_collisions_refused(cfg):
    def dup_prefix(d):
        d["namespaces"][14]["ranges"].append({"prefix": "G", "lo": 40, "hi": 50, "width": 2})  # hive:gap, second G range

    def dup_ns(d):
        d["namespaces"].append(copy.deepcopy(d["namespaces"][0]))

    def ext_head(d):
        d["namespaces"].append({"ns": "slot:position:x", "pattern": "[a-z]"})

    def bad_range(d):
        d["namespaces"][0]["ranges"][0]["hi"] = 0
        d["namespaces"][0]["ranges"][0]["lo"] = 5

    for fn in (dup_prefix, dup_ns, ext_head, bad_range):
        fresh = cfg / f"{fn.__name__}.yaml"
        shutil.copy(cfg / "slots.yaml", fresh)
        mutate(fresh, fn)
        with pytest.raises(sr.RegistryError):
            sr.load_registry(fresh)


def test_registry_rejects_duplicates_unknowns_gaps_and_bad_locks(cfg):
    cases = {
        "dup_id": lambda d: d["slots"].__setitem__(1, {**d["slots"][1], "id": d["slots"][0]["id"]}),
        "dup_key": lambda d: d["slots"][1].__setitem__("key", d["slots"][0]["key"]),
        "dup_name": lambda d: d["slots"][2].__setitem__("plain_name", d["slots"][1]["plain_name"].upper()),
        "unknown_field": lambda d: d["slots"][0].__setitem__("authority", "root"),
        "out_of_range": lambda d: d["slots"][-1].__setitem__("id", "D10"),
        "missing_slot": lambda d: d["slots"].pop(),
        "bad_lock": lambda d: [s for s in d["slots"] if s["id"] == "S02"][0].__setitem__("lock", "maybe"),
        "bad_level": lambda d: d["slots"][0].__setitem__("min_level", "expert"),
        "tab_cycle": lambda d: [s for s in d["slots"] if s["id"] == "P07"][0].__setitem__("tab_in", "P08"),
        "extra_top": lambda d: d.__setitem__("hidden_admin", True),
        "eight_controls": lambda d: d["controls"].append({"id": "root", "name": "Root", "place": "P01"}),
        "control_unreachable": lambda d: d["controls"][0].__setitem__("place", "P14"),
        "s01_hidden": lambda d: [s for s in d["slots"] if s["id"] == "S01"][0].__setitem__("min_level", "guided"),
    }
    for name, fn in cases.items():
        f = cfg / f"{name}.yaml"
        shutil.copy(cfg / "slots.yaml", f)
        mutate(f, fn)
        with pytest.raises(sr.RegistryError):
            sr.load_registry(f)


def test_yaml_duplicate_keys_refused(tmp_path):
    f = tmp_path / "dup.yaml"
    f.write_text("pack: a\npack: b\n", encoding="utf-8")
    with pytest.raises(sr.RegistryError, match="duplicate key"):
        sr._read_yaml(f)


def test_missing_config_message_flags_packaging():
    with pytest.raises(FileNotFoundError, match="not packaged"):
        sr.load_registry(CFG / "nope.yaml")


# ---------------------------------------------------------------- aliases
def test_legacy_seat_aliases_resolve_and_round_trip(reg):
    table = sr.legacy_seat_aliases(reg)
    before = copy.deepcopy(table)
    assert sr.resolve_slot("zeus", table) == "slot:position:S01" and sr.resolve_slot("Zeus", table) == "slot:position:S01"
    assert sr.resolve_slot("the fates", table) == "slot:position:S19"
    assert sr.resolve_slot("JUDGE", table) == "slot:position:S05" and sr.resolve_slot("athena", table) == "slot:position:S05"  # Athena stays S05, not D06
    assert table == before  # lookup mutates nothing
    assert sr.resolve_slot("slot:domain:D06") == "slot:domain:D06"
    inv = sr.invert_aliases(table)
    assert set(inv) == {s.canonical for s in reg.of_kind("position")}
    for slot, keys in inv.items():
        assert all(sr.resolve_slot(k, table) == slot for k in keys)
    for bad in ("S01", "nobody", "slot:position:S99", "hive:cap:C01"):
        with pytest.raises(ValueError):
            sr.resolve_slot(bad, table)
    with pytest.raises(ValueError):  # a bare ID is not a legacy key unless the caller supplies it
        sr.resolve_slot("S01")
    assert sr.resolve_slot("old-seat-7", {"old-seat-7": "slot:position:S10"}) == "slot:position:S10"
    with pytest.raises(ValueError):  # alias targets are validated too
        sr.resolve_slot("old", {"old": "S10"})


# ---------------------------------------------------------------- packs
def test_greek_and_starship_fill_all_44_with_corrections(reg):
    g = sr.load_pack("greek", reg)
    assert len(g.names) == 44 and g.unfilled == ()
    assert g.names["slot:domain:D06"] == "Urania" and g.names["slot:position:S05"] == "Athena"
    assert g.names["slot:place:P13"] == "Cave of Hypnos" and g.names["slot:place:P09"] == "Tartarus"
    assert g.names["slot:place:P05"] != g.names["slot:position:S04"] and g.names["slot:place:P12"] != g.names["slot:position:S07"]
    assert g.names["slot:domain:D05"] == "Talos" and g.names["slot:position:S10"] == "Hephaestus"
    assert "Heracles" in g.member_labels["slot:domain:D01"] and {"Thalia", "Melpomene"} <= set(g.member_labels["slot:domain:D02"])
    assert "Urania" not in g.member_labels.get("slot:domain:D01", ())
    s = sr.load_pack("starship", reg)
    assert len(s.names) == 44 and s.names["slot:place:P01"] == "The Bridge" and s.names["slot:position:S01"] == "Captain"
    assert not set(map(str.casefold, s.names.values())) & set(map(str.casefold, g.names.values()))


def test_plain_pack_and_five_unfilled_fall_back_to_plain(reg, cfg):
    plain = sr.project_interface("edition.pantheon", pack="plain")
    assert all(not r["filled"] for k in ("positions", "places", "domains") for r in plain[k])
    mutate(cfg / "theme-packs" / "greek.yaml", lambda d: [d["positions"].pop("S21"), d["places"].pop("P09"), d["domains"].pop("D08"), d["positions"].pop("S03"), d["places"].pop("P14")])
    shutil.copy(cfg / "theme-packs" / "greek.yaml", cfg / "theme-packs" / "five.yaml")
    mutate(cfg / "theme-packs" / "five.yaml", lambda d: d.__setitem__("pack", "five"))
    five = sr.load_pack("five", reg, packs_dir=cfg / "theme-packs")
    assert len(five.unfilled) == 5 and "slot:position:S21" in five.unfilled
    out = sr.project_interface("edition.pantheon", pack=five, registry=reg)
    s21 = [p for p in out["positions"] if p["id"] == "slot:position:S21"][0]
    assert s21["label"] == "Challenger" and not s21["filled"]
    s01 = out["positions"][0]
    assert s01["label"] == "Zeus · Operator"
    hidden = sr.project_interface("edition.pantheon", pack="greek", show_plain=False)
    assert hidden["positions"][0]["label"] == "Zeus"


def test_pack_with_missing_labels_in_other_places_still_runs(reg):
    for edition in ("edition.butler", "edition.genie", "edition.pantheon"):
        out = sr.project_interface(edition, pack="starship")
        assert all(r["label"] is None or r["label"] for k in ("positions", "places", "domains") for r in out[k])


def test_pack_validation_refuses_bad_packs(reg, cfg):
    packs = cfg / "theme-packs"

    def make(name, fn):
        shutil.copy(packs / "greek.yaml", packs / f"{name}.yaml")
        mutate(packs / f"{name}.yaml", lambda d: (d.__setitem__("pack", name), fn(d)))
        return name

    cases = {
        "dupname": lambda d: d["positions"]["S06"].__setitem__("name", "zeus"),
        "dupmember": lambda d: d["domains"]["D07"].__setitem__("member_labels", ["Apollo"]),
        "authority": lambda d: d["positions"]["S02"].__setitem__("lock", "open"),
        "permissions": lambda d: d.__setitem__("permissions", {"S02": "all"}),
        "unknownslot": lambda d: d["positions"].__setitem__("S22", {"name": "Nobody"}),
        "wrongsection": lambda d: d["places"].__setitem__("S01", {"name": "Elsewhere"}),
        "both": lambda d: d.__setitem__("unfilled", ["S01"]),
        "idname": lambda d: d["positions"]["S01"].__setitem__("name", "S05"),
        "newline": lambda d: d["positions"]["S01"].__setitem__("line", "a\nb"),
        "vocab": lambda d: d["vocabulary"].__setitem__("delete_everything", "x"),
        "member_labels_on_position": lambda d: d["positions"]["S01"].__setitem__("member_labels", ["x"]),
    }
    for name, fn in cases.items():
        make(name, fn)
        with pytest.raises(sr.RegistryError):
            sr.load_pack(name, reg, packs_dir=packs)
    shutil.copy(packs / "greek.yaml", packs / "other.yaml")  # declared name must match the file
    with pytest.raises(sr.RegistryError):
        sr.load_pack("other", reg, packs_dir=packs)
    for bad in ("../greek", "Greek", "", "a/b", None):
        with pytest.raises(ValueError):
            sr.load_pack(bad, reg)


def test_packs_cannot_alter_authority_or_visibility(reg):
    base = sr.project_interface("edition.pantheon", pack="plain")
    for pk in ("greek", "starship"):
        out = sr.project_interface("edition.pantheon", pack=pk)
        assert out["authority"] == base["authority"]
        strip = lambda o: [(r["id"], r["presentation"], r.get("reach")) for k in ("positions", "places", "domains") for r in o[k]]
        assert strip(out) == strip(base) and out["controls"] == base["controls"]


# ---------------------------------------------------------------- levels, editions, controls (T55)
@pytest.mark.parametrize("edition,ceiling", [("edition.butler", "simple"), ("edition.genie", "guided"), ("edition.pantheon", "advanced")])
def test_edition_ceiling_and_default_level(edition, ceiling):
    assert sr.project_interface(edition)["level"] == ceiling
    order = ["simple", "guided", "advanced"]
    for lvl in order:
        if order.index(lvl) <= order.index(ceiling):
            assert sr.project_interface(edition, lvl)["level"] == lvl
        else:
            with pytest.raises(ValueError, match="ceiling"):
                sr.project_interface(edition, lvl)


def test_bad_edition_or_level_refused():
    for ed in ("butler", "edition.deluxe", "edition.Butler", None):
        with pytest.raises(ValueError):
            sr.project_interface(ed)
    with pytest.raises(ValueError):
        sr.project_interface("edition.pantheon", "expert")


def test_levels_show_spec_positions_places_and_domains():
    s = sr.project_interface("edition.butler", "simple")
    assert [p["presentation"] for p in s["positions"]].count("full") == 1 and s["positions"][0]["presentation"] == "full"
    assert all(p["presentation"] == "status" for p in s["positions"][1:12]) and all(p["presentation"] == "hidden" for p in s["positions"][12:])
    assert [p["id"][-3:] for p in s["places"] if p["presentation"] == "full"] == ["P01", "P02", "P03", "P05", "P06", "P07", "P10"]
    assert all(d["presentation"] == "unnamed" and d["label"] is None for d in s["domains"])
    g = sr.project_interface("edition.genie", "guided")
    assert [p["id"][-3:] for p in g["places"] if p["presentation"] == "full"] == ["P01", "P02", "P03", "P04", "P05", "P06", "P07", "P10", "P12", "P13"]
    assert sum(p["presentation"] == "full" for p in g["positions"]) == 12 and all(p["presentation"] == "hidden" for p in g["positions"][12:])
    a = sr.project_interface("edition.pantheon", "advanced", "greek")
    assert all(p["presentation"] == "full" for k in ("positions", "places") for p in a[k])
    assert a["domains"][0]["member_labels"] and set(g["character_sheet"]) > set(s["character_sheet"])


@pytest.mark.parametrize("edition", ["edition.butler", "edition.genie", "edition.pantheon"])
def test_seven_controls_reachable_at_every_level(edition):
    order = ["simple", "guided", "advanced"]
    for lvl in order[: order.index({"edition.butler": "simple", "edition.genie": "guided", "edition.pantheon": "advanced"}[edition]) + 1]:
        out = sr.project_interface(edition, lvl, "starship")
        assert [c["id"] for c in out["controls"]] == list(sr.CONTROL_IDS) and len(out["controls"]) == 7
        assert all(c["reach"] == "direct" or c["reach"].startswith("tab:") for c in out["controls"])
    lim = [c for c in sr.project_interface("edition.butler")["controls"] if c["id"] == "limits"][0]
    assert lim["reach"] == "tab:P01"  # Limits is a tab in Home at Simple


def test_every_place_reachable_at_every_level():
    for lvl in ("simple", "guided", "advanced"):
        out = sr.project_interface("edition.pantheon", lvl)
        assert all(p["reach"] for p in out["places"])


def test_edition_parity_same_level_same_projection_and_same_admission(reg):
    projections = []
    for ed in ("edition.butler", "edition.genie", "edition.pantheon"):
        o = sr.project_interface(ed, "simple", "greek")
        projections.append({k: v for k, v in o.items() if k not in ("edition", "ceiling")})
    assert projections[0] == projections[1] == projections[2]
    recipe = {"topology_class": "SOLO", "nodes": [{"id": "m1", "operator": "x@1", "operator_kind": "generative_model", "model_ref": "a"}]}
    results = {copy.deepcopy(sr.admit_recipe("slot:position:S10", recipe)).__repr__() for _ in ("edition.butler", "edition.genie", "edition.pantheon")}
    assert len(results) == 1
    before = (reg.slots, reg.controls)
    sr.project_interface("edition.butler")
    sr.project_interface("edition.pantheon")
    sr.project_interface("edition.butler")  # switching edition back and forth changes nothing
    assert (reg.slots, reg.controls) == before and len(reg.slots) == 44


# ---------------------------------------------------------------- T52 admission
RULES = {"topology_class": "RULES", "nodes": [{"id": "d", "operator": "ex@1", "operator_kind": "rules", "model_ref": None}]}
SOLO = {"topology_class": "SOLO", "nodes": [{"id": "m", "operator": "m@1", "operator_kind": "generative_model", "model_ref": "art-1"}]}


def test_locked_positions_admit_rules_only(reg):
    locked = [s.canonical for s in reg.of_kind("position") if s.lock == "locked"]
    assert len(locked) == 11
    for slot in locked:
        assert sr.admit_recipe(slot, RULES)["topology_class"] == "RULES"
        assert sr.admit_recipe(slot, {"nodes": []})["topology_class"] == "RULES"  # derived
        for bad in (SOLO, {**SOLO, "topology_class": "CHORUS"}, {"topology_class": "RELAY", "nodes": []}):
            with pytest.raises(ValueError, match="locked"):
                sr.admit_recipe(slot, bad)
        with pytest.raises(ValueError, match="locked"):
            sr.admit_recipe(slot, SOLO, authority_part=False)


def test_recipes_cannot_lie_about_their_topology():
    with pytest.raises(ValueError, match="RULES but a node"):
        sr.admit_recipe("slot:position:S02", {"topology_class": "RULES", "nodes": SOLO["nodes"]})
    with pytest.raises(ValueError, match="required"):
        sr.admit_recipe("slot:position:S10", {"nodes": SOLO["nodes"]})
    with pytest.raises(ValueError):
        sr.admit_recipe("slot:position:S10", {"topology_class": "SWARM", "nodes": []})
    hidden = {"topology_class": "RULES", "nodes": [{"id": "d", "operator_kind": "rules", "member_config": {"base": "art-9"}}]}
    with pytest.raises(ValueError):
        sr.admit_recipe("slot:position:S02", hidden)


def test_split_authority_part_is_rules_and_model_part_cannot_emit_authority():
    for slot in ("slot:position:S05", "slot:position:S13", "slot:position:S04"):
        assert sr.admit_recipe(slot, RULES)["topology_class"] == "RULES"
        with pytest.raises(ValueError, match="split"):
            sr.admit_recipe(slot, SOLO)
        ok = sr.admit_recipe(slot, SOLO, authority_part=False)
        assert ok["topology_class"] == "SOLO"
        for forbidden in ("verdict", "Grant", "state-change", "state change", "VER", "hive:marker:VER"):
            bad = copy.deepcopy(SOLO)
            bad["emits"] = ["suggestion", forbidden]
            with pytest.raises(ValueError, match="may not emit"):
                sr.admit_recipe(slot, bad, authority_part=False)
            bad = copy.deepcopy(SOLO)
            bad["nodes"][0]["emits"] = [forbidden]
            with pytest.raises(ValueError, match="may not emit"):
                sr.admit_recipe(slot, bad, authority_part=False)
        for key in ("verdict", "grant", "state_change"):
            bad = copy.deepcopy(SOLO)
            bad["nodes"][0][key] = True
            with pytest.raises(ValueError, match="may not emit"):
                sr.admit_recipe(slot, bad, authority_part=False)
        assert sr.admit_recipe(slot, {**SOLO, "emits": ["suggestion", "ranked_candidates"]}, authority_part=False)


def test_open_positions_and_domains_admit_any_topology_and_places_none(reg):
    for slot in [s.canonical for s in reg.of_kind("position") if s.lock == "open"] + [s.canonical for s in reg.of_kind("domain")]:
        for topo in ("SOLO", "PANEL", "CHORUS", "RELAY", "NESTED"):
            assert sr.admit_recipe(slot, {**SOLO, "topology_class": topo})["topology_class"] == topo
        assert sr.admit_recipe(slot, RULES)
    with pytest.raises(ValueError, match="places"):
        sr.admit_recipe("slot:place:P01", RULES)


def test_admission_inputs_are_validated_and_not_mutated():
    for slot in ("S01", "slot:position:S99", "hive:cap:C01", None):
        with pytest.raises(ValueError):
            sr.admit_recipe(slot, RULES)
    for bad in (None, [], "x", {"nodes": "a"}, {"nodes": ["a"]}, {"nodes": [], "emits": "verdict"}):
        with pytest.raises(ValueError):
            sr.admit_recipe("slot:position:S05", bad, authority_part=False)
    r = copy.deepcopy(SOLO)
    out = sr.admit_recipe("slot:position:S10", r)
    out["nodes"][0]["model_ref"] = "changed"
    assert r == SOLO


@pytest.mark.parametrize("kind", ["parser", "calculator", "symbolic_solver", "classical_search", "vector_index", "controller", "external_tool", "verifier", "aggregator"])
def test_deterministic_operators_remain_rules_in_locked_slots(kind):
    recipe = {"nodes": [{"operator_kind": kind, "model_ref": None}]}
    assert sr.admit_recipe("slot:position:S02", recipe)["topology_class"] == "RULES"
    with pytest.raises(ValueError):
        sr.admit_recipe("slot:position:S02", {"nodes": [{"operator_kind": kind, "model_ref": "model:unadmitted"}]})


def test_unknown_operator_and_evidence_marker_are_rejected():
    with pytest.raises(ValueError):
        sr.admit_recipe("slot:position:S02", {"nodes": [{"operator_kind": "unregistered"}]})
    with pytest.raises(ValueError):
        sr.validate_reference("hive:marker:XYZ")
