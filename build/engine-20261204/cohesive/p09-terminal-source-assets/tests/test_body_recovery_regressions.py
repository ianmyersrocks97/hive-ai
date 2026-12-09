"""Independent-review counterexamples: abandoned dispatch, atomic controls and resource handoff."""
import hashlib
import json
import os
import time
import pytest
from hive import body_jobs as B, disk_admission as DA, resource_leases as RL, work_orders as W
from hive import operator_runtime as O
from hive.storage import Store
from test_body_jobs import harness
from test_work_orders import order, site


def test_missing_launch_identity_abandons_but_retains_unknown_writer_hold(tmp_path):
    s = Store(tmp_path / 'state')
    art = tmp_path / 'owned/out.txt'
    rid = DA.reserve(s, 'job:disk', [dict(path=str(art.parent), bytes=1 << 20, kind='output')], fixture=True)['rid']
    dead = {'pid': os.getpid(), 'token': 'different-start-token'}
    hold = s.get(DA.REC + rid); hold.update(dead); s.set(DA.REC + rid, hold)
    s.set('workorder/job/j', {'lease': None})
    with O._txn(s):
        B.prepare_in_txn(s, job_key='workorder/job/j', fence=None, operation_id='op-never-started', invocation_id='i-absent',
            request_ref='r', input_digest='d', argv=['must-not-start'], cwd=str(tmp_path), packet_path=tmp_path/'missing.json',
            artifact=art, timeout_s=10, disk_rid=rid)
    B._commit(s, 'i-absent', 'test.dead_submitter', lambda r: r.update(submitter=dead))
    result = B.reconcile(s, job_key='workorder/job/j', fence=None, operation_id='op-never-started')
    assert result['state'] == 'ABANDONED' and not result.get('disk_released')
    assert s.get(DA.REC + rid)['state'] != 'RELEASED'
    assert 'refused' in B._run(s, 'i-absent')
    assert not art.exists()
    s.close()


def test_wait_does_not_return_before_body_resource_settlement(tmp_path, monkeypatch):
    s = Store(tmp_path / 'state'); s.set('job', {'lease': None})
    before = {'state': 'EXITED', 'outcome': 'ok', 'disk_owner': 'body', 'prepared_at': time.time(), 'timeout_s': 30}
    after = dict(before, disk_released={'at': time.time(), 'outcome': 'ok'})
    seen = []
    monkeypatch.setattr(B, 'latest', lambda *_: before)
    def reconcile(*args, **kw):
        seen.append(1)
        return before if len(seen) == 1 else after
    monkeypatch.setattr(B, 'reconcile', reconcile)
    assert B.wait(s, job_key='job', fence=None, operation_id='op', poll_s=0) == after
    assert len(seen) == 2
    s.close()


def test_failed_guard_close_does_not_claim_observed_exit(tmp_path, monkeypatch):
    s = Store(tmp_path / 'state')
    packet = tmp_path / 'packet.json'; packet.write_text('{}')
    with O._txn(s):
        B.prepare_in_txn(s, job_key='job', fence=None, operation_id='op-exit', invocation_id='i-exit',
            request_ref='r', input_digest='d', argv=['fixture-no-process'], cwd=str(tmp_path),
            packet_path=packet, artifact=tmp_path/'out.txt', timeout_s=10)
    class ExitedAdapter:
        pid, returncode = os.getpid(), 0
        def poll(self): return 0
        def wait(self, **kwargs): return 0
    monkeypatch.setattr(B.subprocess, 'Popen', lambda *args, **kwargs: ExitedAdapter())
    monkeypatch.setattr(B, '_guard', lambda: (lambda p: True, lambda: 0))
    result = B._run(s, 'i-exit')
    record = B.get(s, 'i-exit')
    assert result == {'state': 'UNKNOWN', 'outcome': 'unknown'}
    assert record['exit']['confirmed'] is False and not record.get('disk_released')
    assert any(e['event_type'] == 'body.exit_unconfirmed' for e in s.events_after('i-exit'))
    s.close()


def test_blender_readback_requires_marker_single_start_and_output_hashes(tmp_path):
    out = tmp_path / 'stdout'; art = tmp_path / 'engine-receipt.json'
    out.write_text(json.dumps({'produced': str(art), 'provider': 'native-blender-studio'}))
    (tmp_path/'scene.blend').write_bytes(b'scene'); (tmp_path/'preview.png').write_bytes(b'png')
    art.write_text(json.dumps({'outputs': {n: hashlib.sha256((tmp_path/n).read_bytes()).hexdigest() for n in ('scene.blend','preview.png')}}))
    rec = {'paths': {'stdout': str(out)}, 'artifact': str(art)}
    assert B._readback(rec)[0] is None
    ctl=tmp_path/'.engine-control'; ctl.mkdir()
    (ctl/'body-started.json').write_text(json.dumps({'state': 'COMPLETED'}))
    (ctl/'events.jsonl').write_text(json.dumps({'event': 'native-start', 'mode': 'execute'})+'\n')
    assert B._readback(rec)[1]['proves_result']
    (tmp_path/'scene.blend').write_bytes(b'changed')
    assert B._readback(rec)[0] is None


def test_late_controls_leave_verified_order_unchanged(tmp_path):
    root = tmp_path/'state'; job = W.submit(root, order(site(tmp_path/'input')))
    done = W.run_job(root, job['job_id']); assert done['state'] == 'VERIFIED'
    for kind in ('cancel', 'pause'):
        with pytest.raises(ValueError): W.control(root, job['job_id'], kind)
        assert W.inspect(root, job['job_id']) == done


def test_old_resume_cannot_release_a_new_pause_in_commit_race(tmp_path, monkeypatch):
    root = tmp_path/'state'; jid = W.submit(root, order(site(tmp_path/'input')))['job_id']
    first = W.control(root, jid, 'pause')['intent_id']; original = W._mut
    def interleaving(s, job_id, owner, fn):
        if getattr(fn, 'event_type', '') == 'workorder.control.resume':
            original(s, jid, None, lambda r: r.update(held_pause='newer-pause', desired_state='PAUSED'))
        return original(s, job_id, owner, fn)
    monkeypatch.setattr(W, '_mut', interleaving)
    with pytest.raises(ValueError): W.control(root, jid, 'resume', intent_id=first)
    kept = W.inspect(root, jid)
    assert kept['held_pause'] == 'newer-pause' and kept['desired_state'] == 'PAUSED'


def test_ordinary_settle_cannot_clear_a_harness_physical_hold(harness):
    from test_body_jobs import hreserve
    l = hreserve(harness, 'review:held')
    RL.settle_harness(harness, l['rid'], None, None, 1, completion_observed=False, outcome='timeout')
    for outcome in ('ok', 'error', 'timeout', 'cancelled'):
        with pytest.raises(RL.Refused, match='completion requires'):
            RL.settle(harness, l['rid'], 0, 0, 0, outcome)
    assert RL.status(harness, fixture=True)['physical_holds'] == [l['rid']]


def test_harness_physical_hold_counts_once_for_two_slots(harness):
    from test_body_jobs import hreserve
    l = hreserve(harness, 'review:slot-count')
    RL.settle_harness(harness, l['rid'], None, None, 1, completion_observed=False, outcome='timeout')
    st = RL.status(harness, fixture=True)
    assert st['live_leases'] == [] and st['physical_holds'] == [l['rid']]
    st['gpu_concurrency'] = 2
    assert RL._check(st, 0, 0, 0, 'coding_harness', time.time()) == (True, None)


def test_pause_cancel_retry_still_requires_matching_resume(tmp_path):
    root = tmp_path/'state'; jid = W.submit(root, order(site(tmp_path/'input')))['job_id']
    intent = W.control(root, jid, 'pause')['intent_id']
    W.control(root, jid, 'cancel')
    retried = W.retry(root, jid, 'retry cancelled order')
    assert retried['desired_state'] == 'PAUSED' and retried['held_pause'] == intent
    assert W.next_runnable(root) != jid
    with pytest.raises(ValueError): W.control(root, jid, 'resume', intent_id='wrong')
    W.control(root, jid, 'resume', intent_id=intent)
    assert W.next_runnable(root) == jid


def test_body_plumbing_failure_keeps_mind_owned_disk_charged(tmp_path, monkeypatch):
    from test_body_jobs import fixture
    # This fixture tests a post-admission fault, not workstation free capacity.
    # The outer test wrapper still admits and charges its real temp footprint.
    monkeypatch.setattr(DA, 'free_bytes', lambda _: 2 << 30)
    root, jid, counter = fixture(tmp_path)
    def fail_launch(*args): raise OSError('injected commit failure after launch boundary')
    monkeypatch.setattr(B, 'launch', fail_launch)
    result = W.run_job(root, jid)
    assert result['state'] == 'BLOCKED' and len(result['steps'][0]['attempts']) == 1
    attempt = result['steps'][0]['attempts'][0]
    assert attempt['state'] == 'RUNNING' and attempt['outbox_state'] == 'UNKNOWN'
    s = Store(root)
    assert s.get(DA.REC + result['disk_lease'])['state'] == 'UNCERTAIN'
    assert 'plumbing error' in result['blocker']
    assert not counter.exists()
    s.close()


def test_completed_body_result_retries_ack_without_second_native_start(tmp_path, monkeypatch):
    from test_body_jobs import fixture, starts, body_rec
    monkeypatch.setattr(DA, 'free_bytes', lambda _: 2 << 30)
    root, jid, counter = fixture(tmp_path)
    original = W._mut; failed = []
    def once(s, job_id, owner, fn):
        if getattr(fn, 'event_type', '') == 'workorder.body_resolved' and not failed:
            failed.append(True)
            raise OSError('injected acknowledgement Store failure')
        return original(s, job_id, owner, fn)
    monkeypatch.setattr(W, '_mut', once)
    interrupted = W.run_job(root, jid)
    first_invocation = interrupted['steps'][0]['attempts'][0]['invocation_id']
    assert interrupted['state'] == 'BLOCKED' and interrupted['steps'][0]['attempts'][0]['state'] == 'RUNNING'
    W.retry(root, jid, 'transient Store fault resolved')
    done = W.run_job(root, jid)
    assert done['state'] == 'VERIFIED', done['blocker']
    assert len(done['steps'][0]['attempts']) == 1 and len(starts(counter)) == 1
    assert body_rec(root, jid)[1]['invocation_id'] == first_invocation


def test_popen_failure_fences_the_unregistered_invocation(tmp_path, monkeypatch):
    s = Store(tmp_path/'state')
    with O._txn(s):
        B.prepare_in_txn(s, job_key='job', fence=None, operation_id='op-spawn', invocation_id='i-spawn',
            request_ref='r', input_digest='d', argv=['unused'], cwd=str(tmp_path),
            packet_path=tmp_path/'packet.json', artifact=tmp_path/'out.txt', timeout_s=10)
    def fail(*args, **kwargs): raise OSError('injected Popen failure')
    monkeypatch.setattr(B.subprocess, 'Popen', fail)
    result = B.launch(s, 'i-spawn')
    assert result['state'] == 'ABANDONED' and 'Popen failure' in result['launch_error']
    assert 'refused' in B._run(s, 'i-spawn')
    s.close()
