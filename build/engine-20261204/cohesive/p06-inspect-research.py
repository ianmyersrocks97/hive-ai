"""Read-only trace of actual P06 research, claims, action bindings and checked procedures."""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import time

OUT = Path(__file__).resolve().parent
STORE = Path('C:/hive-work/demo/c5d')


def inspect(jobs):
    db = sqlite3.connect((STORE / 'hive.sqlite3').as_uri() + '?mode=ro', uri=True)
    db.execute('BEGIN')
    def get(key, default=None):
        row = db.execute('select value from kv where key=?', (key,)).fetchone()
        return json.loads(row[0]) if row else default
    def artifact(ref):
        path = (STORE / ref).resolve()
        assert path.is_relative_to(STORE.resolve() / 'artifacts') and path.suffix == '.json'
        raw = path.read_bytes()
        assert hashlib.sha256(raw).hexdigest() == path.stem
        return json.loads(raw)
    records, cids, pids = [], set(), set()
    for jid in jobs:
        job = get('workorder/job/' + jid)
        definition = artifact(job['definition_ref'])
        comp = job['composition']
        evidence = []
        for ref in comp['evidence']:
            e = artifact(ref)
            evidence.append({'ref':ref, **{k:e.get(k) for k in ('source','resolved_source','canonical_origin','sha256','rendered_sha256',
                'retrieved_at','source_date','bytes','status','evidence_schema','supporting_passages')}})
        cids.update(comp.get('claims', [])); cids.update(comp.get('retrieved_claims', []))
        requests = []
        for key, call in comp['calls'].items():
            request = artifact(call['request_ref'])
            payload = json.loads(request['messages'][1]['content'])
            requests.append({'key':key,'state':call['state'],'request_ref':call['request_ref'],
                'role':request['role'],'payload_bytes':len(request['messages'][1]['content'].encode('utf-8')),
                'shown_claims':payload.get('claims',[]),'shown_procedures':payload.get('retrieved_procedures',[]),
                'evidence_refs':[e['evidence_ref'] for e in payload.get('evidence',[])],
                'reply':artifact(call['reply_ref']) if call.get('reply_ref') else None,
                'usage':call.get('usage'),'lease':call.get('lease')})
        actions = []
        for step in job['steps']:
            for a in step['attempts']:
                packet = artifact(a['packet_ref'])['packet']
                research = packet.get('research_basis')
                actions.append({'action':a['action'],'state':a['state'],'operation_id':a.get('operation_id'),
                    'invocation_id':a.get('invocation_id'),'packet_ref':a['packet_ref'],'research':research,
                    'basis':artifact(research['ref']) if research else None,'observation_ref':a.get('observation_ref')})
        procedure = artifact(comp['retained_update']) if comp.get('retained_update') else None
        if procedure: pids.add(procedure['procedure_id'])
        records.append({'job_id':jid,'state':job['state'],'blocker':job.get('blocker'),'definition_ref':job['definition_ref'],
            'order':definition['order'],'generation':job.get('generation'),'history':job['history'],
            'evidence':evidence,'requests':requests,'actions':actions,'procedure':procedure,
            'refreshed_claims':comp.get('refreshed_claims',[]),'refused_claims':comp.get('refused_claims',[]),
            'declined_reuse':comp.get('declined_reuse',[]),'reuse_kind':comp.get('reuse_kind'),
            'episode_ref':comp.get('episode_ref')})
    claim_heads, procedure_heads = get('memory/claims',{}), get('memory/procedures',{})
    claims = {cid:{'head':claim_heads[cid],'versions':[{'ref':r,'record':artifact(r)} for r in claim_heads[cid]['versions']]}
              for cid in sorted(cids) if cid in claim_heads}
    procedures = {pid:{'head':procedure_heads[pid],'versions':[{'ref':r,'record':artifact(r)} for r in procedure_heads[pid]['versions']]}
                  for pid in sorted(pids) if pid in procedure_heads}
    db.close()
    return {'at':time.time(),'classification':'read-only canonical trace; no replay, semantic certification or new model call',
            'jobs':records,'claims':claims,'procedures':procedures}


if __name__ == '__main__':
    ap=argparse.ArgumentParser();ap.add_argument('jobs',nargs='+');args=ap.parse_args()
    result=inspect(args.jobs)
    path=OUT/('p06-research-trace-'+str(time.time_ns())+'.json')
    path.write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps({'receipt':str(path),'jobs':[{k:j.get(k) for k in ('job_id','state','blocker','reuse_kind')} for j in result['jobs']],
        'claims':[{k:h['head'].get(k) for k in ('claim_id','version','assertion','status')} for h in result['claims'].values()],
        'procedures':[{k:h['head'].get(k) for k in ('procedure_id','version','actions')} for h in result['procedures'].values()]}))
