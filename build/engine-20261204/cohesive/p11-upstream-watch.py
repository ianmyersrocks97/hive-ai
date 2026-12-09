"""One operator-invoked upstream watch, using existing fetched claims and Store.

No scheduler, install, training, selection, or activation authority. Repeated
observations coalesce into one actionable compatibility gap.
"""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import time
import urllib.request

from hive import adapter_runtime as AR, disk_admission as DA
from hive import memory_store as M, operator_runtime as O, research_tools as RT
from hive.executable_skills import ReadOnlyStore
from hive.storage import Store, _start_token

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
CANON = Path('C:/hive-work/demo/c5d')
PEFT = Path('D:/envs/soup-p02-gpu/Lib/site-packages/peft/peft_model.py')
SOURCE = 'https://raw.githubusercontent.com/huggingface/peft/v0.22.0/src/peft/peft_model.py'
RELEASE = 'https://api.github.com/repos/huggingface/peft/releases/tags/v0.22.0'
KEY = 'maintenance/upstream/peft-adapter-key-compatibility'
CLAIM = 'p11-peft-strict-adapter-check'
ASSERTION = 'strict_adapter_check (`Literal["warn", "error", "ignore"]`, *optional*, defaults to `"warn"`):'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def hold():
    s = ReadOnlyStore(CANON)
    try:
        h = s.get(DA.REC + 'dk-bb2e4055a3ec')
        assert h and h['state'] == 'RESERVED' and _start_token(h['pid']) == h['token'], 'live root report admission required'
    finally:
        s.close()


def release_metadata():
    RT._public_url(RELEASE)
    request = urllib.request.Request(RELEASE, headers={'User-Agent': 'HIVE-upstream-watch/1', 'Accept': 'application/vnd.github+json'})
    with urllib.request.build_opener(RT._Redirect()).open(request, timeout=15) as r:
        raw = r.read(RT.MAX_SOURCE_BYTES + 1)
    if len(raw) > RT.MAX_SOURCE_BYTES:
        raise ValueError('release metadata exceeds existing source-reader bound')
    data = json.loads(raw)
    if data.get('tag_name') != 'v0.22.0' or data.get('html_url') != 'https://github.com/huggingface/peft/releases/tag/v0.22.0' or data.get('draft') or data.get('prerelease'):
        raise ValueError('unexpected release identity')
    return {'retrieved_at': time.time(), 'raw_sha256': hashlib.sha256(raw).hexdigest(), 'source': RELEASE,
            'id': data['id'], 'tag': data['tag_name'], 'published_at': data['published_at'], 'created_at': data['created_at'],
            'url': data['html_url'], 'raw': data}


def local_identity():
    ident = AR.run_identity()
    if ident.get('error'):
        raise ValueError(ident['error'])
    tree = ast.parse(PEFT.read_bytes())
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'PeftModel')
    methods = {n.name: [a.arg for a in n.args.posonlyargs + n.args.args + n.args.kwonlyargs]
               for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in ('from_pretrained', 'load_adapter')}
    if len(methods) != 2:
        raise ValueError('installed PEFT loader methods not found')
    return {'training_env': ident, 'peft_source': str(PEFT), 'peft_source_sha256': sha(PEFT), 'loader_parameters': methods,
            'hive_engine_path': str(ROOT / 'src/hive/adapter_runtime.py'), 'hive_engine_sha256': sha(ROOT / 'src/hive/adapter_runtime.py'),
            'locally_exercised': {'record': str(OUT / 'p09-adapter-gated-run003-root-readback.json'),
                                 'sha256': sha(OUT / 'p09-adapter-gated-run003-root-readback.json'),
                                 'scope': 'controlled fixture train/export/gated serving, isolation and restore',
                                 'strict_missing_or_unexpected_key_refusal': 'NOT_EXERCISED'}}


def record(s, fetched, release, installed):
    normalized = RT.normalize_evidence(fetched)
    passage = next((p for p in normalized['supporting_passages'] if ASSERTION in p['passage']), None)
    if passage is None:
        raise ValueError('watched upstream claim no longer has the expected source support')
    if any('strict_adapter_check' in args for args in installed['loader_parameters'].values()):
        raise ValueError('installed interface changed; re-diagnose rather than repeat stale gap')
    basis = {'source_raw_sha256': normalized['raw_sha256'], 'source_rendered_sha256': normalized['rendered_sha256'],
             'release_id': release['id'], 'published_at': release['published_at'], 'installed_peft_sha256': installed['peft_source_sha256'],
             'installed_environment': installed['training_env'], 'hive_engine_sha256': installed['hive_engine_sha256']}
    digest = M._sha(basis)
    with O._txn(s):
        previous = s.get(KEY) or {}
        observation = s.put_artifact({'kind': 'upstream_observation', 'observed_at': time.time(), 'source': normalized,
                                      'release': release, 'installed': installed, 'automatic_upgrade': False})
        duplicate = previous.get('basis_sha256') == digest
        if duplicate:
            head = previous['claim']
            action_ref = previous['action_ref']
        else:
            source_ref = s.put_artifact(normalized)
            old_claim = s.get(M.CLAIMS, {}).get(CLAIM)
            head = M.claim_version(s, assertion=ASSERTION, basis='extract',
                                   supports=[{'evidence_ref': source_ref, 'passage_id': passage['passage_id']}],
                                   evidence_by_ref={source_ref: normalized}, claim_id=CLAIM,
                                   expected_version=(old_claim or {}).get('version', 0),
                                   applicability={'family': 'peft-adapter-serving', 'scope': 'upstream API claim only'},
                                   origin={'family': 'peft-adapter-serving', 'watch': KEY}, in_txn=True)
            action_ref = s.put_artifact({'kind': 'upstream_actionable_gap', 'id': KEY, 'basis_sha256': digest,
                'status': 'QUALIFICATION_REQUIRED', 'claim_ref': head['current_ref'], 'observation_ref': observation,
                'named_gap': 'HIVE validates adapter file identity but has no independently exercised fail-closed proof for missing or unexpected adapter tensor keys.',
                'next_action': 'Freeze and execute valid, missing-key, unexpected-key and incompatible-target adapter-load cases against the installed path; then choose an explicit key check or separately qualified PEFT upgrade.',
                'acceptance': ['Valid installed adapter retains exact served behavior', 'Missing or unexpected tensor keys refuse before generation',
                               'Incompatible target refuses without corrupting base state', 'Base recovery and existing request bindings remain intact'],
                'installed': installed, 'upstream_publish_time': release['published_at'], 'retrieval_time': normalized['retrieved_at'],
                'upstream_capability_locally_verified': False, 'automatic_upgrade': False,
                'no_selection_or_activation': True})
        value = {'basis_sha256': digest, 'claim': head, 'action_ref': action_ref,
                 'actions': previous.get('actions', []) + ([] if duplicate else [action_ref]),
                 'observations': previous.get('observations', []) + [observation]}
        s.set(KEY, value)
    return {'key': KEY, 'duplicate_action': duplicate, 'action_ref': action_ref, 'action_count': len(value['actions']),
            'observation_ref': observation, 'observation_count': len(value['observations']), 'claim': head}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--replay', type=Path, help='Replay a retained observation without network or native identity reads')
    args = parser.parse_args()
    hold()
    if args.replay:
        old = json.loads(args.replay.read_bytes())
        fetched, release, installed = old['inputs']['source'], old['inputs']['release'], old['inputs']['installed']
        if sha(installed['peft_source']) != installed['peft_source_sha256'] or sha(installed['hive_engine_path']) != installed['hive_engine_sha256']:
            raise ValueError('replay installed bytes changed')
    else:
        fetched = RT.read_source(SOURCE, str(ROOT), 'strict_adapter_check missing unexpected keys error')
        release, installed = release_metadata(), local_identity()
    hold()
    s = Store(CANON)
    try:
        result = record(s, fetched, release, installed)
    finally:
        s.close()
    report = {'kind': 'p11-upstream-watch-observation', 'inputs': {'source': fetched, 'release': release, 'installed': installed},
              'result': result, 'mode': 'replay' if args.replay else 'fresh_retrieval', 'automatic_schedule': False,
              'native_model_calls': 0, 'extra_provider_spend_usd': 0, 'usage_native_tokens': None}
    path = OUT / ('p11-upstream-observation-' + str(time.time_ns()) + '.json')
    hold()
    with path.open('x', encoding='utf-8') as f:
        json.dump(report, f, indent=2)
    print(json.dumps({'report': str(path), **result}))


if __name__ == '__main__':
    main()
