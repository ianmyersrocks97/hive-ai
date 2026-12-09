"""Live owner of the declared small Prompt05 native-candidate growth; no task execution."""
import json, sys, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
OUT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'src'))
from hive import disk_admission as D
CANON='C:/hive-work/demo/c5d'
marker=OUT/'p05-scenario.release'
if marker.exists(): raise RuntimeError('prior release exists; inspect instead of replacing a hold')
h=D.reserve(CANON,'p05-native-scenario-candidates',[dict(path='D:/hive-work/p05-scenario',bytes=64<<20,kind='output')])
(OUT/'p05-scenario-admission.json').write_text(json.dumps(dict(h,declared_growth_bytes=64<<20,
    scope='Current test-project amendment, two small native candidate copies/result JSON and public checker scratch; ordinary source job reserves its own D:/hive-jobs tree',
    release_signal=str(marker)),indent=2),encoding='utf-8')
print(json.dumps(dict(rid=h['rid'],state=h['state'],pid=h['pid'],token=h['token'],declared_bytes=64<<20)),flush=True)
while not marker.exists():time.sleep(1)
released=D.release(CANON,h['rid'],'ok')
print(json.dumps(dict(rid=h['rid'],state=released['state'])),flush=True)
