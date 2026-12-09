"""Remaining runtime acceptance evidence goes to D; canonical control metadata stays on C."""
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'src'))
from hive import disk_admission as D
from hive.storage import _start_token

CANON = 'C:/hive-work/demo/c5d'
DEST = Path('D:/hive-work/p04-checks/p04-live-evidence')
signal = DEST / 'release'
if signal.exists():
    raise RuntimeError('live hold already released')
demands = [dict(path=str(DEST), bytes=8 << 20, kind='output', observe_growth=False),
           dict(path=CANON, bytes=512 << 10, kind='output', observe_growth=False),
           dict(path=str(ROOT / 'build/campaign-5d/ops'), bytes=65536, kind='output', observe_growth=False)]
lease = D.reserve(CANON, 'p04-live-evidence', demands)
DEST.mkdir(parents=True, exist_ok=True)
receipt = dict(rid=lease['rid'], owner=dict(pid=os.getpid(), token=_start_token(os.getpid())),
               demands=demands, release_signal=str(signal), evidence_root=str(DEST),
               note='D evidence only plus remaining small C control/launcher metadata. Main job and side inference output separately use ordinary P01 admission.')
(OUT / 'p04-live-admission.json').write_text(json.dumps(receipt, indent=2), encoding='utf-8')
(DEST / 'admission.json').write_text(json.dumps(receipt, indent=2), encoding='utf-8')
print(json.dumps(receipt), flush=True)
try:
    end = time.monotonic() + 7200
    while not signal.exists() and time.monotonic() < end:
        time.sleep(1)
    if not signal.exists():
        raise TimeoutError('live verification hold deadline')
finally:
    released = D.release(CANON, lease['rid'], 'ok' if signal.exists() else 'unknown')
    print(json.dumps(dict(rid=lease['rid'], state=released['state'])), flush=True)
