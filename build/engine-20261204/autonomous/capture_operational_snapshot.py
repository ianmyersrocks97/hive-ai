"""Read-only campaign checkpoint; no inference, service control, or lease mutation."""
from pathlib import Path
from collections import Counter
from datetime import datetime, timezone
import argparse
import hashlib
import json
import re
import sqlite3
import subprocess
import time

from hive import local_profile
from hive.storage import _alive, _start_token

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
STORE = Path('C:/hive-work/demo/c5d')


def run(argv, timeout=30):
    started = time.monotonic()
    p = subprocess.run(argv, cwd=REPO, capture_output=True, text=True,
                       encoding='utf-8', timeout=timeout)
    return {'argv': argv, 'exit_code': p.returncode,
            'elapsed_s': round(time.monotonic() - started, 3),
            'stdout': p.stdout, 'stderr': p.stderr}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--label', required=True)
    args = parser.parse_args()
    if not re.fullmatch(r'[a-z0-9-]+', args.label):
        raise ValueError('simple checkpoint label required')
    out = HERE / 'operational-snapshots' / args.label
    out.mkdir(parents=True, exist_ok=False)
    if not (STORE / 'hive.sqlite3').is_file():
        raise FileNotFoundError('canonical Store missing; no replacement created')
    started = datetime.now(timezone.utc).isoformat()
    conn = sqlite3.connect('file:' + (STORE / 'hive.sqlite3').as_posix() + '?mode=ro', uri=True)
    conn.execute('BEGIN')
    def get(key, default=None):
        row = conn.execute('SELECT value FROM kv WHERE key=?', (key,)).fetchone()
        return json.loads(row[0]) if row else default
    work = [get('workorder/job/' + jid) for jid in get('workorder/jobs', [])]
    sources = [get('source/job/' + jid) for jid in get('source/jobs', [])]
    leases = [get('resources/lease/' + rid) for rid in get('resources/index', [])]
    instance = get('supervisor/instance')
    canonical = {
        'read_mode': 'sqlite URI mode=ro transaction snapshot',
        'work_order_states': dict(Counter(j['state'] for j in work)),
        'source_workflow_states': dict(Counter(j['state'] for j in sources)),
        'active_work_orders': [{k: j.get(k) for k in ('job_id', 'state', 'lease', 'blocker')} for j in work
                               if j['state'] in {'QUEUED', 'RUNNING', 'VERIFYING', 'WAITING_RESOURCE', 'PAUSED'}],
        'active_source_jobs': [{k: j.get(k) for k in ('job_id', 'state', 'lease', 'blocker')} for j in sources
                               if j['state'] in {'QUEUED', 'RUNNING', 'VERIFYING', 'APPLYING', 'WAITING_RESOURCE', 'PAUSED'}],
        'awaiting_check': [j['job_id'] for j in sources if j['state'] == 'AWAITING_CHECK'],
        'supervisor_instance': instance, 'supervisor_control': get('supervisor/control'),
        'lease_states': dict(Counter(l['state'] for l in leases)),
        'nonsettled_leases': [l for l in leases if l['state'] != 'SETTLED'],
        'resident_trial': get('resources/resident-trial'),
        'lifecycle_unknown': get('model-lifecycle/unknown'),
        'global_usage': get('resources/usage'),
    }
    conn.close()
    if instance:
        canonical['supervisor_process_check'] = {
            'alive': _alive(instance['pid']), 'actual_start_token': _start_token(instance['pid']),
            'start_token_matches': _start_token(instance['pid']) == instance.get('token')}
    request = out / 'capture-request.json'
    request.write_text(json.dumps({'action': 'capture', 'model': 'openai/gpt-oss-20b',
                                   'sdk_root': 'C:/hive-tools'}), encoding='utf-8')
    capture = run(['C:/Program Files/nodejs/node.exe', str(REPO / 'scripts/lmstudio_lifecycle.mjs'),
                   '--request', str(request)])
    inventory = run(['C:/Users/ianmy/.lmstudio/bin/lms.exe', 'ps', '--json'])
    actual = json.loads(capture['stdout']) if capture['exit_code'] == 0 else None
    original = json.loads((HERE / 'lifecycle-gpt-to-ornith-01.json').read_bytes())['original_config']
    task = run(['powershell.exe', '-NoProfile', '-Command',
                'Get-ScheduledTask -TaskName HIVE-supervisor-c5d | Select-Object TaskName,State,@{Name="Enabled";Expression={$_.Settings.Enabled}} | ConvertTo-Json -Compress'])
    processes = run(['powershell.exe', '-NoProfile', '-Command',
        "Get-CimInstance Win32_Process | Where-Object { $_.Name -in @('python.exe','node.exe','cmd.exe') -and $_.CommandLine -match 'hive-work|hive-verify|hive_sustained_pressure|run-supervisor' } | Select-Object ProcessId,ParentProcessId,Name,CreationDate | ConvertTo-Json -Compress"])
    report = {'started_at': started, 'completed_at': datetime.now(timezone.utc).isoformat(),
              'store': str(STORE), 'repo': str(REPO), 'canonical': canonical,
              'model_inventory_command': inventory, 'model_capture_command': capture,
              'gpt_original_full_config_equal': bool(actual and actual.get('ok') and actual.get('config') == original),
              'original_config_source': 'lifecycle-gpt-to-ornith-01.json#/original_config',
              'scheduled_task': task, 'matching_processes_without_commandlines': processes,
              'resources': local_profile.measure(STORE),
              'git_head': run(['git', 'rev-parse', 'HEAD']),
              'git_tracked_status': run(['git', 'status', '--short', '--untracked-files=no']),
              'interpretation': 'Point-in-time observation. Process start identity matters; no signal-0 probes. Config equality is not GPU-byte attestation. Global usage includes prior work, not campaign-only totals.'}
    target = out / 'snapshot.json'
    target.write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps({'snapshot': str(target), 'sha256': hashlib.sha256(target.read_bytes()).hexdigest(),
                      'work_states': canonical['work_order_states'], 'source_states': canonical['source_workflow_states'],
                      'nonsettled_leases': len(canonical['nonsettled_leases']),
                      'gpt_original_full_config_equal': report['gpt_original_full_config_equal'],
                      'supervisor_process_check': canonical.get('supervisor_process_check')}))


if __name__ == '__main__':
    main()
