"""Coordinator-only P04 acceptance through the existing paused registered supervisor.

No worker/model runs in this helper. It submits, reads and sends addressed controls.
The checked-candidate receipt is a coordinator verification checkpoint, not user approval.
All new execution must pass ordinary P01 admission in the runtime consumers.
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import zipfile

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
RUN_OUT = Path(os.environ.get('HIVE_P04_EVIDENCE_ROOT', str(OUT)))
sys.path.insert(0, str(ROOT / 'src'))
from hive import task_control as T, work_orders as W, body_jobs as B
from hive.storage import Store

CANON = Path('C:/hive-work/demo/c5d')
ENV = dict(os.environ, PYTHONPATH=str(ROOT / 'src'), PYTHONDONTWRITEBYTECODE='1')
if os.environ.get('HIVE_RESOURCE_FIXTURE') == '1':
    raise RuntimeError('actual acceptance refuses fixture mode')


def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(name): return json.loads(((RUN_OUT / name) if (RUN_OUT / name).exists() else (OUT / name)).read_bytes())
def save(name, value):
    (RUN_OUT / name).write_text(json.dumps(value, indent=2), encoding='utf-8')
    return value
def files(): return {p.relative_to(ROOT).as_posix(): sha(p) for p in sorted((ROOT / 'src/hive').rglob('*.py'))}
def hive(*args):
    p = subprocess.run([sys.executable, '-m', 'hive', '--store', str(CANON), *args], cwd=ROOT, env=ENV,
                       capture_output=True, encoding='utf-8', timeout=90)
    if p.returncode: raise RuntimeError(p.stderr[-2000:])
    return json.loads(p.stdout)
def checked():
    c = read('p04-ready.json')
    if c['source_files'] != files() or c['console_html_sha256'] != sha(ROOT / 'src/hive/console.html'):
        raise RuntimeError('checked source changed')
    return c
def inst(s):
    owner = s.get('supervisor/instance') or {}
    if B.identity_state(owner) != 'alive': raise RuntimeError('sole registered owner is not positively alive')
    return owner
def send(kind, tid, iid, **kw):
    return T.intent(CANON, dict(kind=kind, task_id=tid, intent_id=iid, **kw))
def wait(label, predicate, seconds=240):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        val = predicate()
        if val: return val
        time.sleep(.15)
    raise TimeoutError(label)


def submit_held():
    checked()
    s = Store(CANON)
    try:
        owner = inst(s)
        if not (s.get('supervisor/control') or {}).get('pause'): raise RuntimeError('existing global edit hold is required')
        binding = read('p04-handoff-input.json')
        order = read('p04-handoff.order.json')
        if sha(OUT / 'p04-handoff.order.json') != binding['order_sha256']: raise ValueError('bound order changed')
        if {n: sha(Path(order['input']) / n) for n in binding['input_manifest']} != binding['input_manifest']:
            raise ValueError('bound input changed')
        evidence = json.loads((Path(order['input']) / 'evidence.json').read_bytes())
        job = W.submit(s, order, binding={'schema': 'hive-p04-runtime-binding-v1', 'order_sha256': binding['order_sha256'],
                                         'input_manifest': binding['input_manifest'], 'public_evidence': evidence})
        jid = job['job_id']
        if job['steps'] or job['requirement_revision'] != 1: raise RuntimeError('this helper will not replay an already-started acceptance')
        pause = send('pause', jid, 'p04-hold-before-restart', expected_revision=1, reason='P04 held pause across checked-source activation')
        bound = T.bind_surface(s, jid, read('p04-t3-host-observation.json'))
        return save('p04-runtime-submitted.json', {'job_id': jid, 'held_pause': 'p04-hold-before-restart', 'owner_before': owner,
                    'pause': pause, 'surface_binding': bound, 'binding_ref': job['binding_ref'], 'at': time.time()})
    finally: s.close()


def restart():
    checked()
    spec = importlib.util.spec_from_file_location('p04_existing_restart', OUT / 'p02-test-acceptance-helper.py')
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    with contextlib.redirect_stdout(io.StringIO()):
        proof = helper.restart(None)  # sole existing task; positive PID/start-token exit before start
    sub = read('p04-runtime-submitted.json')
    s = Store(CANON)
    try:
        job = s.get(W.JOB + sub['job_id'])
        assert job['desired_state'] == 'PAUSED' and job['held_pause'] == sub['held_pause'] and not job['steps']
        assert proof['after']['owner'] != sub['owner_before']['owner']
        proof['held_job'] = {k: job[k] for k in ('job_id', 'state', 'desired_state', 'held_pause', 'requirement_revision')}
    finally: s.close()
    return save('p04-runtime-restart.json', proof)


def execute():
    checked()
    sub = read('p04-runtime-submitted.json')
    jid = sub['job_id']
    try:
        log = read('p04-runtime-events.json')
    except FileNotFoundError:
        log = {'job_id': jid, 'started_at': time.time(), 'events': []}
    log.setdefault('execution_attempts', []).append({'started_at': time.time(), 'source': checked()['source_aggregate_sha256']})
    def event(name, value):
        log['events'].append({'name': name, 'at': time.time(), 'value': value})
        save('p04-runtime-events.json', log)
        print(json.dumps({'event': name, 'at': time.time()}), flush=True)
    def refused(name, **req):
        try: T.intent(CANON, req)
        except ValueError as e: event(name, {'refused': str(e)})
        else: raise AssertionError(name + ' was wrongly accepted')
    s = Store(CANON)
    def job(): return s.get(W.JOB + jid)
    def side(sid): return s.get(W.JOB + sid)
    def model_lease(tid):
        return next((v for r in s.db.execute("SELECT value FROM kv WHERE key LIKE 'resources/lease/%'")
                     if (v := json.loads(r['value'])).get('state') == 'RESERVED' and tid in str(v.get('op_key', ''))), None)
    try:
        event('owner', inst(s))
        refused('wrong_held_resume', kind='resume', task_id=jid, expected_revision=1, intent_id='p04-wrong-held', pause_intent_id='not-the-held-pause')
        event('matching_held_resume', send('resume', jid, 'p04-first-resume', expected_revision=1, pause_intent_id=sub['held_pause']))
        event('supervisor_resume', hive('supervisor', 'resume'))
        def main_active():
            j = job()
            if j['state'] == 'BLOCKED':
                from hive import disk_admission as DA
                if j.get('disk_wake') and DA.wake_ready(j['disk_wake']): return None
                raise RuntimeError('main blocked before actual inference: ' + str(j.get('blocker')))
            call = next((v for v in j.get('composition', {}).get('calls', {}).values() if v.get('state') == 'dispatching'), None)
            lease = model_lease(jid)
            return {'state': j['state'], 'lease': lease, 'call': call, 'cursor': j['event_cursor']} if call and lease else None
        event('main_actual_call', wait('actual main model lease', main_active, 180))
        ref = sub['binding_ref']
        context = ('Selected public evidence: Blender wo-0ab27e440c0e0a7d is VERIFIED after the native observer reopened the scene and direct image inspection accepted the full character, feet, sceptre and stage. Its same healthy Body survived designated Mind replacement. '
                   'Ordinary source repair sj-0ca26f96a515 was delivered by actual claudeAgent/claude-sonnet-5-5 against pinned ce512f7; an independent frozen evaluator passed 4/4 held cases and immutable public checks passed 3/3; forward and rollback patches are retained, usage is unknown. '
                   'OpenCode1.18.33 with resident openai/gpt-oss-20b completed read/edit/check on an isolated pinned copy, independently 3/3 public checks; this is not another ordinary source delivery. OpenCode -s session resume is UNQUALIFIED. T3 Codex gpt-6.1-sol controls and same-T3-thread continuation were qualified; native provider session identity and usage are unknown. '
                   'No exposed native T3 /side pre-generation HIVE hook exists. Generic two-harness semantic continuation belongs to P05 and remains open. No model-weight training, publication or live MOM change is claimed. These are selected development acceptance facts, not private evaluation inputs.')
        req = dict(expected_revision=1, evidence=[{'ref': ref, 'sha256': ref[10:74]}], mode='interpret', context=context)
        q = send('ask', jid, 'p04-useful-question', text='What evidence supports the purple/wide scene being accepted, and what remains unqualified about coding-route recovery?', **req)
        sid = q['result']['side_id']; log['useful_side_id'] = sid
        event('useful_side_created_before_reply', q)
        q2 = send('ask', jid, 'p04-cancellable-question', text='Explain why native T3 side routing and OpenCode session resume remain limited by the recorded evidence.', **req)
        sid2 = q2['result']['side_id']; log['cancelled_side_id'] = sid2
        event('cancellable_side_created', q2)
        status = send('ask', jid, 'p04-status-question', text='What is the current status and usage?', mode='status')
        event('deterministic_status', status)
        event('hold_parent_at_boundary', send('pause', jid, 'p04-hold-for-promotion', expected_revision=1, reason='Inspect side answer and apply selected evidence before step two'))
        def side2_active():
            r = side(sid2)
            if r['state'] in ('UNKNOWN', 'FAILED', 'REFUSED', 'ANSWERED'): raise RuntimeError('cancellation window missed or side failed: ' + r['state'])
            return r if r['state'] == 'RUNNING' and model_lease(sid2) else None
        active = wait('actual second side invocation', side2_active, 300)
        event('side_cancel_in_flight', send('cancel', sid2, 'p04-side-cancel', expected_revision=1,
                                           invocation_id=active['invocations'][-1]['invocation_id'], reason='Independent side cancellation acceptance'))
        wait('positive side completion after cancel', lambda: side(sid2) if side(sid2)['state'] == 'CANCELLED' else None, 150)
        wait('useful side answer', lambda: side(sid) if side(sid)['state'] == 'ANSWERED' else None, 150)
        wait('parent held at boundary', lambda: job() if job()['state'] == 'PAUSED' and job()['desired_state'] == 'PAUSED' else None, 150)
        event('hold_supervisor_for_review', hive('supervisor', 'pause'))
        good, cancelled, parent = side(sid), side(sid2), job()
        assert good['route']['route_id'].startswith('resident:') and good['invocations']
        assert good['timing']['routed_unix'] <= good['invocations'][0]['dispatched_unix']
        assert cancelled['result'] is None and cancelled['invocations'][-1].get('late')
        assert parent['held_pause'] == 'p04-hold-for-promotion'
        event('side_outcomes_parent_intact', {'useful': T.projection(s, sid), 'cancelled': T.projection(s, sid2), 'parent': T.projection(s, jid)})
        return save('p04-runtime-side-checkpoint.json', {'job_id': jid, 'useful_side_id': sid, 'cancelled_side_id': sid2,
                    'parent_revision': 1, 'held_pause': parent['held_pause'], 'at': time.time(), 'started_at': log['started_at']})
    except BaseException as exc:
        event('error', {'type': type(exc).__name__, 'message': str(exc)})
        raise
    finally:
        event('supervisor_final_hold', hive('supervisor', 'pause'))
        s.close()


def finish():
    checked()
    cp = read('p04-runtime-side-checkpoint.json')
    review = read('p04-side-answer-review.json')
    jid, sid = cp['job_id'], cp['useful_side_id']
    s = Store(CANON)
    log = read('p04-runtime-events.json')
    def event(name, value):
        log['events'].append({'name': name, 'at': time.time(), 'value': value})
        save('p04-runtime-events.json', log)
        print(json.dumps({'event': name, 'at': time.time()}), flush=True)
    def refused(name, **req):
        try: T.intent(CANON, req)
        except ValueError as e: event(name, {'refused': str(e)})
        else: raise AssertionError(name + ' was wrongly accepted')
    def job(): return s.get(W.JOB + jid)
    try:
        good = s.get(W.JOB + sid)
        if (review.get('side_id') != sid or review.get('answer_sha256') != good['result']['answer_sha256']
                or review.get('useful') is not True):
            raise ValueError('coordinator review must bind the actual useful answer before promotion')
        if job()['state'] != 'PAUSED' or job()['held_pause'] != cp['held_pause']:
            raise ValueError('parent no longer held at reviewed boundary')
        promotion = dict(kind='promote', task_id=sid, destination_task_id=jid, expected_revision=1, intent_id='p04-once-promotion',
                         evidence=[{'ref': good['result']['answer_ref'], 'sha256': good['result']['answer_sha256']}], mode='attach_evidence')
        first = T.intent(s, promotion); again = T.intent(s, promotion)
        assert first['result']['promotion_ref'] == again['result']['promotion_ref'] and again['result'].get('duplicate')
        event('promotion_once', {'first': first, 'retry': again})
        refused('changed_payload_retry', **dict(promotion, reason='changed payload'))
        correction = 'Keep OpenCode -s session resume and generic two-harness continuation explicitly UNQUALIFIED. This handoff combines accepted Blender and runtime repair evidence only; it does not close native T3 /side integration or claim model-weight training. In the selected side answer, 3/3 means three public cases in one independent rerun, not three repeated runs. Session resume is unqualified locally, not established as an absent product feature.'
        event('late_correction', send('steer', jid, 'p04-late-correction', expected_revision=1, text=correction))
        refused('obsolete_addressed_resume', kind='resume', task_id=jid, expected_revision=1, intent_id='p04-obsolete-resume', pause_intent_id='p04-hold-for-promotion')
        event('resume_current_requirement', send('resume', jid, 'p04-final-resume', expected_revision=2, pause_intent_id='p04-hold-for-promotion'))
        event('supervisor_resume_final', hive('supervisor', 'resume'))
        final = wait('final useful main outcome', lambda: job() if job()['state'] in ('VERIFIED', 'BLOCKED') else None, 360)
        event('main_final', T.projection(s, jid))
        if final['state'] != 'VERIFIED': raise RuntimeError('main did not verify: ' + str(final.get('blocker')))
        final['p04_runtime_elapsed_s'] = time.time() - log['started_at']
        return save('p04-runtime-final-record.json', final)
    finally:
        event('supervisor_final_hold', hive('supervisor', 'pause'))
        s.close()


if __name__ == '__main__':
    result = {'submit-held': submit_held, 'restart': restart, 'execute': execute, 'finish': finish}[sys.argv[1]]()
    print(json.dumps({'phase': sys.argv[1], 'job_id': result.get('job_id'), 'receipt_written': True}))
