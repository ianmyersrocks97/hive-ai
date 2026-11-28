"""WO-09 (c5d): the ordinary gap "the broken references a release change affects" becomes a learned capability, site.change-impact, through the existing route:
gap goal -> one discovery experiment -> CANDIDATE_PASSED -> the sleep cycle puts it to the signed admission authority -> the same goal plans and runs with 0 model calls.
Real planner, discovery, evaluator, oracles, supervisor, ssh-keygen authority. The container is a stub that answers with the suite oracle named by a `# oracle=<cap>`
marker in the body, and the proposer is the repo's stub endpoint: the test body below exists in this file only and is never a capability. No Docker, no model."""
import json
import re
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import hive_admission as H  # noqa: E402
import m2_stub_server as STUB  # noqa: E402
from hive import capability_registry as CR  # noqa: E402
from hive import capcontract as CC  # noqa: E402
from hive import cap_cli as K  # noqa: E402
from hive import discovery as D  # noqa: E402
from hive import experiment_compare as EC  # noqa: E402
from hive import goal_runner as G  # noqa: E402
from hive import m2_model as M2  # noqa: E402
from hive import maintenance as MT  # noqa: E402
from hive import model_choice as MC  # noqa: E402
from hive import supervisor as SV  # noqa: E402
from hive.operator_runtime import Refused  # noqa: E402
from hive.storage import Store  # noqa: E402

from test_capability_admission import auth  # noqa: E402,F401  (real ssh-keygen authority fixture)

pytestmark = pytest.mark.skipif(not CR.keygen(), reason="ssh-keygen unavailable")
IMPACT, DIFF = "site.change-impact", "site.release-diff"
TEXT = "Compare these two site releases: list the changed files and the broken references they affect."
SOURCES = ["old", "old.scope.json", "new", "new.scope.json", "broken-refs.json"]


def body(cap): return f"# oracle={cap}\nimport json\n\n\ndef run(env):\n    return json.dumps({{}})\n"  # the test's proposer reply: the oracle-equivalent behaviour is the container stub's


def scope(commit): return json.dumps({"schema": "site-scope-v1", "commit": commit, "committed_at": {"old": "2026-01-01T00:00:00Z", "new": "2026-02-01T00:00:00Z"}[commit]})


@pytest.fixture
def world(tmp_path, monkeypatch, auth):
    """A store with site.release-diff admitted (operator-authored, real gates), the two releases + a broken-refs file of the newer one, and a stub proposer."""
    oracles = {}

    def run(src, text, checks=None, timeout=None, max_out=None, *, backend="container", operator_class="generated", **kw):
        cap = re.search(r"# oracle=([\w.-]+)", src).group(1)
        orc = oracles.setdefault(cap, CC.load_module("oracle", CC.get(cap)))
        outs = [orc.expected(e) for e in json.loads(text)]
        return json.dumps({"out": outs, "err": [None] * len(outs)}) if "{'out': _o" in src else json.dumps(outs)
    monkeypatch.setattr(EC, "run_isolated", run)

    def launch(args, evaluator=None):
        c = CC.get(Path(args[args.index("--suite") + 1]).parent.name)
        with CC.scope(c):
            CC.load_module("evaluate", c).main(args, run_container=lambda src, text: run(src, text))
        return SimpleNamespace(returncode=0, stdout="", stderr="")
    monkeypatch.setattr(D, "_launch", launch)
    monkeypatch.setattr(D, "PRIVATE", tmp_path / "priv")
    monkeypatch.setattr(MT.M2, "campaign_attempts", lambda: {"today": 0, "remaining": 100, "per_day": [{"remaining": 50}]})
    monkeypatch.setattr(MT, "_admit", lambda: (lambda root, exp, **kw: H.admit(root, exp, auth)))  # the real authority, with the test key instead of the default key path
    root, allowed = tmp_path / "store", tmp_path / "allowed"
    s = Store(root)
    from hive import operator_runtime as O
    O.import_bundle(s)
    s.set(MT.PROMO_ON, "2000-01-01T00:00:00+00:00")  # promotion was enabled long before this world's experiments opened (WO-09b)
    s.close()
    monkeypatch.setattr(MT, "_preflight", lambda: None)  # the test key stands in for the default key; no container runtime is needed with the stub
    f = tmp_path / "diff.py"
    f.write_text(body(DIFF), encoding="utf-8", newline="\n")
    assert K.author(root, DIFF, f, "t", auth)["version"] == 1
    for name, files in (("old", {"index.html": "<a href=a.html>a</a>", "a.html": "a", "logo.png": "x"}), ("new", {"index.html": "<a href=b.html>b</a>", "b.html": "b", "logo.png": "y"})):
        for rel, data in files.items():
            (allowed / name / rel).parent.mkdir(parents=True, exist_ok=True)
            (allowed / name / rel).write_text(data, encoding="utf-8")
        (allowed / f"{name}.scope.json").write_text(scope(name), encoding="utf-8")
    (allowed / "broken-refs.json").write_text(json.dumps({"schema": "broken-refs-v1", "commit": "new", "broken": [
        {"kind": "href", "page": "b.html", "raw": "nope.html", "reason": "missing", "target": "nope.html"},
        {"kind": "src", "page": "index.html", "raw": "a.html", "reason": "missing", "target": "a.html"},
        {"kind": "src", "page": "x.html", "raw": "y.png", "reason": "missing", "target": "y.png"}]}), encoding="utf-8")
    srv, url = STUB.serve_thread({"R": ["```python\n" + body(IMPACT) + "```"]}, log=str(tmp_path / "req.jsonl"))
    w = SimpleNamespace(root=root, allowed=allowed, url=url, tmp=tmp_path, auth=auth)
    yield w
    srv.shutdown()


def kv(w, key):
    s = Store(w.root)
    try:
        return s.get(key)
    finally:
        s.close()


def contract(w, deliverable="change_impact_report", allow=False, text=TEXT):
    return G.prepare(w.root, w.allowed, text, SOURCES, deliverable, allow_discovery=allow)[0]


def goal(w, **kw):
    c, ins = G.prepare(w.root, w.allowed, kw.pop("text", TEXT), SOURCES, "change_impact_report", **kw)
    return G.run_goal(w.root, c, ins)


def discovery_run(w):
    """The supervisor's own follow-up (D.recover + D.run_experiment with the frozen route) with the stub endpoint in place of LM Studio."""
    def run(root, exp_id, stop_path=None):
        D.recover(root)
        return D.run_experiment(root, exp_id, stop_path=stop_path, requested_model=MC.frozen_route(root, exp_id), private_blobs=[], stub_endpoint=w.url, private_dir=D.PRIVATE)
    return run


def job_cycle(w, monkeypatch, text=TEXT):
    """Submit through the supervisor with discovery allowed and run it once. Returns (job id, the finished job)."""
    monkeypatch.setattr(SV, "run_discovery", discovery_run(w))
    jid = SV.submit(w.root, text, SOURCES, w.allowed, "change_impact_report", allow_discovery=True)["job_id"]
    sv = SV.Supervisor(w.root)
    try:
        sv.run(once=True)
    finally:
        sv.close()
    return jid, kv(w, "supervisor/job/" + jid)


def cycle(w, waiting=lambda: False):
    return MT.run_cycle(w.root, dict(MT.default_ctx(w.root), queue_waiting=waiting, now=time.time()))


def exps(w):
    s = Store(w.root)
    try:
        return [e for e in D.experiments(s) if e["frozen"]["contract"]["capability_id"] == IMPACT]
    finally:
        s.close()


# ---------------------------------------------------------------- types and routing
def test_the_b_goal_text_routes_to_change_impact_and_nothing_else_changes():
    c = G.make_contract(TEXT, [("a.json", "file", json.dumps({"schema": "broken-refs-v1"}).encode())])
    assert c["deliverable"] == "change_impact_report"  # before this type the text matched inventory_diff and broken_ref_report together: NEEDS_CLARIFICATION
    for t in ("Compare these two site releases: list the changed files.", "list the dead links of this site", "Compare the before and after inventories"):
        assert G.make_contract(t, [("a.csv", "file", b"id\n1\n")]).get("deliverable") != "change_impact_report"
    T = G.types()
    assert T["deliverables"] == sorted(T["deliverables"]) and "change_impact_report" in T["deliverables"] and T["types"]["change_impact_report"]["schema_tag"] == "change-impact-v1"


def test_explicit_release_change_report_contracts_and_plan_are_unchanged(world):
    c = G.prepare(world.root, world.allowed, TEXT, ["old", "old.scope.json", "new", "new.scope.json"], "release_change_report")[0]
    assert c["deliverable"] == "release_change_report" and [i["type"] for i in c["inputs"]] == ["folder", "site_scope"] * 2
    s = Store(world.root)
    try:
        plan = G.plan_goal(s, c)
        assert [x["op"] for x in plan["steps"]] == ["site.pack-manifest", "site.pack-manifest", DIFF] and G.validate_plan(s, c, plan) == []
        assert G.missing_step(s, c) is None  # a plan exists: no gap, no discovery
    finally:
        s.close()


# ---------------------------------------------------------------- the gap
def test_the_gap_goal_plans_to_a_gap_before_admission_and_opens_exactly_one_experiment(world):
    assert [i["type"] for i in contract(world)["inputs"]] == ["folder", "site_scope", "folder", "site_scope", "broken_ref_report"]
    r = goal(world)
    assert r["state"] == "UNRESOLVED" and r["plan"]["steps"] == [] and not exps(world)
    assert r["missing_step"] == {"in": "broken_ref_report", "ins": ["broken_ref_report", "release_change_report"], "arity": 2, "out": "change_impact_report"}
    assert [(x["op"], x["inputs"]) for x in r["partial_plan"]] == [("site.pack-manifest", ["input:0", "input:1"]), ("site.pack-manifest", ["input:2", "input:3"]), (DIFF, ["step:s1", "step:s2"])]
    q = goal(world, allow_discovery=True)
    assert q["state"] == "DISCOVERY_QUEUED" and q["gap_ref"] == r["gap_ref"] and [e["exp_id"] for e in exps(world)] == [q["experiment_id"]]
    assert goal(world, allow_discovery=True)["state"] == "UNRESOLVED" and len(exps(world)) == 1  # an open experiment per gap


# ---------------------------------------------------------------- supervisor -> experiment -> sleep cycle -> the goal runs
def test_the_whole_route_gap_experiment_promotion_and_a_zero_model_run(world, monkeypatch):
    monkeypatch.delenv("HIVE_RUNTIME_PROFILE", raising=False)
    assert M2.runtime_profile() == "local-runtime"
    jid, j = job_cycle(world, monkeypatch)
    assert j["state"] == "FAILED" and "discovery experiment" in j["reason"] and "CANDIDATE_PASSED" in j["reason"] and j["episode_id"] == "episode:" + jid
    (exp,) = exps(world)
    assert exp["state"] == "CANDIDATE_PASSED" and not exp["frozen"].get("improve") and exp["frozen"]["proposer"]["model"] == "openai/gpt-oss-20b"
    s = Store(world.root)
    try:
        assert not any(e.get("exp_id") == exp["exp_id"] for e in CR.history(s, IMPACT)) if CR.head(s, IMPACT) else True  # nothing admitted by anyone yet
    finally:
        s.close()

    out = cycle(world)  # the sleep cycle promotes it, before ranking, through the existing authority
    assert [(p["exp_id"], p["state"]) for p in out["promoted"]] == [(exp["exp_id"], "ADMITTED")]
    s = Store(world.root)
    try:
        adm = [e for e in CR.history(s, IMPACT) if e["type"] == "admit"]
        assert [e["exp_id"] for e in adm] == [exp["exp_id"]] and CR.resolve_discovered(s, IMPACT)["version"] == 1
    finally:
        s.close()
    rec = kv(world, MT.IMPR + exp["exp_id"])
    assert rec["change_type"] == "new capability (composition)" and rec["rollback_target"] is None and rec["parent_version"] is None
    assert rec["producer_model"] == "openai/gpt-oss-20b" and rec["assistance_level"] == "LOCAL_HIVE" and rec["motivating_episode_ids"] == ["episode:" + jid]
    assert rec["admission_receipt"]["state"] == "ADMITTED" and rec["admission_receipt"]["version"] == 1 and rec["admission_receipt"]["event_ref"]
    assert rec["candidate_hash"] == exp["candidate_sha256"] and rec["development_evidence"]["capability_id"] == IMPACT and rec["development_evidence"]["proposals"]
    assert rec["qualification_evidence"] is None and rec["resource_delta"]["calls"] >= 1
    assert "promoted" not in cycle(world) and len([e for e in CR.history(Store(world.root), IMPACT) if e["type"] == "admit"]) == 1  # once

    jid2, j2 = job_cycle(world, monkeypatch, text=TEXT + " Again.")  # the same goal now plans the 4-op chain and runs
    assert j2["state"] == "COMPLETE", j2["reason"]
    receipt = world_receipt(world, j2)
    assert [x["op"] for x in receipt["plan"]["steps"]] == ["site.pack-manifest", "site.pack-manifest", DIFF, IMPACT]
    assert receipt["state"] == "VERIFIED" and j2["actual_usage"]["model_calls"] == 0 and receipt["usage"]["model_calls"] == 0
    out_doc = json.loads(next(Path(world.root, a["ref"]) for a in receipt["deliverable"] if a["name"] == "change-impact.json").read_text(encoding="utf-8"))
    assert out_doc["schema"] == "change-impact-v1" and out_doc["old_commit"] == "old" and out_doc["new_commit"] == "new"
    assert sorted(a["page"] for a in out_doc["affected"]) == ["b.html", "index.html"] and out_doc["unaffected_count"] == 1


def world_receipt(w, job):
    s = Store(w.root)
    try:
        return s.read_artifact(job["receipt_ref"])
    finally:
        s.close()


# ---------------------------------------------------------------- refusal and yielding
def test_a_refused_admission_is_recorded_once_and_never_retried(world, monkeypatch):
    job_cycle(world, monkeypatch)
    (exp,) = exps(world)
    calls = []

    def refuse(root, exp_id, **kw):
        calls.append(exp_id)
        raise Refused("admission refused: check: the authority said no")
    monkeypatch.setattr(MT, "_admit", lambda: refuse)
    out = cycle(world)
    assert [(p["exp_id"], p["state"]) for p in out["promoted"]] == [(exp["exp_id"], "ADMISSION_REFUSED")] and calls == [exp["exp_id"]]
    rec = kv(world, MT.IMPR + exp["exp_id"])
    assert rec["admission_receipt"]["state"] == "ADMISSION_REFUSED" and "authority said no" in rec["admission_receipt"]["reason"] and rec["admission_receipt"]["version"] is None
    assert "promoted" not in cycle(world) and "promoted" not in cycle(world) and calls == [exp["exp_id"]]  # one attempt, ever


def test_the_cycle_yields_to_a_queued_job_before_admitting(world, monkeypatch):
    job_cycle(world, monkeypatch)
    answers = iter([False, True])  # the cycle's own first look, then promote's look before the admission
    out = cycle(world, waiting=lambda: next(answers, True))
    assert out == {"yielded": True, "at_step": "promote"}
    s = Store(world.root)
    try:
        assert CR.head(s, IMPACT) is None and s.get(MT.IMPR + exps(world)[0]["exp_id"]) is None
    finally:
        s.close()
    assert cycle(world)["promoted"][0]["state"] == "ADMITTED"  # nothing was lost: the next cycle promotes it
