"""Read a work order's explicitly authorized documentation source.

No paid discovery service, browser session, credentials, or new scheduler.
Search is deliberately reported unavailable; direct retrieval is functional.
"""
from __future__ import annotations

from collections.abc import Mapping
import copy
from datetime import datetime, timezone
import hashlib
from html.parser import HTMLParser
import ipaddress
import os
from pathlib import Path
import re
import socket
import urllib.parse
import urllib.request

MAX_SOURCE_BYTES = 256 * 1024


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.title, self.skip, self.in_title = [], [], 0, False

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.skip += 1
        if tag == "title":
            self.in_title = True

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.skip = max(0, self.skip - 1)
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title.append(data)
        if not self.skip and data.strip():
            self.parts.append(data.strip())


def _public_url(url):
    p = urllib.parse.urlsplit(url)
    if p.scheme != "https" or not p.hostname or p.username or p.password or p.port not in (None, 443):
        raise ValueError("research URL must be credential-free HTTPS on port 443")
    for answer in socket.getaddrinfo(p.hostname, 443, type=socket.SOCK_STREAM):
        if not ipaddress.ip_address(answer[4][0]).is_global:
            raise ValueError("research network sources must resolve to public addresses")
    return p.hostname


class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if _public_url(newurl) != urllib.parse.urlsplit(req.full_url).hostname:
            raise ValueError("research redirect changed the authorized source host")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def read_source(source, input_root, question, timeout=15):
    if not isinstance(question, str) or not 1 <= len(question) <= 600 or not 0 < timeout <= 15:
        raise ValueError("research needs a bounded question and positive read deadline")
    retrieved = datetime.now(timezone.utc).isoformat(timespec="seconds")
    source_date, title, final_url = None, source, None
    if source.startswith("https://"):
        _public_url(source)
        request = urllib.request.Request(source, headers={"User-Agent": "HIVE-source-reader/1", "Accept": "text/html,text/plain,application/json"})
        with urllib.request.build_opener(_Redirect()).open(request, timeout=timeout) as response:
            mime = response.headers.get_content_type()
            if not (mime.startswith("text/") or mime in {"application/json", "application/xml"}):
                raise ValueError("research source did not return a text document")
            data = response.read(MAX_SOURCE_BYTES + 1)
            source_date = response.headers.get("Last-Modified")
            final_url = response.geturl()
            encoding = response.headers.get_content_charset() or "utf-8"
    else:
        root = Path(input_root).resolve(strict=True)
        if root.is_file():
            root = root.parent
        path = (root / source).resolve(strict=True)
        if Path(source).is_absolute() or not path.is_relative_to(root):
            raise ValueError("local research paths must remain under the authorized input directory")
        from .work_orders import _linked
        candidate = root
        for part in Path(source).parts:
            candidate = candidate / part
            if _linked(candidate):
                raise ValueError("linked research sources are not supported")
        if not path.is_file():
            raise ValueError("research source must be a file")
        with path.open("rb") as stream:
            data = stream.read(MAX_SOURCE_BYTES + 1)
        encoding, mime = "utf-8-sig", "text/html" if path.suffix.lower() in {".html", ".htm"} else "text/plain"
        source_date = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
    if len(data) > MAX_SOURCE_BYTES:
        raise ValueError("research source exceeds 256 KiB; request a smaller official document")
    text = data.decode(encoding, errors="strict")
    if "\0" in text:
        raise ValueError("research source contains binary content")
    if mime == "text/html":
        parser = _Text()
        parser.feed(text)
        title = " ".join(parser.title)[:240] or source
        text = "\n".join(parser.parts)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    rendered = "\n".join(lines)
    rendered_sha = hashlib.sha256(rendered.encode("utf-8")).hexdigest()
    raw_sha = hashlib.sha256(data).hexdigest()
    words = set(re.findall(r"[a-zA-Z]{4,}", question.lower()))
    ranked = sorted(range(len(lines)), key=lambda i: (-sum(word in lines[i].lower() for word in words), i))
    excerpts = []
    remaining = 2400
    for i in sorted(ranked[:3]):
        start = max(0, i - 1)
        full = "\n".join(lines[start:i + 2])
        passage = full[:min(1000, remaining)]
        if passage and (start, min(len(lines), i + 2)) not in {(item["locator"]["line_start"] - 1, item["locator"]["line_end"]) for item in excerpts}:
            offset = sum(len(line) + 1 for line in lines[:start])
            excerpts.append(_passage(i + 1, passage, rendered_sha, start + 1, min(len(lines), i + 2),
                                     offset, offset + len(passage), len(full) > len(passage)))
            remaining -= len(passage)
    if not excerpts:
        raise ValueError("research source has no readable evidence")
    resolved = final_url or str(path)
    return {"schema": 1, "question": question, "source": source, "resolved_url": final_url,
            "title": title, "sha256": raw_sha, "bytes": len(data),
            "retrieved_at": retrieved, "source_date": source_date, "supporting_passages": excerpts,
            "provenance": "retrieved_source", "status": "source_supported",
            "operationally_demonstrated": False, "applicability": {"input_root": str(input_root)},
            "recheck": "source hash, dependency revision, contrary observation or changed applicability",
            "discovery": "unavailable; direct authorized source retrieval",
            # fetched-evidence envelope (evidence_schema 2); additive to the fields above
            "evidence_schema": EVIDENCE_SCHEMA, "transport": "https" if final_url else "local_file",
            "resolved_source": resolved, "canonical_origin": _origin(resolved),
            "raw_sha256": raw_sha, "raw_bytes": len(data),
            "rendered_sha256": rendered_sha, "rendered_chars": len(rendered),
            "rendered_locator": RENDERED_LOCATOR, "limitations": [] if source_date else ["source_date_unavailable"]}


# ---- fetched-evidence envelope, normalization and support helpers (pure; no Store, no I/O) ----
EVIDENCE_SCHEMA = 2
RENDERED_LOCATOR = {
    "kind": "rendered_lines_v1", "line_base": 1, "char_base": 0, "char_unit": "unicode_code_point",
    "basis": "rendered text = non-empty stripped lines (HTML: script/style removed, text nodes) joined by \\n; "
             "line_start/line_end index those lines; char_start/char_end index that string; "
             "passage = lines line_start..line_end joined by \\n, cut at char_end-char_start chars when truncated"}
_SHA = re.compile(r"[0-9a-f]{64}")


def _origin(resolved):
    """Canonical origin: normalized https URL (no fragment/default port, lowercase host) or file:/// path."""
    if resolved.startswith("https://"):
        p = urllib.parse.urlsplit(resolved)
        host = (p.hostname or "").lower()
        netloc = host if p.port in (None, 443) else f"{host}:{p.port}"
        return urllib.parse.urlunsplit(("https", netloc, p.path or "/", p.query, ""))
    return "file:///" + os.path.normcase(os.path.normpath(resolved)).replace("\\", "/").lstrip("/")


def _digest(*parts):
    return hashlib.sha256("\n".join(str(p) for p in parts).encode("utf-8")).hexdigest()


def _passage(text_line, passage, rendered_sha, line_start, line_end, char_start, char_end, truncated):
    sha = hashlib.sha256(passage.encode("utf-8")).hexdigest()
    return {"text_line": text_line, "passage": passage, "passage_sha256": sha,
            "passage_id": "ps-" + _digest(rendered_sha, line_start, line_end, sha)[:16],
            "locator": {"kind": RENDERED_LOCATOR["kind"], "line_start": line_start, "line_end": line_end,
                        "char_start": char_start, "char_end": char_end, "truncated": truncated}}


def _refuse(why):
    raise ValueError("evidence refused: " + why)


def normalize_evidence(record):
    """Return a normalized copy of a genuine fetched read_source record, or raise ValueError.

    Schema-2 records are verified (ids, digests, origin recomputed). Legacy schema-1 records from
    read_source are accepted with explicit limitations. Original fields are preserved. The check is
    structural: a hand-built record with consistent hashes cannot be told from a real fetch here.
    """
    if not isinstance(record, dict):
        _refuse("record is not a mapping")
    if record.get("provenance") != "retrieved_source" or record.get("status") != "source_supported":
        _refuse("record is not fetched source evidence (snippets/recollection are not fetched support)")
    for key in ("source", "question"):
        if not isinstance(record.get(key), str) or not record[key]:
            _refuse(f"missing {key}")
    raw_sha = record.get("raw_sha256", record.get("sha256"))
    if not isinstance(raw_sha, str) or not _SHA.fullmatch(raw_sha) or raw_sha != record.get("sha256"):
        _refuse("missing or malformed source hash")
    raw_bytes = record.get("bytes")
    if not isinstance(raw_bytes, int) or isinstance(raw_bytes, bool) or raw_bytes <= 0:
        _refuse("missing source byte count")
    try:
        datetime.fromisoformat(record.get("retrieved_at"))
    except (TypeError, ValueError):
        _refuse("missing or malformed retrieval time")
    source_date = record.get("source_date")
    if source_date is not None and not isinstance(source_date, str):
        _refuse("malformed source date")
    passages = record.get("supporting_passages")
    if not isinstance(passages, list) or not passages:
        _refuse("no supporting passages")
    out = copy.deepcopy(record)
    limits = [x for x in record.get("limitations", []) if isinstance(x, str)]
    if not source_date and "source_date_unavailable" not in limits:
        limits.append("source_date_unavailable")
    strict = record.get("evidence_schema") == EVIDENCE_SCHEMA and "normalized_from" not in record
    if record.get("evidence_schema") not in (None, EVIDENCE_SCHEMA):
        _refuse("unknown evidence_schema")
    resolved = record.get("resolved_source") if strict else (record.get("resolved_url") or (
        record["source"] if record["source"].startswith("https://") else
        os.path.join(str((record.get("applicability") or {}).get("input_root", "")), record["source"])))
    if not isinstance(resolved, str) or not resolved:
        _refuse("missing resolved source")
    origin = _origin(resolved)
    rendered_sha = record.get("rendered_sha256") if strict else None
    if strict:
        if record.get("canonical_origin") != origin or record.get("raw_bytes") != raw_bytes:
            _refuse("origin or byte count does not match the resolved source")
        if not isinstance(rendered_sha, str) or not _SHA.fullmatch(rendered_sha):
            _refuse("missing or malformed rendered-text hash")
        rendered_chars = record.get("rendered_chars")
        if type(rendered_chars) is not int or rendered_chars < 1:
            _refuse("missing or malformed rendered-text length")
    else:
        limits += [x for x in ("legacy_no_rendered_hash", "legacy_locator_unverified") if x not in limits]
        if not record.get("resolved_url") and not record["source"].startswith("https://") and "legacy_local_path_not_resolved" not in limits:
            limits.append("legacy_local_path_not_resolved")
    seen = set()
    for item in out["supporting_passages"]:
        text = item.get("passage") if isinstance(item, dict) else None
        if not isinstance(text, str) or not text or not isinstance(item.get("text_line"), int) or item["text_line"] < 1:
            _refuse("malformed passage")
        sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if strict:
            loc = item.get("locator") or {}
            nums = [loc.get(k) for k in ("line_start", "line_end", "char_start", "char_end")]
            if (any(not isinstance(n, int) or isinstance(n, bool) or n < 0 for n in nums) or not 1 <= nums[0] <= item["text_line"] <= nums[1]
                    or nums[3] - nums[2] != len(text) or not 0 <= nums[2] < nums[3] <= rendered_chars):
                _refuse("passage locator does not match its text")
            want = _passage(item["text_line"], text, rendered_sha, loc.get("line_start"), loc.get("line_end"),
                            loc.get("char_start"), loc.get("char_end"), loc.get("truncated"))
            if item.get("passage_sha256") != sha or item.get("passage_id") != want["passage_id"] or loc != want["locator"]:
                _refuse("passage id, digest or locator does not match its text")
        else:
            item["passage_sha256"] = sha
            item["passage_id"] = "pl-" + _digest("legacy", raw_sha, item["text_line"], sha)[:16]
            item["locator"] = {"kind": "legacy_text_line", "text_line": item["text_line"],
                               "limitation": "line number only; rendered-text hash/char range not recorded"}
        if item["passage_id"] in seen:
            _refuse("duplicate passage id")
        seen.add(item["passage_id"])
    out.update(evidence_schema=EVIDENCE_SCHEMA, resolved_source=resolved, canonical_origin=origin,
               raw_sha256=raw_sha, raw_bytes=raw_bytes, rendered_sha256=rendered_sha, limitations=limits)
    if not strict:
        out.update(normalized_from="legacy_schema_1", rendered_locator=None, transport=None)
    return out


def validate_support(evidence_by_ref, supports):
    """Resolve [{evidence_ref, passage_id}] to canonical support mappings; refuse anything not exact.

    Proves the passage belongs to that fetched record only; it does not judge whether the passage
    semantically supports any claim. Empty supports -> []. Duplicate requests collapse to one.
    """
    if not isinstance(evidence_by_ref, Mapping) or not isinstance(supports, (list, tuple)):
        raise ValueError("support validation needs a ref->record mapping and a list of supports")
    result, done, cache = [], set(), {}
    for request in supports:
        if not isinstance(request, Mapping) or set(request) != {"evidence_ref", "passage_id"}:
            raise ValueError("support must be exactly {evidence_ref, passage_id}")
        ref, pid = request["evidence_ref"], request["passage_id"]
        if not isinstance(ref, str) or not isinstance(pid, str) or ref not in evidence_by_ref:
            raise ValueError(f"support refers to unknown evidence ref or malformed id: {ref!r}")
        if ref not in cache:
            cache[ref] = normalize_evidence(evidence_by_ref[ref])
        record = cache[ref]
        item = next((p for p in record["supporting_passages"] if p["passage_id"] == pid), None)
        if item is None:
            raise ValueError(f"passage {pid!r} is not in evidence {ref!r}")
        if (ref, pid) in done:
            continue
        done.add((ref, pid))
        result.append({"evidence_ref": ref, "passage_id": pid, "passage_sha256": item["passage_sha256"],
                       "canonical_origin": record["canonical_origin"], "resolved_source": record["resolved_source"],
                       "source_sha256": record["raw_sha256"], "rendered_sha256": record["rendered_sha256"],
                       "locator": copy.deepcopy(item["locator"]), "retrieved_at": record["retrieved_at"],
                       "limitations": list(record["limitations"]), "check": "passage_membership_only"})
    return result


def support_groups(evidence_by_ref):
    """Group evidence refs that share a canonical origin OR identical raw/rendered content.

    Aliases and mirrors land in one group. Several groups are NOT thereby proven independent.
    Deterministic; refuses (ValueError) on any record that does not normalize.
    """
    if not isinstance(evidence_by_ref, Mapping):
        raise ValueError("support grouping needs a ref->record mapping")
    records = {ref: normalize_evidence(rec) for ref, rec in evidence_by_ref.items()}
    parent = {ref: ref for ref in records}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    seen = {}
    for ref in sorted(records):
        rec = records[ref]
        for key in (("origin", rec["canonical_origin"]), ("raw", rec["raw_sha256"]), ("rendered", rec["rendered_sha256"])):
            if key[1] is None:
                continue
            if key in seen:
                parent[find(ref)] = find(seen[key])
            else:
                seen[key] = ref
    members = {}
    for ref in sorted(records):
        members.setdefault(find(ref), []).append(ref)
    groups = []
    for refs in sorted(members.values()):
        raws = sorted({records[r]["raw_sha256"] for r in refs})
        rendered = sorted({records[r]["rendered_sha256"] for r in refs if records[r]["rendered_sha256"]})
        groups.append({"group_id": "sg-" + _digest(*refs)[:16], "evidence_refs": refs,
                       "origins": sorted({records[r]["canonical_origin"] for r in refs}),
                       "content_sha256": raws[0] if len(raws) == 1 else _digest(*raws),
                       "raw_sha256s": raws, "rendered_sha256s": rendered,
                       "independence": "not_established"})
    return groups
