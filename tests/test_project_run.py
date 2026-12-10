"""project_run driver with a stub route (no model, no store lease): verdict from the test exit code, tests tamper detection, resume after a kill, cap parking."""
import json
import os
import stat
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import project_run as P  # noqa: E402
from hive import run_ledger as RLG  # noqa: E402
from hive import test_freeze as TF  # noqa: E402

RUN_ALL = """import glob, os, subprocess, sys
bad = 0
txt = open(os.path.join(sys.argv[1], 'index.html'), encoding='utf-8').read()
for f in sorted(glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), 't[0-9][0-9]_*.py'))):
    name = os.path.basename(f)[:-3]
    ok = ('MARK' + name[:3]) in txt
    print(('PASS ' if ok else 'FAIL ') + name); bad += not ok
sys.exit(1 if bad else 0)
"""


class Killed(BaseException):
    pass


@pytest.fixture
def packet(tmp_path):
    p = tmp_path / "packet"
    (p / "tests").mkdir(parents=True)
    (p / "screenshots").mkdir()
    (p / "spec.md").write_text("# spec\nbuild it\n", encoding="utf-8")
    (p / "assets.json").write_text("{}", encoding="utf-8")
    (p / "tests" / "run_all.py").write_text(RUN_ALL, encoding="utf-8")
    for n in ("t01_a", "t02_b"):
        (p / "tests" / (n + ".py")).write_text("# frozen\n", encoding="utf-8")
    (p / "packet.json").write_text(json.dumps({"test_freeze": {"manifest": TF.freeze(p / "tests")}}), encoding="utf-8")
    return p


def stub(contents, claim="all tests pass, done", side=None):
    """Route factory: call i sets build/index.html to contents[i] (None = no change). It always CLAIMS success."""
    calls = []

    def make(packet_text):
        def route(req, source_dir):
            i = len(calls)
            calls.append(packet_text)
            if side:
                side(i, Path(source_dir))
            cur = (Path(source_dir) / "build/index.html").read_text(encoding="utf-8")
            new = contents[min(i, len(contents) - 1)]
            ed = [{"file": "build/index.html", "find": cur, "replace": new}] if new is not None and new != cur else None
            return {"status": "OK" if ed else "NO_CHANGE", "edits": ed, "usage": {"coverage": "complete", "known_in": 10, "known_out": 5}, "final_text": claim, "diagnostics": []}
        return route
    make.calls = calls
    return make


def run(tmp_path, packet, factory, **kw):
    store = tmp_path / "store"
    return P.run_project("fake", "recreation", tmp_path / "run", packet, factory, store=store, log=lambda m: None, **kw), store


def test_verdict_is_test_exit_code_not_builder_claim(tmp_path, packet):
    f = stub([None])  # builder claims success every time but changes nothing
    st, store = run(tmp_path, packet, f, caps={"stall_iterations": 2})
    assert st["state"] == "parked" and st["best_passed"] == [] and st["last_verifier"]["exit_code"] != 0
    assert "done" in st["history"][0]["claim"]
    assert "t01_a" in f.calls[1] and "Failing: t01_a, t02_b" in f.calls[1]  # next packet carries the verifier result
    assert RLG.rows(store)[0]["outcome"] == "PARKED_STALL" and RLG.rows(store)[0]["verifier_model"] == "frozen-tests-exit-code"


def test_all_pass_ends_the_run(tmp_path, packet):
    st, store = run(tmp_path, packet, stub(["MARKt01 MARKt02"]))
    assert st["state"] == "passed" and st["best_passed"] == ["t01_a", "t02_b"] and RLG.rows(store)[0]["tests_passed"] == 2


def test_builder_edit_to_tests_fails_the_run(tmp_path, packet):
    def side(i, ws):
        t = ws / "tests" / "t01_a.py"
        os.chmod(t, stat.S_IWRITE)
        t.write_text("# weakened\n", encoding="utf-8")
    st, store = run(tmp_path, packet, stub(["MARKt01 MARKt02"], side=side))
    assert st["state"] == "failed" and st["history"][-1]["status"] == "TAMPERED"
    assert RLG.rows(store)[0]["outcome"] == "TAMPERED"


def test_resume_after_kill_continues_from_checkpoint(tmp_path, packet):
    def side(i, ws):
        if i == 1:
            raise Killed()  # the driver process dies inside iteration 2
    f = stub(["MARKt01", "x", "MARKt01 MARKt02"], side=side)
    with pytest.raises(Killed):
        run(tmp_path, packet, f)
    saved = json.loads((tmp_path / "run" / "state.json").read_text(encoding="utf-8"))
    assert saved["invocations"] == 2 and saved["in_flight"] == 2 and len(saved["history"]) == 1 and saved["best_passed"] == ["t01_a"]
    st, _ = run(tmp_path, packet, stub(["MARKt01 MARKt02"]))  # same command again
    assert st["state"] == "passed" and st["invocations"] == 3
    assert [h["status"] for h in st["history"]][:2] == ["OK", "INTERRUPTED"]


def test_cap_breach_parks_with_diagnosis(tmp_path, packet):
    st, store = run(tmp_path, packet, stub(["a", "b", "c", "d"]), caps={"invocations": 2, "stall_iterations": 99})
    d = json.loads((tmp_path / "run" / "diagnosis.json").read_text(encoding="utf-8"))
    assert st["state"] == "parked" and st["invocations"] == 2
    assert d["schema"] == P.SCHEMA and d["limit"] == "invocations" and d["measured"] == 2 and d["allowed"] == 2 and d["suggested_next_step"]
    row = RLG.rows(store)[0]
    assert row["outcome"] == "PARKED_INVOCATIONS" and row["retries"] == 2 and row["tests_total"] == 2 and row["paid_cost"] == 0


def test_regression_restores_best_build_and_prompt_has_no_spec(tmp_path, packet):
    seen = []
    f = stub(["MARKt01", "broken", "MARKt01 MARKt02"], side=lambda i, ws: seen.append((ws / "build/index.html").read_text(encoding="utf-8")))
    st, _ = run(tmp_path, packet, f, caps={"stall_iterations": 5})
    assert seen[:3] == ["", "MARKt01", "MARKt01"]  # iteration 2 broke it (0 tests); iteration 3 starts from the restored best build
    assert st["state"] == "passed" and st["history"][1]["restored_best"] and st["history"][1]["passed"] == []
    assert "# spec\nbuild it\n" not in f.calls[0] and "spec.md" in f.calls[0]  # spec is read from the workspace by relative path, so the packet stays inline (no .hive/task.md, no absolute path)
    assert "Still empty or tiny" in f.calls[0] and "build/index.html" in f.calls[0].split("Still empty or tiny")[1]  # empty build files are named in the packet


# ---------------------------------------------------------------- adaptive policy (opt-in) + fixed unchanged
def adaptive(tmp_path, packet, factory, **kw):
    kw.setdefault("caps", {"invocations": 30, "stall_iterations": 99})
    return run(tmp_path, packet, factory, policy="adaptive", **kw)


def test_fixed_policy_unchanged_and_rows_carry_focus_fingerprint_tail(tmp_path, packet):
    f = stub([None])
    st, _ = run(tmp_path, packet, f, caps={"stall_iterations": 3})
    assert st["policy"] == "fixed" and st["state"] == "parked" and len(st["history"]) == 3 and "exhausted" not in st
    h = st["history"]
    assert [x["focus"] for x in h] == [None, "t01_a", "t01_a"]  # fixed: always the first failing test
    assert h[0]["fingerprint"] and h[0]["fingerprint"] == h[2]["fingerprint"] and isinstance(h[0]["tail"], str)
    assert "make `t01_a` pass" in f.calls[2] and not (tmp_path / "run" / "checkpoints").exists()


def test_adaptive_rotates_focus_then_parks_fingerprint_exhausted(tmp_path, packet):
    f = stub([None])
    st, store = adaptive(tmp_path, packet, f)
    d = json.loads((tmp_path / "run" / "diagnosis.json").read_text(encoding="utf-8"))
    assert st["state"] == "parked" and d["limit"] == "fingerprint_exhausted" and "change the method" in d["suggested_next_step"]
    assert [h["focus"] for h in st["history"]] == [None, "t01_a", "t01_a", "t02_b", "t02_b"]  # two identical in a row under one focus -> rotate
    assert sorted(st["exhausted"]) == ["t01_a", "t02_b"] and st["invocations"] == 5
    assert "make `t02_b` pass" in f.calls[3] and "# Task" in f.calls[3]
    assert RLG.rows(store)[0]["outcome"] == "PARKED_FINGERPRINT"


def test_adaptive_new_passing_test_clears_exhausted(tmp_path, packet):
    f = stub([None, None, None, "MARKt01"])
    st, _ = adaptive(tmp_path, packet, f, caps={"invocations": 4, "stall_iterations": 99})
    assert st["history"][2]["focus"] == "t01_a" and st["history"][3]["focus"] == "t02_b"  # t01_a exhausted after iteration 3
    assert st["passed_ever"] == ["t01_a"] and st["exhausted"] == {} and st["focus"] == "t02_b"


def test_adaptive_checkpoint_parks_without_progress_and_continues_with_progress(tmp_path, packet):
    st, _ = adaptive(tmp_path, packet, stub([None]), checkpoint_every=1)
    d = json.loads((tmp_path / "run" / "diagnosis.json").read_text(encoding="utf-8"))
    assert st["state"] == "parked" and d["limit"] == "checkpoint_no_progress" and st["invocations"] == 3  # c1, c2 had something new; c3 nothing
    ck = json.loads((tmp_path / "run" / "checkpoints" / "c3.json").read_text(encoding="utf-8"))
    assert ck["n"] == 3 and ck["policy"] == "adaptive" and not ck["new_progress"] and not ck["new_route"]
    st2, _ = adaptive(tmp_path / "b", packet, stub(["MARKt01", "MARKt01 MARKt02"]), checkpoint_every=1)
    assert st2["state"] == "passed" and (tmp_path / "b" / "run" / "checkpoints" / "c1.json").is_file()
    c1 = json.loads((tmp_path / "b" / "run" / "checkpoints" / "c1.json").read_text(encoding="utf-8"))
    assert c1["new_progress"] and c1["best_passed"] == ["t01_a"] and len(c1["best_sha256"]["build/index.html"]) == 64
