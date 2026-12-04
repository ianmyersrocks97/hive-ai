"""Byte-level delivery checks under an intentionally hostile Git default."""
import subprocess

import pytest
from hive import source_workflow as SW
from hive.storage import Store


@pytest.mark.parametrize('newline', [b'\n', b'\r\n'])
def test_delivery_and_rollback_preserve_bytes_with_autocrlf_true(tmp_path, monkeypatch, newline):
    cfg = tmp_path / 'global.gitconfig'
    cfg.write_text('[core]\n\tautocrlf = true\n', encoding='utf-8')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(cfg))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    job = tmp_path / 'job'
    for name in ('orig', 'work'):
        (job / name).mkdir(parents=True)
    before = newline.join([b'first', b'old', b'last', b''])
    after = newline.join([b'first', b'new', b'last', b''])
    (job / 'orig' / 'item.txt').write_bytes(before)
    (job / 'work' / 'item.txt').write_bytes(after)
    store = Store(tmp_path / 'store')
    try:
        jid = 'job-test'
        store.set(SW.JOB + jid, {'usage': {}, 'steps': {
            'behavior': {'receipt': {'changed_files': ['item.txt']}},
            'check#1': {'state': 'DONE', 'receipt': {'checks': []}}}})
        result = SW._deliver(store, jid, {'objective': 'edit', 'repository': {'path': 'local'}, 'artifacts': {}}, job,
                             {'revision': 'revision', 'tree': 'tree'})
        evidence = store.read_artifact(result['evidence_ref'])
        assert evidence['patch_applies_to_pristine'] and evidence['rollback_restores_original']
        assert (job / 'deliver' / 'final' / 'item.txt').read_bytes() == after
        readme = (job / 'deliver' / 'README.md').read_text(encoding='utf-8')
        assert 'git -c core.autocrlf=false apply change.patch' in readme
        verify = tmp_path / 'verify-manual'
        verify.mkdir()
        (verify / 'item.txt').write_bytes(before)
        for name, expected in [('change.patch', after), ('rollback.patch', before)]:
            subprocess.run(['git', '-c', 'core.autocrlf=false', 'apply', str(job / 'deliver' / name)],
                           cwd=verify, check=True, capture_output=True)
            assert (verify / 'item.txt').read_bytes() == expected
    finally:
        store.close()
