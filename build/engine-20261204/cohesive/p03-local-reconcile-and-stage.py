"""Reconcile observed exited work; freeze manifests of disposable no-send workspace copies."""
import hashlib, json, subprocess, time
from pathlib import Path
from hive import disk_admission as D, body_jobs as B, harness_adapter as HA
from hive.storage import Store

ROOT='C:/hive-work/demo/c5d';OUT=Path(__file__).resolve().parent
INVS=('e501ed87b1c54de1a333a46cb6402910','e52db55616bb4b9cb9b27efcac998820','4a20cb825d0f41bc933d3e19a62874e3','97b897327a3d4acd85cd7398c0c647cc','5c7ed390a2ae445e862cf3b42393b20b')
sha=lambda b:hashlib.sha256(b).hexdigest()

def main():
    l=D.reserve(ROOT,'p03-reconcile-local:'+str(time.time_ns()),[dict(path=str(OUT),bytes=8<<20,kind='output',observe_growth=False),dict(path=ROOT,bytes=4<<20,kind='output',observe_growth=False)])
    s=Store(ROOT)
    try:
        job=s.get('source/job/sj-eca60817cde4');assert job['state']=='FAILED' and B.identity_state(job['lease'])=='dead'
        procs=json.loads(subprocess.run(['powershell','-NoProfile','-Command','Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,Name,CommandLine | ConvertTo-Json -Depth 3'],capture_output=True,text=True,encoding='utf-8',check=True).stdout)
        all_ids=INVS+('d801f985a2cf41a2a52fcb54bf7505a6',)
        assert not [p for p in procs if any(i in (p.get('CommandLine') or '') for i in all_ids)]
        evidence=[];disposable=[]
        for iid in all_ids:
            folder=Path('D:/hive-work/harness/inv')/iid
            rb=(folder/'result.json').read_bytes();r=json.loads(rb)
            rows=[json.loads(x) for x in (folder/'proxy-ledger.jsonl').read_text(encoding='utf-8').splitlines()]
            last={x['ordinal']:x for x in rows};assert r['native']['exit'] in (0,1) and r['status']=='FAILED'
            assert all(x['state'] in ('REFUSED','DONE') and not x.get('settle_error') for x in last.values())
            for rid in r['actual'].get('lease_ids',[]):assert s.get('resources/lease/'+rid)['state']=='SETTLED'
            holds=[s.get('resources/disk/'+rid) for rid in s.get('resources/disk-index',[])]
            own=[h for h in holds if any(iid in d['path'] for d in h['demands'])]
            assert own and all(h['state']=='RELEASED' for h in own), (iid,own)
            evidence.append(dict(invocation=iid,result_sha256=sha(rb),native_exit=r['native']['exit'],status=r['status'],usage=r['usage'],disk_holds=[{'rid':h['rid'],'state':h['state']} for h in own]))
            if iid in INVS:
                assert all(x['state']=='REFUSED' for x in rows) and r['edits'] is None
                workspace=(folder/'workspace').resolve();assert workspace.parent==folder.resolve() and workspace.name=='workspace'
                manifest=HA.tree_hashes(workspace)
                original=Path('C:/hive-jobs')/r['task_id']/'work'
                expected=HA.tree_hashes(original)
                if '.hive/task.md' in manifest: expected['.hive/task.md']=manifest['.hive/task.md']
                assert manifest==expected, iid
                disposable.append(dict(invocation=iid,path=str(workspace),manifest=manifest,manifest_sha256=HA.sha(HA.canon(manifest)),verified_no_effect=True))
        hold=s.get('resources/disk/'+job['disk_lease'])
        rec=dict(job_id=job['job_id'],prior_source_owner=job['lease'],owner_observed_dead=True,no_matching_native_processes=True,invocations=evidence,prior_source_hold=hold,disposable_workspace_copies=disposable)
        path=OUT/'p03-local-failure-reconciliation.json';path.write_text(json.dumps(rec,indent=2),encoding='utf-8')
        if hold['state']!='RELEASED':
            released=D.confirm_released(ROOT,hold['rid'],'authorized P02/P03 coordinator','Every native child exited, every dispatched request settled with usage, all native disk holds RELEASED, no matching writer process. Evidence '+str(path))
            rec['source_release']={'rid':released['rid'],'state':released['state']}
            path.write_text(json.dumps(rec,indent=2),encoding='utf-8')
        c=json.loads((OUT/'p03-runtime-v2.contract.json').read_bytes())
        c['workdir_root']='D:/hive-jobs'
        c['runtime_retest']['previous_jobs'].append(job['job_id'])
        c['runtime_retest']['integration_revision']='v3: native Windows Python home resolves to the admitted invocation home; exact relative path guidance. v2 real read/edit/check failed at environment import, then forbidden edit was rejected. No checker or scope weakening.'
        c['constraints'].append('Use exact workspace-relative paths such as src/hive/supervisor.py. Never abbreviate an absolute invocation path. Do not alter resource_leases.py or the checker to work around an environment problem; report that problem. Read the named API files before editing.')
        contract=OUT/'p03-runtime-v3.contract.json';contract.write_text(json.dumps(c,indent=2),encoding='utf-8')
        print(json.dumps({'receipt':str(path),'workspace_count':len(disposable),'source_release':rec.get('source_release'),'contract':str(contract),'contract_sha256':sha(contract.read_bytes())}))
    finally:
        s.close();print(json.dumps({'rid':l['rid'],'state':D.release(ROOT,l['rid'],'ok')['state']}))

if __name__=='__main__':main()
