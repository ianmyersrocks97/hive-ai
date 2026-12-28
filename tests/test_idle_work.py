"""The seven no-training idle jobs (hive.idle_work): real store, real git, real child processes; the model is a stub."""
import http.server
import json
import subprocess
import threading
import time

import pytest

from hive import idle_jobs as IJ
from hive import idle_work as IW
from hive import sleep_cycle as SC
from hive.storage import Store


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "s")
    yield s
    s.close()


def episode(s, n, why=None, model="local/a", kind="real", file="a.py", cls="WRONG_OUTPUT"):
    s.set(f"source/episode/j-{n}", {"job_id": f"j-{n}", "outcome": "FAILED" if why else "VERIFIED", "diagnostics": why, "failure_class": cls if why else None,
                                    "allowed_files": [file], "provenance": {"model": model, "data_kind": kind}})


def staged(s, name): return (s.root / "staging" / name).read_text(encoding="utf-8")


BAD = "RuntimeError: no verified change after 3 attempts; last diagnostic: "


def test_schemas_draft_only_recurring_real_faults(store):
    for n in range(2):
        episode(store, n, BAD + "EDIT_REJECTED: find text does not occur exactly once in a.py: 'x'")
    episode(store, 2, BAD + "the reply was cut off at the output limit before the JSON closed")
    episode(store, 3, BAD + "the reply was cut off at the output limit before the JSON closed", kind="synthetic")
    episode(store, 4, BAD + "something nobody has seen")
    assert IW.schemas(store) == {"faults": 3, "drafted": 1, "unknown": 1}
    assert IW.schemas(store)["drafted"] == 0
    assert staged(store, "Pending_Schemas.md").count("- [ ]") == 1 and "nobody has seen" in staged(store, "Schema_Report.md")


def test_router_needs_enough_real_evidence_and_never_prefers_a_paid_model(store):
    for n in range(10):
        episode(store, f"a{n}", None if n < 9 else BAD + "x", "local/a")
        episode(store, f"b{n}", None if n < 2 else BAD + "x", "local/b (local)")
        episode(store, f"p{n}", None, "paid")
        episode(store, f"m{n}", "resource gate: no tokens", "local/a", cls="TOOL")       # the machinery, not the model
    episode(store, "few", None, "local/c", file="a.js")
    out = IW.router(store, local={"local/a", "local/b", "local/c"})
    assert out == {"jobs": 31, "left_out": 10, "drafted": 1}
    text = staged(store, "Pending_Routes.md")
    assert "Send .py edits to local/a before local/b" in text and "paid" not in text
    assert "local/c: 1 of 1 verified, too few to judge" in staged(store, "Router_Report.md")


def test_router_says_nothing_when_the_ranges_overlap(store):
    for n in range(10):
        episode(store, f"a{n}", None if n < 6 else BAD + "x", "local/a")
        episode(store, f"b{n}", None if n < 4 else BAD + "x", "local/b")
    assert IW.router(store, local={"local/a", "local/b"})["drafted"] == 0


@pytest.fixture
def model():
    """A stub server that answers every golden question correctly, except those in `wrong`."""
    cases, wrong, calls = json.loads(IW.GOLDEN.read_text(encoding="utf-8"))["cases"], set(), []

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def send(self, obj):
            raw = json.dumps(obj).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self): self.send({"data": [{"id": "openai/gpt-oss-20b", "object": "model"}]})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            c = next(c for c in cases if IW._golden_messages(c)[1]["content"] == body["messages"][1]["content"])
            calls.append(c["id"])
            good = c["want"] if c["kind"] == "exact" else json.dumps({"edits": [{"file": c["file"], "find": c["text"].rstrip("\n"), "replace": c["want"].rstrip("\n")}]})
            self.send({"id": "x", "object": "chat.completion", "model": "openai/gpt-oss-20b", "usage": {"prompt_tokens": 9, "completion_tokens": 9, "total_tokens": 18},
                       "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "nonsense" if c["id"] in wrong else good}}]})
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield type("Stub", (), {"url": f"http://127.0.0.1:{srv.server_port}/v1", "wrong": wrong, "calls": calls, "n": len(cases)})
    srv.shutdown()


def test_golden_runs_only_after_a_change_and_reports_what_got_worse(store, model):
    ask = lambda q: IW.golden(store, stub_endpoint=model.url, model={"id": "m", "quantization": q})
    assert ask("Q4") == {"right": model.n, "of": model.n, "worse": 0} and len(model.calls) == model.n
    assert "skipped" in ask("Q4") and len(model.calls) == model.n
    model.wrong.add("edit-quotes")
    assert ask("Q3") == {"right": model.n - 1, "of": model.n, "worse": 1} and model.calls.count("edit-quotes") == 3   # asked twice before it counts
    assert staged(store, IW.FINDINGS).count("- [ ]") == 1 and "WRONG: edit-quotes" in staged(store, "Golden_Report.md")


def test_golden_waits_when_no_model_is_loaded(store, monkeypatch):
    monkeypatch.setattr(IW, "_golden_model", lambda: (_ for _ in ()).throw(IW.Later("not loaded")))
    assert IW.main(["golden", "--store", str(store.root)]) == IJ.DEFERRED and store.get("idle/golden/last") is None


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    (r / "tests").mkdir(parents=True)
    (r / "tests" / "test_a.py").write_text("def test_one(): pass\ndef test_known(): assert 0\n")
    (r / "tests" / "test_b.py").write_text("def test_two(): pass\n")
    git(r, "init", "-q")
    commit(r)
    return r


def git(r, *a): subprocess.run(["git", "-C", str(r), "-c", "user.name=t", "-c", "user.email=t@localhost", *a], check=True, capture_output=True)


def commit(r):
    git(r, "add", "-A")
    git(r, "commit", "-qm", "x")


def test_sweep_resumes_and_reports_only_new_failures(store, repo, monkeypatch):
    real, ran = IW._test_file, []

    def once(r, f, tmp):
        if len(ran) == 1:
            raise KeyboardInterrupt        # stopped after the first file
        ran.append(f)
        return real(r, f, tmp)
    monkeypatch.setattr(IW, "_test_file", once)
    with pytest.raises(KeyboardInterrupt):
        IW.sweep(store, repo, .2)
    monkeypatch.setattr(IW, "_test_file", lambda r, f, tmp: ran.append(f) or real(r, f, tmp))
    out = IW.sweep(store, repo, .2)
    assert ran == ["tests/test_a.py", "tests/test_b.py"] and (out["failed"], out["new"]) == (1, 0)      # the first full run is the measure
    IW.sweep(store, repo, .2)
    assert len(ran) == 2                                                                                  # same code: tests are not repeated
    (repo / "tests" / "test_b.py").write_text("def test_two(): assert 0\n")
    commit(repo)
    assert IW.sweep(store, repo, .2)["new"] == 1
    text = staged(store, IW.FINDINGS)
    assert "tests/test_b.py::test two" in text.replace("_two", " two") and "test_known" not in text


def test_a_test_file_that_hangs_or_dies_is_a_failure(repo, tmp_path):
    assert IW._test_file(repo, "tests/test_a.py", tmp_path) == ["tests/test_a.py::test_known"]
    (repo / "tests" / "test_c.py").write_text("import time\ndef test_x(): time.sleep(60)\n")
    (repo / "tests" / "test_d.py").write_text("import os\ndef test_x(): os._exit(3)\n")
    assert IW._test_file(repo, "tests/test_c.py", tmp_path, timeout=3) == ["tests/test_c.py (did not finish)"]
    assert IW._test_file(repo, "tests/test_d.py", tmp_path) == ["tests/test_d.py (did not finish)"]


def test_fuzz_finds_a_crash_and_the_real_parsers_survive():
    bad, n = IW.fuzz(1, .5, {"toy": (lambda t: t.index("{"), (), ["{}"])})
    assert [k[:2] for k in bad] == [("toy", "ValueError")] and n > 50
    assert IW.fuzz(20261227, 3)[0] == {}


def test_speed_flags_slower_code_and_not_the_same_code(store, repo, monkeypatch):
    monkeypatch.setattr(IW, "BENCH", "import json, toy; print(json.dumps({'toy': toy.took}))")
    def write(took):
        (repo / "src").mkdir(exist_ok=True)
        (repo / "configs").mkdir(exist_ok=True)
        (repo / "configs" / "x").write_text("x")
        (repo / "pyproject.toml").write_text("")
        (repo / "src" / "toy.py").write_text(f"took = {took}\n")
        commit(repo)
    write(.010)
    assert "base" in IW.speed(store, repo, 3)
    assert "skipped" in IW.speed(store, repo, 3)
    write(.011)
    assert IW.speed(store, repo, 3)["slower"] == []
    write(.0125)                                       # small steps add up: still measured against the first
    assert IW.speed(store, repo, 3)["slower"] == ["toy"]
    assert "10.0 ms before, 12.5 ms now" in staged(store, IW.FINDINGS)


def test_the_real_benchmark_runs():
    out = IW._bench(IW.REPO / "src")
    assert len(out) == 6 and all(v > 0 for v in out.values())


def test_chaos_recovers_and_notices_a_difference(store, monkeypatch):
    out = IW.chaos(store, trials=2)
    assert out["broken"] == 0 and out["faults"] == 4 and out["kills"], staged(store, "Chaos_Report.md")
    real, n = IW._end_state, []
    monkeypatch.setattr(IW, "_end_state", lambda root: {**real(root), "failures read": n.append(1) or len(n)})
    assert IW._chaos_kill(IW._scratch(store, "t"), __import__("random").Random(1), 1)[1] == "differs in failures read"


def test_unused_drafts_slow_only_their_own_job_and_using_them_brings_it_back(store):
    rules, schema = IW.PROPOSERS[:2]
    now = time.time()
    for i in range(6):
        SC.draft(store, rules, "R.md", f"r{i}", "rule", ["x"], now)
        SC.draft(store, schema, "S.md", f"s{i}", "schema", ["x"], now)
    path = store.root / "staging" / "R.md"
    assert IW.usefulness(store, now)["slowed"] == []                       # nothing decided yet
    whole = path.read_text(encoding="utf-8")
    path.write_text("# R\n", encoding="utf-8")                              # all deleted
    assert IW.usefulness(store, now)["slowed"] == [rules] and store.get(IJ.PACE + rules)["times"] == 4
    path.unlink()                                                           # file moved away: no verdict
    assert IW.usefulness(store, now)["slowed"] == []
    path.write_text(whole.replace("- [ ]", "- [x]"), encoding="utf-8")
    assert IW.usefulness(store, now)["slowed"] == []
    assert IW.usefulness(store, now + 15 * 86400)["slowed"] == [schema]     # left alone for two weeks


def test_a_very_deep_reply_is_rejected_not_a_crash():
    from hive import m2_model, source_workflow
    deep = '{"edits":' + "[" * 100000
    assert source_workflow._parse_edits(deep) is None and m2_model.parse_reply(deep) is None


def test_damaged_harness_output_is_read_as_far_as_it_goes():
    from hive.harness_adapter import parse_events
    ev = parse_events('{"type":"text","part":"broken"}\n{"type":"tool_use","part":{"state":7}}\n{"type":"text","part":{"text":null}}\n{"type":"text","part":{"text":"ok"}}')
    assert ev["text"] == "ok" and len(ev["tools"]) == 1


def test_the_model_question_reads_the_real_settings(monkeypatch):
    from hive import m2_model
    asked = []
    monkeypatch.setattr(m2_model, "_local_response", lambda req, t: asked.append(req.full_url) or json.dumps({"id": "m", "state": "not-loaded"}).encode())
    with pytest.raises(IW.Later, match="not loaded"):
        IW._golden_model()
    assert asked[0].endswith("/api/v0/models/openai/gpt-oss-20b")
