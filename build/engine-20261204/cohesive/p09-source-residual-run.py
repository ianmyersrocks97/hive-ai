"""Submit and observe ordinary source jobs; the registered supervisor executes them.

These are repeated retained contracts, useful for residual-after-procedure-fix
measurement. They do not manufacture new independent ancestry groups.
"""
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import time

from hive import disk_admission as DA, operator_runtime as O, resource_leases as RL
from hive import source_workflow as SW, supervisor as SV, work_orders as WO
from hive.storage import Store, _start_token

OUT = Path(__file__).resolve().parent
CAN = Path('C:/hive-work/demo/c5d')
PY = 'C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe'
ORIGINS = ('sj-0088a449f7a9', 'sj-81174d119a2f', 'sj-8229c79e9709')


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def save(name, v):
    with (OUT / name).open('x', encoding='utf-8') as f:
        json.dump(v, f, indent=2)


def main():
    spec = importlib.util.spec_from_file_location('p09_runtime_controls', OUT / 'p09-runtime.py')
    controls = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(controls)
    s = Store(CAN)
    ledger = None
    owner = None
    result = {'at': time.time(), 'jobs': [], 'transitions': [], 'helper_sha256': sha(__file__)}
    outcome = 'error'
    try:
        assert not (OUT / 'p09-source-residual-submission.json').exists()
        pre = controls.checked(s)
        owner = controls.observed(s)
        assert s.get(SV.CTL)['pause'] and s.get(SV.CTL)['maintenance_hold']
        assert SW.next_runnable(s) is None and WO.next_runnable(s) is None
        assert not any(SV.get_job(s, j)['state'] in ('QUEUED', 'RUNNING', 'WAITING_RESOURCE') for j in SV.job_ids(s))
        # Source jobs already admit job-local output and canonical record growth.
        # The shared campaign attempt ledger is outside those paths.
        ledger = DA.reserve(CAN, 'p09-source-residual-global-ledger-20261206', [
            {'path': str(Path.home() / '.hive-spend'), 'bytes': 8 << 20, 'kind': 'output', 'observe_growth': True},
            {'path': str(CAN), 'bytes': 8 << 20, 'kind': 'output', 'observe_growth': False}])
        assert not ledger.get('reused') and ledger['state'] == 'RESERVED'
        context = pre['model']['config']['contextLength']
        assert context == 32768
        for origin in ORIGINS:
            old = s.get(SW.JOB + origin)
            c = copy.deepcopy(s.read_artifact(old['contract_ref']))
            original_checker_pins = {x['argv'][1]: sha(x['argv'][1]) for x in c['checks'] if len(x['argv']) > 1 and Path(x['argv'][1]).is_file()}
            c['backend'] = 'openai/gpt-oss-20b'
            c['resident_context'] = True
            c['workdir_root'] = 'C:/hive-jobs'
            # Retain the existing complete-packet input allowance. The output
            # allowance is the actual resident context remainder, not a new
            # quality/token ceiling. Live admission independently recaptures it.
            c['limits']['out'] = context - c['limits']['in']
            assert c['limits']['out'] > 0
            c['runtime_retest'] = {
                'campaign': 'P09', 'previous_job': origin, 'previous_contract_ref': old['contract_ref'],
                'classification': 'same-source residual-after-procedure-fix measurement; task evidence class remains unqualified',
                'executor_head': '561aa33f0887cd6b1d135939e04327a4ba83fd87',
                'executor_source_sha256': {str(p): sha(p) for p in (Path('src/hive/source_workflow.py'), Path('src/hive/m2_model.py'))},
                'hypothesis': 'Use the reviewed syntax/anchor guards and actual resident output allowance before considering a weight change.',
                'input_allowance': c['limits']['in'], 'output_allowance_derivation': 'captured contextLength minus retained input allowance',
                'captured_context_length': context, 'checker_pins': original_checker_pins,
                'new_independent_group': False,
                'source_base': 'original faulty contract base retained for matched residual measurement; current parent already has its independent repair'}
            for check in c['checks']:
                argv = check['argv']
                if '-m' in argv and 'py_compile' in argv:
                    filename = argv[-1]
                    check['argv'] = [PY, '-B', '-X', 'utf8', '-c', 'from pathlib import Path; p=Path(' + repr(filename) + '); compile(p.read_bytes(),str(p),"exec")']
                    c['runtime_retest']['compile_check_change'] = 'Equivalent in-memory compile; py_compile explicitly writes bytecode despite -B.'
                elif 'python' in Path(argv[0]).name.lower():
                    check['argv'] = [PY, '-B', '-X', 'utf8', *argv[1:]]
                check['env'] = dict(check.get('env') or {}, PYTHONDONTWRITEBYTECODE='1', PYTHONUTF8='1')
            assert not SW.contract_problems(c)
            contract_path = OUT / ('p09-residual-' + origin + '.contract.json')
            save(contract_path.name, c)
            job = SW.submit(s, c, intent_id='p09-residual:' + origin, exclusive_intent=True)
            result['jobs'].append({'job_id': job['job_id'], 'origin': origin, 'contract_ref': job['contract_ref'],
                                   'contract_path': str(contract_path), 'contract_sha256': sha(contract_path), 'source_group': c['source_group']})
        result.update(supervisor=owner, ledger_admission=ledger, capture=pre['model'], canonical_checkpoint_before=s.get('current_checkpoint'))
        save('p09-source-residual-submission.json', result)
        allowed = {x['job_id'] for x in result['jobs']}
        controls.flags(s, owner, pause=False, maintenance_hold=True, stop=False)
        previous = None
        while True:
            assert _start_token(owner['pid']) == owner['token'], 'registered supervisor exited'
            assert SW.next_runnable(s) in (None, *allowed), 'foreign source work appeared'
            rows = [s.get(SW.JOB + x['job_id']) for x in result['jobs']]
            state = tuple((j['job_id'], j['state'], j.get('event_cursor')) for j in rows)
            if state != previous:
                event = {'at': time.time(), 'jobs': [{'job_id': j['job_id'], 'state': j['state'], 'event_cursor': j.get('event_cursor')} for j in rows]}
                result['transitions'].append(event)
                print(json.dumps(event), flush=True)
                previous = state
            unfinished = [s.get(RL.LEASE + rid) for rid in s.get(RL.IDX, []) if s.get(RL.LEASE + rid)['state'] != 'SETTLED']
            if any(r['state'] == 'UNKNOWN' for r in unfinished):
                result['stop_reason'] = 'unsettled model occupancy requires positive completion reconciliation'
                break
            if all(j['state'] in SW.TERMINAL or j['state'] in SW.HELD or j['state'] in ('BLOCKED', 'PREPARATION_REPAIRABLE', 'AWAITING_CHECK', 'NEEDS_RECONCILIATION') for j in rows):
                result['stop_reason'] = 'all submitted jobs reached a terminal or explicit parked state'
                break
            time.sleep(.25)
        result['final_jobs'] = rows
        result['unfinished_leases'] = unfinished
        result['canonical_checkpoint_after'] = s.get('current_checkpoint')
        assert result['canonical_checkpoint_after'] == result['canonical_checkpoint_before']
        outcome = 'unknown' if unfinished else 'ok'
    finally:
        if owner and _start_token(owner['pid']) == owner['token']:
            controls.flags(s, owner, pause=True, maintenance_hold=True)
        result['ended_at'] = time.time()
        if ledger:
            result['ledger_release'] = DA.release(CAN, ledger['rid'], outcome)
        save('p09-source-residual-observation-' + str(time.time_ns()) + '.json', result)
        s.close()


if __name__ == '__main__':
    main()
