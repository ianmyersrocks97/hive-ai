"""Admitted holder for one OpenGame native-lane stage. argv: stage-name root-bytes. No writers here.
Same pattern as p09-android-recovery-hold.py. Releases only on a request file from the owner (this lane)."""
import json, time, os, sys
from pathlib import Path
from hive import disk_admission as DA
from hive.storage import Store, _start_token
OUT = Path(__file__).resolve().parent
STAGE, ROOT_BYTES = sys.argv[1], int(sys.argv[2])
STORE = 'C:/hive-work/demo/c5d'
R = 'C:/hive-work/opengame-native-04d426f'
s = Store(STORE)
try:
    h = s.get(DA.REC + 'dk-bb2e4055a3ec')
    assert h['state'] == 'RESERVED' and _start_token(h['pid']) == h['token']
finally:
    s.close()
demands = [{'path': R, 'bytes': ROOT_BYTES, 'kind': 'output', 'observe_growth': os.environ.get('P09_OBSERVE', '1') == '1'},
           {'path': STORE, 'bytes': 16 * 1024 ** 2, 'kind': 'output', 'observe_growth': False}]
d = DA.reserve(STORE, 'p09-opengame-native-' + STAGE, demands)
assert not d.get('reused')
adm = OUT / f'p09-opengame-{STAGE}-admission.json'
assert not adm.exists()
adm.write_text(json.dumps(d, indent=2) + '\n', encoding='utf-8')
print(json.dumps({'rid': d['rid'], 'pid': os.getpid(), 'token': _start_token(os.getpid()), 'admission': str(adm)}), flush=True)
req = OUT / f'p09-opengame-{STAGE}-release.request.json'
try:
    while not req.exists():
        time.sleep(.5)
    r = json.loads(req.read_bytes())
    assert r['rid'] == d['rid'] and r['owner_token'] == d['token'] and r['writers_complete'] is True
    final = DA.release(STORE, d['rid'], r['outcome'])
    (OUT / f'p09-opengame-{STAGE}-release.json').write_text(json.dumps(final, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'released': final['state'], 'rid': d['rid']}), flush=True)
except BaseException:
    DA.release(STORE, d['rid'], 'unknown')
    raise
