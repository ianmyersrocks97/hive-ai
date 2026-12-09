"""Admitted fixture check for the upstream watch's canonical dedup and refusal."""
import importlib.util
import json
from pathlib import Path
import sys

from hive.storage import Store
from hive.executable_skills import ReadOnlyStore
from hive import research_tools as RT, memory_store as M

entry = Path(__file__).with_name('p11-upstream-watch.py')
spec = importlib.util.spec_from_file_location('p11_watch', entry)
watch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(watch)
root = Path(sys.argv[1])
root.mkdir(parents=True, exist_ok=True)
source = root / 'source.txt'
source.write_text(watch.ASSERTION + '\n', encoding='utf-8')
fetched = RT.read_source('source.txt', str(root), 'strict_adapter_check')
release = {'id': 1, 'published_at': 'fixture'}
installed = {'training_env': {'packages': {'peft': 'fixture'}}, 'peft_source_sha256': 'a' * 64,
             'hive_engine_sha256': 'b' * 64, 'loader_parameters': {'from_pretrained': ['model'], 'load_adapter': ['model']}}
s = Store(root / 'store')
try:
    first = watch.record(s, fetched, release, installed)
    second = watch.record(s, dict(fetched, retrieved_at='2026-12-06T00:00:01+00:00'), release, installed)
    assert not first['duplicate_action'] and second['duplicate_action']
    assert first['action_ref'] == second['action_ref'] and second['action_count'] == 1
    assert second['observation_count'] == 2 and first['claim'] == second['claim']
    assert s.read_artifact(first['claim']['current_ref'])['status'] == 'source_supported'
    before = s.get(watch.KEY)
    try:
        watch.record(s, fetched, release, dict(installed, loader_parameters={'load_adapter': ['strict_adapter_check']}))
        raise AssertionError('stale local interface accepted')
    except ValueError:
        pass
    assert s.get(watch.KEY) == before
    source.write_text('Unrelated cosmetic change.\n', encoding='utf-8')
    unrelated = RT.read_source('source.txt', str(root), 'strict_adapter_check')
    try:
        watch.record(s, unrelated, release, installed)
        raise AssertionError('unsupported claim accepted')
    except ValueError:
        pass
    assert s.get(watch.KEY) == before
    third = watch.record(s, fetched, release, dict(installed, hive_engine_sha256='c' * 64))
    assert not third['duplicate_action'] and third['key'] == first['key'] and third['action_count'] == 2
    assert s.get(watch.KEY)['actions'][0] == first['action_ref']
finally:
    s.close()
r = ReadOnlyStore(root / 'store')
try:
    kept = r.get(watch.KEY)
    for ref in kept['actions'] + kept['observations']:
        r.read_artifact(ref)
    assert r.get(M.CLAIMS)[watch.CLAIM]['versions'][0] == first['claim']['current_ref']
finally:
    r.close()
result = {'status': 'PASS', 'checks': ['repeated-fetch dedup', 'claim support', 'changed interface refusal',
                                   'unsupported upstream refusal', 'same gap successor retention', 'read-only artifact readback'],
          'real_network': False, 'real_model': False}
(root / 'result.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
print(json.dumps(result))
