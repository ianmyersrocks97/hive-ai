import hashlib
import json
from pathlib import Path
import shutil
from datetime import datetime, timezone
import zipfile

from hive import work_orders as W, site_tools
from hive.storage import Store
from hive.supervisor import supervisor_status
from hive.source_workflow import _res_brief, list_jobs

repo = Path('C:/hive-work/cmp')
root = Path('C:/hive-work/demo/c5d')
dest = repo / 'docs/work-loop-20261203'
dest.mkdir(parents=True, exist_ok=True)
downloads = repo / 'build/work-loop-20261203/deliverables'
downloads.mkdir(parents=True, exist_ok=True)
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
s = Store(root)
jobs = []
for label, jid in [('coach-setup', 'wo-ddf09478cce9f9e2'), ('gala', 'wo-0e44258b7f959909')]:
    job = W.inspect(s, jid)
    assert job['state'] == 'VERIFIED' and job['cursor'] == 3
    assert job['usage']['model_calls'] == 0
    definition = s.read_artifact(job['definition_ref'])
    source = Path(definition['order']['input'])
    assert W.manifest(source) == definition['input_manifest']
    steps = []
    for step in job['steps']:
        path = Path(step['accepted'])
        assert W.manifest(path.parent) == step['output_manifest']
        last = step['attempts'][-1]
        packet = s.read_artifact(last['packet_ref'])['packet']
        if step['capability'].startswith('site.'):
            check = site_tools.observe(step['capability'], packet)
            assert check['ok'], check
        steps.append({'capability': step['capability'], 'attempts': [
            {'action': a['action'], 'state': a['state'], 'discrepancy': a['observation']['discrepancy'],
             'observation_sha256': a['observation_ref'].split('/')[-1].removesuffix('.json')}
            for a in step['attempts']], 'output_manifest': step['output_manifest']})
    audit = Path(job['steps'][0]['accepted'])
    shutil.copyfile(audit, dest / (label + '-audit.md'))
    shutil.copyfile(audit.with_suffix('.json'), dest / (label + '-audit.json'))
    audit_data = json.loads(audit.with_suffix('.json').read_text())
    goal = json.loads(Path(job['steps'][1]['accepted']).read_text())
    assert goal['state'] == 'VERIFIED' and goal['usage']['model_calls'] == 0
    canonical = next(a for a in goal['deliverable'] if a['name'] == 'converted.json')
    inventory = root / canonical['ref']
    assert sha(inventory) == canonical['sha256']
    rows = json.loads(inventory.read_text())
    assert {r['id']: r['bytes'] for r in rows} == {name: (source / name).stat().st_size for name in definition['input_manifest']}
    shutil.copyfile(inventory, dest / (label + '-inventory.json'))
    preview = Path(job['steps'][2]['accepted'])
    with zipfile.ZipFile(preview) as z:
        assert z.testzip() is None
        paths = set(z.namelist())
        expected = {n for n in definition['input_manifest'] if Path(n).suffix.lower() in site_tools.PUBLIC_EXTENSIONS}
        assert paths == expected
        assert all(z.read(n) == (source / n).read_bytes() for n in paths)
    download = downloads / ('MOM_' + label.replace('-', '_') + '_Preview_20261203.zip')
    shutil.copyfile(preview, download)
    jobs.append({'site': label, 'job_id': jid, 'state': job['state'], 'input': str(source),
                 'input_manifest_sha256': W._sha(definition['input_manifest']), 'input_files': len(rows),
                 'goal_worker_pid': goal['pid'], 'goal_plan': goal['plan'],
                 'usage': job['usage'], 'steps': steps,
                 'preview': {'filename': download.name, 'sha256': sha(download), 'bytes': download.stat().st_size, 'files': len(paths)},
                 'audit_reference_status_counts': {status: sum(r['status'] == status for r in audit_data['references'])
                                                   for status in sorted({r['status'] for r in audit_data['references']})}})
assert jobs[0]['goal_worker_pid'] == 30772
assert jobs[1]['goal_worker_pid'] == 30788
flow = W.workflows(s)['mom-site-preview']
assert flow['successful_inputs'] == 2 and flow['provenance'] == 'repeated-verified-sequence'
blocked = W.inspect(s, 'wo-6c29ad0ae4b1c515')
assert blocked['state'] == 'BLOCKED'
resources = _res_brief(root)
assert resources['remaining']['tokens_calibration'] == 3249
assert resources['remaining']['active_s'] == 374.521
assert not resources['live_leases'] and not resources['unknown_leases']
evidence = {'schema': 'hive-work-loop-acceptance-v1', 'recorded_at': datetime.now(timezone.utc).isoformat(),
            'checkout': str(repo), 'branch': 'build/prototype', 'store': str(root),
            'scope': 'Two real public MOM folders, local Windows scheduled processes; artifact and restart/reuse verification. No browser, physical phone, host reboot or model-learning claim.',
            'jobs': jobs, 'workflow': flow, 'metrics': W.metrics(s),
            'restart': {'scheduled_task': 'HIVE-supervisor-c5d', 'old_pid': 35848, 'first_job_pid': 30772, 'second_job_pid': 30788,
                        'same_store': True, 'current': supervisor_status(s)},
            'preserved_failure': {'job_id': blocked['job_id'], 'state': blocked['state'], 'reason': blocked['blocker'],
                                 'cause': 'compare public folder has no index.html; later jobs proceeded', 'cursor': blocked['cursor']},
            'existing_source_jobs': [{k: j[k] for k in ('job_id', 'state', 'outcome')} for j in list_jobs(root)],
            'resource_gate': resources,
            'limits': ['One level of CSS references only; no srcset, nested imports, generated URLs or visual acceptance.',
                       'Missing assets are audit findings; a ZIP matching the selected folder need not be a standalone offline site.',
                       'Trusted registry tools run with local user access; opaque adapter usage is unknown, including interruption.',
                       'Rule-based action selection and retained sequences; no new model weights or autonomous adapter authoring.']}
s.close()
(dest / 'acceptance.json').write_text(json.dumps(evidence, indent=2) + '\n', encoding='utf-8')
for name, source in [('checks.xml', repo / 'build/work-loop-20261203/checks-final.xml'),
                     ('e2e-report.json', repo / 'build/work-loop-20261203/e2e-final/report.json')]:
    shutil.copyfile(source, dest / name)
print(json.dumps({'verified_jobs': len(jobs), 'worker_pids': [j['goal_worker_pid'] for j in jobs], 'previews': [j['preview'] for j in jobs], 'model_calls': 0, 'destination': str(dest)}, indent=2))
