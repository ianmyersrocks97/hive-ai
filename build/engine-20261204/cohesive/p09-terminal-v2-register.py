"""Canonical retention normalization and successor registration; never submits or activates."""
import copy,hashlib,json,time
from pathlib import Path
from hive.executable_skills import ReadOnlyStore
from hive import operational_learning as OL,source_workflow as SW,storage,disk_admission as DA,supervisor as SV
OUT=Path(__file__).resolve().parent
CAN='C:/hive-work/demo/c5d'
OLD='ol-6016c644f585de41';JOB='sj-f732ca364858'
LEGACY='artifacts/32294a27340f2fe3cdbf1aba327e4fe0512b5771243862d6a324b6ac55bc175f.json'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def observe():
 s=ReadOnlyStore(CAN)
 try:
  h=s.get(DA.REC+'dk-bb2e4055a3ec');assert h['state']=='RESERVED' and storage._start_token(h['pid'])==h['token']
  assert s.get(SV.CTL)['pause'] and s.get(SV.CTL)['maintenance_hold']
  st=s.get(OL.STATE+OLD)
  return {'job':s.get(SW.JOB+JOB),'checkpoint':s.get('current_checkpoint'),'previous_checkpoint':s.get('previous_checkpoint'),'outcomes':s.get('selection/outcomes/'+st['comparison']),'state':st}
 finally:s.close()
for name,digest in {'p09-terminal-v2.contract.json':'028cd475ff9dec4b50dd7269e7978e3460605d7520d7f7afd8f797e7c801ee95','p09-terminal-v2-acceptance-v1.json':'5befebf0d1ec3a968e938c7000f5f32b7e2da39cb84affef09ada28a0c7e0842','p09-terminal-v2-check-v1.py':'0109621869167df851929b9a3cd4879a7c85c04af27f1e3b16977a53ab3d2d4c','p09-operational-retention-independent-review.json':'e3c50494354a8f41cb5ccac6ed03f8652420ecdfa7f828ed69bc65ec36d9f94c'}.items():assert sha(OUT/name)==digest,name
assert json.loads((OUT/'p09-operational-retention-independent-review.json').read_text())['verdict']=='PASS'
assert sha(OUT.parents[2]/'src/hive/operational_learning.py')=='b83fc23ff37c42011d96b070c437a6de62a0dba9502dce02188033798d0759fa'
report=OUT/'p09-terminal-v2-registration.json';assert not report.exists()
before=observe()
ret=OL.retain_candidate(CAN,OLD,reason='Retain v1 as NONPROMOTED: independent E5 evidence showed a detached check descendant writing after disk release. The v2 acceptance adds descendant-safety cases; v1 outcomes and delivery remain unchanged.',evidence_refs=[LEGACY],authority='p09-root-activation-authority')
c=json.loads((OUT/'p09-terminal-v2.contract.json').read_text());assert SW.contract_problems(c)==[]
a=json.loads((OUT/'p09-terminal-v2-acceptance-v1.json').read_text());a['requirement_text']=a['requirement']['text'];a['requirement']={k:a['requirement'][k] for k in ('id','revision')};a['frozen_acceptance']={'path':str(OUT/'p09-terminal-v2-acceptance-v1.json'),'sha256':sha(OUT/'p09-terminal-v2-acceptance-v1.json')}
expected='sj-'+SW._sha(SW._canon(c))[:12]
s=ReadOnlyStore(CAN)
try:assert s.get(SW.JOB+expected) is None
finally:s.close()
r=OL.register(CAN,family='hive-source-terminal-disk-release',supersedes=OLD,defect='Retained v1 delivery released disk while failed-check descendants could still write; the incumbent also releases on unconfirmed timeout cleanup. Completed synchronous failures need release without weakening descendant ownership.',evidence={'job_id':JOB,'expect':{'state':'DELIVERED'},'retention_ref':ret['retention_ref']},contract=c,acceptance=a,expected_effect='Pass all 16 frozen v2 gated cases: T1-T4 completed failures release error; R1-R3/U1-U5 retain their outcomes; N1/N1b/N2/N3 retain an uncertain hold or positively terminate and confirm every check descendant before release. I1-I3 remain observational.',author='p09-root-coordinator')
after=observe()
for k in ('job','checkpoint','previous_checkpoint','outcomes'):assert after[k]==before[k],k
s=ReadOnlyStore(CAN)
try:
 hyp=s.get(OL.HYP+r['hid']);state=s.get(OL.STATE+r['hid']);OL._load(s,r['hid']);OL._validate_evidence(s,hyp['evidence']);assert s.get(SW.JOB+expected) is None
finally:s.close()
x={'schema':'p09-terminal-v2-registration-v1','at':time.time(),'normalization':ret,'registration':r,'expected_job_id':expected,'state':state,'old_head_state':after['state']['state'],'preserved':{k:True for k in ('job','checkpoint','previous_checkpoint','outcomes')},'retention_authority_boundary':'Root activation-authority audit label, not a separate trust principal. The independent review is separately retained.','acceptance_binding_note':'id/revision are the selection binding; exact frozen requirement text and acceptance file digest remain attached. No frozen file changed.','evidence_class':'controlled_fixture','retention_mode':'same_source_mechanism','natural_training_label':False,'submitted':False,'promoted':False}
report.write_text(json.dumps(x,indent=2)+'\n',encoding='utf-8');print(json.dumps(x,indent=2))
