"""Qualify the installed local harness on the already-pinned historical source input.

This is an owned native qualification, not another source job or task authority.
The ordinary HIVE source delivery is sj-0ca26f96a515. No live source is edited.
"""
import hashlib, json, os, subprocess, sys, time, uuid
from pathlib import Path

from hive import harness_adapter as H, harness_bridge as HB, harness_proxy as HP
from hive import resource_leases as R, disk_admission as D, body_jobs as B
from hive.storage import Store, _start_token

ROOT = Path('C:/hive-work/cmp')
OUT = ROOT / 'build/engine-20261204/cohesive'
CANON = 'C:/hive-work/demo/c5d'
BASE_JOB = 'sj-eca60817cde4'
SOURCE = Path('C:/hive-jobs') / BASE_JOB / 'work'
CHECKER = ROOT / 'build/engine-20261204/autonomous/check_maintenance_history_source.py'
PIN = '2458bcccf6943087690bc191eedfdbe127d5aa5791099266ec4077b76c4118b5'
CHECK_PIN = 'cce8a5c2b1f5967c26cb19278180b5370953f89c2f523ee5357cd39f9bc817e0'

def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def main():
    assert Path.cwd().resolve() == ROOT.resolve()
    assert subprocess.check_output(['git','branch','--show-current'],cwd=ROOT,text=True).strip() == 'build/prototype'
    assert sha(SOURCE/'src/hive/supervisor.py') == PIN
    assert sha(CHECKER) == sha(SOURCE/'.hive-checks/check_maintenance_history_source.py') == CHECK_PIN
    c = json.loads((OUT/'p03-runtime-v3.contract.json').read_bytes())
    report_hold = D.reserve(CANON,'p03-native-qualification-report:'+str(time.time_ns()),[
        dict(path=str(OUT),bytes=8<<20,kind='output',observe_growth=False),
        dict(path=CANON,bytes=4<<20,kind='output',observe_growth=False)])
    s = Store(CANON)
    tag = 'p03-opencode-qualification-'+uuid.uuid4().hex[:10]
    dest = OUT/(tag+'.json')
    receipt = dict(classification='real installed OpenCode + resident model qualification; not a new ordinary source-job delivery',
                   ordinary_source_delivery='sj-0ca26f96a515', source_job_input=BASE_JOB,
                   contract_sha256=sha(OUT/'p03-runtime-v3.contract.json'), report_disk_rid=report_hold['rid'])
    try:
        owner = s.get('supervisor/instance'); control = s.get('supervisor/control') or {}
        assert control.get('pause') is True, 'canonical owner must remain cooperatively paused during qualification'
        assert not R.status(CANON)['physical_holds'], 'unknown upstream holds remain charged'
        old = s.get('source/job/'+BASE_JOB); assert old['state'] == 'FAILED'
        source_job_hash = H.sha(H.canon(old))
        pkt = s.read_artifact(old['steps']['packet#3']['receipt']['packet_ref'])
        pkt = dict(pkt, messages=[dict(m) for m in pkt['messages']])
        for m in pkt['messages']:
            if m.get('role') == 'user':
                m['content'] += '\nCurrent environment repair: the native child has an admitted Windows home and AppData. Use exact workspace-relative paths. Read src/hive/storage.py and src/hive/operator_runtime.py before editing. Do not change those APIs or the checker.\n'
        revision = 'r3'
        if '--placement-first' in sys.argv:
            revision = 'r4'
            # Changed causal packet, not another identical attempt. Only exposed historical diagnosis is used.
            pkt = dict(messages=[dict(role='user',content=c['objective']+'\n\n'+'\n'.join(c['constraints'])+'''
Previous exposed attempt failed: it inserted history preservation by rec.update near completion (line 628), outside the initial owner-fenced transaction, and broke the try/except indentation. That location is causally too late: the old persisted snapshot has already been overwritten at the initial self.s.set(key, rec).
Work from this fresh defective base. FIRST read src/hive/supervisor.py starting at line 600 for 55 lines. Find the INITIAL with O._txn(self.s) block, the self._owns() check, and the FIRST self.s.set(key, rec). That initial transaction is the only place to preserve the existing persisted value before replacement. Keep all later completion/exception/cadence code unchanged. Do not save the new local rec as if it were the old persisted record.
Then read Store.get/Store.set in src/hive/storage.py at lines 200-208, and use grep to locate def _txn in src/hive/operator_runtime.py and read that function. Limit reads to these relevant regions. Copy exact leading spaces from the target block when using edit. Do not copy display line numbers.
After the edit run the declared immutable checker. A tool status of completed only means the command ran: inspect its exit code and output. After ANY further edit, run that checker again. Finish only after the LAST edit has a passing checker; if it fails, fix only _maintenance and retry the same declared check. Never change the checker or unrelated files.
''')])
        cmds = tuple(HB.check_commands(c))
        packet = HB.packet_text(c,pkt,tag,tag+'/'+revision+'/repair',int(revision[1:]),cmds,HB.read_only_files(c,SOURCE,c['harness']['read_files']))
        identity = dict(pid=os.getpid(),token=_start_token(os.getpid()))
        req = H.request_from_source(task_id=tag,requirement_revision=revision,operation_id=tag+'/'+revision+'/repair',
            invocation_id=uuid.uuid4().hex,source_dir=SOURCE,allowed_files=c['allowed_files'],packet_ref=old['steps']['packet#3']['receipt']['packet_ref'],
            packet_text=packet,route='opencode-local',fence=dict(owner=tag,generation=1),deadline_ts=time.time()+900)
        inv = Path(c['harness']['state_root'])/'inv'/req.invocation_id
        receipt.update(request=req.body(),request_digest=req.digest,packet_text=packet,source_owner=identity,canonical_supervisor=owner,
                       native_demands=H.disk_demands(inv,workspace_bytes=H.tree_bytes(SOURCE),store_root=CANON),
                       source_before={p.relative_to(ROOT).as_posix():sha(p) for p in (ROOT/'src/hive').glob('*.py')})
        dest.write_text(json.dumps(receipt,indent=2),encoding='utf-8')
        print(json.dumps(dict(receipt=str(dest),invocation=req.invocation_id,state='PREPARED',demands=receipt['native_demands'])),flush=True)
        route = H.OpenCodeRoute(state_root=c['harness']['state_root'],admission=HP.ResourceAdmission(CANON,model_id=H.MODEL_ID,context_length=32768,sdk_root=c['harness']['sdk_root']),
            packet_text=packet,check_commands=cmds,context_length=32768,max_out=4096,call_timeout_s=180,disk=(CANON,False),global_paths=tuple(c['harness']['global_paths']))
        base = {p:(SOURCE/p).read_bytes().decode('utf-8') for p in req.allowed_files}
        def current():
            assert B.identity_state(identity) == 'alive'
            assert H.sha(H.canon(s.get('source/job/'+BASE_JOB))) == source_job_hash
            return H.current_of(req)
        verdict,res = H.execute(req,lambda r:route(r,source_dir=SOURCE),current=current,evidence_dir=inv/'evidence',base_texts=base)
        receipt.update(verdict=verdict,result=res,source_input_unchanged=H.sha(H.canon(H.tree_hashes(SOURCE)))==req.source_tree_hash,
                       source_job_unchanged=H.sha(H.canon(s.get('source/job/'+BASE_JOB)))==source_job_hash)
        assert receipt['source_input_unchanged'] and receipt['source_job_unchanged']
        tool_events=[]
        for line in (inv/'events.jsonl').read_text(encoding='utf-8').splitlines():
            try: event=json.loads(line)
            except ValueError: continue
            if event.get('type')=='tool_use': tool_events.append(event['part'])
        last_edit=max((i for i,e in enumerate(tool_events) if e.get('tool') in ('edit','write')),default=-1)
        checks_after=[e for i,e in enumerate(tool_events) if i>last_edit and e.get('tool')=='bash']
        receipt['native_final_check_passed']=bool(checks_after and checks_after[-1].get('state',{}).get('metadata',{}).get('exit')==0)
        # Independently rerun the immutable public checker after freezing the model candidate.
        if verdict == 'CURRENT' and res['status'] == 'OK':
            ws=inv/'workspace'; frozen=sha(ws/'src/hive/supervisor.py')
            check_hold = D.reserve(CANON,tag+':independent-public-check',[
                dict(path=str(inv/'independent-check'),bytes=16<<20,kind='temp'),dict(path=CANON,bytes=4<<20,kind='output',observe_growth=False)])
            outcome='unknown'
            try:
                temp=inv/'independent-check';temp.mkdir()
                cp=subprocess.run([sys.executable,str(CHECKER),str(ws)],cwd=ws,env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',TEMP=str(temp),TMP=str(temp),TMPDIR=str(temp)),
                    capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=60)
                outcome='ok'
                receipt['independent_public_check']=dict(exit=cp.returncode,stdout=cp.stdout,stderr=cp.stderr,checker_sha256=sha(CHECKER),candidate_sha256=frozen,unchanged=sha(ws/'src/hive/supervisor.py')==frozen)
            finally:
                receipt['independent_check_disk']=D.release(CANON,check_hold['rid'],outcome)
        receipt['source_after']={p.relative_to(ROOT).as_posix():sha(p) for p in (ROOT/'src/hive').glob('*.py')}
        receipt['source_equal']=receipt['source_before']==receipt['source_after']
        dest.write_text(json.dumps(receipt,indent=2),encoding='utf-8')
        print(json.dumps(dict(receipt=str(dest),sha256=sha(dest),status=res['status'],verdict=verdict,usage=res['usage'],independent_check=receipt.get('independent_public_check'))),flush=True)
        return 0 if verdict=='CURRENT' and res['status']=='OK' and receipt['native_final_check_passed'] and receipt.get('independent_public_check',{}).get('exit')==0 else 1
    except BaseException as e:
        receipt.update(error=f'{type(e).__name__}: {e}')
        dest.write_text(json.dumps(receipt,indent=2),encoding='utf-8');raise
    finally:
        s.close();print(json.dumps(dict(report_disk=D.release(CANON,report_hold['rid'],'ok')['state'])),flush=True)

if __name__=='__main__':raise SystemExit(main())
