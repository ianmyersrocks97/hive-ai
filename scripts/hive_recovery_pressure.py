"""Opt-in P07/P08/P09 staging pressure using the existing work-order store.

No service restart or live site is changed. The only process deliberately killed
is the worker created by this invocation, after PID/start-token verification.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'src'))


def adapter(mode):
    packet = json.load(sys.stdin)
    if mode == 'verify':
        print(json.dumps({'ok': False, 'discrepancy': 'pressure candidate is not a deliverable', 'facts': {}}))
        return
    Path(packet['artifact']).write_text(json.dumps({'candidate': 'partial', 'case': mode}), encoding='utf-8')
    time.sleep(60)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true', help='submit and run staging work orders')
    parser.add_argument('--ack-kill-owned-worker', action='store_true', help='allow killing only the freshly spawned staging worker')
    parser.add_argument('--store', type=Path, help='existing HIVE Store directory (never creates a new store)')
    parser.add_argument('--run-dir', type=Path, help='new, non-existing evidence directory under build/engine-20261204')
    parser.add_argument('--worker', nargs=2, metavar=('STORE', 'JOB'), help=argparse.SUPPRESS)
    parser.add_argument('--adapter', choices=['kill', 'hang', 'verify'], help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.adapter:
        return adapter(args.adapter)
    if args.worker:
        from hive.work_orders import run_job
        result = run_job(args.worker[0], args.worker[1])
        print(json.dumps({'job_id': result['job_id'], 'state': result['state'], 'blocker': result.get('blocker')}))
        return
    if not args.execute or not args.ack_kill_owned_worker or not args.store or not args.run_dir:
        parser.error('requires --execute --ack-kill-owned-worker --store EXISTING_STORE --run-dir NEW_EVIDENCE_DIR')
    from hive import work_orders as W
    from hive.storage import _start_token
    root = args.store.resolve(strict=True)
    if not (root / 'hive.sqlite3').is_file():
        parser.error('store must already contain hive.sqlite3')
    allowed = (REPO / 'build' / 'engine-20261204').resolve()
    work = args.run_dir.resolve()
    if not work.is_relative_to(allowed) or work == allowed or work.exists() or work.is_relative_to(root) or root.is_relative_to(work):
        parser.error('run-dir must be new, under build/engine-20261204, and outside the store')
    work.mkdir(parents=True)
    source = work / 'input'
    source.mkdir()
    (source / 'index.html').write_text('<!doctype html><title>Staging recovery</title><p>Recovery check.</p>', encoding='utf-8')
    script = str(Path(__file__).resolve())
    caps = {}
    for name, timeout in [('kill', 45), ('hang', 2)]:
        caps['pressure-' + name] = {'file': 'candidate.json', 'expect': 'pressure candidate is never verified',
            'actions': {'run': [sys.executable, script, '--adapter', name]},
            'verify': [sys.executable, script, '--adapter', 'verify'], 'timeout_s': timeout, 'repeat_safe': False}
    registry = work / 'registry.json'
    registry.write_text(json.dumps({'capabilities': caps}, indent=2), encoding='utf-8')
    run_id = uuid.uuid4().hex
    report = {'run_id': run_id, 'store': str(root), 'run_dir': str(work), 'events': [],
              'scope': 'staging work-order worker restart, not a HIVE service restart; no model inference', 'status': 'running'}
    report_path = work / 'report.json'
    def save():
        report_path.write_text(json.dumps(report, indent=2), encoding='utf-8')
    def event(case, **data):
        report['events'].append({'case': case, 'at': time.time(), **data})
        save()
    def submit(cap):
        return W.submit(root, {'goal': f'Staging recovery {cap} {run_id}', 'input': str(source),
                              'steps': [{'capability': cap, 'attempts': 1}], 'wall_s': 120}, registry)
    def spawn(job):
        p = subprocess.Popen([sys.executable, script, '--worker', str(root), job], cwd=str(REPO),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        token = _start_token(p.pid)
        if not token:
            raise RuntimeError('worker identity unavailable: no kill authorized; inspect spawned process')
        event('worker-start', job=job, pid=p.pid, token=token)
        return p, token
    try:
        save()
        job = submit('pressure-kill')
        worker, token = spawn(job['job_id'])
        deadline = time.monotonic() + 35
        while time.monotonic() < deadline:
            current = W.inspect(root, job['job_id'])
            attempts = (current.get('steps') or [{}])[0].get('attempts', [])
            if attempts and attempts[-1].get('state') == 'RUNNING' and Path(attempts[-1]['artifact']).is_file():
                break
            if worker.poll() is not None:
                raise RuntimeError('staging worker exited before candidate appeared')
            time.sleep(.1)
        else:
            raise RuntimeError('staging candidate did not appear; worker not killed')
        if worker.poll() is not None or _start_token(worker.pid) != token:
            raise RuntimeError('worker identity changed: kill refused')
        worker.kill()
        worker.wait(timeout=10)
        event('P07-kill', job=job['job_id'], pid=worker.pid, token=token, exit_code=worker.returncode)
        restarted, _ = spawn(job['job_id'])
        restarted.wait(timeout=35)
        resumed = W.inspect(root, job['job_id'])
        event('P07-worker-restart', job=job['job_id'], state=resumed['state'], blocker=resumed.get('blocker'),
              attempts=len(resumed['steps'][0]['attempts']), candidate_retained=Path(attempts[-1]['artifact']).is_file())
        if resumed['state'] != 'BLOCKED' or len(resumed['steps'][0]['attempts']) != 1:
            raise RuntimeError('interrupted unsafe adapter was not blocked without retry')
        hang = submit('pressure-hang')
        hung_worker, _ = spawn(hang['job_id'])
        hung_worker.wait(timeout=35)
        hung = W.inspect(root, hang['job_id'])
        event('P09-timeout', job=hang['job_id'], state=hung['state'], blocker=hung.get('blocker'),
              attempts=len(hung['steps'][0]['attempts']) if hung.get('steps') else 0)
        if hung['state'] != 'BLOCKED' or len(hung['steps'][0]['attempts']) != 1:
            raise RuntimeError('hung unsafe adapter did not block exactly once')
        follow = W.submit(root, {'goal': 'Staging audit after interrupted work ' + run_id, 'input': str(source),
                                 'steps': [{'capability': 'site.audit'}]})
        next_worker, _ = spawn(follow['job_id'])
        next_worker.wait(timeout=35)
        good = W.inspect(root, follow['job_id'])
        event('P09-followup', job=follow['job_id'], state=good['state'], blocker=good.get('blocker'))
        if good['state'] != 'VERIFIED':
            raise RuntimeError('follow-up audit failed')
        report['status'] = 'passed'
    except Exception as exc:
        report['status'] = 'failed'
        report['error'] = f'{type(exc).__name__}: {str(exc)[:400]}'
        raise
    finally:
        save()


if __name__ == '__main__':
    main()
