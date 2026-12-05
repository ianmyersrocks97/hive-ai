"""Prepare an explicit, scoped local evidence path list and content manifest; no Git mutation."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
ROOT = HERE.parent
allowed = {'.json', '.jsonl', '.md', '.xml', '.log', '.txt', '.py', '.ps1', '.cmd', '.mjs', '.patch', '.csv'}
excluded_parts = {'__pycache__', '.git', 'source-jobs', 'snapshots', 'work', 'staging', 'store', 'output', 'node_modules'}
generated_names = {'evidence-packet-manifest.json', 'evidence-packet-paths.txt', 'evidence-packet-git-result.json'}
source = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=REPO, text=True).strip()
assert source == 'f541db43b2422a005de516599699081af8d9ab01'
assert not subprocess.check_output(['git','diff','--cached','--name-only'], cwd=REPO).strip(), 'preexisting index entries; inspect before staging'
selected = [x for x in HERE.rglob('*') if x.is_file() and x.suffix.lower() in allowed
            and x.name not in generated_names
            and not any(part in excluded_parts for part in x.relative_to(HERE).parts[:-1])]
selected.extend(ROOT / x for x in ('ENGINE_BUILD_RESULT.md', 'HIVE_PRESSURE_TEST_RESULTS.md',
    'HIVE_LEARNING_AND_MODEL_LIFECYCLE.md', 'HIVE_RESUME_HANDOFF.md',
    'independent-blender-regression.md', 'independent-ornith-source.md', 'source-delivery-review.md', '.gitattributes'))
selected = sorted(set(selected))
assert all(x.is_file() and x.resolve().is_relative_to(ROOT.resolve()) for x in selected)
now = datetime.now(timezone.utc)
manifest = {'packaged_at':now.isoformat(), 'engineering_started_about':'2026-12-04T20:47:00+00:00',
    'engineering_elapsed_approx_minutes':round((now-datetime(2026,12,4,20,47,tzinfo=timezone.utc)).total_seconds()/60,2),
    'repo':str(REPO), 'source_revision':source,
    'scope':'Private local campaign report/evidence commit only; no push/deploy. Raw goals, paths and job IDs remain private.',
    'excluded_but_retained_locally':'Canonical runtime database/artifacts, source snapshots, binary accepted artifacts, source-job working trees/tars, isolated pytest fixtures and unrelated prior untracked files are not staged by this path list. Nothing is deleted.',
    'files':[{'path':x.relative_to(REPO).as_posix(), 'bytes':x.stat().st_size,
              'sha256':hashlib.sha256(x.read_bytes()).hexdigest()} for x in selected]}
manifest['file_count'] = len(manifest['files'])
manifest['bytes'] = sum(x['bytes'] for x in manifest['files'])
out = HERE / 'evidence-packet-manifest.json'
out.write_text(json.dumps(manifest, indent=2), encoding='utf-8')
paths = [x.relative_to(REPO).as_posix() for x in selected] + [out.relative_to(REPO).as_posix(),
    (HERE/'evidence-packet-paths.txt').relative_to(REPO).as_posix()]
(HERE/'evidence-packet-paths.txt').write_text('\n'.join(paths)+'\n',encoding='utf-8')
print(json.dumps({k:v for k,v in manifest.items() if k != 'files'}))
