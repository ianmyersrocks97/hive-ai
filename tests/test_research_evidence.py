"""Pure reader/evidence contract: fetched envelope, normalization, support validation, grouping.

Local sources and a faked transport only; nothing here touches the network or the Store.
"""
import copy
import hashlib

import pytest

from hive import research_tools as R

TEXT = ("Intro line.\nThe serving action reloads the model.\nThe styles action inspects linked CSS.\n"
        "Closing line about unrelated things.\n")


def fetch(tmp_path, name="guide.txt", text=TEXT, question="Which action inspects CSS?"):
    root = tmp_path / "input"
    root.mkdir(exist_ok=True)
    (root / name).write_bytes(text.encode("utf-8"))
    return R.read_source(name, root, question)


def legacy(record):
    """What read_source returned before the envelope: strip every additive field."""
    old = copy.deepcopy(record)
    for key in ("evidence_schema", "transport", "resolved_source", "canonical_origin", "raw_sha256", "raw_bytes",
                "rendered_sha256", "rendered_chars", "rendered_locator", "limitations"):
        old.pop(key)
    for item in old["supporting_passages"]:
        for key in ("passage_id", "passage_sha256", "locator"):
            item.pop(key)
    return old


def test_read_source_keeps_old_fields_and_adds_envelope(tmp_path):
    rec = fetch(tmp_path)
    for key in ("schema", "question", "source", "resolved_url", "title", "sha256", "bytes", "retrieved_at",
                "source_date", "supporting_passages", "provenance", "status", "operationally_demonstrated",
                "applicability", "recheck", "discovery"):
        assert key in rec
    assert rec["schema"] == 1 and rec["evidence_schema"] == 2 and rec["transport"] == "local_file"
    assert rec["raw_sha256"] == rec["sha256"] == hashlib.sha256(TEXT.encode()).hexdigest()
    assert rec["canonical_origin"].startswith("file:///") and rec["canonical_origin"].endswith("input/guide.txt")
    assert rec["resolved_source"].endswith("guide.txt") and rec["limitations"] == []
    assert rec["rendered_locator"]["kind"] == "rendered_lines_v1"
    assert R.normalize_evidence(rec) == rec  # a genuine v2 record normalizes to itself


def test_locator_semantics_reproduce_the_passage_text(tmp_path):
    rec = fetch(tmp_path)
    rendered = "\n".join(line.strip() for line in TEXT.splitlines() if line.strip())
    assert rec["rendered_sha256"] == hashlib.sha256(rendered.encode()).hexdigest() and rec["rendered_chars"] == len(rendered)
    lines = rendered.split("\n")
    for item in rec["supporting_passages"]:
        loc = item["locator"]
        assert item["passage"] == rendered[loc["char_start"]:loc["char_end"]]
        assert item["passage"] == "\n".join(lines[loc["line_start"] - 1:loc["line_end"]])[:loc["char_end"] - loc["char_start"]]
        assert item["passage_sha256"] == hashlib.sha256(item["passage"].encode()).hexdigest()
        assert item["passage_id"].startswith("ps-") and loc["truncated"] is False


def test_html_locator_indexes_rendered_text_not_markup(tmp_path):
    html = "<html><head><title>T</title><style>p{}</style></head><body><p>Alpha line.</p><script>x()</script><p>Beta styles action.</p></body></html>"
    rec = fetch(tmp_path, "page.html", html, "styles action")
    rendered = "T\nAlpha line.\nBeta styles action."  # <title> text is part of the rendered text (existing parser behavior)
    assert rec["rendered_sha256"] == hashlib.sha256(rendered.encode()).hexdigest()
    assert rec["raw_sha256"] == hashlib.sha256(html.encode()).hexdigest() != rec["rendered_sha256"]
    assert all(item["passage"] == rendered[item["locator"]["char_start"]:item["locator"]["char_end"]] for item in rec["supporting_passages"])


def test_passage_ids_stable_and_content_addressed(tmp_path):
    a = fetch(tmp_path)
    b = R.read_source("guide.txt", tmp_path / "input", "Which action inspects CSS?")
    assert [p["passage_id"] for p in a["supporting_passages"]] == [p["passage_id"] for p in b["supporting_passages"]]
    changed = fetch(tmp_path, text=TEXT.replace("CSS", "HTML"))
    assert not {p["passage_id"] for p in a["supporting_passages"]} & {p["passage_id"] for p in changed["supporting_passages"]}


def test_url_fetch_envelope_with_faked_transport(monkeypatch):
    class Headers:
        def get_content_type(self): return "text/plain"
        def get(self, name, default=None): return None
        def get_content_charset(self): return None

    class Response:
        headers = Headers()
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, n): return b"One.\nThe action reloads the daemon.\n"
        def geturl(self): return "https://Docs.Example.com:443/final?x=1#frag"

    class Opener:
        def open(self, request, timeout): return Response()

    monkeypatch.setattr(R, "_public_url", lambda url: "docs.example.com")
    monkeypatch.setattr(R.urllib.request, "build_opener", lambda *handlers: Opener())
    rec = R.read_source("https://docs.example.com/start", ".", "Which action reloads the daemon?")
    assert rec["transport"] == "https" and rec["resolved_url"] == "https://Docs.Example.com:443/final?x=1#frag"
    assert rec["canonical_origin"] == "https://docs.example.com/final?x=1"
    assert rec["limitations"] == ["source_date_unavailable"] and R.normalize_evidence(rec) == rec


def test_legacy_record_normalizes_with_limitations_and_keeps_originals(tmp_path):
    old = legacy(fetch(tmp_path))
    norm = R.normalize_evidence(old)
    assert {"legacy_no_rendered_hash", "legacy_locator_unverified", "legacy_local_path_not_resolved"} <= set(norm["limitations"])
    assert norm["normalized_from"] == "legacy_schema_1" and norm["rendered_sha256"] is None
    assert norm["raw_sha256"] == old["sha256"] and norm["supporting_passages"][0]["passage"] == old["supporting_passages"][0]["passage"]
    assert all(p["passage_id"].startswith("pl-") and p["locator"]["kind"] == "legacy_text_line" for p in norm["supporting_passages"])
    assert "passage_id" not in old["supporting_passages"][0]  # input not mutated
    assert R.normalize_evidence(norm) == norm  # idempotent


def test_legacy_https_record_has_no_path_limitation(tmp_path):
    old = legacy(fetch(tmp_path))
    old.update(source="https://docs.example.com/a#x", resolved_url="https://docs.example.com/a#x", source_date="Mon, 01 Jan 2026 00:00:00 GMT")
    norm = R.normalize_evidence(old)
    assert norm["canonical_origin"] == "https://docs.example.com/a" and "legacy_local_path_not_resolved" not in norm["limitations"]
    assert "source_date_unavailable" not in norm["limitations"]


@pytest.mark.parametrize("mutate", [
    lambda r: r.update(provenance="search_snippet"),
    lambda r: r.update(provenance="model_recollection", status="unverified"),
    lambda r: r.update(status="working"),
    lambda r: r.pop("sha256"),
    lambda r: r.update(sha256="abc"),
    lambda r: r.update(sha256="G" * 64),
    lambda r: r.update(bytes=0),
    lambda r: r.pop("retrieved_at"),
    lambda r: r.update(retrieved_at="yesterday"),
    lambda r: r.update(source_date=5),
    lambda r: r.update(supporting_passages=[]),
    lambda r: r.pop("supporting_passages"),
    lambda r: r.update(supporting_passages=[{"text_line": 1}]),
    lambda r: r.update(supporting_passages=[{"text_line": 0, "passage": "x"}]),
    lambda r: r.update(source=""),
    lambda r: r.update(evidence_schema=3),
])
def test_malformed_or_non_fetched_legacy_refuses(tmp_path, mutate):
    old = legacy(fetch(tmp_path))
    mutate(old)
    with pytest.raises(ValueError, match="evidence refused"):
        R.normalize_evidence(old)


@pytest.mark.parametrize("bad", [None, [], "text", 7])
def test_non_mapping_refuses(bad):
    with pytest.raises(ValueError, match="evidence refused"):
        R.normalize_evidence(bad)


@pytest.mark.parametrize("mutate", [
    lambda r: r["supporting_passages"][0].update(passage="forged text"),
    lambda r: r["supporting_passages"][0].update(passage_id="ps-0000000000000000"),
    lambda r: r["supporting_passages"][0].update(passage_sha256="0" * 64),
    lambda r: r["supporting_passages"][0]["locator"].update(char_start=0, char_end=1),
    lambda r: r.update(canonical_origin="file:///elsewhere/guide.txt"),
    lambda r: r.update(rendered_sha256="0" * 63),
    lambda r: r.pop("rendered_sha256"),
    lambda r: r.pop("rendered_chars"),
    lambda r: r.update(rendered_chars=True),
    lambda r: r.update(raw_sha256="1" * 64),
    lambda r: r.update(raw_bytes=r["raw_bytes"] + 1),
    lambda r: r["supporting_passages"].append(copy.deepcopy(r["supporting_passages"][0])),
])
def test_tampered_v2_record_refuses(tmp_path, mutate):
    rec = fetch(tmp_path)
    mutate(rec)
    with pytest.raises(ValueError, match="evidence refused"):
        R.normalize_evidence(rec)


def test_validate_support_exact_membership(tmp_path):
    rec = fetch(tmp_path)
    old = legacy(fetch(tmp_path, "other.txt", "Different words entirely.\nAnother styles action line.\n", "styles action"))
    store = {"art-1": rec, "art-2": old}
    pid = rec["supporting_passages"][1]["passage_id"]
    got = R.validate_support(store, [{"evidence_ref": "art-1", "passage_id": pid}])
    assert got == [{"evidence_ref": "art-1", "passage_id": pid, "passage_sha256": rec["supporting_passages"][1]["passage_sha256"],
                    "canonical_origin": rec["canonical_origin"], "resolved_source": rec["resolved_source"],
                    "source_sha256": rec["raw_sha256"], "rendered_sha256": rec["rendered_sha256"],
                    "locator": rec["supporting_passages"][1]["locator"], "retrieved_at": rec["retrieved_at"],
                    "limitations": [], "check": "passage_membership_only"}]
    legacy_pid = R.normalize_evidence(old)["supporting_passages"][0]["passage_id"]
    mapped = R.validate_support(store, [{"evidence_ref": "art-2", "passage_id": legacy_pid}])[0]
    assert mapped["rendered_sha256"] is None and "legacy_locator_unverified" in mapped["limitations"]
    # duplicates collapse, order kept, empty is empty
    both = [{"evidence_ref": "art-2", "passage_id": legacy_pid}, {"evidence_ref": "art-1", "passage_id": pid}]
    assert [m["evidence_ref"] for m in R.validate_support(store, both + both)] == ["art-2", "art-1"]
    assert R.validate_support(store, []) == []


def test_support_rejects_same_length_locator_outside_rendered_source(tmp_path):
    rec = fetch(tmp_path)
    passage = rec["supporting_passages"][0]
    locator = passage["locator"]
    shift = rec["rendered_chars"] + 1
    locator.update(char_start=locator["char_start"] + shift, char_end=locator["char_end"] + shift)
    with pytest.raises(ValueError, match="locator"):
        R.validate_support({"evidence": rec}, [{"evidence_ref": "evidence", "passage_id": passage["passage_id"]}])


@pytest.mark.parametrize("support", [
    {"evidence_ref": "art-missing", "passage_id": "ps-x"},
    {"evidence_ref": "art-1", "passage_id": "ps-forged"},
    {"evidence_ref": "art-1"},
    {"passage_id": "ps-x"},
    {"evidence_ref": "art-1", "passage_id": "ps-x", "passage_sha256": "0" * 64},
    {"evidence_ref": 1, "passage_id": "ps-x"},
    {"evidence_ref": "art-1", "passage_id": None},
    "art-1:ps-x",
])
def test_validate_support_refuses_forged_or_inexact(tmp_path, support):
    with pytest.raises(ValueError):
        R.validate_support({"art-1": fetch(tmp_path)}, [support])


def test_validate_support_refuses_bad_evidence_and_shape(tmp_path):
    rec = fetch(tmp_path)
    bad = {**rec, "supporting_passages": [{**rec["supporting_passages"][0], "passage": "tampered"}]}
    pid = rec["supporting_passages"][0]["passage_id"]
    with pytest.raises(ValueError, match="evidence refused"):
        R.validate_support({"a": bad}, [{"evidence_ref": "a", "passage_id": pid}])
    with pytest.raises(ValueError):
        R.validate_support([rec], [])
    with pytest.raises(ValueError):
        R.validate_support({"a": rec}, {"evidence_ref": "a", "passage_id": pid})


def test_validate_support_cannot_be_certified_by_snippet(tmp_path):
    snippet = {**fetch(tmp_path), "provenance": "search_snippet"}
    pid = snippet["supporting_passages"][0]["passage_id"]
    with pytest.raises(ValueError, match="not fetched source evidence"):
        R.validate_support({"a": snippet}, [{"evidence_ref": "a", "passage_id": pid}])


def test_groups_union_same_origin_and_identical_content(tmp_path):
    a = fetch(tmp_path, "a.txt", TEXT)
    a_again = R.read_source("a.txt", tmp_path / "input", "A different question about serving")
    mirror = fetch(tmp_path, "mirror.txt", TEXT)          # other origin, identical content
    distinct = fetch(tmp_path, "b.txt", "Totally separate document.\nStyles action text.\n", "styles action")
    groups = R.support_groups({"r3": distinct, "r2": mirror, "r1": a, "r1b": a_again})
    assert [g["evidence_refs"] for g in groups] == [["r1", "r1b", "r2"], ["r3"]]
    first = groups[0]
    assert len(first["origins"]) == 2 and first["content_sha256"] == a["raw_sha256"]
    assert first["independence"] == groups[1]["independence"] == "not_established"
    assert groups[1]["content_sha256"] == distinct["raw_sha256"] and first["group_id"] != groups[1]["group_id"]


def test_groups_same_origin_with_changed_content_stay_one_group(tmp_path):
    old = fetch(tmp_path, "doc.txt", "Version one text.\nStyles action old.\n", "styles action")
    new = fetch(tmp_path, "doc.txt", "Version two text.\nStyles action new.\n", "styles action")
    [group] = R.support_groups({"old": old, "new": new})
    assert group["evidence_refs"] == ["new", "old"] and len(group["raw_sha256s"]) == 2
    assert group["content_sha256"] not in group["raw_sha256s"]


def test_groups_are_deterministic_and_mix_legacy_with_v2(tmp_path):
    v2 = fetch(tmp_path, "x.txt", TEXT)
    mirror_legacy = legacy(fetch(tmp_path, "y.txt", TEXT))  # identical raw hash, no rendered hash
    other = fetch(tmp_path, "z.txt", "Unrelated.\nStyles action.\n", "styles action")
    one = R.support_groups({"a": v2, "b": mirror_legacy, "c": other})
    two = R.support_groups({"c": other, "b": mirror_legacy, "a": v2})
    assert one == two and [g["evidence_refs"] for g in one] == [["a", "b"], ["c"]]
    assert R.support_groups({}) == []


def test_https_aliases_with_same_final_url_are_one_origin(tmp_path):
    base = legacy(fetch(tmp_path))
    first = {**base, "source": "https://docs.example.com/start", "resolved_url": "https://DOCS.example.com:443/guide#a"}
    second = {**base, "source": "https://docs.example.com/alias", "resolved_url": "https://docs.example.com/guide",
              "sha256": "2" * 64}
    [group] = R.support_groups({"one": first, "two": second})
    assert group["origins"] == ["https://docs.example.com/guide"]


def test_support_groups_refuses_unnormalizable_record(tmp_path):
    with pytest.raises(ValueError, match="evidence refused"):
        R.support_groups({"ok": fetch(tmp_path), "bad": {"provenance": "model_recollection"}})
