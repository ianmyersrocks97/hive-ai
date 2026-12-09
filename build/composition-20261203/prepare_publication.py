import hashlib
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET
import zipfile

repo = Path('C:/hive-work/cmp')
out = Path('C:/hive-work/publish-loop/hive')
build = repo / 'build/composition-20261203'
commit = '0c1dfbb2bfc9b15e79e1c46c6935912c4233cfcf'
snapshot = build / 'package/source-0c1dfbb'
source_zip = build / 'package/HIVE_Composition_Source_0c1dfbb.zip'
rel = 'implementation/composition-20261203'
dest = out / rel
dest.mkdir(parents=True, exist_ok=True)
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
def write(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n', encoding='utf-8', newline='\n')

manifest = json.loads((snapshot / 'SNAPSHOT_MANIFEST.json').read_text(encoding='utf-8'))
assert manifest['source_commit'] == commit and not manifest['tracked_dirty']
with zipfile.ZipFile(source_zip) as archive:
    assert set(archive.namelist()) == set(manifest['files']) | {'SNAPSHOT_MANIFEST.json'}
    for name, spec in manifest['files'].items():
        data = archive.read(name)
        assert len(data) == spec['bytes'] and hashlib.sha256(data).hexdigest() == spec['sha256']
        assert data == (snapshot / name).read_bytes()

for p in (repo / 'docs/composition-20261203').iterdir():
    if p.is_file():
        shutil.copyfile(p, dest / p.name)
for name in ('COMPOSITION_RUNBOOK.md', 'COMPOSITION_CHECKPOINT_2026-12-03.md',
             'HIVE_Compositional_Intelligence_Build_Path_2026-12-03.md'):
    shutil.copyfile(repo / 'docs' / name, dest / name)
shutil.copyfile(snapshot / 'SNAPSHOT_MANIFEST.json', dest / 'SOURCE_SNAPSHOT_MANIFEST.json')
shutil.copyfile(build / 'exported-checks.xml', dest / 'exported-checks.xml')
for p in dest.iterdir():
    if p.is_file():
        p.write_bytes(p.read_bytes().replace(b'\r\n', b'\n'))
shutil.copyfile(source_zip, out / 'downloads' / source_zip.name)

evidence = json.loads((dest / 'acceptance.json').read_text(encoding='utf-8'))
previews = []
for job in evidence['jobs']:
    for artifact in job.get('artifacts', []):
        if not artifact['filename'].endswith('.zip'):
            continue
        source = build / 'deliverables' / artifact['filename']
        filename = 'HIVE_Composition_' + job['label'].capitalize() + '_Preview_20261203.zip'
        shutil.copyfile(source, out / 'downloads' / filename)
        assert sha(source) == artifact['sha256']
        previews.append({**artifact, 'download': 'downloads/' + filename,
                         'label': job['label'], 'job_id': job['job_id']})

def checked(path):
    suite = ET.parse(path).getroot().find('testsuite')
    assert suite is not None and int(suite.get('errors')) == int(suite.get('failures')) == 0
    total, skipped = int(suite.get('tests')), int(suite.get('skipped'))
    return {'passed': total - skipped, 'skipped': skipped, 'failures': 0, 'seconds': float(suite.get('time'))}

publication = {
    'schema_version': 1, 'date': '2026-12-03', 'status': 'PARTIAL_COMPOSITION_BUILD',
    'source_commit': commit, 'branch': 'build/prototype', 'campaign_id': 'c5d-20261128',
    'runtime_version': 'compositional source checkpoint 0c1dfbb',
    'function_complete': False, 'integrated_release_complete': False,
    'research_task_complete': False, 'parameter_learning_gain_demonstrated': False,
    'procedural_improvement': 'Small original/changed-input comparison and later ordinary-request reuse verified; provisional; rollback tested.',
    'download': 'downloads/' + source_zip.name, 'download_sha256': sha(source_zip),
    'download_bytes': source_zip.stat().st_size,
    'source_snapshot_manifest': rel + '/SOURCE_SNAPSHOT_MANIFEST.json',
    'snapshot_file_count': len(manifest['files']),
    'package_scope': 'Clean tracked public source checkpoint. Private stores, keys, private holdouts and untracked history excluded. Local provider, training and pinned MOM worker assets are external dependencies. This does not replace the accepted runtime pointer.',
    'verification': {'final_focused': checked(dest / 'checks.xml'),
                     'exported_source': checked(dest / 'exported-checks.xml'),
                     'cli_e2e': '2 final journeys passed; Tester Army CLI engine; no browser trace claimed',
                     'real_work': {j['label']: j['state'] for j in evidence['jobs']},
                     'continuity': evidence['continuity'], 'obs': evidence['obs']['scope']},
    'runtime': evidence['runtime'], 'authorization': json.loads((dest / 'authorization.json').read_text(encoding='utf-8')),
    'previews': previews, 'unmet': evidence['limitations'],
    'next_action': evidence['next_action'],
    'files': {rel + '/' + p.name: sha(p) for p in sorted(dest.iterdir()) if p.is_file()}
}
write(out / 'implementation/composition-20261203-publication.json', publication)

body = (repo / 'docs/COMPOSITION_CHECKPOINT_2026-12-03.md').read_text(encoding='utf-8')
body = body.replace('(COMPOSITION_RUNBOOK.md)', '(/hive/' + rel + '/COMPOSITION_RUNBOOK.md)')
front = '''---
id: HIVE-COMPOSITION-BUILD-2026-12-03
schema_version: "1.0"
title: "Compositional build: verified work, retained recipes and remaining blockers"
date: 2026-12-03
status: "partial engineering checkpoint; research correction and training blocked"
project: HIVE
artifact_type: evidence_report
---

'''
links = '\n## Source and evidence\n\n'
links += f'Source commit: `{commit}`. The exported source passed {publication["verification"]["exported_source"]["passed"]} focused checks.\n\n'
links += f'- [Source snapshot](/hive/downloads/{source_zip.name}) ({source_zip.stat().st_size:,} bytes; SHA-256 `{sha(source_zip)}`).\n'
links += '- [Publication manifest](/hive/implementation/composition-20261203-publication.json).\n'
links += f'- [Acceptance evidence](/hive/{rel}/acceptance.json), [resource ledger](/hive/{rel}/resources.json), [consolidation evidence](/hive/{rel}/consolidation.json).\n'
links += f'- [Final regression report](/hive/{rel}/checks.xml), [exported-source checks](/hive/{rel}/exported-checks.xml), [CLI journeys](/hive/{rel}/e2e-report.json).\n'
links += f'- [Build brief](/hive/{rel}/HIVE_Compositional_Intelligence_Build_Path_2026-12-03.md), [operator runbook](/hive/{rel}/COMPOSITION_RUNBOOK.md).\n'
for p in previews:
    links += f'- [{p["label"].capitalize()} preview ZIP](/hive/{p["download"]}) and [audit](/hive/{rel}/{p["label"]}-audit.md).\n'
note = out / 'updates/HIVE_Compositional_Build_2026-12-03.md'
note.write_text(front + body + links, encoding='utf-8', newline='\n')
index = json.loads((out / 'updates/index.json').read_text(encoding='utf-8'))
entry = {'id': 'COMPOSITION', 'source_id': 'HIVE-COMPOSITION-BUILD-2026-12-03',
         'path': note.relative_to(out).as_posix(), 'title': 'Compositional build: verified work, retained recipes and remaining blockers',
         'type': 'framework', 'status': 'measured', 'evidence_status': 'measured_engineering_result',
         'implementation_status': 'partial', 'date': '2026-12-03',
         'citation_label': 'HIVE compositional checkpoint 0c1dfbb (3 December 2026)', 'sha256': sha(note),
         'tags': ['hive', 'composition', 'procedure-learning', 'evidence', 'resource-governance']}
index['entries'] = [e for e in index['entries'] if e['id'] != 'COMPOSITION'] + [entry]
index['edges'] = [e for e in index['edges'] if e.get('target') != 'COMPOSITION'] + [
    {'source': 'STATUS', 'target': 'COMPOSITION', 'relation': 'related_to'},
    {'source': 'WORKLOOP', 'target': 'COMPOSITION', 'relation': 'related_to'}]
(out / 'updates/index.json').write_text(json.dumps(index, indent=1, ensure_ascii=False) + '\n', encoding='utf-8', newline='\n')
status = json.loads((out / 'CURRENT_STATUS.json').read_text(encoding='utf-8'))
status['as_of'] = '2026-12-03'
status['latest_engineering_checkpoint'] = {
    'note_id': 'COMPOSITION', 'title': 'Compositional build 0c1dfbb: verified work and retained recipes (partial)',
    'status': publication['status'],
    'summary': '3 Dec: resident-model Coach and Gala work verified; checkpoint/restart, bounded recipe comparison, later reuse and rollback passed. Research fetched real evidence but its correction exhausted the available reservation balance; adapter prerequisites remain queued. 149 regression tests passed, 1 optional skip. 22,960/24,000 local runtime tokens; $0 additional paid API spend. Integrated release incomplete.',
    'publication_manifest': 'implementation/composition-20261203-publication.json'}
write(out / 'CURRENT_STATUS.json', status)
print(json.dumps({'source_files': len(manifest['files']), 'source_sha256': publication['download_sha256'],
                  'source_bytes': publication['download_bytes'], 'verification': publication['verification']['exported_source'],
                  'published_evidence_files': len(publication['files'])}, indent=2))
