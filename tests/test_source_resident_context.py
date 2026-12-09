"""Source contracts opt into the existing live context gate without weakening it."""
import copy
import time

import pytest

from hive import m2_model as M, source_workflow as SW
from hive.storage import Store
from test_source_workflow import make


def prepared(tmp_path, **changes):
    root, contract, _ = make(tmp_path)
    contract.update(changes)
    s = Store(root)
    j = SW.submit(s, contract)
    j["work_lease"] = {"expires_at": time.time() + 300}
    s.set(SW.JOB + j["job_id"], j)
    jd = tmp_path / "job"
    jd.mkdir()
    SW._prepare(s, j, contract, jd, None)
    pk = SW._packet(s, j, contract, jd, 1, None)
    return s, j, contract, jd, pk


def test_extended_contract_is_explicit_and_packet_limits_are_not_clipped(tmp_path, monkeypatch):
    limits = {"in": 12000, "out": 6000}
    s, j, c, jd, pk = prepared(tmp_path, resident_context=True, limits=limits)
    try:
        assert pk["limits"] == limits
        assert s.read_artifact(pk["packet_ref"])["limits"] == limits
        plain = copy.deepcopy(c)
        plain.pop("resident_context")
        assert any("hard runtime maximum" in x for x in SW.contract_problems(plain))
        observed = []

        def answer(*args, **kw):
            observed.append((args, kw))
            return {"content": '{"edits":[]}', "usage": {"prompt_tokens": 10, "completion_tokens": 6},
                    "est_in": 10, "active_s": 0.1, "status": "ok", "finish": "stop", "lease": "test"}

        monkeypatch.setattr(M, "source_call", answer)
        SW._propose(s, j["job_id"], c, jd, 1, "test", pk, None)
        assert observed[0][0][5:7] == (12000, 6000)
        assert observed[0][1]["resident_context"] is True
        assert observed[0][1]["category"] == "local_inference"
    finally:
        s.close()


@pytest.mark.parametrize("mode", ["stub", "background"])
def test_live_gate_still_refuses_fixture_or_background_before_dispatch(tmp_path, mode):
    s, j, c, jd, pk = prepared(tmp_path, resident_context=True, limits={"in": 12000, "out": 6000})
    try:
        if mode == "background":
            j["background"] = True
            s.set(SW.JOB + j["job_id"], j)
        with pytest.raises(SW.Blocked, match="real foreground local inference only"):
            SW._propose(s, j["job_id"], c, jd, 1, "no-send", pk,
                        "http://127.0.0.1:1/v1" if mode == "stub" else None)
        assert not (jd / "model").exists()
        assert s.get(SW.JOB + j["job_id"])["usage"]["calls"] == 0
    finally:
        s.close()


@pytest.mark.parametrize("changes", [
    {"resident_context": "true"},
    {"resident_context": True, "harness": {"route": "t3-claude"}},
    {"resident_context": True, "limits": {"in": 0}},
    {"resident_context": True, "limits": {"out": True}},
])
def test_malformed_or_native_contract_is_rejected(tmp_path, changes):
    _, contract, _ = make(tmp_path)
    contract.update(changes)
    assert SW.contract_problems(contract)
