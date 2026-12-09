"""Read-only P06 accounting from canonical jobs, immutable fetches and actual gateway logs.

Counts every log entry, including failed/cancelled calls, without inferring absent
cache fields or adding reasoning tokens twice. Native subscription usage remains
separate and unknown. Writes only its admitted coordinator report.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import time

OUT = Path(__file__).resolve().parent
CANON = Path('C:/hive-work/demo/c5d')


def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def counted(rows, field):
    values = [r.get('usage', {}).get(field) for r in rows]
    known = [x for x in values if type(x) is int]
    return dict(total=sum(known) if len(known) == len(values) else None,
                known_sum=sum(known), known_entries=len(known), unknown_entries=len(values)-len(known))


def inspect(jid, get):
    job = get('workorder/job/' + jid)
    assert job, jid
    comp = job['composition']
    evidence = [json.loads((CANON / r).read_bytes()) for r in comp['evidence']]
    log = CANON / 'output/workorders' / jid / 'model/model_calls.jsonl'
    calls = [json.loads(line) for line in log.read_text(encoding='utf-8').splitlines() if line.strip()] if log.exists() else []
    request_meta = [{k:r.get(k) for k in ('status','model','response_model','provider_request_id','request_sha256','request_bytes',
                                         'request_path','usage','cache_count_available','latency_s','stats','runtime','model_info')}
                    for r in calls]
    # Detailed counters count as known only if explicitly present (0 is a value).
    cache = [r.get('usage', {}).get('prompt_tokens_details', {}).get('cached_tokens') for r in calls]
    actual_leases = [get('resources/lease/'+rid) for rid in get('resources/index', [])
                     if get('resources/lease/'+rid).get('op_key','').startswith(jid+':')]
    artifacts = [a for step in job['steps'] for a in step['attempts']]
    return dict(job_id=jid, state=job['state'], blocker=job.get('blocker'), canonical_usage=job['usage'], composition_usage=comp['usage'],
                request_log=str(log) if log.exists() else None, request_log_sha256=sha(log) if log.exists() else None,
                actual_gateway_log_entries=len(calls), calls=request_meta,
                prompt_tokens=counted(calls,'prompt_tokens'), completion_tokens=counted(calls,'completion_tokens'),
                request_bytes=sum(r['request_bytes'] for r in calls) if all(type(r.get('request_bytes')) is int for r in calls) else None,
                cached_input_tokens=sum(cache) if all(type(x) is int for x in cache) else None,
                reasoning_accounting='Already included in completion tokens; not added again',
                fetch_successes=len(evidence), fetch_failures=len(comp.get('failed_reads',[])),
                fetched_raw_bytes=sum(r['bytes'] for r in evidence), fetched_refs=comp['evidence'], failed_reads=comp.get('failed_reads',[]),
                repeated_exact_fetch_refs=len(evidence)-len(set(comp['evidence'])),
                excluded_read_work='Source freshness hashes, operator/worker/reviewer reads are unmetered and excluded from fetched_raw_bytes',
                attempts=[{k:a.get(k) for k in ('state','action','operation_id','invocation_id','packet_ref','observation_ref')} for a in artifacts],
                leases=actual_leases, native_tokens=None, native_cache=None, extra_provider_spend=0)


def main():
    ap=argparse.ArgumentParser();ap.add_argument('jobs',nargs='+');a=ap.parse_args()
    assert len(a.jobs)==len(set(a.jobs)), 'explicit unique canonical job ids required'
    conn=sqlite3.connect((CANON/'hive.sqlite3').as_uri()+'?mode=ro',uri=True);conn.execute('BEGIN')
    def get(k,default=None):
        row=conn.execute('SELECT value FROM kv WHERE key=?',(k,)).fetchone()
        return json.loads(row[0]) if row else default
    results=[inspect(j,get) for j in a.jobs];conn.close()
    report=dict(schema='hive-p06-observed-accounting-v1',at=time.time(),jobs=results,
                useful_verified_tasks=sum(x['state']=='VERIFIED' for x in results),
                actual_gateway_log_entries=sum(x['actual_gateway_log_entries'] for x in results),
                native_assignments='p06-assignments.json',native_token_cache_subscription_usage=None,
                comparison='Descriptive development-case measurements only; no general accuracy, efficiency or cache-benefit inference')
    p=OUT/('p06-accounting-'+str(time.time_ns())+'.json');p.write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps({'receipt':str(p),'sha256':sha(p),'useful_verified_tasks':report['useful_verified_tasks'],
                      'actual_gateway_log_entries':report['actual_gateway_log_entries']}))


if __name__=='__main__': main()
