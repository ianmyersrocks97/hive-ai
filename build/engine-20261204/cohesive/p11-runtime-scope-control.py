"""Observe one scoped cycle of the existing registered supervisor, then re-hold.
The finite observation budget does not change runtime cadence or kill work.
Supervised helper: a hard-killed controller cannot execute its finally block.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import time

from hive import body_jobs as B, composition_maintenance as CM, maintenance as MT
from hive import operational_learning as OL, operator_runtime as O, resource_leases as RL
from hive import side_tasks as ST, supervisor as SV, upstream_learning as UL
from hive import workflow_graph as WG, work_orders as WO, source_workflow as SW
from hive.executable_skills import ReadOnlyStore
from hive.storage import Store, _start_token

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
CAN = Path('C:/hive-work/demo/c5d')
WATCH = 'peft-adapter-key-compatibility'
WATCH_KEY = 'maintenance/upstream/' + WATCH
TARGET_HID = 'ol-89aae1f5f8dc5bdb'
IDENTITY = ('owner', 'pid', 'token')


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def hold():
    s = ReadOnlyStore(CAN)
    try:
        h = s.get('resources/disk/dk-bb2e4055a3ec')
        assert h['state'] == 'RESERVED' and h['pid'] == 21792 and h['token'] == '134410452943140077'
        assert _start_token(21792) == h['token'], 'root admission owner is not live'
    finally:
        s.close()


def save(label, value):
    hold()
    path = OUT / (label + '-' + str(time.time_ns()) + '.json')
    with path.open('x', encoding='utf-8') as f:
        json.dump(value, f, indent=2)
    return str(path)


def controls():
    spec = importlib.util.spec_from_file_location('p09_controls', OUT / 'p09-runtime.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.HID, mod.JID = None, None
    return mod


def same_owner(s, owner):
    current = s.get(SV.INST) or {}
    return all(current.get(k) == owner.get(k) for k in IDENTITY)


def quiet(s, ctl):
    assert SW.next_runnable(s) is None, 'foreign runnable source job'
    assert not WG.pending_hooks(s), 'pending workflow hook'
    assert not any(SV.get_job(s, j)['state'] in ('QUEUED', 'RUNNING', 'WAITING_RESOURCE', 'VERIFYING') for j in SV.job_ids(s)), 'unfinished supervisor job'
    # WO.next_runnable opens a writable Store for a ReadOnlyStore; use its exact read predicate here.
    for jid in s.get(WO.INDEX, []):
        if jid.startswith('sq-'): continue
        j = s.get(WO.JOB + jid)
        runnable = (j['state'] in ('QUEUED', 'PAUSED', 'RUNNING') or WO._disk_woken(j)) and not WO._live(j) and not WO._held(j) and not WG.combine_blocked(j)
        assert not runnable, 'foreign runnable work order'
    assert not ST.runnable(s), 'runnable side work precedes maintenance'
    assert not OL.actionable(s), 'operational submit/watch precedes maintenance'
    for jid in s.get(WG.GRAPHS, []):
        j = s.get(WO.JOB + jid) or {}
        assert not j.get('graph') or j['graph']['state'] in ('DONE', 'FAILED'), 'open workflow graph precedes maintenance'


def prospective_due(s, scope, now):
    """Pure reads reproducing the reviewed scoped cadence; never initializes MAINT."""
    valid, bad = MT.maintenance_scope(scope)
    assert not bad and valid, bad or 'scope required'
    if (s.root / 'STOP').exists() or (s.get(SV.CTL) or {}).get('stop'):
        return {'due': False, 'reason': 'STOP'}
    m = s.get(SV.MAINT)
    if m is None:
        return {'due': False, 'reason': 'MAINT_NOT_INITIALIZED'}
    scoped = m.get('scoped') or {}
    base = scoped if scoped.get('scope') == list(scope) else m
    new = len(s.get(SV.EPI, [])) - base['last_count']
    new += max(0, len(CM.episodes(s)) - base.get('last_composition_count', 0))
    due = new >= SV.EVERY_N or (new >= 1 and now - base['last_at'] >= SV.EVERY_S)
    return {'due': due, 'reason': 'DUE' if due else 'NOT_DUE', 'new': new,
            'age_s': now - base['last_at'], 'basis': base, 'expired_compositions_ignored': True}


def snapshot(s):
    watch = s.get(WATCH_KEY) or {}
    leases = {rid: s.get(RL.LEASE + rid) for rid in s.get(RL.IDX, [])}
    return {'maint': s.get(SV.MAINT), 'control': s.get(SV.CTL), 'instance': s.get(SV.INST),
            'checkpoint': s.get('current_checkpoint'), 'previous_checkpoint': s.get('previous_checkpoint'),
            'composition_cycles_sha256': digest(s.get('composition/cycles', {})),
            'source_jobs_sha256': digest({j: s.get('source/job/' + j) for j in s.get('source/jobs', [])}),
            'work_orders_sha256': digest({j: s.get(WO.JOB + j) for j in s.get('workorder/jobs', [])}),
            'model_leases_sha256': digest(leases), 'model_lease_count': len(leases),
            'watch': {'observations': len(watch.get('observations', [])), 'actions': len(watch.get('actions', [])),
                      'origin_counts': watch.get('origin_counts'), 'record': watch, 'state': s.get(UL.STATE + WATCH)},
            'hypothesis': s.get(OL.STATE + TARGET_HID)}


def preflight(s, ctl):
    hold()
    checked = ctl.checked(s)
    quiet(s, ctl)
    owner = ctl.observed(s)
    c = s.get(SV.CTL) or {}
    assert c.get('pause') and c.get('maintenance_hold'), 'start paused and held'
    proof = json.loads((OUT / 'p09-operational-ready.json').read_bytes())
    newest = max((ROOT / rel).stat().st_mtime for rel in proof['files'])
    assert int(owner['token']) / 10000000 - 11644473600 > newest, 'restart supervisor onto final source first'
    assert 'scoped' in SV.Supervisor._due.__code__.co_consts, 'reviewed scoped cadence absent'
    return owner, checked


def restrict(s, owner, old_scope):
    """Only restrict the exact registered instance, including a dead same owner."""
    hold()
    with O._txn(s):
        assert same_owner(s, owner), 'owner displaced: cannot control foreign instance'
        c = dict(s.get(SV.CTL) or {})
        c.update(pause=True, maintenance_hold=True, maintenance_scope=old_scope)
        s.set(SV.CTL, c)
    c = s.get(SV.CTL) or {}
    return same_owner(s, owner) and c.get('pause') is True and c.get('maintenance_hold') is True


def boundaries(before, after):
    for key in ('checkpoint', 'previous_checkpoint', 'composition_cycles_sha256', 'source_jobs_sha256', 'work_orders_sha256', 'model_leases_sha256'):
        assert after[key] == before[key], 'unrelated boundary changed: ' + key
    for key in ('last_at', 'last_count', 'last_composition_count'):
        assert after['maint'].get(key) == before['maint'].get(key), 'full-cycle cadence changed: ' + key


def qualify_cycle(s, result):
    rec, scope, before = result['cycle'], result['scope'], result['before']
    unit = (rec.get('result') or {}).get('unit') or {}
    assert unit.get('kind') in scope, 'no requested runtime unit observed'
    result['actual_unit'] = unit
    if unit['kind'] == 'upstream_watch':
        w = s.get(WATCH_KEY) or {}
        assert unit['id'] == WATCH and len(w['observations']) == before['watch']['observations'] + 1
        obs = s.read_artifact(w['last_observation']); origin = obs['origin']
        assert origin['origin'] == 'supervisor_step' and origin['maintenance_n'] == rec['n']
        assert all(origin.get(k) == result['owner'].get(k) for k in IDENTITY)
        assert (s.get(UL.STATE + WATCH) or {}).get('last_ordinal') == rec['n']
        result['observation_ref'] = w['last_observation']
        result['action_count_change'] = len(w['actions']) - before['watch']['actions']
    elif unit['kind'] == 'oplearn_evaluate':
        assert unit['id'] == TARGET_HID and s.get(OL.STATE + TARGET_HID) != before['hypothesis']
    assert rec['state'] == 'COMPLETE'


def cycle(s, ctl, owner, scope, observe_s, *, clock=time.time, monotonic=time.monotonic, sleep=time.sleep):
    assert observe_s > 0, 'positive observer budget required'
    before = snapshot(s)
    result = {'command': 'cycle', 'owner': owner, 'scope': scope, 'before': before,
              'observer_budget_s': observe_s, 'observer_only_not_runtime_deadline': True,
              'transitions': [], 'held_confirmed': False}
    released = False
    try:
        quiet(s, ctl)
        result['due'] = prospective_due(s, scope, clock())
        if not result['due']['due']:
            result['status'] = result['due']['reason']
            return result
        n = int(before['maint']['n']) + 1
        key = 'supervisor/maintenance/' + str(n)
        old_record, old_history = s.get(key), s.get(key + '/history', [])
        result.update(expected_ordinal=n, prior_slot=old_record, prior_history_sha256=digest(old_history))
        old_errors = s.db.execute("SELECT count(*) FROM kv WHERE key LIKE 'supervisor/maintenance-scope-errors/%'").fetchone()[0]
        hold()
        assert same_owner(s, owner) and B.identity_state(owner) == 'alive'
        result['released_at'] = clock()
        released = True  # cleanup must also run if flags partially fails
        ctl.flags(s, owner, maintenance_scope=scope, maintenance_hold=False, pause=False, stop=False)
        end, previous = monotonic() + observe_s, None
        while True:
            assert same_owner(s, owner), 'registered supervisor displaced'
            assert B.identity_state(owner) == 'alive', 'registered supervisor ended'
            c = s.get(SV.CTL) or {}
            assert not c.get('pause') and not c.get('maintenance_hold') and not c.get('stop') and c.get('maintenance_scope') == scope, 'controls diverged'
            assert not (s.root / 'STOP').exists(), 'STOP appeared'
            quiet(s, ctl)
            ordinal = (s.get(SV.MAINT) or {}).get('n')
            assert ordinal in (n - 1, n), 'unexpected maintenance ordinal'
            rec = s.get(key)
            if rec != old_record and rec is not None:
                assert rec.get('n') == n and rec.get('scope') == scope and rec.get('started_at', 0) >= result['released_at'], 'stale or foreign cycle record'
                if old_record is not None:
                    history = s.get(key + '/history', [])
                    assert history == old_history + [old_record], 'previous slot was not preserved'
                state = rec.get('state')
                if state != previous:
                    result['transitions'].append({'at': clock(), 'state': state})
                    previous = state
                if state in ('COMPLETE', 'FAILED', 'YIELDED'):
                    assert ordinal == (n - 1 if state == 'YIELDED' else n), 'cycle/cadence mismatch'
                    result.update(cycle=rec, status=state)
                    break
            count = s.db.execute("SELECT count(*) FROM kv WHERE key LIKE 'supervisor/maintenance-scope-errors/%'").fetchone()[0]
            assert count == old_errors, 'runtime refused scope'
            if monotonic() >= end:
                raise TimeoutError('observer budget exhausted; runtime work is re-held, never killed')
            sleep(.1)
    except Exception as e:
        result.update(status='REFUSED', error=type(e).__name__ + ': ' + str(e))
    finally:
        try:
            if released:
                result['held_confirmed'] = bool(restrict(s, owner, before['control'].get('maintenance_scope')))
            else:
                c = s.get(SV.CTL) or {}
                result['held_confirmed'] = same_owner(s, owner) and bool(c.get('pause') and c.get('maintenance_hold'))
        except Exception as e:
            result['cleanup_error'] = type(e).__name__ + ': ' + str(e)
        finally:
            try:
                result['after'] = snapshot(s)
                boundaries(before, result['after'])
                result['boundaries_unchanged'] = True
                if result.get('status') == 'COMPLETE':
                    qualify_cycle(s, result)
                    result['runtime_unit_qualified'] = True
            except Exception as e:
                result['validation_error'] = type(e).__name__ + ': ' + str(e)
            result['ended_at'] = clock()
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('command', choices=['preflight', 'register', 'cycle'])
    ap.add_argument('--scope', choices=['upstream_watch', 'oplearn_evaluate', 'oplearn_observe'], action='append')
    ap.add_argument('--observe-timeout-s', type=float, help='required finite supervision budget; no runtime work deadline')
    args = ap.parse_args()
    result = {'command': args.command, 'at': time.time(), 'helper_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    try:
        hold()  # before even read-only open, and again before writable open
        ctl = controls()
        s = ReadOnlyStore(CAN)
        try:
            owner, checked = preflight(s, ctl)
            result.update(owner=owner, before=snapshot(s), free_bytes=checked['free_bytes'], model_capture_matches_incumbent=True)
        finally:
            s.close()
        if args.command == 'register':
            hold()
            result['registration'] = UL.register(CAN, UL.peft_watch(), 'p11-root-runtime-watch-registration')
        elif args.command == 'cycle':
            assert args.scope and args.observe_timeout_s and args.observe_timeout_s < float('inf'), 'explicit scope and finite observer budget required'
            hold()
            s = Store(CAN)
            try:
                result.update(cycle(s, ctl, owner, args.scope, args.observe_timeout_s))
            finally:
                s.close()
        else:
            result['status'] = 'PREFLIGHT_PASS'
    except Exception as e:
        result.update(status='REFUSED', error=type(e).__name__ + ': ' + str(e))
    result['ended_at'] = time.time()
    try:
        receipt = save('p11-runtime-scope-' + args.command, result)
    except Exception as e:
        print(json.dumps({'unpersisted_result': result, 'persistence_error': str(e)}), flush=True)
        return 2
    ok = not result.get('error') and (args.command != 'cycle' or (result.get('runtime_unit_qualified') and result.get('held_confirmed') and not result.get('cleanup_error') and not result.get('validation_error')))
    print(json.dumps({'receipt': receipt, 'status': result.get('status'), 'held_confirmed': result.get('held_confirmed'), 'error': result.get('error'), 'validation_error': result.get('validation_error'), 'cleanup_error': result.get('cleanup_error')}), flush=True)
    return 0 if ok else 2


if __name__ == '__main__':
    raise SystemExit(main())
