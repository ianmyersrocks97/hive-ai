"""project_circuit: fake candidates and routes, no models, tmp dirs only."""
import json

import pytest

from hive import capability_registry as CR
from hive import project_circuit as PC
from hive import run_record as RR
from hive.storage import Store

MANIFEST = {"t01_load.py": "x", "t02_tap_start.py": "x", "t03_score_stage.py": "x", "t04_pause.py": "x", "tests/common.py": "x"}
FORBIDDEN = {"B": ["reference/"]}
OK = lambda r: (True, None)


def cand(rid, kind="model", **kw):
    return dict({"route_id": rid, "kind": kind, "arms_allowed": ["A", "B", "C"], "interface": ["input", "scoring"], "reads": [], "resources": {}}, **kw)


def ctx(**kw):
    return dict({"subtask_type": "input", "forbidden_by_arm": FORBIDDEN, "resource_check": OK, "store": None}, **kw)


def test_decomposition_graph_validates(tmp_path):
    d = PC.decompose(tmp_path, MANIFEST)
    ids = [s["id"] for s in d["subtasks"]]
    assert ids == ["t01_load", "t02_tap_start", "t03_score_stage", "t04_pause"]  # only frozen tN_ tests, no helper files
    assert d["subtasks"][0]["depends_on"] == [] and d["subtasks"][2]["depends_on"] == ["t01_load"]
    assert {s["type"] for s in d["subtasks"]} >= {"input", "scoring", "pause"}
    assert d["graph"]["schema"] == "hive-workflow-graph-v1" and d["graph"]["combine"] == "accept"
    assert d["graph"]["nodes"][-1]["id"] == "accept"  # topological order: the sink combine node is last
    with pytest.raises(ValueError):
        PC.decompose(tmp_path, {})  # nothing frozen: not a valid graph


def test_invalid_candidates_rejected_with_reason(monkeypatch):
    monkeypatch.setattr(CR, "revoked_impls", lambda cap_id=None, store=None: {"deadbeef" * 8} if cap_id == "cap.bad" else set())
    cands = [cand("good"), cand("peeker", reads=["reference/run/game.mjs"]), cand("armed", arms_allowed=["A"]),
             cand("wrongtype", interface=["audio"]), cand("revoked", kind="recipe", cap_id="cap.bad", impl_sha256="deadbeef" * 8),
             cand("busy", resources={"in": 1})]
    ok, rej = PC.eligible(cands, "B", ctx(resource_check=lambda r: (False, "slot occupied") if r else (True, None)))
    assert [c["route_id"] for c in ok] == ["good"]
    why = {r["route_id"]: (r["filter"], r["reason"]) for r in rej}
    assert why["peeker"][0] == "arm" and "reference/" in why["peeker"][1] and why["armed"][0] == "arm"
    assert why["wrongtype"][0] == "interface" and why["busy"] == ("resources", "slot occupied")
    assert why["revoked"][0] == "revoked" and "revoked" in why["revoked"][1]
    # the same peeker is fine for arm A: the filter is arm-specific, and a high score would never lift it for B
    assert [c["route_id"] for c in PC.eligible([cand("peeker", reads=["reference/x"])], "A", ctx())[0]] == ["peeker"]


def test_uncalibrated_flagged_and_dream_queued():
    routes = [cand("seen", "model"), cand("fresh", "tool"), cand("weak", "recipe")]
    hist = [{"route_id": "seen", "result": "PASSED"}] * 4 + [{"route_id": "weak", "result": "PASSED"}, {"route_id": "weak", "result": "FAILED"},
                                                              {"route_id": "weak", "result": "ABSTAINED"}]
    r = PC.rank(routes, hist, 0.70)
    assert [x["route_id"] for x in r["ranked"]] == ["seen"] and r["ranked"][0]["p"] == pytest.approx(5 / 6)
    dq = {x["route_id"]: x for x in r["dream_queue"]}
    assert dq["fresh"]["uncalibrated"] and dq["fresh"]["n"] == 0 and dq["weak"]["p"] == pytest.approx(2 / 5) and not dq["weak"]["uncalibrated"]
    assert not r["uncertain"]
    # nothing qualifies: best-known baseline, marked uncertain; an uncalibrated route is never presented as a qualified one
    r = PC.rank(routes[1:], [], 0.70)
    assert r["uncertain"] and len(r["ranked"]) == 1 and r["ranked"][0]["uncalibrated"] and len(r["dream_queue"]) == 1
    assert PC.threshold() == 0.70 and PC.threshold("missing.json") == 0.70


def test_injected_failure_reroutes_to_different_route_that_passes():
    calls = []
    fail = {"passed": ["t01_load"], "failed": ["t02_tap_start"], "tail": "FAIL t02_tap_start: timeout 30s"}
    routes = {"model-a": lambda: (_ for _ in ()).throw(RuntimeError("tool crashed")), "model-b": lambda: fail,
              "tool-c": lambda: {"passed": ["t01_load", "t02_tap_start"], "failed": [], "tail": ""}}
    kinds = {"model-a": "model", "model-b": "model", "tool-c": "tool"}
    ranked = PC.rank([cand(r, kinds[r]) for r in routes], [{"route_id": r, "result": "PASSED"} for r in ("model-a", "model-a", "model-b")], 0.5)
    hist, cur = [], PC.next_route([], ranked)
    for _ in range(6):
        calls.append(cur["route_id"])
        try:
            v = routes[cur["route_id"]]()
        except RuntimeError as e:
            v = {"passed": [], "failed": ["tool"], "tail": f"FAIL {type(e).__name__}"}
        if not v["failed"]:
            break
        hist.append({"route_id": cur["route_id"], "kind": cur["kind"], "fingerprint": RR.failure_fingerprint(v)})
        cur = PC.next_route(hist, ranked)
        assert cur is not None
    assert calls == ["model-a", "model-a", "tool-c"]  # two identical fingerprints, then a different id AND kind; model-b (same kind) skipped
    assert not v["failed"]
    # no materially different route left: park
    assert PC.next_route(hist, {"ranked": [cand("model-a", "model")], "dream_queue": [cand("model-b", "model")]}) is None
    # different fingerprints are new evidence: stay on the route
    h2 = [dict(hist[0], fingerprint="x"), dict(hist[0], fingerprint="y")]
    assert PC.next_route(h2, ranked)["route_id"] == "model-a"


def test_retained_recipe_reused_on_held_out_task(tmp_path):
    s = Store(tmp_path / "store")
    recipe = {"family": "project.build", "subtask_types": ["input", "pause"], "routes_used": ["route-a", "tool-c"], "components": ["shell", "input-scaffold"],
              "actions": ["write shell", "wire input", "run checks"]}
    head = PC.retain(s, recipe, {"job_id": "task-one", "check_refs": ["ref1"], "regime": "r1"})
    assert head["version"] == 1 and head["status"] == "checked"
    # held-out request: different task id and different types, overlapping on one
    found = PC.recipes_for(s, ["input", "physics"])
    assert [f["procedure_id"] for f in found] == [head["procedure_id"]] and found[0]["overlap"] == ["input"]
    assert PC.recipes_for(s, ["audio"]) == []
    again = PC.retain(s, recipe, {"job_id": "task-two-heldout", "check_refs": ["ref2"], "regime": "r1"})
    assert again["version"] == 1 and [a["job_id"] for a in again["applications"]] == ["task-one", "task-two-heldout"]  # same recipe reused, not duplicated
    s2 = Store(tmp_path / "store")  # survives restart
    assert PC.recipes_for(s2, ["pause"])[0]["procedure_id"] == head["procedure_id"]


def test_no_task_specific_names():
    src = (PC.CONFIG.parent.parent / "src" / "hive" / "project_circuit.py").read_text(encoding="utf-8").lower() + PC.CONFIG.read_text().lower()
    assert not any(w in src for w in ("tub", "flight", "pipe", "nitro"))
