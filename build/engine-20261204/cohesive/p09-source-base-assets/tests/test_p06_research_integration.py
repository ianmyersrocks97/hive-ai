"""P06 research -> supported claims -> action -> observed outcome -> versioned procedure -> fresh reuse.

Simulated local-model decisions (never live evidence/inference); ordinary work-order execution on built-in tools.
"""
import json
from contextlib import closing
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from hive import compositions as C, m2_model as M, memory_store as MS, research_tools as RT, work_orders as W
from hive import resource_leases as RL
from hive.storage import Store

CSS = "body{font-family:V}\n@font-face{font-family:V;src:url(vt323.ttf)}\n"
QUESTION = "Which font file url does the stylesheet reference?"


def test_complete_research_packet_selects_bound_context_only_for_actual_campaign(tmp_path, monkeypatch):
    root = tmp_path / "state"
    job = W.submit(root, order(site(tmp_path / "gala")))
    seen = []
    def source_call(store, outdir, messages, op, seed, in_limit, out_limit, timeout, **kwargs):
        seen.append((in_limit, kwargs))
        assert in_limit > RL.ROLE_IN and in_limit == M.prompt_bound(messages, kwargs["response_schema"])
        assert kwargs["resident_context"] is True
        assert kwargs["capture_dir"].is_relative_to(outdir)
        return {"status":"ok","content":'{"action":"styles"}',"usage":{"prompt_tokens":5000,"completion_tokens":10},
                "finish":"stop","lease":"simulation","active_s":.01,"outcome":"ok","est_in":in_limit}
    monkeypatch.setattr(M, "source_call", source_call)
    payload = {"allowed_actions":["styles"],"retrieved_procedures":[],"research_sources":[],"context":"e" * 20000}
    with closing(Store(root)) as s:
        monkeypatch.setattr(RL, "campaign_authorization", lambda *a, **k: {"fixture":True})
        with pytest.raises(RuntimeError, match="model/context allowance"):
            C._call(s, job["job_id"], "large-fixture", "proposer", payload)
        assert not seen
        monkeypatch.setattr(RL, "campaign_authorization", lambda *a, **k: {"fixture":False})
        assert C._call(s, job["job_id"], "large-real-profile-simulation", "proposer", payload)["action"] == "styles"
        assert len(seen) == 1


def site(path, font="vt323.ttf", extra=None):
    path.mkdir(parents=True)
    (path / "index.html").write_text('<link rel="stylesheet" href="gala.css">', encoding="utf-8")
    css = CSS.replace("vt323.ttf", font)
    (path / "gala.css").write_text(css, encoding="utf-8")
    (path / ".research").mkdir()
    (path / ".research" / "mirror.css").write_text(css, encoding="utf-8")
    for name, text in (extra or {}).items():
        (path / name).write_text(text, encoding="utf-8")
    return path


def order(path, mode="local"):
    return {"goal": "Audit the linked CSS font references and package this site", "input": str(path),
            "steps": [{"capability": "site.audit"}, {"capability": "site.preview"}],
            "research_sources": ["gala.css", ".research/mirror.css"],
            "composition": {"mode": mode, "knowledge_scope": "related-gala-fixtures", "required_sources": [{"source": "gala.css", "question": QUESTION},
                                                              {"source": ".research/mirror.css", "question": QUESTION}]}}


def simulated(monkeypatch, replies):
    calls = []
    def call(store, outdir, messages, op, seed, *args, **kwargs):
        payload = json.loads(messages[1]["content"])
        calls.append({"op": op, "payload": payload})
        value = replies.pop(0)
        value = value(payload) if callable(value) else value
        return {"status": "ok", "content": json.dumps(value), "usage": {"prompt_tokens": 100, "completion_tokens": 20},
                "finish": "stop", "lease": "simulation", "active_s": .01, "outcome": "ok", "est_in": 100}
    monkeypatch.setattr(M, "source_call", call)
    return calls


def support(payload, contains):
    out = []
    for ev in payload["evidence"]:
        for p in ev["supporting_passages"]:
            if contains in p["passage"]:
                out.append({"evidence_ref": ev["evidence_ref"], "passage_id": p["passage_id"]})
                break
    return out


def test_research_claims_action_procedure_correction_reuse_and_restart(tmp_path, monkeypatch):
    root = tmp_path / "state"
    v1 = site(tmp_path / "gala-v1")
    def first(payload):
        assert {e["source"] for e in payload["evidence"]} == {"gala.css", ".research/mirror.css"}   # fetched before any action
        sup = support(payload, "vt323.ttf")
        return {"action": "styles", "reason": "fetched CSS shows a font url; inspect linked CSS", "procedure_ref": None,
                "claims": [{"claim_id": None, "assertion": "src:url(vt323.ttf)", "basis": "extract", "supports": sup},
                           {"claim_id": None, "assertion": "the page needs vt323.ttf to render its font", "basis": "interpretation", "supports": sup[:1]},
                           {"claim_id": None, "assertion": "forged", "basis": "extract",
                            "supports": [{"evidence_ref": sup[0]["evidence_ref"], "passage_id": "ps-forged"}]}]}
    calls = simulated(monkeypatch, [first, {"verdict": "complete"}, {"action": "package"}, {"verdict": "complete"}])
    j1 = W.submit(root, order(v1))
    done = W.run_job(root, j1["job_id"])
    assert done["state"] == "VERIFIED", done["blocker"]
    comp = done["composition"]
    assert comp["usage"]["source_reads"] == 2 and len(comp["refused_claims"]) == 1   # step 2 revalidated by hash, no refetch
    assert len(calls) == 4
    with closing(Store(root)) as s:
        heads = s.get(MS.CLAIMS)
        extract = next(h for h in heads.values() if h["basis"] == "extract")
        interp = next(h for h in heads.values() if h["basis"] == "interpretation")
        assert extract["status"] == "source_supported" and interp["status"] == "working"
        assert s.read_artifact(extract["current_ref"])["confidence"]["support_groups"] == 1   # mirror does not corroborate
        packet = s.read_artifact(done["steps"][0]["attempts"][0]["packet_ref"])["packet"]
        assert extract["claim_id"] + "@1" in packet["research_basis"]["claims"]   # bound in the actual dispatch
        basis = s.read_artifact(comp["decisions"][0]["research_basis_ref"])
        assert set(basis["source_revisions"]) == {"gala.css", ".research/mirror.css"}
        proc = s.get(MS.PROCEDURES)[s.read_artifact(comp["retained_update"])["procedure_id"]]
        pv = s.read_artifact(proc["current_ref"])
        assert pv["status"] == "checked" and pv["version"] == 1 and pv["check_refs"] and pv["source_episode"] == comp["episode_ref"]
        assert set(pv["dependencies"]["claims"]) == {extract["claim_id"], interp["claim_id"]}
        assert pv["input_parameters"]["sources"] and pv["fallback"] and pv["failure_conditions"] and pv["tool_identity"]["builtin_tools_sha256"]
        assert extract["claim_id"] in {c for c in s.get(MS.CLAIMS) if s.get(MS.CLAIMS)[c]["outcome_reviews"]}

    # later worker, fresh process after restart: compact retrieval through the public CLI
    cli = subprocess.run([sys.executable, "-m", "hive", "--store", str(root), "task", "knowledge", "--text", "vt323"],
                         capture_output=True, text=True, timeout=60)
    assert cli.returncode == 0, cli.stderr
    compact = json.loads(cli.stdout)
    assert {c["status"] for c in compact["claims"]} == {"source_supported", "working"} and compact["procedures"][0]["version"] == 1
    assert "passage" not in cli.stdout and len(cli.stdout) < 8000

    # v2: controlled dependency change; stale claim refreshed + superseded before the affected action
    v2 = site(tmp_path / "gala-v2", font="vt323-2026.ttf")
    def second(payload):
        stale = {c["claim_id"]: c for c in payload["claims"]}
        assert stale[extract["claim_id"]]["status"] == "unsupported_at_revision" and stale[extract["claim_id"]]["version"] == 2
        proc_ref = next(p["ref"] for p in payload["retrieved_procedures"] if p.get("applicable") is False)
        sup = support(payload, "vt323-2026.ttf")
        return {"action": "styles", "reason": "refreshed CSS names vt323-2026.ttf", "procedure_ref": proc_ref,
                "claims": [{"claim_id": extract["claim_id"], "assertion": "src:url(vt323-2026.ttf)", "basis": "extract", "supports": sup},
                           {"claim_id": interp["claim_id"], "assertion": "the page needs vt323-2026.ttf to render its font",
                            "basis": "interpretation", "supports": sup[:1]}]}
    simulated(monkeypatch, [second, {"verdict": "complete"}, {"action": "package"}, {"verdict": "complete"}])
    j2 = W.submit(root, order(v2))
    done2 = W.run_job(root, j2["job_id"])
    assert done2["state"] == "VERIFIED", done2["blocker"]
    c2 = done2["composition"]
    assert c2["reuse_kind"] == "model_directed_adaptation" and c2["reuse"] == "model_assisted_reuse"
    assert {r["claim_id"] for r in c2["refreshed_claims"]} == {extract["claim_id"], interp["claim_id"]}
    with closing(Store(root)) as s:
        h = s.get(MS.CLAIMS)[extract["claim_id"]]
        assert h["version"] == 3 and h["status"] == "source_supported" and "vt323-2026" in h["assertion"]
        assert s.read_artifact(h["versions"][0])["assertion"] == "src:url(vt323.ttf)"   # history kept
        packet = s.read_artifact(done2["steps"][0]["attempts"][0]["packet_ref"])["packet"]
        assert extract["claim_id"] + "@3" in packet["research_basis"]["claims"]
        proc2 = s.get(MS.PROCEDURES)[pv["procedure_id"]]
        assert proc2["version"] == 2 and s.read_artifact(proc2["current_ref"])["parent"] == proc["current_ref"]
        assert [a["reuse_kind"] for a in proc2["applications"]] == ["origin", "model_directed_adaptation"]
        assert s.read_artifact(j1["definition_ref"])["order"]["input"] == str(v1.absolute())   # old task input untouched

    # v3: deterministic replay on a related input with unchanged dependencies -> parameterized reuse, no model call
    v3 = site(tmp_path / "gala-v3", font="vt323-2026.ttf", extra={"about.html": "<p>about</p>"})
    simulated(monkeypatch, [])
    done3 = W.run_job(root, W.submit(root, order(v3, mode="replay"))["job_id"])
    assert done3["state"] == "VERIFIED", done3["blocker"]
    assert done3["composition"]["reuse_kind"] == "parameterized_reuse" and done3["usage"]["model_calls"] == 0
    # exact copy of v2 -> exact replay
    v4 = tmp_path / "gala-v4"
    shutil.copytree(v2, v4)
    done4 = W.run_job(root, W.submit(root, order(v4, mode="replay"))["job_id"])
    assert done4["state"] == "VERIFIED" and done4["composition"]["reuse_kind"] == "exact_replay"

    # stale replay: old-revision input refreshes, supersedes, then declines reuse instead of falling through
    v5 = site(tmp_path / "gala-v5")
    done5 = W.run_job(root, W.submit(root, order(v5, mode="replay"))["job_id"])
    assert done5["state"] == "BLOCKED" and "replay refused after refresh" in done5["blocker"]
    assert done5["steps"][0]["attempts"] == [] and done5["composition"]["declined_reuse"]


def test_source_change_at_dispatch_boundary_refuses_the_stale_effect(tmp_path, monkeypatch):
    root = tmp_path / "state"
    v1 = site(tmp_path / "gala-v1")
    simulated(monkeypatch, [{"action": "styles", "reason": "r", "procedure_ref": None}])
    original = C.before_tool
    def mutate(s, jid):
        (v1 / "gala.css").write_text(CSS.replace("vt323", "other"), encoding="utf-8")
        return original(s, jid)
    monkeypatch.setattr(C, "before_tool", mutate)
    done = W.run_job(root, W.submit(root, order(v1))["job_id"])
    assert done["state"] == "BLOCKED" and "changed" in done["blocker"]
    assert done["steps"][0]["attempts"] == []


@pytest.mark.parametrize("moved", ["claim", "tool"])
def test_semantic_basis_change_at_dispatch_refuses_effect(tmp_path, monkeypatch, moved):
    root = tmp_path / "state"
    v1 = site(tmp_path / "gala-v1")
    def answer(payload):
        return {"action": "styles", "claims": [{"claim_id": None, "assertion": "src:url(vt323.ttf)",
                "basis": "extract", "supports": support(payload, "vt323.ttf")} ]}
    simulated(monkeypatch, [answer])
    original = C.before_tool
    def mutate(s, jid):
        if moved == "claim":
            head = next(iter(s.get(MS.CLAIMS).values()))
            rec = s.read_artifact(head["current_ref"])
            evidence = {p["evidence_ref"]: s.read_artifact(p["evidence_ref"]) for p in rec["supports"]}
            MS.claim_version(s, assertion="src:url(", basis="extract", supports=[{k:p[k] for k in ("evidence_ref", "passage_id")} for p in rec["supports"]],
                             evidence_by_ref=evidence, applicability=rec["applicability"], claim_id=head["claim_id"], expected_version=head["version"])
        else:
            identity = C._tool_identity
            monkeypatch.setattr(C, "_tool_identity", lambda *a: {**identity(*a), "reader_sha256": "0" * 64})
        return original(s, jid)
    monkeypatch.setattr(C, "before_tool", mutate)
    done = W.run_job(root, W.submit(root, order(v1))["job_id"])
    assert done["state"] == "BLOCKED" and "changed at the dispatch boundary" in done["blocker"]
    assert done["steps"][0]["attempts"] == []


def test_unrelated_scope_does_not_retrieve_or_refresh_claim(tmp_path, monkeypatch):
    root = tmp_path / "state"
    first = site(tmp_path / "gala-v1")
    def answer(payload):
        return {"action": "styles", "claims": [{"claim_id": None, "assertion": "src:url(vt323.ttf)",
                "basis": "extract", "supports": support(payload, "vt323.ttf")} ]}
    simulated(monkeypatch, [answer, {"verdict": "complete"}, {"action": "package"}, {"verdict": "complete"}])
    done = W.run_job(root, W.submit(root, order(first))["job_id"])
    assert done["state"] == "VERIFIED"
    second = site(tmp_path / "unrelated", font="vt323-2026.ttf")
    other = order(second)
    other["composition"]["knowledge_scope"] = "unrelated-project"
    def isolated(payload):
        assert not payload.get("claims")
        return {"action": "styles"}
    simulated(monkeypatch, [isolated, {"verdict": "complete"}, {"action": "package"}, {"verdict": "complete"}])
    job = W.submit(root, other)
    assert job["composition"]["retrieved_claims"] == []
    assert W.run_job(root, job["job_id"])["state"] == "VERIFIED"
    with closing(Store(root)) as s:
        head = next(iter(s.get(MS.CLAIMS).values()))
        assert head["version"] == 1 and "vt323.ttf" in head["assertion"]


def test_required_source_failure_blocks_and_is_retained(tmp_path, monkeypatch):
    root = tmp_path / "state"
    v1 = site(tmp_path / "gala-v1")
    (v1 / ".research" / "mirror.css").unlink()
    simulated(monkeypatch, [])
    done = W.run_job(root, W.submit(root, order(v1))["job_id"])
    assert done["state"] == "BLOCKED" and "required research source unavailable" in done["blocker"]
    with closing(Store(root)) as s:
        failed = [s.read_artifact(r) for r in done["composition"]["failed_reads"]]
    assert failed and failed[0]["source"] == ".research/mirror.css" and failed[0]["required"]


def test_existing_shown_claim_is_bound_even_without_new_claims_or_procedure(tmp_path, monkeypatch):
    root = tmp_path / "state"
    v1 = site(tmp_path / "gala-v1")
    def create(payload):
        return {"action": "styles", "claims": [{"claim_id": None, "assertion": "src:url(vt323.ttf)",
                "basis": "extract", "supports": support(payload, "vt323.ttf")} ]}
    simulated(monkeypatch, [create, {"verdict": "complete"}, {"action": "package"}, {"verdict": "complete"}])
    assert W.run_job(root, W.submit(root, order(v1))["job_id"])["state"] == "VERIFIED"
    v2 = site(tmp_path / "gala-v2")
    def use_existing(payload):
        assert payload["claims"][0]["version"] == 1
        return {"action": "styles", "claims": [], "procedure_ref": None}
    simulated(monkeypatch, [use_existing])
    original = C.before_tool
    def correct(s, jid):
        head = next(iter(s.get(MS.CLAIMS).values()))
        rec = s.read_artifact(head["current_ref"])
        evidence = {p["evidence_ref"]: s.read_artifact(p["evidence_ref"]) for p in rec["supports"]}
        MS.claim_version(s, assertion="src:url(", basis="extract", supports=[{k:p[k] for k in ("evidence_ref", "passage_id")} for p in rec["supports"]],
                         evidence_by_ref=evidence, applicability=rec["applicability"], claim_id=head["claim_id"], expected_version=1)
        return original(s, jid)
    monkeypatch.setattr(C, "before_tool", correct)
    done = W.run_job(root, W.submit(root, order(v2))["job_id"])
    assert done["state"] == "BLOCKED" and "claim" in done["blocker"] and "changed" in done["blocker"]
    assert done["steps"][0]["attempts"] == []


def test_https_evidence_is_live_only_within_the_fetching_generation(tmp_path, monkeypatch):
    url = "https://www.w3.org/TR/CSS2/syndata.html"
    real = RT.read_source
    def fake(source, input_root, question, timeout=15):
        assert source == url
        rec = real("doc.txt", input_root, question, timeout=timeout)
        rec.update(source=url, resolved_url=url, resolved_source=url, canonical_origin=RT._origin(url), transport="https")
        return rec
    monkeypatch.setattr(RT, "read_source", fake)
    root = tmp_path / "state"
    v1 = site(tmp_path / "gala-v1", extra={"doc.txt": "The src descriptor names a font resource by url."})
    o = {**order(v1), "research_sources": [url], "composition": {"mode": "replay", "required_sources": [url]}}
    simulated(monkeypatch, [])
    done = W.run_job(root, W.submit(root, o)["job_id"])
    assert done["state"] == "VERIFIED", done["blocker"]
    assert done["composition"]["usage"]["source_reads"] == 1   # fetched once, reused in the same generation
    o2 = {**o, "input": str(site(tmp_path / "gala-v2", extra={"doc.txt": "The src descriptor names a font resource by url."}))}
    again = W.run_job(root, W.submit(root, o2)["job_id"])
    assert again["composition"]["usage"]["source_reads"] == 1   # a new job re-fetches; old fetch is not live for it


# ---------------------------------------------------------------- P08: explicit retained-procedure selection and preferred-actions applicability
FRESH_FONT = "vt323-2026.ttf"


@pytest.fixture(scope="module")
def history(tmp_path_factory):
    """One store with the real P06 history: v1 origin (claims), v2 model-directed adaptation (claims superseded), then a NEWER weak origin (use_memory=False: no claim dependencies) so the head is
    newer than the dependency-rich versions; plus a retained procedure of a foreign tool family. Simulated decisions only; no live model."""
    mp, base = pytest.MonkeyPatch(), tmp_path_factory.mktemp("p08-procedures")
    root = base / "state"
    try:
        import time   # module-scoped: reproduce the suite's autouse isolation (tests/conftest.py) so no test touches the canonical accounting store
        lim = base / "limits.json"
        lim.write_text(json.dumps({"t0": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "total": 100000, "day_caps": [100000] * 5, "ledger": str(base / "attempts.jsonl")}), encoding="utf-8")
        mp.setenv("HIVE_RUNTIME_PROFILE", "development"); mp.setenv("HIVE_RESOURCE_FIXTURE", "1"); mp.setenv("HIVE_CAMPAIGN_LIMITS", str(lim))
        M.init_attempts()
        def first(payload):
            sup = support(payload, "vt323.ttf")
            return {"action": "styles", "reason": "r", "procedure_ref": None,
                    "claims": [{"claim_id": None, "assertion": "src:url(vt323.ttf)", "basis": "extract", "supports": sup},
                               {"claim_id": None, "assertion": "the page needs vt323.ttf to render its font", "basis": "interpretation", "supports": sup[:1]}]}
        simulated(mp, [first, {"verdict": "complete"}, {"action": "package"}, {"verdict": "complete"}])
        d1 = W.run_job(root, W.submit(root, order(site(base / "gala-v1")))["job_id"])
        assert d1["state"] == "VERIFIED", d1["blocker"]
        with closing(Store(root)) as s:
            heads = s.get(MS.CLAIMS)
            ext = next(h for h in heads.values() if h["basis"] == "extract")["claim_id"]
            itp = next(h for h in heads.values() if h["basis"] == "interpretation")["claim_id"]
        def second(payload):
            proc = next(p["ref"] for p in payload["retrieved_procedures"] if p.get("applicable") is False)
            sup = support(payload, FRESH_FONT)
            return {"action": "styles", "reason": "r", "procedure_ref": proc,
                    "claims": [{"claim_id": ext, "assertion": "src:url(vt323-2026.ttf)", "basis": "extract", "supports": sup},
                               {"claim_id": itp, "assertion": "the page needs vt323-2026.ttf to render its font", "basis": "interpretation", "supports": sup[:1]}]}
        simulated(mp, [second, {"verdict": "complete"}, {"action": "package"}, {"verdict": "complete"}])
        d2 = W.run_job(root, W.submit(root, order(site(base / "gala-v2", font=FRESH_FONT)))["job_id"])
        assert d2["state"] == "VERIFIED", d2["blocker"]
        weak = {**order(site(base / "gala-weak", font=FRESH_FONT))}
        weak["composition"] = {**weak["composition"], "use_memory": False}
        simulated(mp, [{"action": "styles", "reason": "r", "procedure_ref": None}, {"verdict": "complete"}, {"action": "package"}, {"verdict": "complete"}])
        wjob = W.run_job(root, W.submit(root, weak)["job_id"])
        assert wjob["state"] == "VERIFIED", wjob["blocker"]
        other = {"goal": "Audit only", "input": str(site(base / "other")), "steps": [{"capability": "site.audit"}], "composition": {"mode": "replay"}}
        ojob = W.run_job(root, W.submit(root, other)["job_id"])
        assert ojob["state"] == "VERIFIED", ojob["blocker"]
        with closing(Store(root)) as s:
            recs = s.get(C.PREFIX + "family/" + wjob["composition"]["family"])["procedures"]
            foreign = s.get(C.PREFIX + "family/" + ojob["composition"]["family"])["procedures"][-1]
            pid = s.read_artifact(recs[0])["procedure_id"]
            versions = s.get(MS.PROCEDURES)[pid]["versions"]
        assert len(recs) == 3 and len(versions) == 3
        return {"root": root, "r1": recs[0], "r2": recs[1], "r3": recs[2], "foreign": foreign, "pid": pid, "versions": versions, "family": wjob["composition"]["family"]}
    finally:
        mp.undo()


def fresh_state(history, tmp_path):
    root = tmp_path / "state"
    shutil.copytree(history["root"], root)
    return root


def selected_order(tmp_path, ref, name="gala-new", font=FRESH_FONT, **cfg):
    o = order(site(tmp_path / name, font=font, extra={"about.html": "<p>about</p>"}), mode="replay")
    o["composition"] = {**o["composition"], "procedure_ref": ref, **cfg}
    return o


def test_selected_historical_dependency_rich_version_beats_the_newer_weak_origin_without_a_model(history, tmp_path, monkeypatch):
    root = fresh_state(history, tmp_path)
    simulated(monkeypatch, [])   # any model call would fail: the replay is deterministic
    with closing(Store(root)) as s:
        head = s.get(MS.PROCEDURES)[history["pid"]]
        rec1, rec2, rec3 = (s.read_artifact(history[k]) for k in ("r1", "r2", "r3"))
    assert head["current_ref"] == history["versions"][-1] == rec3["procedure_ref"] and rec2["procedure_ref"] == history["versions"][1] and not rec3["depends_on_claims"] and rec2["depends_on_claims"]
    done = W.run_job(root, W.submit(root, selected_order(tmp_path, history["r2"]))["job_id"])
    assert done["state"] == "VERIFIED", done["blocker"]
    c = done["composition"]
    assert c["selected_procedure"] == history["r2"] == c["used_procedure"] and c["reuse_kind"] == "parameterized_reuse" and done["usage"]["model_calls"] == 0
    assert c["retrieved"] == [history["r2"]]   # only the selected version was in play: the newer head is never substituted
    assert [d["step"] for d in c["decisions"] if "action" in d] == [0, 1] and all(d.get("procedure_selected") == history["r2"] for d in c["decisions"] if "action" in d)
    with closing(Store(root)) as s:
        for d in (d for d in c["decisions"] if "action" in d):   # both steps bound to the ORIGINAL dependencies and the live head
            basis = s.read_artifact(d["research_basis_ref"])
            assert basis["procedure"]["ref"] == history["r2"] and basis["procedure"]["version"] == 2 and basis["reuse_kind"] == "parameterized_reuse"
            assert basis["claims"] and {x["claim_id"] for x in basis["claims"]} == set(rec2["depends_on_claims"]) and basis["procedure_head"] == head["current_ref"] != rec2["procedure_ref"]
    # control: the same kind of order WITHOUT a selector takes the newest retained version (memories[-1]), not the dependency-rich one
    with closing(Store(root)) as s:
        newest = s.get(C.PREFIX + "family/" + history["family"])["procedures"][-1]
    simulated(monkeypatch, [])
    ctl = order(site(tmp_path / "gala-control", font=FRESH_FONT, extra={"about.html": "<p>c</p>"}), mode="replay")
    again = W.run_job(root, W.submit(root, ctl)["job_id"])
    assert again["state"] == "VERIFIED" and again["composition"]["used_procedure"] == newest != history["r2"] and "selected_procedure" not in again["composition"]


def test_selected_procedure_that_is_stale_is_refused_with_no_default_fallback(history, tmp_path, monkeypatch):
    root = fresh_state(history, tmp_path)
    calls = simulated(monkeypatch, [])
    done = W.run_job(root, W.submit(root, selected_order(tmp_path, history["r2"], font="vt323.ttf"))["job_id"])   # old font: the claims behind r2 are not fresh on this input
    assert done["state"] == "BLOCKED" and "selected procedure refused after refresh" in done["blocker"] and "no other version or default action" in done["blocker"]
    assert done["steps"][0]["attempts"] == [] and done["composition"]["declined_reuse"][0]["selected"] == history["r2"] and "used_procedure" not in done["composition"] and not calls


@pytest.mark.parametrize("moved", ["source", "claim", "tool", "head"])
def test_selected_procedure_basis_change_before_the_effect_refuses_it(history, tmp_path, monkeypatch, moved):
    root = fresh_state(history, tmp_path)
    inp = tmp_path / "gala-new"
    o = selected_order(tmp_path, history["r2"])
    simulated(monkeypatch, [])
    original = C.before_tool
    def mutate(s, jid):
        if moved == "source":
            (inp / "gala.css").write_text(CSS.replace("vt323", "other"), encoding="utf-8")
        elif moved == "claim":
            head = next(h for h in s.get(MS.CLAIMS).values() if h["basis"] == "extract")
            rec = s.read_artifact(head["current_ref"])
            evidence = {p["evidence_ref"]: s.read_artifact(p["evidence_ref"]) for p in rec["supports"]}
            MS.claim_version(s, assertion="src:url(", basis="extract", supports=[{k: p[k] for k in ("evidence_ref", "passage_id")} for p in rec["supports"]],
                             evidence_by_ref=evidence, applicability=rec["applicability"], claim_id=head["claim_id"], expected_version=head["version"])
        elif moved == "tool":
            identity = C._tool_identity
            monkeypatch.setattr(C, "_tool_identity", lambda *a: {**identity(*a), "reader_sha256": "0" * 64})
        else:   # a newer procedure version is registered after the decision
            head = s.get(MS.PROCEDURES)[history["pid"]]
            rec = s.read_artifact(head["current_ref"])
            contract = {k: v for k, v in rec.items() if k not in {"schema", "version", "parent", "status", "source_episode", "source_job", "check_refs", "at"}}
            MS.procedure_version(s, dict(contract, failure_conditions=contract["failure_conditions"] + ["moved head"]), {"job_id": "wo-head-moved", "episode_ref": rec["source_episode"], "check_refs": []})
        return original(s, jid)
    monkeypatch.setattr(C, "before_tool", mutate)
    done = W.run_job(root, W.submit(root, o)["job_id"])
    assert done["state"] == "BLOCKED" and "changed at the dispatch boundary" in done["blocker"], done["blocker"]
    assert done["steps"][0]["attempts"] == []


def preferred_recipe(root, family_state_job_recipe_ref, actions):
    with closing(Store(root)) as s:
        recipe = {**s.read_artifact(family_state_job_recipe_ref), "mode": "replay", "preferred_actions": actions, "parent": family_state_job_recipe_ref}
        ref = s.put_artifact(recipe)
        recipes = s.get(C.PREFIX + "recipes", {})
        recipes[ref] = recipe
        s.set(C.PREFIX + "recipes", recipes)
    return ref


def recipe_of(root, history):
    with closing(Store(root)) as s:
        return s.read_artifact(history["r2"])["recipe_ref"]


def test_preferred_actions_without_a_selected_procedure_are_a_bound_candidate_not_qualified_reuse(history, tmp_path, monkeypatch):
    root = fresh_state(history, tmp_path)
    ref = preferred_recipe(root, recipe_of(root, history), ["styles", "package"])
    simulated(monkeypatch, [])
    o = order(site(tmp_path / "gala-new", font=FRESH_FONT, extra={"about.html": "<p>x</p>"}), mode="replay")
    o["composition"]["recipe_ref"] = ref
    done = W.run_job(root, W.submit(root, o)["job_id"])
    assert done["state"] == "VERIFIED", done["blocker"]
    assert done["usage"]["model_calls"] == 0
    c = done["composition"]
    assert c["reuse"] == "candidate_procedure_reuse" and "used_procedure" not in c and "reuse_kind" not in c   # no qualified procedure reuse is claimed
    ds = [d for d in c["decisions"] if "action" in d]
    assert [d["action"] for d in ds] == ["styles", "package"] and all(d["research_basis_ref"] and d["reuse_kind"] == "candidate_preferred_actions" for d in ds) and ds[0]["applicable_unselected"]
    with closing(Store(root)) as s:
        b = s.read_artifact(ds[0]["research_basis_ref"])
        assert b["procedure"] is None and set(b["source_revisions"]) == {"gala.css", ".research/mirror.css"} and b["tool_identity"]


@pytest.mark.parametrize("moved", ["source", "tool"])
def test_preferred_actions_cannot_bypass_a_stale_research_source_or_tool(history, tmp_path, monkeypatch, moved):
    root = fresh_state(history, tmp_path)
    ref = preferred_recipe(root, recipe_of(root, history), ["styles", "package"])
    inp = tmp_path / "gala-new"
    o = order(site(inp, font=FRESH_FONT, extra={"about.html": "<p>x</p>"}), mode="replay")
    o["composition"]["recipe_ref"] = ref
    simulated(monkeypatch, [])
    original = C.before_tool
    def mutate(s, jid):
        if moved == "source":
            (inp / "gala.css").write_text(CSS.replace("vt323", "other"), encoding="utf-8")
        else:
            identity = C._tool_identity
            monkeypatch.setattr(C, "_tool_identity", lambda *a: {**identity(*a), "reader_sha256": "0" * 64})
        return original(s, jid)
    monkeypatch.setattr(C, "before_tool", mutate)
    done = W.run_job(root, W.submit(root, o)["job_id"])
    assert done["state"] == "BLOCKED" and "changed at the dispatch boundary" in done["blocker"] and done["steps"][0]["attempts"] == []


def test_preferred_actions_over_only_stale_procedures_are_refused_like_any_research_replay(history, tmp_path, monkeypatch):
    root = fresh_state(history, tmp_path)
    ref = preferred_recipe(root, recipe_of(root, history), ["styles", "package"])
    simulated(monkeypatch, [])
    o = order(site(tmp_path / "gala-old", font="vt323.ttf"), mode="replay")   # the dependencies moved on: nothing retained is applicable
    o["composition"]["recipe_ref"] = ref
    done = W.run_job(root, W.submit(root, o)["job_id"])
    assert done["state"] == "BLOCKED" and "replay refused after refresh" in done["blocker"] and "do not bypass applicability" in done["blocker"]
    assert done["steps"][0]["attempts"] == [] and done["composition"]["declined_reuse"]


def test_invalid_foreign_tampered_or_conflicting_procedure_selectors_fail_closed(history, tmp_path):
    root = fresh_state(history, tmp_path)
    def submit(ref, **cfg):
        return W.submit(root, selected_order(tmp_path, ref, name="gala-" + str(abs(hash((str(ref), tuple(cfg))))), **cfg))
    for bad in ("", "not-a-ref", 7, "artifacts/" + "0" * 64 + ".json"):
        with pytest.raises(ValueError):
            submit(bad)
    with pytest.raises(ValueError, match="registered retained procedure"):
        submit(history["foreign"])                      # a retained procedure of another tool family
    with closing(Store(root)) as s:
        version_ref = s.read_artifact(history["r2"])["procedure_ref"]
        forged = s.put_artifact({**s.read_artifact(history["r2"]), "note": "forged but digest-valid"})
    with pytest.raises(ValueError, match="registered retained procedure"):
        submit(version_ref)                             # a procedure-memory version is not a retained family procedure
    with pytest.raises(ValueError, match="registered retained procedure"):
        submit(forged)                                  # unregistered artifact with a valid digest
    with pytest.raises(ValueError, match="different knowledge scope"):
        W.submit(root, {**selected_order(tmp_path, history["r2"], name="gala-scope"), "composition": {**selected_order(tmp_path, history["r2"], name="gala-scope2")["composition"], "knowledge_scope": "elsewhere"}})
    for cfg, msg in (({"use_memory": False}, "replay mode with memory"), ({"mode": "local"}, "replay mode with memory")):
        with pytest.raises(ValueError, match=msg):
            submit(history["r2"], **cfg)
    target = root / history["r1"]
    target.write_bytes(target.read_bytes() + b" ")      # tamper a registered, otherwise valid selection
    with pytest.raises(ValueError, match="digest"):
        submit(history["r1"])
    assert submit(history["r2"])["job_id"].startswith("wo-")   # an untouched registered selection is still accepted
