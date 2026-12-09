"""Persist a completed public review and route receipts with canonical disk admission."""
import json, sys, time
from pathlib import Path
from hive import disk_admission as D

out = Path(__file__).resolve().parent
payload = json.load(sys.stdin)
stem = payload['stem']
if not stem.startswith('p02-') or any(x in stem for x in ('/', '\\', '..')): raise ValueError('invalid review stem')
store = 'C:/hive-work/demo/c5d'
lease = D.reserve(store, stem + ':' + str(time.time_ns()), [dict(path=str(out), bytes=8 << 20, kind='output', observe_growth=False),
    dict(path=store, bytes=4 << 20, kind='output', observe_growth=False)])
try:
    (out/(stem+'.md')).write_text(payload['review'], encoding='utf-8')
    (out/(stem+'-identity.json')).write_text(json.dumps(payload['identity'], indent=2), encoding='utf-8')
    print(json.dumps(dict(review=str(out/(stem+'.md')), disk_rid=lease['rid'])))
finally:
    print(json.dumps(dict(state=D.release(store, lease['rid'], 'ok')['state'])))
