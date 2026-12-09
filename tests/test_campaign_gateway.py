"""Offline integration checks; no live model endpoint or real campaign store."""
import json
from contextlib import closing

import pytest

from hive import compositions as C, m2_model as M, resource_leases as RL, work_orders as W
from hive.storage import Store


@pytest.fixture
def campaign(tmp_path, monkeypatch):
    monkeypatch.delenv("HIVE_RESOURCE_FIXTURE", raising=False)
    root = tmp_path / "canonical"
    Store(root).close()
    cfg = json.loads(RL.AMEND_FILE.read_text(encoding="utf-8"))
    cfg["accounting"]["canonical_store"] = str(root)
    resource = tmp_path / "resources.json"
    resource.write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.setattr(RL, "AMEND_FILE", resource)
    envelope = tmp_path / "campaign.json"
    envelope.write_text(json.dumps({"limits": {"processed_input_tokens": 100000, "output_tokens": 20000},
                                   "operating_window": {"end": "2999-01-01T00:00:00Z"}}), encoding="utf-8")
    RL.migrate(campaign_file=envelope)
    limits = tmp_path / "limits.json"
    limits.write_text(json.dumps({"t0": "2026-11-28T07:48:24Z", "total": 1, "day_caps": [1],
                                 "ledger": str(tmp_path / "attempts.jsonl")}), encoding="utf-8")
    monkeypatch.setenv("HIVE_CAMPAIGN_LIMITS", str(limits))
    M.init_attempts()
    return root


def test_local_attempt_exemption_keeps_every_count_and_hash_chain(campaign):
    first_day = M.campaign_limits()["_t0"] + 1
    M.reserve_attempt("local", now=first_day, local=True)
    ledger_path = M.campaign_limits()["_path"]
    original = ledger_path.read_bytes()
    with pytest.raises(M.Refused, match="cap 1"):
        M.reserve_attempt("local", now=first_day, local=True)
    RL.authorize_campaign(campaign, "unlimited-local", "explicit offline test")
    for _ in range(12):
        ledger, aid = M.reserve_attempt("local", now=first_day + 20 * 86400, local=True)
        M.outcome_attempt(ledger, aid, "offline-accounting-only")
    assert ledger_path.read_bytes().startswith(original)
    assert M.campaign_attempts()["used"] == 13
    assert M.campaign_attempts()["intact"] is True
    rows = M._attempt_rows(ledger_path)
    assert [r["seq"] for r in rows] == list(range(len(rows)))
    reserves = [r for r in rows if r["kind"] == "reserve"]
    assert all(r["campaign_authorization_id"] == "unlimited-local" for r in reserves[1:])
    with ledger_path.open("a", encoding="utf-8") as stream:
        stream.write('{"kind":"reserve"}\n')
    with pytest.raises(M.Refused, match="campaign attempt ledger unavailable"):
        M.reserve_attempt("local", local=True)


def test_hosted_and_fixture_attempts_keep_the_old_caps(campaign, tmp_path, monkeypatch):
    RL.authorize_campaign(campaign, "real-local", "explicit offline test")
    M.reserve_attempt("hosted", now=M.campaign_limits()["_t0"] + 1, local=False)
    with pytest.raises(M.Refused, match="cap 1"):
        M.reserve_attempt("hosted", local=False)
    monkeypatch.setenv("HIVE_RESOURCE_FIXTURE", "1")
    RL.authorize_campaign(tmp_path / "fixture", "fixture-only", "offline fixture", fixture=True)
    assert M._local_campaign_authorization() is None
    with pytest.raises(M.Refused, match="cap 1"):
        M.reserve_attempt("local", local=True)


@pytest.mark.parametrize("hosted,stub,exempt", [(False, False, True), (True, False, False), (False, True, False)])
def test_model_aggregate_exemption_is_local_and_nonfixture(campaign, hosted, stub, exempt):
    RL.authorize_campaign(campaign, "model-cap", "explicit offline test")
    model = M.Model.__new__(M.Model)
    model.hosted, model.stub = hosted, stub
    model.pol = {"max_model_calls": 1, "max_tokens_total": 1}
    model.totals = lambda: {"calls": 20, "tokens": 100000}
    if exempt:
        model._cap()
    else:
        with pytest.raises(M.CapReached):
            model._cap()


def make_composition(root, tmp_path, monkeypatch, limits=None):
    source = tmp_path / "input"
    source.mkdir()
    (source / "index.html").write_text("<p>offline checker fixture</p>", encoding="utf-8")
    composition = {"mode": "local"}
    if limits is not None:
        composition["limits"] = limits
    job = W.submit(root, {"goal": "Inspect the authorized source", "input": str(source),
                          "steps": [{"capability": "site.audit"}], "composition": composition})
    calls = []
    def simulated(*args, **kwargs):
        calls.append(args[3])
        return {"status": "ok", "content": '{"verdict":"complete"}',
                "usage": {"prompt_tokens": 4096, "completion_tokens": 1024},
                "active_s": .01, "lease": "offline-simulation"}
    monkeypatch.setattr(M, "source_call", simulated)
    return job["job_id"], calls


def test_composition_defaults_allow_more_than_old_calls_and_tokens(campaign, tmp_path, monkeypatch):
    RL.authorize_campaign(campaign, "composition", "explicit offline test")
    jid, calls = make_composition(campaign, tmp_path, monkeypatch)
    with closing(Store(campaign)) as store:
        for n in range(12):
            assert C._call(store, jid, f"checker-{n}", "checker", {}) == {"verdict": "complete"}
        usage = store.get(W.JOB + jid)["composition"]["usage"]
        assert usage["model_calls"] == 12 and usage["tokens"] == 61440
    assert len(calls) == 12


@pytest.mark.parametrize("limits", [{"model_calls": 1}, {"tokens": 6000}])
def test_explicit_composition_limits_still_apply(campaign, tmp_path, monkeypatch, limits):
    RL.authorize_campaign(campaign, "explicit-cap", "explicit offline test")
    jid, calls = make_composition(campaign, tmp_path, monkeypatch, limits)
    with closing(Store(campaign)) as store:
        C._call(store, jid, "first", "checker", {})
        with pytest.raises(RuntimeError, match="allowance exhausted"):
            C._call(store, jid, "second", "checker", {})
    assert len(calls) == 1


def test_composition_context_and_stop_still_apply(campaign, tmp_path, monkeypatch):
    RL.authorize_campaign(campaign, "context", "explicit offline test")
    jid, calls = make_composition(campaign, tmp_path, monkeypatch)
    simulated = M.source_call
    options = []
    def capture(*args, **kwargs):
        options.append((args[5], kwargs))
        return simulated(*args, **kwargs)
    monkeypatch.setattr(M, "source_call", capture)
    with closing(Store(campaign)) as store:
        monkeypatch.setattr(M, "prompt_bound", lambda *a, **k: RL.ROLE_IN + 1)
        assert C._call(store, jid, "huge", "checker", {}) == {"verdict": "complete"}
        assert options[0][0] == RL.ROLE_IN + 1
        assert options[0][1]["resident_context"] is True
        (campaign / "STOP").write_text("operator stop", encoding="utf-8")
        with pytest.raises(RuntimeError, match="paused before model dispatch"):
            C._call(store, jid, "stopped", "checker", {})
    assert len(calls) == 1 and ":huge:" in calls[0]


def test_campaign_cli_records_and_closes_authority_in_existing_store(campaign, capsys):
    from hive import cli
    args = ["--store", str(campaign), "work"]
    with closing(Store(campaign)) as store:
        before = store.get(RL.USAGE)
    assert cli.main(args + ["authorize-campaign", "--authorization-id", "cli-test",
                            "--authority", "explicit offline test", "--planning-target-s", "14400"]) == 0
    record = json.loads(capsys.readouterr().out)
    assert record["authorization_id"] == "cli-test" and record["paid_api_spend"] == 0
    assert cli.main(args + ["close-campaign", "--authorization-id", "cli-test", "--reason", "offline check complete"]) == 0
    assert json.loads(capsys.readouterr().out)["authorization_id"] == "cli-test"
    assert RL.campaign_authorization(campaign) is None
    with closing(Store(campaign)) as store:
        assert store.get(RL.USAGE) == before


@pytest.mark.parametrize("explicit", [False, True])
def test_observed_truncation_grows_default_across_changed_decision_keys(campaign, tmp_path, monkeypatch, explicit):
    RL.authorize_campaign(campaign, "truncation", "explicit offline test")
    source = tmp_path / "input"
    source.mkdir()
    (source / "index.html").write_text("<p>fixture</p>")
    cfg = {"mode": "local", **({"reply_tokens": 1024} if explicit else {})}
    job = W.submit(campaign, {"goal": "Read the checked result", "input": str(source),
                             "steps": [{"capability": "site.audit"}], "composition": cfg})
    caps = []
    def reply(*args, **kwargs):
        caps.append(args[6])
        return {"status": "ok", "content": '{"verdict":' if len(caps) == 1 else '{"verdict":"complete"}',
                "finish": "length" if len(caps) == 1 else "stop", "usage": {"prompt_tokens": 100, "completion_tokens": 1024 if len(caps) == 1 else 20},
                "active_s": .01, "lease": "offline-simulation"}
    monkeypatch.setattr(M, "source_call", reply)
    with closing(Store(campaign)) as s:
        with pytest.raises(ValueError, match="receipt charged"):
            C._call(s, job["job_id"], "old-source-key", "checker", {})
        assert C._call(s, job["job_id"], "refreshed-source-key", "checker", {}) == {"verdict": "complete"}
        comp = s.get(W.JOB + job["job_id"])["composition"]
        assert comp["usage"]["model_calls"] == 2 and comp["usage"]["tokens"] == 1244
        assert comp["calls"]["old-source-key"]["state"] == "invalid_response"
    assert caps == [1024, 1024 if explicit else 2048]


def test_actual_campaign_default_does_not_impose_old_repair_count(campaign, tmp_path, monkeypatch):
    RL.authorize_campaign(campaign, "repairs", "explicit offline test")
    jid, _ = make_composition(campaign, tmp_path, monkeypatch)
    caps = []
    def reply(*args, **kwargs):
        caps.append(args[6])
        return {"status": "ok", "content": "{" if len(caps) < 4 else '{"verdict":"complete"}',
                "finish": "length" if len(caps) < 4 else "stop", "usage": {"prompt_tokens": 100, "completion_tokens": args[6]},
                "active_s": .01, "lease": "offline-simulation"}
    monkeypatch.setattr(M, "source_call", reply)
    with closing(Store(campaign)) as s:
        for _ in range(3):
            with pytest.raises(ValueError, match="receipt charged"):
                C._call(s, jid, "same-decision", "checker", {})
        assert C._call(s, jid, "same-decision", "checker", {}) == {"verdict": "complete"}
        assert s.get(W.JOB + jid)["composition"]["usage"]["model_calls"] == 4
    assert caps == [1024, 2048, 4096, 8192]


def test_actual_campaign_truncation_allowance_survives_refusal_history(campaign, tmp_path, monkeypatch):
    RL.authorize_campaign(campaign, "retry-history", "explicit offline test")
    jid, _ = make_composition(campaign, tmp_path, monkeypatch)
    caps = []
    def reply(*args, **kwargs):
        caps.append(args[6])
        return {"status": "ok", "content": "{" if len(caps) < 4 else '{"verdict":"complete"}',
                "finish": "length" if len(caps) == 1 else "stop",
                "usage": {"prompt_tokens": 100, "completion_tokens": args[6] if len(caps) == 1 else 10},
                "active_s": .01, "lease": "offline-simulation"}
    monkeypatch.setattr(M, "source_call", reply)
    with closing(Store(campaign)) as s:
        for key in ("same-decision", "same-decision", "same-decision"):
            with pytest.raises(ValueError, match="receipt charged"):
                C._call(s, jid, key, "checker", {})
        assert C._call(s, jid, "refreshed-source-key", "checker", {}) == {"verdict": "complete"}
        comp = s.get(W.JOB + jid)["composition"]
        assert len(comp["refusals"]) == 2
        assert comp["usage"]["model_calls"] == 4
    assert caps == [1024, 2048, 2048, 2048]
