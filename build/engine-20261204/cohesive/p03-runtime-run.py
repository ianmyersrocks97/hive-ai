"""Ordinary canonical source-job submission/start; existing registered supervisor remains the sole owner."""
import argparse, hashlib, json, os, subprocess, sys, time
from pathlib import Path
from hive import disk_admission as D, source_workflow as S, supervisor as SV, body_jobs as B
from hive.storage import Store

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
CANONICAL = Path('C:/hive-work/demo/c5d')

def emit(value): print(json.dumps(value, indent=2, default=str)); return value

def run(a):
    s = Store(CANONICAL)
    try:
        if a.contract:
            c = json.loads(Path(a.contract).read_bytes())
            j = S.submit(s, c)
        else:
            j = s.get(S.JOB + a.job)
        if j['state'] not in ('QUEUED', 'PAUSED'):
            return emit({'job_id': j['job_id'], 'state': j['state'], 'blocker': j.get('blocker'), 'started': False})
        before = s.get('supervisor/instance') or {}
        SV.control(CANONICAL, pause=False, stop=False)
        if B.identity_state(before) != 'alive':
            if before and B.identity_state(before) != 'dead': raise ValueError('existing supervisor identity is unknown; no new start')
            subprocess.run(['powershell', '-NoProfile', '-Command', "Start-ScheduledTask -TaskName 'HIVE-supervisor-c5d'"], check=True)
        end = time.time() + 45
        while time.time() < end:
            current = s.get(S.JOB + j['job_id'])
            if current['state'] == 'RUNNING':
                inst = s.get('supervisor/instance') or {}
                if current['lease'].get('pid') != inst.get('pid') or current['lease'].get('token') != inst.get('token'):
                    raise ValueError('source job is not owned by the canonical supervisor')
                # Existing control: finish the current source job, then exit at the next supervisor boundary.
                # Source checkpoints use pause/STOP, not this cooperative stop flag.
                stop = SV.control(CANONICAL, stop=True)
                return emit({'job_id': j['job_id'], 'state': current['state'], 'lease': current['lease'],
                             'supervisor': inst, 'cooperative_stop_after_current_job': stop})
            if current['state'] not in ('QUEUED', 'PAUSED'):
                SV.control(CANONICAL, pause=True)
                return emit({'job_id': j['job_id'], 'state': current['state'], 'blocker': current.get('blocker'), 'started': True})
            time.sleep(.05)
        SV.control(CANONICAL, pause=True)
        raise TimeoutError('source job was not claimed by the existing owner')
    finally:
        s.close()

def summary(a):
    s = Store(CANONICAL)
    try:
        j = s.get(S.JOB + a.job)
        steps = {k: {x: v.get(x) for x in ('state', 'tries', 'operation_id', 'outbox_state', 'error', 'receipt')} for k,v in j['steps'].items()}
        result = {k: j.get(k) for k in ('job_id','state','blocker','next_action','requirement_revision','generation','event_cursor','usage','lease','disk_lease','work_lease','placement','delivery')}
        result['steps'] = steps
        result['supervisor_instance'] = s.get('supervisor/instance')
        result['supervisor_control'] = s.get('supervisor/control')
        path = OUT / (f'p03-job-{a.job}-' + str(time.time_ns()) + '.json')
        path.write_text(json.dumps(j, indent=2), encoding='utf-8')
        result['full_job_snapshot'] = str(path)
        return emit(result)
    finally:
        s.close()

def main():
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(dest='command', required=True)
    start = sub.add_parser('run'); choice = start.add_mutually_exclusive_group(required=True)
    choice.add_argument('--contract'); choice.add_argument('--job')
    sub.add_parser('summary').add_argument('--job', required=True)
    a = ap.parse_args()
    lease = D.reserve(CANONICAL, 'p03-coordinator-receipt:' + str(time.time_ns()), [
        dict(path=str(OUT), bytes=8 << 20, kind='output', observe_growth=False),
        dict(path=str(CANONICAL), bytes=8 << 20, kind='output', observe_growth=False)])
    try:
        result = {'run': run, 'summary': summary}[a.command](a)
        path = OUT / ('p03-runtime-' + a.command + '-' + str(time.time_ns()) + '.json')
        path.write_text(json.dumps({'command': vars(a), 'result': result, 'disk_rid': lease['rid']}, indent=2), encoding='utf-8')
        print(json.dumps({'receipt':str(path), 'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}))
    finally:
        print(json.dumps({'disk_rid':lease['rid'],'state':D.release(CANONICAL,lease['rid'],'ok')['state']}))

if __name__ == '__main__': main()
