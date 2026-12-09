import copy
import json
import sys

import pytest

from hive import tool_descriptors as T
from hive import work_orders as W
from hive.site_tools import CAPABILITIES

BUILTINS = {**CAPABILITIES, **W.BUILTINS}
REG = {"capabilities": {"x.make": {"file": "o.txt", "expect": "make", "actions": {"a": ["/bin/py", "/s/make.py"], "b": ["/bin/py", "/s/make2.py"]},
                                   "verify": ["/bin/py", "/s/check.py"], "timeout_s": 30, "repeat_safe": True},
                         "x.other": {"file": "p.txt", "expect": "other", "actions": {"run": ["/bin/py", "/s/other.py"]}, "verify": ["/bin/py", "/s/check.py"]}},
       "pins": {"/bin/py": "p" * 64, "/s/make.py": "m" * 64, "/s/make2.py": "n" * 64, "/s/check.py": "c" * 64, "/s/other.py": "o" * 64, "/r/registry.json": "r" * 64},
       "cwd": "/s"}
AUTH = set(BUILTINS) | set(REG["capabilities"])


def snap(reg=REG):
    return T.snapshot(reg, BUILTINS)


def test_snapshot_schema_deterministic_unmutated():
    reg, b = copy.deepcopy(REG), copy.deepcopy(BUILTINS)
    s = T.snapshot(reg, b)
    assert reg == REG and b == BUILTINS
    assert s["schema"] == "hive-tool-descriptors-v1" and set(s["tools"]) == AUTH
    assert T.canonical(s) == T.canonical(T.snapshot(copy.deepcopy(REG), copy.deepcopy(BUILTINS)))
    assert T.snapshot(None, BUILTINS)["revision"] != s["revision"]
    s["tools"]["x.make"]["spec"]["actions"]["a"].append("mutated")   # output is an independent copy
    assert REG["capabilities"]["x.make"]["actions"]["a"] == ["/bin/py", "/s/make.py"]


def test_descriptor_preserves_spec_argv_verify_pins_semantics():
    d = snap()["tools"]["x.make"]
    spec = REG["capabilities"]["x.make"]
    assert d["spec"] == spec and d["actions"] == spec["actions"] and d["verify"] == spec["verify"]
    assert d["file"] == "o.txt" and d["expectations"] == "make" and d["timeout_s"] == 30 and d["repeat_safe"] is True
    assert d["persistent_body"] is False and d["source"] == "registry"
    # own argv pins plus the unclaimed registry-file pin; not other tools' scripts
    assert set(d["source_pins"]) == {"/bin/py", "/s/make.py", "/s/make2.py", "/s/check.py", "/r/registry.json"}
    other = snap()["tools"]["x.other"]
    assert other["timeout_s"] == 60 and other["persistent_body"] is True and "/s/make.py" not in other["source_pins"]
    assert d["descriptor_sha256"] == T._self_hash(d)
    assert snap()["tools"]["hive.goal"]["source_pins"] == {} and snap()["tools"]["hive.goal"]["persistent_body"] is False


def test_legacy_parameter_schema_explicitly_unavailable():
    p = snap()["tools"]["x.make"]["parameters"]
    assert p["status"] == "unavailable" and p["schema"] is None and p["contract"] == "legacy-packet-v1"


def test_registry_cannot_shadow_builtin_and_bad_inputs_refuse():
    bad = copy.deepcopy(REG)
    bad["capabilities"]["hive.goal"] = bad["capabilities"]["x.make"]
    with pytest.raises(ValueError):
        T.snapshot(bad, BUILTINS)
    with pytest.raises(ValueError):
        T.snapshot({"capabilities": {"x": {"actions": {"a": [float("nan")]}}}}, BUILTINS)
    with pytest.raises(ValueError):
        T.snapshot({"capabilities": {"x": {"file": "f"}}}, BUILTINS)


def test_real_work_order_registry_shapes(tmp_path):
    tool = tmp_path / "t.py"
    tool.write_text("print(1)", encoding="utf-8")
    path = tmp_path / "reg.json"
    path.write_text(json.dumps({"capabilities": {"demo.t": {"file": "o.txt", "expect": "x", "actions": {"go": ["{python}", "t.py"]}, "verify": ["{python}", "t.py"]}}}), encoding="utf-8")
    reg = W._registry(path)
    s = T.snapshot(reg, BUILTINS)
    d = s["tools"]["demo.t"]
    assert d["actions"]["go"][0] == sys.executable and str(tool.resolve()) in d["source_pins"] and str(path.resolve()) in d["source_pins"]
    assert T.snapshot(reg, BUILTINS) == s


def test_project_selects_authorized_and_lists_expandable():
    s = snap()
    p = T.project(s, AUTH, {"x.make", "hive.goal"})
    assert p["snapshot_revision"] == s["revision"] and p["tool_ids"] == ["hive.goal", "x.make"]
    assert set(p["descriptors"]) == {"hive.goal", "x.make"} and p["descriptors"]["x.make"] == s["tools"]["x.make"]
    assert p["expandable_ids"] == sorted(AUTH - {"hive.goal", "x.make"})
    assert T.canonical(p) == T.canonical(T.project(copy.deepcopy(s), set(AUTH), ["hive.goal", "x.make", "x.make"]))
    # authorized-but-absent ids are not expandable
    assert "ghost" not in T.project(s, AUTH | {"ghost"}, {"x.make"})["expandable_ids"]


def test_project_refuses_unauthorized_removed_and_tampered():
    s = snap()
    with pytest.raises(ValueError, match="unauthorized"):
        T.project(s, {"x.make"}, {"x.make", "x.other"})
    with pytest.raises(T.DescriptorStale):
        T.project(s, AUTH | {"ghost"}, {"ghost"})
    bad = copy.deepcopy(s)
    bad["tools"]["x.make"]["timeout_s"] = 1
    with pytest.raises(ValueError, match="hash"):
        T.project(bad, AUTH, {"x.make"})
    with pytest.raises(ValueError):
        T.project(s, "x.make", {"x.make"})


def test_expand_keeps_prior_and_adds_requested():
    s = snap()
    p = T.project(s, AUTH, {"x.make"})
    before = copy.deepcopy(p)
    e = T.expand(s, p, {"x.other"}, AUTH)
    assert p == before and e["tool_ids"] == ["x.make", "x.other"] and e["snapshot_revision"] == s["revision"]
    assert "x.other" not in e["expandable_ids"]
    assert T.expand(s, e, set(), AUTH) == e                      # idempotent; nothing requested
    assert T.expand(s, p, {"x.make"}, AUTH) == p                 # re-requesting a selected tool is harmless


def test_expand_refuses_unauthorized_unexpandable_and_lost_authorization():
    s = snap()
    p = T.project(s, AUTH, {"x.make"})
    with pytest.raises(ValueError, match="unauthorized"):
        T.expand(s, p, {"x.other"}, AUTH - {"x.other"})
    with pytest.raises(ValueError, match="no longer authorized"):
        T.expand(s, p, set(), AUTH - {"x.make"})
    narrow = T.project(s, {"x.make", "hive.goal"}, {"x.make"})
    with pytest.raises(ValueError, match="not expandable"):
        T.expand(s, narrow, {"x.other"}, AUTH)
    with pytest.raises(ValueError, match="not expandable"):
        T.expand(s, p, {"ghost"}, AUTH | {"ghost"})
    forged = copy.deepcopy(p)
    forged["tool_ids"].append("x.other")
    with pytest.raises(ValueError):
        T.expand(s, forged, set(), AUTH)


def test_changed_and_removed_tool_makes_projection_stale():
    s = snap()
    p = T.project(s, AUTH, {"x.make"})
    changed = copy.deepcopy(REG)
    changed["capabilities"]["x.make"]["actions"]["a"][1] = "/s/evil.py"
    s2 = snap(changed)
    with pytest.raises(T.DescriptorStale):
        T.expand(s2, p, {"x.other"}, AUTH)
    removed = copy.deepcopy(REG)
    del removed["capabilities"]["x.make"]
    with pytest.raises(T.DescriptorStale):
        T.expand(snap(removed), p, set(), AUTH)
    # an unrelated registry change still moves the revision, so old projections are stale; re-project is the way forward
    unrelated = copy.deepcopy(REG)
    unrelated["capabilities"]["x.other"]["expect"] = "different"
    with pytest.raises(T.DescriptorStale):
        T.expand(snap(unrelated), p, set(), AUTH)
    assert T.project(snap(unrelated), AUTH, {"x.make"})["descriptors"]["x.make"] == p["descriptors"]["x.make"]


def test_assert_current_accepts_same_refuses_changed_missing_forged():
    s = snap()
    d = s["tools"]["x.make"]
    assert T.assert_current(copy.deepcopy(d), snap(copy.deepcopy(REG))) is None
    pin_changed = copy.deepcopy(REG)
    pin_changed["pins"]["/s/make.py"] = "z" * 64
    with pytest.raises(T.DescriptorStale):
        T.assert_current(d, snap(pin_changed))
    gone = copy.deepcopy(REG)
    del gone["capabilities"]["x.make"]
    with pytest.raises(T.DescriptorStale):
        T.assert_current(d, snap(gone))
    forged = copy.deepcopy(d)
    forged["timeout_s"] = 999
    with pytest.raises(ValueError, match="hash"):
        T.assert_current(forged, s)
    assert issubclass(T.DescriptorStale, ValueError)


def test_pure_no_side_effects():
    import inspect
    src = inspect.getsource(T)
    for word in ("open(", "Store", "subprocess", "socket", "urllib", "requests", "pathlib"):
        assert word not in src.split('"""', 2)[2], word
