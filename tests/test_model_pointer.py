import os, shutil, subprocess
import pytest
from hive.model_pointer import ModelPointerError, evict_model, plan_model_evictions, restore_model, run_with_model


def make(tmp_path):
    up = tmp_path / "upstream"; up.mkdir()
    root = tmp_path / "models"; root.mkdir()
    nm = tmp_path / "wan"; nm.mkdir()
    (up / "m.gguf").write_bytes(b"weights" * 100)
    (up / "shard").mkdir()
    (up / "shard" / "a.bin").write_bytes(b"AAA" * 50)
    (up / "shard" / "b.bin").write_bytes(b"BBB" * 50)
    shutil.copy(up / "m.gguf", root / "m.gguf")
    shutil.copytree(up / "shard", root / "shard")
    return up, root, nm, None


def kw(tmp_path, root, nm):
    return dict(models_roots=[root], not_managed=[nm], pointer_dir=tmp_path / "ptr", source_url="http://x/m")


def test_w4_evict_restore_run_logs_time(tmp_path):
    up, root, nm, _ = make(tmp_path)
    fetch = lambda e, dest: shutil.copy(up / "m.gguf", dest)
    r = evict_model(root / "m.gguf", scorecard={"tok_s": 42.0, "vram_peak_gb": 7}, quantization="Q4", **kw(tmp_path, root, nm))
    assert not (root / "m.gguf").exists() and r["freed_bytes"] == 700
    assert (tmp_path / "ptr" / "m.gguf.pointer").read_text().startswith("version https://git-lfs")
    assert '"tok_s": 42.0' in (tmp_path / "ptr" / "m.gguf.scorecard.json").read_text()
    out = run_with_model(tmp_path / "ptr" / "m.gguf.pointer", root / "m.gguf", fetch, lambda p: p.stat().st_size)
    assert out["restored"] and out["verified"] and out["result"] == 700 and "seconds" in out
    assert out["sha256"] == r["sha256"]


def test_shard_folder_roundtrip(tmp_path):
    up, root, nm, _ = make(tmp_path)
    fetch = lambda e, dest: shutil.copy(up / "shard" / e["rel"], dest)
    evict_model(root / "shard", **kw(tmp_path, root, nm))
    assert not (root / "shard").exists()
    restore_model(tmp_path / "ptr" / "shard.pointer", root / "shard", fetch)
    assert (root / "shard" / "b.bin").read_bytes() == b"BBB" * 50


def test_tamper_raises_and_leaves_no_partial(tmp_path):
    up, root, nm, _ = make(tmp_path)
    evict_model(root / "m.gguf", **kw(tmp_path, root, nm))
    (up / "m.gguf").write_bytes(b"EVIL!!!" * 100)  # same size, different bytes
    with pytest.raises(ModelPointerError):
        restore_model(tmp_path / "ptr" / "m.gguf.pointer", root / "m.gguf", lambda e, d: shutil.copy(up / "m.gguf", d))
    assert not (root / "m.gguf").exists() and not (root / "m.gguf.partial").exists()


def test_refusals(tmp_path):
    up, root, nm, _ = make(tmp_path)
    (nm / "big.safetensors").write_bytes(b"x")
    outside = tmp_path / "other.gguf"; outside.write_bytes(b"x")
    for bad in (nm / "big.safetensors", outside, root, tmp_path / "nope"):
        with pytest.raises(ModelPointerError):
            evict_model(bad, **kw(tmp_path, root, nm))
    assert (nm / "big.safetensors").exists() and outside.exists() and root.exists()
    # not_managed nested inside a MODELS root is still refused
    with pytest.raises(ModelPointerError):
        evict_model(root / "shard", models_roots=[root], not_managed=[root / "shard"], pointer_dir=tmp_path / "ptr", source_url="u")
    assert (root / "shard" / "a.bin").exists()


def test_refuses_links(tmp_path):
    up, root, nm, _ = make(tmp_path)
    link = root / "jct"
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(nm)], capture_output=True) if os.name == "nt" else None
    if not link.exists():
        try:
            os.symlink(nm, link, target_is_directory=True)
        except OSError:
            pytest.skip("cannot create links here")
    with pytest.raises(ModelPointerError):
        evict_model(link, **kw(tmp_path, root, nm))
    (nm / "f.bin").write_bytes(b"x")
    with pytest.raises(ModelPointerError):  # link inside a shard folder
        d = root / "withlink"; d.mkdir(); (d / "ok.bin").write_bytes(b"x")
        subprocess.run(["cmd", "/c", "mklink", "/J", str(d / "j"), str(nm)], capture_output=True)
        if not (d / "j").exists():
            os.symlink(nm, d / "j", target_is_directory=True)
        evict_model(d, **kw(tmp_path, root, nm))
    assert (nm / "f.bin").exists() and (d / "ok.bin").exists()


def test_plan_largest_first_respects_rotation():
    sizes = {"a": 50, "b": 40, "c": 30, "d": 10}
    p = plan_model_evictions(sizes, 70, ["a"])
    assert [e["model"] for e in p["evict"]] == ["b", "c"] and p["under_cap"]
    assert plan_model_evictions(sizes, 200, [])["evict"] == []
    assert not plan_model_evictions(sizes, 10, ["a", "b", "c"])["under_cap"]
