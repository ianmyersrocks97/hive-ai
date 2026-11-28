"""WO-01: the local-runtime profile (hosted refused at the one client choke point) and the campaign attempt ledger (every live dispatch counts)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_p_hosted_backend as H  # noqa: E402  (stub server + approval helpers)
from hive import discovery as D, m2_model as M, model_choice as MC  # noqa: E402

T0 = "2026-11-28T07:48:24Z"
T0_S = 1795852104  # calendar.timegm of T0


def limits(tmp_path, total=256, day_caps=(48, 64, 64, 48, 32)):
    p = tmp_path / "limits.json"
    p.write_text(json.dumps({"t0": T0, "total": total, "day_caps": list(day_caps), "ledger": str(tmp_path / "attempts.jsonl")}), encoding="utf-8")
    return p


@pytest.fixture
def lim(tmp_path, monkeypatch):
    monkeypatch.setenv("HIVE_CAMPAIGN_LIMITS", str(limits(tmp_path)))
    return tmp_path


@pytest.fixture
def patched(monkeypatch):
    monkeypatch.setattr(M, "HOSTED_HOSTS", {"127.0.0.1": "NVIDIA_API_KEY"})
    monkeypatch.setattr(M, "HOSTED_SCHEMES", ("http", "https"))
    monkeypatch.setenv("NVIDIA_API_KEY", H.KEY)
    monkeypatch.setattr(M, "manifest_problems", lambda *a, **k: [])


def test_profile_reader_fails_closed(monkeypatch, tmp_path):
    monkeypatch.delenv("HIVE_RUNTIME_PROFILE", raising=False)
    assert M.runtime_profile() == "local-runtime"  # the shipped config
    for bad in (None, "garbage", '{"schema":"x","profile":"development"}', '{"schema":"hive-runtime-profile-v1","profile":"nope"}'):
        f = tmp_path / "p.json"
        if bad is None: f.unlink(missing_ok=True)
        else: f.write_text(bad, encoding="utf-8")
        monkeypatch.setattr(M, "RUNTIME_PROFILE", f)
        assert M.runtime_profile() == "local-runtime"
    monkeypatch.setenv("HIVE_RUNTIME_PROFILE", "development")
    assert M.runtime_profile() == "development"
    monkeypatch.setenv("HIVE_RUNTIME_PROFILE", "bogus")
    assert M.runtime_profile() == "local-runtime"


def test_hosted_refused_under_local_runtime_before_key_or_network(tmp_path, patched, monkeypatch, lim):
    srv = H.Hosted()
    monkeypatch.setenv("HIVE_RUNTIME_PROFILE", "local-runtime")
    monkeypatch.delenv("NVIDIA_API_KEY")  # a key read would raise a different Refused text
    with pytest.raises(M.Refused, match="local-runtime profile: hosted inference disabled"):
        H.live_model(tmp_path, srv)
    assert srv.seen == [] and not (tmp_path / "attempts.jsonl").exists()


def test_development_profile_still_allows_hosted(tmp_path, patched, monkeypatch, lim):
    srv = H.Hosted()
    monkeypatch.setenv("HIVE_RUNTIME_PROFILE", "development")
    r = H.live_model(tmp_path, srv).call("propose", H.MSGS, 1)
    assert r["status"] == "ok" and len(srv.posts()) == 1
    assert M.campaign_attempts()["used"] == 1  # a live hosted dispatch counts too


def test_auto_route_never_ranks_hosted_under_local_runtime(monkeypatch):
    monkeypatch.setenv("HIVE_RUNTIME_PROFILE", "development")
    assert any(e["hosted"] for e in MC.eligible())  # the real config does have approved hosted backends
    monkeypatch.setenv("HIVE_RUNTIME_PROFILE", "local-runtime")
    rej = []
    assert not any(e["hosted"] for e in MC.eligible(rejected=rej)) and any(r["reason"] == "hosted_disabled" for r in rej)


def test_failed_dispatch_and_retries_count_and_stub_does_not(tmp_path, patched, monkeypatch, lim):
    monkeypatch.setenv("HIVE_RUNTIME_PROFILE", "development")
    srv = H.Hosted("e401")
    m = H.live_model(tmp_path, srv)
    r = m.call("propose", H.MSGS, 1)
    assert r["status"] == "transport_failure"
    a = M.campaign_attempts()
    assert a["used"] == r["attempts"] >= 1 and a["remaining"] == 256 - a["used"]
    rows = [json.loads(l) for l in (tmp_path / "attempts.jsonl").read_text().splitlines()]
    assert [x["kind"] for x in rows[:2]] == ["reserve", "outcome"] and rows[1]["status"] == "HTTPError" and rows[1]["prev_sha256"]
    before = a["used"]
    stub = M.Model(tmp_path / "s", stub=True, endpoint=srv.url, pol=D.pol())
    stub.call("propose", H.MSGS, 1)
    assert M.campaign_attempts()["used"] == before


def test_total_and_day_caps_refuse(tmp_path, monkeypatch):
    monkeypatch.setenv("HIVE_CAMPAIGN_LIMITS", str(limits(tmp_path, total=5, day_caps=(2, 2, 2))))
    d0, d1 = T0_S + 10, T0_S + 86400 + 10
    M.reserve_attempt("m", now=d0); M.reserve_attempt("m", now=d0)
    with pytest.raises(M.Refused, match="day 0"): M.reserve_attempt("m", now=d0)
    M.reserve_attempt("m", now=d1); M.reserve_attempt("m", now=d1)
    M.reserve_attempt("m", now=T0_S + 2 * 86400 + 10)  # total 5
    with pytest.raises(M.Refused, match="cap 5"): M.reserve_attempt("m", now=T0_S + 2 * 86400 + 20)
    monkeypatch.setenv("HIVE_CAMPAIGN_LIMITS", str(limits(tmp_path, total=99, day_caps=(2, 2, 2))))
    with pytest.raises(M.Refused, match="day 3"): M.reserve_attempt("m", now=T0_S + 3 * 86400)  # past the last day
    a = M.campaign_attempts(now=d1)
    assert a["used"] == 5 and a["remaining"] == 94 and [x["used"] for x in a["per_day"]] == [2, 2, 1] and a["today"] == 1


def test_refused_attempt_releases_the_spend_reservation_and_sends_nothing(tmp_path, patched, monkeypatch):
    monkeypatch.setenv("HIVE_RUNTIME_PROFILE", "development")
    monkeypatch.setenv("HIVE_CAMPAIGN_LIMITS", str(limits(tmp_path, total=0)))
    srv = H.Hosted()
    with pytest.raises(M.Refused, match="cap 0"): H.live_model(tmp_path, srv).call("propose", H.MSGS, 1)
    assert srv.seen == []


def test_two_processes_do_not_overspend(tmp_path):
    lp = limits(tmp_path, total=7, day_caps=(100,))
    code = ("import sys; sys.path.insert(0, r'%s'); from hive import m2_model as M\n"
            "n = 0\nfor _ in range(6):\n    try: M.reserve_attempt('m', now=%d + 5); n += 1\n    except M.Refused: pass\nprint(n)" % (ROOT / "src", T0_S))
    env = dict(os.environ, HIVE_CAMPAIGN_LIMITS=str(lp), PYTHONPATH=str(ROOT / "src"))
    ps = [subprocess.Popen([sys.executable, "-c", code], env=env, stdout=subprocess.PIPE, text=True) for _ in range(3)]
    won = sum(int(p.communicate(timeout=120)[0]) for p in ps)
    assert won == 7
    rows = (tmp_path / "attempts.jsonl").read_text().splitlines()
    assert len(rows) == 7 and [json.loads(r)["seq"] for r in rows] == list(range(7))  # chain intact, no lost or duplicate line


def test_cli_campaign_attempts_is_read_only(lim, capsys, monkeypatch):
    from hive import cli
    assert cli.main(["campaign", "attempts", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["used"] == 0 and out["total"] == 256 and not (lim / "attempts.jsonl").exists()
