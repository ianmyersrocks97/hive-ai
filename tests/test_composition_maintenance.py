from types import SimpleNamespace

from hive import composition_maintenance as M
from hive import supervisor as S
from hive.storage import Store


def fixture(s, jid, manifest, calls=0):
    recipe = s.put_artifact({"mode": "replay"})
    definition = s.put_artifact({"order": {"input": manifest}, "input_manifest": [manifest],
                                 "registry": {"capabilities": {}}})
    job = {"job_id": jid, "state": "VERIFIED", "definition_ref": definition,
           "composition": {"family": "f", "episode_ref": "ep-" + jid,
                           "recipe_ref": recipe, "usage": {"model_calls": calls}},
           "steps": [{"attempts": [{}]}]}
    s.set("workorder/job/" + jid, job)
    s.set("workorder/jobs", s.get("workorder/jobs", []) + [jid])
    return job


def context(ok=True, queued=False):
    return {"clock": lambda: 100, "queue_waiting": lambda: queued,
            "resources": SimpleNamespace(eligible=lambda *a, **kw: (ok, "expired"))}


def test_housekeeping_keeps_artifacts_and_expires_cycles(tmp_path):
    s = Store(tmp_path)
    try:
        fixture(s, "a", "first")
        ref = s.put_artifact({"procedure": 1})
        s.set("composition/family/f", {"procedures": [ref, ref]})
        s.set("composition/cycles", {"c": {"status": "EVALUATING", "deadline": 99}})
        result = M.run_cycle(s, context())
        assert result["consolidated"] == 1 and result["expired"] == ["c"]
        assert s.read_artifact(ref) == {"procedure": 1}
        assert s.get("composition/family/f")["procedures"] == [ref]
        assert M.run_cycle(s, context()) is None
    finally:
        s.close()


def test_one_proposal_and_persistent_dedup(tmp_path, monkeypatch):
    s = Store(tmp_path)
    try:
        fixture(s, "a", "first", calls=1)
        fixture(s, "b", "second")
        calls = []
        monkeypatch.setattr(M.C, "improve", lambda *args: calls.append(args) or {"id": "c"})
        assert M.run_cycle(s, context())["improvement"] == "c"
        assert M.run_cycle(s, context()) is None
        assert len(calls) == 1
    finally:
        s.close()


def test_expired_gate_and_foreground_do_not_queue(tmp_path, monkeypatch):
    s = Store(tmp_path)
    try:
        fixture(s, "a", "first", calls=1)
        fixture(s, "b", "second")
        monkeypatch.setattr(M.C, "improve", lambda *args: (_ for _ in ()).throw(AssertionError("queued")))
        assert M.run_cycle(s, context(queued=True)) == {"yielded": True}
        assert M.run_cycle(s, context(ok=False))["blocked"] == "expired"
        assert not s.get(M.KEY)["attempts"]
    finally:
        s.close()


def test_cadence_counts_compositions_without_legacy_count_changes(tmp_path):
    sv = S.Supervisor(tmp_path, clock=lambda: 100)
    try:
        for i in range(S.EVERY_N):
            fixture(sv.s, str(i), str(i))
        assert sv.maintenance_due()
        assert sv.s.get(S.MAINT)["last_count"] == 0
        sv.s.set(S.MAINT, {"n": 1, "last_at": 100, "last_count": 0,
                            "last_composition_count": S.EVERY_N})
        assert not sv.maintenance_due()
    finally:
        sv.s.close()
