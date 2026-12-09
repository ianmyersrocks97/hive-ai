"""One ordinary registered-supervisor source task inside an owned OBS interval.
No source executor, model lifecycle, observer scheduler, OBS control or daemon is added.

Safety model (read this before relying on it):
 * The helper runs SUPERVISED: it restores pause/hold in a `finally`. A hard kill of THIS process (TerminateProcess, console close, harness kill) cannot execute that
   `finally`, so after one the canonical control may be left unpaused. That limit is real and is NOT hidden by a daemon or a promise; run it detached with a harness
   timeout longer than the work-lease-bounded interval, and recover with the registered owner's own control if it happens.
 * Cleanup is restrict-only (sets pause/maintenance_hold True, never clears anything) inside one fenced transaction that requires the SAME recorded owner identity
   (owner+pid+token). A dead owner with an unchanged record is authorised; a displaced owner is NEVER controlled: the cleanup is recorded UNCONFIRMED and refused.
"""
import argparse, ast, hashlib, importlib.util, json, os, re, time
from pathlib import Path
from hive import body_jobs as B, disk_admission as DA, m2_model as M, operator_runtime as O, resource_leases as RL, source_workflow as SW, supervisor as SV
from hive import side_tasks as ST, operational_learning as OL, work_orders as W, workflow_graph as WG
from hive.storage import Store, _lease_alive, _start_token
from hive.executable_skills import ReadOnlyStore

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
CAN = Path('C:/hive-work/demo/c5d')
CONTRACT = OUT / 'p10-obs-public-log.contract.json'
CONTRACT_SHA = '6b6ee5b3965c45dd41ab8222f645faf7ed268460ec457ec6ad0856b1e71a1993'
ASSET_SHA = '82dda0abe0824c03ed0e1ff3af0d691cec042b40ab35d925542c5d435b310426'
CHECKER = OUT / 'p09-public-log-check-v2.py'
CHECKER_SHA = '9f51fe871f039c3883acc06085b0688ea6b6e557377396a043e76b67a79a9c7b'
ACCEPT = OUT / 'p09-public-log-acceptance-v2.json'
ACCEPT_SHA = '892a7b7085f190f8c7df622ab4721dd3d0d486706ba702efd15250f31846bae6'
SUPPORT = Path('C:/hive-work/p09-checks/public-log-independent-v1/support')
REQ = OUT / 'p10-obs-requirements.json'
REQ_SHA = '1a6d732b356526e029292b281c08460ae5812d19270e5764ff40601026511025'
READY = OUT / 'p09-operational-ready.json'
SUBMIT = OUT / 'p10-obs-useful-submission.json'
HOLD = ('dk-bb2e4055a3ec', 21792, '134410452943140077')
ACTIVE = ('QUEUED', 'RUNNING', 'LEASE_EXPIRED')   # states the supervisor itself drives; every other non-terminal state is parked (or auto-resumed, see phase())
LIMITS = {'hard_kill': 'a hard kill of this process cannot run the finally: supervised-only; no daemon, no guarantee', 'pre_claim_wait': 'a QUEUED job has no existing deadline: observation ends only on owner/control/foreign-work change',
          'watchdog': 'a RUNNING job is bounded by its own work_lease.expires_at (existing bound, no new ceiling)'}
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()


def hold():
    s = ReadOnlyStore(CAN)
    try: h = s.get(DA.REC + HOLD[0]); assert h['state'] == 'RESERVED' and h['pid'] == HOLD[1] and h['token'] == HOLD[2] and _start_token(h['pid']) == h['token']
    finally: s.close()


def save(path, data, exclusive=True):
    hold()
    with Path(path).open('x' if exclusive else 'w', encoding='utf-8') as f: json.dump(data, f, indent=2, default=str)


def load_controls():
    spec = importlib.util.spec_from_file_location('p09_controls', OUT / 'p09-runtime.py'); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); m.HID = None; m.JID = None
    return m


# ------------------------------------------------------------------------------------------------------------------------------- frozen pins
def verify_pins():
    """Contract, asset, checker, acceptance record, the 120-file support closure (file set AND every sha against the frozen manifest) and the requirements. -> the contract."""
    assert sha(CONTRACT) == CONTRACT_SHA, 'contract changed'
    c = json.loads(CONTRACT.read_bytes()); assert SW.contract_problems(c) == []
    assert sha(c['assets'][0]['from']) == ASSET_SHA, 'staged asset changed'
    assert sha(CHECKER) == CHECKER_SHA, 'checker changed'; assert sha(ACCEPT) == ACCEPT_SHA, 'acceptance record changed'; assert sha(REQ) == REQ_SHA, 'requirements changed'
    assert len(c['checks']) == 1, 'contract must carry exactly the frozen checker'
    spec = c['checks'][0]; code = spec['argv'][-2]
    assert Path(ast.literal_eval(re.search(r"p=('(?:[^'\\]|\\.)*')", code).group(1))).resolve() == CHECKER.resolve(), 'contract runs another checker path'
    assert Path(spec['env']['PYTHONPATH']).resolve() == SUPPORT.resolve(), 'contract support path differs'
    acc = json.loads(ACCEPT.read_bytes()); manifest = {m['path']: m['sha256'] for m in acc['support_manifest']}
    on_disk = {str(p.relative_to(SUPPORT)).replace('\\', '/') for p in SUPPORT.rglob('*') if p.is_file() and '__pycache__' not in p.parts}
    assert on_disk == set(manifest) and len(manifest) == 120, 'support file set differs from the frozen manifest'
    bad = [rel for rel, h in manifest.items() if sha(SUPPORT / rel) != h]; assert not bad, 'support bytes changed: ' + ', '.join(bad[:5])
    for m in acc['config_manifest']: assert sha(SUPPORT.parent / m['path']) == m['sha256'], 'support config changed: ' + m['path']
    return c


def filetime_epoch(token): return int(token) / 1e7 - 11644473600   # storage._start_token is a Windows FILETIME string


def supervisor_after_sources(owner):
    """The registered supervisor loaded its modules at its own start: it must have started AFTER the newest pinned source byte (hash pins alone do not prove loaded code)."""
    files = json.loads(READY.read_bytes())['files']
    newest, rel = max((((ROOT / r).stat().st_mtime, r) for r in files))
    started = filetime_epoch(owner['token']); assert started > newest, f'supervisor started {started} before the newest pinned source {rel} ({newest}): restart it onto the reviewed bytes'
    return {'supervisor_started': started, 'newest_source_mtime': newest, 'newest_source': rel}


# ------------------------------------------------------------------------------------------------------------------------------- runnable lanes
def runnable_source_ids(s):
    """EVERY source job the supervisor would drive now (mirrors source_workflow.next_runnable per job instead of returning only the first)."""
    out, now = [], time.time()
    for i in s.get(SW.IDX, []) or []:
        j = s.get(SW.JOB + i) or {}
        if j.get('desired_state', 'RUNNING') != 'RUNNING': continue
        st, kind, lz = j.get('state'), (j.get('blocker') or {}).get('kind'), j.get('lease') or {}
        if (st in ('QUEUED', 'PAUSED', 'LEASE_EXPIRED') or (st == 'BLOCKED' and ((kind == 'disk' and SW._disk_wake(j)) or (kind == 'host' and WG.host_wake(s, j))))
                or (st == 'RUNNING' and not _lease_alive(lz.get('pid'), lz.get('token'), j.get('heartbeat_at'), now, 900))): out.append(i)
    return out


def foreign_work(s, jid):
    """Reasons something other than `jid` could run when the supervisor is released (empty = clean): other runnable source jobs, work orders, any non-terminal legacy job,
    runnable side tasks, actionable operational-learning hypotheses, workflow hooks not bound to the job, open workflow graphs."""
    why = []
    if (extra := [i for i in runnable_source_ids(s) if i != jid]): why.append(f'foreign runnable source jobs {extra}')
    if (order := W.next_runnable(s)) is not None: why.append(f'foreign work order {order}')
    if (legacy := [j for j in SV.job_ids(s) if SV.get_job(s, j)['state'] not in SV.TERMINAL]): why.append(f'legacy supervisor jobs not terminal {legacy[:5]}')
    if ST.runnable(s): why.append('side task runnable')
    if OL.actionable(s): why.append(f'operational-learning actionable {list(OL.actionable(s))[:5]}')
    if (hooks := [h for h in WG.pending_hooks(s) if (h.get('binding') or {}).get('task_id') != jid]): why.append(f'foreign workflow hooks {len(hooks)}')
    if (graphs := [g for g in s.get(WG.GRAPHS, []) or [] if ((s.get(W.JOB + g) or {}).get('graph') or {}).get('state') not in (None, 'DONE', 'FAILED')]): why.append(f'open workflow graphs {graphs[:5]}')
    return why


def owner_problem(s, owner):
    """Exact owner registration at EVERY observation: the instance record is still this owner+pid+token and that identity is positively alive."""
    cur = s.get(SV.INST) or {}
    if not owner or not all(cur.get(k) == owner.get(k) for k in ('owner', 'pid', 'token')): return 'owner displaced: the instance record differs from the observed registered supervisor'
    return None if B.identity_state(owner) == 'alive' else 'owner not positively alive'


def phase(s, j, jid):
    """None = keep observing; otherwise why observation ends. Parked is every non-terminal state the supervisor does not itself resume (BLOCKED, NEEDS_RECONCILIATION,
    AWAITING_CHECK, PREPARATION_REPAIRABLE, PAUSED under an operator hold, any unknown state); PAUSED/BLOCKED that the supervisor auto-resumes keep being observed."""
    if j is None: return 'job record missing'
    st = j.get('state')
    if st in SW.TERMINAL: return 'terminal'
    if st in ACTIVE or jid in runnable_source_ids(s): return None
    if any((h.get('binding') or {}).get('task_id') == jid for h in WG.pending_hooks(s)): return None   # a host result for THIS job is pending
    return 'parked'


# ------------------------------------------------------------------------------------------------------------------------------- capture / markers
def capture_hold(run):
    session = json.loads((run / 'session.json').read_bytes()); s = ReadOnlyStore(CAN)
    try: r = s.get(DA.REC + session['reservation'])
    finally: s.close()
    assert r and r['state'] == 'RESERVED' and B.identity_state({'pid': r['pid'], 'token': r['token']}) == 'alive', 'capture wrapper reservation/owner is not live'
    assert any(Path(d['path']).resolve() == run.resolve() for d in r['demands'])
    return r


def capture_proof(run):
    """Wrapper session, OBS identity, listener and the control-file state, all bound to THIS run root and the frozen requirements."""
    r = capture_hold(run); session = json.loads((run / 'session.json').read_bytes())
    ready = json.loads((run / 'control/ready.json').read_bytes()); owned = json.loads((run / 'owner.json').read_bytes())
    assert session['requirements_sha256'] == REQ_SHA, 'wrapper session is not pinned to the frozen requirements'
    assert Path(session['run_root']).resolve() == run.resolve() and Path(ready['run_root']).resolve() == run.resolve(), 'session/ready belong to another run root'
    assert (session['pid'], str(session['token'])) == (r['pid'], str(r['token'])), 'session owner is not the reservation owner'
    assert ready['pid'] == owned['pid'] and ready['token'] == owned['token'] and B.identity_state(owned) == 'alive'
    from hive import adapter_runtime as AR
    assert {pid for address, pid in AR._netstat_listeners(27110)} == {owned['pid']}, 'listener on 27110 is not exactly the owned OBS'
    for n in ('abort.json', 'job-started.json', 'job-finished.json'): assert not (run / 'control' / n).exists(), n + ' already exists'
    assert not (run / 'receipt.json').exists(), 'the wrapper already finished'
    return {'reservation': r, 'session': session, 'ready': ready, 'owner': owned}


def marker(run, name, data):
    capture_hold(run)
    p = run / 'control' / name; assert not p.exists()
    tmp = p.with_suffix('.tmp'); tmp.write_text(json.dumps(data, indent=2, default=str), encoding='utf-8'); tmp.replace(p)


def abort_marker(run, reason):
    """Pre-start refusal after OBS is already recording: tell the wrapper so it stops promptly instead of recording to its allowance. Best effort, recorded either way."""
    try: marker(run, 'abort.json', {'reason': reason, 'at': time.time(), 'helper_sha256': sha(__file__)}); return {'written': True}
    except Exception as e: return {'written': False, 'error': type(e).__name__ + ': ' + str(e)}


def fresh_campaign(s):
    att = M.campaign_attempts(); assert att['intact'] and att.get('problem') is None, 'campaign attempt ledger is not intact'
    auth = RL.campaign_authorization(s); assert auth and not auth.get('fixture'), 'no active non-fixture campaign authorization'
    return {k: att.get(k) for k in ('total', 'used', 'remaining', 'ledger', 'intact')} | {'authorization_id': auth.get('authorization_id')}


# ------------------------------------------------------------------------------------------------------------------------------- restriction-only cleanup
def restore_hold(s, owner, released):
    """Restrict-only, fenced, idempotent. Same recorded owner (dead or alive): set pause + maintenance_hold True in ONE transaction. Displaced or missing owner: NOT touched
    (recorded unconfirmed). Never raises: every failure becomes cleanup_error and held_confirmed False."""
    info = {'at': time.time(), 'released': released}
    try:
        with O._txn(s):
            cur = s.get(SV.INST) or {}
            if not owner:
                info.update(identity='unknown', action='no registered owner was observed: nothing is controlled')
            elif not all(cur.get(k) == owner.get(k) for k in ('owner', 'pid', 'token')):
                info.update(identity='displaced', action='refused: a displaced owner is never controlled', instance_now={k: cur.get(k) for k in ('owner', 'pid', 'token')})
            elif not released:
                info.update(identity='unchanged', owner_state=B.identity_state(owner), action='never released: no control written')
            else:
                ctl = dict(s.get(SV.CTL, {}) or {}); info.update(identity='unchanged', owner_state=B.identity_state(owner), ctl_before=dict(ctl))
                ctl['pause'] = True; ctl['maintenance_hold'] = True; s.set(SV.CTL, ctl); info['written'] = True
    except BaseException as e: info['cleanup_error'] = type(e).__name__ + ': ' + str(e)
    try:
        now = s.get(SV.CTL, {}) or {}; info['ctl_after'] = dict(now); info['held_observed'] = bool(now.get('pause') and now.get('maintenance_hold'))
    except BaseException as e: info['readback_error'] = type(e).__name__ + ': ' + str(e); info['held_observed'] = False
    info['held_confirmed'] = bool(info['held_observed'] and 'cleanup_error' not in info and (info.get('written') or not released))   # unreleased and still held = nothing changed by us
    return info


# ------------------------------------------------------------------------------------------------------------------------------- observation
def observe(s, jid, owner):
    """Poll until the job ends or parks, or until something other than the job is no longer safe. Returns the trace (never raises for an ordinary stop)."""
    trace = {'owner': owner, 'started_at': time.time(), 'transitions': [], 'stop': None}; last = None
    while True:
        if (why := owner_problem(s, owner)): trace['stop'] = why; break
        j = s.get(SW.JOB + jid); st = j and j.get('state'); key = (st, j and j.get('event_cursor'))
        if key != last:
            row = {'at': time.time(), 'job_state': st, 'job_event_cursor': j and j.get('event_cursor'), 'job_lease': j and j.get('lease')}; trace['transitions'].append(row); print(json.dumps(row, default=str), flush=True); last = key
        if (end := phase(s, j, jid)): trace['stop'] = end; break
        if (why := foreign_work(s, jid)): trace['stop'] = 'foreign work: ' + '; '.join(why); break
        ctl = s.get(SV.CTL, {}) or {}
        if ctl.get('pause') or ctl.get('stop') or not ctl.get('maintenance_hold'): trace['stop'] = 'control changed during the interval'; break
        wl = (j or {}).get('work_lease') or {}
        if st == 'RUNNING' and wl.get('expires_at') and time.time() > wl['expires_at']: trace['stop'] = 'job work lease expired (existing bound)'; break
        time.sleep(.1)
    trace['final_job'] = s.get(SW.JOB + jid); trace['completed_at'] = time.time()
    return trace


def finish_record(jid, final, observer, restore):
    steps = (final or {}).get('steps', {}); checks, models = [], []
    for step in steps.values():
        rc = step.get('receipt') or {}
        if isinstance(rc, dict):
            checks.extend(rc.get('checks') or [])
            for key in ('response_model', 'requested_model'):
                if rc.get(key): models.append(rc[key])
    return {'job_id': jid, 'finished_wall': time.time(), 'terminal_state': (final or {}).get('state', 'UNKNOWN'), 'observer_stop': observer, 'held_confirmed': restore.get('held_confirmed'),
            'checker': {'checks': checks, 'status': 'RECORDED' if checks else 'NOT_RUN', 'by_status': {st: sum(1 for c in checks if c.get('status') == st) for st in sorted({c.get('status') for c in checks})}},
            'model_identity': sorted(set(models)), 'notes': 'Checker records are runtime evidence; independent whole-result evaluation remains separate.'}


def run_advance(s, c, ctl, run, sub, result):
    """The one interval. Pre-start failures write abort.json; cleanup runs on every path and never replaces the original error."""
    jid = sub['job']['job_id']; ctl.JID = jid
    started = released = False; ledger = owner = None; outcome = 'error'; trace = None; restore = {'held_confirmed': False, 'note': 'not attempted'}
    try:
        try:   # ---- pre-start: nothing may run until every proof holds
            assert sub.get('contract_sha256') == CONTRACT_SHA and jid == 'sj-' + SW._sha(SW._canon(c))[:12], 'submission is not bound to the frozen contract'
            before = ctl.checked(s); owner = ctl.observed(s)
            assert (s.get(SV.CTL, {}) or {}).get('pause') and (s.get(SV.CTL, {}) or {}).get('maintenance_hold'), 'supervisor is not paused and held'
            result.update(owner=owner, checkpoint_before=s.get('current_checkpoint'), supervisor_vs_sources=supervisor_after_sources(owner))
            job = s.get(SW.JOB + jid)
            assert job and job['state'] == 'QUEUED' and job.get('desired_state', 'RUNNING') == 'RUNNING' and not job.get('work_lease') and job.get('requirement_revision', 1) == 1, 'job is not the fresh QUEUED submission'
            assert SW._eff_harness(job, c) is None and s.read_artifact(job['contract_ref']) == c, 'job contract/route differs from the frozen contract'
            assert runnable_source_ids(s) == [jid], 'the submitted job is not the only runnable source job'
            assert not (why := foreign_work(s, jid)), 'foreign runnable work: ' + '; '.join(why)
            result['capture'] = capture_proof(run)
            lp = M.campaign_limits()['_path'].parent   # the attempt ledger's own directory, never a hard-coded guess
            ledger = DA.reserve(CAN, 'p10-obs-global-ledger-' + str(time.time_ns()), [{'path': str(lp), 'bytes': 8 << 20, 'kind': 'output'}, {'path': str(CAN), 'bytes': 8 << 20, 'kind': 'output', 'observe_growth': False}])
            assert ledger['state'] == 'RESERVED' and not ledger.get('reused'); result['ledger'] = ledger
            result['campaign_fresh'] = fresh_campaign(s)   # immediately before the release, after every slow proof
            assert not (why := foreign_work(s, jid)) and runnable_source_ids(s) == [jid], 'foreign runnable work appeared: ' + '; '.join(why)
            marker(run, 'job-started.json', {'job_id': jid, 'dispatched_wall': time.time(), 'contract_sha256': CONTRACT_SHA, 'supervisor': owner}); started = True
        except BaseException as e:
            result['error'] = type(e).__name__ + ': ' + str(e); result['prestart_failed'] = True; result['abort_marker'] = abort_marker(run, 'prestart refusal: ' + result['error'][:300]); raise
        released = True
        ctl.flags(s, owner, maintenance_hold=True, pause=False)   # exact owner + positively alive, fenced; stop is never touched
        trace = observe(s, jid, owner); result['advance'] = trace; outcome = 'ok'
    except BaseException as e:
        result.setdefault('error', type(e).__name__ + ': ' + str(e)); raise
    finally:
        try: restore = restore_hold(s, owner, released)
        except BaseException as e: restore = {'held_confirmed': False, 'cleanup_error': type(e).__name__ + ': ' + str(e)}
        result['restore'] = restore; result['held_confirmed'] = restore.get('held_confirmed')
        if 'cleanup_error' in restore: result['cleanup_error'] = restore['cleanup_error']
        try:
            final = s.get(SW.JOB + jid); result['final_job'] = final; result['checkpoint_after'] = s.get('current_checkpoint')
            result['checkpoint_unchanged'] = result['checkpoint_after'] == result.get('checkpoint_before')
            if started:
                done = finish_record(jid, final, (trace or {}).get('stop') or result.get('error'), restore); result['finish_marker'] = done
                try: marker(run, 'job-finished.json', done)
                except Exception as e: result['finish_marker_error'] = type(e).__name__ + ': ' + str(e)
        except BaseException as e: result['finish_error'] = type(e).__name__ + ': ' + str(e)
        if ledger:
            try:
                unfinished = [rid for rid in s.get(RL.IDX, []) if (s.get(RL.LEASE + rid) or {}).get('state') != 'SETTLED']
                DA.release(CAN, ledger['rid'], 'unknown' if unfinished else outcome); result['ledger_final'] = s.get(DA.REC + ledger['rid']); result['unfinished_model_leases'] = unfinished
            except BaseException as e: result['ledger_release_error'] = type(e).__name__ + ': ' + str(e)


def submit_job(s, c, ctl, result):
    ctl.JID = None
    before = ctl.checked(s); owner = ctl.observed(s)
    assert (s.get(SV.CTL, {}) or {}).get('pause') and (s.get(SV.CTL, {}) or {}).get('maintenance_hold'), 'supervisor is not paused and held'
    result.update(owner=owner, checkpoint_before=s.get('current_checkpoint'), supervisor_vs_sources=supervisor_after_sources(owner))
    assert not SUBMIT.exists() and not runnable_source_ids(s) and not (why := foreign_work(s, None)), 'not clean: ' + str(foreign_work(s, None))
    job = SW.submit(s, c, intent_id='p10-obs-public-log-v1', exclusive_intent=True)
    problems = [p for ok, p in ((job['state'] == 'QUEUED', 'job is not QUEUED'), (SW._eff_harness(job, c) is None, 'an effective harness route exists')) if not ok]
    result.update(job=job, contract_sha256=CONTRACT_SHA, model_capture=before['model'], post_submit_problems=problems)
    save(SUBMIT, result)   # BEFORE any post-condition is raised: the job id is never lost
    print(json.dumps({'job_id': job['job_id'], 'submission': str(SUBMIT), 'post_submit_problems': problems}))
    assert not problems, 'submitted ' + job['job_id'] + ' but: ' + '; '.join(problems)


def persist(result):
    p = OUT / ('p10-obs-useful-run-' + str(time.time_ns()) + '.json')
    try: save(p, result)
    except BaseException as e: print(json.dumps({'receipt_not_saved': type(e).__name__ + ': ' + str(e), 'result': result}, default=str))


def main(argv=None):
    ap = argparse.ArgumentParser(); ap.add_argument('command', choices=['submit', 'advance']); ap.add_argument('--run-root'); a = ap.parse_args(argv)
    hold(); c = verify_pins()
    ctl = load_controls(); s = Store(CAN); result = {'at': time.time(), 'helper_sha256': sha(__file__), 'command': a.command, 'limits': LIMITS}
    try:
        if a.command == 'submit': submit_job(s, c, ctl, result)
        else:
            assert a.run_root, '--run-root is required'; run_advance(s, c, ctl, Path(a.run_root).resolve(), json.loads(SUBMIT.read_bytes()), result)
    except BaseException as e:
        result.setdefault('error', type(e).__name__ + ': ' + str(e)); raise
    finally:
        s.close()
        if a.command == 'advance': persist(result)


if __name__ == '__main__': main()
