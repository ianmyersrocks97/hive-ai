"""Admitted holder for the scoped existing-AVD recovery. No emulator control here."""
import json,time,os
from pathlib import Path
from hive import disk_admission as DA
from hive.storage import Store,_start_token
OUT=Path(__file__).resolve().parent
ROOT='C:/hive-work/demo/c5d'
s=Store(ROOT)
try:
 h=s.get(DA.REC+'dk-bb2e4055a3ec')
 assert h['state']=='RESERVED' and _start_token(h['pid'])==h['token']
finally:s.close()
paths=[
 ('D:/Tools/Android/avd/MYR5_Pixel_API35.avd',5*1024**3,True),
 ('D:/Tools/Android/emulator',32*1024**2,False),
 ('D:/Tools/Android/platform-tools',32*1024**2,False),
 ('C:/Users/ianmy/.android',32*1024**2,False),
 ('C:/Users/ianmy/.cache/serve-emu/camera',8*1024**2,False),
 ('C:/Users/ianmy/.t3/userdata',64*1024**2,False),
 ('C:/Users/ianmy/.agent-device',32*1024**2,False),
 ('C:/Users/ianmy/AppData/Local/Temp/android-ianmy',64*1024**2,False),
 ('C:/hive-work/p09-android',64*1024**2,False),
 (ROOT,16*1024**2,False)]
d=DA.reserve(ROOT,'p09-android-existing-avd-cold-recovery-20261206',[
 {'path':p,'bytes':n,'kind':'output','observe_growth':g} for p,n,g in paths])
assert not d.get('reused')
admission=OUT/'p09-android-recovery-admission.json'
assert not admission.exists()
admission.write_text(json.dumps(d,indent=2)+'\n',encoding='utf-8')
print(json.dumps({'rid':d['rid'],'pid':os.getpid(),'token':_start_token(os.getpid()),'admission':str(admission)}),flush=True)
request=OUT/'p09-android-recovery-release.request.json'
try:
 while not request.exists():time.sleep(.5)
 r=json.loads(request.read_bytes())
 assert r['rid']==d['rid'] and r['owner_token']==d['token'] and r['writers_complete'] is True
 final=DA.release(ROOT,d['rid'],r['outcome'])
 (OUT/'p09-android-recovery-release.json').write_text(json.dumps(final,indent=2)+'\n',encoding='utf-8')
 print(json.dumps({'released':final['state'],'rid':d['rid']}),flush=True)
except BaseException:
 DA.release(ROOT,d['rid'],'unknown')
 raise

