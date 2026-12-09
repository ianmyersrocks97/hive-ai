"""Persist bounded public coordinator receipts under ordinary disk admission."""
import json,sys,time
from pathlib import Path
from hive import disk_admission as D
out=Path(__file__).resolve().parent; payload=json.load(sys.stdin); canon='C:/hive-work/demo/c5d'
for name in payload:
    if not name.startswith('p03-') or any(x in name for x in ('/','\\','..')): raise ValueError('invalid public receipt name')
lease=D.reserve(canon,'p03-receipts:'+str(time.time_ns()),[dict(path=str(out),bytes=8<<20,kind='output',observe_growth=False),dict(path=canon,bytes=4<<20,kind='output',observe_growth=False)])
try:
    for name,value in payload.items():
        (out/name).write_text(value if isinstance(value,str) else json.dumps(value,indent=2),encoding='utf-8')
    print(json.dumps(dict(files=list(payload),disk_rid=lease['rid'])))
finally:print(json.dumps(dict(disk_state=D.release(canon,lease['rid'],'ok')['state'])))
