"""P08 coordinator controls. Only the registered supervisor executes canonical jobs."""
import argparse,hashlib,importlib.util,json,os,shutil,subprocess,sys,time
from pathlib import Path
from hive import body_jobs as B,disk_admission as D,harness_bridge as HB,resource_leases as RL
from hive import source_workflow as SW,supervisor as SV,work_orders as W,workflow_graph as WG,operator_runtime as O
from hive.storage import Store,_start_token
OUT=Path(__file__).resolve().parent;ROOT=OUT.parents[2];CANON=Path('C:/hive-work/demo/c5d')
spec=importlib.util.spec_from_file_location('p06_controls',OUT/'p06-runtime.py');prior=importlib.util.module_from_spec(spec);spec.loader.exec_module(prior)
ENV=dict(os.environ,PYTHONPATH=str(ROOT/'src'),PYTHONDONTWRITEBYTECODE='1')
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def save(name,value):
 p=OUT/(name+'-'+str(time.time_ns())+'.json');p.write_text(json.dumps(value,indent=2,default=str),encoding='utf-8');return str(p)
def checked(s):
 proof=json.loads((OUT/'p08-candidate-ready.json').read_bytes())
 assert proof['static_review']=='PASS_SCOPED_STATIC','independent static acceptance required'
 assert prior.source_files()==proof['source_files'],'current source differs from checked source'
 for n,h in proof.get('other_source_files',{}).items():assert sha(ROOT/n)==h,n
 assert subprocess.check_output(['git','branch','--show-current'],cwd=ROOT,text=True).strip()=='build/prototype'
 assert subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()=='561aa33f0887cd6b1d135939e04327a4ba83fd87'
 for name in ('coordinator','apps'):
  a=json.loads((OUT/('p08-'+name+'-admission.json')).read_bytes());h=s.get(D.REC+a['rid'])
  assert h['state']=='RESERVED' and _start_token(h['pid'])==h['token'],'disk owner not live'
 assert min(shutil.disk_usage(p).free for p in ('C:/','D:/'))>536870912
 assert not [s.get('resources/lease/'+i) for i in s.get('resources/index',[]) if s.get('resources/lease/'+i)['state']!='SETTLED']
 cap=subprocess.run(['C:/Program Files/nodejs/node.exe','scripts/lmstudio_lifecycle.mjs','--request','-'],input=json.dumps({'action':'capture','model':'openai/gpt-oss-20b','sdk_root':'C:/hive-tools','include_info':True}),cwd=ROOT,env=ENV,capture_output=True,text=True,encoding='utf-8',timeout=45)
 assert cap.returncode==0,cap.stderr[-1000:]
 model=json.loads(cap.stdout);base=json.loads((OUT/'p06-model-baseline.json').read_bytes())['capture']
 assert model['config']==base['config'] and model['model']==base['model']
 assert len(model['loaded'])==1 and model['loaded'][0]['identifier']==base['model']
 assert RL.campaign_authorization(s)
 return {'source':proof['source_aggregate_sha256'],'model_capture':model,'owner':s.get('supervisor/instance'),'control':s.get('supervisor/control'),'free':{p:shutil.disk_usage(p).free for p in ('C:/','D:/')}}
def record(s,jid):return s.get((SW.JOB if jid.startswith('sj-') else W.JOB)+jid)
def known(s):
 path=OUT/'p08-runtime-state.json';v=json.loads(path.read_bytes()) if path.exists() else {'jobs':[]}
 ids=set(v['jobs'])
 for jid in list(ids):
  j=record(s,jid) or {}
  ids.update(n['child_job_id'] for n in (j.get('graph') or {}).get('nodes',{}).values() if n.get('child_job_id'))
 return v,ids
def remember(jid):
 p=OUT/'p08-runtime-state.json';v=json.loads(p.read_bytes()) if p.exists() else {'jobs':[]}
 if jid not in v['jobs']:v['jobs'].append(jid)
 p.write_text(json.dumps(v,indent=2),encoding='utf-8')
def control_owned(s,owner,**values):
 with O._txn(s):
  current=s.get('supervisor/instance') or {}
  same=(current.get('owner'),current.get('pid'),current.get('token'))==(owner['owner'],owner['pid'],owner['token'])
  state=B.identity_state(owner)
  holding=bool(values) and all(k in ('pause','stop') and v is True for k,v in values.items())
  assert (same and state=='alive') or (holding and state in ('alive','dead') and (same or not current)),'supervisor ownership changed or not positively live; no permissive control applied'
  control=s.get(SV.CTL,{})
  control.update(values)
  s.set(SV.CTL,control)
def require_pending(s,ids):
 # Closeout helper only: bootstrap of a new unadvanced graph requires separate review.
 pending=[j for j in (SW.next_runnable(s),W.next_runnable(s)) if j is not None]
 hooks=WG.pending_hooks(s)
 assert all(j in ids for j in pending),'unrelated runnable task'
 assert all((h.get('binding') or {}).get('task_id') in ids for h in hooks),'unrelated pending hook; keep supervisor held'
 assert pending or hooks,'no runnable P08 task or pending hook; keep supervisor held'

def run_one(s,pause_after_claim=False):
 _,ids=known(s)
 assert ids
 assert (s.get('supervisor/control') or {}).get('pause')
 assert not any(SV.get_job(s,j)['state'] in ('QUEUED','RUNNING','WAITING_RESOURCE') for j in SV.job_ids(s))
 for nxt in (SW.next_runnable(s),W.next_runnable(s)):
  assert nxt is None or nxt in ids,'unrelated runnable task '+str(nxt)
 observed=prior.observed(s);owner=observed['instance'];r={'before_owner':observed,'before':{i:record(s,i) for i in ids},'started_at':time.time()};path=None
 before_hooks={h['hook_id']:h for h in WG.pending_hooks(s)}
 before_maintenance=(s.get(SV.MAINT) or {}).get('n')
 def flags(**values):
  control_owned(s,owner,**values)
 try:
  require_pending(s,ids)
  flags(pause=False,stop=False);deadline=time.monotonic()+90;jid=None
  while jid is None:
   _,ids=known(s)
   for nxt in (SW.next_runnable(s),W.next_runnable(s)):
    if nxt is not None and nxt not in ids:
     flags(pause=True,stop=True);raise RuntimeError('unrelated task became runnable: '+nxt)
   for i in ids:
    j=record(s,i);lease=(j or {}).get('lease') or {}
    if j and j['state']=='RUNNING' and lease.get('pid')==owner['pid'] and lease.get('token')==owner['token']:
     jid=i;r['claim']=lease;r['claimed_job']=i;flags(stop=True)
     break
    old=r['before'].get(i) or {}
    if j and j['state'] in ('VERIFIED','DELIVERED','BLOCKED','FAILED','NEEDS_RECONCILIATION','PAUSED') and j.get('event_cursor')!=old.get('event_cursor'):
     flags(pause=True,stop=True);r['fast_terminal']={'job_id':i,'record':j}
     raise RuntimeError('terminal transition preceded claim observation; safely held; do not claim one observed invocation')
   if jid is None:
    consumed={i:s.get(WG.HOOK+i) for i in before_hooks if (s.get(WG.HOOK+i) or {}).get('state')=='CONSUMED'}
    if consumed and SW.next_runnable(s) is None and W.next_runnable(s) is None:
     flags(pause=True,stop=True);r['hook_only']=consumed
     end=time.monotonic()+35
     while time.monotonic()<end and B.identity_state(owner)=='alive':time.sleep(.1)
     assert B.identity_state(owner)=='dead'
     path=save('p08-registered-hook-pass',r);return {'receipt':path,'hook_only':True,'owner_dead':True}
    assert B.identity_state(owner)=='alive','registered owner exited before claim'
    assert time.monotonic()<deadline,'no owned task claimed; inspect graph/hooks'
    time.sleep(.01)
  if pause_after_claim:
   assert jid.startswith('wo-'),'recipe pause only applies to work order'
   while True:
    j=record(s,jid)
    assert j['state']=='RUNNING' and j['cursor']==0,'first-effect interruption window was missed; no success inferred'
    attempts=j['steps'][0].get('attempts',[]) if j.get('steps') else []
    a=attempts[-1] if attempts else {};body=s.get(B.INV+a.get('invocation_id','')) or {}
    if a.get('state')=='RUNNING' and body.get('adapter') and B.identity_state(body['adapter'])=='alive':
     r['started_effect']=body
     r['pause']=W.control(s,jid,'pause',intent_id='p08-interrupt-'+jid,invocation_id=a['invocation_id'],requirement_revision=j.get('requirement_revision',1),reason='Prompt07 interruption requested after first adapter start; retain accepted effect')
     break
    time.sleep(.01)
  while True:
   j=record(s,jid);lease=j.get('lease') or {}
   if j['state']!='RUNNING' and not lease.get('owner'):break
   assert B.identity_state(owner)=='alive','owner exited with unfinished claim'
   time.sleep(.1)
  r['after']=j;flags(pause=True)
  if pause_after_claim:
   definition=s.read_artifact(j['definition_ref'])['order']
   assert j['state']=='PAUSED' and j['cursor']==1 and j['steps'][0].get('accepted') and len(definition['steps'])>j['cursor'],'interruption did not retain exactly one accepted stage with work remaining'
   assert W.manifest(Path(j['steps'][0]['accepted']).parent)==j['steps'][0]['output_manifest']
   r['accepted_interrupted_stage']=j['steps'][0]
  end=time.monotonic()+35
  while time.monotonic()<end and B.identity_state(owner)=='alive':time.sleep(.1)
  assert B.identity_state(owner)=='dead','cooperative boundary exit not observed'
  r['owner_dead']=True;r['after_jobs']={i:record(s,i) for i in known(s)[1]}
  r['maintenance_unchanged']=(s.get(SV.MAINT) or {}).get('n')==before_maintenance
  assert r['maintenance_unchanged'],'unexpected maintenance; evidence retained'
  path=save('p08-registered-run',r)
  return {'job_id':jid,'state':j['state'],'blocker':j.get('blocker'),'receipt':path,'owner_dead':True}
 finally:
  try:flags(pause=True,stop=True)
  finally:
   if not path:save('p08-registered-run-incomplete',r)
def packet(s,jid,label):
 rows=[p for p in HB.pending_requests(s) if p['task_id']==jid];assert len(rows)==1,rows
 p=rows[0];a=s.read_artifact(p['request_ref']);result=OUT/('p08-'+label+'-native-result.json');assert not result.exists()
 body={'pending':p,'artifact':a,'task_text':s.read_artifact(a['packet_text_ref'])['text'],'read_only_source_root':a['native_request']['workspace'],'result_file':str(result),'classification':'T3 native session; HIVE alone applies/checks'}
 target=OUT/('p08-'+label+'-host-packet.json');assert not target.exists();target.write_text(json.dumps(body,indent=2),encoding='utf-8')
 return {'packet':str(target),'job_id':jid,'invocation_id':p['invocation_id'],'route':p['route'],'result':str(result)}
def main():
 ap=argparse.ArgumentParser();sp=ap.add_subparsers(dest='command',required=True)
 sp.add_parser('restart');p=sp.add_parser('run');p.add_argument('--pause-after-claim',action='store_true')
 p=sp.add_parser('submit');p.add_argument('order');p.add_argument('--registry')
 p=sp.add_parser('packet');p.add_argument('job');p.add_argument('label')
 args=ap.parse_args();s=Store(CANON)
 try:
  save('p08-control-preflight',checked(s)|{'command':vars(args)})
  if args.command=='restart':result=prior.restart(s)
  elif args.command=='run':result=run_one(s,args.pause_after_claim)
  elif args.command=='packet':result=packet(s,args.job,args.label)
  elif args.command=='submit':
   assert (s.get('supervisor/control') or {}).get('pause');prior.observed(s)
   order=json.loads(Path(args.order).read_bytes())
   result=W.submit(s,order,registry=args.registry)
   remember(result['job_id']);result={'job_id':result['job_id'],'state':result['state']}
  print(json.dumps(result,indent=2))
 finally:s.close()
if __name__=='__main__':main()
