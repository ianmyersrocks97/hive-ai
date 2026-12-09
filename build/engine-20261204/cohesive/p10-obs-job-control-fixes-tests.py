"""Fake-orchestration tests for the ACTUAL p10-obs-job-control helper (loaded from its file; P10_HELPER overrides the path for mutation runs).
Real tmp Store + real p09 `flags` + real helper code; only the process/OBS/LM Studio/DA edges are fakes. No OBS, model, supervisor, network or canonical write.
Run: python -m pytest build/engine-20261204/cohesive/p10-obs-job-control-fixes-tests.py -p no:cacheprovider -o pythonpath=src -q  (under an admitted scratch)."""
import importlib.util, json, os, shutil, time, types
from pathlib import Path

import pytest

from hive import adapter_runtime as AR, body_jobs as B, disk_admission as DA, m2_model as M, operational_learning as OL, operator_runtime as O, resource_leases as RL
from hive import side_tasks as ST, source_workflow as SW, supervisor as SV, work_orders as WO, workflow_graph as WG
from hive.storage import Store

COH = Path(__file__).resolve().parent
HELPER = Path(os.environ.get('P10_HELPER') or COH / 'p10-obs-job-control.py')


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


H = _load('p10_job_control_under_test', HELPER)
P9 = _load('p09_controls_real', COH / 'p09-runtime.py')   # the REAL fenced `flags` the helper releases with
CONTRACT = {'schema': SW.SCHEMA, 'objective': 'fake', 'source_group': 'fake'}
JID = 'sj-' + SW._sha(SW._canon(CONTRACT))[:12]
SUB = {'job': {'job_id': JID}, 'contract_sha256': H.CONTRACT_SHA}
NOW = time.time()


def token_for(epoch): return str(int((epoch + 11644473600) * 1e7))


@pytest.fixture
def w(tmp_path, monkeypatch):
    w = types.SimpleNamespace(tmp=tmp_path, events=[], tick=0, script={}, lanes={}, alive={111: True, 222: True, 333: True, 444: True}, tokens={111: token_for(NOW - 1000), 222: 'W1', 333: 'O1', 444: 'S2'})
    canon = tmp_path / 'canon'; w.s = s = Store(canon); w.canon = canon
    s.set(SW.IDX, [JID]); ref = s.put_artifact(CONTRACT); w.ref = ref
    w.job = {'job_id': JID, 'kind': 'source', 'state': 'QUEUED', 'desired_state': 'RUNNING', 'requirement_revision': 1, 'contract_ref': ref, 'steps': {}, 'history': [], 'work_lease': None, 'blocker': None,
             'lease': {'owner': None, 'pid': None, 'token': None, 'generation': 0}, 'heartbeat_at': None}
    s.set(SW.JOB + JID, w.job)
    w.owner = {'owner': 'sup-1', 'pid': 111, 'token': w.tokens[111]}
    s.set(SV.INST, w.owner); s.set(SV.CTL, {'pause': True, 'maintenance_hold': True, 'stop': False})
    w.run = run = tmp_path / 'run'; (run / 'control').mkdir(parents=True)
    (run / 'session.json').write_text(json.dumps({'pid': 222, 'token': 'W1', 'requirements_sha256': H.REQ_SHA, 'run_root': str(run), 'reservation': 'dk-cap', 'started_at': NOW}))
    (run / 'control' / 'ready.json').write_text(json.dumps({'pid': 333, 'token': 'O1', 'run_root': str(run)})); (run / 'owner.json').write_text(json.dumps({'pid': 333, 'token': 'O1', 'generation': 1}))
    s.set(DA.REC + 'dk-cap', {'state': 'RESERVED', 'pid': 222, 'token': 'W1', 'demands': [{'path': str(run)}]})
    w.root = tmp_path / 'root'; (w.root / 'src').mkdir(parents=True); (w.root / 'src/a.py').write_text('x'); os.utime(w.root / 'src/a.py', (NOW - 5000, NOW - 5000))
    (tmp_path / 'ready.json').write_text(json.dumps({'files': {'src/a.py': 'x'}}))
    for k, v in (('hold', lambda: None), ('CAN', canon), ('OUT', tmp_path / 'out'), ('READY', tmp_path / 'ready.json'), ('ROOT', w.root), ('SUBMIT', tmp_path / 'submission.json')): monkeypatch.setattr(H, k, v)
    (tmp_path / 'out').mkdir()
    def ident(i):
        if not i or not isinstance(i.get('pid'), int): return 'unknown'
        return 'alive' if w.alive.get(i['pid']) and w.tokens.get(i['pid']) == i.get('token') else 'dead'
    monkeypatch.setattr(B, 'identity_state', ident)
    monkeypatch.setattr(AR, '_netstat_listeners', lambda port: [('127.0.0.1:27110', 333)])
    monkeypatch.setattr(SW, '_eff_harness', lambda j, c: None); monkeypatch.setattr(SW, '_disk_wake', lambda j: False); monkeypatch.setattr(WG, 'host_wake', lambda s, j: False)
    monkeypatch.setattr(ST, 'runnable', lambda s: w.lanes.get('side', False)); monkeypatch.setattr(OL, 'actionable', lambda s: w.lanes.get('ol', []))
    monkeypatch.setattr(WO, 'next_runnable', lambda s: w.lanes.get('wo')); monkeypatch.setattr(WG, 'pending_hooks', lambda s: w.lanes.get('hooks', []))
    monkeypatch.setattr(SV, 'job_ids', lambda s: list(w.lanes.get('legacy', {}))); monkeypatch.setattr(SV, 'get_job', lambda s, j: {'state': w.lanes['legacy'][j]})
    monkeypatch.setattr(M, 'campaign_limits', lambda: {'_path': tmp_path / 'spend' / 'ledger.jsonl'})
    monkeypatch.setattr(M, 'campaign_attempts', lambda: (w.events.append(('campaign_fresh',)), w.lanes.get('attempts', {'intact': True, 'problem': None, 'total': 256, 'used': 651, 'remaining': 0, 'ledger': 'l'}))[1])
    monkeypatch.setattr(RL, 'campaign_authorization', lambda s, *a, **k: w.lanes.get('auth', {'authorization_id': 'auth-1', 'fixture': False}))
    def reserve(store, key, demands):
        if w.lanes.get('reserve_error'): raise RuntimeError('disk admission refused')
        w.events.append(('ledger_reserve', demands)); return {'rid': 'dk-led', 'state': 'RESERVED'}
    monkeypatch.setattr(DA, 'reserve', reserve); monkeypatch.setattr(DA, 'release', lambda store, rid, outcome: w.events.append(('ledger_release', outcome)))
    real_marker = H.marker
    monkeypatch.setattr(H, 'marker', lambda run, name, data: (w.events.append(('marker', name)), real_marker(run, name, data))[1])
    def sleep(x):
        w.tick += 1
        if w.tick > 300: raise RuntimeError('runaway observation loop: it never ended')
        if w.tick in w.script: w.script[w.tick]()
    monkeypatch.setattr(time, 'sleep', sleep)
    def flags(s, owner, **v): w.events.append(('release', v)); return P9.flags(s, owner, **v)
    def observed(s):
        o = s.get(SV.INST); assert B.identity_state(o) == 'alive', 'supervisor not live'; w.events.append(('observed',)); return o
    w.ctl = types.SimpleNamespace(JID=None, flags=flags, checked=lambda s: (w.events.append(('checked',)), {'model': {'loaded': []}})[1], observed=observed)
    w.sub = dict(SUB)
    return w


def set_job(w, **kw): w.job = dict(w.job, **kw); w.s.set(SW.JOB + JID, w.job)
def ctl_now(w): return w.s.get(SV.CTL)
def marker_file(w, name): p = w.run / 'control' / name; return json.loads(p.read_bytes()) if p.exists() else None
def kinds(w): return [e[0] if e[0] != 'marker' else 'marker:' + e[1] for e in w.events]


def go(w):
    result = {}
    try: H.run_advance(w.s, CONTRACT, w.ctl, w.run, w.sub, result); err = None
    except BaseException as e: err = e
    return result, err


def add_runnable_job(w, jid='sj-foreign000001', **kw):
    w.s.set(SW.IDX, w.s.get(SW.IDX) + [jid]); w.s.set(SW.JOB + jid, dict(w.job, job_id=jid, **kw))


# ------------------------------------------------------------------------------------------------------------------------------------ normal path and order
def test_a_clean_interval_orders_proofs_ledger_campaign_marker_release_and_restores_the_hold(w):
    w.script[2] = lambda: set_job(w, state='RUNNING'); w.script[4] = lambda: set_job(w, state='FAILED')
    r, err = go(w)
    assert err is None and r['advance']['stop'] == 'terminal' and r['advance']['final_job']['state'] == 'FAILED'
    ks = kinds(w)
    assert ks.index('ledger_reserve') < ks.index('campaign_fresh') < ks.index('marker:job-started.json') < ks.index('release') and ks.index('campaign_fresh') == ks.index('marker:job-started.json') - 1
    assert ks.index('release') < ks.index('marker:job-finished.json') < ks.index('ledger_release')
    assert ('ledger_release', 'ok') in w.events and w.events[[e[0] for e in w.events].index('release')][1] == {'maintenance_hold': True, 'pause': False}   # stop is never touched
    assert ctl_now(w) == {'pause': True, 'maintenance_hold': True, 'stop': False} and r['held_confirmed'] is True and r['restore']['identity'] == 'unchanged'
    fin = marker_file(w, 'job-finished.json'); assert fin['terminal_state'] == 'FAILED' and fin['held_confirmed'] is True and marker_file(w, 'job-started.json')['job_id'] == JID and marker_file(w, 'abort.json') is None
    assert r['ledger']['rid'] == 'dk-led' and r['capture']['session']['pid'] == 222 and r['campaign_fresh']['authorization_id'] == 'auth-1'


def test_the_ledger_demand_is_the_attempt_ledgers_own_directory(w):
    w.script[1] = lambda: set_job(w, state='FAILED'); go(w)
    dem = next(e for e in w.events if e[0] == 'ledger_reserve')[1]
    assert dem[0]['path'] == str(w.tmp / 'spend') and dem[0]['kind'] == 'output' and dem[1] == {'path': str(w.canon), 'bytes': 8 << 20, 'kind': 'output', 'observe_growth': False}


# ------------------------------------------------------------------------------------------------------------------------------------ B1: every parked state
PARKED = [('BLOCKED-model', dict(state='BLOCKED', blocker={'kind': 'model'})), ('BLOCKED-disk-no-wake', dict(state='BLOCKED', blocker={'kind': 'disk'})), ('BLOCKED-host-no-wake', dict(state='BLOCKED', blocker={'kind': 'host'})),
          ('NEEDS_RECONCILIATION', dict(state='NEEDS_RECONCILIATION')), ('AWAITING_CHECK', dict(state='AWAITING_CHECK')), ('PREPARATION_REPAIRABLE', dict(state='PREPARATION_REPAIRABLE')),
          ('PAUSED-operator-hold', dict(state='PAUSED', desired_state='PAUSED')), ('unknown-future-state', dict(state='SOME_NEW_STATE'))]


@pytest.mark.parametrize('name,change', PARKED, ids=[p[0] for p in PARKED])
def test_every_parked_state_ends_the_interval_writes_the_marker_and_restores_the_hold(w, name, change):
    w.script[2] = lambda: set_job(w, **change)
    r, err = go(w)
    assert err is None and r['advance']['stop'] == 'parked' and w.tick < 10
    fin = marker_file(w, 'job-finished.json'); assert fin['terminal_state'] == change['state'] and fin['observer_stop'] == 'parked'
    assert ctl_now(w)['pause'] is True and ctl_now(w)['maintenance_hold'] is True and ('ledger_release', 'ok') in w.events


@pytest.mark.parametrize('state', ['DELIVERED', 'FAILED', 'ROLLED_BACK', 'STOPPED'])
def test_every_terminal_state_ends_the_interval(w, state):
    w.script[1] = lambda: set_job(w, state=state)
    r, err = go(w); assert err is None and r['advance']['stop'] == 'terminal' and marker_file(w, 'job-finished.json')['terminal_state'] == state and r['held_confirmed']


NOT_PARKED = [('PAUSED-supervisor-resumes', dict(state='PAUSED')), ('BLOCKED-disk-woken', dict(state='BLOCKED', blocker={'kind': 'disk'})), ('RUNNING', dict(state='RUNNING')), ('LEASE_EXPIRED', dict(state='LEASE_EXPIRED'))]


@pytest.mark.parametrize('name,change', NOT_PARKED, ids=[p[0] for p in NOT_PARKED])
def test_states_the_supervisor_resumes_itself_are_observed_until_the_job_really_ends(w, monkeypatch, name, change):
    if name == 'BLOCKED-disk-woken': monkeypatch.setattr(SW, '_disk_wake', lambda j: True)
    if name == 'RUNNING': change = dict(change, lease={'owner': 'x', 'pid': os.getpid(), 'token': H._start_token(os.getpid()), 'generation': 1}, heartbeat_at=time.time())
    w.script[1] = lambda: set_job(w, **change); w.script[5] = lambda: set_job(w, state='FAILED', blocker=None)
    r, err = go(w); assert err is None and r['advance']['stop'] == 'terminal' and w.tick >= 5


def test_a_parked_job_with_a_pending_host_result_for_it_keeps_being_observed(w):
    w.lanes['hooks'] = [{'binding': {'task_id': JID}}]; w.script[1] = lambda: set_job(w, state='BLOCKED', blocker={'kind': 'host'}); w.script[4] = lambda: w.lanes.update(hooks=[])
    r, err = go(w); assert err is None and r['advance']['stop'] == 'parked' and w.tick >= 4


# ------------------------------------------------------------------------------------------------------------------------------------ I2: foreign runnable lanes
LANES = {'second-runnable-source-job-after-ours': lambda w: add_runnable_job(w), 'foreign-paused-source-job': lambda w: add_runnable_job(w, state='PAUSED'), 'work-order': lambda w: w.lanes.update(wo='wo-1'),
         'legacy-queued': lambda w: w.lanes.update(legacy={'lj': 'QUEUED'}), 'legacy-verifying': lambda w: w.lanes.update(legacy={'lj': 'VERIFYING'}), 'legacy-running': lambda w: w.lanes.update(legacy={'lj': 'RUNNING'}),
         'side-task': lambda w: w.lanes.update(side=True), 'operational-learning': lambda w: w.lanes.update(ol=['ol-1']), 'foreign-workflow-hook': lambda w: w.lanes.update(hooks=[{'binding': {'task_id': 'other'}}]),
         'open-workflow-graph': lambda w: (w.s.set(WG.GRAPHS, ['wo-g']), w.s.set(WO.JOB + 'wo-g', {'graph': {'state': 'RUNNING'}}))}


@pytest.mark.parametrize('lane', list(LANES))
def test_a_foreign_runnable_lane_before_release_refuses_with_an_abort_marker_and_never_releases(w, lane):
    LANES[lane](w)
    r, err = go(w)
    assert isinstance(err, AssertionError) and r['prestart_failed'] and 'release' not in kinds(w) and 'ledger_reserve' not in kinds(w)   # refused before the ledger and before the release
    assert ctl_now(w) == {'pause': True, 'maintenance_hold': True, 'stop': False} and r['held_confirmed'] is True and marker_file(w, 'job-started.json') is None
    assert marker_file(w, 'abort.json')['reason'].startswith('prestart refusal') and r['abort_marker'] == {'written': True}


@pytest.mark.parametrize('lane', list(LANES))
def test_a_foreign_runnable_lane_appearing_during_the_interval_ends_it_and_restores_the_hold(w, lane):
    w.script[2] = lambda: LANES[lane](w)
    r, err = go(w)
    assert err is None and r['advance']['stop'].startswith('foreign work') and 'release' in kinds(w)
    assert ctl_now(w)['pause'] is True and r['held_confirmed'] is True and marker_file(w, 'job-finished.json')['observer_stop'].startswith('foreign work')


def test_a_foreign_job_queued_AFTER_ours_is_seen_although_next_runnable_would_return_only_ours(w, monkeypatch):
    add_runnable_job(w)
    assert SW.next_runnable(w.s) == JID and H.runnable_source_ids(w.s) == [JID, 'sj-foreign000001']
    r, err = go(w); assert isinstance(err, AssertionError)


def test_a_late_foreign_job_between_the_ledger_and_the_marker_is_caught_by_the_second_check(w, monkeypatch):
    real = H.fresh_campaign; monkeypatch.setattr(H, 'fresh_campaign', lambda s: (add_runnable_job(w), real(s))[1])
    r, err = go(w)
    assert isinstance(err, AssertionError) and 'foreign runnable work appeared' in str(err) and 'release' not in kinds(w) and ('ledger_release', 'error') in w.events and marker_file(w, 'abort.json')


# ------------------------------------------------------------------------------------------------------------------------------------ I1: restrict-only cleanup
def test_owner_death_with_an_unchanged_record_is_cleaned_up_restrict_only(w):
    def die(): w.alive[111] = False
    w.script[2] = die
    r, err = go(w)
    assert err is None and r['advance']['stop'] == 'owner not positively alive'
    assert r['restore']['identity'] == 'unchanged' and r['restore']['owner_state'] == 'dead' and r['restore']['written'] is True and r['held_confirmed'] is True
    assert ctl_now(w) == {'pause': True, 'maintenance_hold': True, 'stop': False} and r['restore']['ctl_before']['pause'] is False   # it was released, now restricted again by the authorised cleanup
    with pytest.raises(AssertionError): P9.flags(w.s, w.owner, pause=False)   # the reused p09 control would have refused a dead owner: the new path does not depend on it


def test_a_displaced_owner_is_never_controlled_and_the_cleanup_is_recorded_unconfirmed(w):
    def displace(): w.s.set(SV.INST, {'owner': 'sup-2', 'pid': 444, 'token': w.tokens[444]}); w.s.set(SV.CTL, {'pause': False, 'maintenance_hold': True, 'stop': False})   # a NEW registered supervisor, running
    w.script[2] = displace
    r, err = go(w)
    assert err is None and r['advance']['stop'].startswith('owner displaced')
    assert ctl_now(w) == {'pause': False, 'maintenance_hold': True, 'stop': False}   # untouched: no control over a foreign identity
    assert r['restore']['identity'] == 'displaced' and 'refused' in r['restore']['action'] and r['held_confirmed'] is False and r['restore'].get('written') is None
    assert marker_file(w, 'job-finished.json')['held_confirmed'] is False and ('ledger_release', 'ok') in w.events


def test_cleanup_failure_keeps_the_original_error_and_records_cleanup_error_and_unconfirmed(w, monkeypatch):
    def boom(*a, **k): w.fail_txn = True; raise RuntimeError('observer exploded')
    monkeypatch.setattr(H, 'observe', boom)
    real = O._txn; w.fail_txn = False
    class Txn:
        def __init__(s, store): s.inner = real(store)
        def __enter__(s):
            if w.fail_txn: raise OSError('database is locked')
            return s.inner.__enter__()
        def __exit__(s, *a): return s.inner.__exit__(*a)
    monkeypatch.setattr(O, '_txn', Txn)
    r, err = go(w)
    assert isinstance(err, RuntimeError) and str(err) == 'observer exploded' and r['error'] == 'RuntimeError: observer exploded'   # the ORIGINAL error survives and propagates
    assert r['cleanup_error'] == 'OSError: database is locked' and r['held_confirmed'] is False and r['restore']['held_observed'] is False   # released, could not restore: said plainly
    assert marker_file(w, 'job-finished.json')['held_confirmed'] is False and ('ledger_release', 'error') in w.events


def test_a_cleanup_function_that_itself_raises_still_finishes_the_marker_and_the_ledger(w, monkeypatch):
    w.script[1] = lambda: set_job(w, state='FAILED')
    monkeypatch.setattr(H, 'restore_hold', lambda *a, **k: (_ for _ in ()).throw(KeyError('x')))
    r, err = go(w)
    assert err is None and r['cleanup_error'] == "KeyError: 'x'" and r['held_confirmed'] is False and marker_file(w, 'job-finished.json') and ('ledger_release', 'ok') in w.events


def test_the_release_itself_failing_still_restores_and_reports(w):
    w.alive[111] = False   # dies between the proofs and the release: p09 flags refuses
    w.ctl.observed = lambda s: (w.events.append(('observed',)), dict(w.owner))[1]
    r, err = go(w)
    assert isinstance(err, AssertionError) and r['restore']['written'] is True and ctl_now(w)['pause'] is True and marker_file(w, 'job-finished.json')['terminal_state'] == 'QUEUED'


def test_control_changed_by_someone_else_ends_the_interval(w):
    w.script[2] = lambda: w.s.set(SV.CTL, {'pause': True, 'maintenance_hold': True, 'stop': False})
    r, err = go(w); assert err is None and r['advance']['stop'] == 'control changed during the interval' and r['held_confirmed'] is True


def test_the_watchdog_uses_the_jobs_own_work_lease_bound(w):
    w.script[1] = lambda: set_job(w, state='RUNNING', work_lease={'expires_at': time.time() - 1}, lease={'owner': 'x', 'pid': os.getpid(), 'token': H._start_token(os.getpid()), 'generation': 1}, heartbeat_at=time.time())
    r, err = go(w); assert err is None and r['advance']['stop'] == 'job work lease expired (existing bound)' and ctl_now(w)['pause'] is True


def test_the_hard_kill_limit_is_stated_not_hidden():
    assert 'hard kill' in H.__doc__ and 'supervised' in H.__doc__.lower() and 'no daemon' in H.LIMITS['hard_kill'] and 'no new ceiling' in H.LIMITS['watchdog']


# ------------------------------------------------------------------------------------------------------------------------------------ pre-start refusals (I3, I4, I5, I6)
def _utime_new(w): os.utime(w.root / 'src/a.py', (NOW, NOW))
def _session(w, **kw): p = w.run / 'session.json'; d = json.loads(p.read_bytes()); d.update(kw); p.write_text(json.dumps(d))
def _ready(w, **kw): p = w.run / 'control/ready.json'; d = json.loads(p.read_bytes()); d.update(kw); p.write_text(json.dumps(d))


PRESTART = {
    'checked-refuses': (lambda w, mp: setattr(w.ctl, 'checked', lambda s: (_ for _ in ()).throw(AssertionError('model drift'))), True),
    'supervisor-older-than-pinned-source': (lambda w, mp: _utime_new(w), True),
    'session-not-the-frozen-requirements': (lambda w, mp: _session(w, requirements_sha256='0' * 64), True),
    'session-other-run-root': (lambda w, mp: _session(w, run_root=str(w.tmp / 'other')), True),
    'ready-other-run-root': (lambda w, mp: _ready(w, run_root=str(w.tmp / 'other')), True),
    'session-pid-not-the-reservation-owner': (lambda w, mp: _session(w, pid=223), True),
    'obs-listener-not-exactly-the-owner': (lambda w, mp: mp.setattr(AR, '_netstat_listeners', lambda port: [('a', 333), ('b', 999)]), True),
    'no-listener': (lambda w, mp: mp.setattr(AR, '_netstat_listeners', lambda port: []), True),
    'obs-dead': (lambda w, mp: w.alive.__setitem__(333, False), True),
    'abort-file-already-present': (lambda w, mp: (w.run / 'control/abort.json').write_text('{"reason":"x"}'), False),   # wrapper already stopping: abort marker cannot be (re)written
    'wrapper-receipt-present': (lambda w, mp: (w.run / 'receipt.json').write_text('{}'), True),
    'job-started-already-present': (lambda w, mp: (w.run / 'control/job-started.json').write_text('{}'), True),
    'capture-wrapper-dead': (lambda w, mp: w.alive.__setitem__(222, False), False),   # nothing to tell: the error is recorded
    'ledger-reservation-refused': (lambda w, mp: w.lanes.update(reserve_error=True), True),
    'attempt-ledger-not-intact': (lambda w, mp: w.lanes.update(attempts={'intact': False, 'problem': 'chain broken'}), True),
    'no-campaign-authorization': (lambda w, mp: w.lanes.update(auth=None), True),
    'fixture-campaign-authorization': (lambda w, mp: w.lanes.update(auth={'authorization_id': 'a', 'fixture': True}), True),
    'job-not-queued': (lambda w, mp: set_job(w, state='BLOCKED'), True),
    'job-already-has-a-work-lease': (lambda w, mp: set_job(w, work_lease={'expires_at': NOW + 99}), True),
    'job-requirement-revision-moved': (lambda w, mp: set_job(w, requirement_revision=2), True),
    'job-held-by-operator': (lambda w, mp: set_job(w, desired_state='PAUSED'), True),
    'effective-harness-route': (lambda w, mp: mp.setattr(SW, '_eff_harness', lambda j, c: {'route': 'x'}), True),
    'stored-contract-differs': (lambda w, mp: set_job(w, contract_ref=w.s.put_artifact(dict(CONTRACT, objective='changed'))), True),
    'submission-not-bound-to-the-contract': (lambda w, mp: w.sub.update(contract_sha256='bad'), True),
    'supervisor-not-paused': (lambda w, mp: w.s.set(SV.CTL, {'pause': False, 'maintenance_hold': True, 'stop': False}), True),
    'supervisor-not-held': (lambda w, mp: w.s.set(SV.CTL, {'pause': True, 'maintenance_hold': False, 'stop': False}), True),
}


@pytest.mark.parametrize('name', list(PRESTART))
def test_prestart_refusals_write_an_abort_marker_when_possible_and_never_release(w, monkeypatch, name):
    PRESTART[name][0](w, monkeypatch); before = dict(ctl_now(w)); abort_possible = PRESTART[name][1]
    r, err = go(w)
    assert err is not None and r['prestart_failed'] and r['error'] and 'release' not in kinds(w) and ctl_now(w) == before and marker_file(w, 'job-started.json') in (None, {})   # nothing was released or changed
    assert r['abort_marker']['written'] is abort_possible and 'marker:job-finished.json' not in kinds(w)
    if abort_possible: assert marker_file(w, 'abort.json')['reason'].startswith('prestart refusal')
    else: assert r['abort_marker']['error']
    assert 'ledger_reserve' not in kinds(w) or ('ledger_release', 'error') in w.events   # a reserved ledger is released as error, never leaked
    assert r['held_confirmed'] is (name not in ('supervisor-not-paused', 'supervisor-not-held'))   # never released + already held = confirmed; an unheld store is reported, not "fixed"


def test_fresh_campaign_is_evaluated_after_the_ledger_and_immediately_before_the_marker(w):
    w.script[1] = lambda: set_job(w, state='FAILED'); go(w)
    ks = kinds(w); assert ks[ks.index('marker:job-started.json') - 1] == 'campaign_fresh' and ks.index('ledger_reserve') < ks.index('campaign_fresh')


# ------------------------------------------------------------------------------------------------------------------------------------ I4 unit and I3 pins
def test_supervisor_must_have_started_after_the_newest_pinned_source(w):
    ok = H.supervisor_after_sources(w.owner); assert ok['supervisor_started'] > ok['newest_source_mtime'] and ok['newest_source'] == 'src/a.py'
    _utime_new(w)
    with pytest.raises(AssertionError, match='started .* before the newest pinned source'): H.supervisor_after_sources(w.owner)
    with pytest.raises(Exception): H.supervisor_after_sources({'token': 'not-a-number'})


@pytest.fixture
def pins(tmp_path, monkeypatch):
    sup = tmp_path / 'support'; shutil.copytree(H.SUPPORT, sup)
    cfg = tmp_path / 'configs'; shutil.copytree(H.SUPPORT.parent / 'configs', cfg)
    c = json.loads(H.CONTRACT.read_bytes()); c['checks'][0]['env']['PYTHONPATH'] = str(sup)
    cp = tmp_path / 'contract.json'; cp.write_text(json.dumps(c, indent=2), encoding='utf-8')
    monkeypatch.setattr(H, 'CONTRACT', cp); monkeypatch.setattr(H, 'CONTRACT_SHA', H.sha(cp)); monkeypatch.setattr(H, 'SUPPORT', sup)
    return types.SimpleNamespace(support=sup)


def test_the_real_frozen_pins_verify_read_only():
    c = H.verify_pins(); assert c['source_group'] == 'hive-outcome-check-log-protection' and len(c['checks']) == 1


def test_pins_hold_against_a_copy_of_the_frozen_tree(pins): assert H.verify_pins()


@pytest.mark.parametrize('mutate,match', [
    (lambda p, mp: mp.setattr(H, 'CHECKER_SHA', '0' * 64), 'checker changed'), (lambda p, mp: mp.setattr(H, 'ACCEPT_SHA', '0' * 64), 'acceptance record changed'),
    (lambda p, mp: mp.setattr(H, 'REQ_SHA', '0' * 64), 'requirements changed'), (lambda p, mp: mp.setattr(H, 'ASSET_SHA', '0' * 64), 'staged asset changed'), (lambda p, mp: mp.setattr(H, 'CONTRACT_SHA', '0' * 64), 'contract changed'),
    (lambda p, mp: (p.support / 'hive/__init__.py').write_bytes(b'tampered'), 'support bytes changed'), (lambda p, mp: (p.support / 'hive/extra.py').write_text('x'), 'support file set differs'),
    (lambda p, mp: (p.support / 'hive/__init__.py').unlink(), 'support file set differs')])
def test_pin_mutations_are_refused(pins, monkeypatch, mutate, match):
    mutate(pins, monkeypatch)
    with pytest.raises(AssertionError, match=match): H.verify_pins()


def test_the_contract_must_run_the_frozen_checker_path(pins, monkeypatch, tmp_path):
    other = tmp_path / 'other-checker.py'; other.write_bytes(H.CHECKER.read_bytes()); monkeypatch.setattr(H, 'CHECKER', other)
    with pytest.raises(AssertionError, match='another checker path'): H.verify_pins()


# ------------------------------------------------------------------------------------------------------------------------------------ submit
def _submit_world(w, monkeypatch, state='QUEUED'):
    monkeypatch.setattr(SW, 'submit', lambda s, c, **kw: (w.events.append(('submit', kw)), {'job_id': JID, 'state': state})[1])
    monkeypatch.setattr(SW, 'contract_problems', lambda c: [])


def test_submit_saves_the_submission_and_leaves_the_supervisor_untouched(w, monkeypatch):
    _submit_world(w, monkeypatch); w.s.set(SW.IDX, []); r = {}
    H.submit_job(w.s, CONTRACT, w.ctl, r)
    sub = json.loads(H.SUBMIT.read_bytes()); assert sub['job']['job_id'] == JID and sub['post_submit_problems'] == [] and ('submit', {'intent_id': 'p10-obs-public-log-v1', 'exclusive_intent': True}) in w.events
    assert ctl_now(w) == {'pause': True, 'maintenance_hold': True, 'stop': False} and 'release' not in kinds(w)


def test_submit_saves_the_job_id_before_raising_a_post_condition(w, monkeypatch):
    _submit_world(w, monkeypatch, state='BLOCKED'); w.s.set(SW.IDX, []); r = {}
    with pytest.raises(AssertionError, match=JID): H.submit_job(w.s, CONTRACT, w.ctl, r)
    assert json.loads(H.SUBMIT.read_bytes())['post_submit_problems'] == ['job is not QUEUED']   # the id is never lost


@pytest.mark.parametrize('lane', ['work-order', 'side-task', 'operational-learning', 'legacy-queued', 'open-workflow-graph'])
def test_submit_refuses_foreign_runnable_work_before_submitting(w, monkeypatch, lane):
    _submit_world(w, monkeypatch); w.s.set(SW.IDX, []); LANES[lane](w)
    with pytest.raises(AssertionError): H.submit_job(w.s, CONTRACT, w.ctl, {})
    assert not any(e[0] == 'submit' for e in w.events) and not H.SUBMIT.exists()


def test_submit_refuses_an_existing_runnable_job_or_submission_file(w, monkeypatch):
    _submit_world(w, monkeypatch)   # our fake job is still QUEUED in the index: runnable
    with pytest.raises(AssertionError): H.submit_job(w.s, CONTRACT, w.ctl, {})
    w.s.set(SW.IDX, []); H.SUBMIT.write_text('{}')
    with pytest.raises(AssertionError): H.submit_job(w.s, CONTRACT, w.ctl, {})
    assert not any(e[0] == 'submit' for e in w.events)


def test_main_persists_the_receipt_and_falls_back_to_stdout_when_it_cannot(w, monkeypatch, capsys):
    saved = []; monkeypatch.setattr(H, 'save', lambda p, d, exclusive=True: saved.append(p))
    H.persist({'x': 1}); assert saved and saved[0].name.startswith('p10-obs-useful-run-')
    monkeypatch.setattr(H, 'save', lambda p, d, exclusive=True: (_ for _ in ()).throw(OSError('disk')))
    H.persist({'x': 1}); assert 'receipt_not_saved' in capsys.readouterr().out
