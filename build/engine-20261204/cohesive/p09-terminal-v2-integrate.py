"""Integrate independently reviewed terminal-v2 source using its compatible patches.
Development source integration only; no production policy activation.
"""
from pathlib import Path
import hashlib,json,subprocess,time
from hive.storage import Store,_start_token
from hive import supervisor as SV, source_workflow as SW, selection_pipeline as SP, operational_learning as OL
ROOT=Path('C:/hive-work/cmp'); OUT=ROOT/'build/engine-20261204/cohesive'; CAN=Path('C:/hive-work/demo/c5d')
CID='f1669a47c598ef77cef1c86eb7915cbfa4f0e15b071155c58303067708c3c931'
JID='sj-6b8e03b50336'; HID='ol-89aae1f5f8dc5bdb'
OLD='8d9dc68c99670db05933a47878061974a125b8381a11df3d3d0686027d5ae6a1'
NEW='5294812c641c40c703206ac8769c32cc54cacdee825597f66d6f5488c92cd04d'
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(n): return json.loads((OUT/n).read_bytes())
def save(n,v):
 with (OUT/n).open('x',encoding='utf-8') as f: json.dump(v,f,indent=2)
def live(s):
 h=s.get('resources/disk/dk-bb2e4055a3ec');assert h['state']=='RESERVED' and _start_token(h['pid'])==h['token']
 ctl=s.get(SV.CTL);own=s.get(SV.INST)
 assert ctl['pause'] and ctl['maintenance_hold'] and not ctl.get('stop')
 assert _start_token(own['pid'])==own['token']
 assert SW.next_runnable(s) is None
 return own

def main():
 assert subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()=='561aa33f0887cd6b1d135939e04327a4ba83fd87'
 assert subprocess.check_output(['git','branch','--show-current'],cwd=ROOT,text=True).strip()=='build/prototype'
 assert sha(OUT/'p09-terminal-v2-parent-review.json')=='3341fb51910faca2ceb9b0adddf27708f8d18c250099e9ab5839be339aeb4fb6'
 rev=read('p09-terminal-v2-parent-review.json'); assert rev['status']=='PARENT_COMPATIBLE_NON_CERTIFYING'
 assert rev['frozen_checker']['all_16_gated_pass'] and rev['tests']['counts']==dict(passed=89,failed=0,skipped=0)
 for name,h in rev['artifacts'].items(): assert sha(OUT/name)==h,(name,'changed')
 assert sha(OUT/'p09-terminal-v2-independent-review.json')==rev['frozen_unchanged']['stageA_review']
 assert sha(OUT/'p09-terminal-v2-check-v1.py')==rev['frozen_unchanged']['checker']
 assert sha(OUT/'p09-terminal-v2-acceptance-v1.json')==rev['frozen_unchanged']['acceptance']
 assert sha(OUT/'p09-terminal-v2-root-boundary-decision.json')=='4c8e3b15481bc15602089c882ff1e87d26c02466e9529ef3987fb42b40406ba2'
 source=ROOT/'src/hive/source_workflow.py';assert sha(source)==OLD
 pins={n:sha(ROOT/'src/hive'/n) for n in ['source_model_service.py','m2_model.py','supervisor.py','executable_skills.py','adapter_runtime.py','adapter_learning.py','resource_leases.py']}
 for n,row in rev['dependency_drift_vs_acceptance_pins'].items(): assert sha(ROOT/n)==row['current_parent']
 s=Store(CAN)
 try:
  owner=live(s); assert s.get('source/integration/'+JID) is None
  protected={k:s.get(k) for (k,) in s.db.execute("SELECT key FROM kv WHERE key LIKE 'source/job/%' OR key LIKE 'work/order/%'").fetchall()}
  checkpoints={k:s.get(k) for k in ['current_checkpoint','previous_checkpoint']};active=SP.active(s)
  assert checkpoints['current_checkpoint'] is None and active is None
  state_before=s.get(OL.STATE+HID)
  ev=SP.evaluate(s,CID);assert ev['decision']=='SELECTED' and ev['winner']=='9db5c8b0aec9340c75dd8ea430a0ae3c97acd6c82b99e466b4f48311151e22cc' and not ev['unknown']
  decision=SP.decide(s,CID)
  save('p09-terminal-v2-selection.json',dict(at=time.time(),decision=decision,operator='p09-root-coordinator',runtime_hypothesis=state_before,scope='Existing selection authority persisted; runtime learning evaluation remains pending its next cycle. No policy activation.',helper_sha256=sha(__file__)))
  live(s)
  with (OUT/'p09-terminal-v2-parent-before-integration.py').open('xb') as f:f.write(source.read_bytes())
  runs=[]
  def apply(name,check=True):
   cmd=['git','-c','core.autocrlf=false','apply']+(['--check'] if check else [])+[str(OUT/name)]
   t=time.perf_counter();p=subprocess.run(cmd,cwd=ROOT,capture_output=True,text=True)
   runs.append(dict(argv=cmd,exit=p.returncode,stdout=p.stdout,stderr=p.stderr,wall_s=time.perf_counter()-t))
   return p.returncode
  assert apply('p09-terminal-v2-parent-rollback.patch')!=0
  for patch,want in [('p09-terminal-v2-parent-forward.patch',NEW),('p09-terminal-v2-parent-rollback.patch',OLD),('p09-terminal-v2-parent-forward.patch',NEW)]:
   live(s);assert apply(patch)==0;assert apply(patch,False)==0
   assert sha(source)==want;compile(source.read_bytes(),str(source),'exec')
  assert protected=={k:s.get(k) for k in protected}
  assert checkpoints=={k:s.get(k) for k in checkpoints} and SP.active(s)==active
  assert pins=={n:sha(ROOT/'src/hive'/n) for n in pins}
  assert s.get(OL.STATE+HID)==state_before
  record=dict(kind='source_development_integration',schema='p09-terminal-v2-source-integration-v1',at=time.time(),job_id=JID,hypothesis=HID,comparison=CID,decision_ref=decision['decision_ref'],author='runtime-owned source job via native host assistance',activation_authority='p09-root-coordinator',integration_scope='reviewed local development source; not policy checkpoint promotion',parent_sha256=OLD,active_source_sha256=NEW,rollback_restored_exact_parent=True,stale_rollback_refused=True,cpu_source_service_preserved=True,protected_jobs_unchanged=True,protected_job_records=len(protected),production_promoted=False,canonical_checkpoint=checkpoints['current_checkpoint'],supervisor=owner,supervisor_restart_required=True,runs=runs,stageA_review_sha256=rev['frozen_unchanged']['stageA_review'],stageB_review_sha256=sha(OUT/'p09-terminal-v2-parent-review.json'),boundary_ref=read('p09-terminal-v2-root-boundary-decision.json')['artifact_ref'],limits=rev['known_limits'],runtime_hypothesis_state=state_before['state'])
  live(s);ref=s.put_artifact(record);s.set('source/integration/'+JID,ref)
  save('p09-terminal-v2-source-integration.json',{**record,'artifact_ref':ref,'helper_sha256':sha(__file__)})
  print(json.dumps(dict(source_sha256=NEW,integration_ref=ref,rollback_confirmed=True,policy_promoted=False,hypothesis_state=state_before['state'],supervisor_restart_required=True)))
 finally:s.close()
if __name__=='__main__':
 try:main()
 except BaseException as e:
  save('p09-terminal-v2-integration-failure-'+str(time.time_ns())+'.json',dict(at=time.time(),error=repr(e),helper_sha256=sha(__file__)))
  raise
