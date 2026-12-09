"""Coordinator native qualification, distinct from canonical HIVE queue evidence."""
import hashlib,importlib.util,json,os,subprocess,sys,time
from pathlib import Path
from hive.storage import Store,_start_token
from hive import disk_admission as D
OUT=Path(__file__).resolve().parent
BASE=Path('C:/hive-work/p07-apps')
family=sys.argv[1]
assert family in ('media','obs','android')
baseline=Path(sys.argv[2]);baseline_doc=json.loads(baseline.read_bytes())
assert baseline.name=='snapshot.json' and baseline_doc['gpt_original_full_config_equal']
assert 0<=time.time()-baseline.stat().st_mtime<180,'fresh completed preservation/configuration snapshot required'
s=Store('C:/hive-work/demo/c5d')
for name in ('coordinator','apps','apps-supplement'):
 a=json.loads((OUT/('p07-'+name+'-admission.json')).read_bytes());h=s.get(D.REC+a['rid'])
 assert h['state']=='RESERVED' and _start_token(h['pid'])==h['token']
s.close()
temp=BASE/'tmp';temp.mkdir(exist_ok=True)
os.environ.update(TEMP=str(temp),TMP=str(temp),TMPDIR=str(temp),PYTHONDONTWRITEBYTECODE='1')
source=OUT/('p07-'+family+'-tool.py') if family!='media' else OUT.parents[2]/'src/hive/mom_capture_tools.py'
spec=importlib.util.spec_from_file_location('p07_family',source);mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
stamp=str(time.time_ns());folder=BASE/family/('qualification-'+stamp);folder.mkdir()
kind={'media':('capture','capture-receipt.json','capture-input'),'obs':('rehearse','obs-receipt.json','input'),'android':('assemble','android-receipt.json','input')}[family]
packet={'action':kind[0],'args':{},'input':str(BASE/family/kind[2]),'artifact':str(folder/kind[1])}
receipt={'schema':'p07-direct-native-qualification-v1','family':family,'classification':'coordinator direct native qualification; not an ordinary canonical job or runtime worker graph','started_at':time.time(),'source':str(source),'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'packet':packet}
receipt['completed_baseline']={'path':str(baseline),'sha256':hashlib.sha256(baseline.read_bytes()).hexdigest(),'completed_before_invocation':baseline.stat().st_mtime<receipt['started_at']}
(folder/'packet.json').write_text(json.dumps(packet,indent=2),encoding='utf-8')
try:
 receipt['execution']=mod.execute(packet)
 receipt['observation']=mod.observe(packet)
 if receipt['observation'].get('ok') is not True:raise RuntimeError('native observer did not accept the output')
 if receipt['source_sha256']!=hashlib.sha256(source.read_bytes()).hexdigest():raise RuntimeError('adapter source changed during qualification')
except BaseException as exc:
 receipt['error']=repr(exc)
 raise
finally:
 receipt['ended_at']=time.time();receipt['source_unchanged']=receipt['source_sha256']==hashlib.sha256(source.read_bytes()).hexdigest()
 path=OUT/('p07-'+family+'-qualification-'+stamp+'.json');path.write_text(json.dumps(receipt,indent=2),encoding='utf-8')
 print(json.dumps({'receipt':str(path),'output':str(folder),'error':receipt.get('error'),'observation':receipt.get('observation')}),flush=True)
