import concurrent.futures
import hashlib
import json
from pathlib import Path
import time
from urllib.request import Request, urlopen

site = Path('C:/hive-work/publish-loop/hive')
manifest_path = 'implementation/composition-20261203-publication.json'
expected = json.loads((site / manifest_path).read_text(encoding='utf-8'))
origin = 'https://mominc.online/hive/'
nonce = str(time.time_ns())

def fetch(path):
    req = Request(origin + path + '?checkpoint=0c1dfbb&verify=' + nonce, headers={'Cache-Control': 'no-cache', 'User-Agent': 'HIVE-release-verification/1'})
    with urlopen(req, timeout=60) as response:
        assert response.status == 200
        data = response.read()
        return data

status = json.loads(fetch('CURRENT_STATUS.json'))
assert status['latest_engineering_checkpoint']['note_id'] == 'COMPOSITION', status['latest_engineering_checkpoint']
actual = json.loads(fetch(manifest_path))
assert actual == expected, 'Live publication manifest differs'
payloads = {**expected['files'], expected['download']: expected['download_sha256']}
for preview in expected['previews']:
    payloads[preview['download']] = preview['sha256']
def check(item):
    path, digest = item
    data = fetch(path)
    assert hashlib.sha256(data).hexdigest() == digest, path
    return {'path': path, 'bytes': len(data), 'sha256': digest, 'verified': True}
with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
    files = list(pool.map(check, payloads.items()))
home = fetch('').decode('utf-8')
note = fetch('notes/COMPOSITION/').decode('utf-8')
assert 'Compositional build 0c1dfbb' in home and 'notes/COMPOSITION/' in home
assert expected['source_commit'] in note and 'partial engineering checkpoint' in note
assert 'research correction' in note.lower() and '149 tests' in note
report = {'ok': True, 'url': origin + 'notes/COMPOSITION/', 'source_commit': expected['source_commit'],
          'status': actual['status'], 'home_and_note': 'HTTP 200 and expected checkpoint content verified',
          'verified_files': files, 'runtime': {'calls': actual['runtime']['actual_provider_calls'],
          'tokens': actual['runtime']['processed_tokens'], 'extra_paid_api_spend': actual['runtime']['additional_paid_api_spend']}}
Path(__file__).with_name('live-verification.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
print(json.dumps({k:v for k,v in report.items() if k!='verified_files'} | {'verified_files': len(files)},indent=2))
