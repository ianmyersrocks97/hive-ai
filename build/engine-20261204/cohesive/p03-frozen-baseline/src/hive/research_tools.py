"""Read a work order's explicitly authorized documentation source.

No paid discovery service, browser session, credentials, or new scheduler.
Search is deliberately reported unavailable; direct retrieval is functional.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from html.parser import HTMLParser
import ipaddress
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
    words = set(re.findall(r"[a-zA-Z]{4,}", question.lower()))
    ranked = sorted(range(len(lines)), key=lambda i: (-sum(word in lines[i].lower() for word in words), i))
    excerpts = []
    remaining = 2400
    for i in sorted(ranked[:3]):
        passage = "\n".join(lines[max(0, i - 1):i + 2])[:min(1000, remaining)]
        if passage:
            excerpts.append({"text_line": i + 1, "passage": passage})
            remaining -= len(passage)
    if not excerpts:
        raise ValueError("research source has no readable evidence")
    return {"schema": 1, "question": question, "source": source, "resolved_url": final_url,
            "title": title, "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
            "retrieved_at": retrieved, "source_date": source_date, "supporting_passages": excerpts,
            "provenance": "retrieved_source", "status": "source_supported",
            "operationally_demonstrated": False, "applicability": {"input_root": str(input_root)},
            "recheck": "source hash, dependency revision, contrary observation or changed applicability",
            "discovery": "unavailable; direct authorized source retrieval"}
