"""Read back the actual delivered same-task continuation; never replay its effects."""
import hashlib, http.client, importlib.util, json, os, subprocess, sys, threading, time
from pathlib import Path
from urllib.parse import urlencode
OUT=Path(__file__).resolve().parent
sp=importlib.util.spec_from_file_location('R',OUT/'p05-runtime.py');R=importlib.util.module_from_spec(sp);sp.loader.exec_module(R)
from hive import source_workflow as SW, task_context as TC, harness_bridge as HB
from hive.storage import Store
from hive.console import create_console_server

def main():
    candidate=R.checked();sc=R.scenario();jid=sc['job_id'];s=Store(R.CANON)
    j=s.get(SW.JOB+jid);assert j['state']=='DELIVERED' and j['outcome']=='VERIFIED',j.get('blocker')
    initial=json.loads((OUT/'p05-late-context.json').read_bytes())['before']
    for name in ('prepare','apply#1','check#1','propose#1'):
        assert j['steps'][name]==initial['steps'][name],name+' changed after transfer'
    assert j['steps']['check#2']['receipt']['passed'] and not j['steps']['check#1']['receipt']['passed']
    assert j['requirement_revision']==2 and TC.revision(j)==3
    packet=json.loads((OUT/'p05-phase2-host-packet.json').read_bytes());brief=packet['task_text']
    for text in ('Late acceptance correction','Verifier instructions v2','current_qualifications.py','p05-late-suffix-once',
                 'sj-f37f0b3aa94a/r1/apply#1','a49a758b004a4bddad966ccca02c0ba8','wo-0ab27e440c0e0a7d','sj-0ca26f96a515','wo-530e2eece0b4e727'):
        assert text in brief,text
    assert brief.count('p05-late-suffix-once')==1
    delivery=j['steps']['deliver']['receipt'];ev=s.read_artifact(delivery['evidence_ref']);man=s.read_artifact(delivery['manifest_ref'])
    assert ev['patch_applies_to_pristine'] and ev['rollback_restores_original']
    folder=Path(delivery['deliver_dir']);assert all(R.sha(folder/p)==v for p,v in man['files'].items())
    work=Path(j['steps']['prepare']['receipt']['work']);assert R.sha(work/'.hive-checks/check_handoff.py')==sc['public_checker_sha256']
    # Invoke only the delivered read-only inspector, not any producing operation.
    spec=importlib.util.spec_from_file_location('p05_finished_inspector',work/'tools/verify_handoff.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    current=json.loads((R.SCENARIO/'current-input.json').read_bytes());evidence=Path(current['evidence_path']);exposed=json.loads(evidence.read_bytes())
    actual=module.inspect_handoff(exposed['archive_path'],str(evidence))
    assert actual['verified'] is True and actual['qualification']['public_runs']==1 and actual['qualification']['public_cases']==3
    assert actual['qualification']['side_cache'] is None and actual['qualification']['subscription_usage'] is None
    assert actual['effect_lineage']==exposed['effect_lineage'] and actual['producing_input_manifest']==exposed['producing_input_manifest']
    assert actual['evidence_sha256']==R.sha(evidence) and actual['qualification_source_sha256']==R.sha(exposed['qualification_source'])
    assert {v['path']:v['sha256'] for v in actual['members']}==exposed['members']
    s.close() # Public provenance must resolve after reopening a real Store.
    prov=TC.provenance(R.CANON,jid,artifact_ref=delivery['patch_sha256']);assert prov['artifact']['found']
    producer=next(v for v in prov['artifact']['producers'] if v['step']=='deliver')
    assert producer['attempt']==2 and producer['check_receipt']['passed']
    assert producer['dispatch_basis']['requirement_revision']==2 and producer['dispatch_basis']['context_revision']==3
    assert producer['route']['observed']['provider']=='claudeAgent'
    args=[sys.executable,'-B','-m','hive','--store',str(R.CANON),'task','provenance',jid,'--artifact',delivery['patch_sha256']]
    cli=json.loads(subprocess.run(args,cwd=R.ROOT,env=dict(os.environ,PYTHONPATH=str(R.ROOT/'src'),PYTHONDONTWRITEBYTECODE='1'),capture_output=True,text=True,encoding='utf-8',check=True).stdout)
    h=create_console_server(R.CANON,canonical=True,port=0);t=threading.Thread(target=h.serve_forever,kwargs={'poll_interval':.01},daemon=True);t.start()
    try:
        c=http.client.HTTPConnection('127.0.0.1',h.server_port,timeout=15);c.request('GET','/api/canonical/provenance?'+urlencode({'task':jid,'artifact':delivery['patch_sha256']}),headers={'Authorization':'Bearer '+h.console.token});r=c.getresponse();assert r.status==200;web=json.loads(r.read());c.close()
    finally:h.shutdown();h.server_close();t.join(3)
    assert cli==web and cli['artifact']['found']
    measured=TC.context_work(R.CANON,jid);assert measured['accepted'] and measured['harness_invocations_with_observations']==3 and measured['invocations_without_observations']==[]
    assert measured['usage']['native']['fields']['input_total'] is None and measured['usage']['native']['fields']['cache_read'] is None
    # These are counts per ONE useful accepted task, not an unmeasured speedup claim.
    measured['useful_accepted_tasks']=1;measured['all_actual_native_author_calls']=3
    s=Store(R.CANON);assert s.get(SW.JOB+jid)==j;assert not [p for p in HB.pending_requests(s) if p['task_id']==jid];s.close()
    out=dict(schema='hive-p05-actual-continuation-v1',at=time.time(),source=candidate['source_aggregate_sha256'],task=j,
             original_effects_unchanged=True,current_packet_verified=True,second_packet_sha256=hashlib.sha256(brief.encode()).hexdigest(),
             final_inspection=actual,delivery=delivery,delivery_manifest=man,delivery_evidence=ev,provenance=prov,
             cli_http_provenance_equal=True,context_work=measured,accepted_upstream_effects_replayed=False,
             scope='One unfinished task via native T3 Codex then native T3 Claude host callbacks; portable new-session transfer, no native resume or cache continuity claim')
    R.save('p05-runtime-acceptance.json',out);R.save('p05-context-work.json',measured)
    print(json.dumps(dict(task=jid,state=j['state'],revision=2,patch=delivery['patch'],metrics=measured)))

if __name__=='__main__':main()
