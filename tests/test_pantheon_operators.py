"""Tests for the zero-model deterministic operators and their synthetic smoke fixtures.

Expected outputs in configs/pantheon-fixtures were derived by hand, not by running the
operators. Where the tests need a reference they use an independent one (a separate
BM25 implementation, a Fraction/eval oracle for generated arithmetic), never the
operator under test. Nothing here qualifies a capability.
"""
from __future__ import annotations

import ast
import hashlib
import json
import math
import os
import random
import re
import subprocess
import sys
import time
import unicodedata
from fractions import Fraction
from pathlib import Path

import pytest

from hive import pantheon_operators as PO
from hive.resources import config_path

TOOLS = ["pantheon.arith", "pantheon.pyast", "pantheon.lexrank", "pantheon.fields", "pantheon.contradict", "pantheon.docparse"]
CAPS = {"pantheon.arith": "hive:cap:C02", "pantheon.pyast": "hive:cap:C03", "pantheon.lexrank": "hive:cap:C07",
        "pantheon.fields": "hive:cap:C08", "pantheon.contradict": "hive:cap:C09", "pantheon.docparse": "hive:cap:C20"}
SRC = Path(PO.__file__).resolve().parents[1]


def fixture(tool):
    return json.loads(config_path("pantheon-fixtures", tool + ".json").read_text(encoding="utf-8"))


def cases():
    return [(t, c) for t in TOOLS for c in fixture(t)["cases"]]


def subset(expected, actual):
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(k in actual and subset(v, actual[k]) for k, v in expected.items())
    if isinstance(expected, list):
        return isinstance(actual, list) and len(expected) == len(actual) and all(subset(e, a) for e, a in zip(expected, actual))
    return type(expected) is type(actual) and expected == actual


# ------------------------------------------------------------------ fixtures are well formed and honest
@pytest.mark.parametrize("tool", TOOLS)
def test_fixture_structure_and_honesty(tool):
    fx = fixture(tool)
    meta = PO.tool_metadata(tool)
    assert fx["schema"] == "hive-pantheon-fixture-v1" and fx["tool_id"] == tool
    assert fx["capability"] == CAPS[tool] == meta["capability"]
    assert fx["acceptance_version"] and fx["synthetic"] is True and fx["scope"] and "not_qualification" in fx
    kinds = [c["kind"] for c in fx["cases"]]
    assert kinds.count("ordinary") >= 3 and kinds.count("edge") >= 2
    assert any(k in ("invalid", "adversarial") for k in kinds) and kinds.count("heldout_reuse") == 1
    assert len(fx["cases"]) >= 6 and len({c["id"] for c in fx["cases"]}) == len(fx["cases"])
    # No decorative verdicts anywhere in the file.
    banned = {"pass", "passed", "ok", "success", "verdict", "qualified", "accepted"}

    def keys(v):
        if isinstance(v, dict):
            for k, x in v.items():
                yield k
                yield from keys(x)
        elif isinstance(v, list):
            for x in v:
                yield from keys(x)
    assert not banned & set(keys(fx))
    for c in fx["cases"]:
        assert "expected" in c and "input" in c and c["expected"]["status"] in ("ok", "refused")
        if c["kind"] == "heldout_reuse":
            assert c["public_synthetic"] is True


def test_capability_ids_and_names_match_the_catalog():
    from hive.pantheon_contracts import load_capabilities
    catalog = {c["id"]: c for c in load_capabilities()["capabilities"]}
    for tool in TOOLS:
        meta = PO.tool_metadata(tool)
        row = catalog[meta["capability"]]
        assert row["name"] == meta["capability_name"]
        assert row["input_schema"] == meta["capability_input_schema"] and row["output_schema"] == meta["capability_output_schema"]
        assert meta["operator_kind"] in __import__("hive.pantheon_contracts", fromlist=["x"]).OPERATOR_KINDS


# ------------------------------------------------------------------ fixture cases through real dispatch
@pytest.mark.parametrize("tool,case", [c for c in cases() if c[0] != "pantheon.lexrank"], ids=lambda v: v if isinstance(v, str) else v["id"])
def test_fixture_case(tool, case):
    env = PO.run_operator(tool, case["input"])
    exp = case["expected"]
    assert env["schema"] == PO.ENVELOPE_SCHEMA and env["tool_id"] == tool and env["status"] == exp["status"]
    if exp["status"] == "refused":
        assert env["result"] is None and env["refusal"]["code"] == exp["refusal_code"]
        return
    assert env["refusal"] is None
    if case.get("compare", fixture(tool)["compare_default"]) == "exact":
        assert env["result"] == exp["result"]
    else:
        assert subset(exp["result"], env["result"]), env["result"]


def _bm25_reference(query, docs, k1=1.5, b=0.75):
    """Independent BM25 (no shared code with the operator)."""
    tok = lambda s: [unicodedata.normalize("NFKC", w).casefold() for w in re.findall(r"[^\W_]+", s)]
    terms = list(dict.fromkeys(tok(query)))
    toks = [tok(t) for _, t in docs]
    n = len(docs)
    avg = sum(map(len, toks)) / n
    out = {}
    for (cid, _), tk in zip(docs, toks):
        s = 0.0
        for q in terms:
            f = tk.count(q)
            nq = sum(1 for t in toks if q in t)
            if f:
                s += math.log((n - nq + 0.5) / (nq + 0.5) + 1) * f * (k1 + 1) / (f + k1 * (1 - b + b * len(tk) / avg))
        out[cid] = f"{s:.9f}"
    return out


def test_lexrank_fixtures_both_arms_and_honest_comparison():
    fx, scored, hits = fixture("pantheon.lexrank"), 0, {"naive_substring": 0, "tokenized_bm25": 0}
    for case in fx["cases"]:
        for method in ("naive_substring", "tokenized_bm25"):
            env = PO.run_operator("pantheon.lexrank", {**case["input"], "method": method})
            exp = case["expected"]
            if exp["status"] == "refused":
                assert env["status"] == "refused" and env["refusal"]["code"] == exp["arms"][method]["refusal_code"]
                continue
            ids = [r["id"] for r in env["result"]["ranking"]]
            assert ids == exp["arms"][method]["ranked_ids"], (case["id"], method)
            assert [r["rank"] for r in env["result"]["ranking"]] == list(range(1, len(ids) + 1))
            hits[method] += ids[0] == case["gold_top1"]
            if method == "tokenized_bm25":  # scores checked against the independent implementation
                ref = _bm25_reference(case["input"]["query"], [(c["id"], c["text"]) for c in case["input"]["candidates"]])
                assert {r["id"]: r["score"] for r in env["result"]["ranking"]} == {i: ref[i] for i in ids}
        scored += case["expected"]["status"] == "ok"
    assert scored == 6
    # Reported, not decorative: the actual counts on these synthetic cases (built with traps for the baseline).
    assert hits == {"naive_substring": 3, "tokenized_bm25": 6}


def test_lexrank_provenance_spans_point_into_the_original_text():
    text = "Zoë likes RUNNING shoes; running!"
    env = PO.run_operator("pantheon.lexrank", {"query": "running", "candidates": [{"id": "a", "text": text}]})
    item = env["result"]["ranking"][0]
    assert item["spans"] == [[10, 17], [25, 32]] and [text[s:e] for s, e in item["spans"]] == ["RUNNING", "running"]
    assert item["text_sha256"] == hashlib.sha256(text.encode("utf-8")).hexdigest() and item["source_index"] == 0


# ------------------------------------------------------------------ arithmetic against an independent oracle
def _gen(rng, depth=0):
    if depth > 3 or rng.random() < 0.3:
        return rng.choice(["0", "1", "2", "3", "7", "12", "0.5", "1.25", "100"])
    a, b = _gen(rng, depth + 1), _gen(rng, depth + 1)
    op = rng.choice(["+", "-", "*", "/", "//", "%", "**"])
    if op == "**":
        return f"({a})**{rng.randint(0, 3)}"
    return f"({a}){op}({b})"


def _oracle(expr):
    py = re.sub(r"[0-9]+(?:\.[0-9]+)?", lambda m: f"F('{m.group()}')", expr)
    return eval(py, {"__builtins__": {}}, {"F": Fraction})  # test-only oracle over generated strings


def test_arith_matches_independent_oracle_on_generated_expressions():
    rng, checked, refused = random.Random(20261208), 0, 0
    for _ in range(400):
        expr = _gen(rng)
        env = PO.run_operator("pantheon.arith", {"expression": expr})
        try:
            want = _oracle(expr)
        except ZeroDivisionError:
            assert env["status"] == "refused" and env["refusal"]["code"] == "division_by_zero", expr
            refused += 1
            continue
        assert env["status"] == "ok", (expr, env["refusal"])
        r = env["result"]
        assert (Fraction(int(r["numerator"]), int(r["denominator"])) == want), expr
        checked += 1
    assert checked > 250 and refused >= 1


@pytest.mark.parametrize("expr,code", [("", "invalid_input"), ("1+", "parse_error"), ("(1", "parse_error"), ("1.5e3", "parse_error"),
                                        ("2**0.5", "unsupported_input"), ("1/0", "division_by_zero"), ("0**-1", "division_by_zero"),
                                        ("5%0", "division_by_zero"), ("1" * 101, "limit_exceeded"), ("(" * 41 + "1" + ")" * 41, "limit_exceeded"),
                                        ("2**257", "limit_exceeded"), ("10**200*10**200", "limit_exceeded"), ("١+1", "parse_error"),
                                        ("a" * 600, "invalid_input")])
def test_arith_refusals(expr, code):
    env = PO.run_operator("pantheon.arith", {"expression": expr})
    assert env["status"] == "refused" and env["refusal"]["code"] == code


def test_arith_decimal_text():
    r = lambda e: PO.run_operator("pantheon.arith", {"expression": e})["result"]
    assert r("1/3")["decimal"] is None and r("-1/8")["decimal"] == "-0.125" and r("0")["decimal"] == "0"
    assert r("2**256")["canonical"] == str(2 ** 256)


# ------------------------------------------------------------------ safety: nothing executes, nothing escapes
def test_pyast_never_executes_source(tmp_path):
    marker = tmp_path / "pwned.txt"
    src = f"open({str(marker)!r}, 'w').write('x')\nimport os\nos._exit(9)\n__import__('os').system('echo hi')\n"
    env = PO.run_operator("pantheon.pyast", {"source": src})
    assert env["status"] == "ok" and not marker.exists()
    assert {f["name"] for f in env["result"]["flagged_calls"]} == {"__import__"}  # open/os._exit are inspected, not run


def test_module_imports_no_process_network_or_eval_surface():
    tree = ast.parse(Path(PO.__file__).read_text(encoding="utf-8"))
    imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imported |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert not imported & {"subprocess", "socket", "urllib", "http", "requests", "os", "shutil", "ctypes", "importlib", "pickle", "time", "random"}
    called = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert not called & {"eval", "exec", "compile", "__import__"}


@pytest.mark.parametrize("tool,payload", [
    ("pantheon.lexrank", {"query": "a" * 1024, "candidates": [{"id": "x", "text": "a" * 16384}]}),
    ("pantheon.docparse", {"format": "markdown", "data": "#" + " " * 60000 + "x"}),
    ("pantheon.docparse", {"format": "markdown", "data": "| " * 20000 + "\n" + "|---" * 5000}),
    ("pantheon.fields", {"format": "json", "data": "[" * 20000, "fields": [{"name": "a", "path": [0]}]}),
    ("pantheon.pyast", {"source": "(" * 30000}),
    ("pantheon.contradict", {"claims": [{"entity": "e" * 256, "property": "p", "value": "v" * 512}] * 2}),
])
def test_adversarial_inputs_stay_bounded(tool, payload):
    t0 = time.perf_counter()
    env = PO.run_operator(tool, payload)
    assert time.perf_counter() - t0 < 3 and env["status"] in ("ok", "refused")


def test_input_and_output_limits():
    big = PO.run_operator("pantheon.docparse", {"format": "text", "data": "x" * (PO.MAX_INPUT_BYTES + 1)})
    assert big["status"] == "refused" and big["refusal"]["code"] in ("limit_exceeded", "input_too_large", "invalid_input")
    huge = PO.run_operator("pantheon.arith", {"expression": "1", "pad": "y" * PO.MAX_INPUT_BYTES})
    assert huge["refusal"]["code"] == "input_too_large"
    out = PO.run_operator("pantheon.docparse", {"format": "text", "data": "\n\n".join("p" * 55 for _ in range(1000))[:PO.MAX_INPUT_BYTES]})
    assert out["status"] == "refused" and out["refusal"]["code"] == "output_too_large"
    deep = {"expression": "1"}
    for _ in range(PO.MAX_DEPTH + 2):
        deep = {"x": deep}
    assert PO.run_operator("pantheon.arith", deep)["refusal"]["code"] == "limit_exceeded"


@pytest.mark.parametrize("bad", [{"expression": 1.5}, {"expression": "1", "extra": 1}, {}, [], None, {"expression": "1\ud800"}])
def test_strict_input_refusals_not_crashes(bad):
    env = PO.run_operator("pantheon.arith", bad)
    assert env["status"] == "refused" and env["refusal"]["code"] in ("invalid_input", "limit_exceeded")


# ------------------------------------------------------------------ envelope, manifest, fingerprints
def test_envelope_manifest_and_determinism():
    inp = {"format": "markdown", "data": "# Über\n\ntext"}
    a, b = PO.run_operator("pantheon.docparse", inp), PO.run_operator("hive:tool:pantheon.docparse@1", json.loads(json.dumps(inp)))
    assert a == b and json.loads(json.dumps(a)) == a
    m = a["manifest"]
    assert m["operator"] == "hive:tool:pantheon.docparse@1" and m["capability"] == "hive:cap:C20" and m["tool_version"] == 1
    assert m["fingerprint"]["module_sha256"] == hashlib.sha256(Path(PO.__file__).read_bytes()).hexdigest()
    assert re.fullmatch(r"[0-9a-f]{64}", m["fingerprint"]["spec_sha256"])
    canon = json.dumps(inp, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    assert m["input"]["canonical_sha256"] == hashlib.sha256(canon).hexdigest() and m["input"]["bytes"] == len(canon)
    raw = "# Über\n\ntext".encode("utf-8")
    assert m["input"]["raw"] == [{"name": "data", "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}]
    body = json.dumps(a["result"], sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    assert m["result_sha256"] == hashlib.sha256(body).hexdigest()
    ref = PO.run_operator("pantheon.docparse", {"format": "markdown", "data_b64": "IyDDnGJlcgoKdGV4dA=="})
    assert ref["result"] == a["result"] and ref["manifest"]["input"]["raw"] == m["input"]["raw"]  # base64 path hashes the same bytes


def test_registry_is_strict_and_metadata_complete():
    assert [t["tool_id"] for t in PO.list_tools()] == sorted(TOOLS)
    for t in PO.list_tools():
        assert t["supported"] and t["unsupported"] and t["limits"]["max_input_bytes"] == PO.MAX_INPUT_BYTES and t["envelope_schema"] == PO.ENVELOPE_SCHEMA
    unknown = PO.run_operator("pantheon.nope", {})
    assert unknown["status"] == "refused" and unknown["refusal"]["code"] == "unknown_tool" and unknown["manifest"]["operator"] is None
    with pytest.raises(KeyError):
        PO.tool_metadata("pantheon.nope")
    fps = {t["tool_id"]: t["spec_sha256"] for t in PO.list_tools()}
    assert len(set(fps.values())) == len(TOOLS)


def test_utf8_and_binary_payloads():
    ok = PO.run_operator("pantheon.fields", {"format": "json", "data": "﻿{\"k\":\"☃\"}", "fields": [{"name": "k", "path": ["k"]}]})
    assert ok["result"]["bom_stripped"] is True and ok["result"]["records"][0]["fields"][0]["value"] == "☃"
    bad = PO.run_operator("pantheon.fields", {"format": "json", "data_b64": "gA==", "fields": [{"name": "k", "path": ["k"]}]})
    assert bad["refusal"]["code"] == "unsupported_format"
    both = PO.run_operator("pantheon.fields", {"format": "json", "data": "{}", "data_b64": "e30=", "fields": [{"name": "k", "path": ["k"]}]})
    assert both["refusal"]["code"] == "invalid_input"


# ------------------------------------------------------------------ CLI through a real subprocess
def _cli(*args, cwd):
    env = {**os.environ, "PYTHONPATH": str(SRC)}
    return subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, %r); from hive.pantheon_operators import main; sys.exit(main(sys.argv[1:]))" % str(SRC), *args],
                          cwd=cwd, capture_output=True, timeout=60, env=env)


def test_cli_module_entry_point_and_files(tmp_path):
    case = fixture("pantheon.arith")["cases"][1]
    (tmp_path / "in.json").write_text(json.dumps(case["input"]), encoding="utf-8")
    r = subprocess.run([sys.executable, "-m", "hive.pantheon_operators", "pantheon.arith", "in.json", "out.json"], cwd=tmp_path,
                       capture_output=True, timeout=60, env={**os.environ, "PYTHONPATH": str(SRC)})
    assert r.returncode == 0, r.stderr
    out = json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))
    assert out == PO.run_operator("pantheon.arith", case["input"]) and out["result"] == case["expected"]["result"]
    # stdout mode, refusal is still exit 0 with a JSON envelope
    (tmp_path / "bad.json").write_text('{"expression": "1/0"}', encoding="utf-8")
    r = _cli("pantheon.arith", "bad.json", cwd=tmp_path)
    assert r.returncode == 0 and json.loads(r.stdout)["refusal"]["code"] == "division_by_zero"


@pytest.mark.parametrize("content,code", [(b"not json", "invalid_input"), (b'{"expression": 1.5}', "invalid_input"),
                                          (b'{"expression": "1", "expression": "2"}', "invalid_input"), (b'{"expression": NaN}', "invalid_input")])
def test_cli_malformed_input_is_a_refusal_envelope(tmp_path, content, code):
    (tmp_path / "in.json").write_bytes(content)
    r = _cli("pantheon.arith", "in.json", "out.json", cwd=tmp_path)
    assert r.returncode == 0
    env = json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))
    assert env["status"] == "refused" and env["refusal"]["code"] == code and env["manifest"]["input"]["raw"][0]["name"] == "input_file"


def test_cli_usage_and_missing_input_exit_2_and_list(tmp_path):
    assert _cli(cwd=tmp_path).returncode == 2
    assert _cli("pantheon.arith", "missing.json", cwd=tmp_path).returncode == 2
    r = _cli("--list", cwd=tmp_path)
    assert r.returncode == 0 and [t["tool_id"] for t in json.loads(r.stdout)] == sorted(TOOLS)
    (tmp_path / "in.json").write_text("{}", encoding="utf-8")
    assert _cli("pantheon.nope", "in.json", cwd=tmp_path).returncode == 0  # unknown tool: refusal envelope on stdout


def test_cli_output_is_executor_friendly_under_64k(tmp_path):
    (tmp_path / "in.json").write_text(json.dumps({"format": "text", "data": "\n\n".join("p" * 55 for _ in range(1000))[:60000]}), encoding="utf-8")
    r = _cli("pantheon.docparse", "in.json", cwd=tmp_path)
    assert r.returncode == 0 and len(r.stdout) <= 65536 and json.loads(r.stdout)["refusal"]["code"] == "output_too_large"


def test_cli_stdin_mode_for_piped_executors(tmp_path):
    env = {**os.environ, "PYTHONPATH": str(SRC)}
    r = subprocess.run([sys.executable, "-m", "hive.pantheon_operators", "pantheon.arith", "-"], cwd=tmp_path, input=b'{"expression": "2*3"}',
                       capture_output=True, timeout=60, env=env)
    assert r.returncode == 0 and json.loads(r.stdout)["result"]["canonical"] == "6"
