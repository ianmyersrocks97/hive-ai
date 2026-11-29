"""B2 item 3: the demo script used to rmtree ANY store path given on the command line (and reset budgets). It must now refuse populated or campaign paths and delete nothing."""
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "learning_demo.py"


def load():
    spec = importlib.util.spec_from_file_location("learning_demo_under_test", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_script_contains_no_recursive_delete_at_all():
    src = SCRIPT.read_text(encoding="utf-8")
    assert "rmtree" not in src and "shutil" not in src


def test_a_populated_directory_is_refused_and_left_untouched(tmp_path):
    m = load()
    victim = tmp_path / "my-fixture-looking-store"
    victim.mkdir()
    keep = victim / "hive.sqlite3"
    keep.write_text("precious campaign state")
    with pytest.raises(SystemExit, match="not empty"):
        m.pick_store(str(victim))
    assert keep.read_text() == "precious campaign state"


def test_a_name_without_fixture_is_refused_even_when_empty(tmp_path):
    m = load()
    with pytest.raises(SystemExit, match="fixture"):
        m.pick_store(str(tmp_path / "c5d"))


def test_the_canonical_campaign_store_is_refused(tmp_path, monkeypatch):
    m = load()
    canon = tmp_path / "campaign-fixture-name"
    monkeypatch.setattr(m.RL, "canonical_root", lambda: canon)
    with pytest.raises(SystemExit, match="canonical"):
        m.pick_store(str(canon))
    with pytest.raises(SystemExit, match="canonical"):
        m.pick_store(str(canon / "nested-fixture"))


def test_a_new_path_gets_a_marker_and_default_names_are_unique(tmp_path, monkeypatch):
    m = load()
    s = m.pick_store(str(tmp_path / "demo-fixture-1"))
    assert (s / "FIXTURE_STORE.marker").is_file()
    monkeypatch.setattr(m, "DEMO_BASE", tmp_path / "base")
    a, b = m.pick_store(None), m.pick_store(None)
    assert a != b and "fixture" in a.name and a.parent == tmp_path / "base"


def test_the_demo_forces_fixture_accounting_so_no_live_lease_is_possible():
    p = subprocess.run([sys.executable, "-I", "-c", "import sys, os; sys.argv=['x']; sys.path.insert(0, r'%s'); import importlib.util as u; s=u.spec_from_file_location('d', r'%s'); m=u.module_from_spec(s); s.loader.exec_module(m); print(os.environ.get('HIVE_RESOURCE_FIXTURE'), m.ES.LOCAL_STUB_ENDPOINT)" % (ROOT / "src", SCRIPT)],
                       capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert p.stdout.split() == ["1", "None"]
