"""Gate P1 driver (scripts/gate_p1.py) end to end with a fake runner and a fake boot time.

Nothing here kills a process the test did not spawn, reboots, or registers a service. The supervisor is a stub that moves the real work-order
records the way the engine does (RUNNING with a pid+token lease, then VERIFIED with an accepted artifact and a claim history). The real engine path
(real supervisor child, real kill, recovery, five VERIFIED) is rehearsed by build/build-path-20261208/lanes/L5-dryrun.py."""
import importlib.util
import io
import itertools
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from hive import run_ledger as RL
from hive import work_orders as W
from hive.storage import Store, _start_token

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("gate_p1", ROOT / "scripts" / "gate_p1.py")
G = importlib.util.module_from_spec(spec)
spec.loader.exec_module(G)


class Env:
    """A prepared gate store, a fake runner that records calls (and only ever ends the sleeper the test spawned), and a switchable fake boot time."""

    def __init__(self, tmp_path, dry_run=False):
        self.boot_now, self.calls, self.sleepers = "2026-12-08T09:00:00-08:00", [], []
        self.store = tmp_path / "s"
        self.gate = G.Gate(self.store, run=self.run, boot=lambda: self.boot_now, sleep=lambda s: None, clock=itertools.count().__next__)
        self.out = self.gate.prepare(dry_run=dry_run)
        self.tasks = self.gate.plan()["tasks"]

    def run(self, argv, **kw):
        self.calls.append(list(argv))
        if argv[0] == "taskkill":   # the fake runner "kills" by ending the one sleeper whose pid is named
            pid = int(argv[argv.index("/PID") + 1])
            for p in self.sleepers:
                if p.pid == pid:
                    p.kill(); p.wait()
        return subprocess.CompletedProcess(argv, 0, "", "")

    def sleeper(self):
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
        self.sleepers.append(p)
        return p, _start_token(p.pid)

    def edit(self, n, fn):
        jid = self.tasks[n - 1]["job_id"]
        s = Store(self.store)
        try:
            rec = s.get(W.JOB + jid)
            fn(rec)
            s.set(W.JOB + jid, rec)
        finally:
            s.close()

    def start(self, n, pid, token, generation=1):
        """Task n claimed by (pid, token) and executing its step."""
        lease = {"owner": f"o{pid}", "pid": pid, "token": token, "at": time.time(), "generation": generation}
        def f(r):
            r.update(state="RUNNING", lease=lease, generation=generation, steps=[{"capability": "gate-p1-task", "attempts": [{"state": "RUNNING", "body": True}]}])
            r["history"].append({"state": "RUNNING", "lease": dict(lease)})
        self.edit(n, f)
        s = Store(self.store); s.set("supervisor/instance", {"pid": pid, "token": token}); s.close()

    def finish(self, n, pid, token, answer=None, claim=True):
        art = self.store / "output" / f"t{n}.json"
        art.parent.mkdir(parents=True, exist_ok=True)
        art.write_text(json.dumps({"task": n, "answer": answer or G.answer(n)}), encoding="utf-8")
        lease = {"pid": pid, "token": token}
        def f(r):
            r.update(state="VERIFIED", generation=max(r.get("generation") or 0, 1), steps=[{"capability": "gate-p1-task", "attempts": [{"state": "ACCEPTED"}], "accepted": str(art)}])
            if claim:
                r["history"].append({"state": "RUNNING", "lease": lease})
        self.edit(n, f)

    def end_sleepers(self):
        for p in self.sleepers:
            if p.poll() is None:
                p.kill(); p.wait()


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("HIVE_RESOURCE_FIXTURE", "1")   # the live accounting store is never touched from a test
    e = Env(tmp_path)
    yield e
    e.end_sleepers()


def full_run(e, boot_after="2026-12-08T09:07:00-08:00", extra_touch=None, reclaim3=True):
    """Drive the whole gate: tasks 1-2 done, supervisor A killed during 3, supervisor B finishes 3, reboot during 4, supervisor C finishes 4-5."""
    a, ta = e.sleeper()
    e.finish(1, a.pid, ta); e.finish(2, a.pid, ta)
    e.start(3, a.pid, ta)
    kill = e.gate.kill_at(3, ack=True)
    b, tb = e.sleeper()
    e.finish(3, b.pid, tb, claim=reclaim3)
    e.start(4, b.pid, tb, generation=2)
    pre = e.gate.pre_reboot()
    if extra_touch:
        RL.record_intervention(e.store, *extra_touch)
    e.boot_now = boot_after
    c, tc = e.sleeper()
    e.finish(4, c.pid, tc); e.finish(5, c.pid, tc)
    return kill, pre, e.gate.post_reboot(wait_s=5)


def test_prepare_queues_five_tasks_with_known_answers_and_a_fixture_launcher(env, tmp_path):
    assert [t["n"] for t in env.tasks] == [1, 2, 3, 4, 5] and all(t["expected"] == "VERIFIED" and t["answer"] == G.answer(t["n"]) for t in env.tasks)
    assert {env.gate.job(n)["state"] for n in range(1, 6)} == {"QUEUED"}
    launcher = Path(env.out["launcher"]).read_text()
    assert str(env.store.resolve()) in launcher and "supervisor run" in launcher and "HIVE_RESOURCE_FIXTURE=1" in launcher   # live c5d accounting is never used
    assert "-AtStartup" in env.out["register"] and "HIVE-supervisor-gate-p1" in env.out["register"]
    order = lambda n: W.inspect(env.store, env.tasks[n - 1]["job_id"])["definition_ref"]  # noqa: E731
    args = {n: Store(env.store).read_artifact(order(n))["order"]["steps"][0]["args"] for n in range(1, 6)}
    assert "hold" in args[G.REBOOT_TASK] and not any("hold" in a for n, a in args.items() if n != G.REBOOT_TASK)
    with pytest.raises(SystemExit, match="fresh"):
        env.gate.prepare()   # a used store is refused
    quick = Env(tmp_path / "dry", dry_run=True)   # --dry-run: task 4 is a short task, no reboot hold
    assert "hold" not in Store(quick.store).read_artifact(W.inspect(quick.store, quick.tasks[3]["job_id"])["definition_ref"])["order"]["steps"][0]["args"]


def test_full_gate_with_fake_runner_and_fake_boot_time_passes_with_only_two_human_touches(env):
    kill, pre, rec = full_run(env)
    assert [c[0] for c in env.calls] == ["taskkill"]   # the driver ran nothing else: no shutdown, no restart
    assert env.calls[0][:3] == ["taskkill", "/F", "/PID"] and "/IM" not in env.calls[0] and env.calls[0][3] == str(kill["killed_pid"])
    assert pre["boot"] == "2026-12-08T09:00:00-08:00" and pre["command"].startswith("shutdown /r") and set(pre["leases"]) == {1, 2, 3, 4, 5}
    saved = json.loads((env.store / "gate_p1" / "pre_reboot.json").read_text())
    assert saved["boot"] == "2026-12-08T09:00:00-08:00" and saved["supervisor"]["pid"] == env.sleepers[1].pid and saved["task"] == 4
    assert rec["passed"] and all(rec["checks"].values()), rec["checks"]
    assert rec["boot_before"] != rec["boot_after"] and sorted(rec["interventions"]) == sorted([G.GATE_KILL, G.GATE_REBOOT])
    assert (env.store / "gate_p1" / "gate_p1_receipt.json").is_file() and [t["state"] for t in rec["tasks"]] == ["VERIFIED"] * 5
    assert [e["what"] for e in RL.interventions(env.store)].count(G.GATE_REBOOT) == 1


def test_kill_refuses_without_ack_and_for_a_pid_that_is_not_the_leasing_supervisor(env):
    a, ta = env.sleeper()
    env.start(3, a.pid, ta)
    with pytest.raises(SystemExit):
        env.gate.kill_at(3, ack=False)
    other, to = env.sleeper()
    s = Store(env.store); s.set("supervisor/instance", {"pid": other.pid, "token": to}); s.close()   # the instance record names a different process
    with pytest.raises(RuntimeError, match="kill refused"):
        env.gate.kill_at(3, ack=True)
    env.start(3, a.pid, "not-the-start-token")   # a lease whose start token does not match the live process is not "RUNNING": the driver waits, then gives up
    with pytest.raises(TimeoutError):
        env.gate.kill_at(3, ack=True, timeout_s=3)
    assert env.calls == [] and a.poll() is None and other.poll() is None   # nothing was killed
    with pytest.raises(TimeoutError):   # task 2 never runs: the driver waits, then gives up, and kills nothing
        env.gate.kill_at(2, ack=True, timeout_s=3)


@pytest.mark.parametrize("what", ["boot_unchanged", "extra_human_touch", "killed_task_never_resumed", "wrong_answer"])
def test_post_reboot_fails_each_way_the_gate_can_be_cheated(env, what):
    if what == "wrong_answer":
        a, ta = env.sleeper()
        for n in (1, 2, 3, 5):
            env.finish(n, a.pid, ta)
        env.start(3, a.pid, ta); env.gate.kill_at(3, ack=True)
        b, tb = env.sleeper(); env.finish(3, b.pid, tb)
        env.start(4, b.pid, tb, generation=2); env.gate.pre_reboot(); env.boot_now = "later"
        env.finish(4, b.pid, tb, answer="0" * 16)
        rec = env.gate.post_reboot(wait_s=5)
        assert not rec["passed"] and not rec["checks"]["all_five_correct_verdict"]
        return
    kw = {"boot_unchanged": {"boot_after": "2026-12-08T09:00:00-08:00"}, "extra_human_touch": {"extra_touch": ("manual restart", "someone ran the supervisor by hand")},
          "killed_task_never_resumed": {"reclaim3": False}}[what]
    _, _, rec = full_run(env, **kw)
    assert not rec["passed"]
    failed = {k for k, v in rec["checks"].items() if not v}
    assert failed >= {"boot_unchanged": {"boot_time_changed"}, "extra_human_touch": {"only_human_actions_were_kill_and_reboot"},
                      "killed_task_never_resumed": {"killed_task_resumed_by_new_supervisor"}}[what]


def test_dry_run_plan_passes_with_only_the_kill_and_no_reboot(tmp_path, monkeypatch):
    monkeypatch.setenv("HIVE_RESOURCE_FIXTURE", "1")
    e = Env(tmp_path, dry_run=True)
    try:
        a, ta = e.sleeper()
        for n in (1, 2, 4, 5):
            e.finish(n, a.pid, ta)
        e.start(3, a.pid, ta); e.gate.kill_at(3, ack=True)
        b, tb = e.sleeper(); e.finish(3, b.pid, tb)
        rec = e.gate.post_reboot(wait_s=5)
        assert rec["dry_run"] and rec["passed"] and rec["interventions"] == [G.GATE_KILL] and "boot_time_changed" not in rec["checks"]
    finally:
        e.end_sleepers()


def run_adapter(mode, packet, monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(packet)))
    monkeypatch.setattr(G.time, "sleep", lambda s: None)
    G.adapter(mode)
    return capsys.readouterr().out


def test_adapters_write_the_answer_then_hold_until_the_boot_time_changes_and_verifier_recomputes(tmp_path, monkeypatch, capsys):
    art, receipt = tmp_path / "result.json", tmp_path / "pre_reboot.json"
    pkt = {"artifact": str(art), "args": {"n": 4, "sleep_s": 1, "hold": str(receipt)}}
    receipt.write_text(json.dumps({"boot": "A"}))
    monkeypatch.setattr(G, "boot_time", lambda: "B")
    assert json.loads(run_adapter("run", pkt, monkeypatch, capsys)) == {"ok": True}   # boot changed since the receipt: the hold ends at once
    assert json.loads(art.read_text()) == {"task": 4, "answer": G.answer(4)}
    assert json.loads(run_adapter("verify", pkt, monkeypatch, capsys))["ok"] is True
    art.write_text(json.dumps({"task": 4, "answer": "wrong"}))
    bad = json.loads(run_adapter("verify", pkt, monkeypatch, capsys))
    assert bad["ok"] is False and "not the expected answer" in bad["discrepancy"]
    ticks = []   # same boot as the receipt: it keeps holding (polls) until HOLD_S runs out, then just finishes
    monkeypatch.setattr(G, "boot_time", lambda: "A"); monkeypatch.setattr(G, "HOLD_S", 0.05)
    monkeypatch.setattr(G.time, "sleep", lambda s: ticks.append(s))
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(pkt)))
    G.adapter("run")
    assert ticks, "the hold polled for a reboot"
