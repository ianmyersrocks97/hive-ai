"""Opt-in line-addressed edit replies (source_reply_formats). Part 1 is pure decoder/contract unit checks against packets built by the real SW._regions. Part 2 (integration)
needs the reviewed source_workflow patch (cohesive/p09-line-reply-integration.patch) and is skipped on an unpatched tree; it was run against a patched scratch copy.
No model, torch, server or GPU: replies are literal strings."""
import inspect
import json
import subprocess
import time
from pathlib import Path

import pytest

from hive import m2_model as M, source_reply_formats as SRF, source_workflow as SW
from hive.storage import Store
from test_source_model_service import BACKEND, world  # noqa: F401  (fixture: approved base-only backend entry in a tmp dispatch config)
from test_source_workflow import make

INTEGRATED = "source_reply_formats" in inspect.getsource(SW)
needs_patch = pytest.mark.skipif(not INTEGRATED, reason="source_workflow integration patch not applied")

SOURCE = '''import os

NAMES = ("holdout", "reserved")  # protected

def check(path):
    low = path.lower()
    if any(m in low for m in NAMES):
        return "protected"
    return "ok"

def dup():
    return "ok"

def dup2():
    return "ok"
'''
REGIONS = [{"file": "m.py", "start": 1, "end": 9}, {"file": "m.py", "start": 14, "end": 15}]
# The three replies the real Qwen3-0.6B run (job sj-2eb15f915929) produced, verbatim: invalid JSON array, unescaped quotes, copied numbered prefix.
RECORDED = [
    '```json\n[\n  {\n    "file": "src/hive/outcome_learning.py",\n    "find": "   34| _PROTECTED = ("holdout", "evaluation-reservation", "evaluator", "reserved")  # never opened: held evaluator inputs / reserved answers",\n    "replace": "   34| _PROTECTED = (\'holdout\', \'evaluation-reservation\', \'evaluator\', \'reserved\')"\n  }\n]\n```',
    '```json\n[\n  {\n    "file": "src/hive/outcome_learning.py",\n    "find": "   34| _PROTECTED = ("holdout", "evaluation-reservation", "evaluator", "reserved")  # never opened: held evaluator inputs / reserved answers",\n    "replace": "   34| _PROTECTED = (\'holdout\', \'evaluation-reservation\', \'evaluator\', \'reserved\')"\n  }\n]',
]
RECORDED.append(RECORDED[1])


def packet_for(tmp_path, source=SOURCE, regions=REGIONS):
    work = tmp_path / "w"; work.mkdir(exist_ok=True); (work / "m.py").write_text(source, encoding="utf-8")
    rg = SW._regions(work, {"regions": regions})
    user = "OBJECTIVE: x\nALLOWED FILES: m.py\nOmissions are marked; text outside the shown lines exists but is not shown.\n" + "".join(r[0] for r in rg)
    return {"messages": [{"role": "system", "content": SRF.SYSTEM}, {"role": "user", "content": user}], "regions": [{"file": r[1], "start": r[2], "end": r[3]} for r in rg]}, work


@pytest.fixture
def pk(tmp_path):
    packet, work = packet_for(tmp_path)
    reads = []
    def read(rel): reads.append(rel); return (work / rel).read_text(encoding="utf-8")
    return packet, work, read, reads


def block(f, a, z, *lines): return f"@@ {f} {a}-{z}\n" + "\n".join(lines) + "\n"


def code(packet, read, reply, **kw):
    edits, why = SRF.decode_reply(reply, packet, read, **kw)
    assert edits is None and why, reply
    return why["code"]


# -- recorded replies stay rejected, nothing is read or reinterpreted ----------------------------------------------------------------------
def test_the_three_recorded_qwen_replies_remain_rejected_without_reading_any_file(pk):
    packet, work, read, reads = pk
    assert [code(packet, read, r) for r in RECORDED] == ["text_before_header", "fence", "fence"]
    assert reads == []
    for r in RECORDED: assert SW._parse_edits(r) is None   # the JSON path never accepted them either


# -- valid replies ---------------------------------------------------------------------------------------------------------------------
def test_a_valid_single_line_block_becomes_the_existing_edit_shape_with_exact_source_bytes(pk):
    packet, work, read, reads = pk
    edits, why = SRF.decode_reply(block("m.py", 3, 3, "NAMES = ('holdout', \"quoted\")  # raw: no escaping, quotes kept"), packet, read)
    assert why is None and edits == [{"file": "m.py", "find": 'NAMES = ("holdout", "reserved")  # protected', "replace": "NAMES = ('holdout', \"quoted\")  # raw: no escaping, quotes kept"}]
    assert reads == ["m.py"]


def test_multi_line_replacement_keeps_indentation_blank_lines_and_a_balanced_fence(pk):
    packet, work, read, _ = pk
    rep = "def check(path):\n    low = path.lower()\n\n    if any(m in low for m in NAMES):\n        return \"deny\"\n    return \"ok\""
    reply = "```text\n" + block("m.py", 5, 9, *rep.split("\n")) + "```\n"
    edits, why = SRF.decode_reply(reply, packet, read)
    assert why is None and edits[0]["replace"] == rep and edits[0]["find"] == "\n".join(SOURCE.split("\n")[4:9])


def test_two_blocks_in_two_regions_and_a_trailing_newline(pk):
    packet, work, read, _ = pk
    edits, why = SRF.decode_reply(block("m.py", 3, 3, "NAMES = ()") + block("m.py", 14, 15, "def dup2():", "    return 'x'"), packet, read)
    assert why is None and [e["find"] for e in edits] == ['NAMES = ("holdout", "reserved")  # protected', 'def dup2():\n    return "ok"']


def test_a_copied_number_prefix_is_stripped_only_when_every_line_has_the_next_shown_number(pk):
    packet, work, read, _ = pk
    ok = "   3| NAMES = ()\n   4| \n   5| # c"
    edits, why = SRF.decode_reply(f"@@ m.py 3-5\n{ok}\n", packet, read)
    assert why is None and edits[0]["replace"] == "NAMES = ()\n\n# c"
    for bad in ("   3| NAMES = ()\n   9| # c",        # not the next number
                "   3| NAMES = ()\n# c",             # only some lines carry a prefix
                "NAMES = ()\n   4| # c"):            # prefix not on the first line
        assert code(packet, read, f"@@ m.py 3-4\n{bad}\n") == "numbered_prefix"


# -- rejections: the line address can never reach unshown or out-of-scope content --------------------------------------------------------
@pytest.mark.parametrize("header,expected", [
    ("m.py 10-11", "out_of_region"),     # lines that exist but were omitted
    ("m.py 9-14", "out_of_region"),      # spans the omitted gap between two shown sections
    ("m.py 8-10", "out_of_region"),      # partly inside
    ("m.py 15-16", "out_of_region"),     # runs past the end of a shown section
    ("m.py 900-901", "out_of_region"),
    ("m.py 0-1", "bad_range"), ("m.py 5-3", "bad_range"),
    ("other.py 1-1", "unshown_file"), ("../m.py 1-1", "unshown_file"), ("/etc/m.py 1-1", "unshown_file"), ("C:/m.py 1-1", "unshown_file"), ("sub/../m.py 3-3", "unshown_file"),
])
def test_ranges_and_files_outside_what_the_packet_showed_are_refused(pk, header, expected):
    packet, work, read, reads = pk
    assert code(packet, read, f"@@ {header}\nx = 1\n") == expected
    assert set(reads) <= {"m.py"}   # only a shown file is ever read


def test_backslash_paths_are_normalised_then_matched_exactly(pk):
    packet, work, read, _ = pk
    assert SRF.decode_reply("@@ m.py 3-3\nNAMES = ()\n", packet, read)[0]
    assert code(packet, read, "@@ sub\\m.py 3-3\nNAMES = ()\n") == "unshown_file"


def test_overlapping_duplicate_and_too_many_blocks_are_refused(pk):
    packet, work, read, _ = pk
    assert code(packet, read, block("m.py", 3, 3, "a = 1") + block("m.py", 3, 3, "b = 2")) == "overlap"
    assert code(packet, read, block("m.py", 5, 7, "a") + block("m.py", 7, 9, "b")) == "overlap"
    assert SRF.decode_reply(block("m.py", 3, 3, "a") + block("m.py", 4, 4, "b"), packet, read)[0]   # adjacent is fine
    assert code(packet, read, block("m.py", 3, 3, "a") + block("m.py", 4, 4, "b"), max_edits=1) == "too_many_edits"


@pytest.mark.parametrize("reply,expected", [
    ("", "no_edit_blocks"), ("\n\n", "no_edit_blocks"), ("```\n```", "fence"),
    ("Here is the fix:\n@@ m.py 3-3\nx = 1\n", "text_before_header"),
    ("@@ m.py 3-3\n", "empty_replacement"), ("@@ m.py 3-3\n@@ m.py 4-4\nx\n", "empty_replacement"),
    ("@@ m.py 3\nx\n", "bad_header"), ("@@ m.py 3-3 extra\nx\n", "bad_header"), ("@@@ m.py 3-3\nx\n", "bad_header"),
    ("@@ m.py 3-3\nx = 1\n@@ junk\n", "bad_header"),
])
def test_malformed_replies_are_refused(pk, reply, expected):
    packet, work, read, _ = pk
    assert code(packet, read, reply) == expected


def test_stale_lines_are_refused_when_the_file_changed_after_the_packet(pk):
    packet, work, read, _ = pk
    (work / "m.py").write_text(SOURCE.replace("# protected", "# changed"), encoding="utf-8")
    assert code(packet, read, block("m.py", 3, 3, "NAMES = ()")) == "stale"
    (work / "m.py").write_text(SOURCE + "extra = 1\n", encoding="utf-8")   # same shown lines, but the file grew: the shown 'of N' no longer holds
    assert code(packet, read, block("m.py", 3, 3, "NAMES = ()")) == "stale"
    def gone(rel): raise FileNotFoundError(rel)
    assert code(packet, gone, block("m.py", 3, 3, "NAMES = ()")) == "stale"


def test_a_truncated_reply_is_never_decoded_and_the_reply_text_is_never_echoed_in_the_summary(pk):
    packet, work, read, reads = pk
    assert SRF.decode_reply(block("m.py", 3, 3, "NAMES = ()"), packet, read, finish="length")[1]["code"] == "cut_off" and reads == []
    why = SRF.decode_reply("@@ SECRET_NAME 3-3\nx\n", packet, read)[1]
    assert "SECRET_NAME" not in why["summary"] and why["code"] == "unshown_file"
    note = SRF.restatement({"attempt": 1, "summary": why["summary"]})
    assert "SECRET_NAME" not in note and "@@ <allowed file>" in note


def test_source_that_looks_numbered_is_refused_because_the_existing_plan_would_strip_it(tmp_path):
    packet, work = packet_for(tmp_path, source="1| a\n2| b\n3| c\n", regions=[{"file": "m.py", "start": 1, "end": 3}])
    read = lambda rel: (work / rel).read_text(encoding="utf-8")
    assert code(packet, read, block("m.py", 1, 3, "x = 1")) == "numbered_content"


def test_unparseable_packets_and_missing_regions_never_decode(tmp_path):
    packet, work = packet_for(tmp_path)
    for broken in ({"messages": [], "regions": packet["regions"]}, {"messages": packet["messages"], "regions": []}, {"messages": packet["messages"], "regions": [{"file": "m.py", "start": 1, "end": 8}]}):
        assert SRF.decode_reply(block("m.py", 3, 3, "x"), broken, lambda r: SOURCE)[0] is None


# -- contract opt-in -----------------------------------------------------------------------------------------------------------------------
def test_contract_opt_in_is_typed_and_bound_to_a_base_only_backend():
    assert SRF.contract_problems({}, False) == [] and SRF.contract_problems({"reply_format": None}, False) == []
    assert SRF.contract_problems({"reply_format": "line_edit_v1"}, True) == []
    assert SRF.contract_problems({"reply_format": "line_edit_v1"}, False)
    assert SRF.contract_problems({"reply_format": "v2"}, True) and SRF.contract_problems({"reply_format": True}, True)
    assert SRF.contract_problems({"reply_format": "line_edit_v1", "harness": {"route": "t3-claude"}}, True)
    assert SRF.contract_problems({"reply_format": "line_edit_v1", "resident_context": True}, True)
    assert SRF.active({"reply_format": "line_edit_v1"}) and not SRF.active({}) and not SRF.active({"reply_format": "json"})
    assert "Reasoning" not in SRF.system_prompt() and "```" not in SRF.system_prompt()


# ======================================== integration (patched source_workflow only) ====================================================
def job(tmp_path, **changes):
    """A prepared job over m.py with a real SW._packet at the base-only 2048/512 limits."""
    root, contract, _ = make(tmp_path)
    repo = Path(contract["repository"]["path"])
    (repo / "m.py").write_text(SOURCE, encoding="utf-8")
    g = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=True)
    g("add", "."); g("commit", "-qm", "m"); rev = g("rev-parse", "HEAD").stdout.strip()
    contract.update(repository={"path": str(repo), "revision": rev}, allowed_files=["m.py"], regions=REGIONS, limits={"in": 2048, "out": 512, "max_repairs": 1, "max_edits": 2, "call_timeout_s": 5},
                    behavior=[], **changes)
    s = Store(root); j = SW.submit(s, contract)
    j["work_lease"] = {"expires_at": time.time() + 300}; s.set(SW.JOB + j["job_id"], j)
    jd = tmp_path / "job"; jd.mkdir()
    SW._prepare(s, j, contract, jd, None)
    return s, j, contract, jd, SW._packet(s, j, contract, jd, 1, None)


def reply_via_propose(monkeypatch, s, j, c, jd, pk, content, finish="stop"):
    monkeypatch.setattr(M, "source_call", lambda *a, **k: {"content": content, "usage": {"prompt_tokens": 9, "completion_tokens": 7}, "est_in": 9, "active_s": 0.1, "status": "ok", "finish": finish, "lease": "t"})
    return SW._propose(s, j["job_id"], c, jd, 1, "op", pk, None)


@needs_patch
def test_default_json_contracts_keep_their_exact_system_prompt_parse_and_diagnostics(tmp_path, monkeypatch):
    s, j, c, jd, pk = job(tmp_path)
    try:
        assert "reply_format" not in c and pk["packet_sha256"] and s.read_artifact(pk["packet_ref"])["messages"][0]["content"] == SW.SYSTEM
        rc = reply_via_propose(monkeypatch, s, j, c, jd, pk, json.dumps({"edits": [{"file": "m.py", "find": "NAMES", "replace": "NAMEZ"}]}))
        assert rc["edits"] == [{"file": "m.py", "find": "NAMES", "replace": "NAMEZ"}] and "format_rejection" not in rc
        rc = reply_via_propose(monkeypatch, s, j, c, jd, pk, "@@ m.py 3-3\nNAMES = ()\n")   # a line reply under a default contract is just a bad JSON reply
        assert rc["edits"] is None and "JSON" in rc["diagnostic"] and "format_rejection" not in rc
    finally: s.close()


@needs_patch
def test_opt_in_is_refused_for_the_wrong_backend_format_or_route(tmp_path, world):  # noqa: F811
    root, contract, _ = make(tmp_path)
    for changes in ({"reply_format": "line_edit_v1"}, {"reply_format": "line_edit_v1", "backend": "openai/gpt-oss-20b"}, {"reply_format": "v2", "backend": BACKEND},
                    {"reply_format": "line_edit_v1", "backend": BACKEND, "harness": {"route": "t3-claude"}}):
        assert any("reply_format" in x for x in SW.contract_problems(dict(contract, **changes))), changes
        with pytest.raises(ValueError, match="reply_format"): SW.submit(root, dict(contract, **changes))
    assert SW.contract_problems(dict(contract, reply_format="line_edit_v1", backend=BACKEND)) == []


@needs_patch
def test_opted_in_packet_uses_the_line_prompt_and_stays_inside_the_measured_2048_512_limits(tmp_path, world):  # noqa: F811
    s, j, c, jd, pk = job(tmp_path, reply_format="line_edit_v1", backend=BACKEND)
    try:
        body = s.read_artifact(pk["packet_ref"])
        assert body["messages"][0]["content"] == SRF.SYSTEM and "Reasoning" not in body["messages"][0]["content"] and body["limits"] == {"in": 2048, "out": 512}
        assert pk["est_in_tokens"] <= 2048 and body["regions"] == [{"file": "m.py", "start": 1, "end": 9}, {"file": "m.py", "start": 14, "end": 15}]
    finally: s.close()


@needs_patch
def test_a_valid_line_reply_flows_through_the_unchanged_plan_to_exact_new_text(tmp_path, world, monkeypatch):  # noqa: F811
    s, j, c, jd, pk = job(tmp_path, reply_format="line_edit_v1", backend=BACKEND)
    try:
        rc = reply_via_propose(monkeypatch, s, j, c, jd, pk, "```\n" + block("m.py", 3, 3, "NAMES = ('holdout', \"reserved\", 'x')  # protected") + "```")
        assert rc["edits"] and "format_rejection" not in rc and s.read_artifact(rc["reply_ref"])["content"].startswith("```")
        new = SW._plan_edits(c, jd, rc["edits"])
        assert new["m.py"].replace("\r\n", "\n") == SOURCE.replace('NAMES = ("holdout", "reserved")', "NAMES = ('holdout', \"reserved\", 'x')")   # the job's checkout may be CRLF: the plan keeps its line endings
    finally: s.close()


@needs_patch
@pytest.mark.parametrize("reply,why", [
    (block("m.py", 9, 9, '    return "ok2"'), "exactly once"),                                    # source text repeated at lines 12 and 15: the existing exactly-once guard
    (block("m.py", 5, 5, "def check(path)") , "breaks previously valid Python"),                       # syntax guard
])
def test_the_existing_plan_guards_still_decide_what_is_applied(tmp_path, world, monkeypatch, reply, why):  # noqa: F811
    s, j, c, jd, pk = job(tmp_path, reply_format="line_edit_v1", backend=BACKEND)
    try:
        rc = reply_via_propose(monkeypatch, s, j, c, jd, pk, reply)
        with pytest.raises(ValueError, match=why): SW._plan_edits(c, jd, rc["edits"])
        assert (jd / "work" / "m.py").read_text(encoding="utf-8") == SOURCE   # nothing written by decoding or planning
    finally: s.close()


@needs_patch
def test_max_edits_symlink_and_traversal_guards_hold_for_decoded_edits(tmp_path, world, monkeypatch):  # noqa: F811
    s, j, c, jd, pk = job(tmp_path, reply_format="line_edit_v1", backend=BACKEND)
    try:
        rc = reply_via_propose(monkeypatch, s, j, c, jd, pk, block("m.py", 3, 3, "a = 1") + block("m.py", 4, 4, "b = 2") + block("m.py", 14, 14, "c = 3"))   # 3 blocks, max_edits 2
        assert rc["edits"] is None and rc["format_rejection"] == "too_many_edits"
        rc = reply_via_propose(monkeypatch, s, j, c, jd, pk, block("../m.py", 3, 3, "a = 1"))
        assert rc["edits"] is None and rc["format_rejection"] == "unshown_file"
        rc = reply_via_propose(monkeypatch, s, j, c, jd, pk, block("m.py", 3, 3, "NAMES = ()"))
        monkeypatch.setattr(Path, "is_symlink", lambda self: self.name == "m.py")   # a real symlink needs privilege on Windows: the plan's own check is what decides
        with pytest.raises(ValueError, match="escapes"): SW._plan_edits(c, jd, rc["edits"])
    finally: s.close()


@needs_patch
def test_rejected_format_keeps_raw_evidence_and_the_next_packet_restates_without_echoing(tmp_path, world, monkeypatch):  # noqa: F811
    s, j, c, jd, pk = job(tmp_path, reply_format="line_edit_v1", backend=BACKEND)
    try:
        for raw in RECORDED:
            rc = reply_via_propose(monkeypatch, s, j, c, jd, pk, raw)
            assert rc["edits"] is None and rc["format_rejection"] in ("text_before_header", "fence") and rc["diagnostic"].startswith(rc["format_rejection"])
            assert s.read_artifact(rc["reply_ref"])["content"] == raw   # raw failure evidence preserved byte for byte
        rc = reply_via_propose(monkeypatch, s, j, c, jd, pk, block("m.py", 10, 10, "x = 1"), finish="stop")
        diag = {"attempt": 1, "kind": SRF.DIAG_KIND, "summary": rc["diagnostic"], "excerpt": "", "log": None}
        nxt = SW._packet(s, j, c, jd, 2, diag)
        text = s.read_artifact(nxt["packet_ref"])["messages"][1]["content"]
        assert "REPLY FORMAT (attempt 1)" in text and "@@ <allowed file>" in text and "x = 1" not in text and "LAST DIAGNOSTIC" not in text
        rc = reply_via_propose(monkeypatch, s, j, c, jd, pk, block("m.py", 3, 3, "NAMES = ()"), finish="length")
        assert rc["edits"] is None and rc["format_rejection"] == "cut_off"
    finally: s.close()


@needs_patch
def test_recovered_line_replies_are_decoded_the_same_way_and_stale_ones_refused(tmp_path, world):  # noqa: F811
    s, j, c, jd, pk = job(tmp_path, reply_format="line_edit_v1", backend=BACKEND)
    try:
        pkt = s.read_artifact(pk["packet_ref"])
        def row(content):
            return {"status": "ok", "seed": 2026112901, "request_body": json.dumps({"model": BACKEND, "messages": [dict(m) for m in pkt["messages"]]}), "usage": {}, "latency_s": 1,
                    "response_text": json.dumps({"id": "r", "model": BACKEND, "choices": [{"message": {"content": content}, "finish_reason": "stop"}]})}
        (jd / "model").mkdir()
        (jd / "model" / "model_calls.jsonl").write_text(json.dumps(row(block("m.py", 3, 3, "NAMES = ()"))) + "\n")
        r = SW._recover_reply(s, jd, pk, None, 2026112901, c)
        assert r["edits"] == [{"file": "m.py", "find": 'NAMES = ("holdout", "reserved")  # protected', "replace": "NAMES = ()"}]
        (jd / "model" / "model_calls.jsonl").write_text(json.dumps(row(RECORDED[0])) + "\n")
        r = SW._recover_reply(s, jd, pk, None, 2026112901, c)
        assert r["edits"] is None and r["format_rejection"] == "text_before_header" and r["diagnostic"]
        (jd / "work" / "m.py").write_text(SOURCE.replace("protected", "changed"), encoding="utf-8")
        (jd / "model" / "model_calls.jsonl").write_text(json.dumps(row(block("m.py", 3, 3, "NAMES = ()"))) + "\n")
        assert SW._recover_reply(s, jd, pk, None, 2026112901, c)["format_rejection"] == "stale"
    finally: s.close()
