import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from hive import m2_model as M


def model(path, body):
    path.write_bytes(body)
    item = SimpleNamespace(weights_path=str(path), pol={"model": {"sha256": hashlib.sha256(body).hexdigest()}}, checks=0)
    def check(label):
        item.checks += 1
        if M.weight_sha(path) != item.pol["model"]["sha256"]:
            raise M.Invalidated("wrong pinned weights")
    item.check_weights = check
    return item


def test_alternating_models_keep_separate_verified_identity(tmp_path):
    a, b = model(tmp_path / "a.gguf", b"first"), model(tmp_path / "b.gguf", b"second")
    for current in (a, b, a, b):
        M._weights_cached(current, tmp_path)
    assert (a.checks, b.checks) == (1, 1)
    assert len(list((tmp_path / "source/weights-verified").glob("*.json"))) == 2


def test_changed_bytes_or_pin_cannot_reuse_another_verified_marker(tmp_path):
    a = model(tmp_path / "a.gguf", b"first")
    M._weights_cached(a, tmp_path)
    Path(a.weights_path).write_bytes(b"changed-size")
    with pytest.raises(M.Invalidated, match="wrong pinned weights"):
        M._weights_cached(a, tmp_path)
    a.pol["model"]["sha256"] = hashlib.sha256(b"changed-size").hexdigest()
    M._weights_cached(a, tmp_path)
    assert a.checks == 3


def test_file_change_during_verification_never_caches_identity(tmp_path):
    a = model(tmp_path / "a.gguf", b"first")
    original = a.check_weights
    def change(label):
        original(label)
        Path(a.weights_path).write_bytes(b"changed after hash")
    a.check_weights = change
    with pytest.raises(M.Invalidated, match="changed while"):
        M._weights_cached(a, tmp_path)
    assert not (tmp_path / "source/weights-verified").exists()


def test_corrupt_or_incomplete_marker_forces_rehash(tmp_path):
    a = model(tmp_path / "a.gguf", b"first")
    M._weights_cached(a, tmp_path)
    marker = next((tmp_path / "source/weights-verified").glob("*.json"))
    for body in ("{broken", json.dumps({"sha256": a.pol["model"]["sha256"]})):
        marker.write_text(body, encoding="utf-8")
        M._weights_cached(a, tmp_path)
    assert a.checks == 3


def test_same_size_change_with_restored_mtime_still_requires_hash(tmp_path):
    a = model(tmp_path / "a.gguf", b"first")
    M._weights_cached(a, tmp_path)
    st = Path(a.weights_path).stat()
    Path(a.weights_path).write_bytes(b"other")
    os.utime(a.weights_path, ns=(st.st_atime_ns, st.st_mtime_ns))
    with pytest.raises(M.Invalidated, match="wrong pinned weights"):
        M._weights_cached(a, tmp_path)
    assert a.checks == 2


def test_cache_publication_error_does_not_discard_completed_hash(tmp_path, monkeypatch):
    a = model(tmp_path / "a.gguf", b"first")
    def busy(*args):
        raise PermissionError("another Windows reader has the marker open")
    monkeypatch.setattr(M.os, "replace", busy)
    M._weights_cached(a, tmp_path)
    M._weights_cached(a, tmp_path)
    assert a.checks == 2  # No marker was published: next call really rehashes.
    assert not list((tmp_path / "source/weights-verified").glob("*"))


def test_real_parallel_cold_cache_writers_remain_verified(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    import threading
    a = model(tmp_path / "a.gguf", b"first")
    barrier, check = threading.Barrier(8), a.check_weights
    def together(label):
        check(label)
        barrier.wait(timeout=10)
    a.check_weights = together
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda _: M._weights_cached(a, tmp_path), range(8)))
    assert a.checks == 8
