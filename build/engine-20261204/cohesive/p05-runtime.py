"""Coordinator-only Prompt05 scenario controls over existing canonical APIs.

No scheduler or native harness launcher. T3 launches its own children; this
helper shapes the existing host callback and runs the ordinary source path.
Do not use before the final checked-source receipt exists.
"""
import argparse, hashlib, json, os, shutil, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'src'))
from hive import body_jobs as B, disk_admission as D, harness_bridge as HB
from hive import source_workflow as SW, supervisor as SV, task_context as TC
from hive.storage import Store, _start_token

CANON = Path('C:/hive-work/demo/c5d')
SCENARIO = Path('D:/hive-work/p05-scenario')
PY = 'C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe'
TASK = 'HIVE-supervisor-c5d'

def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def save(name, value):
    p = OUT / name
    p.write_text(json.dumps(value, indent=2), encoding='utf-8')
    return str(p)
def files():
    return {p.relative_to(ROOT).as_posix(): sha(p) for p in sorted((ROOT/'src/hive').rglob('*.py'))}
def checked():
    proof = json.loads((OUT/'p05-candidate-ready.json').read_bytes())
    assert files() == proof['source_files'], 'source changed after stable verification'
    assert subprocess.check_output(['git','branch','--show-current'],cwd=ROOT,text=True).strip() == 'build/prototype'
    assert subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip() == '561aa33f0887cd6b1d135939e04327a4ba83fd87'
    s = Store(CANON)
    try:
        for filename in ('p05-edit-admission.json','p05-scenario-admission.json'):
            admission = json.loads((OUT/filename).read_bytes())
            hold = s.get(D.REC+admission['rid'])
            assert hold and hold['state']=='RESERVED' and _start_token(hold['pid'])==hold['token'], filename+' is not positively live'
    finally: s.close()
    return proof
def scenario(): return json.loads((OUT/'p05-scenario.json').read_bytes())

def initialize(_):
    checked()
    if (OUT/'p05-scenario.json').exists(): raise RuntimeError('already initialized; inspect canonical record, never resubmit as a new task')
    c = json.loads((OUT/'p05-scenario-draft.contract.json').read_bytes())
    freeze = json.loads((OUT/'p05-scenario-freeze.json').read_bytes())
    a, b = SCENARIO/'project-a', SCENARIO/'project-b'
    assert sha(a/'.hive-checks/check_handoff.py') == freeze['public_checker_sha256']
    assert subprocess.check_output(['git','-C',str(a),'rev-parse','HEAD'],text=True).strip()==c['repository']['revision']
    assert not subprocess.check_output(['git','-C',str(a),'status','--porcelain'],text=True).strip()
    s=Store(CANON)
    try:
        assert (s.get('supervisor/control') or {}).get('pause'), 'canonical owner must be held before task configuration'
        job = SW.submit(s,c,intent_id='p05-meaningful-continuation')
        cfg = TC.configure(s,job['job_id'],expected_context_revision=0,intent_id='p05-current-context-a',
             project_root=str(a),worktree_root=str(a),touched_paths=c['allowed_files'],
             evidence_refs=['context/evidence-v1.json','context/qualification_rules.py'],allowed_paths=['context/'],
             authorized_routes=[{'route':'t3-codex','model':'gpt-6.1-sol'},{'route':'t3-claude','model':'claude-sonnet-5-5'}],by='coordinator: Prompt05 accepted scenario')
        # This second canonical task is held metadata-only: its source is never executed.
        cb=dict(schema='hive-source-contract-v1',objective='PROJECT_B_ONLY: preserve the isolated source and artifact; metadata-only scope probe',source_group='hive-p05-isolation-b',
                repository={'path':str(b),'revision':subprocess.check_output(['git','-C',str(b),'rev-parse','HEAD'],text=True).strip()},
                allowed_files=['tools/verify_handoff.py'],context_files=[],regions=[{'file':'tools/verify_handoff.py','start':1,'end':10}],
                constraints=['PROJECT_B_ONLY; do not inspect or reuse project A source or artifacts.'],workdir_root='D:/hive-jobs',
                checks=[{'name':'project-b-import','argv':[PY,'-B','{work}/tools/verify_handoff.py'],'timeout_s':30}])
        jb=SW.submit(s,cb,intent_id='p05-project-b-isolation')
        TC.configure(s,jb['job_id'],expected_context_revision=0,intent_id='p05-current-context-b',project_root=str(b),
            touched_paths=['tools/verify_handoff.py'],evidence_refs=['artifact.txt'],allowed_paths=['artifact.txt'])
        SW.control(s,jb['job_id'],'pause',intent_id='p05-b-held',reason='Metadata-only project isolation probe; never dispatch this source')
        out=dict(schema='hive-p05-scenario-v1',job_id=job['job_id'],project_b_task=jb['job_id'],config=cfg,
                 contract_ref=job['contract_ref'],current_root=str(a),pinned_commit=c['repository']['revision'],
                 public_checker_sha256=freeze['public_checker_sha256'],created_at=time.time(),classification='Actual same-task host callback continuation, exposed development acceptance')
        save('p05-scenario.json',out)
        save('p05-initial-context.json',TC.show(s,job['job_id']))
        return out
    finally:s.close()

def stop_observed(s):
    ctl=s.get('supervisor/control') or {}
    if not ctl.get('pause'): raise RuntimeError('the existing supervisor must be paused before controlled source execution')
    before=s.get('supervisor/instance') or {}
    state=B.identity_state(before)
    if state=='alive':
        cmd=subprocess.check_output(['powershell','-NoProfile','-Command',f"(Get-CimInstance Win32_Process -Filter 'ProcessId={before['pid']}').CommandLine"],text=True).strip()
        if 'supervisor run' not in cmd or 'c5d' not in cmd: raise RuntimeError('observed owner command does not bind canonical supervisor')
        SV.control(CANON,stop=True)
        end=time.monotonic()+30
        while time.monotonic()<end and B.identity_state(before)=='alive': time.sleep(.2)
        if B.identity_state(before)!='dead': raise RuntimeError('old owner not observed dead; no competing source execution')
        return dict(before=before,command=cmd,cooperative_stop=True,observed_dead=True)
    if state!='dead': raise RuntimeError('supervisor identity unknown; no competing execution')
    return dict(before=before,observed_dead=True,already_dead=True)

def restart_held(s):
    prior=s.get('supervisor/instance') or {}
    if prior and B.identity_state(prior)!='dead': raise RuntimeError('unexpected live or unknown supervisor before registered restart')
    # Normal supervisor shutdown clears its own singleton record. An empty record
    # is not a process identity; confirm the registered task is idle before start.
    end=time.monotonic()+15
    while True:
        task_state=subprocess.check_output(['powershell','-NoProfile','-Command',f"[string](Get-ScheduledTask -TaskName '{TASK}').State"],text=True).strip()
        if task_state=='Ready':break
        if task_state!='Running' or time.monotonic()>=end:raise RuntimeError('registered task is not ready: '+task_state)
        time.sleep(.2)  # allow only the observed exiting supervisor's task wrapper to settle
    SV.control(CANON,pause=True,stop=False)
    subprocess.run(['powershell','-NoProfile','-Command',f"Start-ScheduledTask -TaskName '{TASK}'"],check=True)
    end=time.monotonic()+30
    while time.monotonic()<end:
        after=s.get('supervisor/instance') or {}
        if after.get('owner')!=prior.get('owner') and B.identity_state(after)=='alive':
            return dict(after=after,control=s.get('supervisor/control'),task=TASK,observed_alive=True)
        time.sleep(.2)
    raise RuntimeError('registered supervisor did not return alive/paused')

def drive(args):
    checked(); sc=scenario(); s=Store(CANON)
    result=dict(job_id=sc['job_id'],until=args.until,started_at=time.time())
    try:
        result['before']=s.get(SW.JOB+sc['job_id'])
        result['stop']=stop_observed(s)
        try:
            SV.control(CANON,pause=False,stop=True)
            # Existing source workflow, one selected canonical task; no second supervisor.
            result['after']=SW.run_job(s,sc['job_id'],until=args.until)
        finally:
            SV.control(CANON,pause=True,stop=True)
            try: result['restart']=restart_held(s)
            except Exception as exc:
                result['restart_error']=repr(exc)
                save('p05-drive-failure-'+str(time.time_ns())+'.json',result)
                raise
        result['pending']=[p for p in HB.pending_requests(s) if p['task_id']==sc['job_id']]
        result['receipt']=save('p05-drive-'+str(time.time_ns())+'.json',result)
        return {k:result[k] for k in ('job_id','until','receipt')} | dict(state=result['after']['state'],blocker=result['after'].get('blocker'),pending=[{k:p[k] for k in ('invocation_id','route','request_ref')} for p in result['pending']])
    finally:s.close()

def packet(args):
    checked(); sc=scenario(); s=Store(CANON)
    try:
        pending=[p for p in HB.pending_requests(s) if p['task_id']==sc['job_id']]
        assert len(pending)==1,pending
        p=pending[0]; art=s.read_artifact(p['request_ref']); native=art['native_request']; source=Path(native['workspace'])
        # T3 owns its execution surface. The worker reads this pinned source and returns file contents;
        # no shell-created child checkout, worktree or second source writer is needed.
        result_file=OUT/('p05-'+args.phase+'-native-result.json')
        if result_file.exists(): raise RuntimeError('result exists; never overwrite a native proposal')
        assert sha(source/'.hive-checks/check_handoff.py')==sc['public_checker_sha256']
        text=s.read_artifact(art['packet_text_ref'])['text']
        out=dict(pending=p,artifact=art,task_text=text,read_only_source_root=str(source),result_file=str(result_file),
                 context=TC.show(s,sc['job_id']),classification='T3 owns native session; HIVE only records callback')
        path=save('p05-'+args.phase+'-host-packet.json',out)
        return dict(packet=path,job_id=sc['job_id'],invocation_id=p['invocation_id'],native_request_digest=p['native_request_digest'],read_only_source_root=str(source),result_file=str(result_file),route=p['route'])
    finally:s.close()

def supply(args):
    checked(); pkt=json.loads((OUT/('p05-'+args.phase+'-host-packet.json')).read_bytes())
    obs=json.loads((OUT/('p05-'+args.phase+'-native-receipts.json')).read_bytes())
    st=obs['status']; assert st['status']=='completed' and not st['hasPendingChildRuns'] and not obs['thread']['activeRunId']
    result=json.loads(Path(pkt['result_file']).read_bytes())
    assert result['request_digest']==pkt['pending']['native_request_digest']
    receipts=dict(delegate=dict(task_id=st['taskId'],child_thread_id=st['childThreadId'],provider=st['providerInstanceId'],model=st['executedModel']),
        read=dict(child_thread_id=st['childThreadId'],final_json=result,turn=obs['recentRuns'][0]['ordinal'],event_cursor=obs['cursor'],usage=None,usage_semantics='Subscription native tokens/cache unreported; unknown'),
        control=[dict(action='observe_completed',task_id=st['taskId'],ack=dict(status=st['status'],activeRunId=None,run_id=st['childRunId']))])
    s=Store(CANON)
    try:
        before=s.get(SW.JOB+pkt['pending']['task_id'])
        first=HB.supply_host_result(s,pkt['pending']['invocation_id'],receipts)
        if not first.get('accepted'):
            out=dict(first=first,receipts=receipts,result_sha256=sha(pkt['result_file']),unchanged_task=s.get(SW.JOB+pkt['pending']['task_id'])==before)
            save('p05-'+args.phase+'-callback.json',out)
            return out
        duplicate=HB.supply_host_result(s,pkt['pending']['invocation_id'],receipts)
        assert first.get('accepted') and duplicate.get('duplicate'),(first,duplicate)
        assert s.get(SW.JOB+pkt['pending']['task_id'])==before,'callback must not apply effects'
        out=dict(first=first,duplicate=duplicate,receipts=receipts,result_sha256=sha(pkt['result_file']),unchanged_task=True)
        save('p05-'+args.phase+'-callback.json',out)
        return dict(first=first,duplicate=duplicate,unchanged_task=True)
    finally:s.close()

if __name__=='__main__':
    ap=argparse.ArgumentParser(); sub=ap.add_subparsers(dest='command',required=True)
    sub.add_parser('initialize')
    p=sub.add_parser('drive');p.add_argument('--until')
    for cmd in ('packet','supply'):
        p=sub.add_parser(cmd);p.add_argument('phase',choices=['phase1','phase1retry','phase2'])
    a=ap.parse_args(); print(json.dumps({'initialize':initialize,'drive':drive,'packet':packet,'supply':supply}[a.command](a),indent=2))
