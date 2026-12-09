"""HIVE v4 zero-model deterministic operators (RCP01/RCP02 style, RULES topology).

Six pure operators, each mapped to ONE exact capability and a deliberately narrow
scope. No eval/exec of input, no network, no files, no subprocess, no model, no
clock, no randomness. Input is one JSON mapping; output is one canonical JSON-safe
envelope (``hive-pantheon-operator-result-v1``) that keeps hashes of every raw
payload so an executor can bind it to its own scoped input paths.

This module mints NO claims, VER markers, grants or qualification. The manifest
fingerprints identify the implementation only; they say nothing about accuracy
outside the explicit fixture scopes.

    python -m hive.pantheon_operators <tool_id> <input.json|-> [output.json]
    python -m hive.pantheon_operators --list
"""
from __future__ import annotations

import ast
import base64
import binascii
import csv
import hashlib
import html.parser
import io
import json
import math
import re
import sys
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path

ENVELOPE_SCHEMA = "hive-pantheon-operator-result-v1"
MAX_INPUT_BYTES = 64 * 1024        # canonical input mapping
MAX_OUTPUT_BYTES = 60_000          # stays under the work_orders 64 KiB adapter response cap
MAX_DEPTH, MAX_NODES = 12, 20_000

try:
    MODULE_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
except OSError:  # frozen/zipped: fingerprint honestly unavailable
    MODULE_SHA256 = "unavailable"


class Refuse(Exception):
    """A deterministic, input-caused refusal (never an internal crash)."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def _canon(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _sha(data):
    return hashlib.sha256(data if isinstance(data, bytes) else _canon(data).encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ validation helpers
def _walk(value):
    """Reject non-JSON, floats, lone surrogates, deep or huge inputs before any operator sees them."""
    stack, nodes = [(value, 1)], 0
    while stack:
        v, d = stack.pop()
        nodes += 1
        if d > MAX_DEPTH or nodes > MAX_NODES:
            raise Refuse("limit_exceeded", "input is too deep or has too many nodes")
        if v is None or type(v) in (bool, int):
            continue
        if type(v) is str:
            try:
                v.encode("utf-8")
            except UnicodeEncodeError:
                raise Refuse("invalid_input", "string contains a lone surrogate") from None
        elif type(v) is list:
            stack.extend((x, d + 1) for x in v)
        elif type(v) is dict:
            for k, x in v.items():
                if type(k) is not str:
                    raise Refuse("invalid_input", "object keys must be strings")
                stack.append((k, d + 1))
                stack.append((x, d + 1))
        else:
            raise Refuse("invalid_input", "only null, boolean, integer, string, array and object are accepted; send decimals as strings")


def _keys(m, required, optional, where):
    if type(m) is not dict:
        raise Refuse("invalid_input", f"{where} must be an object")
    for k in m:
        if k not in required and k not in optional:
            raise Refuse("invalid_input", f"{where}: unknown key {k!r}")
    for k in required:
        if k not in m:
            raise Refuse("invalid_input", f"{where}: missing key {k!r}")
    return m


def _str(v, where, limit, empty=False):
    if type(v) is not str or (not empty and not v) or len(v) > limit:
        raise Refuse("invalid_input", f"{where} must be a{'' if empty else ' non-empty'} string of at most {limit} characters")
    return v


def _int(v, where, lo, hi):
    if type(v) is not int or not lo <= v <= hi:
        raise Refuse("invalid_input", f"{where} must be an integer in {lo}..{hi}")
    return v


def _bool(v, where):
    if type(v) is not bool:
        raise Refuse("invalid_input", f"{where} must be a boolean")
    return v


def _payload(m, where, raw, limit=MAX_INPUT_BYTES):
    """Text/bytes via exactly one of data (UTF-8 text) or data_b64 (base64 bytes)."""
    if ("data" in m) == ("data_b64" in m):
        raise Refuse("invalid_input", f"{where}: give exactly one of data or data_b64")
    if "data" in m:
        data = _str(m["data"], "data", limit, empty=True).encode("utf-8")
    else:
        try:
            data = base64.b64decode(_str(m["data_b64"], "data_b64", limit * 2, empty=True), validate=True)
        except (binascii.Error, ValueError):
            raise Refuse("invalid_input", "data_b64 is not valid base64") from None
    if len(data) > limit:
        raise Refuse("limit_exceeded", f"payload exceeds {limit} bytes")
    raw.append({"name": "data", "sha256": _sha(data), "bytes": len(data)})
    return data


def _utf8(data):
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise Refuse("unsupported_format", "payload is not valid UTF-8 text") from None
    bom = text.startswith("﻿")
    return (text[1:] if bom else text), bom


def _norm(s):
    return " ".join(unicodedata.normalize("NFKC", s).casefold().split())


# ------------------------------------------------------------------ C02 arithmetic
_MAX_BITS = 1024


class _Arith:
    """Recursive descent over + - * / // % ** and parentheses on exact rationals. No eval."""

    def __init__(self, text):
        self.toks, i, n = [], 0, len(text)
        while i < n:
            c = text[i]
            if c in " \t\n":
                i += 1
            elif "0" <= c <= "9":
                j = i
                while j < n and "0" <= text[j] <= "9":
                    j += 1
                if j < n and text[j] == "." and j + 1 < n and "0" <= text[j + 1] <= "9":
                    j += 1
                    while j < n and "0" <= text[j] <= "9":
                        j += 1
                if j - i > 100:
                    raise Refuse("limit_exceeded", "numeric literal longer than 100 characters")
                self.toks.append(("n", text[i:j]))
                i = j
            elif text.startswith("**", i) or text.startswith("//", i):
                self.toks.append(("o", text[i:i + 2]))
                i += 2
            elif c in "+-*/%()":
                self.toks.append(("o", c))
                i += 1
            else:
                raise Refuse("parse_error", f"unsupported character {c!r} at offset {i}")
            if len(self.toks) > 300:
                raise Refuse("limit_exceeded", "expression has more than 300 tokens")
        self.pos, self.depth = 0, 0

    def peek(self):
        return self.toks[self.pos] if self.pos < len(self.toks) else (None, None)

    def take(self):
        t = self.peek()
        self.pos += 1
        return t

    def check(self, v):
        if v.numerator.bit_length() > _MAX_BITS or v.denominator.bit_length() > _MAX_BITS:
            raise Refuse("limit_exceeded", "intermediate value exceeds 1024 bits")
        return v

    def parse(self):
        if not self.toks:
            raise Refuse("parse_error", "empty expression")
        v = self.expr()
        if self.pos != len(self.toks):
            raise Refuse("parse_error", "unexpected token after expression")
        return v

    def expr(self):
        v = self.term()
        while self.peek() in (("o", "+"), ("o", "-")):
            op = self.take()[1]
            r = self.term()
            v = self.check(v + r if op == "+" else v - r)
        return v

    def term(self):
        v = self.unary()
        while self.peek()[0] == "o" and self.peek()[1] in ("*", "/", "//", "%"):
            op = self.take()[1]
            r = self.unary()
            if op in ("/", "//", "%") and r == 0:
                raise Refuse("division_by_zero", "division or modulo by zero")
            v = self.check(v * r if op == "*" else v / r if op == "/" else v // r if op == "//" else v % r)
        return v

    def unary(self):
        t = self.peek()
        if t in (("o", "+"), ("o", "-")):
            self.take()
            self.depth += 1
            if self.depth > 40:
                raise Refuse("limit_exceeded", "nesting deeper than 40")
            v = self.unary()
            self.depth -= 1
            return -v if t[1] == "-" else v
        return self.power()

    def power(self):
        base = self.atom()
        if self.peek() == ("o", "**"):
            self.take()
            self.depth += 1
            if self.depth > 40:
                raise Refuse("limit_exceeded", "nesting deeper than 40")
            e = self.unary()
            self.depth -= 1
            if e.denominator != 1:
                raise Refuse("unsupported_input", "only integer exponents are supported")
            if abs(e) > 256:
                raise Refuse("limit_exceeded", "exponent magnitude above 256")
            e = int(e)
            if base == 0 and e < 0:
                raise Refuse("division_by_zero", "zero to a negative power")
            if max(base.numerator.bit_length(), base.denominator.bit_length()) * abs(e) > _MAX_BITS:
                raise Refuse("limit_exceeded", "power result would exceed 1024 bits")
            return self.check(base ** e)
        return base

    def atom(self):
        kind, val = self.take()
        if kind == "n":
            return Fraction(val)
        if (kind, val) == ("o", "("):
            self.depth += 1
            if self.depth > 40:
                raise Refuse("limit_exceeded", "nesting deeper than 40")
            v = self.expr()
            self.depth -= 1
            if self.take() != ("o", ")"):
                raise Refuse("parse_error", "missing closing parenthesis")
            return v
        raise Refuse("parse_error", "expected a number or parenthesis")


def _decimal_text(v):
    d, twos, fives = v.denominator, 0, 0
    while d % 2 == 0:
        d //= 2
        twos += 1
    while d % 5 == 0:
        d //= 5
        fives += 1
    if d != 1:
        return None
    k = max(twos, fives)
    digits = str(abs(v.numerator) * 10 ** k // v.denominator).rjust(k + 1, "0")
    text = digits[:-k] + "." + digits[-k:] if k else digits
    return ("-" if v < 0 else "") + text


def op_arith(m, raw):
    _keys(m, ("expression",), (), "input")
    expr = _str(m["expression"], "expression", 512)
    raw.append({"name": "expression", "sha256": _sha(expr.encode("utf-8")), "bytes": len(expr.encode("utf-8"))})
    v = _Arith(expr).parse()
    return {"canonical": str(v.numerator) if v.denominator == 1 else f"{v.numerator}/{v.denominator}",
            "numerator": str(v.numerator), "denominator": str(v.denominator),
            "is_integer": v.denominator == 1, "decimal": _decimal_text(v)}


# ------------------------------------------------------------------ C03 Python source inspection
_FLAGGED = frozenset({"eval", "exec", "compile", "__import__", "os.system", "os.popen",
                      "subprocess.run", "subprocess.call", "subprocess.Popen", "subprocess.check_output"})


def _dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def op_pyast(m, raw):
    _keys(m, ("source",), ("required_functions",), "input")
    src = _str(m["source"], "source", 32768, empty=True)
    req = m.get("required_functions", [])
    if type(req) is not list or len(req) > 32:
        raise Refuse("invalid_input", "required_functions must be a list of at most 32 names")
    req = [_str(r, "required_functions item", 128) for r in req]
    raw.append({"name": "source", "sha256": _sha(src.encode("utf-8")), "bytes": len(src.encode("utf-8"))})
    if "\x00" in src:
        raise Refuse("invalid_input", "source contains a NUL character")
    out = {"syntax_valid": False, "error": None, "node_count": 0, "line_count": src.count("\n") + (1 if src and not src.endswith("\n") else 0),
           "functions": [], "classes": [], "imports": [], "flagged_calls": [], "missing_required": []}
    try:
        tree = ast.parse(src, filename="<input>", mode="exec")  # parse only; nothing is compiled or run
    except SyntaxError as e:
        out["error"] = {"message": str(e.msg), "lineno": e.lineno, "offset": e.offset}
        out["missing_required"] = sorted(set(req))
        return out
    except (RecursionError, MemoryError):
        raise Refuse("limit_exceeded", "source is too deeply nested to inspect") from None
    out["syntax_valid"] = True
    funcs, classes, imports, flagged, count = [], [], set(), [], 0
    stack = [(tree, "")]
    while stack:
        node, qual = stack.pop()
        count += 1
        if count > 50_000:
            raise Refuse("limit_exceeded", "more than 50000 syntax nodes")
        child_qual = qual
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            q = (qual + "." if qual else "") + node.name
            a = node.args
            funcs.append({"qualname": q, "lineno": node.lineno, "async": isinstance(node, ast.AsyncFunctionDef),
                          "args": len(a.posonlyargs) + len(a.args) + len(a.kwonlyargs) + bool(a.vararg) + bool(a.kwarg),
                          "decorators": len(node.decorator_list)})
            child_qual = q
        elif isinstance(node, ast.ClassDef):
            q = (qual + "." if qual else "") + node.name
            classes.append({"qualname": q, "lineno": node.lineno, "bases": len(node.bases)})
            child_qual = q
        elif isinstance(node, ast.Import):
            imports.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            imports.add("." * node.level + (node.module or ""))
        elif isinstance(node, ast.Call):
            name = _dotted(node.func)
            if name in _FLAGGED:
                flagged.append({"name": name, "lineno": node.lineno})
        stack.extend((c, child_qual) for c in ast.iter_child_nodes(node))
    have = {f["qualname"] for f in funcs}
    out.update(node_count=count, functions=sorted(funcs, key=lambda f: (f["lineno"], f["qualname"])),
               classes=sorted(classes, key=lambda c: (c["lineno"], c["qualname"])), imports=sorted(imports),
               flagged_calls=sorted(flagged, key=lambda f: (f["lineno"], f["name"])),
               missing_required=sorted({r for r in req if r not in have}))
    return out


# ------------------------------------------------------------------ C07 lexical search / rerank
_TOKEN = re.compile(r"[^\W_]+")  # linear scan, no nested quantifiers


def _tokens(text):
    return [(unicodedata.normalize("NFKC", t.group()).casefold(), t.start(), t.end()) for t in _TOKEN.finditer(text)]


def op_lexrank(m, raw):
    _keys(m, ("query", "candidates"), ("method", "k"), "input")
    query = _str(m["query"], "query", 1024)
    method = m.get("method", "tokenized_bm25")
    if method not in ("tokenized_bm25", "naive_substring"):
        raise Refuse("invalid_input", "method must be tokenized_bm25 or naive_substring")
    cands = m["candidates"]
    if type(cands) is not list or not 1 <= len(cands) <= 100:
        raise Refuse("invalid_input", "candidates must be a list of 1..100 items")
    k = _int(m["k"], "k", 1, 100) if "k" in m else len(cands)
    ids, docs = set(), []
    for i, c in enumerate(cands):
        _keys(c, ("id", "text"), (), f"candidates[{i}]")
        cid = _str(c["id"], f"candidates[{i}].id", 128)
        if cid in ids:
            raise Refuse("invalid_input", f"duplicate candidate id {cid!r}")
        ids.add(cid)
        docs.append((cid, _str(c["text"], f"candidates[{i}].text", 16384, empty=True)))
    raw.append({"name": "query", "sha256": _sha(query.encode("utf-8")), "bytes": len(query.encode("utf-8"))})
    for cid, text in docs:
        b = text.encode("utf-8")
        raw.append({"name": "candidate:" + cid, "sha256": _sha(b), "bytes": len(b)})
    scored = []
    if method == "naive_substring":
        # Baseline: whitespace split, case-sensitive substring hit count, no tokenization or statistics.
        terms = list(dict.fromkeys(query.split()))
        if not terms:
            raise Refuse("invalid_input", "query has no terms")
        for idx, (cid, text) in enumerate(docs):
            hits = [(t, text.find(t)) for t in terms if t in text]
            scored.append((float(len(hits)), idx, cid, text, sorted(t for t, _ in hits),
                           [[p, p + len(t)] for t, p in hits][:16]))
    else:
        qterms = list(dict.fromkeys(t for t, _, _ in _tokens(query)))
        if not qterms or len(qterms) > 32:
            raise Refuse("invalid_input", "query needs 1..32 distinct terms")
        toks = [_tokens(text) for _, text in docs]
        n = len(docs)
        avgdl = (sum(len(t) for t in toks) / n) or 1.0
        df = {q: sum(1 for t in toks if any(x[0] == q for x in t)) for q in qterms}
        k1, b = 1.5, 0.75
        for idx, ((cid, text), tk) in enumerate(zip(docs, toks)):
            tf = {}
            for term, _s, _e in tk:
                tf[term] = tf.get(term, 0) + 1
            score, matched, spans = 0.0, [], []
            for q in qterms:
                f = tf.get(q, 0)
                if f:
                    idf = math.log(1 + (n - df[q] + 0.5) / (df[q] + 0.5))
                    score += idf * f * (k1 + 1) / (f + k1 * (1 - b + b * len(tk) / avgdl))
                    matched.append(q)
            spans = [[s, e] for term, s, e in tk if term in matched][:16]
            scored.append((score, idx, cid, text, sorted(matched), spans))
    scored.sort(key=lambda r: (-r[0], r[1]))  # stable tie-break on source order
    ranking = [{"id": cid, "rank": r, "score": f"{score:.9f}", "matched_terms": matched, "spans": spans,
                "text_sha256": _sha(text.encode("utf-8")), "source_index": idx}
               for r, (score, idx, cid, text, matched, spans) in enumerate(scored[:k], 1)]
    return {"method": method, "total_candidates": len(docs), "ranking": ranking}


# ------------------------------------------------------------------ C08 JSON/CSV exact field extraction
class _Dup(Exception):
    pass


def _pairs(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise _Dup(k)
        d[k] = v
    return d


def _bad_const(name):
    raise Refuse("parse_error", f"non-finite JSON constant {name} is not accepted")


def _render(v):
    if isinstance(v, Decimal):
        return {"decimal": str(v)}
    if isinstance(v, list):
        return [_render(x) for x in v]
    if isinstance(v, dict):
        return {k: _render(x) for k, x in v.items()}
    return v


def _jtype(v):
    return ("null" if v is None else "boolean" if type(v) is bool else "integer" if type(v) is int else
            "number" if isinstance(v, Decimal) else "string" if type(v) is str else "array" if type(v) is list else "object")


def _pointer(path):
    return "".join("/" + str(p).replace("~", "~0").replace("/", "~1") for p in path)


_TYPES = ("any", "string", "integer", "number", "boolean", "null", "object", "array")


def op_fields(m, raw):
    _keys(m, ("format", "fields"), ("data", "data_b64", "delimiter"), "input")
    fmt = m["format"]
    if fmt not in ("json", "csv"):
        raise Refuse("invalid_input", "format must be json or csv")
    specs = m["fields"]
    if type(specs) is not list or not 1 <= len(specs) <= 32:
        raise Refuse("invalid_input", "fields must be a list of 1..32 specs")
    names, plan = set(), []
    for i, s in enumerate(specs):
        _keys(s, ("name", fmt == "json" and "path" or "column"), ("type", "required"), f"fields[{i}]")
        name = _str(s["name"], f"fields[{i}].name", 64)
        if name in names:
            raise Refuse("invalid_input", f"duplicate field name {name!r}")
        names.add(name)
        typ = s.get("type", "any")
        if typ not in _TYPES:
            raise Refuse("invalid_input", f"fields[{i}].type must be one of {list(_TYPES)}")
        if fmt == "json":
            path = s["path"]
            if type(path) is not list or len(path) > 16 or not all((type(p) is str) or (type(p) is int and 0 <= p < 100000) for p in path):
                raise Refuse("invalid_input", f"fields[{i}].path must be a list (max 16) of strings and non-negative integers")
            plan.append((name, path, typ, _bool(s.get("required", False), "required")))
        else:
            plan.append((name, _str(s["column"], f"fields[{i}].column", 128), typ, _bool(s.get("required", False), "required")))
    data = _payload(m, "input", raw)
    text, bom = _utf8(data)
    missing, records = [], []

    def coerce(raw_value, typ):
        if typ in ("any", "string"):
            return raw_value, None
        if typ == "integer" and re.fullmatch(r"-?[0-9]+", raw_value) and len(raw_value) < 4000:
            return int(raw_value), None
        if typ == "number" and re.fullmatch(r"-?[0-9]+(\.[0-9]+)?", raw_value) and len(raw_value) < 100:
            return {"decimal": raw_value}, None
        if typ == "boolean" and raw_value in ("true", "false"):
            return raw_value == "true", None
        return raw_value, "type_mismatch"

    if fmt == "json":
        try:
            doc = json.loads(text, object_pairs_hook=_pairs, parse_float=Decimal, parse_constant=_bad_const)
        except _Dup as e:
            raise Refuse("parse_error", f"duplicate JSON object key {e.args[0]!r}") from None
        except RecursionError:
            raise Refuse("limit_exceeded", "JSON nesting is too deep") from None
        except ValueError as e:
            raise Refuse("parse_error", "invalid JSON: " + str(e)[:120]) from None
        out = []
        for name, path, typ, req in plan:
            cur, found = doc, True
            for seg in path:
                if type(seg) is str and type(cur) is dict and seg in cur:
                    cur = cur[seg]
                elif type(seg) is int and type(cur) is list and seg < len(cur):
                    cur = cur[seg]
                else:
                    found = False
                    break
            if not found:
                if req:
                    missing.append(name)
                out.append({"name": name, "found": False, "type": None, "value": None, "error": None, "provenance": {"pointer": _pointer(path)}})
                continue
            t = _jtype(cur)
            err = None if typ == "any" or t == typ or (typ == "number" and t == "integer") else "type_mismatch"
            out.append({"name": name, "found": True, "type": t, "value": _render(cur), "error": err, "provenance": {"pointer": _pointer(path)}})
        records.append({"row": 0, "fields": out})
    else:
        delim = m.get("delimiter", ",")
        if delim not in (",", ";", "\t", "|"):
            raise Refuse("invalid_input", "delimiter must be one of , ; tab |")
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delim, strict=True)
        try:
            header = next((r for r in reader if r), None)
            if header is None:
                raise Refuse("parse_error", "CSV has no header row")
            if len(header) > 64 or len(set(header)) != len(header) or "" in header:
                raise Refuse("parse_error", "CSV header needs 1..64 unique non-empty columns")
            for rn, row in enumerate((r for r in reader if r), 1):
                if rn > 500:
                    raise Refuse("limit_exceeded", "more than 500 CSV data rows")
                if len(row) != len(header):
                    raise Refuse("parse_error", f"CSV data row {rn} has {len(row)} cells; header has {len(header)}")
                out = []
                for name, col, typ, req in plan:
                    if col not in header:
                        if req:
                            missing.append(f"{rn}:{name}")
                        out.append({"name": name, "found": False, "type": None, "value": None, "error": None,
                                    "provenance": {"row": rn, "line": reader.line_num, "column": col, "column_index": None}})
                        continue
                    ci = header.index(col)
                    value, err = coerce(row[ci], typ)
                    out.append({"name": name, "found": True, "type": "string" if typ in ("any", "string") or err else typ,
                                "value": value, "error": err,
                                "provenance": {"row": rn, "line": reader.line_num, "column": col, "column_index": ci}})
                records.append({"row": rn, "fields": out})
        except csv.Error as e:
            raise Refuse("parse_error", "invalid CSV: " + str(e)[:120]) from None
    return {"format": fmt, "bom_stripped": bom, "complete": not missing, "missing_required": missing, "records": records}


# ------------------------------------------------------------------ C09 structured contradiction check
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _date(v, where):
    if type(v) is not str or not _DATE.fullmatch(v):
        raise Refuse("invalid_input", f"{where} must be a YYYY-MM-DD date string")
    try:
        return date.fromisoformat(v)
    except ValueError:
        raise Refuse("invalid_input", f"{where} is not a real calendar date") from None


def _claim(c, i):
    _keys(c, ("entity", "property", "value"), ("negated", "unit", "time", "scope"), f"claims[{i}]")
    v = c["value"]
    if type(v) is bool:
        kind, val = "boolean", v
    elif type(v) is int:
        kind, val = "number", Fraction(v)
    elif type(v) is str:
        kind, val = "string", _norm(_str(v, "value", 512))
    elif type(v) is dict:
        _keys(v, ("decimal",), (), "value")
        try:
            kind, val = "number", Fraction(Decimal(_str(v["decimal"], "value.decimal", 100)))
        except (InvalidOperation, ValueError):
            raise Refuse("invalid_input", "value.decimal is not a decimal number") from None
    else:
        raise Refuse("invalid_input", "value must be a string, integer, boolean or {decimal}")
    unit = c.get("unit")
    unit = None if unit is None else _norm(_str(unit, "unit", 64))
    t = c.get("time")
    if t is not None:
        _keys(t, (), ("start", "end", "at"), "time")
        if "at" in t:
            if len(t) != 1:
                raise Refuse("invalid_input", "time.at cannot be combined with start/end")
            t = {"start": t["at"], "end": t["at"]}
        lo = _date(t["start"], "time.start") if t.get("start") is not None else None
        hi = _date(t["end"], "time.end") if t.get("end") is not None else None
        if lo is None and hi is None:
            raise Refuse("invalid_input", "time needs start, end or at")
        if lo and hi and lo > hi:
            raise Refuse("invalid_input", "time.start is after time.end")
        t = (lo, hi)
    sc = c.get("scope")
    if sc is not None:
        if type(sc) is not dict or len(sc) > 8:
            raise Refuse("invalid_input", "scope must be an object of at most 8 dimensions")
        sc = {_norm(_str(k, "scope key", 64)): _norm(_str(x, "scope value", 128)) for k, x in sc.items()}
    return {"entity": _norm(_str(c["entity"], "entity", 256)), "property": _norm(_str(c["property"], "property", 256)),
            "kind": kind, "val": val, "negated": _bool(c.get("negated", False), "negated"), "unit": unit, "time": t, "scope": sc or {}}


def _show(c):
    iso = lambda d: None if d is None else d.isoformat()
    val = c["val"]
    return {"entity": c["entity"], "property": c["property"], "kind": c["kind"],
            "value": str(val) if isinstance(val, Fraction) else val, "negated": c["negated"], "unit": c["unit"],
            "time": None if c["time"] is None else {"start": iso(c["time"][0]), "end": iso(c["time"][1])},
            "scope": dict(sorted(c["scope"].items()))}


def op_contradict(m, raw):
    _keys(m, ("claims",), ("single_valued",), "input")
    cl = m["claims"]
    if type(cl) is not list or len(cl) != 2:
        raise Refuse("invalid_input", "claims must be a list of exactly two structured claims")
    single = _bool(m.get("single_valued", False), "single_valued")
    a, b = (_claim(c, i) for i, c in enumerate(cl))
    for i, c in enumerate(cl):
        d = _canon(c).encode("utf-8")
        raw.append({"name": f"claims[{i}]", "sha256": _sha(d), "bytes": len(d)})
    ctx = {"comparable": False, "time_overlap": None}

    def done(label, *reasons):
        return {"label": label, "reasons": list(reasons), "context": ctx, "claims": [_show(a), _show(b)]}

    if a["entity"] != b["entity"]:
        return done("not_comparable", "different_entity")
    if a["property"] != b["property"]:
        return done("not_comparable", "different_property")
    if a["scope"] != b["scope"]:
        return done("not_comparable", "different_scope")
    ta, tb = a["time"], b["time"]
    if (ta is None) != (tb is None):
        return done("not_comparable", "time_given_on_one_side_only")
    if ta is not None:
        lo = max((x for x in (ta[0], tb[0]) if x), default=None)
        hi = min((x for x in (ta[1], tb[1]) if x), default=None)
        if lo and hi and lo > hi:
            return done("not_comparable", "disjoint_time")
        ctx["time_overlap"] = {"start": lo and lo.isoformat(), "end": hi and hi.isoformat()}
    if a["unit"] != b["unit"]:
        return done("not_comparable", "unit_mismatch")
    if a["kind"] != b["kind"]:
        return done("not_comparable", "value_kind_mismatch")
    ctx["comparable"] = True
    same = a["val"] == b["val"]
    if a["negated"] == b["negated"]:
        if same:
            return done("agreement", "same_assertion")
        if not a["negated"] and single:
            return done("contradiction", "different_values_for_single_valued_property")
        return done("consistent", "different_values_not_exclusive")
    if same:
        return done("contradiction", "affirmation_versus_negation_of_same_value")
    return done("consistent", "negation_of_a_different_value")


# ------------------------------------------------------------------ C20 native structured-text document parsing
_MD_HEAD = re.compile(r"(#{1,6})[ \t]+(.*\S)[ \t]*")
_MD_LIST = re.compile(r"([ \t]*)([-*+]|[0-9]{1,9}[.)])[ \t]+(.*)")
_MD_SEP = re.compile(r"\|?[ \t]*:?-{3,}:?[ \t]*(\|[ \t]*:?-{3,}:?[ \t]*)*\|?[ \t]*")
_MAX_BLOCKS = 1000


def _block(btype, text, line, line_end, level=None, rows=None, ordered=None):
    return {"type": btype, "level": level, "text": text, "line": line, "line_end": line_end, "rows": rows, "ordered": ordered}


def _cells(line):
    s = line.strip()
    s = s[1:] if s.startswith("|") else s
    s = s[:-1] if s.endswith("|") else s
    return [c.strip() for c in s.split("|")]


def _markdown(text, plain):
    lines, blocks, para, i = text.split("\n"), [], [], 0

    def flush(end):
        if para:
            blocks.append(_block("paragraph", " ".join(s.strip() for _, s in para), para[0][0], end))
            para.clear()

    while i < len(lines):
        ln, no = lines[i], i + 1
        if not ln.strip():
            flush(no - 1)
        elif plain:
            para.append((no, ln))
        elif ln.lstrip().startswith("```"):
            flush(no - 1)
            j = i + 1
            while j < len(lines) and not lines[j].lstrip().startswith("```"):
                j += 1
            if j >= len(lines):
                raise Refuse("parse_error", f"unterminated code fence opened at line {no}")
            blocks.append(_block("code", "\n".join(lines[i + 1:j]), no, j + 1))
            i = j
        elif _MD_HEAD.fullmatch(ln):
            flush(no - 1)
            h = _MD_HEAD.fullmatch(ln)
            blocks.append(_block("heading", h.group(2), no, no, level=len(h.group(1))))
        elif ln.lstrip().startswith("|") and i + 1 < len(lines) and "|" in lines[i + 1] and _MD_SEP.fullmatch(lines[i + 1].strip()):
            flush(no - 1)
            rows, j = [_cells(ln)], i + 2
            while j < len(lines) and lines[j].lstrip().startswith("|"):
                rows.append(_cells(lines[j]))
                j += 1
            blocks.append(_block("table", "\n".join(" | ".join(r) for r in rows), no, j, rows=rows))
            i = j - 1
        elif _MD_LIST.fullmatch(ln):
            flush(no - 1)
            li = _MD_LIST.fullmatch(ln)
            blocks.append(_block("list_item", li.group(3).strip(), no, no, level=1 + len(li.group(1).replace("\t", "  ")) // 2,
                                 ordered=li.group(2)[0].isdigit()))
        else:
            para.append((no, ln))
        i += 1
        if len(blocks) > _MAX_BLOCKS:
            raise Refuse("limit_exceeded", f"more than {_MAX_BLOCKS} blocks")
    flush(len(lines))
    return blocks


class _Html(html.parser.HTMLParser):
    BLOCKS = {"h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "pre"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks, self.cur, self.skip, self.depth = [], None, 0, 0
        self.table, self.row, self.cell, self.lists = None, None, None, []
        self.skipped = 0

    def _add(self, b):
        self.blocks.append(b)
        if len(self.blocks) > _MAX_BLOCKS:
            raise Refuse("limit_exceeded", f"more than {_MAX_BLOCKS} blocks")

    def _close_cur(self):
        if self.cur:
            t, level, ordered, parts, line = self.cur
            text = "".join(parts) if t == "code" else " ".join("".join(parts).split())
            if text:
                self._add(_block(t, text, line, max(line, self.getpos()[0]), level=level, ordered=ordered))
            self.cur = None

    def handle_starttag(self, tag, attrs):
        self.depth += 1
        if self.depth > 64:
            raise Refuse("limit_exceeded", "HTML nesting deeper than 64")
        if tag in ("script", "style"):
            self.skip += 1
            self.skipped += 1
        elif tag == "table":
            if self.table is not None:
                raise Refuse("unsupported_input", "nested tables are not supported")
            self._close_cur()
            self.table, self.row, self.cell = ([], None, None)
            self.table_line = self.getpos()[0]
        elif tag == "tr" and self.table is not None:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
        elif tag in ("ul", "ol"):
            self.lists.append(tag == "ol")
        elif tag in self.BLOCKS and self.table is None:
            self._close_cur()
            if tag == "li":
                self.cur = ("list_item", len(self.lists) or 1, bool(self.lists and self.lists[-1]), [], self.getpos()[0])
            elif tag == "pre":
                self.cur = ("code", None, None, [], self.getpos()[0])
            elif tag == "p":
                self.cur = ("paragraph", None, None, [], self.getpos()[0])
            else:
                self.cur = ("heading", int(tag[1]), None, [], self.getpos()[0])

    def handle_endtag(self, tag):
        self.depth = max(0, self.depth - 1)
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        elif tag in ("td", "th") and self.cell is not None and self.row is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None and self.table is not None:
            self.table.append(self.row)
            self.row = None
        elif tag == "table" and self.table is not None:
            rows = [r for r in self.table if r]
            if rows:
                self._add(_block("table", "\n".join(" | ".join(r) for r in rows), self.table_line, self.getpos()[0], rows=rows))
            self.table = self.row = self.cell = None
        elif tag in ("ul", "ol") and self.lists:
            self.lists.pop()
        elif tag in self.BLOCKS and self.table is None:
            self._close_cur()

    def handle_data(self, data):
        if self.skip:
            return
        if self.cell is not None:
            self.cell.append(data)
        elif self.cur is not None:
            self.cur[3].append(data)
        elif self.table is None and data.strip():
            self.cur = ("paragraph", None, None, [data], self.getpos()[0])


def _html(text):
    p = _Html()
    p.feed(text)
    p.close()
    p._close_cur()
    return p.blocks, p.skipped


_MAGIC = ((b"%PDF-", "pdf"), (b"\x89PNG", "png"), (b"\xff\xd8\xff", "jpeg"), (b"GIF8", "gif"), (b"PK\x03\x04", "zip"), (b"BM", "bmp"))


def op_docparse(m, raw):
    _keys(m, ("format",), ("data", "data_b64"), "input")
    fmt = m["format"]
    if fmt not in ("auto", "text", "markdown", "html"):
        raise Refuse("invalid_input", "format must be auto, text, markdown or html")
    data = _payload(m, "input", raw)
    for magic, kind in _MAGIC:
        if data.startswith(magic):
            raise Refuse("unsupported_format", f"{kind} content is not supported: no PDF parser and no OCR in this operator")
    if b"\x00" in data:
        raise Refuse("unsupported_format", "binary content is not supported")
    text, bom = _utf8(data)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if fmt == "auto":
        fmt = "html" if re.match(r"\s*<(!doctype|html|body|h[1-6]|p|table|ul|ol|div)\b", text, re.I) else "markdown"
    skipped = 0
    if fmt == "html":
        blocks, skipped = _html(text)
    else:
        blocks = _markdown(text, plain=(fmt == "text"))
    for i, b in enumerate(blocks):
        b["index"] = i
    return {"format": fmt, "bom_stripped": bom, "text_sha256": _sha(text.encode("utf-8")), "char_count": len(text),
            "block_count": len(blocks), "blocks": blocks, "skipped_script_style": skipped,
            "ocr": "not_supported", "reading_order": "source_order"}


# ------------------------------------------------------------------ registry and dispatch
_COMMON_LIMITS = {"max_input_bytes": MAX_INPUT_BYTES, "max_output_bytes": MAX_OUTPUT_BYTES,
                  "max_depth": MAX_DEPTH, "max_nodes": MAX_NODES}


def _spec(tid, cap, cap_name, kind, fn, in_schema, out_schema, summary, supported, unsupported, limits, required):
    return {"tool_id": tid, "operator": f"hive:tool:{tid}@1", "tool_version": 1, "capability": cap, "capability_name": cap_name,
            "operator_kind": kind, "capability_input_schema": in_schema, "capability_output_schema": out_schema,
            "operator_input_schema": f"schema:{tid}.input@v1", "operator_output_schema": f"schema:{tid}.result@v1",
            "summary": summary, "supported": supported, "unsupported": unsupported, "limits": {**_COMMON_LIMITS, **limits},
            "required_input_keys": required, "fn": fn}


TOOLS = {s["tool_id"]: s for s in (
    _spec("pantheon.arith", "hive:cap:C02", "Mathematical reasoning", "calculator", op_arith,
          "schema:numeric_problem@v1", "schema:numeric_answer@v1",
          "Exact evaluation of one integer/decimal-literal arithmetic expression to a rational.",
          ["+ - * / // % ** and parentheses", "ASCII decimal literals (exact), integer exponents -256..256"],
          ["word problems, algebra, units, symbols, functions, floats/scientific notation", "reasoning quality (answer only)"],
          {"max_expression_chars": 512, "max_bits": _MAX_BITS, "max_nesting": 40}, ["expression"]),
    _spec("pantheon.pyast", "hive:cap:C03", "Programming", "parser", op_pyast,
          "schema:source_task@v1", "schema:source_patch@v1",
          "Parse-only inspection of Python source: syntax validity, definitions, imports, flagged dynamic calls, required functions.",
          ["syntax validity for the running CPython grammar", "function/class/import inventory", "presence of named functions"],
          ["executing or testing code", "semantic correctness, types, style", "code generation or repair", "other languages"],
          {"max_source_chars": 32768, "max_nodes_walked": 50000}, ["source"]),
    _spec("pantheon.lexrank", "hive:cap:C07", "Search re-ranking", "classical_search", op_lexrank,
          "schema:rank_candidates@v1", "schema:ranked_evidence@v1",
          "Deterministic lexical rerank of a frozen candidate pool: naive_substring baseline or tokenized_bm25 challenger.",
          ["fixed candidate pool (no retrieval)", "Unicode NFKC+casefold word tokens", "stable source-order ties"],
          ["semantic/synonym matching", "stemming, phrases", "relevance judgments or nDCG claims"],
          {"max_candidates": 100, "max_text_chars": 16384, "max_query_terms": 32}, ["query", "candidates"]),
    _spec("pantheon.fields", "hive:cap:C08", "Information extraction", "parser", op_fields,
          "schema:document@v1", "schema:structured_fields@v1",
          "Exact field lookup in JSON (by key/index path) or CSV (by header name) with UTF-8 and location provenance.",
          ["JSON objects via explicit path lists", "CSV with header, one of , ; tab |", "optional strict type check"],
          ["free text, dates/units normalization, NER", "fuzzy column or key matching", "duplicate JSON keys, ragged CSV"],
          {"max_fields": 32, "max_csv_rows": 500, "max_csv_columns": 64}, ["format", "fields"]),
    _spec("pantheon.contradict", "hive:cap:C09", "Contradiction detection", "rules", op_contradict,
          "schema:claim_pair@v1", "schema:entailment_label@v1",
          "Compare two STRUCTURED claims about one entity/property keeping negation, time, scope and unit.",
          ["same entity+property+scope+unit with overlapping time", "single_valued flag for exclusive properties"],
          ["natural-language sentences", "world knowledge or truth", "unit conversion, synonym or entity resolution"],
          {"max_scope_dimensions": 8}, ["claims"]),
    _spec("pantheon.docparse", "hive:cap:C20", "Document recognition", "parser", op_docparse,
          "schema:document@v1", "schema:structured_document@v1",
          "Native-text structure recognition (headings, paragraphs, lists, tables, code) in text, Markdown or HTML.",
          ["UTF-8 text/Markdown (ATX headings, lists, pipe tables, fences)", "HTML h1-h6 p li pre table", "source reading order"],
          ["PDF, images and scans (no OCR, refused explicitly)", "layout/geometry, setext headings, nested tables", "spreadsheets, office files"],
          {"max_blocks": _MAX_BLOCKS}, ["format"]),
)}
for _t in TOOLS.values():
    _t["spec_sha256"] = _sha({k: v for k, v in _t.items() if k != "fn"})
_ALIASES = {t["operator"]: i for i, t in TOOLS.items()}


def _public(spec):
    return {**{k: v for k, v in spec.items() if k != "fn"}, "module_sha256": MODULE_SHA256, "envelope_schema": ENVELOPE_SCHEMA}


def list_tools():
    return [_public(TOOLS[i]) for i in sorted(TOOLS)]


def tool_metadata(tool_id):
    tid = _ALIASES.get(tool_id, tool_id)
    if tid not in TOOLS:
        raise KeyError(tool_id)
    return _public(TOOLS[tid])


def _envelope(tid, spec, status, result, refusal, input_info, raw):
    body = result if status == "ok" else refusal
    env = {"schema": ENVELOPE_SCHEMA, "status": status, "tool_id": tid, "result": result, "refusal": refusal,
           "manifest": {"operator": spec and spec["operator"], "capability": spec and spec["capability"],
                        "capability_name": spec and spec["capability_name"], "tool_version": spec and spec["tool_version"],
                        "fingerprint": {"module_sha256": MODULE_SHA256, "spec_sha256": spec and spec["spec_sha256"],
                                        "python": f"{sys.version_info[0]}.{sys.version_info[1]}"},
                        "input": {**input_info, "raw": raw}, "result_sha256": _sha(body), "limits": spec and spec["limits"]}}
    return json.loads(_canon(env))


def run_operator(tool_id, input_mapping):
    """Run one registered operator. Always returns a JSON-safe envelope; input problems become refusals."""
    tid = _ALIASES.get(tool_id, tool_id) if isinstance(tool_id, str) else tool_id
    spec, raw, info = TOOLS.get(tid) if isinstance(tid, str) else None, [], {"canonical_sha256": None, "bytes": None}
    try:
        if spec is None:
            raise Refuse("unknown_tool", f"no registered operator {tool_id!r}")
        _walk(input_mapping)
        canon = _canon(input_mapping).encode("utf-8")
        info = {"canonical_sha256": _sha(canon), "bytes": len(canon)}
        if len(canon) > MAX_INPUT_BYTES:
            raise Refuse("input_too_large", f"canonical input exceeds {MAX_INPUT_BYTES} bytes")
        result = spec["fn"](input_mapping, raw)
        env = _envelope(tid, spec, "ok", result, None, info, raw)
        if len(_canon(env).encode("utf-8")) > MAX_OUTPUT_BYTES:
            raise Refuse("output_too_large", f"result exceeds {MAX_OUTPUT_BYTES} bytes")
        return env
    except Refuse as r:
        return _envelope(tid if isinstance(tid, str) else str(tid), spec, "refused", None, {"code": r.code, "message": r.message}, info, raw)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv == ["--list"]:
        sys.stdout.write(_canon(list_tools()) + "\n")
        return 0
    if len(argv) not in (2, 3):
        sys.stderr.write("usage: python -m hive.pantheon_operators <tool_id> <input.json|-> [output.json] | --list\n")
        return 2
    tool_id, in_path = argv[0], argv[1]
    try:
        if in_path == "-":  # stdin, for executors that pipe the request
            data = sys.stdin.buffer.read(MAX_INPUT_BYTES * 2 + 1)
        else:
            with open(in_path, "rb") as f:
                data = f.read(MAX_INPUT_BYTES * 2 + 1)
    except OSError as e:
        sys.stderr.write(f"cannot read input: {e}\n")
        return 2
    mapping = None
    try:
        if len(data) > MAX_INPUT_BYTES * 2:
            raise Refuse("input_too_large", "input file is too large")
        try:
            mapping = json.loads(data.decode("utf-8-sig"), object_pairs_hook=_pairs,
                                 parse_constant=lambda c: (_ for _ in ()).throw(Refuse("invalid_input", f"non-finite constant {c} is not accepted")),
                                 parse_float=lambda s: (_ for _ in ()).throw(Refuse("invalid_input", "floats are not accepted; send decimals as strings")))
        except (ValueError, RecursionError):
            raise Refuse("invalid_input", "input file is not a valid JSON document") from None
        except _Dup:
            raise Refuse("invalid_input", "input JSON has a duplicate object key") from None
        env = run_operator(tool_id, mapping)
    except Refuse as r:
        spec = TOOLS.get(_ALIASES.get(tool_id, tool_id))
        env = _envelope(_ALIASES.get(tool_id, tool_id), spec, "refused", None, {"code": r.code, "message": r.message},
                        {"canonical_sha256": None, "bytes": None}, [{"name": "input_file", "sha256": _sha(data), "bytes": len(data)}])
    out = (_canon(env) + "\n").encode("utf-8")
    if len(argv) == 3:
        try:
            with open(argv[2], "wb") as f:
                f.write(out)
        except OSError as e:
            sys.stderr.write(f"cannot write output: {e}\n")
            return 2
    else:
        sys.stdout.buffer.write(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
