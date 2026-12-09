import json
import subprocess
from types import SimpleNamespace

from hive import model_dispatch as D, resource_leases as RL, local_profile as LP
from hive.storage import Store


def rig(tmp_path, monkeypatch, *, active=False, free=16000, timeout=False):
    store = Store(tmp_path / 'state')
    calls, settled = [], []
    rows = [{'identifier': 'base', 'modelKey': 'base', 'status': 'idle', 'queued': 0, 'contextLength': 32768, 'parallel': 4}]
    if active:
        rows[0]['status'] = 'busy'
    monkeypatch.setattr(D, 'load', lambda: {'backends': {'list': [{'id': 'base'}, {'id': 'small'}]}})
    monkeypatch.setattr(RL, 'status', lambda *a, **k: {'campaign_authorization': {'authorization_id': 'campaign'}})
    monkeypatch.setattr(RL, 'reserve', lambda *a, **k: {'rid': 'test-lease', 'campaign_authorization_id': 'campaign'})
    monkeypatch.setattr(RL, '_anchor', lambda *a, **k: (store, False, None))
    monkeypatch.setattr(RL, 'settle', lambda *a, **k: settled.append((a, k)))
    monkeypatch.setattr(LP, 'measure', lambda root: {'gpu_total_mib': 16303, 'gpu_free_mib': free, 'ram_available_mib': 20000, 'disk_free_mib': 5000, 'obs_running': False})
    from hive import experiment_compare, storage
    monkeypatch.setattr(experiment_compare, '_new_job', lambda: (lambda proc: True, lambda: None))
    monkeypatch.setattr(storage, '_start_token', lambda pid: 'child-token')
    def run(argv, **kw):
        args = argv[1:]
        calls.append(args)
        if args[:2] == ['ps', '--json']:
            return SimpleNamespace(stdout=json.dumps(rows))
        if '--estimate-only' in args:
            return SimpleNamespace(stdout='Estimated GPU Memory: 5.98 GiB\nEstimated Total Memory: 5.98 GiB\n')
        if timeout:
            raise subprocess.TimeoutExpired(argv, 1)
        if args[0] == 'unload':
            rows.clear()
        elif args[0] == 'load':
            rows.append({'identifier': args[1], 'modelKey': args[1], 'status': 'idle', 'queued': 0, 'contextLength': int(args[args.index('--context-length')+1]), 'parallel': int(args[args.index('--parallel')+1])})
        return SimpleNamespace(stdout='')
    monkeypatch.setattr(subprocess, 'run', run)
    class Process:
        pid = 12345
        returncode = None
        def __init__(self, argv, **kw):
            self.args = argv[1:]
            calls.append(self.args)
            key = store.get('model-lifecycle/unknown')
            saved = store.read_artifact(store.get('model-lifecycle/operation/' + key))
            assert saved['phases'][-1]['status'] == 'starting'
            assert saved['phases'][-1]['child'] is None
        def wait(self, timeout=None):
            key = store.get('model-lifecycle/unknown')
            saved = store.read_artifact(store.get('model-lifecycle/operation/' + key))
            assert saved['phases'][-1]['child']['pid'] == self.pid
            assert saved['phases'][-1]['child']['guarded']
            if self.returncode is None and timeout_flag[0]:
                timeout_flag[0] = False
                raise subprocess.TimeoutExpired(self.args, timeout)
            if self.returncode is None:
                if self.args[0] == 'unload':
                    rows.clear()
                else:
                    a = self.args
                    rows.append({'identifier': a[1], 'modelKey': a[1], 'status': 'idle', 'queued': 0, 'contextLength': int(a[a.index('--context-length')+1]), 'parallel': int(a[a.index('--parallel')+1])})
                self.returncode = 0
            return self.returncode
        def poll(self):
            return self.returncode
        def kill(self):
            self.returncode = 1
    timeout_flag = [timeout]
    monkeypatch.setattr(subprocess, 'Popen', Process)
    return store, calls, settled


def test_switch_holds_lease_and_records_actual_phases(tmp_path, monkeypatch):
    store, calls, settled = rig(tmp_path, monkeypatch)
    try:
        rec = D.lifecycle('switch', source='base', target='small', context=4096, parallel=1, operation_key='switch-1')
        assert rec['state'] == 'complete', rec
        assert rec['original']['contextLength'] == 32768
        assert [x['phase'] for x in rec['phases'] if x['phase'] in ('load', 'unload')] == ['unload', 'load']
        assert all('--all' not in c for c in calls)
        assert store.get('model-lifecycle/unknown') is None
        assert store.read_artifact(store.get('model-lifecycle/operation/switch-1'))['state'] == 'complete'
        assert settled[0][0][-1] == 'ok'
    finally:
        store.close()


def test_active_session_refuses_without_mutation(tmp_path, monkeypatch):
    store, calls, settled = rig(tmp_path, monkeypatch, active=True)
    try:
        rec = D.lifecycle('unload', source='base')
        assert rec['state'] == 'failed'
        assert not any(c[0] in ('load', 'unload') for c in calls)
        assert settled[0][0][-1] == 'error'
    finally:
        store.close()


def test_unknown_mutation_leaves_durable_latch_and_lease(tmp_path, monkeypatch):
    store, calls, settled = rig(tmp_path, monkeypatch, timeout=True)
    try:
        rec = D.lifecycle('unload', source='base', operation_key='uncertain')
        assert rec['state'] == 'unknown'
        assert store.get('model-lifecycle/unknown') == 'uncertain'
        assert not settled
        assert store.read_artifact(store.get('model-lifecycle/operation/uncertain'))['state'] == 'unknown'
    finally:
        store.close()


def test_insufficient_memory_never_loads_target(tmp_path, monkeypatch):
    store, calls, settled = rig(tmp_path, monkeypatch, free=1000)
    try:
        rec = D.lifecycle('switch', source='base', target='small', context=4096, parallel=1)
        assert rec['state'] == 'failed'
        assert 'GPU headroom' in rec['error']
        assert not any(c[0] == 'load' and '--estimate-only' not in c for c in calls)
    finally:
        store.close()


def test_reconciliation_requires_exact_idle_inventory(tmp_path, monkeypatch):
    store, calls, settled = rig(tmp_path, monkeypatch)
    try:
        rec = D.lifecycle('unload', source='base', operation_key='uncertain')
        # Simulate a crash after the acknowledged unload but before latch clear.
        store.set('model-lifecycle/unknown', 'uncertain')
        monkeypatch.setattr(RL, 'operation', lambda *a, **k: {'rid': 'test-lease', 'timeout_s': 300, 'pid': 54321, 'token': 'dead-owner'})
        monkeypatch.setattr(RL, 'settle', lambda *a, **k: {'state': 'SETTLED'})
        from hive import storage
        monkeypatch.setattr(storage, '_alive', lambda pid: False)
        import pytest
        with pytest.raises(RL.Refused, match='inventory'):
            D.reconcile_lifecycle('uncertain', expected_sessions=[{'identifier': 'base', 'modelKey': 'base', 'contextLength': 32768, 'parallel': 4}])
        assert store.get('model-lifecycle/unknown') == 'uncertain'
        expected = []
        result = D.reconcile_lifecycle('uncertain', expected_sessions=expected)
        assert result['original_ref'] == store.get('model-lifecycle/operation/uncertain')
        assert store.get('model-lifecycle/unknown') is None
        assert store.read_artifact(result['receipt_ref'])['verified_sessions'] == expected
    finally:
        store.close()


def test_cold_reload_preserves_original_configuration(tmp_path, monkeypatch):
    store, calls, settled = rig(tmp_path, monkeypatch)
    try:
        rec = D.lifecycle('cold-reload', source='base')
        assert rec['state'] == 'complete', rec
        load = next(c for c in calls if c[0] == 'load' and '--estimate-only' not in c)
        assert load[load.index('--context-length') + 1] == '32768'
        assert load[load.index('--parallel') + 1] == '4'
    finally:
        store.close()


def test_impossible_estimate_retains_working_source(tmp_path, monkeypatch):
    store, calls, settled = rig(tmp_path, monkeypatch)
    real = subprocess.run
    def estimate(argv, **kwargs):
        if '--estimate-only' in argv:
            return SimpleNamespace(stdout='', stderr='Estimated GPU Memory: 14.01 GiB\nEstimated Total Memory: 14.01 GiB\n')
        return real(argv, **kwargs)
    monkeypatch.setattr(subprocess, 'run', estimate)
    try:
        rec = D.lifecycle('cold-reload', source='base')
        assert rec['state'] == 'failed' and rec['mutated'] is False
        assert 'source retained' in rec['error']
        assert not any(c[0] == 'unload' for c in calls)
        assert store.get('model-lifecycle/unknown') is None
        assert settled[0][0][-1] == 'error'
    finally:
        store.close()


def test_reconcile_rejects_missing_or_live_child(tmp_path, monkeypatch):
    import pytest
    from hive import storage
    store, calls, settled = rig(tmp_path, monkeypatch, timeout=True)
    try:
        D.lifecycle('unload', source='base', operation_key='uncertain')
        monkeypatch.setattr(RL, 'operation', lambda *a, **k: {'rid': 'test-lease', 'timeout_s': 300, 'pid': 54321, 'token': 'dead-owner'})
        monkeypatch.setattr(storage, '_alive', lambda pid: pid == 12345)
        original = store.read_artifact(store.get('model-lifecycle/operation/uncertain'))
        original['phases'][-1].update(status='finished', server_ack={'action':'unload',
            'response_ref':store.put_artifact({'transport':'legacy-cli','returncode':0,'stdout':'unloaded'})})
        original['phases'][-1]['child'] = None
        store.set('model-lifecycle/operation/uncertain', store.put_artifact(original))
        with pytest.raises(RL.Refused, match='identity and reap proof missing'):
            D.reconcile_lifecycle('uncertain', expected_sessions=[])
        original['phases'][-1]['child'] = {'pid': 12345, 'token': 'child-token', 'guarded': True, 'reaped': False}
        store.set('model-lifecycle/operation/uncertain', store.put_artifact(original))
        with pytest.raises(RL.Refused, match='child is alive'):
            D.reconcile_lifecycle('uncertain', expected_sessions=[])
        assert store.get('model-lifecycle/unknown') == 'uncertain'
    finally:
        store.close()


def test_uncertain_legacy_cli_cannot_reconcile_by_idle_inventory(tmp_path, monkeypatch):
    import pytest
    from hive import storage
    store, calls, settled = rig(tmp_path, monkeypatch, timeout=True)
    try:
        D.lifecycle('unload', source='base', operation_key='uncertain')
        monkeypatch.setattr(RL, 'operation', lambda *a, **k: {'rid':'test-lease','timeout_s':300,'pid':54321,'token':'dead-owner'})
        monkeypatch.setattr(storage, '_alive', lambda pid: False)
        with pytest.raises(RL.Refused, match='CLI phase completion acknowledgement'):
            D.reconcile_lifecycle('uncertain', expected_sessions=[])
        assert store.get('model-lifecycle/unknown') == 'uncertain'
    finally:
        store.close()


def test_real_child_is_killed_and_reaped_on_timeout(tmp_path, monkeypatch):
    import sys
    from hive import experiment_compare
    real_popen, real_guard = subprocess.Popen, experiment_compare._new_job
    store, calls, settled = rig(tmp_path, monkeypatch)
    children = []
    try:
        monkeypatch.setattr(experiment_compare, '_new_job', real_guard)
        def spawn(argv, **kwargs):
            child = real_popen([sys.executable, '-c', 'import time; time.sleep(60)'], **kwargs)
            children.append(child)
            return child
        monkeypatch.setattr(subprocess, 'Popen', spawn)
        rec = D.lifecycle('unload', source='base', timeout_s=1, operation_key='real-child')
        assert rec['state'] == 'unknown', rec
        assert children and children[0].poll() is not None
        phase = next(p for p in rec['phases'] if p['phase'] == 'unload')
        assert phase['child']['guarded'] and phase['child']['reaped']
        assert store.get('model-lifecycle/unknown') == 'real-child'
    finally:
        store.close()


def test_cli_that_exits_nonzero_records_its_words_and_reconciles_by_exact_idle_inventory(tmp_path, monkeypatch):
    import pytest
    from hive import storage
    store, calls, settled = rig(tmp_path, monkeypatch)
    real_wait = subprocess.Popen.wait
    def failing_wait(self, timeout=None):  # the load child completes and reports failure; nothing gets loaded
        self.returncode = 1
        return 1
    monkeypatch.setattr(subprocess.Popen, 'wait', failing_wait)
    try:
        rec = D.lifecycle('switch', source='base', target='small', context=4096, parallel=1, operation_key='failed-load')
        assert rec['state'] == 'unknown' and store.get('model-lifecycle/unknown') == 'failed-load'
        phase = [p for p in rec['phases'] if p['phase'] in ('load', 'unload')][-1]
        assert phase['exit']['returncode'] == 1 and 'stderr' in phase['exit']
        monkeypatch.setattr(RL, 'operation', lambda *a, **k: {'rid': 'test-lease', 'timeout_s': 300, 'pid': 54321, 'token': 'dead-owner'})
        monkeypatch.setattr(RL, 'settle', lambda *a, **k: {'state': 'SETTLED'})
        monkeypatch.setattr(storage, '_alive', lambda pid: False)
        with pytest.raises(RL.Refused, match='inventory'):   # still needs the exact idle inventory
            D.reconcile_lifecycle('failed-load', expected_sessions=[{'identifier': 'small', 'modelKey': 'small', 'contextLength': 4096, 'parallel': 1}])
        D.reconcile_lifecycle('failed-load', expected_sessions=[{'identifier': 'base', 'modelKey': 'base', 'contextLength': 32768, 'parallel': 4}])
        assert store.get('model-lifecycle/unknown') is None
    finally:
        store.close()
