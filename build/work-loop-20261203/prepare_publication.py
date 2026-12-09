import hashlib
import json
from pathlib import Path
import shutil
import zipfile

repo = Path('C:/hive-work/cmp')
out = Path('C:/hive-work/publish-loop/hive')
rel = 'implementation/work-loop-20261203'
dest = out / rel
dest.mkdir(parents=True, exist_ok=True)
build = repo / 'build/work-loop-20261203'
package = build / 'package'
snapshot = package / 'source-afab2e6'
source_zip = package / 'HIVE_Work_Loop_Source_afab2e6.zip'
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
manifest = json.loads((snapshot / 'SNAPSHOT_MANIFEST.json').read_text())
assert not manifest['tracked_dirty']
assert manifest['source_commit'] == 'afab2e6b26264c77b1523a9ba6b08600a0f718b7'
with zipfile.ZipFile(source_zip) as archive:
    assert set(archive.namelist()) == set(manifest['files']) | {'SNAPSHOT_MANIFEST.json'}
    for name, spec in manifest['files'].items():
        data = archive.read(name)
        assert len(data) == spec['bytes'] and hashlib.sha256(data).hexdigest() == spec['sha256']
        assert data == (snapshot / name).read_bytes()
for p in (repo / 'docs/work-loop-20261203').iterdir():
    if p.is_file():
        shutil.copyfile(p, dest / p.name)
shutil.copyfile(repo / 'docs/WORK_ORDER_RUNBOOK.md', dest / 'WORK_ORDER_RUNBOOK.md')
shutil.copyfile(snapshot / 'SNAPSHOT_MANIFEST.json', dest / 'SOURCE_SNAPSHOT_MANIFEST.json')
shutil.copyfile(build / 'exported-checks.xml', dest / 'exported-checks.xml')
for p in dest.iterdir():
    if p.is_file():
        # The website commits text with LF. Hash the bytes Git will publish.
        p.write_bytes(p.read_bytes().replace(b'\r\n', b'\n'))
for p in [source_zip, *sorted((build / 'deliverables').glob('*.zip'))]:
    shutil.copyfile(p, out / 'downloads' / p.name)
evidence = json.loads((dest / 'acceptance.json').read_text())
publication = {
    'schema_version': 1, 'date': '2026-12-03', 'status': 'OBSERVED_WORK_LOOP_AND_RESTART_REUSE_VERIFIED',
    'source_commit': manifest['source_commit'], 'branch': 'build/prototype',
    'campaign_id': 'c5d-20261128', 'runtime_version': 'work-loop source checkpoint afab2e6',
    'function_complete': False, 'handoff_next_build_accepted': True, 'task_accepted': True,
    'learning_gain_demonstrated': False, 'parameter_learning_gain_demonstrated': False,
    'download': 'downloads/' + source_zip.name, 'download_sha256': sha(source_zip), 'download_bytes': source_zip.stat().st_size,
    'source_snapshot_manifest': rel + '/SOURCE_SNAPSHOT_MANIFEST.json', 'snapshot_file_count': len(manifest['files']),
    'package_scope': 'Clean tracked public source checkpoint. Established allowlist excludes private stores, keys, holdouts and some historical laboratory assets. Not a replacement general runtime release.',
    'verification': {'prior_focused_regression': '85 passed before final focused fixes; overlapping count',
                     'final_focused': '20 passed', 'exported_source': '20 passed', 'cli_e2e': '2 passed; Tester Army 0.21.1; zero model calls',
                     'real_jobs': [j['job_id'] for j in evidence['jobs']], 'scheduled_restart_reuse': True,
                     'host_reboot': False, 'browser_visual': False, 'model_improvement_evaluation': 'NOT_PERFORMED'},
    'new_runtime_model_calls': 0, 'processed_model_tokens': 0, 'accepted_per_10000_tokens': None,
    'resources': evidence['resource_gate'],
    'cost_scope': 'Runtime model calls and tokens zero. Coding/review/invoice service costs unknown. No resource grant or paid runtime dispatch.',
    'previews': [{**j['preview'], 'download': 'downloads/' + j['preview']['filename'], 'job_id': j['job_id']} for j in evidence['jobs']],
    'unmet': evidence['limits'],
    'files': {rel + '/' + p.name: sha(p) for p in sorted(dest.iterdir()) if p.is_file()}
}
(out / 'implementation/work-loop-20261203-publication.json').write_text(json.dumps(publication, indent=2) + '\n', encoding='utf-8', newline='\n')
index = json.loads((out / 'updates/index.json').read_text())
note = out / 'updates/HIVE_Observed_Work_Loop_2026-12-03.md'
entry = {'id': 'WORKLOOP', 'source_id': 'HIVE-OBSERVED-WORK-LOOP-2026-12-03',
         'path': str(note.relative_to(out)).replace('\\', '/'), 'title': 'Observed work loop: real MOM delivery and reuse after restart',
         'type': 'framework', 'status': 'measured', 'evidence_status': 'measured_engineering_result', 'implementation_status': 'partial',
         'date': '2026-12-03', 'citation_label': 'HIVE observed work loop (3 December 2026)', 'sha256': sha(note),
         'tags': ['hive', 'work-orders', 'prototype', 'evidence', 'workflow-reuse']}
index['entries'] = [e for e in index['entries'] if e['id'] != 'WORKLOOP'] + [entry]
index['edges'] = [e for e in index['edges'] if e.get('target') != 'WORKLOOP'] + [
    {'source': 'STATUS', 'target': 'WORKLOOP', 'relation': 'related_to'},
    {'source': 'FUNCTIONFIRST2', 'target': 'WORKLOOP', 'relation': 'related_to'}]
(out / 'updates/index.json').write_text(json.dumps(index, indent=1, ensure_ascii=False) + '\n', encoding='utf-8', newline='\n')
status = json.loads((out / 'CURRENT_STATUS.json').read_text())
status['as_of'] = '2026-12-03'
status['latest_engineering_checkpoint'] = {
    'note_id': 'WORKLOOP', 'title': 'Observed work loop afab2e6: real MOM delivery and restart reuse',
    'status': publication['status'],
    'summary': '3 Dec: ordered tool jobs integrated with the existing Store and supervisor. Two real MOM folders produced verified audits, admitted inventories and byte-faithful ZIPs; second site reused the successful route after scheduled restart. Zero runtime model calls; source checkpoint and scoped evidence, no model-learning gain claim.',
    'publication_manifest': 'implementation/work-loop-20261203-publication.json'}
(out / 'CURRENT_STATUS.json').write_text(json.dumps(status, indent=2, ensure_ascii=False) + '\n', encoding='utf-8', newline='\n')
print(json.dumps({'source_files': len(manifest['files']), 'publication_files': len(publication['files']), 'source_sha256': publication['download_sha256']}, indent=2))
