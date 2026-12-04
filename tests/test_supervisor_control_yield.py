"""Operator controls yield maintenance at safe unit boundaries, without preemption."""
import pytest

from hive import composition_maintenance as CM, maintenance as M, supervisor as S


def signal(sv, mode):
    if mode == "STOP":
        (sv.root / "STOP").write_text("operator hold", encoding="utf-8")
    else:
        # A separate connection models the operator CLI while a unit is running.
        S.control(sv.root, **{mode: True})


@pytest.mark.parametrize("mode", ["pause", "stop", "STOP"])
def test_control_callback_holds_without_consuming_request(tmp_path, monkeypatch, mode):
    sv = S.Supervisor(tmp_path / "store")
    try:
        signal(sv, mode)
        before = sv.s.get(S.CTL, {})
        monkeypatch.setattr(S, "_source", lambda: pytest.fail("control hold must short-circuit queue scans"))
        assert sv._queue_waiting() is True
        assert sv._queue_waiting() is True
        assert sv.s.get(S.CTL, {}) == before
        assert not sv.s.get(S.IDX, [])
    finally:
        sv.close()


@pytest.mark.parametrize("mode", ["pause", "stop", "STOP"])
@pytest.mark.parametrize("composition_result", [None, {"processed": 1}])
def test_control_during_unit_yields_before_next_unit_and_preserves_claims(tmp_path, monkeypatch, mode, composition_result):
    sv = S.Supervisor(tmp_path / "store")
    events = []
    queued = {"job_id": "j-waiting", "state": "QUEUED", "lease": {"generation": 0, "owner": None}}

    def first_unit(store, ctx):
        assert ctx["queue_waiting"]() is False
        events.append("first unit started")
        signal(sv, mode)
        # The atomic unit completes normally after the request; it is not killed.
        events.append("first unit finished")
        return composition_result

    monkeypatch.setattr(CM, "run_cycle", first_unit)
    monkeypatch.setattr(M, "run_cycle", lambda *a: pytest.fail("next maintenance unit started after operator hold"))
    try:
        sv.s.set(S.EPI, [{"job_id": f"done-{i}"} for i in range(S.EVERY_N)])
        assert sv.maintenance_due()
        sv._hold()
        rec = sv.maintenance()
        assert events == ["first unit started", "first unit finished"]
        assert rec["state"] == "YIELDED" and rec["result"]["yielded"] is True
        assert sv.s.get(S.MAINT)["n"] == 0 and sv.maintenance_due()
        if mode != "STOP":
            assert sv.s.get(S.CTL)[mode] is True
        else:
            assert (sv.root / "STOP").exists()

        sv.s.set(S.IDX, [queued["job_id"]])
        sv.s.set(S._key(queued["job_id"]), queued)
        assert sv.step() == ("stop" if mode == "stop" else "paused")
        assert sv.s.get(S._key(queued["job_id"])) == queued
        if mode == "stop":
            assert sv.s.get(S.CTL)["stop"] is False  # consumed only by the supervisor loop
    finally:
        sv.close()
