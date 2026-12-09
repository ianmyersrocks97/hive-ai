"""P1-6 run ledger (27 fields, one row per finished task), P1-7 intervention log, P1-10 role cap logged. Docker-free, same fakes as test_supervisor."""
import types
from pathlib import Path

import pytest

from hive import experiment_compare as EC
from hive import operator_runtime as O
from hive import run_ledger as RL
from hive import supervisor as S
from hive.context_policy import ContextPolicy
from hive.storage import Store
from hive.task_packet import PacketItem, TaskPacketCompiler

ROOT = Path(__file__).resolve().parents[1]
GOOD = b"id,group,bytes\na.txt,docs,10\nb.png,img,2048\nc.md,docs,5\n"
GOAL = "Convert this to canonical JSON"


def _fake(src, text, checks, timeout=None, max_out=None, *, backend, operator_class):
    ns = {}
    exec(compile(src, "<genome>", "exec"), ns)
    return ns["apply"](text, checks)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("HIVE_STARTED_BY", "scheduler")  # automatic start: no intervention unless a test says otherwise
    monkeypatch.setattr(EC, "run_isolated", _fake)
    monkeypatch.setattr(S.shutil, "disk_usage", lambda path: types.SimpleNamespace(total=16 << 30, used=8 << 30, free=8 << 30))
    monkeypatch.setattr(RL, "_rp", lambda: None)  # no nvidia-smi in unit tests: vram stays null
    store = tmp_path / "s"
    s = Store(store); O.import_bundle(s); s.close()
    allowed = tmp_path / "allowed"; allowed.mkdir()
    (allowed / "one.csv").write_bytes(GOOD)
    return store, allowed


def submit(env):
    return S.submit(env[0], GOAL, ["one.csv"], env[1])["job_id"]


def run_all(store, limit=10):
    for _ in range(limit):
        if S.Supervisor(store).run(once=True) != "ran":
            return


def test_n_jobs_make_n_rows_with_all_27_fields(env):
    store, _ = env
    jids = [submit(env) for _ in range(3)]
    run_all(store)
    rows = RL.rows(store)
    assert sorted(r["task_id"] for r in rows) == sorted(jids)
    assert len(RL.FIELDS) == 27
    for r in rows:
        assert set(RL.FIELDS) <= set(r) and "extra" in r
        assert r["outcome"] == "COMPLETE" and r["family"] and r["start"] and r["end"]
        assert r["disk_before"] == r["disk_after"] == 8 << 30  # sampled free bytes
        assert r["vram_peak"] is None and r["run_type"] is None and r["builder_model"] is None  # unknown stays null
        assert r["interventions"] == 0 and r["retries"] == 0
    # idempotent: recovery over finished jobs and a repeated record call add nothing
    S.Supervisor(store).recover()
    s = Store(store)
    try:
        assert RL.record_terminal(s, S.get_job(s, jids[0])) is None
    finally:
        s.close()
    assert len(RL.rows(store)) == 3 and RL.show(store)["chain_ok"]


def test_failed_and_stopped_jobs_also_write_one_row(env, monkeypatch):
    store, _ = env
    stopped, failing = submit(env), submit(env)
    S.stop_job(store, stopped)
    monkeypatch.setattr(S, "execute_goal", lambda *a, **k: (_ for _ in ()).throw(ValueError("boom")))
    run_all(store)
    by = {r["task_id"]: r for r in RL.rows(store)}
    assert by[stopped]["outcome"] == "STOPPED" and by[failing]["outcome"] == "FAILED"
    assert "boom" in by[failing]["extra"]["reason"] and len(by) == 2
    assert by[stopped]["interventions"] == 1 and "stop job" in by[stopped]["intervention_reasons"][0]  # operator stop is a human touch on that task


def test_backfill_when_the_row_was_lost_before_recover(env):
    store, _ = env
    jid = submit(env)
    run_all(store)
    (Path(store) / RL.LEDGER).unlink()
    S.Supervisor(store).recover()
    assert [r["task_id"] for r in RL.rows(store)] == [jid]


def test_manual_start_is_an_intervention_watchdog_start_is_not(env, monkeypatch):
    store, _ = env
    monkeypatch.delenv("HIVE_STARTED_BY")
    S.Supervisor(store).run(once=True)
    assert [e["what"] for e in RL.interventions(store)] == ["manual restart"]
    monkeypatch.setenv("HIVE_STARTED_BY", "watchdog")
    S.Supervisor(store).run(once=True)
    assert len(RL.interventions(store)) == 1  # unchanged
    rec = RL._read(store, RL.RECOVERY)
    assert len(rec) == 1 and "watchdog" in rec[0]["what"]
    RL.intervene(store, "rebooted machine", "gate test", task_id="t9")
    assert [e["task"] for e in RL.interventions(store)] == [None, "t9"] and len(RL.interventions(store, "t9")) == 1


def test_manual_restart_during_a_task_counts_on_its_row(env, monkeypatch):
    store, _ = env
    monkeypatch.delenv("HIVE_STARTED_BY")  # the one supervisor start that runs this job is manual
    jid = submit(env)
    S.Supervisor(store).run(once=True)
    (row,) = RL.rows(store)
    assert row["task_id"] == jid and row["interventions"] == 1 and row["intervention_reasons"][0].startswith("manual restart")


def _roles_with_builder_cap(tmp_path, cap):
    text = (ROOT / "configs" / "roles.yaml").read_text(encoding="utf-8").replace("max_input_tokens: 24000", f"max_input_tokens: {cap}", 1)
    p = tmp_path / "roles.yaml"
    p.write_text(text, encoding="utf-8")
    return p


def test_compile_role_enforces_and_reports_cap_in_the_row(env, tmp_path):
    store, _ = env
    comp = TaskPacketCompiler(ContextPolicy(policy_path=ROOT / "configs" / "agent_context_policy.yaml", store_root=tmp_path / "ctx"),
                              roles_path=_roles_with_builder_cap(tmp_path, 40))
    memory = [PacketItem(id=f"m{i}", source="memory", content="x" * 80, tokens=15, relevance=0.9 - i / 100, verified=True, timestamp=float(i)) for i in range(5)]
    jid = submit(env)
    pkt = comp.compile(task_id=jid, user_input="do the thing", relevant_memory=memory, role="builder", ledger_store=store)
    assert pkt.hard_cap_tokens == 40 and pkt.role == "builder" and pkt.cap_source == "role"
    assert pkt.total_tokens <= 40 and pkt.dropped_count >= 3 and pkt.as_dict()["hard_cap_tokens"] == 40
    assert comp.compile(task_id="t", user_input="hi", role="builder", max_tokens=10).hard_cap_tokens == 10  # an explicit cap may only lower it
    assert comp.compile(task_id="t", user_input="hi", role="builder", max_tokens=9999).hard_cap_tokens == 40
    assert comp.compile(task_id="t", user_input="hi").cap_source == "policy"  # no role: unchanged behaviour
    with pytest.raises(ValueError):
        comp.compile(task_id="t", user_input="hi", role="nobody")
    run_all(store)
    (row,) = RL.rows(store)
    assert row["task_id"] == jid and row["extra"]["context_cap_tokens"] == 40 and row["extra"]["context_cap_role"] == "builder"
