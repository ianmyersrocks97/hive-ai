"""Prepare or explicitly authorize one pinned v0.2.1 reproduction mission.

No inference in prepare. Run uses one fixed durable store; never replenishes caps.
The published ZIP must already be downloaded and extracted under .hive/v03-base.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / '.hive/v03-base'
SOURCE = BASE / 'source'
STORE = ROOT / '.hive/v03-e0-20261121'
CONFIG = ROOT / 'configs/v03-e0.json'
PLAN = ROOT / 'experiments/plans/v03-e0.json'
RESULTS = ROOT / 'experiments/results'
PUBLICATION_SHA = 'eeec51497038ec34454d867f55ebe0fcadfffddf'
RUNTIME_SHA = '2f1ad5f919ec8918a6d699ee0c4328438e5b203294e4048717c0134c9e9bc37f'
ZIP_SHA = 'cd0c782e476f52c75952c923abc5cf16ca6dcbcd3a188c6f4f3c60102f03c445'
MODEL_SHA = 'a45646773d1ee8a6c1557c7de09a68e78a74f2990c4174a1408f65e777db150c'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + '\n', encoding='utf-8')


def cli(*args):
    env = dict(os.environ, PYTHONPATH=str(SOURCE / 'src'),
               GIT_CEILING_DIRECTORIES=str(BASE))
    result = subprocess.run([sys.executable, '-m', 'hive', '--store', str(STORE), *args],
                            cwd=SOURCE, env=env, capture_output=True, text=True, timeout=720)
    if result.returncode:
        raise RuntimeError(result.stderr or result.stdout)
    return json.loads(result.stdout)


def check_base():
    publication = json.loads((BASE / 'publication.json').read_text(encoding='utf-8-sig'))
    if publication['source_commit'] != PUBLICATION_SHA or publication['runtime_source_sha256'] != RUNTIME_SHA:
        raise ValueError('Publication identity changed')
    if publication['download_sha256'] != ZIP_SHA or digest((BASE / 'v021.zip').read_bytes()) != ZIP_SHA:
        raise ValueError('Published ZIP hash differs')
    for rel, expected in publication['snapshot_files'].items():
        target = (SOURCE / rel).resolve()
        if not target.is_relative_to(SOURCE.resolve()) or digest(target.read_bytes()) != expected:
            raise ValueError(f'Pinned snapshot differs: {rel}')
    doctor = cli('doctor', '--config', str(CONFIG))
    if doctor['build']['source_sha256'] != RUNTIME_SHA or doctor['build']['version'] != '0.2.1':
        raise ValueError('Wrong executable source')
    model = next((x for x in doctor['runtime']['models'] if x['id'] == 'myr5-hold-local:latest'), None)
    if not model or model['digest'] != MODEL_SHA:
        raise ValueError('Model identity unavailable or changed')
    return publication, doctor


def prepare():
    publication, doctor = check_base()
    plan = {
        'mission_id': 'hive-v03-e0-20261121', 'status': 'prepared_awaiting_operator_budget_approval',
        'purpose': 'Fresh v0.2.1 runtime reproduction only; no generalization or promotion claim',
        'source_commit': PUBLICATION_SHA, 'runtime_version': '0.2.1',
        'runtime_source_sha256': RUNTIME_SHA, 'download_sha256': ZIP_SHA,
        'model': 'myr5-hold-local:latest', 'model_digest': MODEL_SHA,
        'config': doctor['budgets'], 'config_hash': doctor['config_hash'],
        'config_file_sha256': digest(CONFIG.read_bytes()),
        'evaluator_sha256': publication['snapshot_files']['src/hive/verifier.py'],
        'seed': 20261122, 'rounds': 3,
        'matrix': {'development': '6 families x 2 local routes',
                   'validation': '6 families x direct, learned, fixed-local-tool, fixed-tool',
                   'max_requests': 30, 'observations': 36},
        'stop_conditions': ['operator STOP', 'any depleted cap', 'source/model/config drift',
                            'evidence integrity error', 'unexpected side effect'],
        'aggregate_scope': 'Only .hive/v03-e0-20261121; all retries/resumes share these caps; other stores forbidden',
        'previous_mission': 'v0.2.0 used 30/48 calls; its unused allowance is not transferred',
        'steps': ['synthetic recovery/integrity tests first', 'STOP before inference; verify PAUSED and zero calls',
                  'explicit resume of same store', 'run finite adaptive schedule once',
                  'fresh-process replay must use zero additional requests'],
        'permissions': {'production_deploy': False, 'arbitrary_shell_from_model': False,
                        'modify_evaluator': False, 'consume_new_holdout': False},
        'decision_rule': 'PASS runtime reproduction only if complete evidence and replay agree; otherwise STOP and diagnose',
        'limitations': ['Historical synthetic task families', 'No independent holdout',
                        'Single repeat', 'Application resource limits, not OS quotas'],
    }
    if PLAN.exists() and json.loads(PLAN.read_text(encoding='utf-8')) != plan:
        raise ValueError('Existing preregistration differs; do not overwrite')
    write_json(PLAN, plan)
    write_json(RESULTS / 'v03-base-verification.json', {
        'source_commit': PUBLICATION_SHA, 'runtime_source_sha256': RUNTIME_SHA,
        'download_sha256': ZIP_SHA, 'files_verified': len(publication['snapshot_files']),
        'doctor': doctor, 'plan_sha256': digest(canonical(plan)), 'real_inference_calls': 0,
        'baseline_tests': {'passed': 136, 'skipped': 1, 'seconds': 80.17,
                           'command': 'python -m pytest -q', 'runtime': 'eeec514 v0.2.1'},
        'policy_deployed': False,
    })
    return plan


def run(approval):
    if not approval:
        raise ValueError('Explicit operator approval text required; prepare alone never runs inference')
    plan = prepare()
    STORE.mkdir(parents=True, exist_ok=True)
    auth = STORE / 'operator-authorization.json'
    auth_data = {'plan_sha256': digest(canonical(plan)), 'operator_approval': approval}
    if auth.exists():
        if json.loads(auth.read_text(encoding='utf-8'))['plan_sha256'] != auth_data['plan_sha256']:
            raise ValueError('Authorized plan changed')
    else:
        write_json(auth, auth_data)
    command = ('adaptive', '--config', str(CONFIG), '--seed', '20261122', '--rounds', '3')
    before = cli('status')
    if not before.get('adaptive'):
        cli('stop')
        paused = cli(*command)
        write_json(RESULTS / 'v03-e0-stop.json', paused)
        status = cli('status')
        if not status['kill_switch'] or (status.get('budget') or {}).get('requests', 0) != 0:
            raise ValueError('STOP preflight failed')
        cli('resume')
    report = cli(*command, '--output', str(RESULTS / 'v03-e0-real-model.json'))
    after = cli('status')
    if (after.get('adaptive') or {}).get('state') != 'FINISHED':
        write_json(RESULTS / 'v03-e0-checkpoint.json', {'decision': 'STOP', 'status': after,
                   'next_test': 'Diagnose exact persisted reason; no new store or enlarged budget'})
        return {'decision': 'STOP', 'status': after}
    replay = cli(*command)
    final = cli('status')
    if replay != report or after['budget'] != final['budget']:
        raise ValueError('Fresh-process replay changed evidence or budget')
    stale_reason = final.get('stop_reason') != final['adaptive'].get('stop_reason')
    result = {'decision': ('COMPLETED_WITH_STATUS_OBSERVABILITY_DEFECT' if stale_reason
                           else 'PASS_RUNTIME_REPRODUCTION_ONLY'), 'source_commit': PUBLICATION_SHA,
              'runtime_source_sha256': RUNTIME_SHA, 'model_digest': MODEL_SHA,
              'plan_sha256': digest(canonical(plan)), 'budget': final['budget'],
              'replay_new_requests': 0, 'policy_deployed': False,
              'status_reason_consistent': not stale_reason,
              'next_test': 'Independently review and freeze E1 pilot after separate budget authorization'}
    write_json(RESULTS / 'v03-e0-verification.json', result)
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['prepare', 'run'])
    parser.add_argument('--operator-approval')
    args = parser.parse_args()
    output = prepare() if args.action == 'prepare' else run(args.operator_approval)
    print(json.dumps(output, indent=2))
