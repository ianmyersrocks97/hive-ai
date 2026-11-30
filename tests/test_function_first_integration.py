"""Cross-lane receipts stay truthful through retained execution and visual correction. Model calls are stubs."""
import copy
import pytest

import test_source_workflow as T
from test_runtime_gates import receipt, vis_env
from hive import executable_skills as ES
from hive import source_workflow as SW
from hive.storage import Store


def test_related_skill_applies_current_base_patch_and_keeps_required_visual(tmp_path):
    store, contract, _ = T.make(tmp_path)
    stub = T.Stub([T.edit("title = Old", "title = New"), T.edit("title = New", "title = Next")])
    try:
        first = T.run(store, contract, stub)
        related = copy.deepcopy(contract)
        related.update(objective="Rename the title to Next", source_group="related-layout",
                       base_patch={"path": first["steps"]["deliver"]["receipt"]["patch"],
                                   "sha256": first["steps"]["deliver"]["receipt"]["patch_sha256"]},
                       visual={"required": True}, after_jobs=[first["job_id"]])
        related["behavior"][0]["pattern"] = "title = Next"
        related["checks"][0]["argv"][-1] = related["checks"][0]["argv"][-1].replace("title = New", "title = Next")
        result = ES.execute_skill(store, first["capture"]["skill_id"], dict(related, _stub_endpoint=stub.url))
    finally:
        stub.close()
    assert result["state"] == "AWAITING_CHECK"
    job = SW.get_job(store, result["job_id"])
    assert job["outcome"] == "PROVISIONAL" and job["steps"]["behavior"]["receipt"]["passed"]
    s = Store(store)
    try:
        saved = s.read_artifact(job["contract_ref"])
        assert saved["base_patch"] == related["base_patch"] and saved["after_jobs"] == related["after_jobs"]
        assert s.get(SW.EPI + job["job_id"]) is None
    finally:
        s.close()


def test_stub_source_job_cannot_be_captured_as_real_work(tmp_path):
    store, contract, _ = T.make(tmp_path)
    stub = T.Stub([T.edit("title = Old", "title = New")])
    try:
        job = T.run(store, contract, stub)
    finally:
        stub.close()
    s = Store(store)
    try:
        episode = s.get(SW.EPI + job["job_id"])
        assert episode["provenance"]["data_kind"] == "stub"
        assert ES.capture_episode(store, dict(episode, provenance=dict(episode["provenance"], data_kind="real")))["data_kind"] == "stub"
    finally:
        s.close()


def test_corrected_visual_episode_is_grounded_without_reusing_premature_episode(tmp_path):
    store, contract, tmp = vis_env(tmp_path)
    stub = T.Stub([T.edit("title = Old", "title = New")])
    try:
        job = T.run(store, contract, stub)
    finally:
        stub.close()
    jid = job["job_id"]
    s = Store(store)
    try:
        legacy = s.get(SW.JOB + jid)
        legacy.update(state="DELIVERED", outcome="VERIFIED")
        legacy.pop("visual")
        premature = SW._episode(s, legacy, contract, "VERIFIED")
        s.set(SW.JOB + jid, legacy)
        s.set(SW.EPI + jid, premature)
    finally:
        s.close()
    SW.reclassify_visual(store, jid, "required visual was missing", "integration test fixture")
    accepted = SW.submit_visual(store, jid, receipt(store, jid, tmp))
    ground = ES.grounded_episode(store, jid + "#visual")
    assert ground["ok"], ground
    assert ground["episode"]["job_id"] == accepted["episode_id"] == jid + "#visual"
    assert accepted["capture"]["state"] == "CAPTURED"
    s = Store(store)
    try:
        assert s.get(SW.EPI + jid) == premature
        assert ground["episode"] != premature
    finally:
        s.close()


def test_skill_replay_reports_later_visual_acceptance_without_dispatch(tmp_path):
    store, contract, tmp = T.make(tmp_path)
    stub = T.Stub([T.edit("title = Old", "title = New")] * 2)
    try:
        first = T.run(store, contract, stub)
        related = dict(contract, objective="Rename the title to New in a related job",
                       operation_key="related-visual-replay", visual={"required": True},
                       _stub_endpoint=stub.url)
        pending = SW.run_skill(store, related, first["capture"]["skill_id"])
        assert pending["result"]["state"] == "AWAITING_CHECK"
        jid = pending["result"]["job_id"]
        SW.submit_visual(store, jid, receipt(store, jid, tmp))
        calls = stub.calls
        replay = SW.run_skill(store, related, first["capture"]["skill_id"])
        assert replay["replay"] and replay["result"]["state"] == "VERIFIED"
        assert replay["job"]["state"] == "DELIVERED" and stub.calls == calls
    finally:
        stub.close()


def test_repair_region_tracks_its_end_boundary_as_the_edit_grows(tmp_path):
    source = tmp_path / "sample.kt"
    source.write_text("listener {\n" + "  statement\n" * 12 + "  insets\n}\nborder = View()\n", encoding="utf-8")
    contract = {"regions": [{"file": "sample.kt", "anchor": "listener {", "after": 2, "end_anchor": "border = View"}]}
    packet = SW._regions(tmp_path, contract)[0][0]
    assert "insets" in packet and "border = View" in packet
    source.write_text("listener {\n  broken\n", encoding="utf-8")
    with pytest.raises(SW.PreparationRepairable, match="end anchor"):
        SW._regions(tmp_path, contract)
