"""New source episodes attribute saved gateway identities, never today's default model."""
from copy import deepcopy
import json
import time

import pytest

from hive import discovery as D, m2_model as M, source_workflow as SW
from hive.storage import Store


def records(backend=None, calls=1):
    c = {"source_group": "provenance", "objective": "preserve evidence", "repository": {"path": "unused", "revision": "frozen"},
         "allowed_files": ["a.py"]}
    if backend: c["backend"] = backend
    j = {"job_id": "sj-test", "campaign_id": "campaign", "contract_ref": "contract", "steps": {},
         "skills": {"retrieved": [], "invoked": None}, "usage": {"calls": calls, "in": 0, "out": 0, "active_s": 0}}
    return j, c


def receipt(j, number=1, **identity):
    j["steps"][f"propose#{number}"] = {"state": "DONE", "receipt": {"reply_ref": "reply", **identity}}


@pytest.mark.parametrize("backend", ["ornith-1.0-9b", "qwen35-9b-antidoom"])
def test_explicit_backend_preserves_requested_and_provider_reported_identity(backend):
    j, c = records(backend)
    receipt(j, requested_model=backend, response_model=backend, provider_request_id="provider-1")
    before = deepcopy(j)
    p = SW._episode(None, j, c, "FAILED")["provenance"]
    assert p["model"] == backend
    assert p["requested_models"] == p["provider_reported_models"] == [backend]
    assert p["model_calls"] == [{"step": "propose#1", "requested_model": backend, "response_model": backend, "provider_request_id": "provider-1"}]
    assert j == before  # attribution is a projection, not a historical mutation


def test_default_historic_job_uses_receipt_and_never_resolves_current_policy(monkeypatch):
    j, c = records()
    receipt(j, requested_model="historic-request", response_model="provider-reported-alias")
    monkeypatch.setattr(D, "pol", lambda: pytest.fail("historic attribution read today's config"))
    p = SW._episode(None, j, c, "VERIFIED")["provenance"]
    assert p["model"] == "provider-reported-alias"
    assert p["requested_models"] == ["historic-request"]
    assert p["provider_reported_models"] == ["provider-reported-alias"]


@pytest.mark.parametrize("backend", [None, "ornith-1.0-9b"])
def test_zero_call_preparation_failure_does_not_claim_inference(backend):
    j, c = records(backend, calls=0)
    p = SW._episode(None, j, c, "FAILED", "PREPARATION")["provenance"]
    assert p["model"] == "none (no recorded model call)"
    assert p["provider_reported_models"] == p["model_calls"] == []
    assert p["requested_models"] == ([backend] if backend else [])
    assert p["requested_model_source"] == ("contract (requested only)" if backend else "unknown")


def test_legacy_call_without_identity_keeps_provider_unknown():
    j, c = records("ornith-1.0-9b")
    receipt(j)
    p = SW._episode(None, j, c, "FAILED")["provenance"]
    assert p["model"] == "unknown (no provider-reported model identity)"
    assert p["requested_models"] == ["ornith-1.0-9b"]
    assert p["provider_reported_models"] == []


def test_stub_cannot_be_reported_as_live_inference():
    j, c = records()
    j["data_kind"] = "stub"
    receipt(j, requested_model="openai/gpt-oss-20b", response_model="openai/gpt-oss-20b")
    p = SW._episode(None, j, c, "VERIFIED")["provenance"]
    assert p["model"] == "loopback stub (no live inference)"
    assert p["data_kind"] == "stub" and p["model_identity_source"] == "loopback stub"


def test_retries_keep_every_identity_instead_of_silently_selecting_one():
    j, c = records(calls=2)
    receipt(j, requested_model="first", response_model="first")
    receipt(j, 2, requested_model="second", response_model="second")
    p = SW._episode(None, j, c, "FAILED")["provenance"]
    assert p["model"] == "multiple provider-reported models"
    assert p["provider_reported_models"] == ["first", "second"]
    assert [r["step"] for r in p["model_calls"]] == ["propose#1", "propose#2"]


@pytest.mark.parametrize("legacy_receipt", [True, False])
def test_partial_identity_never_attributes_all_calls_to_one_known_provider(legacy_receipt):
    j, c = records(calls=2)
    receipt(j, requested_model="ornith-1.0-9b", response_model="ornith-1.0-9b")
    if legacy_receipt: receipt(j, 2)
    p = SW._episode(None, j, c, "FAILED")["provenance"]
    assert p["model"] == "partial provider identity (remaining calls unknown)"
    assert p["provider_reported_models"] == ["ornith-1.0-9b"]
    assert p["model_identity_coverage"] == {"recorded_calls": 2, "provider_reported_calls": 1, "missing_provider_identity_calls": 1}
    if legacy_receipt: assert p["model_calls"][1]["response_model"] is None


@pytest.mark.parametrize("content,finish", [('{"edits":[]}', "stop"), ('{"edits":[', "length"), ("invalid reply", "stop")])
def test_proposal_persists_source_call_identity_in_receipt_and_reply(tmp_path, monkeypatch, content, finish):
    j, c = records(calls=0)
    j["work_lease"] = {"expires_at": time.time() + 60}
    s = Store(tmp_path / "store")
    try:
        s.set(SW.JOB + j["job_id"], j)
        ref = s.put_artifact({"messages": [{"role": "user", "content": "fixture"}]})
        identity = {"requested_model": "receipt-default", "response_model": "provider-default", "provider_request_id": "request-7"}
        monkeypatch.setattr(M, "source_call", lambda *args, **kwargs: {
            "content": content, "usage": {"prompt_tokens": 1, "completion_tokens": 1}, "est_in": 1,
            "active_s": .01, "status": "ok", "finish": finish, "lease": "fixture", **identity})
        r = SW._propose(s, j["job_id"], c, tmp_path, 1, "operation", {"packet_ref": ref, "limits": {"in": 4096, "out": 2048}}, "fixture")
        assert {key: r[key] for key in identity} == identity
        assert {key: s.read_artifact(r["reply_ref"])[key] for key in identity} == identity
        final = s.get(SW.JOB + j["job_id"])
        receipt(final, **r)
        assert SW._episode(s, final, c, "FAILED")["provenance"]["provider_reported_models"] == ["provider-default"]
    finally:
        s.close()


def test_returned_gateway_error_retains_request_without_inventing_response(tmp_path, monkeypatch):
    j, c = records(calls=0)
    j["work_lease"] = {"expires_at": time.time() + 60}
    s = Store(tmp_path / "store")
    try:
        s.set(SW.JOB + j["job_id"], j)
        ref = s.put_artifact({"messages": []})
        monkeypatch.setattr(M, "source_call", lambda *args, **kwargs: {
            "content": "", "usage": {}, "est_in": 1, "active_s": .01, "status": "transport_failure",
            "outcome": "timeout", "lease": "fixture", "requested_model": "ornith-1.0-9b"})
        with pytest.raises(SW.Blocked):
            SW._step(s, j["job_id"], "propose#1", lambda op: SW._propose(s, j["job_id"], c, tmp_path, 1, op,
                     {"packet_ref": ref, "limits": {"in": 4096, "out": 2048}}, "fixture"))
        failed = s.get(SW.JOB + j["job_id"])
        assert failed["steps"]["propose#1"]["state"] == "FAILED_RETRYABLE"
        p = SW._episode(s, failed, c, "FAILED")["provenance"]
        assert p["requested_models"] == ["ornith-1.0-9b"] and p["provider_reported_models"] == []
        assert p["model"] == "unknown (no provider-reported model identity)"
    finally:
        s.close()


def test_source_call_returns_exact_request_model_from_loopback_fixture(tmp_path):
    from test_source_workflow import MODEL, Stub
    stub = Stub(['{"edits":[]}'])
    try:
        result = M.source_call(tmp_path / "store", tmp_path / "model", [{"role": "user", "content": "fixture"}],
                               "provenance-fixture", 1, out_limit=32, timeout_s=5, stub_endpoint=stub.url)
        assert result["requested_model"] == result["response_model"] == MODEL
        assert stub.calls == 1
    finally:
        stub.close()


def test_interrupted_reply_recovers_identity_from_matching_saved_request(tmp_path):
    s = Store(tmp_path / "store")
    try:
        messages = [{"role": "user", "content": "original packet"}]
        ref = s.put_artifact({"messages": messages})
        (tmp_path / "model").mkdir()
        data = {"model": "ornith-1.0-9b", "id": "recovered-1", "choices": [{"message": {"content": '{"edits":[]}'}, "finish_reason": "stop"}]}
        row = {"status": "ok", "request_body": json.dumps({"model": "ornith-1.0-9b", "messages": messages}), "response_text": json.dumps(data)}
        (tmp_path / "model/model_calls.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
        r = SW._recover_reply(s, tmp_path, {"packet_ref": ref})
        assert r["requested_model"] == r["response_model"] == "ornith-1.0-9b"
        assert r["provider_request_id"] == "recovered-1"
    finally:
        s.close()


def test_capture_preserves_already_stored_episode_verbatim(tmp_path, monkeypatch):
    j, c = records()
    old = {"job_id": j["job_id"], "provenance": {"model": "historical immutable value"}}
    s = Store(tmp_path / "store")
    try:
        j.update(state="DELIVERED", outcome="VERIFIED")
        j["contract_ref"] = s.put_artifact(c)
        s.set(SW.JOB + j["job_id"], j)
        s.set(SW.EPI + j["job_id"], old)
        monkeypatch.setattr(SW, "_lazy", lambda name: None)
        assert SW.capture(s, j["job_id"]) == old
        assert s.get(SW.EPI + j["job_id"]) == old
    finally:
        s.close()


def test_repeated_failure_preserves_already_stored_episode_verbatim(tmp_path, monkeypatch):
    j, c = records()
    j.update(state="FAILED", history=[{"state": "FAILED"}])
    old = {"job_id": j["job_id"] + "!FAILED:1", "provenance": {"model": "historical immutable value"}}
    s = Store(tmp_path / "store")
    try:
        j["contract_ref"] = s.put_artifact(c)
        s.set(SW.JOB + j["job_id"], j)
        s.set(SW.EPI + old["job_id"], old)
        monkeypatch.setattr(SW, "_lazy", lambda name: None)
        SW._learn_failure(s, j)
        assert s.get(SW.EPI + old["job_id"]) == old
        assert s.get(SW.JOB + j["job_id"])["episode"] == old
    finally:
        s.close()
