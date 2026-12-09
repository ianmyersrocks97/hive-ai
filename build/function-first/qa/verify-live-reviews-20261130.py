import concurrent.futures
import hashlib
import json
import subprocess
import time
import urllib.request
from pathlib import Path

root = Path('D:/site-work/hive-function-first-20261129')
site = root / 'hive'
manifest_path = 'implementation/function-first-20261130-publication.json'
manifest = json.loads((site / manifest_path).read_text('utf-8'))
expected = dict(manifest['files'])
expected[manifest['download']] = manifest['download_sha256']
artifacts = manifest['verified_development_artifacts']
expected[artifacts['download']] = artifacts['sha256']
expected[manifest_path] = hashlib.sha256(subprocess.check_output(['git', 'show', 'HEAD:hive/' + manifest_path], cwd=root)).hexdigest()
nonce = str(time.time_ns())

def fetch(path):
    url = 'https://mominc.online/hive/' + path
    request = urllib.request.Request(url + '?verify=' + nonce, headers={'Cache-Control': 'no-cache', 'User-Agent': 'HIVE-release-verification'})
    digest, count, data = hashlib.sha256(), 0, []
    with urllib.request.urlopen(request, timeout=45) as response:
        for chunk in iter(lambda: response.read(1024 * 1024), b''):
            digest.update(chunk)
            count += len(chunk)
            if path not in expected:
                data.append(chunk)
        result = {'url': url, 'http': response.status, 'bytes': count, 'sha256': digest.hexdigest()}
    if path in expected:
        assert result['sha256'] == expected[path], (path, result['sha256'], expected[path])
    elif path == 'CURRENT_STATUS.json':
        status = json.loads(b''.join(data))
        assert status['latest_engineering_checkpoint']['note_id'] == 'FUNCTIONFIRST2'
        assert status['latest_accepted_evidence']['note_id'] == 'M2'
        assert status['latest_packaged_runtime']['note_id'] == 'PROTOFINAL'
    else:
        assert b'FUNCTIONFIRST2' in b''.join(data), path
    result['verified'] = True
    return result

paths = [*expected, 'CURRENT_STATUS.json', 'index.html', 'notes/FUNCTIONFIRST2/index.html', 'llms.txt']
with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
    rows = list(pool.map(fetch, paths))
receipt = {'schema': 'hive-live-publication-verification-v1', 'at_utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
    'merge_commit': '65b9218e1ab6068aead68a84bdbea567eea007f5', 'pr': 'https://github.com/MomInc-MBS/mominc-mbs.github.io/pull/110',
    'all_verified': True, 'results': rows, 'function_complete': False, 'specialist': 'COLLECTING_DATA'}
out = Path('C:/hive-work/cmp/build/function-first/receipts/live-publication-reviews-20261130.json')
out.write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
print(json.dumps({'all_verified': True, 'resources': len(rows), 'source_sha256': manifest['download_sha256'], 'artifacts_sha256': artifacts['sha256'], 'at_utc': receipt['at_utc']}))
