"""Bounded, local-only site audit and public-file preview tools.

The audit covers index.html references and, for the ``styles`` action, one
level of CSS ``url()`` references. It does not follow CSS imports, srcset,
generated URLs, or other HTML pages. Preview packages only the documented
public web extensions and excludes hidden paths.
"""

from __future__ import annotations

import html.parser
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import stat
import urllib.parse
import zipfile


CAPABILITIES = {
    "site.audit": {"file": "audit.md", "expect": "Audit index.html local references and verify the report against the public directory.", "actions": {"page": None, "styles": None}},
    "site.preview": {"file": "preview.zip", "expect": "Package exactly the supported public web files and verify every path and byte.", "actions": {"package": None}},
}

MAX_FILES = 4096
MAX_BYTES = 128 * 1024 * 1024
PUBLIC_EXTENSIONS = frozenset(
    ".html .css .js .mjs .json .xml .svg .png .webp .jpg .jpeg .gif .ico .woff .woff2 .ttf "
    ".mp4 .webm .mp3 .wav .ogg .wasm .map .txt".split()
)
_URL_ATTRS = frozenset({"href", "src", "poster", "data"})
_CSS_URL = re.compile(r"url\(\s*(?:['\"](.*?)['\"]|([^)]*?))\s*\)", re.I | re.S)


class SiteToolError(ValueError):
    """Input or artifact violated the local site-tool contract."""


class _HTMLRefs(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.urls: list[tuple[str, str]] = []
        self.inline_css: list[str] = []
        self._in_style = False

    def handle_starttag(self, tag, attrs):
        for name, value in attrs:
            if value is None:
                continue
            key = name.lower()
            if key in _URL_ATTRS:
                self.urls.append((value, "html"))
                if len(self.urls) > MAX_FILES:
                    raise SiteToolError("HTML reference count exceeds limit")
            elif key == "style":
                self.inline_css.append(value)
                if len(self.inline_css) + len(self.urls) > MAX_FILES:
                    raise SiteToolError("HTML reference count exceeds limit")
        if tag.lower() == "style":
            self._in_style = True

    def handle_endtag(self, tag):
        if tag.lower() == "style":
            self._in_style = False

    def handle_data(self, data):
        if self._in_style:
            self.inline_css.append(data)


def _resolved(path: Path) -> Path:
    try:
        return path.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise SiteToolError(f"cannot safely resolve path: {path}") from exc


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _is_link_or_junction(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        attributes = getattr(path.lstat(), "st_file_attributes", 0)
        return bool(attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise SiteToolError(f"cannot inspect path safely: {path}") from exc


def _input_root(packet: dict) -> Path:
    raw = packet.get("input")
    if not isinstance(raw, str) or not Path(raw).is_absolute():
        raise SiteToolError("input must be an absolute directory")
    if _is_link_or_junction(Path(raw)):
        raise SiteToolError("input root cannot be a symlink or junction")
    root = _resolved(Path(raw))
    if not root.is_dir():
        raise SiteToolError("input directory is unavailable")
    return root


def _artifact(packet: dict, name: str, root: Path) -> Path:
    raw = packet.get("artifact")
    if not isinstance(raw, str) or not Path(raw).is_absolute():
        raise SiteToolError("artifact must be an absolute path")
    artifact = Path(os.path.abspath(raw))
    for ancestor in (artifact, *artifact.parents):
        if _is_link_or_junction(ancestor):
            raise SiteToolError("artifact has a linked ancestor")
    if packet.get("store_output_root"):
        boundary = Path(packet["store_output_root"]).resolve(strict=True)
        if not artifact.resolve().is_relative_to(boundary):
            raise SiteToolError("artifact escapes Store output boundary")
    outdir = _resolved(artifact.parent)
    if _inside(outdir, root) or _inside(root, outdir):
        raise SiteToolError("artifact output directory must not overlap input")
    if artifact.is_symlink() or _resolved(artifact).parent != outdir:
        raise SiteToolError("artifact must be a regular file in its private output directory")
    if artifact.name != name:
        raise SiteToolError(f"artifact must be named {name}")
    return artifact


def _checked_file(path: Path, root: Path) -> Path:
    lexical = path.absolute()
    try:
        relative = lexical.relative_to(root)
    except ValueError as exc:
        raise SiteToolError(f"reference escapes input: {path}") from exc
    current = root
    for part in relative.parts:
        current = current / part
        if _is_link_or_junction(current):
            raise SiteToolError(f"symlink or junction is not allowed: {current}")
    resolved = _resolved(path)
    if not _inside(resolved, root):
        raise SiteToolError(f"reference escapes input: {path}")
    if resolved.exists() and not (resolved.is_file() or resolved.is_dir()):
        raise SiteToolError(f"reference is not a file: {path}")
    return resolved


def _decode_ref(raw: str, base: Path, root: Path) -> tuple[str, Path | None]:
    value = raw.strip()
    parts = urllib.parse.urlsplit(value)
    if parts.scheme or parts.netloc:
        return "external", None
    if value.startswith("//"):
        return "external", None
    if not parts.path:
        return "ignored", None
    decoded = urllib.parse.unquote(parts.path, errors="strict")
    if "\x00" in decoded or "\\" in decoded:
        raise SiteToolError(f"unsafe local reference: {raw}")
    # URL paths use slash separators on every host. Leading slash is rooted at
    # the supplied public directory; relative paths use the referring file.
    joined = decoded.lstrip("/") if decoded.startswith("/") else posixpath.join(
        base.relative_to(root).as_posix(), decoded
    )
    normalized = posixpath.normpath(joined)
    if normalized == ".." or normalized.startswith("../"):
        return "escaping", None
    if any(part.startswith(".") for part in PurePosixPath(normalized).parts):
        return "hidden", None
    candidate = root.joinpath(*PurePosixPath(normalized).parts)
    target = _checked_file(candidate, root)
    if target.is_dir():
        target = _checked_file(target / "index.html", root)
    return "local", target


def _read_bounded(path: Path, max_bytes: int = MAX_BYTES) -> bytes:
    try:
        size = path.stat().st_size
        if size > max_bytes:
            raise SiteToolError(f"file exceeds byte limit: {path.name}")
        with path.open("rb") as stream:
            data = stream.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise SiteToolError(f"file exceeds byte limit: {path.name}")
        return data
    except OSError as exc:
        raise SiteToolError(f"cannot read {path.name}") from exc


def _css_urls(css: str):
    for match in _CSS_URL.finditer(css):
        yield (match.group(1) or match.group(2)).strip()


def _audit_facts(root: Path, action: str) -> dict:
    index = _checked_file(root / "index.html", root)
    if not index.is_file():
        raise SiteToolError("index.html is required")
    data = _read_bounded(index)
    try:
        parser = _HTMLRefs()
        parser.feed(data.decode("utf-8-sig"))
        parser.close()
    except UnicodeError as exc:
        raise SiteToolError("index.html must be readable UTF-8 HTML") from exc

    references: dict[tuple[str, str], dict] = {}
    external: set[str] = set()
    css_files: set[Path] = set()
    bytes_read = len(data)
    reference_count = 0

    def record(raw: str, source: str, base_file: Path, *, css_ref: bool = False):
        nonlocal reference_count
        reference_count += 1
        if reference_count > MAX_FILES:
            raise SiteToolError("reference count exceeds limit")
        kind, target = _decode_ref(raw, base_file.parent, root)
        if kind == "external":
            external.add(raw.strip())
            return
        if kind == "ignored":
            return
        if kind == "hidden":
            references[(raw.strip(), source)] = {"reference": raw.strip(), "source": source,
                                                  "path": "hidden", "status": "excluded"}
            return
        if kind == "escaping":
            references[(raw.strip(), source)] = {"reference": raw.strip(), "source": source,
                                                  "path": "out-of-scope", "status": "escaping"}
            return
        key = (raw.strip(), source)
        exists = bool(target and target.is_file())
        references[key] = {"reference": raw.strip(), "source": source,
                           "path": target.relative_to(root).as_posix(), "status": "present" if exists else "missing"}
        if len(references) > MAX_FILES:
            raise SiteToolError("reference count exceeds limit")
        if source == "html" and target and target.suffix.lower() == ".css" and exists:
            css_files.add(target)

    for raw, source in parser.urls:
        record(raw, source, index)
    if action == "styles":
        for css_text in parser.inline_css:
            for raw in _css_urls(css_text):
                record(raw, "inline-css", index)
        for css_path in sorted(css_files):
            remaining = MAX_BYTES - bytes_read
            if remaining <= 0:
                raise SiteToolError("combined audit reads exceed byte limit")
            css_bytes = _read_bounded(css_path, remaining)
            bytes_read += len(css_bytes)
            try:
                css_text = css_bytes.decode("utf-8-sig")
            except UnicodeError as exc:
                raise SiteToolError(f"CSS file must be UTF-8: {css_path.name}") from exc
            for raw in _css_urls(css_text):
                record(raw, f"css:{css_path.relative_to(root).as_posix()}", css_path)

    rows = sorted(references.values(), key=lambda item: (item["source"], item["path"], item["reference"]))
    return {
        "schema": 1,
        "action": action,
        "scope": "index.html local href/src/poster/data; styles adds inline and linked CSS url() one level; no srcset, imports, generated URLs, or nested page traversal",
        "index_sha256": __import__("hashlib").sha256(data).hexdigest(),
        "references": rows,
        "external": sorted(external),
        "coverage": {"css_url_level": action == "styles", "css_files_examined": sorted(p.relative_to(root).as_posix() for p in css_files) if action == "styles" else []},
    }


def _render_audit(facts: dict) -> str:
    lines = ["# Site audit", "", f"Action: `{facts['action']}`", "", f"Scope: {facts['scope']}", "",
             "| Source | Reference | Resolved path | Status |", "|---|---|---|---|"]
    for row in facts["references"]:
        ref = row["reference"].replace("|", "\\|")
        lines.append(f"| {row['source']} | `{ref}` | `{row['path']}` | {row['status']} |")
    lines.extend(["", "## External references", ""])
    lines.extend(f"- `{url.replace('`', '')}`" for url in facts["external"])
    if not facts["external"]:
        lines.append("- None")
    lines.extend(["", "## Coverage", "", f"CSS `url()` level examined: {'yes' if facts['coverage']['css_url_level'] else 'no'}"])
    if facts["coverage"]["css_files_examined"]:
        lines.append("CSS files: " + ", ".join(f"`{p}`" for p in facts["coverage"]["css_files_examined"]))
    return "\n".join(lines) + "\n"


def _public_files(root: Path) -> list[tuple[str, Path, int]]:
    paths: list[tuple[str, Path, int]] = []
    seen_real: set[Path] = set()
    total = 0
    for current, dirs, files in os.walk(root, topdown=True, followlinks=True):
        current_path = Path(current)
        # Hidden components never enter enumeration. Escaping junctions/symlinks
        # are rejected even when they appear as directory entries.
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for d in list(dirs):
            child = current_path / d
            if _is_link_or_junction(child):
                raise SiteToolError(f"directory symlink or junction is not allowed: {child}")
            resolved = _resolved(child)
            if not _inside(resolved, root):
                raise SiteToolError(f"directory link escapes input: {child}")
            if any(part.startswith(".") for part in resolved.relative_to(root).parts):
                dirs.remove(d)
                continue
            if resolved in seen_real:
                dirs.remove(d)
            else:
                seen_real.add(resolved)
        for name in files:
            if name.startswith(".") or Path(name).suffix.lower() not in PUBLIC_EXTENSIONS:
                continue
            candidate = current_path / name
            if _is_link_or_junction(candidate):
                raise SiteToolError(f"file symlink or junction is not allowed: {candidate}")
            resolved = _checked_file(candidate, root)
            if not resolved.is_file():
                continue
            if any(part.startswith(".") for part in resolved.relative_to(root).parts):
                continue
            rel = candidate.relative_to(root).as_posix()
            size = resolved.stat().st_size
            paths.append((rel, resolved, size))
            if len(paths) > MAX_FILES:
                raise SiteToolError("public file count exceeds limit")
            total += size
            if total > MAX_BYTES:
                raise SiteToolError("public files exceed byte limit")
    paths.sort(key=lambda item: item[0])
    if "index.html" not in {rel for rel, _, _ in paths}:
        raise SiteToolError("index.html is required")
    return paths


def _read_public_files(files: list[tuple[str, Path, int]]) -> dict[str, bytes]:
    contents: dict[str, bytes] = {}
    total = 0
    for rel, path, _ in files:
        remaining = MAX_BYTES - total
        if remaining <= 0:
            raise SiteToolError("combined public file reads exceed byte limit")
        data = _read_bounded(path, remaining)
        total += len(data)
        contents[rel] = data
    return contents


def _write_audit(artifact: Path, facts: dict):
    artifact.parent.mkdir(parents=True, exist_ok=True)
    sidecar = artifact.with_name("audit.json")
    artifact.write_text(_render_audit(facts), encoding="utf-8", newline="\n")
    sidecar.write_text(json.dumps(facts, sort_keys=True, indent=2) + "\n", encoding="utf-8", newline="\n")


def execute(capability, packet) -> dict | None:
    """Create the requested local artifact; invalid input returns ``None``."""
    try:
        if capability not in CAPABILITIES or not isinstance(packet, dict):
            return None
        action = packet.get("action")
        if action not in CAPABILITIES[capability]["actions"]:
            return None
        root = _input_root(packet)
        artifact = _artifact(packet, CAPABILITIES[capability]["file"], root)
        if capability == "site.audit":
            facts = _audit_facts(root, action)
            _write_audit(artifact, facts)
            return {"artifact": str(artifact), "files": [str(artifact), str(artifact.with_name("audit.json"))]}
        files = _public_files(root)
        contents = _read_public_files(files)
        artifact.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(artifact, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for rel in sorted(contents):
                archive.writestr(rel, contents[rel])
        return {"artifact": str(artifact), "files": [str(artifact)], "public_file_count": len(files)}
    except (OSError, SiteToolError, ValueError, zipfile.BadZipFile):
        return None


def _observe_audit(packet: dict, root: Path, action: str, artifact: Path) -> dict:
    try:
        expected = _audit_facts(root, action)
        report = artifact.read_text(encoding="utf-8")
        sidecar = json.loads(artifact.with_name("audit.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError, SiteToolError) as exc:
        return {"ok": False, "discrepancy": f"audit evidence unavailable or invalid: {exc}", "facts": {}}
    has_css = any(row["source"] == "html" and row["path"].lower().endswith(".css")
                  for row in expected["references"])
    if action == "page" and has_css:
        # A page-only report can be accurate for page references but does not
        # satisfy the broader site audit expectation used by this capability.
        return {"ok": False, "discrepancy": "CSS url() coverage is missing; rerun with action=styles", "facts": expected}
    if sidecar != expected:
        return {"ok": False, "discrepancy": "audit sidecar differs from independently recomputed references", "facts": expected}
    if report != _render_audit(expected):
        return {"ok": False, "discrepancy": "human audit report was changed or does not match its sidecar", "facts": expected}
    return {"ok": True, "discrepancy": "", "facts": expected}


def _observe_zip(root: Path, artifact: Path) -> dict:
    try:
        expected_files = _public_files(root)
        expected = _read_public_files(expected_files)
        with zipfile.ZipFile(artifact, "r") as archive:
            infos = archive.infolist()
            if len(infos) > MAX_FILES:
                raise SiteToolError("archive file count exceeds limit")
            actual_names = []
            actual = {}
            total = 0
            for info in infos:
                name = info.filename
                pure = PurePosixPath(name)
                if pure.is_absolute() or ".." in pure.parts or "\\" in name or any(p.startswith(".") for p in pure.parts):
                    raise SiteToolError(f"unsafe archive path: {name}")
                if info.is_dir():
                    continue
                if name in actual:
                    raise SiteToolError(f"duplicate archive path: {name}")
                mode = info.external_attr >> 16
                if stat.S_ISLNK(mode):
                    raise SiteToolError(f"archive contains symlink: {name}")
                total += info.file_size
                if total > MAX_BYTES:
                    raise SiteToolError("archive exceeds byte limit")
                with archive.open(info, "r") as stream:
                    data = stream.read(min(MAX_BYTES, info.file_size) + 1)
                if len(data) > min(MAX_BYTES, info.file_size) or len(data) != info.file_size:
                    raise SiteToolError("archive entry size differs from its directory")
                actual[name] = data
                actual_names.append(name)
        if set(actual) != set(expected):
            return {"ok": False, "discrepancy": "archive path set differs from public input files", "facts": {"expected_paths": sorted(expected), "actual_paths": sorted(actual)}}
        changed = sorted(name for name in expected if actual[name] != expected[name])
        if changed:
            return {"ok": False, "discrepancy": "archive bytes differ from public input files", "facts": {"changed_paths": changed}}
        return {"ok": True, "discrepancy": "", "facts": {"paths": sorted(expected), "file_count": len(expected), "total_bytes": sum(map(len, expected.values()))}}
    except (OSError, zipfile.BadZipFile, RuntimeError, SiteToolError) as exc:
        return {"ok": False, "discrepancy": f"preview archive invalid: {exc}", "facts": {}}


def observe(capability, packet) -> dict:
    """Independently verify a generated report or ZIP against current input."""
    if capability not in CAPABILITIES or not isinstance(packet, dict):
        return {"ok": False, "discrepancy": "unknown capability or invalid packet", "facts": {}}
    action = packet.get("action")
    if action not in CAPABILITIES[capability]["actions"]:
        return {"ok": False, "discrepancy": "unsupported action", "facts": {}}
    try:
        root = _input_root(packet)
        artifact = _artifact(packet, CAPABILITIES[capability]["file"], root)
        if capability == "site.audit":
            return _observe_audit(packet, root, action, artifact)
        return _observe_zip(root, artifact)
    except (OSError, SiteToolError, ValueError) as exc:
        return {"ok": False, "discrepancy": f"invalid site input: {exc}", "facts": {}}
