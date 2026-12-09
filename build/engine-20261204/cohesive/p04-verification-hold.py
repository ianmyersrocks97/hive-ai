"""Live owner for remaining small reports/control metadata after source edits finish."""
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
signal = OUT / 'p04-verification.release'
if signal.exists():
    raise RuntimeError('verification hold was already released; do not reuse it')
demands = [dict(path=str(OUT.parent), bytes=1 << 20, kind='output', observe_growth=False),
           dict(path=CANON, bytes=1 << 20, kind='output', observe_growth=False),
           dict(path=str(ROOT / 'build/campaign-5d/ops'), bytes=65536, kind='output', observe_growth=False)]
lease = D.reserve(CANON, 'p04-final-verification', demands)
receipt = dict(rid=lease['rid'], owner=dict(pid=os.getpid(), token=_start_token(os.getpid())),
               demands=demands, release_signal=str(signal),
               note='Source/tests/docs edits complete. Small final reports/control metadata/registered launcher log only; ordinary runtime work and side output separately admitted.')
(OUT / 'p04-verification-admission.json').write_text(json.dumps(receipt, indent=2), encoding='utf-8')
print(json.dumps(receipt), flush=True)
try:
    end = time.monotonic() + 7200
    while not signal.exists() and time.monotonic() < end:
        time.sleep(1)
    if not signal.exists():
        raise TimeoutError('coordinator verification hold reached its deadline')
finally:
    released = D.release(CANON, lease['rid'], 'ok' if signal.exists() else 'unknown')
    print(json.dumps(dict(rid=lease['rid'], state=released['state'])), flush=True)
