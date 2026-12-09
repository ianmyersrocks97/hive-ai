import hashlib, json, os, random, stat, subprocess, sys
from pathlib import Path

import pytest

from hive import dedup_pack, graduate as G

SMOKE = [sys.executable, "-c",
         "import os,sys; ok=os.path.getsize('models/base.gguf')==30000 and open('src/app.py').read().strip().endswith('42') and os.path.isfile('.git/HEAD'); sys.exit(0 if ok else 1)"]
MODEL = random.Random(1).randbytes(30000)


class Crash(RuntimeError):
    pass


def make(tmp):
    hot = tmp / "hot"
    proj = hot / "proj"
    (proj / "src").mkdir(parents=True)
    (proj / "data").mkdir()
    (proj / "empty_dir").mkdir()
    (proj / "node_modules" / "lib").mkdir(parents=True)
    (proj / "__pycache__").mkdir()
    (proj / ".git" / "objects" / "aa").mkdir(parents=True)
    (proj / "models").mkdir()
    r = random.Random(2)
    (hot / "baseline.bin").write_bytes(r.randbytes(50000))
    (proj / "src" / "app.py").write_text("ANSWER = 42\n")
    blob = r.randbytes(20000)
    (proj / "data" / "a.bin").write_bytes(blob)
    (proj / "data" / "a_copy.bin").write_bytes(blob)  # dedup
    (proj / "models" / "base.gguf").write_bytes(MODEL)
    (proj / "node_modules" / "lib" / "x.js").write_bytes(r.randbytes(9000))
    (proj / "__pycache__" / "app.pyc").write_bytes(b"pyc")
    (proj / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    obj = proj / ".git" / "objects" / "aa" / "bb"
    obj.write_bytes(r.randbytes(500))
    os.chmod(obj, stat.S_IREAD)  # read-only like real git objects
    receipt = tmp / "receipt.json"
    receipt.write_text('{"passed": true}')
    return hot, proj, receipt


def snap(root, skip=("node_modules", "__pycache__")):
    out = {}
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in skip]
        rel = os.path.relpath(d, root).replace(os.sep, "/")
        if not dirs and not files:
            out[rel + "/"] = None
        for f in files:
            out[os.path.relpath(os.path.join(d, f), root).replace(os.sep, "/")] = hashlib.sha256(Path(d, f).read_bytes()).hexdigest()
    return out


def fetch(entry):
    assert entry["source"] == "https://example.test/base.gguf"
    return MODEL


def run(tmp, hot, proj, receipt, **kw):
    args = dict(hot_roots=[hot], receipt=receipt, recipe={"smoke": SMOKE}, pointers={"models/base.gguf": "https://example.test/base.gguf"}, family="dummy")
    args.update(kw)
    return G.graduate(proj, tmp / "cold", tmp / "state.json", **args)


def test_graduate_footprint_and_rehydrate_byte_identical(tmp_path):
    hot, proj, receipt = make(tmp_path)
    before = snap(proj)
    baseline = sum(f.stat().st_size for f in hot.glob("baseline.bin"))
    probes = []
    row = run(tmp_path, hot, proj, receipt, probe=lambda n, a: probes.append((n, a)) or (True, "ok"))
    assert row["outcome"] == "graduated" and probes
    assert not proj.exists()
    assert row["disk_after"] <= baseline * 1.05 and row["baseline"] == baseline
    arch = tmp_path / "cold" / "proj"
    # LFS pointer format, and the pointed-at file is not stored in the archive
    ptr = (arch / "pointers" / "models" / "base.gguf").read_text().splitlines()
    assert ptr == [G.LFS_HEAD, f"oid sha256:{hashlib.sha256(MODEL).hexdigest()}", "size 30000"]
    assert json.loads((arch / "recipe.json").read_text())["toolchain_sizes"] == {"node_modules": 9000, "__pycache__": 3}
    assert (arch / "pack" / "pack.bin").stat().st_size < 30000  # model excluded, a.bin deduped
    assert json.loads((arch / "result.json").read_text())["task_id"] == "graduate-proj"
    # rehydrate: byte-identical, pointer resolved, smoke passes
    dest = tmp_path / "back"
    rep = G.rehydrate(arch, dest, fetch)
    assert rep["ok"] and rep["smoke"]["passed"] and rep["pointers_resolved"] == 1
    assert snap(dest) == before


def test_w5_crash_after_step6_resumes_nothing_lost(tmp_path):
    hot, proj, receipt = make(tmp_path)
    before = snap(proj)

    def boom(n):
        if n == 6:
            raise Crash

    with pytest.raises(Crash):
        run(tmp_path, hot, proj, receipt, after_step=boom)
    assert snap(proj) == before  # intact: step 7 never ran
    assert (proj / "node_modules" / "lib" / "x.js").exists()
    assert sorted(json.loads((tmp_path / "state.json").read_text())["done"]) == ["1", "2", "3", "4", "5", "6"]
    row = run(tmp_path, hot, proj, receipt)
    assert row["outcome"] == "graduated-probe-skipped" and not proj.exists()
    assert G.rehydrate(tmp_path / "cold" / "proj", tmp_path / "back", fetch)["ok"]
    assert snap(tmp_path / "back") == before


def test_w5_crash_mid_archive_and_mid_evict(tmp_path, monkeypatch):
    hot, proj, receipt = make(tmp_path)
    before = snap(proj)
    real = dedup_pack.pack

    def half_pack(src, out, skip=None):
        os.makedirs(out)
        Path(out, "pack.bin").write_bytes(b"half")  # killed while packing: no index.json yet
        raise Crash

    monkeypatch.setattr(dedup_pack, "pack", half_pack)
    with pytest.raises(Crash):
        run(tmp_path, hot, proj, receipt)
    assert snap(proj) == before and (proj / "node_modules").exists()
    monkeypatch.setattr(dedup_pack, "pack", real)
    calls = []

    def trim():  # dies after the workspace was deleted but before step 7 was recorded
        calls.append(1)
        if len(calls) == 1:
            raise Crash

    with pytest.raises(Crash):
        run(tmp_path, hot, proj, receipt, trim_cache=trim)
    assert not proj.exists()
    row = run(tmp_path, hot, proj, receipt, trim_cache=trim)
    assert row["outcome"].startswith("graduated") and len(calls) == 2
    assert G.rehydrate(tmp_path / "cold" / "proj", tmp_path / "back", fetch)["ok"]
    assert snap(tmp_path / "back") == before


def test_corrupt_blob_fails_step5_and_nothing_deleted(tmp_path):
    hot, proj, receipt = make(tmp_path)
    before = snap(proj, skip=())

    def corrupt(n):
        if n == 4:
            pk = tmp_path / "cold" / "proj" / "pack" / "pack.bin"
            b = bytearray(pk.read_bytes())
            b[len(b) // 2] ^= 0xFF
            pk.write_bytes(bytes(b))

    with pytest.raises(G.GraduationError, match="step 5"):
        run(tmp_path, hot, proj, receipt, after_step=corrupt)
    assert snap(proj, skip=()) == before  # everything, node_modules and .git included, still there
    done = json.loads((tmp_path / "state.json").read_text())["done"]
    assert "5" not in done and "7" not in done and "4" not in done
    row = run(tmp_path, hot, proj, receipt)  # archive rebuilt cleanly, then it goes through
    assert row["outcome"].startswith("graduated") and not proj.exists()


def test_refuses_without_receipt_outside_allowlist_or_protected(tmp_path):
    hot, proj, receipt = make(tmp_path)
    with pytest.raises(G.GraduationError, match="receipt"):
        run(tmp_path, hot, proj, tmp_path / "nope.json")
    with pytest.raises(G.GraduationError, match="allow-listed"):
        run(tmp_path, hot, proj, receipt, hot_roots=[tmp_path / "elsewhere"])
    with pytest.raises(G.GraduationError, match="protected"):
        run(tmp_path, hot, proj, receipt, protected=[hot])
    with pytest.raises(G.GraduationError, match="outside the project"):
        G.graduate(proj, proj / "cold", tmp_path / "s.json", hot_roots=[hot], receipt=receipt, recipe={"smoke": SMOKE})
    assert (proj / "src" / "app.py").exists()


def test_busy_blocks_evict_and_dry_run_touches_nothing(tmp_path):
    hot, proj, receipt = make(tmp_path)
    plan = run(tmp_path, hot, proj, receipt, dry_run=True)
    assert plan["dry_run"] and plan["pointer"] == ["models/base.gguf"] and {r for r, _ in plan["delete"]} == {"node_modules", "__pycache__"} and plan["git"] == [".git"]
    assert not (tmp_path / "cold").exists() and not (tmp_path / "state.json").exists()
    with pytest.raises(G.GraduationError, match="work in flight"):
        run(tmp_path, hot, proj, receipt, busy=lambda: ["1 queued job"])
    assert (proj / "src" / "app.py").exists()


def test_rehydrate_reports_bad_pointer_and_rejects_tampered_archive(tmp_path):
    hot, proj, receipt = make(tmp_path)
    run(tmp_path, hot, proj, receipt)
    arch = tmp_path / "cold" / "proj"
    rep = G.rehydrate(arch, tmp_path / "b1", lambda e: b"x" * e["size"])
    assert not rep["ok"] and rep["pointers_failed"][0]["path"] == "models/base.gguf" and rep["smoke"] is None
    rep = G.rehydrate(arch, tmp_path / "b2", None)
    assert not rep["ok"] and "no fetch" in rep["pointers_failed"][0]["error"]
    (arch / "recipe.json").write_text("{}")
    with pytest.raises(G.ArchiveCorrupt):
        G.rehydrate(arch, tmp_path / "b3", fetch)
    with pytest.raises(ValueError, match="not empty"):
        G.rehydrate(arch, tmp_path / "b1", fetch)


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are Windows-only")
def test_evict_never_follows_a_junction(tmp_path):
    hot, proj, receipt = make(tmp_path)
    target = tmp_path / "elsewhere"
    target.mkdir()
    (target / "precious.txt").write_text("keep")
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(proj / "link"), str(target)], capture_output=True)
    if r.returncode:
        pytest.skip("mklink /J unavailable")
    run(tmp_path, hot, proj, receipt, measure=G._du)  # tree_bytes refuses reparse points by design
    assert (target / "precious.txt").read_text() == "keep" and not proj.exists()
