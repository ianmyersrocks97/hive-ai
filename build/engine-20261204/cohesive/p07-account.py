"""P07 read-only canonical/native accounting; write one admitted report, never infer unknown usage."""
import hashlib
import json
import sqlite3
import time
from pathlib import Path

OUT = Path(__file__).resolve().parent
CANON = Path('C:/hive-work/demo/c5d')

def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    con = sqlite3.connect((CANON/'hive.sqlite3').as_uri()+'?mode=ro', uri=True)
    con.execute('BEGIN')
    def get(k, default=None):
        row = con.execute('SELECT value FROM kv WHERE key=?',(k,)).fetchone()
        return json.loads(row[0]) if row else default
    ids = set(json.loads((OUT/'p07-runtime-state.json').read_bytes())['jobs'])
    for jid in list(ids):
        job=get('workorder/job/'+jid) or {}
        ids.update(n['child_job_id'] for n in (job.get('graph') or {}).get('nodes',{}).values() if n.get('child_job_id'))
    jobs=[];calls=[]
    for jid in sorted(ids):
        source=jid.startswith('sj-')
        j=get(('source/job/' if source else 'workorder/job/')+jid)
        log=CANON/'output/workorders'/jid/'model/model_calls.jsonl'
        observed=[json.loads(x) for x in log.read_text(encoding='utf-8').splitlines() if x.strip()] if log.exists() else []
        calls += observed
        jobs.append({'job_id':jid,'state':j['state'],'requirement_revision':j.get('requirement_revision'),
                     'blocker':j.get('blocker'),'usage':j.get('usage'),'kind':j.get('kind'),
                     'steps':j.get('steps'),'history':j.get('history'),
                     'actual_gateway_log_entries':len(observed),'gateway_log':str(log) if log.exists() else None,
                     'gateway_log_sha256':sha(log) if log.exists() else None})
    start=json.loads((OUT/'p07-coordinator-admission.json').read_bytes())['reserved_at']
    leases=[get('resources/lease/'+i) for i in get('resources/index',[])]
    newleases=[r for r in leases if r.get('reserved_at',0)>=start]
    initial_path=OUT.parent/'autonomous/operational-snapshots/cohesive-p07-audit-1796514415730049400/snapshot.json'
    initial=json.loads(initial_path.read_bytes())['canonical']['global_usage']
    usage=get('resources/usage')
    maintenance=get('supervisor/maintenance/31')
    con.close()
    runs={};native_files=[]
    for name in ('p07-descriptor-native-completion.json','p07-speech-native-completion.json',
                 'p07-integration-repair2-native-completion.json','p07-unity-c-native-completion.json',
                 'p07-viewer-js-native-receipts.json','p07-viewer-css-v1-native-receipts.json','p07-viewer-css-v2-native-receipts.json'):
        p=OUT/name;d=json.loads(p.read_bytes())
        if 'thread_read' in d:
            v=d['thread_read']['value'];d=v.get('structuredContent') or json.loads(v['content'][0]['text'])
        rows=d.get('runs',d.get('recentRuns',[]))
        for r in rows:
            if r['runId'] in runs:assert runs[r['runId']]==r
            runs[r['runId']]=r
        native_files.append({'path':str(p),'sha256':sha(p),'run_count':len(rows)})
    packets=[]
    for label in ('js','css-v1','css-v2'):
        p=OUT/('p07-viewer-'+label+'-host-packet.json');d=json.loads(p.read_bytes());b=d['task_text'].encode('utf-8')
        result=OUT/('p07-viewer-'+label+'-native-result.json')
        packets.append({'label':label,'packet_path':str(p),'packet_file_bytes':p.stat().st_size,'packet_sha256':sha(p),
                        'actual_task_text_bytes':len(b),'actual_task_text_sha256':hashlib.sha256(b).hexdigest(),
                        'result_bytes':result.stat().st_size,'result_sha256':sha(result)})
    tests=[]
    for p in OUT.glob('p07-*.json'):
        try:d=json.loads(p.read_bytes())
        except (ValueError,OSError):continue
        if all(k in d for k in ('argv','exit','same_source','disk_rid','source_before')):
            tests.append({'path':str(p),'sha256':sha(p),'exit':d['exit'],'same_source':d['same_source'],'argv':d['argv'],'disk_rid':d['disk_rid']})
    browser=[]
    for name in ('p07-e2e-a','p07-e2e-b','p07-e2e-c'):
        p=OUT/name/'report.json';r=json.loads(p.read_bytes())['run']
        browser.append({'path':str(p),'sha256':sha(p),'status':r['status'],'summary':r['summary'],'usage':r.get('usage'),'started_at':r['startedAt'],'finished_at':r['finishedAt']})
    report={'schema':'hive-p07-observed-accounting-v1','at':time.time(),'window_start':start,
            'jobs':jobs,'canonical_gateway_log_entries':len(calls),'new_model_resource_leases':newleases,
            'initial_global_usage':initial,'current_global_usage':usage,'global_usage_equal':initial==usage,
            'native_run_receipts':native_files,'actual_native_runs':list(runs.values()),'actual_native_run_count':len(runs),
            'native_tokens':None,'native_cache':None,'native_subscription_usage':None,
            'external_sol_review_usage':'unknown; distinct reviewer turns are not measured provider calls',
            'host_packets':packets,'actual_native_task_text_bytes':sum(p['actual_task_text_bytes'] for p in packets),
            'read_accounting':'Operator/author/reviewer/source hashing and file retrieval bytes unmetered; not counted as source fetches or savings',
            'maintenance_deviation':maintenance,'test_receipts_all_attempts':tests,'browser_runs':browser,
            'extra_provider_spend':0,'scope':'Controlled development qualification only; no general accuracy/efficiency/cache-gain inference. Legacy cached_tokens0 is fallback, not measured cache. Native usage unknown even when job summaries show zero.'}
    p=OUT/('p07-accounting-'+str(time.time_ns())+'.json');p.write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps({'receipt':str(p),'sha256':sha(p),'gateway_log_entries':len(calls),'model_leases':len(newleases),'global_usage_equal':initial==usage,'native_runs':len(runs),'task_text_bytes':report['actual_native_task_text_bytes']}))

if __name__=='__main__':main()
