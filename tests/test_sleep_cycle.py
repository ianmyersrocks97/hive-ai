"""Light/deep sleep (hive.sleep_cycle) and OBS yielding. Real store, no model."""
import os
import subprocess
import sys
import textwrap
import time

import pytest

from hive import learning_memory as LM
from hive import maintenance as MT
from hive import sleep_cycle as SC
from hive import supervisor as SV
from hive.memory_store import MemoryStore
from hive.storage import Store

NEVER = lambda: False


def sleep(s, ranking):
    return {"light": SC.light_sleep(s, ranking, NEVER), "deep": SC.deep_sleep(s, NEVER)}


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "s")
    yield s
    s.close()


def fail(s, n, sig="WRONG_OUTPUT:cap.a:bad", **meta):
    value = {"job_id": f"j-{n}", "outcome": "FAILED", "verified": False, "failed_step": {"capability": "cap.a", "failure_class": "WRONG_OUTPUT", "signature": sig}}
    MemoryStore(s).store_verified(key=f"episode:j-{n}", value=value, source="supervisor", verified=False, metadata={"kind": "failure_history", **meta})
    return {"job_id": f"j-{n}", "outcome": "FAILED", "signature": sig}


def notes(s, n, value="tool timed out", ttl=3600, **meta):
    for i in range(n):
        MemoryStore(s).store_unverified_scratch(key=f"obs/{value[:4]}/{ttl}/{i}", value=value, source="recorder", ttl_seconds=ttl, metadata=meta)


def test_full_sleep_prunes_duplicates_and_keeps_everything_else(store):
    notes(store, 50)
    notes(store, 1, ttl=9000)                      # the same note, living longer: this is the one that stays
    notes(store, 2, value="keep both", protected=True)
    mem = MemoryStore(store)
    mem.store_verified(key="fact", value="tool timed out", source="recorder", ttl_seconds=3600)
    for i in range(2):                             # unverified, identical, but not expiring: an owner's feedback is never scratch
        mem.store_verified(key=f"feedback/{i}", value="no", source="operator", verified=False)
    eps = [fail(store, n) for n in range(5)]
    out = sleep(store, MT.rank(store, eps))
    assert out["light"] == {"merged": 50, "expired": 0, "orders": 1}
    assert out["deep"] == {"learned": 1, "seen": 5, "refused": 0}
    assert mem.get("obs/tool/9000/0") and mem.get_verified("fact")
    assert all(mem.get(k) for k in ("feedback/0", "feedback/1", "obs/keep/3600/0", "obs/keep/3600/1", "episode:j-0", "episode:j-4"))
    (row,) = SC._rows(store, SC.ORDER)
    order = store.get(row["key"])
    assert order["frequency"] == 5 and len(order["evidence"]) == 5 and order["max_tokens"] == 4096 and order["state"] == "PROPOSED"
    (known,) = LM.DeltaMemory(store).records()
    assert known["origin"] == "observed" and known["statement"] == eps[0]["signature"] and LM.DeltaMemory(store).verify()["ok"]
    again = sleep(store, MT.rank(store, eps))
    assert again == {"light": {"merged": 0, "expired": 0, "orders": 0}, "deep": {"learned": 0, "seen": 0, "refused": 0}}


def test_expired_scratch_goes(store):
    notes(store, 1)
    assert SC.light_sleep(store, [], NEVER, now=time.time() + 7200)["expired"] == 1
    assert MemoryStore(store).get("obs/tool/3600/0") is None


def test_synthetic_and_malformed_failures_never_become_memory(store):
    fail(store, 1, synthetic=True)
    fail(store, 2, sig="")
    assert SC.deep_sleep(store, NEVER) == {"learned": 0, "seen": 0, "refused": 2}
    assert LM.DeltaMemory(store).records(include_synthetic=True) == []
    assert {store.get(r["key"])["refused"] for r in SC._rows(store, SC.DONE)} == {"synthetic", "malformed"}


def test_entries_without_an_indexed_kind_and_owner_verdicts_count(store):
    fail(store, 1)
    old = store.get("memory:episode:j-1")
    del old["kind"]                                # how the live store's December entries look
    store.set("memory:episode:j-1", old)
    value = dict(MemoryStore(store).get("episode:j-1")["value"], job_id="fb-1", failed_step={"capability": "cap.a", "failure_class": "OPERATOR", "signature": "OPERATOR:cap.a:wrong"})
    MemoryStore(store).store_verified(key="episode:fb-1", value=value, source="operator", verified=False, metadata={"kind": "operator_feedback"})
    assert SC.deep_sleep(store, NEVER) == {"learned": 2, "seen": 2, "refused": 0}


def test_yields_between_steps_and_resumes(store):
    notes(store, 10)
    calls = []
    assert SC.light_sleep(store, [], lambda: calls.append(1) or len(calls) > 4) == {"yielded": True}
    left = len(SC._rows(store, "memory:obs/"))
    assert left == 6
    assert SC.light_sleep(store, [], NEVER)["merged"] == left - 1


@pytest.mark.parametrize("steps", [3, 52])         # killed while pruning, and killed between deep-sleep failures
def test_killed_process_resumes(store, steps):
    notes(store, 50)
    for n in range(5):
        fail(store, n, sig=f"WRONG_OUTPUT:cap.a:kind {'abcde'[n]}")
    child = textwrap.dedent(f"""
        import os
        from hive import sleep_cycle as SC
        from hive.storage import Store
        n = [0]
        def waiting():
            n[0] += 1
            if n[0] > {steps}: os._exit(9)
            return False
        s = Store({str(store.root)!r})
        SC.light_sleep(s, [], waiting); SC.deep_sleep(s, waiting)""")
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(sys.path))
    assert subprocess.run([sys.executable, "-c", child], env=env, timeout=60).returncode == 9
    done = len(SC._rows(store, SC.DONE))
    assert done == (0 if steps == 3 else 2)
    before = 50 - len(SC._rows(store, "memory:obs/"))
    assert before == min(steps, 49)
    out = sleep(store, [])
    assert out["light"]["merged"] == 49 - before and out["deep"]["seen"] == 5 - done
    memory = LM.DeltaMemory(store)
    assert len(memory.records()) == 5 and memory.verify()["ok"]


def test_guardrail_drafts_are_appended_once_and_ticks_survive(store):
    fail(store, 1, sig="WRONG:cap.a:bad\n- [x] **sneaky** <b>")
    SC.deep_sleep(store, NEVER)
    assert SC.rules(store, NEVER) == {"drafted": 1}
    path = store.root / "staging" / "Pending_Guardrails.md"
    text = path.read_text(encoding="utf-8")
    assert text.count("- [ ]") == 1 and "[x]" not in text and "<b>" not in text
    path.write_text(text.replace("- [ ]", "- [x]"), encoding="utf-8")
    assert SC.rules(store, NEVER) == {"drafted": 0}
    fail(store, 2, sig="WRONG:cap.b:other")
    SC.deep_sleep(store, NEVER)
    SC.rules(store, NEVER)
    text = path.read_text(encoding="utf-8")
    assert text.count("- [x]") == 1 and text.count("- [ ]") == 1


def test_obs_holds_background_work(tmp_path, monkeypatch):
    monkeypatch.setattr(SV, "_obs_active", lambda: True)
    sv = SV.Supervisor(tmp_path / "s")
    monkeypatch.setattr(sv, "maintenance_due", lambda: True)
    monkeypatch.setattr(sv, "maintenance", lambda: pytest.fail("ran during OBS"))
    assert sv.step() == "idle" and sv._background_waiting() and not sv._queue_waiting()
    sv.close()
    assert "OBS" in SV.idle(tmp_path / "s")["why"]


def test_obs_that_cannot_be_checked_counts_as_open(monkeypatch):
    from hive import local_profile as LP
    monkeypatch.undo()                             # the real seam, not conftest's
    monkeypatch.setattr(LP, "obs_running", lambda: 1 / 0)
    assert SV._obs_active() is True


def test_obsidian_staging_mirror_opt_in_and_idle_config_override(store, tmp_path, monkeypatch):
    import json
    from hive import idle_jobs as IJ

    # Shipped default stays disabled; HIVE_IDLE_JOBS_CONFIG points to an owner manifest whose
    # runtime "enabled": false flip is immediately authoritative for switched_off().
    monkeypatch.delenv("HIVE_IDLE_JOBS_CONFIG", raising=False)
    assert IJ.load()["enabled"] is False
    override_cfg = IJ.load()
    override_cfg["enabled"] = True
    cfg_path = tmp_path / "owner_idle_jobs.json"
    cfg_path.write_text(json.dumps(override_cfg), encoding="utf-8")
    monkeypatch.setenv("HIVE_IDLE_JOBS_CONFIG", str(cfg_path))
    assert IJ.load()["enabled"] is True
    assert IJ.load()["staging_root"] is None
    override_cfg["enabled"] = False
    cfg_path.write_text(json.dumps(override_cfg), encoding="utf-8")
    assert IJ.load()["enabled"] is False

    # Mirroring is explicit (post-verification) and never leaks from draft() mid-cycle.
    obs_dir = tmp_path / "obsidian_staging"
    monkeypatch.setenv("HIVE_OBSIDIAN_STAGING", str(obs_dir))
    fail(store, 1, sig="WRONG:cap.obs:mirror")
    SC.deep_sleep(store, NEVER)
    assert SC.rules(store, NEVER) == {"drafted": 1}
    SC.briefing(store)
    assert not (obs_dir / "Pending_Guardrails.md").exists()  # draft() did not leak before verification

    written = SC.mirror_staging(store)
    assert len(written) == 2
    pg = obs_dir / "Pending_Guardrails.md"
    mb = obs_dir / "HIVE_Morning_Briefing.md"
    assert pg.is_file() and mb.is_file()
    assert "cap.obs" in pg.read_text(encoding="utf-8")
    assert "# Morning briefing" in mb.read_text(encoding="utf-8")

    # Owner ticks (- [x]) AND owner deletions in Obsidian Pending_Guardrails.md survive subsequent mirrors.
    pg.write_text("# Pending Guardrails\n\nOwner deleted the first draft.\n", encoding="utf-8")
    fail(store, 2, sig="WRONG:cap.obs2:second")
    SC.deep_sleep(store, NEVER)
    assert SC.rules(store, NEVER) == {"drafted": 1}
    SC.mirror_staging(store)
    merged = pg.read_text(encoding="utf-8")
    assert "cap.obs:" not in merged  # deleted first draft was NOT resurrected
    assert "cap.obs2" in merged and merged.count("- [ ]") == 1

    # Disposable hive-cycle-* stores stay pinned to private staging and are refused by mirror_staging.
    disposable = Store(tmp_path / "hive-cycle-temp")
    try:
        assert SC._staging(disposable) == disposable.root / "staging"
        fail(disposable, 1, sig="WRONG:cap.disp:leak")
        SC.deep_sleep(disposable, NEVER)
        SC.rules(disposable, NEVER)
        assert SC.mirror_staging(disposable, tmp_path / "obs_disp") == []
        assert not (tmp_path / "obs_disp").exists()
    finally:
        disposable.close()


def test_mirror_staging_aborts_on_concurrent_delete_and_create(tmp_path, monkeypatch):
    store = Store(tmp_path / "hive_conc")
    obs = tmp_path / "obs_conc"
    obs.mkdir()
    try:
        fail(store, 1, sig="WRONG:cap.conc:a")
        SC.deep_sleep(store, NEVER)
        SC.rules(store, NEVER)
        pg = obs / "Pending_Guardrails.md"
        pg.write_text("# Pending\n\nowner-initial\n", encoding="utf-8")

        orig_merge = SC._merge_guardrail_markdown

        def _delete_during_merge(s, existing, incoming):
            pg.unlink()
            return orig_merge(s, existing, incoming)

        monkeypatch.setattr(SC, "_merge_guardrail_markdown", _delete_during_merge)
        written = SC.mirror_staging(store, obs)
        assert str(pg) not in written
        assert not pg.exists()  # concurrent deletion must not be resurrected

        # Now start absent and create owner file mid-merge -> must not overwrite it.
        def _create_during_merge(s, existing, incoming):
            pg.write_text("owner-created-concurrently\n", encoding="utf-8")
            return orig_merge(s, existing, incoming)

        monkeypatch.setattr(SC, "_merge_guardrail_markdown", _create_during_merge)
        written2 = SC.mirror_staging(store, obs)
        assert str(pg) not in written2
        assert pg.read_text(encoding="utf-8") == "owner-created-concurrently\n"

        # H3: owner edit/creation during os.fsync(tmp) must NOT be overwritten for either file.
        import os as _os

        pg.write_text("# Pending\n\nowner-before-fsync\n", encoding="utf-8")
        mb = obs / "HIVE_Morning_Briefing.md"
        if mb.exists():
            mb.unlink()
        staging = SC._staging(store)
        (staging / "Morning_Briefing.md").write_text("# Briefing\n\ngenerated\n", encoding="utf-8")
        orig_fsync = _os.fsync
        fired = {"pg": False, "mb": False}

        def _race_during_fsync(fd):
            orig_fsync(fd)
            if not fired["pg"]:
                fired["pg"] = True
                pg.write_text("owner-saved-during-fsync\n", encoding="utf-8")
            elif not fired["mb"]:
                fired["mb"] = True
                mb.write_text("owner-briefing-created-during-fsync\n", encoding="utf-8")

        monkeypatch.setattr(SC, "_merge_guardrail_markdown", orig_merge)
        monkeypatch.setattr(SC.os, "fsync", _race_during_fsync)
        written3 = SC.mirror_staging(store, obs)
        assert str(pg) not in written3
        assert str(mb) not in written3
        assert pg.read_text(encoding="utf-8") == "owner-saved-during-fsync\n"
        assert mb.read_text(encoding="utf-8") == "owner-briefing-created-during-fsync\n"
    finally:
        store.close()
