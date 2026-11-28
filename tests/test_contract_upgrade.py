"""WO-06: a new contract version for an admitted capability, the operator's wrong-result feedback, and the sleep cycle's contract upgrade.
Real site.ref-resolve 1.0.0 (contract-1.0.0.json, suite/) and 1.1.0 (the repo contract.json, suite-1.1/), real evaluator, oracles and ssh-keygen authority.
The repo contract is switched with `repo` (CC._scan); the container is a stub that answers with the suite oracle named by a `# oracle=<version>` marker in the body.
Stub proposer only: no model, no Docker."""
import base64
import copy
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import hive_admission as H  # noqa: E402
import m2_stub_server as STUB  # noqa: E402
from hive import acquire as A  # noqa: E402
from hive import capability_registry as CR  # noqa: E402
from hive import capcontract as CC  # noqa: E402
from hive import cap_cli as K  # noqa: E402
from hive import cli  # noqa: E402
from hive import discovery as D  # noqa: E402
from hive import experiment_compare as EC  # noqa: E402
from hive import goal_runner as G  # noqa: E402
from hive import maintenance as MT  # noqa: E402
from hive import operator_runtime as O  # noqa: E402
from hive import supervisor as SV  # noqa: E402
from hive.memory_store import MemoryStore  # noqa: E402
from hive.operator_runtime import Refused  # noqa: E402
from hive.storage import Store  # noqa: E402

from test_capability_admission import auth  # noqa: E402,F401  (real ssh-keygen authority fixture)

pytestmark = pytest.mark.skipif(not CR.keygen(), reason="ssh-keygen unavailable")
RES = "site.ref-resolve"
DIR = ROOT / "capabilities" / RES
V10, V11 = CC.load(DIR / "contract-1.0.0.json"), CC.load(DIR / "contract.json")
ORACLES = {"1.0.0": CC.load_module("oracle", V10), "1.1.0": CC.load_module("oracle", V11)}
FC = {"kind": "failure_class", "value": "wrong_output"}


def body(v): return f"# oracle={v}\nimport json\n\n\ndef run(env):\n    return json.dumps({{}})\n"


def reply(v): return "```python\n" + body(v) + "```"


@pytest.fixture
def repo(monkeypatch):
    """The repo contract of site.ref-resolve (the only one in the repo here): w['c'] is what CC.get returns."""
    w = {"c": V10}
    monkeypatch.setattr(CC, "_scan", lambda: ({RES: copy.deepcopy(w["c"])}, {}))
    return w


@pytest.fixture
def engine(monkeypatch, tmp_path):
    def run(src, text, checks=None, timeout=None, max_out=None, *, backend="container", operator_class="generated", **kw):
        m = re.search(r"# oracle=(1\.\d\.\d)", src)
        envs = json.loads(text)
        orc, outs = ORACLES[m.group(1)], []
        for e in envs:
            try:
                outs.append(orc.expected(e))
            except Exception:  # a body made for the other contract version on inputs it was not written for: no answer
                outs.append(None)
        return json.dumps({"out": outs, "err": [None] * len(outs)}) if "{'out': _o" in src else json.dumps(outs)
    monkeypatch.setattr(EC, "run_isolated", run)

    def launch(args, evaluator=None):
        c = V10 if Path(args[args.index("--suite") + 1]).name == "suite" else V11
        with CC.scope(c):
            CC.load_module("evaluate", c).main(args, run_container=lambda src, text: run(src, text))
        return SimpleNamespace(returncode=0, stdout="", stderr="")
    monkeypatch.setattr(D, "_launch", launch)
    monkeypatch.setattr(D, "PRIVATE", tmp_path / "priv")


@pytest.fixture
def world(tmp_path, repo, engine, auth):
    """A store with site.ref-resolve v1 admitted under 1.0.0 (operator-authored body, real gates), then the repo contract moves to 1.1.0."""
    root = tmp_path / "store"
    s = Store(root)
    O.import_bundle(s)
    s.close()
    f = tmp_path / "v1.py"
    f.write_text(body("1.0.0"), encoding="utf-8", newline="\n")
    assert K.author(root, RES, f, "t", auth)["version"] == 1
    repo["c"] = V11
    return SimpleNamespace(root=root, repo=repo, auth=auth, tmp=tmp_path)


def upgrade(w, replies=None, admit=True, **kw):
    srv, url = STUB.serve_thread({"R": replies or [reply("1.1.0")]}, log=str(w.tmp / "req.jsonl"))
    try:
        return A.improve(w.root, RES, FC, admit=(lambda root, exp: H.admit(root, exp, w.auth)) if admit else None, stub_endpoint=url, private_dir=w.tmp / "priv", upgrade=True, **kw)
    finally:
        srv.shutdown()


def stmt(root, version=None):
    s = Store(root)
    try:
        if version is None:
            return CR.resolve_discovered(s, RES)
        return CR._state(s, RES)[0][version][0]
    finally:
        s.close()


def row(root):
    s = Store(root)
    try:
        return CR.eligible_discovered(s)[0][RES]
    finally:
        s.close()


def goal(root):
    f = CC.load_module("gen_public", V10).cases()[0]["env"]["files"][0]  # a real raw reference table of the 1.0.0 suite
    ins = [(f["name"], "file", base64.b64decode(f["data"]))]
    c = G.make_contract("Resolve these scanned page references into a reference table.", ins)
    return G.run_goal(root, c, ins)


# ---------------------------------------------------------------- 1.0.0 stays valid after the repo contract moves
def test_admitted_v1_keeps_its_own_contract_and_still_runs_verified(world):
    assert CC.get(RES)["version"] == "1.1.0" and (DIR / "contract-1.0.0.json").is_file()
    cur = stmt(world.root)  # recheck uses the statement's own contract, never the repo's
    c = CC.normalize(cur["statement"])
    assert c["version"] == "1.0.0" and CC.sha(c) == cur["statement"]["contract_sha256"] == CC.sha(V10) != CC.sha(CC.get(RES))
    r = row(world.root)
    assert r["types"] == ["raw_reference_table"] and r["arity"] == [1, 1] and "ins" not in r and r["verifier"].endswith("suite/oracle.py")
    rec = goal(world.root)
    assert rec["state"] == "VERIFIED" and [x["op"] for x in rec["plan"]["steps"]] == [RES]


def test_the_1_0_0_file_is_the_old_contract_byte_for_byte():
    assert json.loads((DIR / "contract-1.0.0.json").read_text(encoding="utf-8"))["version"] == "1.0.0" and CC.sha(V10) != CC.sha(V11)
    assert json.loads((DIR / "contract.json").read_text(encoding="utf-8")) == json.loads((DIR / "contract-1.1.0.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- the upgrade gate
def test_upgrade_refused_for_equal_lower_or_other_output_type(world, tmp_path):
    s = Store(world.root)
    try:
        for label, c, why in (("equal", V10, "not newer"), ("lower", dict(V10, version="0.9.0"), "not newer"),
                              ("other type", dict(V11, outputs=dict(V11["outputs"], type="broken_ref_report")), "output type")):
            world.repo["c"] = c
            with pytest.raises(Refused, match=why):
                D.open_improvement(s, RES, FC, upgrade=True, private_dir=tmp_path / "p")
        world.repo["c"] = V11
        with pytest.raises(Refused, match="no qualification"):
            D.open_improvement(s, RES, FC, upgrade=True, qualification={"private_dir": "x", "set_sha": "y"})
        assert D.experiments(s) == [e for e in D.experiments(s) if not e["frozen"].get("improve")]  # nothing was opened
    finally:
        s.close()


def test_without_upgrade_a_moved_repo_contract_still_refuses_improvement(world, tmp_path):
    s = Store(world.root)
    try:
        with pytest.raises(Refused, match="not the admitted one"):
            D.open_improvement(s, RES, FC, private_dir=tmp_path / "p")
    finally:
        s.close()


def test_upgrade_freezes_runs_and_admits_through_the_authority(world):
    out = upgrade(world)
    assert out["state"] == "ADMITTED" and out["version"] == 2 and out["active_version"] == 2
    s = Store(world.root)
    try:
        exp = next(e for e in D.experiments(s) if e["exp_id"] == out["exp_id"])
    finally:
        s.close()
    imp = exp["frozen"]["improve"]
    assert imp["upgrade"] == {"from_version": "1.0.0", "to_version": "1.1.0", "from_contract_sha": CC.sha(V10), "to_contract_sha": CC.sha(V11)}
    assert imp["objective"] == D.UPGRADE_OBJECTIVE and "qualification" not in imp and exp["frozen"]["contract"]["sha256"] == CC.sha(V11)
    assert exp["frozen"]["gap"]["signature"]["ins"] == ["raw_reference_table", "site_pages"] and imp["base_version"] == 1
    prev = exp["baselines"]["previous"]  # the old version on the new hidden set: recorded, and it fails there
    assert prev["pass_count"] < prev["n"] and isinstance(prev["regression"], list)
    L = exp["ledger"]  # every cap unchanged
    assert L["calls"] <= 6 and L["proposals"] <= 3 and L["container_runs"] <= 12 and L["out_tokens"] <= 6000 and exp["frozen"]["budget"]["out_tokens"] == 6000
    st = stmt(world.root, 2)
    assert st["contract"]["version"] == "1.1.0" and st["contract_sha256"] == CC.sha(V11)
    assert st["improvement"]["upgrade"] == imp["upgrade"] and st["improvement"]["objective"] == D.UPGRADE_OBJECTIVE and st["improvement"]["objective_result"]["met"]
    assert st["improvement"]["base_version"] == 1 and st["lineage"]["prev_version_statement_sha"]
    s = Store(world.root)
    try:
        assert [e["type"] for e in CR.history(s, RES)] == ["admit", "admit"]
        r = s.read_artifact(out["comparison"]["ref"])
    finally:
        s.close()
    assert r["upgrade"] == imp["upgrade"] and r["verdict"] == "ADMITTED" and r["objective"] == D.UPGRADE_OBJECTIVE


def test_upgrade_not_admitted_when_the_candidate_fails_the_new_hidden_set(world):
    out = upgrade(world, [reply("1.0.0")] * 3)  # a body that answers like the OLD contract on the new inputs
    assert out["state"] == "REJECTED" and out["active_version"] == 1


def test_authority_refuses_an_upgrade_record_that_does_not_recompute(world, monkeypatch):
    out = upgrade(world, admit=False)
    assert out["state"] == "AWAITING_ADMISSION"
    with monkeypatch.context() as m:  # the authority recomputes the record from the two contracts: a frozen record that disagrees is refused
        m.setattr(D, "upgrade_of", lambda old, new: {"from_version": "1.0.0", "to_version": "9.9.9", "from_contract_sha": "0" * 64, "to_contract_sha": "1" * 64})
        with pytest.raises(Refused, match="does not recompute"):
            H.admit(world.root, out["exp_id"], world.auth)
    assert stmt(world.root)["version"] == 1


def test_planner_uses_v1_signature_before_and_v2_after_admission(world):
    assert row(world.root)["types"] == ["raw_reference_table"]
    plan = lambda: G.plan_goal(Store(world.root), {"deliverable": "reference_table", "budget": {"max_steps": 6}, "inputs": [{"type": "raw_reference_table"}, {"type": "site_pages"}]})["steps"]
    assert plan() == []  # v1 takes one input: it cannot serve the two-input goal
    assert upgrade(world)["state"] == "ADMITTED"
    r = row(world.root)
    assert r["version"] == 2 and r["types"] == ["raw_reference_table", "site_pages"] and r["ins"] == ["raw_reference_table", "site_pages"] and r["arity"] == [2, 2]
    assert [s["op"] for s in plan()] == [RES]


def test_rollback_restores_v1_with_its_own_1_0_0_contract(world):
    assert upgrade(world)["state"] == "ADMITTED"
    assert H.rollback(world.root, RES, world.auth)["to_version"] == 1
    cur = stmt(world.root)
    assert cur["version"] == 1 and CC.normalize(cur["statement"])["version"] == "1.0.0"
    assert row(world.root)["types"] == ["raw_reference_table"]
    assert goal(world.root)["state"] == "VERIFIED"


def test_no_upgrade_paths_unchanged(world, tmp_path):
    world.repo["c"] = V10  # the repo contract is still the admitted one: a plain improvement opens exactly as before
    s = Store(world.root)
    try:
        lineage_gap = CR.resolve_discovered(s, RES)["statement"]["lineage"]["gap_key"]
        rec = D.open_improvement(s, RES, FC, private_dir=tmp_path / "p")
    finally:
        s.close()
    imp = rec["frozen"]["improve"]
    assert "upgrade" not in imp and imp["objective"] == FC and rec["gap_key"] == lineage_gap and rec["frozen"]["contract"]["sha256"] == CC.sha(V10)
    assert rec["frozen"]["budget"] == dict(D.BUDGET)
    assert D.check_objective(FC) == FC
    for bad in ({"kind": "contract_upgrade", "value": "x"}, {"kind": "failure_class", "value": "latency"}):
        with pytest.raises(Refused):
            D.check_objective(bad)


# ---------------------------------------------------------------- operator feedback and the sleep cycle
def submit_job(w):
    allowed = w.tmp / "allowed"
    allowed.mkdir()
    (allowed / "one.csv").write_bytes(b"id,group,bytes\na.txt,docs,10\n")
    return SV.submit(w.root, "Convert this to canonical JSON", ["one.csv"], allowed)["job_id"]


def test_feedback_adds_a_ranked_failure_episode_and_leaves_the_job_alone(world, capsys):
    jid = submit_job(world)
    s = Store(world.root)
    try:
        before = json.dumps(SV.get_job(s, jid), sort_keys=True)
    finally:
        s.close()
    assert cli.main(["--store", str(world.root), "job", "feedback", jid, "--capability", RES, "--verdict", "wrong", "--evidence", "refs resolve against the wrong base"]) == 0
    assert json.loads(capsys.readouterr().out)["episode_id"] == "episode:fb-" + jid
    cli.main(["--store", str(world.root), "job", "feedback", jid, "--capability", RES, "--verdict", "wrong", "--evidence", "again"])  # idempotent
    s = Store(world.root)
    try:
        assert json.dumps(SV.get_job(s, jid), sort_keys=True) == before
        e = MemoryStore(s).get("episode:fb-" + jid)
        idx = s.get(SV.EPI)
        assert e["source"] == "operator" and e["metadata"] == {"kind": "operator_feedback"} and e["value"]["failed_step"]["signature"] == f"OPERATOR:{RES}:wrong"
        assert [x["job_id"] for x in idx] == ["fb-" + jid] and idx[0]["outcome"] == "FAILED" and e["value"]["evidence"]["text"] == "refs resolve against the wrong base"
        rank = MT.rank(s, idx)
    finally:
        s.close()
    assert len(rank) == 1 and rank[0]["capability"] == RES and rank[0]["signature"] == f"OPERATOR:{RES}:wrong" and rank[0]["episode_ids"] == ["episode:fb-" + jid]
    with pytest.raises(ValueError):
        SV.feedback(world.root, jid, "bad cap!", "wrong", "x")
    with pytest.raises(KeyError):
        SV.feedback(world.root, "j-nope", RES, "wrong", "x")


def test_cycle_picks_the_contract_upgrade_for_the_top_ranked_target(world, monkeypatch):
    jid = submit_job(world)
    SV.feedback(world.root, jid, RES, "wrong", "evidence text")
    monkeypatch.setattr(MT.M2, "campaign_attempts", lambda: {"today": 0, "remaining": 100, "per_day": [{"remaining": 50}]})
    monkeypatch.setattr(MT, "_day_start", lambda day: 0)
    real, seen = A.improve, []
    srv, url = STUB.serve_thread({"R": [reply("1.1.0")]}, log=str(world.tmp / "req.jsonl"))

    def improve(root, cap, obj, **kw):
        seen.append(dict(kw, cap=cap))
        return real(root, cap, obj, **dict(kw, admit=lambda r, e: H.admit(r, e, world.auth), stub_endpoint=url, private_dir=world.tmp / "priv"))
    monkeypatch.setattr(MT.A, "improve", improve)
    s = Store(world.root)
    try:
        eps = s.get(SV.EPI)
    finally:
        s.close()
    try:
        out = MT.run_cycle(world.root, {"episodes": eps, "queue_waiting": lambda: False, "now": 0})
    finally:
        srv.shutdown()
    assert out["decision"] == "improvement attempted" and out["target"]["capability"] == RES and out["improvement"]["state"] == "ADMITTED" and out["improvement"]["version"] == 2
    assert seen[0]["upgrade"] is True and "qualification" not in seen[0] and "extra_dev" not in seen[0]  # no qualification set needed
    s = Store(world.root)
    try:
        rec = s.get(MT.IMPR + out["improvement"]["exp_id"])
    finally:
        s.close()
    assert rec["change_type"] == "contract upgrade" and rec["motivating_episode_ids"] == ["episode:fb-" + jid] and rec["rollback_target"] == 1
    assert rec["upgrade"]["from_version"] == "1.0.0" and rec["qualification_evidence"] is None and rec["hypothesis"]
    again = MT.run_cycle(world.root, {"episodes": eps, "queue_waiting": lambda: False, "now": 0})  # yield and limits still apply
    assert again["decision"] == "no justified change" or again["improvement"]["state"] != "ADMITTED"
    assert MT.run_cycle(world.root, {"episodes": eps, "queue_waiting": lambda: True, "now": 0}) == {"yielded": True, "at_step": "rank"}
