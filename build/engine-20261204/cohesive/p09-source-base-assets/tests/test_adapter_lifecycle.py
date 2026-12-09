"""P09 lanes A/C/E plumbing: immutable base/adapter registry, retained incumbent + losing candidates, measured CPU/RAM/OBS admission, disk+lease
ownership, and the separation of plumbing qualification from specialist acceptance. Stdlib only: no torch, no GPU, no model load. The real
CPU train/serve proof is a separate recorded run (cohesive/p09-adapter-*); fixture accounting stores live under the test's own tmp path."""
import json, os
import pytest

from hive import adapter_learning as AL
from hive import adapter_runtime as AR
from hive import disk_admission as DA
from hive import model_registry as MR
from hive import resource_leases as RL

H = "a" * 64


def snapshot(tmp_path, weights=b"w" * 4096, template="{{ messages }}", name="snap"):
    snap = tmp_path / name; snap.mkdir()
    (snap / "model.safetensors").write_bytes(weights)
    (snap / "tokenizer.json").write_text("{}"); (snap / "vocab.json").write_text("{}"); (snap / "merges.txt").write_text("")
    (snap / "tokenizer_config.json").write_text(json.dumps({"chat_template": template}))
    (snap / "config.json").write_text(json.dumps({"architectures": ["Qwen3ForCausalLM"]}))
    return snap


def adapter(base, payload=b"lora", scope="plumbing_fixture", parent=None):
    files = [{"name": "adapter_model.safetensors", "bytes": len(payload), "sha256": MR.digest(payload.decode())}]
    return MR.adapter_record(base, files, ["q_proj"], 4, 8, {"name": "peft"}, {"id": "fx", "kind": "controlled_plumbing_fixture", "sha256": H}, scope, H, parent)


def test_base_identity_separates_weights_tokenizer_template_and_never_copies(tmp_path):
    base = MR.base_identity(snapshot(tmp_path), "m", {"enable_thinking": False})
    assert MR.is_sha256(base["base_sha256"]) and MR.is_sha256(base["tokenizer_sha256"]) and MR.is_sha256(base["template_sha256"]) and base["id"] == MR.digest({k: v for k, v in base.items() if k != "id"})
    other_template = MR.base_identity(snapshot(tmp_path, template="different", name="s2"), "m", {"enable_thinking": False})
    assert other_template["template_sha256"] != base["template_sha256"] and other_template["base_sha256"] == base["base_sha256"]  # template identity is independent of weights
    assert MR.base_identity(snapshot(tmp_path, name="s3"), "m", {"enable_thinking": True})["template_sha256"] != base["template_sha256"]  # render kwargs are part of the template


def test_records_are_content_addressed_immutable_and_tamper_evident(tmp_path):
    reg, base = MR.Registry(tmp_path / "reg"), MR.base_identity(snapshot(tmp_path), "m")
    assert reg.put(base) == base["id"] and reg.put(base) == base["id"]  # identical re-put is a no-op
    assert [e["event"] for e in reg.events()] == ["register"]
    forged = dict(base, model_id="evil")
    with pytest.raises(ValueError, match="digest"): reg.put(forged)
    path = reg.records / ("base-" + base["id"] + ".json")
    path.write_bytes(path.read_bytes().replace(b'"model_id":"m"', b'"model_id":"z"'))
    with pytest.raises(ValueError, match="digest"): reg.get(base["id"])


def test_plumbing_adapter_cannot_carry_a_specialist_claim_or_activate_without_ack(tmp_path):
    reg, base = MR.Registry(tmp_path / "reg"), MR.base_identity(snapshot(tmp_path), "m")
    reg.put(base); a = adapter(base); reg.put(a)
    assert a["useful_specialist_claim"] is False and a["scope"] == "plumbing_fixture"
    with pytest.raises(ValueError, match="plumbing_only"): reg.activate("slot", a["id"], None, {})
    with pytest.raises(ValueError, match="scope"): adapter(base, scope="specialist-ish")


def test_activation_is_compare_and_set_restores_the_incumbent_and_keeps_losers(tmp_path):
    reg, base = MR.Registry(tmp_path / "reg"), MR.base_identity(snapshot(tmp_path), "m")
    reg.put(base); a, b = adapter(base, b"one"), adapter(base, b"two", parent=None)
    reg.put(a); reg.put(b)
    ack = {"scope_ack": "plumbing_only"}
    assert reg.incumbent("s") is None
    reg.activate("s", a["id"], None, ack)
    with pytest.raises(ValueError, match="incumbent changed"): reg.activate("s", b["id"], None, ack)  # stale expectation refused
    reg.activate("s", b["id"], a["id"], ack)
    assert reg.incumbent("s") == b["id"]
    reg.restore("s", {"why": "b lost"}); assert reg.incumbent("s") == a["id"]  # compatible revert to the previous incumbent identity
    reg.restore("s", {"why": "a lost"}); assert reg.incumbent("s") is None
    with pytest.raises(ValueError, match="nothing to restore"): reg.restore("s", {})
    reg.reject(b["id"], "lost to incumbent", {"cases": 0})
    with pytest.raises(ValueError, match="rejected"): reg.activate("s", b["id"], None, ack)
    status = {c["id"]: c["status"] for c in reg.candidates()}
    assert status == {a["id"]: "candidate", b["id"]: "rejected"}  # nothing was deleted
    assert len(list(reg.records.glob("adapter-*.json"))) == 2 and reg.events()[-1]["event"] == "reject"


def test_cpu_plan_uses_measured_cpu_ram_and_keeps_the_obs_refusal():
    ok = {"obs_running": False, "ram_available_mib": 11000, "cpu_logical": 16, "cpu_busy": 0.83}
    plan = AR.cpu_plan(ok, 4300, 4, 2048)
    assert plan["threads"] == 2 and plan["priority"] == "below_normal" and plan["idle_cores"] == pytest.approx(2.72)
    with pytest.raises(AR.Refused, match="OBS"): AR.cpu_plan(dict(ok, obs_running=True), 4300)
    with pytest.raises(AR.Refused, match="RAM") as ram: AR.cpu_plan(dict(ok, ram_available_mib=6000), 4300, 4, 2048)
    assert ram.value.wake["wake"] == "ram_available_mib >= 6348"
    with pytest.raises(AR.Refused, match="idle CPU") as cpu: AR.cpu_plan(dict(ok, cpu_busy=0.95), 4300)
    assert "idle logical cores" in cpu.value.wake["wake"]
    assert AR.cpu_plan(dict(ok, cpu_busy=0.1), 4300, 4, 2048)["threads"] == 4  # never above the requested bound


def test_operation_books_disk_and_lease_in_one_owner_and_releases_after_exit(tmp_path):
    store, root = tmp_path / "st", tmp_path / "run"
    with AR.Operation("p09-test", AR._demands(root), 600, store) as op:
        assert op.disk["rid"].startswith("df-") and op.lease["category"] == "local_training" and op.lease["pid"] == os.getpid()
        with pytest.raises(RL.Refused):  # one heavy lease at a time: a second operation refuses before any write
            AR.Operation("p09-second", AR._demands(tmp_path / "other"), 600, store).__enter__()
        with pytest.raises(DA.DiskRefused, match="overlaps"):
            DA.reserve(store, "p09-overlap", [{"path": str(root / "out"), "bytes": 1024, "kind": "output"}])
        op.close("ok"); op.closed = True
    again = AR.Operation("p09-test-2", AR._demands(root), 600, store).__enter__()  # holds were released: the same paths admit again
    again.close("ok")


def test_operation_refuses_disk_before_any_lease_and_unknown_outcome_keeps_uncertain_hold(tmp_path, monkeypatch):
    store, root = tmp_path / "st", tmp_path / "run"
    with monkeypatch.context() as low:
        low.setattr(DA, "free_bytes", lambda p: 1024)  # far below the reserve floor
        with pytest.raises(DA.DiskRefused) as e: AR.Operation("p09-low", AR._demands(root), 600, store).__enter__()
    assert e.value.wake and e.value.wake["need_free_bytes"] > 1024
    assert not root.exists()  # a refusal writes nothing
    op = AR.Operation("p09-unknown", AR._demands(root), 600, store).__enter__()
    op.close("unknown")
    with pytest.raises(DA.DiskRefused, match="uncertain"): AR.Operation("p09-unknown", AR._demands(root), 600, store).__enter__()  # a possibly-live child keeps its bytes held


def good_report():
    seq = [{"tag": t, "status": "ok", "adapter_binding_verified": True} for t in ("fixture-base-1", "fixture-adapter-1", "fixture-base-2")]
    return {"children_exited": True, "stages": {"base_identity": {"base_sha256": H}, "train": {"result": {
        "step_count": 2, "steps": [{"update_l2": 0.1}, {"update_l2": 0.2}], "adapter_files": [{"name": "a"}], "saved_tensors_equal_live": True, "lora_B_tensors_changed": 4, "base_weights_unchanged": True}},
        "probes": {"sequential": seq, "effective_logit_change": True, "served_text_differs_base_vs_adapter": True, "base_restored_equal": True,
                   "concurrent": {"all_match_sequential": True, "adapter_state_after": ["base"]}, "refusals_http": {"a": 409, "b": 400},
                   "fault": {"reset_to_base": True, "next_base_request_equals_earlier_base": True}, "registry": {"incumbent_after_restore": None, "candidates": [{"id": "x"}]}}}}


def test_plumbing_qualification_is_separate_from_specialist_acceptance():
    q = AL.qualify_plumbing(good_report())
    assert q["plumbing_complete"] is True and q["useful_specialist_claim"] is False
    assert set(q["specialist_stages"].values()) == {"OPEN"} and set(q["specialist_stages"]) == set(AL.SPECIALIST_STAGES)
    for key, bad in (("served_binding_verified", lambda r: r["stages"]["probes"]["sequential"][0].update(adapter_binding_verified=False)),
                     ("base_restored", lambda r: r["stages"]["probes"].update(base_restored_equal=False)),
                     ("request_isolation", lambda r: r["stages"]["probes"]["concurrent"].update(adapter_state_after=["x"])),
                     ("failure_resets_to_base", lambda r: r["stages"]["probes"]["fault"].update(reset_to_base=False)),
                     ("optimizer_update", lambda r: r["stages"]["train"]["result"]["steps"][0].update(update_l2=0.0)),
                     ("resources_released_after_exit", lambda r: r.update(children_exited=False)),
                     ("mismatch_refused", lambda r: r["stages"]["probes"]["refusals_http"].update(c=200))):
        report = good_report(); bad(report)
        got = AL.qualify_plumbing(report)
        assert got["plumbing_stages"][key] is False and got["plumbing_complete"] is False, key
    assert AL.qualify_plumbing({})["plumbing_complete"] is False


def test_candidate_record_is_never_promotable_and_manifest_reuses_the_existing_contract(tmp_path):
    base = MR.base_identity(snapshot(tmp_path), "m"); a = adapter(base)
    manifest = AL.manifest_from_records(base, a)
    assert manifest["adapter_format"] == "peft-lora" and manifest["target_modules"] == ["q_proj"]
    cand = AL.candidate_record(base, a, {"adapter_id": a["id"]}, AL.qualify_plumbing(good_report()))
    assert cand["kind"] == "model_adapter" and cand["promotable"] is False and cand["useful_specialist_claim"] is False
    assert cand["incumbent"] == {"kind": "base", "base_id": base["id"], "adapter_id": None}
    with pytest.raises(ValueError): AL.validate_manifest({"base_sha256": "x"})
