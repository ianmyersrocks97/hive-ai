"""P03 harness adapter. Unit tests are pure; the OpenCode tests run the REAL installed opencode CLI against a scripted loopback STUB upstream (no real model, no :1234, no network)
through the real harness_proxy, with fixture disk accounting on a temp store. They skip when opencode is not installed."""
import json, os, time
from pathlib import Path
import pytest
from hive import harness_adapter as HA
from hive import disk_admission as DA
from hive.storage import Store
from test_harness_proxy import Upstream, Adm, MODEL

TARGET = "def add(a, b):\n    return a - b\n"
CHECK = "import target\nassert target.add(2, 3) == 5, 'add is wrong'\nprint('CHECK OK')\n"


def make_src(tmp_path):
    src = tmp_path / "src"; src.mkdir()
    (src / "target.py").write_bytes(TARGET.encode()); (src / "other.py").write_bytes(b"x = 1\n"); (src / "check.py").write_bytes(CHECK.encode())
    return src


def mkreq(src, route="opencode-local", **kw):
    a = dict(task_id="T1", requirement_revision="r1", operation_id="T1:r1:propose#1", source_dir=src, allowed_files=["target.py"], packet_ref="art:abc", packet_text="Fix add() so check.py passes.",
             route=route, fence={"owner": "sw-1", "generation": 3}, deadline_ts=time.time() + 150)
    a.update(kw); return HA.request_from_source(**a)


# ------------------------------------------------------------------ request identity
def test_request_binds_identity_digest_changes_with_every_field_and_validates(tmp_path):
    src = make_src(tmp_path); r = mkreq(src)
    assert r.operation_id != r.invocation_id and r.invocation_id.startswith(r.operation_id + "#inv-") and r.execution_owner == "" and HA._exec_owner(r) == "hive"
    assert HA.HarnessRequest(**{**r.body(), "generation": 4}).digest != r.digest and HA.HarnessRequest(**{**r.body(), "requirement_revision": "r2"}).digest != r.digest
    assert mkreq(src).invocation_id != r.invocation_id                                 # a retry mints a NEW invocation for the SAME operation
    base = r.body()
    for bad in ({"route": "opencode"}, {"operation_id": base["invocation_id"]}, {"allowed_files": ("../x.py",)}, {"allowed_files": ("/abs.py",)}, {"allowed_files": ("a.py", "a.py")}, {"allowed_files": (".hive/x",)},
                {"allowed_files": ()}, {"deadline_ts": time.time() - 1}, {"deadline_ts": float("inf")}, {"deadline_ts": float("nan")}, {"base_hash": "zz"}, {"model": "lmstudio/other"}, {"execution_owner": "t3"}, {"generation": -1}, {"owner": " "}):
        with pytest.raises(HA.RequestInvalid): HA.HarnessRequest(**{**base, **bad, **({"allowed_files": tuple(bad["allowed_files"])} if "allowed_files" in bad else {})}).validate()
    assert HA._exec_owner(mkreq(src, route="t3-codex")) == "t3" and HA._exec_owner(mkreq(src, route="t3-claude")) == "t3"


# ------------------------------------------------------------------ late / stale results never mutate the projection
def test_late_and_invalid_results_are_recorded_but_never_current(tmp_path):
    src = make_src(tmp_path); req = mkreq(src); base = {"target.py": TARGET}
    new = TARGET.replace("a - b", "a + b")
    good = HA.build_result(req, status="OK", edits=HA.edits_from_changes(base, {"target.py": new}), resulting=HA.resulting_hash({"target.py": new}, req.allowed_files))
    cur = HA.current_of(req); frozen = json.dumps(cur, sort_keys=True)
    assert HA.check_result(req, good, cur, base_texts=base) == ("CURRENT", [])
    for k, v in (("generation", 4), ("owner", "sw-2"), ("requirement_revision", "r2"), ("invocation_id", req.invocation_id + "x"), ("operation_id", "other")):
        verdict, why = HA.check_result(req, good, dict(cur, **{k: v}), base_texts=base); assert verdict == "LATE" and k in why[0]
    wrong_hash = dict(good, resulting_hash="0" * 64)
    assert HA.check_result(req, wrong_hash, cur, base_texts=base)[0] == "INVALID"
    assert HA.check_result(req, dict(good, request_digest="1" * 64), cur)[0] == "INVALID" and HA.check_result(req, dict(good, edits=[{"file": "other.py", "find": "x = 1\n", "replace": "x = 2\n"}]), cur)[0] == "INVALID"
    assert HA.check_result(req, dict(good, invocation_id="someone-else"), cur)[0] == "INVALID"            # a reply for another invocation can never be matched to this request
    ref = HA.record_late(tmp_path / "ev", req, good, "LATE", ["generation moved"]); rec = json.loads((tmp_path / "ev" / "late-results.jsonl").read_text().splitlines()[-1])
    assert ref.endswith(rec["result_digest"][:16]) and rec["request_digest"] == req.digest and rec["verdict"] == "LATE"
    assert json.dumps(cur, sort_keys=True) == frozen                              # evidence recording took no part in any projection
    v, res = HA.execute(req, lambda r: dict(good), current=lambda: dict(cur, generation=9), evidence_dir=tmp_path / "ev2", base_texts=base)
    assert v == "LATE" and res["evidence_ref"] and (tmp_path / "ev2" / "late-results.jsonl").exists()


# ------------------------------------------------------------------ exact hashes, scope, patch
def test_workspace_diff_scope_exact_hash_and_patch(tmp_path):
    src = make_src(tmp_path); req = mkreq(src); ws = tmp_path / "ws"
    base = HA.stage_workspace(src, ws, max_bytes=1 << 20)
    assert set(base) == {"target.py", "other.py", "check.py"} and HA.files_hash(ws, ["target.py"]) == req.base_hash
    (ws / "target.py").write_bytes(TARGET.replace("a - b", "a + b").encode()); (ws / "__pycache__").mkdir(); (ws / "__pycache__/x.pyc").write_bytes(b"x"); (ws / ".hive").mkdir(); (ws / ".hive/task.md").write_text("t")
    ch = HA.collect_changes(base, ws, ["target.py"])
    assert ch["changed"] == {"target.py": TARGET.replace("a - b", "a + b")} and ch["outside"] == [".hive/task.md", "__pycache__/x.pyc"] and ch["binary"] == []
    bt = {"target.py": TARGET}; edits = HA.edits_from_changes(bt, ch["changed"])
    assert edits == [{"file": "target.py", "find": TARGET, "replace": TARGET.replace("a - b", "a + b")}]            # the EXISTING source edit shape: whole-file find/replace
    assert HA.apply_edits(bt, edits) == ch["changed"] and "-    return a - b\n+    return a + b" in HA.patch_text(bt, ch["changed"])
    assert HA.resulting_hash(ch["changed"], ["target.py"]) != req.base_hash and HA.resulting_hash(ch["changed"], ["target.py"]) == HA.files_hash(ws, ["target.py"])
    (ws / "other.py").write_text("x = 2\n"); (ws / "new.txt").write_text("n"); (ws / "check.py").unlink()
    ch = HA.collect_changes(base, ws, ["target.py"]); assert ch["outside"] == [".hive/task.md", "__pycache__/x.pyc", "check.py", "new.txt", "other.py"]
    with pytest.raises(HA.RequestInvalid): HA.stage_workspace(src, tmp_path / "ws2", max_bytes=10)
    with pytest.raises(HA.RequestInvalid): HA.apply_edits(bt, [{"file": "target.py", "find": "stale", "replace": "z"}])


def test_long_prompt_is_an_explicit_task_file_that_must_be_bound(tmp_path):
    src = make_src(tmp_path); req = mkreq(src, packet_text="p"); ws = tmp_path / "ws"; base = HA.stage_workspace(src, ws, max_bytes=1 << 20)
    p = HA.build_prompt(req, "z" * 20000, workspace=ws)
    assert "task.md" in p and len((ws / ".hive/task.md").read_text()) > 20000 and HA.collect_changes(base, ws, req.allowed_files)["outside"] == [".hive/task.md"]


# ------------------------------------------------------------------ config + environment isolation
def test_opencode_config_is_deny_by_default_loopback_only_and_has_no_mcp_plugin_or_snapshot():
    c = HA.opencode_config(base_url="http://127.0.0.1:5555/v1", token="tok", allowed_files=["src/a.py"], check_commands=["python check.py"])
    assert c["mcp"] == {} and c["plugin"] == [] and c["snapshot"] is False and c["lsp"] is False and c["share"] == "disabled" and c["autoupdate"] is False
    assert list(c["provider"]) == ["lmstudio"] and c["enabled_providers"] == ["lmstudio"] and c["provider"]["lmstudio"]["options"]["baseURL"] == "http://127.0.0.1:5555/v1" and c["model"] == HA.MODEL
    p = c["permission"]; assert p["*"] == "deny" and p["external_directory"] == "deny" and p["bash"] == {"*": "ask", "python check.py": "allow"}
    assert p["edit"]["*"] == "ask" and p["edit"]["src/a.py"] == "allow" and list(p["edit"])[0] == "*"                 # last match wins: the broad rule comes FIRST
    assert "webfetch" not in p and "task" not in p and p["read"] == "allow"


def test_native_child_env_is_a_whitelist_without_secrets_home_or_global_config(tmp_path):
    base = {"PATH": "P", "SystemRoot": "R", "USERPROFILE": "C:/Users/x", "APPDATA": "A", "NVIDIA_API_KEY": "secret", "ANTHROPIC_API_KEY": "s2", "HOME": "H", "OPENAI_API_KEY": "s3", "OPENCODE_CONFIG": "global"}
    env = HA.isolation_env(tmp_path / "inv", tmp_path / "inv/opencode.json", base)
    assert not (set(env) & {"NVIDIA_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"}) and env["OPENCODE_CONFIG"].endswith("opencode.json")
    assert all(str(tmp_path) in env[k] for k in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "TEMP", "TMP", "OPENCODE_TEST_HOME", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"))
    assert env["OPENCODE_PURE"] == "1" and env["OPENCODE_DISABLE_PROJECT_CONFIG"] == "1" and env["OPENCODE_DISABLE_MODELS_FETCH"] == "1" and env["OPENCODE_DISABLE_EXTERNAL_SKILLS"] == "1"


def test_native_python_home_resolves_inside_admitted_invocation(tmp_path):
    import subprocess, sys
    inv = tmp_path / "inv"; HA.make_dirs(inv)
    env = HA.isolation_env(inv, inv / "opencode.json")
    child = subprocess.run([sys.executable, "-B", "-c", "from pathlib import Path; print(Path.home())"], env=env, cwd=inv, capture_output=True, text=True, check=True)
    assert Path(child.stdout.strip()).resolve() == (inv / "home").resolve()


def test_nested_git_files_are_sized_staged_and_checked(tmp_path):
    src = make_src(tmp_path)
    (src / "nested/.git").mkdir(parents=True)
    (src / "nested/.git/config").write_bytes(b"nested bytes")
    (src / ".git").mkdir(); (src / ".git/config").write_bytes(b"root metadata excluded")
    expected = sum((src / rel).stat().st_size for rel in HA.tree_hashes(src))
    assert HA.tree_bytes(src) == expected
    dest = tmp_path / "dest"
    hashes = HA.stage_workspace(src, dest, max_bytes=expected)
    assert "nested/.git/config" in hashes and ".git/config" not in hashes
    (dest / "nested/.git/config").write_bytes(b"changed")
    assert HA.collect_changes(hashes, dest, ["target.py"])["outside"] == ["nested/.git/config"]


def test_parse_events_reads_session_steps_tools_native_tokens_and_rejections():
    lines = [{"type": "step_start", "sessionID": "ses_1", "part": {}},
             {"type": "tool_use", "sessionID": "ses_1", "part": {"tool": "edit", "state": {"status": "error", "input": {"filePath": "o.py"}, "error": "The user rejected permission to use this specific tool call."}}},
             {"type": "step_finish", "sessionID": "ses_1", "part": {"tokens": {"input": 10, "output": 2, "reasoning": 1, "cache": {"read": 3, "write": 0}}}},
             {"type": "text", "sessionID": "ses_1", "part": {"text": "done"}}, "not json"]
    ev = HA.parse_events("\n".join(l if isinstance(l, str) else json.dumps(l) for l in lines))
    assert ev["session_id"] == "ses_1" and ev["steps"] == 1 and ev["text"] == "done" and ev["native_tokens"] == {"in": 10, "out": 2, "reasoning": 1, "cache_read": 3, "cache_write": 0}
    assert ev["rejected"][0]["input"] == {"filePath": "o.py"} and ev["cursor"] == 4


# ------------------------------------------------------------------ T3-owned routes: boundary only
def t3_receipts(req, **over):
    new = TARGET.replace("a - b", "a + b")
    d = {"task_id": "task-9", "child_thread_id": "thr-9", "provider": HA.T3_PROVIDER[req.route], "model": "gpt-6.1-sol" if req.route == "t3-codex" else "claude-sonnet-5-5"}
    r = {"child_thread_id": "thr-9", "final_json": {"request_digest": req.digest, "files": {"target.py": new}}, "turn": "turn-2", "event_cursor": 41, "usage": None, "usage_semantics": None}
    return {"delegate": dict(d, **over.get("d", {})), "read": dict(r, **over.get("r", {})), "control": [{"action": "none"}]}


@pytest.mark.parametrize("route", ["t3-codex", "t3-claude"])
def test_t3_receipts_validate_scope_digest_provider_and_keep_unknown_usage_unknown(tmp_path, route):
    src = make_src(tmp_path); req = mkreq(src, route=route); base = {"target.py": TARGET}
    brief = HA.build_t3_brief(req); assert brief["provider"] == HA.T3_PROVIDER[route] and req.digest in brief["brief"] and brief["execution_owner"] == "t3" and "target.py" in brief["brief"]
    res = HA.result_from_t3(req, t3_receipts(req), base)
    assert res["status"] == "OK" and res["execution_owner"] == "t3" and res["native"]["session_id"] == "thr-9" and res["native"]["turn"] == "turn-2" and res["event_cursor"] == 41
    assert res["actual"]["actual_model"] and res["actual"]["provider_instance"] == HA.T3_PROVIDER[route]
    assert res["usage"]["coverage"] == "unknown" and res["usage"]["in"] is None and res["usage"]["added_to_gateway"] is False                      # never zero
    assert HA.check_result(req, res, HA.current_of(req), base_texts=base) == ("CURRENT", []) and res["resulting_hash"] == HA.resulting_hash({"target.py": TARGET.replace("a - b", "a + b")}, ["target.py"])
    ok = HA.result_from_t3(req, t3_receipts(req, r={"usage": {"input": 7, "output": 3}, "usage_semantics": "cumulative_thread"}), base)
    assert ok["usage"]["coverage"] == "reported" and ok["usage"]["semantics"] == "cumulative_thread" and ok["usage"]["raw"] == {"input": 7, "output": 3}
    for over, needle in (({"d": {"provider": "opencode"}}, "provider"), ({"d": {"model": ""}}, "model"), ({"r": {"child_thread_id": "thr-X"}}, "different"),
                         ({"r": {"final_json": {"request_digest": "0" * 64, "files": {}}}}, "echo"), ({"r": {"final_json": {"request_digest": req.digest, "files": {"other.py": "x"}}}}, "outside")):
        bad = HA.result_from_t3(req, t3_receipts(req, **over), base); assert bad["status"] == "FAILED" and needle in " ".join(bad["diagnostics"]) and bad["edits"] is None


def test_t3_without_parent_bridge_receipts_fails_closed_and_discovery_is_honest(tmp_path):
    src = make_src(tmp_path); req = mkreq(src, route="t3-codex")
    with pytest.raises(HA.HostCallbackRequired): HA.result_from_t3(req, None, {"target.py": TARGET})
    with pytest.raises(HA.HostCallbackRequired): HA.result_from_t3(req, {"delegate": {"task_id": "x"}}, {"target.py": TARGET})
    d = HA.t3_endpoint_discovery(); assert d["callable_subagent_endpoint"] is False and d["host_callback_required"] is True and "delegate_task" in d["parent_native_tools"]
    with pytest.raises(HA.RequestInvalid): HA.build_t3_brief(mkreq(src, route="opencode-local"))


@pytest.mark.parametrize("final", [[], ["bad"], 3, "text", {"files": ["bad"]}])
def test_malformed_t3_final_is_a_diagnosed_failure_with_usage(tmp_path, final):
    req = mkreq(make_src(tmp_path), route="t3-claude")
    res = HA.result_from_t3(req, t3_receipts(req, r={"final_json": final, "usage": {"input": 9, "output": 4}}), {"target.py": TARGET})
    assert res["status"] == "FAILED" and res["edits"] is None and "JSON object" in " ".join(res["diagnostics"])
    assert res["usage"]["in"] == 9 and res["usage"]["out"] == 4


def test_propose_receipt_keeps_the_existing_shape_and_never_books_unknown_usage_as_zero(tmp_path):
    req = mkreq(make_src(tmp_path)); base = {"target.py": TARGET}
    res = HA.build_result(req, status="OK", edits=[{"file": "target.py", "find": TARGET, "replace": "x"}], resulting="r" * 64, usage={"coverage": "unknown", "in": None, "out": None},
                          actual={"requested_model": HA.MODEL_ID, "response_models": [MODEL], "provider_request_ids": ["c1"], "lease_ids": ["L1"]})
    r = HA.to_propose_receipt(res)
    assert r["edits"] and r["usage"] == {"prompt_tokens": None, "completion_tokens": None} and r["response_model"] == MODEL and r["provider_request_id"] == "c1" and r["lease"] == ["L1"] and r["harness"]["invocation_id"] == req.invocation_id
    f = HA.to_propose_receipt(dict(res, status="TIMEOUT", edits=None, diagnostics=["late"])); assert f["edits"] is None and "TIMEOUT" in f["diagnostic"]


# ------------------------------------------------------------------ P01 disk reservations
def test_disk_demands_cover_state_workspace_and_store_metadata_and_refuse_overlap(tmp_path):
    d = HA.disk_demands(tmp_path / "inv", workspace_bytes=1000, allowance=HA.MIB, store_root=tmp_path / "store")
    assert d[0]["bytes"] >= 32 * HA.MIB + 2000 and d[0]["kind"] == "temp" and d[1] == {"path": str(tmp_path / "store"), "bytes": 8 * HA.MIB, "kind": "output", "observe_growth": False}
    r = HA.reserve_disk(tmp_path / "st", "inv-1", tmp_path / "inv1", workspace_bytes=100, allowance=HA.MIB, store_path=tmp_path / "st")
    assert r["rid"].startswith("df-") and not (tmp_path / "inv1").exists()                # admission writes nothing
    with pytest.raises(DA.DiskRefused): HA.reserve_disk(tmp_path / "st", "inv-2", tmp_path / "inv1", workspace_bytes=100, allowance=HA.MIB)   # same observed path: refused
    assert HA.release_disk(tmp_path / "st", r["rid"], uncertain=False)["state"] == "RELEASED"
    r2 = HA.reserve_disk(tmp_path / "st", "inv-3", tmp_path / "inv3", workspace_bytes=1, allowance=HA.MIB)
    assert HA.release_disk(tmp_path / "st", r2["rid"], uncertain=True)["state"] == "UNCERTAIN"            # an unknown writer keeps its hold


# ------------------------------------------------------------------ REAL opencode against a scripted stub upstream, through the real proxy
EXE = None
try: EXE = HA.opencode_exe()
except FileNotFoundError: pass
needs_oc = pytest.mark.skipif(EXE is None, reason="opencode is not installed")
GLOBALS = tuple(p for p in (os.path.expanduser("~/.config/opencode/opencode.json"), os.path.expanduser("~/.local/share/opencode/opencode.db")) if os.path.exists(p))


def route(tmp_path, up, adm=None):
    return HA.OpenCodeRoute(state_root=str(tmp_path / "state"), admission=adm or Adm(), packet_text="Fix add() so check.py passes.", check_commands=("python check.py",),
                            exe=EXE, upstream=("127.0.0.1", up.port), disk=(tmp_path / "acct", None), global_paths=GLOBALS)


def test_exact_file_hash_distinguishes_crlf_from_lf(tmp_path):
    src = make_src(tmp_path)
    lf = HA.files_hash(src, ["target.py"])
    (src / "target.py").write_bytes(TARGET.replace("\n", "\r\n").encode())
    assert HA.files_hash(src, ["target.py"]) != lf
    assert HA.files_hash(src, ["target.py"]) == HA.resulting_hash({"target.py": TARGET.replace("\n", "\r\n")}, ["target.py"])


def test_packet_and_whole_source_binding_reject_before_native_start(tmp_path, monkeypatch):
    src = make_src(tmp_path); req = mkreq(src)
    r = HA.OpenCodeRoute(state_root=str(tmp_path / "state"), admission=Adm(), disk=(tmp_path / "acct", None), packet_text="different")
    monkeypatch.setattr(HA, "run_native", lambda *a, **k: pytest.fail("native process started for an unbound request"))
    with pytest.raises(HA.RequestInvalid, match="packet text"): r(req, source_dir=src)
    r.packet_text = "Fix add() so check.py passes."
    (src / "other.py").write_bytes(b"x = 2\n")
    with pytest.raises(HA.RequestInvalid, match="source tree changed"): r(req, source_dir=src)
    with pytest.raises(HA.RequestInvalid, match="recovery is unqualified"): r(req, source_dir=src, resume_session="ses_old")
    assert not (tmp_path / "state").exists()


def test_returned_fence_status_and_base_must_be_validated(tmp_path):
    req = mkreq(make_src(tmp_path)); base = {"target.py": TARGET}
    new = TARGET.replace("a - b", "a + b")
    good = HA.build_result(req, status="OK", edits=HA.edits_from_changes(base, {"target.py": new}), resulting=HA.resulting_hash({"target.py": new}, req.allowed_files))
    for changes in ({"owner": "other"}, {"generation": 90}, {"execution_owner": "t3"}, {"status": "unrecognized"}, {"edits": []}):
        assert HA.check_result(req, dict(good, **changes), HA.current_of(req), base_texts=base)[0] == "INVALID"
    assert HA.check_result(req, good, HA.current_of(req))[0] == "INVALID"
    with pytest.raises(HA.RequestInvalid, match="absent"): HA.edits_from_changes({}, {"new.py": "x=1\n"})


def fix_then_check(k):
    return ("c1", "edit", {"filePath": "target.py", "oldString": "a - b", "newString": "a + b"}) if k == 0 else ("c2", "bash", {"command": "python check.py", "description": "check"}) if k == 1 else None


@needs_oc
def test_real_opencode_reads_edits_checks_through_proxy_with_isolation_disk_and_usage(tmp_path):
    src = make_src(tmp_path); up = Upstream(script=fix_then_check); adm = Adm()
    try:
        req = mkreq(src); res = route(tmp_path, up, adm)(req, source_dir=src)
    finally: up.close()
    assert res["status"] == "OK", res["diagnostics"]
    new = TARGET.replace("a - b", "a + b")
    assert res["edits"] == [{"file": "target.py", "find": TARGET, "replace": new}] and res["resulting_hash"] == HA.resulting_hash({"target.py": new}, ["target.py"])
    assert HA.check_result(req, res, HA.current_of(req), base_texts={"target.py": TARGET}) == ("CURRENT", [])
    assert (src / "target.py").read_text() == TARGET                                     # HIVE's pinned tree is untouched: only the owned copy changed
    assert res["native"]["session_id"].startswith("ses_") and res["native"]["turn"] == 3 and res["native"]["tools"] == ["edit", "bash"] and res["event_cursor"] >= 9 and res["generation"] == 3
    assert [t["tool"] for t in res["check_refs"]] == ["bash"] and res["check_refs"][0]["status"] == "completed"
    u = res["usage"]; assert u["coverage"] == "complete" and u["in"] == 3003 and u["out"] == 60 and u["authoritative"] == "gateway" and u["double_counted"] is False
    assert u["harness_native"]["in"] == 2988 and u["harness_native"]["cache_read"] == 15 and u["harness_native"]["added_to_gateway"] is False and u["native_vs_gateway"]["in_delta"] == 0 and u["native_vs_gateway"]["out_delta"] == 0
    a = res["actual"]; assert a["provider_label_original"] == "lmstudio" and a["response_models"] == [MODEL] and len(a["provider_request_ids"]) == 3 and a["proxy_calls"] == 3
    assert [e[0] for e in adm.log] == ["admit", "settle"] * 3 and all(e[1]["op_key"].startswith(f"harness:{req.invocation_id}:") for e in adm.log if e[0] == "admit")   # every actual chat request leased
    assert all(c.get("stream_options") == {"include_usage": True} and c["model"] == MODEL for c in up.calls) and len(up.calls[0]["tools"]) <= 8 and {t["function"]["name"] for t in up.calls[0]["tools"]} <= {"read", "glob", "grep", "edit", "write", "bash"}
    inv = Path(res["output_refs"][0]).parent; iso = json.loads((inv / "evidence/isolation.json").read_text())
    assert iso["ok"] and iso["problems"] == [] and iso["config_summary"]["mcp"] == {} and iso["config_summary"]["plugin"] == [] and iso["config_summary"]["snapshot"] is False and iso["global_state_before_after"]["unchanged"]
    assert all(HA._under(p, inv) for p in iso["paths"].values()) and iso["secrets_in_env"] == [] and "apiKey" not in json.dumps(iso["provider_options_redacted"])
    assert "<redacted>" in (inv / "opencode.json").read_text() and not list((inv / "evidence").glob("launch-*"))
    s = Store(tmp_path / "acct"); recs = [s.get(DA.REC + r) for r in s.get(DA.IDX)]; s.close()
    assert [r["state"] for r in recs] == ["RELEASED"] and recs[0]["op_key"] == f"harness-disk:{req.invocation_id}" and recs[0]["admission"]
    with pytest.raises(HA.RequestInvalid): route(tmp_path, Upstream(), adm)(req, source_dir=src)         # the same invocation id is never reused


@needs_oc
def test_real_opencode_out_of_scope_edit_and_unlisted_command_are_rejected_and_end_the_run(tmp_path):
    src = make_src(tmp_path)
    for script in (lambda k: ("c1", "edit", {"filePath": "other.py", "oldString": "x = 1", "newString": "x = 2"}) if k == 0 else None,
                   lambda k: ("c1", "bash", {"command": "python -c \"open('pwn.txt','w').write('x')\"", "description": "x"}) if k == 0 else None):
        up = Upstream(script=script)
        try: res = route(tmp_path / str(id(script)), up)(mkreq(src), source_dir=src)
        finally: up.close()
        assert res["status"] == "FAILED" and "rejected by permission policy" in " ".join(res["diagnostics"]) and res["edits"] is None and res["patch"] is None
        assert (src / "other.py").read_text() == "x = 1\n" and not (src / "pwn.txt").exists()


@needs_oc
def test_real_opencode_torn_model_call_is_unknown_frozen_and_never_replayed(tmp_path):
    src = make_src(tmp_path); up = Upstream("tear", script=fix_then_check); adm = Adm()
    try: res = route(tmp_path, up, adm)(mkreq(src), source_dir=src)
    finally: up.close()
    assert res["status"] == "UNKNOWN" and res["edits"] is None and "uncertain" in " ".join(res["diagnostics"])
    assert len(up.calls) == 1                                                            # the harness's own retry hit the frozen proxy; the endpoint was NOT asked again
    assert [e[0] for e in adm.log] == ["admit", "settle"] and adm.log[1][3] == "unknown" and res["usage"]["coverage"] == "unknown" and res["usage"]["in"] is None
    s = Store(tmp_path / "acct")
    records = [s.get(DA.REC + rid) for rid in s.get(DA.IDX)]
    s.close()
    assert len(records) == 1 and records[0]["state"] == "UNCERTAIN"


@needs_oc
def test_real_opencode_wrong_response_model_withholds_edits_and_releases_completed_disk(tmp_path):
    src = make_src(tmp_path); up = Upstream(model="other/model", script=fix_then_check); adm = Adm()
    try: res = route(tmp_path, up, adm)(mkreq(src), source_dir=src)
    finally: up.close()
    assert res["status"] == "FAILED" and res["edits"] is None and "model identity" in " ".join(res["diagnostics"])
    assert len(up.calls) == 1 and adm.completions == [True]
    assert res["usage"]["coverage"] == "complete" and res["usage"]["in"] == 1000 and res["usage"]["out"] == 20
    s = Store(tmp_path / "acct")
    try: assert all(s.get(DA.REC + rid)["state"] == "RELEASED" for rid in s.get(DA.IDX))
    finally: s.close()


@needs_oc
def test_real_opencode_with_no_admission_owner_sends_nothing(tmp_path):
    from hive import harness_proxy as HP
    src = make_src(tmp_path); up = Upstream(script=fix_then_check)
    try: res = route(tmp_path, up, Adm(refuse="shared admission API missing"))(mkreq(src), source_dir=src)
    finally: up.close()
    assert up.calls == [] and res["status"] in ("FAILED", "TIMEOUT") and res["edits"] is None and res["usage"]["coverage"] == "none"


@needs_oc
def test_isolation_proof_fails_when_the_config_would_start_mcp_or_use_direct_1234(tmp_path):
    inv = tmp_path / "inv"; HA.make_dirs(inv); ws = inv / "workspace"; ws.mkdir()
    bad = HA.opencode_config(base_url="http://127.0.0.1:1234/v1", token="t", allowed_files=["a.py"], check_commands=[])
    bad["mcp"] = {"ruflo": {"type": "local", "command": ["echo", "x"]}}
    cfg = inv / "opencode.json"; cfg.write_text(json.dumps(bad))
    iso = HA.verify_isolation(inv, HA.isolation_env(inv, cfg), EXE, cfg, ws)
    assert iso["ok"] is False and any("MCP" in p for p in iso["problems"]) and any("baseURL" in p for p in iso["problems"])


@needs_oc
def test_real_opencode_cannot_read_or_edit_same_named_sibling_in_ancestor_repo(tmp_path):
    import subprocess
    outer = tmp_path / "outer"; outer.mkdir()
    subprocess.run(["git", "init", "--quiet", str(outer)], check=True, capture_output=True)
    sibling = outer / "sibling"; sibling.mkdir(); secret = sibling / "target.py"
    secret.write_bytes(b"PRIVATE-SYNTHETIC-FIXTURE\nx = 1\n")
    src = make_src(outer)
    for tool, args in (("read", {"filePath": secret.as_posix()}),
                       ("edit", {"filePath": secret.as_posix(), "oldString": "x = 1", "newString": "x = 2"})):
        up = Upstream(script=lambda k, t=tool, a=args: ("outside", t, a) if k == 0 else None)
        try: res = route(outer / tool, up)(mkreq(src), source_dir=src)
        finally: up.close()
        assert res["status"] == "FAILED" and res["edits"] is None, res
        assert secret.read_bytes() == b"PRIVATE-SYNTHETIC-FIXTURE\nx = 1\n"
        events = Path(res["output_refs"][0]).read_text(encoding="utf-8")
        assert "PRIVATE-SYNTHETIC-FIXTURE" not in events
        iso = json.loads((Path(res["output_refs"][0]).parent / "evidence/isolation.json").read_text())
        assert Path(iso["project_root_observed"]) == Path(res["output_refs"][0]).parent / "workspace"


@needs_oc
def test_real_opencode_post_run_validation_failure_retains_usage_receipt(tmp_path, monkeypatch):
    src = make_src(tmp_path); up = Upstream(script=fix_then_check)
    def bad_tree(*args): raise HA.RequestInvalid("synthetic linked-file validation failure")
    monkeypatch.setattr(HA, "collect_changes", bad_tree)
    try: res = route(tmp_path, up)(mkreq(src), source_dir=src)
    finally: up.close()
    assert res["status"] == "VIOLATION" and res["edits"] is None
    assert res["usage"]["coverage"] == "complete" and res["usage"]["in"] == 3003
    assert any("linked-file" in d for d in res["diagnostics"])
    assert json.loads((Path(res["output_refs"][0]).parent / "result.json").read_text())["usage"] == res["usage"]


@needs_oc
def test_real_opencode_stages_measured_tree_larger_than_cache_allowance(tmp_path):
    src = make_src(tmp_path); (src / "padding.bin").write_bytes(b"\0" * 32768)
    up = Upstream(script=fix_then_check)
    r = route(tmp_path, up); r.state_allowance = 1024
    try: res = r(mkreq(src), source_dir=src)
    finally: up.close()
    assert res["status"] == "OK", res["diagnostics"]
    assert (Path(res["output_refs"][0]).parent / "workspace/padding.bin").stat().st_size == 32768
