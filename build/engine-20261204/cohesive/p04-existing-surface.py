"""Read actual accepted artifacts through P04's canonical CLI and HTTP projection.

No task controls, model calls, exports or replay of accepted effects.
"""
import hashlib
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
STORE = Path('C:/hive-work/demo/c5d')
sys.path.insert(0, str(ROOT / 'src'))
from hive.console import create_console_server
from hive.storage import Store


def main():
    os.environ['HIVE_SOURCE_ROOT'] = 'D:/hive-jobs'
    env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'), PYTHONDONTWRITEBYTECODE='1')
    ids = [('wo-0ab27e440c0e0a7d', 'workorder/job/', 'preview.png'),
           ('sj-0ca26f96a515', 'source/job/', 'change.patch')]
    s = Store(STORE)
    before = {jid: s.get(prefix + jid) for jid, prefix, _ in ids}
    s.close()
    if not all(before.values()):
        raise ValueError('accepted canonical records must exist')
    server = create_console_server(STORE, canonical=True, port=0)
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .01}, daemon=True)
    thread.start()

    def cli(*args):
        p = subprocess.run([sys.executable, '-B', '-m', 'hive', '--store', str(STORE), 'task', *args],
                           cwd=ROOT, env=env, capture_output=True, text=True, encoding='utf-8', timeout=60)
        if p.returncode:
            raise RuntimeError(p.stderr[-2000:])
        return json.loads(p.stdout)

    def get(route, **query):
        c = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=15)
        c.request('GET', route + ('?' + urlencode(query) if query else ''),
                  headers={'Authorization': 'Bearer ' + server.console.token})
        r = c.getresponse()
        status, body = r.status, r.read()
        c.close()
        return status, body

    results = []
    try:
        assert server.console.thread is None
        for jid, _, suffix in ids:
            projection = cli('status', jid)
            reconnect = cli('status', jid, '--since', str(projection['cursor']))
            assert reconnect['changed_since'] is False and reconnect['surface_model_calls'] == 0
            outputs = cli('outputs', jid)['outputs']
            artifact = next(x for x in outputs if x['name'].endswith(suffix))
            code, body = get('/api/canonical/projection', task=jid)
            assert code == 200 and json.loads(body)['cursor'] == projection['cursor']
            code, body = get('/api/canonical/artifact', task=jid, name=artifact['name'], sha256=artifact['sha256'])
            assert code == 200 and hashlib.sha256(body).hexdigest() == artifact['sha256']
            assert get('/api/canonical/artifact', task=jid, name=artifact['name'], sha256='0' * 64)[0] == 400
            assert get('/api/canonical/artifact', task=jid, name='../hive.sqlite3')[0] == 400
            results.append(dict(task_id=jid, projection=projection, outputs=outputs, artifact=artifact,
                                actual_bytes=len(body), reconnect_unchanged=True, wrong_hash_and_escape_refused=True))
        assert get('/api/stop')[0] == 404
    finally:
        server.shutdown()
        server.server_close()
        thread.join(3)
    s = Store(STORE)
    try:
        for jid, prefix, _ in ids:
            assert s.get(prefix + jid) == before[jid], 'read-only surface changed accepted task'
    finally:
        s.close()
    report = dict(schema='hive-p04-accepted-surface-readback-v1', at=time.time(), results=results,
                  accepted_tasks_byte_equal=True, execution_worker=False, model_calls=0,
                  scope='Canonical CLI and loopback HTTP readback of accepted P02/P03 artifacts; no native T3 side interception or new R1/R2 execution')
    path = OUT / 'p04-existing-surface-readback.json'
    path.write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(dict(receipt=str(path), tasks=[x['task_id'] for x in results], model_calls=0)))


if __name__ == '__main__':
    main()
