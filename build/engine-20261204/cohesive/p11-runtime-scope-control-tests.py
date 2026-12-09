"""Controller tests: real fixture Store; simulated supervisor records, no runtime calls."""
import copy
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import pytest
from hive.storage import Store

spec = importlib.util.spec_from_file_location('scope_control', Path(__file__).with_name('p11-runtime-scope-control.py'))
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)


@pytest.fixture
def env(tmp_path, monkeypatch):
    s = Store(tmp_path / 'store')
    owner = {'owner': 'fixture-owner', 'pid': 12, 'token': 'fixture-token'}
    s.set(C.SV.INST, owner)
    s.set(C.SV.CTL, {'pause': True, 'maintenance_hold': True, 'stop': False})
    s.set(C.SV.MAINT, {'n': 31, 'last_at': 0, 'last_count': 0, 'last_composition_count': 0})
    s.set(C.SV.EPI, [{'x': 1}, {'x': 2}])
    e = SimpleNamespace(s=s, owner=owner, t=100000., ticks=0, alive='alive', on_release=None, on_tick=None, calls=0)
    monkeypatch.setattr(C, 'hold', lambda: None)
    monkeypatch.setattr(C.B, 'identity_state', lambda _o: e.alive)
    def flags(store, given, **values):
        assert C.same_owner(store, given) and e.alive == 'alive'
        c = dict(store.get(C.SV.CTL));c.update(values);store.set(C.SV.CTL, c);e.calls += 1
        if e.on_release:e.on_release()
    def sleep(_):
        e.t += 1;e.ticks += 1
        if e.on_tick:e.on_tick()
    e.ctl = SimpleNamespace(flags=flags, no_foreign_work=lambda _s: None)
    e.run = lambda scope=None: C.cycle(s,e.ctl,owner,scope or ['oplearn_observe'],3,clock=lambda:e.t,monotonic=lambda:e.t,sleep=sleep)
    def finish(state='COMPLETE', scope=None):
        scope = scope or ['oplearn_observe'];key='supervisor/maintenance/32'
        old=s.get(key)
        if old is not None:s.set(key+'/history',s.get(key+'/history',[])+[old])
        s.set(key, {'n':32,'state':state,'scope':scope,'started_at':e.t,'result':{'unit':{'kind':scope[0],'id':'observe'}}})
        if state != 'YIELDED':s.set(C.SV.MAINT,{**s.get(C.SV.MAINT),'n':32,'scoped':{'scope':scope,'last_at':e.t,'last_count':2,'last_composition_count':0}})
    e.finish=finish
    try:yield e
    finally:s.close()


def test_success_fast_cycle_and_boundary_proof(env):
    env.on_release=env.finish;r=env.run()
    assert r['status']=='COMPLETE' and r['runtime_unit_qualified'] and r['held_confirmed'] and r['boundaries_unchanged']
    assert env.s.get(C.SV.CTL)['maintenance_scope'] is None


@pytest.mark.parametrize('reason',['NOT_DUE','STOP','MAINT_NOT_INITIALIZED'])
def test_pre_release_refusals_never_release(env,reason):
    if reason=='STOP':(env.s.root/'STOP').write_text('hold')
    elif reason=='MAINT_NOT_INITIALIZED':env.s.set(C.SV.MAINT,None)
    else:env.s.set(C.SV.EPI,[])
    r=env.run();assert r['status']==reason and env.calls==0 and r['held_confirmed']


def test_matching_scope_uses_own_counters_and_ignores_expired_compositions(env):
    env.s.set(C.SV.MAINT,{**env.s.get(C.SV.MAINT),'scoped':{'scope':['oplearn_observe'],'last_at':env.t,'last_count':2,'last_composition_count':0}})
    env.s.set('composition/cycles',{'expired':{'status':'EVALUATING','deadline':1}})
    assert not C.prospective_due(env.s,['oplearn_observe'],env.t)['due']
    assert C.prospective_due(env.s,['upstream_watch'],env.t)['due']


@pytest.mark.parametrize('old_state',['COMPLETE','FAILED','YIELDED'])
def test_old_slot_is_never_accepted(env,old_state):
    env.s.set('supervisor/maintenance/32',{'n':32,'scope':['oplearn_observe'],'state':old_state,'started_at':2})
    r=env.run();assert r['status']=='REFUSED' and 'TimeoutError' in r['error'] and 'cycle' not in r and r['held_confirmed']


def test_old_yield_replaced_and_history_preserved(env):
    env.s.set('supervisor/maintenance/32',{'n':32,'scope':['upstream_watch'],'state':'YIELDED','started_at':2})
    env.on_tick=env.finish;r=env.run()
    assert r['runtime_unit_qualified'] and len(env.s.get('supervisor/maintenance/32/history'))==1


def test_fresh_yield_is_not_completion(env):
    env.on_release=lambda:env.finish('YIELDED');r=env.run()
    assert r['status']=='YIELDED' and r['held_confirmed'] and 'runtime_unit_qualified' not in r


@pytest.mark.parametrize('change',['dead','displaced','control','ordinal','stop'])
def test_observation_failure_retains_error_and_cleanup(env,change):
    def tick():
        if change=='dead':env.alive='dead'
        elif change=='displaced':env.s.set(C.SV.INST,{**env.owner,'owner':'foreign'})
        elif change=='control':env.s.set(C.SV.CTL,{**env.s.get(C.SV.CTL),'maintenance_scope':['upstream_watch']})
        elif change=='ordinal':env.s.set(C.SV.MAINT,{**env.s.get(C.SV.MAINT),'n':33})
        else:(env.s.root/'STOP').write_text('stop')
    env.on_tick=tick;r=env.run()
    assert r['status']=='REFUSED' and r['error']
    if change=='displaced':assert not r['held_confirmed'] and r['cleanup_error'] and not env.s.get(C.SV.CTL)['pause']
    else:assert r['held_confirmed'] and env.s.get(C.SV.CTL)['pause']


@pytest.mark.parametrize('lane',['side','operational','graph'])
@pytest.mark.parametrize('when',['before','during'])
def test_earlier_lanes_refused(env,monkeypatch,lane,when):
    def ready():
        if lane=='side':monkeypatch.setattr(C.ST,'runnable',lambda _s:True)
        elif lane=='operational':env.s.set(C.OL.IDX,['new']);env.s.set(C.OL.STATE+'new',{'state':'REGISTERED'})
        else:env.s.set(C.WG.GRAPHS,['g']);env.s.set(C.WO.JOB+'g',{'graph':{'state':'RUNNING'}})
    if when=='before':ready()
    else:env.on_tick=ready
    r=env.run();assert r['status']=='REFUSED' and r['held_confirmed'] and env.calls==(0 if when=='before' else 1)


@pytest.mark.parametrize('bad',['started_at','scope','n','history'])
def test_new_bad_cycle_rejected(env,bad):
    old={'n':32,'state':'YIELDED','scope':['oplearn_observe'],'started_at':1}
    env.s.set('supervisor/maintenance/32',old)
    def run():
        env.finish();r=env.s.get('supervisor/maintenance/32')
        if bad=='history':env.s.set('supervisor/maintenance/32/history',[])
        else:
            r[bad]={'started_at':1,'scope':['upstream_watch'],'n':34}[bad]
            env.s.set('supervisor/maintenance/32',r)
    env.on_release=run;r=env.run();assert r['status']=='REFUSED' and r['held_confirmed']


def test_cleanup_error_does_not_mask_original(env,monkeypatch):
    def broken(*_):raise OSError('cleanup refused')
    monkeypatch.setattr(C,'restrict',broken);r=env.run()
    assert 'TimeoutError' in r['error'] and 'cleanup refused' in r['cleanup_error'] and r['after'] and not r['held_confirmed']


def test_mutated_lease_value_detected_without_index_change(env):
    env.s.set(C.RL.IDX,['l']);env.s.set(C.RL.LEASE+'l',{'state':'SETTLED','usage':1})
    def finish():
        env.finish();env.s.set(C.RL.LEASE+'l',{'state':'SETTLED','usage':2})
    env.on_release=finish;r=env.run()
    assert 'model_leases_sha256' in r['validation_error'] and 'runtime_unit_qualified' not in r


def test_complete_with_wrong_unit_is_not_qualified(env):
    def finish():
        env.finish();rec=env.s.get('supervisor/maintenance/32');rec['result']['unit']['kind']='promote';env.s.set('supervisor/maintenance/32',rec)
    env.on_release=finish;r=env.run()
    assert 'no requested runtime unit' in r['validation_error'] and r['held_confirmed']


def test_hold_checks_exact_owner(monkeypatch):
    for patch in ({'pid':2},{'token':'wrong'},{'state':'RELEASED'}):
        record={'state':'RESERVED','pid':21792,'token':'134410452943140077',**patch}
        ro=SimpleNamespace(get=lambda _k:record,close=lambda:None)
        monkeypatch.setattr(C,'ReadOnlyStore',lambda _p:ro);monkeypatch.setattr(C,'_start_token',lambda _p:record['token'])
        with pytest.raises(AssertionError):C.hold()


def test_quiet_accepts_real_readonly_store_and_detects_work_order(env):
    ro=C.ReadOnlyStore(env.s.root)
    try:
        C.quiet(ro,env.ctl)
        env.s.set(C.WO.INDEX,['foreign'])
        env.s.set(C.WO.JOB+'foreign',{'state':'QUEUED'})
        with pytest.raises(AssertionError,match='foreign runnable work order'):C.quiet(ro,env.ctl)
    finally:ro.close()
