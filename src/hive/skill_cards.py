"""Skill cards (Build Path 6.5): one small markdown file per graduated skill family.

Format: `---` frontmatter of flat `key: value` lines, then a markdown body with four required
sections. `lint` returns a list of error strings (empty list = valid card).

Limits adapted from agentskills `skills-ref` validator.py (Apache-2.0,
github.com/agentskills/agentskills): name <= 64, description <= 1024, lowercase-hyphen name.
Link check adapted from D:/Tools/studio-brain/catalog.py `missing_links`.
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from urllib.parse import unquote

MAX_NAME_LENGTH = 64            # skills-ref MAX_SKILL_NAME_LENGTH
MAX_DESCRIPTION_LENGTH = 1024   # skills-ref MAX_DESCRIPTION_LENGTH
# The plan (P2-2) gives no number, only "three cards fit a small model's context". 6000 chars is
# ~1.5k tokens, so three cards plus the task fit an 8k-token window.
MAX_BODY_CHARS = 6000

TEXT_FIELDS = ("name", "description", "family", "version", "date", "model", "test_receipt", "ledger_row", "archive_path")
MEASURED_FIELDS = ("wall_clock_s", "interventions", "tokens", "paid_cost_usd", "peak_disk_mb", "peak_vram_mb")
SECTIONS = ("Commands", "Pinned versions", "Pitfalls", "Check first")
_PLACEHOLDER = {"", "#", "...", "todo", "tbd", "none"}


def parse(text: str) -> tuple[dict[str, str], str]:
    """Split a card into (frontmatter dict, body). Frontmatter is flat `key: value` lines."""
    text = text.lstrip("\ufeff").replace("\r\n", "\n")
    m = re.match(r"---[ \t]*\n(.*?)\n---[ \t]*(?:\n|$)", text, re.S)
    if not m:
        return {}, text
    meta = {}
    for line in m.group(1).splitlines():
        k = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
        if k:
            v = k.group(2).strip()
            if len(v) > 1 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            meta[k.group(1)] = v
    return meta, text[m.end():]


def _sections(body: str) -> dict[str, str]:
    parts = re.split(r"^##\s+(.+?)\s*$", body, flags=re.M)
    return {parts[i].strip().lower(): parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}


def missing_links(base: Path, text: str) -> list[str]:
    """Relative/absolute-path markdown links that do not exist (adapted from studio-brain catalog.missing_links)."""
    out = []
    for label, link in re.findall(r"(?<!!)\[([^\]]*)\]\(([^)]*)\)", text):
        link = link.strip().split(' "')[0].split("#")[0]
        if link.lower() in _PLACEHOLDER or " " in link or re.match(r"^[a-z][a-z0-9+.-]*://", link, re.I):
            continue
        if link.startswith(("mailto:", "<", "$", "{")):
            continue
        target = Path(unquote(link))
        if not (target.is_absolute() or re.match(r"^[A-Za-z]:[/\\]", link)):
            target = base / target
        if not target.exists():
            out.append(link)
    return sorted(set(out))


def lint(card: str | Path, *, base: Path | None = None, check_links: bool = False) -> list[str]:
    """Return a list of problems; [] means the card passes. `card` is card text or a Path to one.

    check_links=True also requires archive_path and every body link to exist (use after graduation).
    """
    if isinstance(card, Path):
        base = base or card.parent
        card = card.read_text("utf-8")
    meta, body = parse(card)
    if not meta:
        return ["missing frontmatter: card must start with a --- block of key: value lines"]
    errors = [f"missing required field: {f}" for f in TEXT_FIELDS if not meta.get(f, "").strip()]
    name = unicodedata.normalize("NFKC", meta.get("name", "").strip())
    if name:
        if len(name) > MAX_NAME_LENGTH:
            errors.append(f"name exceeds {MAX_NAME_LENGTH} characters ({len(name)})")
        if name != name.lower() or name.startswith("-") or name.endswith("-") or "--" in name \
                or not all(c.isalnum() or c == "-" for c in name):
            errors.append(f"name '{name}' must be lowercase letters, digits and single hyphens, not starting or ending with a hyphen")
    desc = meta.get("description", "")
    if len(desc) > MAX_DESCRIPTION_LENGTH:
        errors.append(f"description exceeds {MAX_DESCRIPTION_LENGTH} characters ({len(desc)})")
    if meta.get("date") and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", meta["date"]):
        errors.append(f"date must be YYYY-MM-DD, got '{meta['date']}'")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", meta.get("archive_sha256", "")):
        errors.append("archive_sha256 must be a 64-character hex SHA-256" if meta.get("archive_sha256")
                      else "missing required field: archive_sha256")
    for f in MEASURED_FIELDS:
        v = meta.get(f, "").strip()
        if not v:
            errors.append(f"missing required field: {f} (measured)")
            continue
        try:
            if float(v) < 0:
                raise ValueError
        except ValueError:
            errors.append(f"{f} must be a non-negative number, got '{v}'")
    secs = _sections(body)
    errors += [f"missing or empty section: ## {s}" for s in SECTIONS if not secs.get(s.lower())]
    if len(body) > MAX_BODY_CHARS:
        errors.append(f"body is {len(body)} characters, over the {MAX_BODY_CHARS} cap; distill it")
    if check_links:
        b = base or Path(".")
        ap = meta.get("archive_path")
        if ap and not (b / ap).exists():   # absolute ap: Path join keeps ap itself
            errors.append(f"archive_path not found: {ap}")
        errors += [f"broken link: {x}" for x in missing_links(b, body)]
    return errors


def lint_file(path: str | Path, *, check_links: bool = False) -> tuple[int, str]:
    """For `hive card lint PATH`: (exit code, message)."""
    errs = lint(Path(path), check_links=check_links)
    return (1, "\n".join(f"FAIL {path}: {e}" for e in errs)) if errs else (0, f"OK {path}")


# ---- retrieval glue (memory_store): index a linted card, search cards only ----

def index_card(ms, path: str | Path) -> str:
    """Lint then store the card as a verified memory entry tagged kind=card. Raises ValueError if lint fails."""
    path = Path(path)
    errs = lint(path)
    if errs:
        raise ValueError("card failed lint: " + "; ".join(errs))
    text = path.read_text("utf-8")
    meta, _ = parse(text)
    key = "card:" + meta["name"]
    ms.store_verified(key=key, value=text, source=str(path),
                      metadata={"kind": "card", "family": meta["family"], "model": meta["model"]})
    return key


def search_cards(ms, query: str, limit: int = 3) -> list[dict]:
    """For `hive card search QUERY`. Default limit 3: three cards fit a small model's context."""
    return ms.search(query, cards_only=True, limit=limit)
