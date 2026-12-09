"""P09 gated fixture wrapper (cohesive/p09-adapter-gated-run.py): workflow ordering, refusals, pins, proposal. Fake native engine only: the real P08 store/pipeline, the real
m2_model body resolution (stub transport) and real model_registry records run on tiny fixture bytes. Nothing here touches the canonical store, torch or a model."""
import copy
import importlib.util
import json
import shutil
import sys
from pathlib import Path

import pytest

from hive import adapter_runtime as AR, m2_model as M, model_registry as MR, selection_pipeline as SP
from hive.checkpoint_manager import Checkpoints
from hive.storage import Store

WRAPPER = Path(__file__).resolve().parents[1] / "build" / "engine-20261204" / "cohesive" / "p09-adapter-gated-run.py"
RUNTIME = "a" * 64
BASE_MARKER_TEXT, BASE_RETENTION_TEXT = "Marker: P09 Plumbing Fixture.", "2"
TARGET = AR.FIXTURE["target"]


@pytest.fixture(scope="module")
def W():
    spec = importlib.util.spec_from_file_location("p09_gated_wrapper", WRAPPER)
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def world(tmp_path, W):
    snap = tmp_path / "base"; snap.mkdir()
    for name, value in {"model.safetensors": "weights", "tokenizer.json": "{}", "tokenizer_config.json": '{"chat_template":"{{ messages }}"}',
                        "generation_config.json": '{"eos_token_id":1}', "config.json": "{}"}.items(): (snap / name).write_text(value)
    base = MR.base_identity(snap, "fixture-base")
    ad_dir = tmp_path / "adapter"; ad_dir.mkdir()
    (ad_dir / "adapter_model.safetensors").write_text("lora"); (ad_dir / "adapter_config.json").write_text("{}")
    adapter = MR.adapter_record(base, MR.file_entries(ad_dir, [p.name for p in ad_dir.iterdir()]), ["q_proj"], 8, 16, {}, {}, "plumbing_fixture", RUNTIME)
    root = tmp_path / "run"; (root / "out").mkdir(parents=True)
    slot = W.expected_slot(base, RUNTIME, root)
    return {"snap": snap, "base": base, "adapter": adapter, "ad_dir": ad_dir, "root": root, "slot": slot}


class FakeOp:
    lease = {"rid": "rf-parent"}
    t0, timeout_s = 0.0, 1700

    class job:
        @staticmethod
        def records(): return [{"role": "serve", "pid": 1, "start_token": "1"}]


class Rig:
    """Collaborators with an event spy, a scripted fake engine and knobs for the failure scenarios."""
    def __init__(self, W, world, manifest, **knobs):
        self.W, self.w, self.k, self.events, self.n = W, world, knobs, [], 0
        self.last_was_adapter = False
        self.ctx = {"evaluator_identity": knobs.get("evaluator", "indep-eval"), "manifest": manifest, "manifest_now": lambda: manifest, "slot": world["slot"],
                    "canonical_checkpoint": lambda: {"current": None, "previous": None}, "factory": self.factory, "precheck": self.precheck, "listener": self.listener}
        self.report = {"paths": {"snapshot": str(world["snap"]), "adapter_dir": str(world["ad_dir"])}}
        self.ready = {"identity": {"runtime_sha256": RUNTIME}, "port": 27120, "pid": 1}

    def factory(self, out, evaluation):
        self.events.append(("model", out.name, (self.w["root"] / "out" / "gated-frozen.json").exists()))
        pol = M.W.load_policy()
        pol["sampling"] = dict(pol["sampling"], max_tokens=24); pol.update(transport_retries=0, call_timeout_s=60)
        pol["model"] = {"id": "fixture-base", "endpoint": "http://127.0.0.1:1/v1", "context": 4096, "sha256": self.w["base"]["base_sha256"], "adapter_slot": self.w["slot"], "adapter_scope": "plumbing_fixture"}
        rig = self

        class Fake(M.Model):
            def call(self, kind, messages, seed, campaign=None, rnd=None):
                rig.events.append(("call", out.name)); rig.n += 1
                b = self.body(messages, seed); adapter_id = b["hive_binding"]["adapter_id"]
                marker = messages == AR.FIXTURE["messages"]
                if adapter_id: text = rig.k.get("adapter_marker", TARGET) if marker else "2+2=4"
                else: text = BASE_MARKER_TEXT if marker else (rig.k.get("restoration", BASE_RETENTION_TEXT) if rig.last_was_adapter else BASE_RETENTION_TEXT)
                rig.last_was_adapter = bool(adapter_id)
                echo = dict(b["hive_binding"], adapter_id=None, adapter_sha256=None) if rig.k.get("echo") == "wrong" and adapter_id else b["hive_binding"]
                state_after = rig.k.get("after", "base")
                resp = {"id": "x", "model": self.pol["model"]["id"], "hive_binding": echo, "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
                        "usage": {"prompt_tokens": 20, "completion_tokens": 8, "total_tokens": 28}, "hive_cache": rig.k.get("cache", {"reuse": False, "prefill": "fresh", "cached_tokens": None}),
                        "hive_engine": {"adapter_state_before": "base", "adapter_state_during": adapter_id or "base", "adapter_state_after": state_after}}
                raw = json.dumps(resp, sort_keys=True)
                ev = b.get("hive_evaluation")
                row = {"kind": kind, "status": "ok", "request_sha256": MR.digest(b), "response_sha256": MR.digest(resp), "response_text": raw, "usage": resp["usage"],
                       "hive_evaluation": None if rig.k.get("ledger_eval") == "missing" else ev}
                self.out.mkdir(parents=True, exist_ok=True)
                with open(self.out / "model_calls.jsonl", "a", encoding="utf-8") as f: f.write(json.dumps(row) + "\n")
                extra = {"hive_evaluation": ev} if ev is not None and rig.k.get("result_eval") != "missing" else {}
                return {**extra, "adapter_binding_verified": True, "hive_cache": resp["hive_cache"], "hive_engine": resp["hive_engine"], "content": text, "usage": resp["usage"], "status": "ok",
                        "cache_count_available": False, "provider_request_id": "x", "response_model": resp["model"]}
        return Fake(out, stub=True, pol=pol, evaluation_candidate=evaluation)

    def precheck(self, model, messages, op, base):
        self.events.append(("precheck",))
        if self.k.get("precheck_fails"): raise self.W.GatedFailure("gate is not active")
        return model.body(messages, 1)

    def listener(self, label):
        self.events.append(("listener", label))
        return {"ok": not self.k.get("listener_bad"), "reason": "impostor", "listeners": []}

    def run(self):
        return self.W.Gated(self.ctx, FakeOp, self.w["base"], self.w["adapter"], self.ready, self.w["root"], self.report).run()


@pytest.fixture(scope="module")
def manifest(W): return W.capture_manifest()


def pre_apply_config(W):
    """The dispatch config as it was before the PEFT backend was applied (the same bytes whether or not the root has applied it yet)."""
    text = W.CFG_PATH.read_bytes().decode("utf-8")
    if AR.DISPATCH_LABEL not in text: return text
    obj = json.loads(text)
    obj["backends"]["list"] = [e for e in obj["backends"]["list"] if e["id"] != AR.DISPATCH_LABEL]; obj["pricing"].pop(AR.DISPATCH_LABEL)
    return W._dump(obj)


# ---------------------------------------------------------------------------------------------------------------------- requirements / wrapper identity
def test_requirements_are_frozen_declarations_and_pin_the_four_frozen_sources(W):
    r = W.R
    assert r["declared_before_any_gated_outcome"] is True and r["gated_request_policy"]["transport_retries"] == 0 and r["gated_request_policy"]["per_call_timeout_s"] == 60
    assert set(r["frozen_pins"]) == {f"src/hive/{n}.py" for n in ("adapter_runtime", "adapter_learning", "m2_model", "source_workflow")}
    assert r["run"]["port"] == 27120 and [s["step"] for s in r["gated_sequence"]] == list(range(7))
    assert W.R_SHA == W._fsha(W.REQ_PATH) and r["comparison"]["retention_mode"] == "same_source_mechanism" and r["comparison"]["independent_dataset_holdout"] is False
    for rel, want in r["frozen_pins"].items(): assert W._fsha(W.CMP / rel) == want, rel


def test_manifest_pins_requirements_and_every_loaded_hive_module(W, manifest):
    paths = {d["path"]: d["role"] for d in manifest["dependencies"]}
    assert paths[str(W.REQ_PATH)] == "config" and any(p.endswith("source_workflow.py") for p in paths) and any(p.endswith("adapter_runtime.py") for p in paths)
    assert str(W.HERE) not in paths and manifest["manifest_sha256"] == W.capture_manifest()["manifest_sha256"]


def test_evaluator_identity_must_be_root_assigned_and_independent(W):
    assert W.identity_problems(None) and W.identity_problems("  ") and W.identity_problems("P09-Base-Incumbent") and W.identity_problems(W.COMPARISON_AUTHOR)
    assert W.identity_problems("p09-root-assigned-evaluator") == []


# ---------------------------------------------------------------------------------------------------------------------- the gated stage
def test_selected_path_freezes_first_then_sequential_fresh_prechecked_requests_then_fixture_lifecycle(W, world, manifest):
    rig = Rig(W, world, manifest)
    out = rig.run()
    assert out["decision"] == "SELECTED" and out["overall"] == "SELECTED_ACTIVATED_REVERTED" and out["winner"] == out["candidates"]["adapter"]
    assert out["case_verdicts"] == {"base/marker": "FAIL", "base/retention": "PASS", "adapter/marker": "PASS", "adapter/retention": "PASS"}  # incumbent marker FAIL is an outcome, not an error
    assert out["requests"] == 7 and [s["name"] for s in out["steps"]] == ["initial-base", "base-marker", "base-retention", "adapter-marker", "adapter-retention", "after-activation-ordinary", "after-revert-ordinary"]
    kinds = [e[0] for e in rig.events]
    assert kinds == ["model", "precheck", "listener", "call"] * 7  # a fresh Model, then precheck, then the listener proof, then exactly one call, strictly sequential
    assert all(e[2] for e in rig.events if e[0] == "model")  # the frozen file existed before every Model was even built
    frozen = json.loads((world["root"] / "out" / "gated-frozen.json").read_text(encoding="utf-8"))
    assert frozen["comparison"] == out["comparison"] and all(s["started_at"] >= frozen["frozen_at"] for s in out["steps"])
    assert out["steps"][1]["hive_evaluation"]["candidate"] == out["candidates"]["base"] and out["steps"][3]["hive_evaluation"]["candidate"] == out["candidates"]["adapter"]
    assert out["steps"][0]["hive_evaluation"] is None and out["steps"][2]["hive_evaluation"] is None and out["steps"][5]["hive_evaluation"] is None  # ordinary requests carry no identity
    assert all(s["hive_cache"]["reuse"] is False and s["hive_cache"]["prefill"] == "fresh" and s["usage_known"] for s in out["steps"])
    life = out["lifecycle"]
    assert life["after_activation_content"] == TARGET and life["after_revert_content"] == BASE_RETENTION_TEXT
    assert "stale revert" in life["stale_revert_refused"] and "incompatible revert" in life["incompatible_revert_refused"]
    s = Store(world["root"] / "out" / "selection-store")
    try:
        assert Checkpoints(s).is_fixture() and s.get("current_checkpoint") == life["activation"]["incumbent_checkpoint"]
        assert SP.active(s)["active"] == out["candidates"]["base"] and s.get("previous_checkpoint") == life["activation"]["checkpoint"]
        assert len(s.get("selection/outcomes/" + out["comparison"])) == 4
    finally: s.close()


def test_incumbent_marker_fail_and_adapter_marker_fail_is_inconclusive_and_stays_inactive(W, world, manifest):
    rig = Rig(W, world, manifest, adapter_marker=BASE_MARKER_TEXT)
    out = rig.run()
    assert out["decision"] == "INCONCLUSIVE" and out["overall"] == "COMPARISON_NOT_SELECTED" and out["lifecycle"] is None and out["requests"] == 5
    assert out["case_verdicts"]["adapter/marker"] == "FAIL" and out["checkpoint_in_selection_store"] is None


def test_base_not_restored_after_the_adapter_request_blocks_selection(W, world, manifest):
    rig = Rig(W, world, manifest, restoration="2+2=4")
    out = rig.run()
    assert out["case_verdicts"]["adapter/retention"] == "FAIL" and out["decision"] != "SELECTED" and out["overall"] == "COMPARISON_NOT_SELECTED" and out["checkpoint_in_selection_store"] is None


@pytest.mark.parametrize("knob,needle", [({"result_eval": "missing"}, "hive_evaluation"), ({"ledger_eval": "missing"}, "hive_evaluation"), ({"echo": "wrong"}, "binding"),
                                         ({"after": "UNKNOWN"}, "engine states"), ({"cache": {"reuse": True, "prefill": "cached", "cached_tokens": 5}}, "cache claim")])
def test_mechanical_failures_raise_and_never_become_a_grade(W, world, manifest, knob, needle):
    with pytest.raises(W.GatedFailure, match=needle): Rig(W, world, manifest, **knob).run()


def test_precheck_or_listener_failure_means_no_request_is_sent(W, world, manifest):
    for knob in ({"precheck_fails": True}, {"listener_bad": True}):
        for p in (world["root"] / "out").glob("*"):
            shutil.rmtree(p) if p.is_dir() else p.unlink()
        rig = Rig(W, world, manifest, **knob)
        with pytest.raises(W.GatedFailure): rig.run()
        assert not any(e[0] == "call" for e in rig.events)


def test_evaluator_identity_equal_to_a_candidate_author_is_refused_by_the_freeze(W, world, manifest):
    with pytest.raises(SP.SelectionError, match="independent"): Rig(W, world, manifest, evaluator=W.CAND_AUTHOR["adapter"]).run()


def test_a_preflight_pinned_dependency_changing_before_the_freeze_is_refused_but_extra_lazy_modules_are_pinned(W, world, manifest):
    changed = dict(manifest, dependencies=[dict(manifest["dependencies"][0], sha256="0" * 64)] + manifest["dependencies"][1:])
    rig = Rig(W, world, manifest); rig.ctx["manifest_now"] = lambda: changed
    with pytest.raises(W.GatedFailure, match="changed or disappeared"): rig.run()
    assert not any(e[0] == "model" for e in rig.events)
    extra = {"path": str(W.CMP / "src" / "hive" / "lineage.py"), "role": "code", "sha256": W._fsha(W.CMP / "src" / "hive" / "lineage.py")}
    small = dict(manifest, dependencies=[d for d in manifest["dependencies"] if not d["path"].endswith("lineage.py")][:6])  # preflight saw fewer modules than the freeze loads
    for p in (world["root"] / "out").glob("*"): shutil.rmtree(p) if p.is_dir() else p.unlink()
    rig = Rig(W, world, small); rig.ctx["manifest_now"] = lambda: dict(small, dependencies=small["dependencies"] + [extra])
    out = rig.run()
    spec = SP.frozen(Store(world["root"] / "out" / "selection-store"), out["comparison"])[0]
    assert extra["path"] in [d["path"] for d in spec["evaluator"]["dependencies"]] and out["decision"] == "SELECTED"


def test_canonical_checkpoint_change_is_detected(W, world, manifest):
    rig = Rig(W, world, manifest); seq = iter([{"current": None, "previous": None}, {"current": "x", "previous": None}])
    rig.ctx["canonical_checkpoint"] = lambda: next(seq)
    with pytest.raises(W.GatedFailure, match="canonical checkpoint changed"): rig.run()


# ---------------------------------------------------------------------------------------------------------------------- proposal / apply
def test_proposal_is_append_only_and_round_trips_the_real_config(W, world):
    old = pre_apply_config(W)
    p = W.build_proposal(old, world["base"], RUNTIME, world["root"], "tester", "2026-12-06T00:00:00+00:00")
    new = json.loads(p["new_config_text"]); oldj = json.loads(old)
    assert W.append_only(oldj, new) == (True, None) and new["backends"]["default"] == oldj["backends"]["default"] and p["default_backend"] == "openai/gpt-oss-20b"
    assert new["backends"]["list"][:-1] == oldj["backends"]["list"] and new["pricing"][AR.DISPATCH_LABEL] == {"fresh_input": 0.0, "cached_read": 0.0, "cache_write": 0.0, "output": 0.0}
    ent = new["backends"]["list"][-1]
    assert ent["adapter_slot"] == p["slot"] and ent["adapter_scope"] == "plumbing_fixture" and "adapter_binding" not in ent and ent["approval_sha256"] == W._sha(p["approval_bytes"])
    assert ent["endpoint"] == "http://127.0.0.1:27120/v1" and ent["sha256"] == world["base"]["base_sha256"]
    bad = copy.deepcopy(new); bad["backends"]["default"] = "x"
    assert W.append_only(oldj, bad)[0] is False


def test_apply_refuses_an_unreviewed_config_and_never_overwrites(W, world, tmp_path, monkeypatch):
    old = pre_apply_config(W)
    cfg = tmp_path / "model_dispatch.json"; cfg.write_bytes(old.encode("utf-8"))
    monkeypatch.setattr(W, "CFG_PATH", cfg); monkeypatch.setattr(W, "CFG_BACKUP", tmp_path / "before.json"); monkeypatch.setattr(W, "CMP", tmp_path)
    monkeypatch.setattr(W, "check_hold", lambda: (True, {}))
    p = W.build_proposal(old, world["base"], RUNTIME, world["root"], "tester", "2026-12-06T00:00:00+00:00")
    with pytest.raises(W.Refused, match="not the reviewed one"): W.apply_proposal(p, "0" * 64)
    assert cfg.read_bytes() == old.encode("utf-8") and not (tmp_path / p["approval_path"]).exists()
    res = W.apply_proposal(p, p["old_config_sha256"])
    assert res["applied"] is True and (tmp_path / "before.json").read_bytes() == old.encode("utf-8") and W._fsha(cfg) == p["new_config_sha256"]
    with pytest.raises(W.Refused): W.apply_proposal(p, W._fsha(cfg))  # the second apply is refused (config moved, backup and approval exist)
    monkeypatch.setattr(W, "check_hold", lambda: (False, {"state": "RELEASED"}))
    with pytest.raises(W.Refused, match="root hold"): W.apply_proposal(p, p["old_config_sha256"])


def test_proposed_approval_satisfies_the_real_approval_gate_except_unrelated_manifest_drift(W, world, tmp_path):
    old = pre_apply_config(W)
    p = W.build_proposal(old, world["base"], RUNTIME, world["root"], "tester", "2026-12-06T00:00:00+00:00")
    cfg = json.loads(p["new_config_text"]); ap = tmp_path / "approval.json"; ap.write_bytes(p["approval_bytes"])
    pol = M.apply_backend(M.W.load_policy(), AR.DISPATCH_LABEL, cfg)
    assert pol["approval_must_be_active"] is True and pol["approval_sha256"] == p["approval_sha256"] and pol["model"]["adapter_slot"] == p["slot"]
    bad = M.approval_problems(ap, pol)
    assert all(b.startswith("manifest") for b in bad), bad  # schema/protocol/model/endpoint/caps/adapter_slot/adapter_scope all hold


# ---------------------------------------------------------------------------------------------------------------------- preflight
@pytest.fixture
def pf_env(W, world, tmp_path, monkeypatch):
    old = pre_apply_config(W)
    ap = tmp_path / "approval.json"
    monkeypatch.setattr(W, "APPROVAL_REL", str(ap)); monkeypatch.setattr(AR, "SOUP_PYTHON", sys.executable)
    p = W.build_proposal(old, world["base"], RUNTIME, tmp_path / "freshroot", "tester", "2026-12-06T00:00:00+00:00")
    ap.write_bytes(p["approval_bytes"]); cfg = tmp_path / "cfg.json"; cfg.write_text(p["new_config_text"], encoding="utf-8")
    monkeypatch.setattr(W, "CFG_PATH", cfg); monkeypatch.delenv("HIVE_RESOURCE_FIXTURE", raising=False)
    probes = {"head": lambda: W.R["repo"]["head"], "hold": lambda: (True, {}), "gate": lambda: "active", "listeners": lambda port: [], "base_identity": lambda: world["base"],
              "holds": lambda: {"live_cpu": [], "unknown": [], "physical": [], "disk_uncertain": [], "lifecycle_unknown": None, "campaign_authorization": {"fixture": False}},
              "runtime_identity": lambda: {"sha256": RUNTIME, "engine_sha256": W.R["frozen_pins"]["src/hive/adapter_runtime.py"]}, "attempts": lambda: {"intact": True},
              "checkpoint": lambda: {"current": None, "previous": None}, "manifest": lambda: {"dependencies": [], "manifest_sha256": "1" * 64, "count": 0},
              "approval_problems": lambda path, pol: [], "ledger_dir": lambda: Path(W.R["accounting"]["model_ledger_path"])}
    return {"root": tmp_path / "freshroot", "probes": probes, "cfg": cfg, "ap": ap, "p": p}


def test_preflight_passes_when_every_pin_gate_approval_and_hold_is_in_order(W, pf_env):
    r = W.preflight(pf_env["root"], "p09-root-assigned-evaluator", pf_env["probes"])
    assert r["ok"], r["problems"]


def test_an_uncertain_disk_hold_of_another_job_does_not_block_but_is_reported(W, pf_env):
    other = {"rid": "dk-other", "op_key": "sj-1:disk", "paths": ["D:/hive-jobs/sj-1"]}
    r = W.preflight(pf_env["root"], "p09-root-assigned-evaluator", {**pf_env["probes"], "holds": lambda: {"disk_uncertain": [other], "campaign_authorization": {"fixture": False}}})
    assert r["ok"], r["problems"]
    assert r["facts"]["disk_uncertain_unrelated"] == ["dk-other"]


@pytest.mark.parametrize("probe,value,needle", [("gate", lambda: "legacy", "gate"), ("hold", lambda: (False, {"state": "RELEASED"}), "root hold"),
                                                ("holds", lambda: {"live_cpu": ["rid-1"], "campaign_authorization": {"fixture": False}}, "live CPU lease"),
                                                ("holds", lambda: {"live_cpu": [], "campaign_authorization": None}, "campaign authorization"),
                                                ("holds", lambda: {"physical": ["x"], "campaign_authorization": {"fixture": False}}, "physical hold"),
                                                ("holds", lambda: {"disk_uncertain": [{"rid": "d", "op_key": "x", "paths": ["C:/Users/ianmy/.hive-spend"]}], "campaign_authorization": {"fixture": False}}, "UNCERTAIN disk hold on this run"),
                                                ("listeners", lambda port: [("127.0.0.1:27120", 99)], "listening on port"), ("listeners", lambda port: 1 / 0, "port listeners unreadable"),
                                                ("attempts", lambda: {"intact": False, "problem": "x"}, "attempt ledger"), ("checkpoint", lambda: {"current": "x"}, "current_checkpoint"),
                                                ("runtime_identity", lambda: {"error": "no interpreter"}, "runtime identity"), ("head", lambda: "0" * 40, "HEAD"),
                                                ("approval_problems", lambda path, pol: ["protocol_blob_sha256"], "approval refused")])
def test_preflight_refuses_each_missing_or_foreign_condition(W, pf_env, probe, value, needle):
    r = W.preflight(pf_env["root"], "p09-root-assigned-evaluator", {**pf_env["probes"], probe: value})
    assert not r["ok"] and any(needle in p for p in r["problems"]), r["problems"]


def test_preflight_refuses_bad_pin_identity_stale_root_env_config_and_approval(W, pf_env, monkeypatch, tmp_path):
    P, root, ident = pf_env["probes"], pf_env["root"], "p09-root-assigned-evaluator"
    pins = dict(W.R["frozen_pins"], **{"src/hive/m2_model.py": "0" * 64}); monkeypatch.setitem(W.R, "frozen_pins", pins)
    assert any("frozen pin src/hive/m2_model.py" in p for p in W.preflight(root, ident, P)["problems"])
    monkeypatch.setitem(W.R, "frozen_pins", W.R["frozen_pins"] | {"src/hive/m2_model.py": W._fsha(W.CMP / "src/hive/m2_model.py")})
    assert any("evaluator identity" in p for p in W.preflight(root, None, P)["problems"]) and any("differ" in p for p in W.preflight(root, W.CAND_AUTHOR["base"], P)["problems"])
    root.mkdir(); (root / "x").write_text("old")
    assert any("not fresh" in p for p in W.preflight(root, ident, P)["problems"]); (root / "x").unlink()
    monkeypatch.setenv("HIVE_RESOURCE_FIXTURE", "1")
    assert any("HIVE_RESOURCE_FIXTURE" in p for p in W.preflight(root, ident, P)["problems"]); monkeypatch.delenv("HIVE_RESOURCE_FIXTURE")
    cfg = json.loads(pf_env["cfg"].read_text(encoding="utf-8"))
    broken = copy.deepcopy(cfg); broken["backends"]["list"][-1]["adapter_slot"]["runtime_sha256"] = "b" * 64; broken["backends"]["list"][-1]["adapter_binding"] = {"x": 1}
    pf_env["cfg"].write_text(json.dumps(broken), encoding="utf-8"); r = W.preflight(root, ident, P)
    assert any("adapter_slot differs" in p for p in r["problems"]) and any("static adapter_binding" in p for p in r["problems"])
    nocfg = copy.deepcopy(cfg); nocfg["backends"]["list"].pop(); nocfg["pricing"].pop(AR.DISPATCH_LABEL); pf_env["cfg"].write_text(json.dumps(nocfg), encoding="utf-8")
    assert any("has no backend" in p for p in W.preflight(root, ident, P)["problems"]) and any("priced at exactly zero" in p for p in W.preflight(root, ident, P)["problems"])
    pf_env["cfg"].write_text(json.dumps(cfg), encoding="utf-8"); pf_env["ap"].write_bytes(pf_env["ap"].read_bytes() + b" ")
    assert any("approval file missing or its sha256" in p for p in W.preflight(root, ident, P)["problems"])


# ---------------------------------------------------------------------------------------------------------------------- post-close grade
def test_grade_is_derived_from_canonical_rereads_and_never_passes_a_not_selected_comparison(W, monkeypatch):
    report = {"admission": {"lease_rid": "rl-1"}, "closing": {"outcome": "ok", "active_s": 12.5}}
    monkeypatch.setattr(W, "_ro", lambda fn, root=None: {"settled_usage": {"active_s": 12.5}})
    joined = [{"state": "SETTLED", "outcome": "ok"}] * 7
    good = {"requests": 7, "decision": "SELECTED", "lifecycle": {"x": 1}}
    assert W.derive_grade(report, {"plumbing_complete": True}, joined, good, {"current": None})[0] == "PASS_CONTROLLED_FIXTURE_GATED"
    assert W.derive_grade(report, {"plumbing_complete": True}, joined[:5], dict(good, requests=5, decision="INCONCLUSIVE", lifecycle=None), {"current": None})[0] == "COMPARISON_NOT_SELECTED:INCONCLUSIVE"
    assert W.derive_grade(report, {"plumbing_complete": False}, joined, good, {"current": None})[0] == "FAILED_PLUMBING"
    assert W.derive_grade(report, {"plumbing_complete": True}, joined[:6], good, {"current": None})[0] == "FAILED_PLUMBING"  # a joined lease is missing
    assert W.derive_grade(report, {"plumbing_complete": True}, joined, good, {"current": "x"})[0] == "FAILED_PLUMBING"
    monkeypatch.setattr(W, "_ro", lambda fn, root=None: {"settled_usage": {"active_s": 99}})
    assert W.derive_grade(report, {"plumbing_complete": True}, joined, good, {"current": None})[0] == "FAILED_PLUMBING"  # settled active_s differs from the report's


# ---------------------------------------------------------------------------------------------------------------------- run(): ledger hold ordering and create-only evidence
def _run_env(W, monkeypatch, tmp_path, events, ar_result=None, ar_error=None):
    fact = {"slot": {}, "manifest": {"manifest_sha256": "1" * 64, "count": 0}, "manifest_dependencies": []}
    monkeypatch.setattr(W, "preflight", lambda root, ident, probes=None: {"ok": True, "problems": [], "facts": fact})
    monkeypatch.setattr(W.DA, "reserve", lambda store, key, demands: events.append(("ledger_reserve", demands[0]["bytes"], demands[0]["kind"])) or {"rid": "dk-ledger"})
    monkeypatch.setattr(W.DA, "release", lambda store, rid, outcome: events.append(("ledger_release", outcome)))
    def fake_ar(root, store_root=None, port=0, gated_probe=None):
        events.append(("ar", store_root, port, callable(gated_probe)))
        if ar_error: raise ar_error
        return ar_result
    monkeypatch.setattr(W.AR, "run_fixture", fake_ar)
    monkeypatch.setattr(W, "check_hold", lambda: (True, {"state": "RESERVED"}))
    monkeypatch.setattr(W, "canonical_checkpoint", lambda: {"current": None, "previous": None})
    monkeypatch.setattr(W, "joined_leases", lambda parent: [{"state": "SETTLED", "outcome": "ok"}] * 7)
    monkeypatch.setattr(W, "_ro", lambda fn, root=None: {"settled_usage": {"active_s": 5.0}, "state": "RELEASED", "outcome": "ok"})
    monkeypatch.setattr(W.AL, "qualify_plumbing", lambda report: {"plumbing_complete": True, "failures": {}})
    monkeypatch.setattr(W, "EVIDENCE", tmp_path / "evidence.json"); monkeypatch.setattr(W, "QUALIFICATION", tmp_path / "qualification.json")


def test_run_holds_the_ledger_before_ar_releases_after_it_and_writes_create_only_evidence(W, tmp_path, monkeypatch):
    events = []
    report = {"closing": {"outcome": "ok", "active_s": 5.0}, "admission": {"lease_rid": "rl-1"}, "failure": None,
              "stages": {"gated": {"result": {"requests": 7, "decision": "SELECTED", "lifecycle": {"x": 1}}}}}
    _run_env(W, monkeypatch, tmp_path, events, report)
    out = W.run(tmp_path / "run", "p09-root-assigned-evaluator")
    assert [e[0] for e in events] == ["ledger_reserve", "ar", "ledger_release"] and events[0][1:] == (8 << 20, "output") and events[1][1:] == (None, 27120, True) and events[2] == ("ledger_release", "ok")
    assert out["overall"] == "PASS_CONTROLLED_FIXTURE_GATED"
    ev = json.loads((tmp_path / "evidence.json").read_text(encoding="utf-8"))
    assert ev["requirements_sha256"] == W.R_SHA and ev["additional_spend_usd"] == 0 and "SAME process" in ev["trust_limit"] and ev["canonical_checkpoint_after"]["current"] is None
    assert json.loads((tmp_path / "qualification.json").read_text(encoding="utf-8"))["specialist_stages"] == "OPEN"
    events.clear()
    with pytest.raises(FileExistsError): W.run(tmp_path / "run", "p09-root-assigned-evaluator")  # evidence is create-only; the ledger hold is still released
    assert events[-1] == ("ledger_release", "ok")


def test_a_run_failure_releases_the_ledger_as_error_and_is_graded_not_passed(W, tmp_path, monkeypatch):
    events = []
    _run_env(W, monkeypatch, tmp_path, events, ar_error=W.GatedFailure("engine state UNKNOWN"))
    out = W.run(tmp_path / "run", "p09-root-assigned-evaluator")
    assert events[-1] == ("ledger_release", "error") and out["overall"] == "FAILED_NO_CLOSED_REPORT" and "GatedFailure" in out["error"]


def test_refusal_before_any_native_work_records_nothing_and_still_releases_the_ledger(W, tmp_path, monkeypatch):
    events = []
    _run_env(W, monkeypatch, tmp_path, events, ar_error=W.AR.Refused("host RAM", {"wake": "x"}))
    with pytest.raises(W.AR.Refused): W.run(tmp_path / "run", "p09-root-assigned-evaluator")
    assert events[-1] == ("ledger_release", "error") and not (tmp_path / "evidence.json").exists()
    monkeypatch.setattr(W, "preflight", lambda root, ident, probes=None: {"ok": False, "problems": ["no backend"], "facts": {}})
    events.clear()
    with pytest.raises(W.Refused, match="no backend"): W.run(tmp_path / "run", "p09-root-assigned-evaluator")
    assert events == []  # a refused preflight reserves and runs nothing


def test_real_precheck_refuses_desktop_profile_before_any_request_or_lease_read(W, monkeypatch):
    monkeypatch.setattr(W.RL, "gate_state", lambda: "active")
    monkeypatch.delenv("HIVE_RESOURCE_FIXTURE", raising=False)
    def refuse(root, category, demand):
        assert root == W.RL.canonical_root()
        assert category == "local_inference"
        assert demand == {"device": "cpu", "ram_mib": 0, "cpu_threads": 0}
        raise ValueError("desktop profile: RAM unavailable")
    monkeypatch.setattr(W.LP, "check", refuse)
    monkeypatch.setattr(W, "_ro", lambda *a, **k: pytest.fail("lease read after profile refusal"))
    with pytest.raises(ValueError, match="desktop profile"):
        W.make_precheck()(None, [], None, None)
