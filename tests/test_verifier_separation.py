"""P1-5: builder cannot write tests, verifier model != builder model, frozen tests detected, verdict from exit code."""
import sys
from pathlib import Path

import pytest

from hive.roles import RoleRegistry
from hive.test_freeze import changed, freeze, run_frozen

CONFIG = Path(__file__).resolve().parents[1] / 'configs' / 'roles.yaml'
PY = sys.executable


@pytest.fixture
def reg():
    return RoleRegistry.load(CONFIG)


def test_builder_cannot_write_tests_but_verifier_can_read(reg):
    for tool in ('write_file', 'edit_file'):
        assert not reg.check('builder', tool, 'tests/test_x.py')[0]
    assert reg.check('builder', 'write_file', 'src/hive/x.py')[0]
    assert reg.check('verifier', 'run_tests', 'tests/test_x.py')[0]


def test_same_model_builder_and_verifier_raises_either_order(reg):
    reg.assign('t1', 'b', 'builder', model='qwen3-coder')
    with pytest.raises(PermissionError):
        reg.assign('t1', 'v', 'verifier', model='Qwen3-Coder ')
    reg.assign('t1', 'v', 'verifier', model='gpt-oss-20b')
    reg.assign('t2', 'v', 'verifier', model='m')
    with pytest.raises(PermissionError):
        reg.assign('t2', 'b', 'builder', model='m')
    reg.assign('t3', 'a', 'builder')  # no model: old callers still work
    reg.assign('t3', 'b', 'verifier')
    with pytest.raises(ValueError):
        reg.assign('t4', 'a', 'builder', model='  ')


def _mk(tmp_path, body='def test_a():\n    assert True\n'):
    d = tmp_path / 'tests'
    d.mkdir()
    (d / 'test_a.py').write_text(body, encoding='utf-8', newline='\n')
    return d


def test_direct_disk_edit_detected_and_fails_run(tmp_path):
    d = _mk(tmp_path)
    m = freeze(d)
    (d / 'test_a.py').write_text('def test_a():\n    pass  # weakened\n', encoding='utf-8')
    (d / 'test_new.py').write_text('x = 1\n', encoding='utf-8')
    assert changed(d, m) == ['added:test_new.py', 'changed:test_a.py']
    (d / 'test_new.py').unlink()
    (d / 'test_a.py').unlink()
    assert changed(d, m) == ['removed:test_a.py']
    # the builder shells out and edits the test while the build/test command runs: run fails with the path listed
    d = tmp_path / 'tests'
    (d / 'test_a.py').write_text('x = 1\n', encoding='utf-8', newline='\n')
    cmd = [PY, '-c', f'open({str(d / "test_a.py")!r}, "w").write("tampered")']
    r = run_frozen(d, cmd)
    assert r['verdict'] == 'FAILED' and r['exit_code'] == 0 and r['tampered'] == ['changed:test_a.py']


def test_crlf_does_not_change_the_pin(tmp_path):
    d = _mk(tmp_path)
    m = freeze(d)
    (d / 'test_a.py').write_bytes(b'def test_a():\r\n    assert True\r\n')
    assert changed(d, m) == []


def test_verdict_follows_exit_code_not_text(tmp_path):
    d = _mk(tmp_path)
    ok = run_frozen(d, [PY, '-c', 'raise SystemExit(0)'])
    assert ok['verdict'] == 'PASS' and ok['exit_code'] == 0 and ok['tampered'] == []
    bad = run_frozen(d, [PY, '-c', 'print("ALL TESTS PASS"); raise SystemExit(3)'])
    assert bad['verdict'] == 'FAILED' and bad['exit_code'] == 3
    missing = run_frozen(d, [str(tmp_path / 'no-such-binary')])
    assert missing['verdict'] == 'FAILED'
