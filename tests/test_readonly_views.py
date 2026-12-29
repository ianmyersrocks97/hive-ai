"""The two read-only store views must read artifacts like Store does, and write nothing."""
import hashlib

import pytest

from hive.executable_skills import ReadOnlyStore
from hive.selection_pipeline import open_readonly
from hive.storage import Store

VIEWS = [ReadOnlyStore, open_readonly]


def tree(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None for p in sorted(root.rglob("*"))}


@pytest.fixture
def stored(tmp_path):
    s = Store(tmp_path / "store")
    ref = s.put_artifact({"n": 1})
    s.db.close()
    return tmp_path / "store", ref


@pytest.mark.parametrize("view", VIEWS)
def test_a_view_reads_an_artifact_and_changes_nothing(stored, view):
    root, ref = stored
    before = tree(root)
    s = view(root)
    try: assert s.read_artifact(ref) == {"n": 1}
    finally: s.db.close()
    assert tree(root) == before


def test_the_snapshot_cannot_add_or_delete_an_artifact_in_the_source(stored):
    root, ref = stored
    before = tree(root)
    s = open_readonly(root)
    try:
        with pytest.raises(PermissionError): s.put_artifact({"new": 1})
        with pytest.raises(PermissionError): s.unlink_artifact(ref)
    finally: s.close()
    assert tree(root) == before


@pytest.mark.parametrize("view", VIEWS)
def test_a_view_refuses_a_tampered_artifact(stored, view):
    root, ref = stored
    path = root / ref
    path.write_bytes(path.read_bytes().replace(b"1", b"2"))
    s = view(root)
    try:
        with pytest.raises(ValueError): s.read_artifact(ref)
    finally: s.db.close()


@pytest.mark.parametrize("view", VIEWS)
def test_a_view_of_an_encrypted_store_says_so_and_changes_nothing(stored, view):
    root, _ = stored
    (root / "vault.meta.json").write_text("{}", encoding="utf-8")
    before = tree(root)
    with pytest.raises(PermissionError): view(root)
    assert tree(root) == before


@pytest.mark.parametrize("view", VIEWS)
def test_a_view_leaves_no_transaction_open(stored, view):
    # RunStates.resume (learning status) opens its own; inside one already open it raises
    s = view(stored[0])
    try: assert not s.db.in_transaction
    finally: s.db.close()
