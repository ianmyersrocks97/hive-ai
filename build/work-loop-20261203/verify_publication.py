import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import urllib.request

ap = argparse.ArgumentParser()
ap.add_argument('--live', action='store_true')
ap.add_argument('--committed', action='store_true')
args = ap.parse_args()
repo = Path('C:/hive-work/publish-loop')
root = repo / 'hive'
manifest_path = 'implementation/work-loop-20261203-publication.json'
pub = json.loads((root / manifest_path).read_text())
sha = lambda data: hashlib.sha256(data).hexdigest()
files = dict(pub['files'])
files[pub['download']] = pub['download_sha256']
files.update({x['download']: x['sha256'] for x in pub['previews']})
for name in [manifest_path, 'CURRENT_STATUS.json', 'notes/WORKLOOP/index.html', 'index.html',
             'notes/STATUS/index.html', 'llms.txt', 'updates/HIVE_Observed_Work_Loop_2026-12-03.md']:
    files[name] = sha((root / name).read_bytes())
checked = []
for name, expected in files.items():
    if args.live:
        request = urllib.request.Request('https://mominc.online/hive/' + name, headers={'User-Agent': 'HIVE-publication-verifier/1.0', 'Cache-Control': 'no-cache'})
        with urllib.request.urlopen(request, timeout=60) as response:
            data = response.read()
    elif args.committed:
        data = subprocess.check_output(['git', 'show', 'HEAD:hive/' + name], cwd=repo)
    else:
        data = (root / name).read_bytes()
    assert sha(data) == expected, name + ': published byte hash mismatch'
    checked.append({'path': name, 'bytes': len(data), 'sha256': expected})
assert json.loads((root / 'CURRENT_STATUS.json').read_text())['latest_engineering_checkpoint']['note_id'] == 'WORKLOOP'
report = {'recorded_at': datetime.now(timezone.utc).isoformat(), 'mode': 'live' if args.live else 'git-commit' if args.committed else 'local',
          'source_commit': pub['source_commit'], 'site_commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=repo, text=True).strip(),
          'verified': len(checked), 'files': checked}
dest = Path('C:/hive-work/cmp/build/work-loop-20261203') / (report['mode'] + '-publication-check.json')
dest.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8', newline='\n')
print(json.dumps({k: v for k, v in report.items() if k != 'files'}))
