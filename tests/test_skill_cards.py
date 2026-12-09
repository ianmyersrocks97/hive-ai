"""L8: skill card lint (P2-2) and de-index / card-only search (P2-5)."""
import pytest

from hive.memory_store import MemoryStore
from hive.skill_cards import MAX_BODY_CHARS, MAX_DESCRIPTION_LENGTH, MAX_NAME_LENGTH, index_card, lint, lint_file, search_cards
from hive.storage import Store

SHA = "a" * 64
FM = {
    "name": "static-site-build", "description": "Build and smoke-test a static site. Use for any single-page HTML project.",
    "family": "web-static", "version": "1", "date": "2026-12-08", "model": "gpt-oss-20b",
    "test_receipt": "rcpt-001", "ledger_row": "led-001", "archive_path": "COLD/static-site.pack", "archive_sha256": SHA,
    "wall_clock_s": "812", "interventions": "0", "tokens": "41200", "paid_cost_usd": "0", "peak_disk_mb": "310", "peak_vram_mb": "9800",
}
BODY = """## Commands
1. `npm ci`
2. `npm run build`

## Pinned versions
node 20.11.1

## Pitfalls
- Build fails on Windows long paths: use a short workspace root.

## Check first
Free disk space, then node version.
"""


def card(drop=(), body=BODY, **over):
    fm = {**FM, **over}
    lines = [f"{k}: {v}" for k, v in fm.items() if k not in drop]
    return "---\n" + "\n".join(lines) + "\n---\n" + body


def test_valid_card_passes():
    assert lint(card()) == []


@pytest.mark.parametrize("field", list(FM))
def test_each_missing_field_fails_with_its_name(field):
    errs = lint(card(drop=(field,)))
    assert any(field in e for e in errs), errs


@pytest.mark.parametrize("section", ["Commands", "Pinned versions", "Pitfalls", "Check first"])
def test_missing_section_fails(section):
    errs = lint(card(body=BODY.replace(f"## {section}", "## Other")))
    assert any(f"## {section}" in e for e in errs), errs


def test_oversize_body_fails():
    errs = lint(card(body=BODY + "x" * MAX_BODY_CHARS))
    assert any("over the" in e and "cap" in e for e in errs), errs


def test_name_description_limits_and_bad_values():
    assert any("name exceeds" in e for e in lint(card(name="a" * (MAX_NAME_LENGTH + 1))))
    assert any("description exceeds" in e for e in lint(card(description="d" * (MAX_DESCRIPTION_LENGTH + 1))))
    assert any("lowercase" in e for e in lint(card(name="Bad_Name")))
    assert any("archive_sha256" in e for e in lint(card(archive_sha256="xyz")))
    assert any("wall_clock_s" in e for e in lint(card(wall_clock_s="fast")))
    assert lint("no frontmatter here")


def test_link_check_and_lint_file(tmp_path):
    p = tmp_path / "c.md"
    p.write_text(card(body=BODY + "\nSee [log](missing/log.txt)\n"), "utf-8")
    assert lint(p) == []                       # links only checked on request
    errs = lint(p, check_links=True)
    assert any("archive_path not found" in e for e in errs) and any("missing/log.txt" in e for e in errs)
    assert lint_file(p)[0] == 0 and lint_file(p, check_links=True)[0] == 1


def test_deindex_and_card_only_search(tmp_path):
    store = Store(tmp_path / "s")
    ms = MemoryStore(store)
    p = tmp_path / "static-site-build.md"
    p.write_text(card(), "utf-8")
    assert index_card(ms, p) == "card:static-site-build"
    with pytest.raises(ValueError):
        bad = tmp_path / "bad.md"
        bad.write_text(card(drop=("model",)), "utf-8")
        index_card(ms, bad)
    ms.store_verified(key="proj/alpha/main.py", value="static site build script", source="t")
    ms.store_verified(key="proj/alpha/notes", value="static site notes", source="t")
    ms.store_verified(key="proj/beta/main.py", value="static site other", source="t")

    keys = lambda hits: {h["key"] for h in ms.search("static site")} if hits is None else {h["key"] for h in hits}
    assert keys(None) == {"card:static-site-build", "proj/alpha/main.py", "proj/alpha/notes", "proj/beta/main.py"}
    assert keys(search_cards(ms, "static site")) == {"card:static-site-build"}

    assert ms.deindex("proj/alpha") == 2          # prefix removes the project's entries
    assert ms.get("proj/alpha/main.py") is None
    assert keys(None) == {"card:static-site-build", "proj/beta/main.py"}
    assert ms.deindex("proj/alpha") == 0          # idempotent
    assert keys(search_cards(ms, "static site")) == {"card:static-site-build"}
    store.close()
