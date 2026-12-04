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
def ready(lim):
    # Live-like calls use today's clock. Keep this temporary fixture's window
    # current; explicit fixed-day accounting tests build their own limits.
    path = lim / "limits.json"
    config = json.loads(path.read_text(encoding="utf-8"))
    config["t0"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    path.write_text(json.dumps(config), encoding="utf-8")
    M.init_attempts()  # the attempt ledger must be initialised once before any live call
    return lim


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


def test_development_profile_still_allows_hosted(tmp_path, patched, monkeypatch, ready):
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


def test_failed_dispatch_and_retries_count_and_stub_does_not(tmp_path, patched, monkeypatch, ready):
    monkeypatch.setenv("HIVE_RUNTIME_PROFILE", "development")
    srv = H.Hosted("e401")
    m = H.live_model(tmp_path, srv)
    r = m.call("propose", H.MSGS, 1)
    assert r["status"] == "transport_failure"
    a = M.campaign_attempts()
    assert a["used"] == r["attempts"] >= 1 and a["remaining"] == 256 - a["used"]
    rows = [json.loads(l) for l in (tmp_path / "attempts.jsonl").read_text().splitlines()]
    assert [x["kind"] for x in rows[:3]] == ["genesis", "reserve", "outcome"] and rows[2]["status"] == "HTTPError" and rows[2]["prev_sha256"]
    before = a["used"]
    stub = M.Model(tmp_path / "s", stub=True, endpoint=srv.url, pol=D.pol())
    stub.call("propose", H.MSGS, 1)
    assert M.campaign_attempts()["used"] == before


def last_spend_kind(model):
    return json.loads(model.ledger_path.read_text(encoding="utf-8").splitlines()[-1]).get("kind")


def test_total_and_day_caps_refuse(tmp_path, monkeypatch):
    monkeypatch.setenv("HIVE_CAMPAIGN_LIMITS", str(limits(tmp_path, total=5, day_caps=(2, 2, 2))))
    M.init_attempts()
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
    M.init_attempts()
    srv = H.Hosted()
    m = H.live_model(tmp_path, srv)
    with pytest.raises(M.Refused, match="cap 0"): m.call("propose", H.MSGS, 1)
    assert srv.seen == [] and last_spend_kind(m) == "release"


def test_two_processes_do_not_overspend(tmp_path, monkeypatch):
    lp = limits(tmp_path, total=7, day_caps=(100,))
    monkeypatch.setenv("HIVE_CAMPAIGN_LIMITS", str(lp))
    M.init_attempts()
    code = ("import sys; sys.path.insert(0, r'%s'); from hive import m2_model as M\n"
            "n = 0\nfor _ in range(6):\n    try: M.reserve_attempt('m', now=%d + 5); n += 1\n    except M.Refused: pass\nprint(n)" % (ROOT / "src", T0_S))
    env = dict(os.environ, HIVE_CAMPAIGN_LIMITS=str(lp), PYTHONPATH=str(ROOT / "src"))
    ps = [subprocess.Popen([sys.executable, "-c", code], env=env, stdout=subprocess.PIPE, text=True) for _ in range(3)]
    won = sum(int(p.communicate(timeout=120)[0]) for p in ps)
    assert won == 7
    rows = (tmp_path / "attempts.jsonl").read_text().splitlines()
    assert len(rows) == 8 and [json.loads(r)["seq"] for r in rows] == list(range(8))  # chain intact, no lost or duplicate line


def test_cli_campaign_attempts_is_read_only(lim, capsys, monkeypatch):
    from hive import cli
    assert cli.main(["campaign", "attempts", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["used"] == 0 and out["total"] == 256 and not (lim / "attempts.jsonl").exists()


# ---------------------------------------------------------------- WO-07: attempt-ledger integrity
@pytest.mark.parametrize("junk", ['[1, 2]\n', '"text"\n', '{"kind": "reserve", "id"'])
def test_non_object_line_or_torn_tail_is_refused_and_the_spend_reservation_released(tmp_path, patched, monkeypatch, ready, junk):
    srv = H.Hosted()
    m = H.live_model(tmp_path, srv)
    with (ready / "attempts.jsonl").open("a", encoding="utf-8", newline="\n") as f: f.write(junk)
    with pytest.raises(M.Refused): m.call("propose", H.MSGS, 1)
    assert srv.seen == [] and last_spend_kind(m) == "release"
    with pytest.raises(M.Refused): M.campaign_attempts()  # the read-only report refuses too, never an AttributeError


def test_deleted_truncated_or_rewound_ledger_refuses_instead_of_resetting_the_count(ready):
    now, p = T0_S + 5, ready / "attempts.jsonl"
    for _ in range(3): M.reserve_attempt("m", now=now)
    assert M.campaign_attempts()["used"] == 3 and M.campaign_attempts()["intact"]
    keep, head = p.read_bytes(), p.with_name(p.name + ".head").read_bytes()
    lines = keep.splitlines(keepends=True)
    p.write_bytes(b"".join(lines[:-1]))  # cut the last reservation off
    with pytest.raises(M.Refused, match="head mismatch|truncated"): M.reserve_attempt("m", now=now)
    p.unlink()  # deleted
    with pytest.raises(M.Refused, match="missing"): M.reserve_attempt("m", now=now)
    assert not p.exists()  # a refused call never recreates (resets) it
    p.write_bytes(keep); p.with_name(p.name + ".head").unlink()  # head file gone
    with pytest.raises(M.Refused, match="head file"): M.reserve_attempt("m", now=now)
    p.with_name(p.name + ".head").write_bytes(head)
    M.reserve_attempt("m", now=now)  # restored: counts on from 3
    assert M.campaign_attempts()["used"] == 4


def test_init_creates_the_ledger_once_and_never_resets_it(lim, capsys):
    from hive import cli
    assert not (lim / "attempts.jsonl").exists()
    assert cli.main(["campaign", "attempts", "--init", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["used"] == 0 and out["intact"] and (lim / "attempts.jsonl.head").exists()
    M.reserve_attempt("m", now=T0_S + 5)
    with pytest.raises(M.Refused, match="already exists"): M.init_attempts()
    assert cli.main(["campaign", "attempts", "--init"]) == 2  # a second --init is an error, the count is kept
    assert M.campaign_attempts()["used"] == 1


def test_adopt_migrates_an_existing_ledger_keeping_its_count(lim, capsys):
    from hive import cli
    from hive.usage_ledger import UsageLedger
    old = UsageLedger(lim / "attempts.jsonl", {})  # the pre-genesis format: reserve/outcome rows, no head file
    for i in range(3):
        old.append({"kind": "reserve", "id": f"a{i}", "day": 0, "ts": T0_S + i, "model": "m"})
    old.append({"kind": "outcome", "id": "a0", "status": "ok"})
    with pytest.raises(M.Refused): M.reserve_attempt("m", now=T0_S + 5)  # unmigrated: refused
    with pytest.raises(M.Refused, match="no head|already exists|--adopt"): M.init_attempts()
    assert cli.main(["campaign", "attempts", "--init", "--adopt", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["used"] == 3 and out["per_day"][0]["used"] == 3 and out["intact"]
    assert (lim / "attempts.jsonl.pre-genesis").exists()
    M.reserve_attempt("m", now=T0_S + 5)
    assert M.campaign_attempts()["used"] == 4
    with pytest.raises(M.Refused): M.init_attempts(adopt=True)  # nothing left to migrate
