import json, os, time
from hive import tier_policy as T
from hive.graduate import pointer_text, parse_pointer, _manifest_files
from hive.model_registry import sha256_file


def _w(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


def test_research_over_cap_parks_with_diagnosis(tmp_path):
    proj = tmp_path / "proj"
    _w(proj / "research" / "a.html", b"x" * 500)
    assert T.check_research(proj, 1000)["decision"] == "ok"
    r = T.check_research(proj, 100)
    assert r["decision"] == "park" and "research/ is over" in json.loads(open(r["diagnosis_path"]).read())["text"]
    assert r["measured"] == 500 and "diagnosis:" in r["reason"]


def test_research_to_pointers_known_origin_only(tmp_path):
    proj = tmp_path / "proj"
    _w(proj / "research" / "a.html", b"AAA")
    _w(proj / "research" / "mystery.pdf", b"???")
    _w(proj / "src" / "keep.py", b"1")
    out = T.research_to_pointers(proj, {"a.html": {"url": "https://x/a", "fetched_at": "2026-12-01"}, "src/keep.py": {"url": "u"}})
    assert out["pointers"] == {"research/a.html": "https://x/a"}
    assert out["archived"] == ["research/mystery.pdf"]
    pv = out["provenance"]["research/a.html"]
    assert pv["sha256"] == sha256_file(proj / "research" / "a.html") and pv["fetched_at"] == "2026-12-01"
    assert parse_pointer(pointer_text(pv["sha256"], pv["size"]))[1] == 3


def _archive(cold, name, created, size=1000):
    a = cold / name
    _w(a / "pack" / "pack.bin", os.urandom(size))
    man = {"created": created, "files": _manifest_files(a), "pointers": []}
    (a / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
    (a / "result.json").write_text("{}", encoding="utf-8")
    return a


def _cold(tmp_path):
    cold = tmp_path / "cold"
    old, new = _archive(cold, "old", "2026-01-01T00:00:00"), _archive(cold, "new", "2026-06-01T00:00:00")
    _w(cold / "LIBRARY" / "book.bin", b"L" * 5000)
    _w(cold / "loose.txt", b"x" * 100)
    return cold, old, new


def test_cold_over_cap_no_offmachine_parks_and_asks(tmp_path):
    cold, old, new = _cold(tmp_path)
    r = T.enforce_cold_cap(cold, 3000)
    assert r["decision"] == "park" and "Founder" in r["message"] and "no off-machine" in r["message"]
    assert old.exists() and new.exists()
    assert T.enforce_cold_cap(cold, 10 ** 9)["decision"] == "ok"


def test_cold_moves_oldest_verified_and_touches_nothing_else(tmp_path):
    cold, old, new = _cold(tmp_path)
    before = sha256_file(old / "manifest.json")
    off = tmp_path / "off"
    r = T.enforce_cold_cap(cold, 7000, off)
    assert r["decision"] == "moved" and r["moved"] == ["old"]
    assert not old.exists() and new.exists()
    assert sha256_file(off / "old" / "manifest.json") == before
    assert _manifest_files(off / "old") == json.loads((off / "old" / "manifest.json").read_text())["files"]
    assert (cold / "LIBRARY" / "book.bin").stat().st_size == 5000 and (cold / "loose.txt").exists()


def test_cold_never_moves_non_archives_and_parks_when_still_over(tmp_path):
    cold, old, new = _cold(tmp_path)
    r = T.enforce_cold_cap(cold, 100, tmp_path / "off")
    assert r["decision"] == "park" and sorted(r["moved"]) == ["new", "old"]
    assert (cold / "LIBRARY" / "book.bin").exists() and (cold / "loose.txt").exists()


def test_cold_failed_verify_keeps_local(tmp_path, monkeypatch):
    cold, old, new = _cold(tmp_path)
    def bad(_): raise T.ArchiveCorrupt("boom")
    monkeypatch.setattr(T, "_check_manifest", bad)
    r = T.enforce_cold_cap(cold, 7000, tmp_path / "off")
    assert r["decision"] == "park" and old.exists() and not (tmp_path / "off" / "old").exists()
