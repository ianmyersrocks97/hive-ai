"""Real canonical CLI/HTTP projection and hash-bound output readback; no inference."""
import hashlib
import http.client
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from urllib.parse import urlencode
import zipfile

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
CANON = Path('C:/hive-work/demo/c5d')
sys.path.insert(0, str(ROOT / 'src'))
from hive.console import create_console_server
from hive.storage import Store
from hive import work_orders as W


def sha(data): return hashlib.sha256(data).hexdigest()
def read(name): return json.loads((OUT / name).read_bytes())


def main():
    cp = read('p04-runtime-side-checkpoint.json')
    jid, sid = cp['job_id'], cp['useful_side_id']
    s = Store(CANON)
    try:
        job = s.get(W.JOB + jid)
        assert job['state'] == 'VERIFIED' and job['requirement_revision'] == 2
        before = dict(cursor=job['event_cursor'], usage=job['usage'], controls=job['controls'])
    finally:
        s.close()
    env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'), PYTHONDONTWRITEBYTECODE='1', HIVE_SOURCE_ROOT='D:/hive-jobs')
    def cli(*args):
        p = subprocess.run([sys.executable, '-m', 'hive', '--store', str(CANON), 'task', *args],
                           cwd=ROOT, env=env, capture_output=True, text=True, encoding='utf-8', timeout=60)
        if p.returncode: raise RuntimeError(p.stderr[-1500:])
        return json.loads(p.stdout)
    first = cli('status', jid)
    reconnect = cli('status', jid, '--since', str(first['cursor']))
    assert reconnect['changed_since'] is False and reconnect['surface_model_calls'] == 0
    outputs = cli('outputs', jid)['outputs']
    archive = next(r for r in outputs if r['name'].endswith('preview.zip'))
    destination = Path('D:/hive-work/p04-checks') / ('p04-verified-' + jid + '.zip')
    exported = cli('artifact', jid, archive['name'], '--sha256', archive['sha256'], '--out', str(destination))
    assert sha(destination.read_bytes()) == archive['sha256']
    manifest = read('p04-handoff-input.json')['input_manifest']
    with zipfile.ZipFile(destination) as z:
        members = {n: sha(z.read(n)) for n in z.namelist()}
    assert members == manifest, (members, manifest)
    server = create_console_server(CANON, canonical=True, port=0)
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .01}, daemon=True)
    thread.start()
    def get(route, **query):
        c = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=10)
        c.request('GET', route + ('?' + urlencode(query) if query else ''),
                  headers={'Authorization': 'Bearer ' + server.console.token})
        r = c.getresponse(); status, body = r.status, r.read(); c.close()
        return status, body
    checks = {}
    try:
        assert server.console.thread is None
        status, body = get('/api/canonical/projection', task=jid)
        projection = json.loads(body)
        assert status == 200 and projection['cursor'] == first['cursor'] and projection['surface_model_calls'] == 0
        status, body = get('/api/canonical/artifact', task=jid, name=archive['name'], sha256=archive['sha256'])
        assert status == 200 and sha(body) == archive['sha256']
        checks['actual_zip_bytes'] = sha(body)
        for label, name, expected in [('wrong_hash', archive['name'], '0' * 64),
                                      ('path_escape', '../hive.sqlite3', None),
                                      ('unlisted_artifact', 'artifacts/private.json', None)]:
            kwargs = {'task': jid, 'name': name}
            if expected: kwargs['sha256'] = expected
            code, _ = get('/api/canonical/artifact', **kwargs)
            assert code == 400
            checks[label] = code
        assert get('/api/stop')[0] == 404
        code, body = get('/api/canonical/outputs', task=sid)
        side_outputs = json.loads(body)['outputs']
        answer = next(r for r in side_outputs if r['name'] == 'answer.json')
        code, body = get('/api/canonical/artifact', task=sid, name='answer.json', sha256=answer['sha256'])
        assert code == 200 and sha(body) == answer['sha256']
        checks['side_answer_sha256'] = answer['sha256']
        checks['legacy_stop_unavailable'] = True
    finally:
        server.shutdown(); server.server_close(); thread.join(3)
    s = Store(CANON)
    try:
        after = s.get(W.JOB + jid)
        assert dict(cursor=after['event_cursor'], usage=after['usage'], controls=after['controls']) == before
    finally:
        s.close()
    result = dict(job_id=jid, useful_side_id=sid, canonical_cli_first=first,
                  canonical_cli_reconnect=reconnect, outputs=outputs, export=exported,
                  zip_members=members, byte_equal_to_bound_input=True, http_checks=checks,
                  canonical_task_unchanged=True, model_calls=0, checked_at=time.time(),
                  scope='actual canonical CLI and loopback HTTP bridge; no native T3 /side interception claim')
    (OUT / 'p04-surface-runtime.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps(dict(job_id=jid, zip_sha256=archive['sha256'], members=len(members), http_checks=checks)))


if __name__ == '__main__': main()
