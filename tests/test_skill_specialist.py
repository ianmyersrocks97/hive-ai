"""B7 checks: dataset labels (unknown stays unknown, infra separated), COLLECTING_DATA, real bounded update + save + fresh-process reload, shadow never overrides the prior."""
import json
import random

import pytest


from hive import executable_skills as ES
from hive import skill_specialist as SS
from hive.storage import Store


class Lease:
    def __init__(self): self.calls = []
    def reserve(self, root, key, i, o, t, category="local_inference"):
        self.calls.append(("reserve", key, category)); return {"rid": "r1"}
    def settle(self, root, rid, i, o, secs, outcome): self.calls.append(("settle", rid, outcome))


@pytest.fixture
def root(tmp_path):
    r = str(tmp_path / "store")
    ES.mark_fixture_store(r, "B2 specialist unit tests: every record here is a fixture")  # fixture examples may demonstrate training; test_learning_evidence covers real-store behaviour
    return r


def inv(root, i, state, group, prior, fc=None, grounded=True, **kw):
    s = Store(root)
    rec = {"inv_id": i, "skill_id": "sk-1", "version": 1, "state": state, "failure_class": fc, "grounded": grounded, "source_group": group, "prereq_ok": True,
           "features": {"prior_score": prior, "kw_overlap": prior, "ext_match": 1.0, "repo_match": 0.0, "n_files": 2, "n_checks": 1}, "stats": {"verified": 1, "failed": 0}, **kw}
    s.set(ES.K_INV + i, rec); s.close()


def fill(root, n=18):
    rnd = random.Random(7)
    for k in range(n):
        g = f"g{k % 4}"
        pos = k % 2 == 0
        inv(root, f"i{k}", "VERIFIED" if pos else "FAILED", g, rnd.uniform(0.6, 0.95) if pos else rnd.uniform(0.15, 0.55), fc=None if pos else "CHECK_FAILED")


def test_labels_unknown_infra_and_unjustified_decline_are_excluded(root):
    inv(root, "a", "VERIFIED", "g1", 0.9)
    inv(root, "b", "FAILED", "g1", 0.5, fc="TIMEOUT")
    inv(root, "c", "FAILED", "g1", 0.5, fc="PREPARATION")
    inv(root, "d", "FAILED", "g1", 0.5, fc=None)
    inv(root, "e", "DECLINED", "g2", 0.1, fc="DECLINED", decline="objective_unrelated", basis={"contract_extensions": [".md"], "skill_extensions": [".py"]})
    inv(root, "f", "EXECUTOR_UNAVAILABLE", "g2", 0.8, fc="TOOL", grounded=False)
    inv(root, "g", "DECLINED", "g2", 0.1, fc="DECLINED", decline="extension_outside_skill", basis={"contract_extensions": [".md"], "skill_extensions": [".py"]})
    assert SS.record_decline_outcome(root, "g", {"outcome": "VERIFIED", "job_id": "n1"})["decline_justified"] is True  # a grounded contract mismatch
    assert SS.record_decline_outcome(root, "e", {"outcome": "VERIFIED", "job_id": "n2"})["decline_justified"] is None  # a heuristic threshold decline stays unknown even if the normal executor succeeded
    ds = SS.export_dataset(root)
    assert {e["id"]: e["label"] for e in ds["examples"]} == {"a": 1, "g": 0}
    assert ds["excluded_counts"]["unknown_label"] == 2 and ds["excluded_counts"]["infrastructure_failure:TIMEOUT"] == 1 and ds["excluded_counts"]["infrastructure_failure:TOOL"] == 1


def test_insufficient_data_is_collecting_data_with_routes_and_no_checkpoint(root):
    inv(root, "a", "VERIFIED", "g1", 0.9)
    out = SS.train(root, lease=(Lease().reserve, Lease().settle))
    assert out["status"] == "COLLECTING_DATA" and out["desired_work"] and out["readiness"]["gaps"]
    assert SS.load_ranker(root) == (None, None) and SS.status(root)["state"] == "COLLECTING_DATA"


def test_bootstrap_alone_never_qualifies_and_is_labelled(root):
    SS.add_bootstrap_examples(root, [{"features": {"prior_score": 0.9 if k % 2 else 0.1, "kw_overlap": k / 100}, "label": k % 2, "source_group": f"b{k % 4}"} for k in range(20)], "synthetic-test", "explicit bootstrap")
    out = SS.train(root, lease=(Lease().reserve, Lease().settle))
    assert out["status"] == "COLLECTING_DATA" and out["readiness"]["bootstrap"] == 20 and out["readiness"]["real"] == 0
    with pytest.raises(ValueError):
        SS.add_bootstrap_examples(root, [], "", "")


def test_train_updates_parameters_saves_reloads_in_fresh_process_and_chains_checkpoints(root):
    fill(root)
    lease = Lease()
    r1 = SS.train(root, lease=(lease.reserve, lease.settle))
    assert r1["status"] == "TRAINED" and r1["reload"]["match"] and r1["reload"]["fresh_process"]
    assert r1["loss_after"] < r1["loss_before"] and r1["weight_delta_l2"] > 0 and r1["previous_checkpoint"] is None
    assert lease.calls[0][2] == "local_training" and lease.calls[1][0] == "settle"
    ck, ref = SS.load_ranker(root)
    assert ck["dataset"]["version"] == r1["dataset_version"] and ck["config"]["epochs"] == 400 and ck["feature_schema"] == 1 and ref == r1["checkpoint_ref"]
    s = Store(root)
    try:
        saved = s.read_artifact(ck["dataset_ref"])
        assert saved["version"] == r1["dataset_version"] and len(saved["examples"]) == 18
    finally:
        s.close()
    assert r1["validation"]["n"] > 0 and r1["validation"]["ranker"] is not None and r1["bootstrap_only"] is False
    inv(root, "extra", "VERIFIED", "g9", 0.8)
    r2 = SS.train(root, lease=(lease.reserve, lease.settle))
    assert r2["previous_checkpoint"] == ref and r2["checkpoint_ref"] != ref and r2["reload"]["match"]


@pytest.mark.parametrize("failure", ["mismatch", "timeout"])
def test_reload_failure_keeps_the_previous_checkpoint(root, monkeypatch, failure):
    fill(root)
    lease = Lease()
    accepted = SS.train(root, lease=(lease.reserve, lease.settle))["checkpoint_ref"]
    inv(root, "new-example", "VERIFIED", "g9", 0.8)

    def fail(*args, **kwargs):
        if failure == "timeout":
            raise SS.DeadlineExceeded("fresh-process reload timed out")
        return {"match": False, "fresh_process": True}

    monkeypatch.setattr(SS, "verify_reload", fail)
    result = SS.train(root, lease=(lease.reserve, lease.settle))
    assert result["status"] == ("TIMEOUT" if failure == "timeout" else "RELOAD_MISMATCH")
    assert SS.load_ranker(root)[1] == accepted
    s = Store(root)
    try:
        assert len(s.get(SS.K_HIST)) == 1
    finally:
        s.close()


def test_lease_refusal_trains_nothing(root):
    fill(root)

    def no(*a, **k): raise RuntimeError("local_training: envelope exhausted")
    out = SS.train(root, lease=(no, Lease().settle))
    assert out["status"] == "LOCAL_RESOURCE_LIMIT" and SS.load_ranker(root) == (None, None)


def test_shadow_never_overrides_the_prior(root, monkeypatch):
    monkeypatch.setattr(ES, "EXECUTOR_MODULE", "hive.storage")
    ep = {"job_id": "j1", "objective": "repair reference resolver tool", "repository": "C:/r/site", "allowed_files": ["a.py"], "outcome": "VERIFIED", "checks": ["c"], "source_revision": "x",
          "provenance": {"g": 1, "data_kind": "synthetic"}, "artifact_refs": ["a"]}
    sid = ES.capture_episode(root, ep)["skill_id"]
    con = {"objective": "repair reference resolver tool links", "repository": "C:/r/site", "allowed_files": ["b.py"], "source_revision": "y"}
    before = ES.retrieve_report(root, con)["candidates"][0]["shadow"]
    assert before["status"] == "COLLECTING_DATA" and before["final"] == before["prior_decision"]
    fill(root)
    SS.train(root, lease=(Lease().reserve, Lease().settle))
    row = ES.retrieve_report(root, con)["candidates"][0]
    sh = row["shadow"]
    assert sh["status"] == "SHADOW" and 0 <= sh["ranker_p"] <= 1 and sh["authoritative"] == "deterministic_prior" and sh["final"] == (row["applicable"] and all(p["ok"] for p in row["prerequisites"]))
    assert 0 <= sh["confidence"] <= 1 and sh["checkpoint"]
