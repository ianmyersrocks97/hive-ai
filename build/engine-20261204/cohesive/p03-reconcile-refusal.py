"""Reconcile the observed no-send SDK refusal, retaining all failed job and native evidence."""
import json, hashlib, subprocess, time
from pathlib import Path
from hive import disk_admission as D, body_jobs as B
from hive.storage import Store
OUT = Path(__file__).resolve().parent
CANON = 'C:/hive-work/demo/c5d'
lease = D.reserve(CANON, 'p03-refusal-receipt:' + str(time.time_ns()), [
    dict(path=str(OUT), bytes=4 << 20, kind='output', observe_growth=False),
    dict(path=CANON, bytes=4 << 20, kind='output', observe_growth=False)])
try:
    s=Store(CANON)
    try:
        job=s.get('source/job/sj-7e258885e768'); hold=s.get('resources/disk/'+job['disk_lease'])
        assert job['state']=='FAILED' and B.identity_state(job['lease'])=='dead'
        invs=[]
        for name,step in job['steps'].items():
            if name.startswith('propose#'):
                iid=step['receipt']['invocation_id']; folder=Path('D:/hive-work/harness/inv')/iid
                result=json.loads((folder/'result.json').read_bytes())
                ledger=[json.loads(x) for x in (folder/'proxy-ledger.jsonl').read_text().splitlines()]
                assert result['native']['exit']==1 and result['status']=='FAILED'
                assert ledger and all(x['state']=='REFUSED' for x in ledger)
                invs.append(dict(invocation_id=iid, result_path=str(folder/'result.json'),
                    result_sha256=hashlib.sha256((folder/'result.json').read_bytes()).hexdigest(),
                    native_exit=result['native']['exit'], all_requests_refused_before_send=True, request_count=len(ledger)))
        assert len(invs)==3
        proc_json=subprocess.run(['powershell','-NoProfile','-Command',
            'Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,Name,CommandLine | ConvertTo-Json -Depth 3'],
            capture_output=True,text=True,encoding='utf-8',check=True).stdout
        procs=json.loads(proc_json)
        matches=[p for p in procs if any(i['invocation_id'] in (p.get('CommandLine') or '') for i in invs)
                 or 'C:\\hive-jobs\\sj-7e258885e768' in (p.get('CommandLine') or '')]
        assert not matches, matches
        evidence=dict(job_id=job['job_id'], job_state=job['state'], prior_owner=job['lease'], prior_owner_observed='dead',
            invocations=invs, no_matching_native_processes=True, usage=job['usage'], prior_hold=hold)
        path=OUT/'p03-sdk-refusal-reconciliation.json'
        path.write_text(json.dumps(evidence,indent=2),encoding='utf-8')
        released=D.confirm_released(CANON,hold['rid'],'authorized P02/P03 coordinator',
            'All three owned OpenCode result receipts record native exit 1, every proxy ledger record is pre-send REFUSED, no matching native process remains, and the canonical owner exited. Proof: '+str(path))
        evidence['release']=dict(rid=released['rid'],state=released['state'])
        path.write_text(json.dumps(evidence,indent=2),encoding='utf-8')
        c=json.loads((OUT/'p03-runtime.contract.json').read_bytes())
        c['harness']['sdk_root']='C:/hive-tools'
        c['runtime_retest']['previous_jobs'].append(job['job_id'])
        c['runtime_retest']['integration_revision']='v2: installed SDK2.1.0 explicitly bound; capture temp is in admitted invocation; missing SDK refuses before intent. Previous run made zero model calls.'
        new=OUT/'p03-runtime-v2.contract.json'
        new.write_text(json.dumps(c,indent=2),encoding='utf-8')
        print(json.dumps(dict(reconciliation=str(path),release=evidence['release'],contract=str(new),sha256=hashlib.sha256(new.read_bytes()).hexdigest())))
    finally:s.close()
finally:print(json.dumps(dict(receipt_hold=D.release(CANON,lease['rid'],'ok')['state'])))
