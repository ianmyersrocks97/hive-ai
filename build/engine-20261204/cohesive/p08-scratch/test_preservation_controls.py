import copy
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest
from hive.memory_store import _sha

spec = importlib.util.spec_from_file_location('p08_audit', Path(__file__).parents[1] / 'p08-audit.py')
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def sample():
    artifacts = {}
    contract = {'procedure_id': 'pr-known', 'family': 'family', 'actions': ['audit'], 'recipe_ref': 'local'}
    def put(value):
        raw = json.dumps(value, sort_keys=True).encode()
        ref = 'artifacts/' + hashlib.sha256(raw).hexdigest() + '.json'
        artifacts[ref] = raw
        return ref
    def read(ref):
        raw = artifacts[ref]
        if hashlib.sha256(raw).hexdigest() != Path(ref).stem:
            raise ValueError('tampered')
        return json.loads(raw)
    version = dict(contract, schema='procedure', version=2, parent='retained-parent', status='checked',
                   source_episode='episode-old', source_job='old-job', check_refs=['old-check'], at=1)
    ref = put(version)
    head = dict(procedure_id='pr-known', family='family', actions=['audit'], status='checked', version=2,
                current_ref=ref, content_sha256=_sha(contract), versions=[ref],
                applications=[{'job_id': 'old-job', 'version': 2, 'check_refs': ['old-check']}])
    old = {'pr-known': head}
    next_contract = dict(contract, recipe_ref='replay')
    next_version = dict(version, **next_contract)
    next_version.update(version=3, parent=ref, source_job='fresh-job', source_episode='episode-new', check_refs=['fresh-check'])
    next_ref = put(next_version)
    new = copy.deepcopy(old)
    new['pr-known'].update(version=3, current_ref=next_ref, content_sha256=_sha(next_contract),
                          versions=[ref, next_ref], applications=head['applications'] + [
                              {'job_id': 'fresh-job', 'version': 3, 'check_refs': ['fresh-check']}])
    return old, new, artifacts, read, put


def test_exact_history_and_known_fresh_advance():
    old, new, _, read, _ = sample()
    assert audit.procedure_history_retained(old, old, read, set())[0]
    ok, details = audit.procedure_history_retained(old, new, read, {'fresh-job'})
    assert ok and details['pr-known']['old_applications_exact_prefix']
    assert details['pr-known']['old_head'] != details['pr-known']['current_head']


@pytest.mark.parametrize('field', ['applications', 'versions'])
def test_old_record_edits_refused(field):
    old, new, _, read, _ = sample()
    new['pr-known'][field][0] = 'changed'
    assert not audit.procedure_history_retained(old, new, read, {'fresh-job'})[0]


def test_unregistered_job_refused():
    old, new, _, read, _ = sample()
    assert not audit.procedure_history_retained(old, new, read, set())[0]


def test_reparented_version_refused():
    old, new, _, read, put = sample()
    head = new['pr-known']
    version = read(head['current_ref'])
    version['parent'] = 'foreign'
    head['current_ref'] = head['versions'][-1] = put(version)
    assert not audit.procedure_history_retained(old, new, read, {'fresh-job'})[0]


def test_wrong_contract_digest_refused():
    old, new, _, read, _ = sample()
    new['pr-known']['content_sha256'] = '0' * 64
    assert not audit.procedure_history_retained(old, new, read, {'fresh-job'})[0]


def test_original_artifact_tamper_refused():
    old, new, artifacts, read, _ = sample()
    artifacts[old['pr-known']['current_ref']] += b' '
    assert not audit.procedure_history_retained(old, new, read, {'fresh-job'})[0]
