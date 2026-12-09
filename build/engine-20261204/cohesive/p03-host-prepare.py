"""Prepare the existing source workflow's authenticated T3 host-callback route."""
import argparse, hashlib, json, shutil, time
from pathlib import Path
from hive import disk_admission as D, source_workflow as S, harness_bridge as H
from hive.storage import Store
OUT=Path(__file__).resolve().parent
CANON='C:/hive-work/demo/c5d'
ap=argparse.ArgumentParser();ap.add_argument('command',choices=('contract','packet'));a=ap.parse_args()
dest=Path('D:/hive-work/p03-claude-candidate')
lease=D.reserve(CANON,'p03-host-prepare:'+str(time.time_ns()),[
 dict(path=str(OUT),bytes=4<<20,kind='output',observe_growth=False),
 dict(path=str(dest),bytes=12<<20,kind='build'),dict(path=CANON,bytes=4<<20,kind='output',observe_growth=False)])
try:
 s=Store(CANON)
 try:
  if a.command=='contract':
   old=s.get(S.JOB+'sj-eca60817cde4')
   ctl=S.control(s,old['job_id'],'pause',reason='Hold the known presend path-mapping refusal while its scoped fix is tested') if not old.get('held_pause') else {'intent_id':old['held_pause']}
   c=json.loads((OUT/'p03-runtime-v2.contract.json').read_bytes())
   c['harness'].update(route='t3-claude',model='claude-sonnet-5-5',timeout_s=1800)
   c['workdir_root']='D:/hive-jobs'
   c['runtime_retest']['integration_revision']='Authenticated T3-owned Claude host callback substitutes useful repair while local artifact mapping is corrected. Model result must still pass ordinary immutable source checks; no parent source apply.'
   path=OUT/'p03-claude-runtime-v2.contract.json';path.write_text(json.dumps(c,indent=2),encoding='utf-8')
   (OUT/'p03-local-held.json').write_text(json.dumps(ctl,indent=2),encoding='utf-8')
   print(json.dumps(dict(contract=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest(),held=ctl)))
  else:
   pending=[r for r in H.pending_requests(s) if r['route']=='t3-claude'];assert len(pending)==1,pending
   rec=pending[0];art=s.read_artifact(rec['request_ref']);text=s.read_artifact(art['packet_text_ref'])['text']
   if not dest.exists():shutil.copytree(OUT/'p03-frozen-baseline',dest)
   for name in ('check_maintenance_history_source.py','maintenance-history-ce512f7-supervisor.py'):
    target=dest/'.hive-checks'/name;target.parent.mkdir(exist_ok=True);shutil.copyfile(OUT.parent/'autonomous'/name,target)
   native=art['native_request'];assert hashlib.sha256((dest/'src/hive/supervisor.py').read_bytes()).hexdigest()==hashlib.sha256(Path(native['workspace'],'src/hive/supervisor.py').read_bytes()).hexdigest()
   packet=dict(pending=rec,artifact=art,task_text=text,candidate_root=str(dest),
     result_file=str(dest/'p03-host-result.json'),classification='T3-owned runtime HIVE source proposal; only candidate _maintenance may change')
   path=OUT/'p03-claude-host-packet.json';path.write_text(json.dumps(packet,indent=2),encoding='utf-8')
   print(json.dumps(dict(packet=str(path),job_id=rec['task_id'],invocation_id=rec['invocation_id'],operation_id=rec['operation_id'],digest=rec['native_request_digest'],candidate=str(dest))))
 finally:s.close()
finally:print(json.dumps(dict(disk_rid=lease['rid'],disk_state=D.release(CANON,lease['rid'],'ok')['state'])))
