"""Admitted readback of the existing canonical owner, configuration and preservation boundaries."""
import hashlib, json, os, shutil, sqlite3, subprocess, sys, time
from pathlib import Path
from hive import disk_admission as D, work_orders as W

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
STORE = Path('C:/hive-work/demo/c5d')


def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def procedure_history_retained(old, new, read_artifact, authorized_jobs):
    """Permit only append-only, checked P08 applications/version advances.

    Prior heads are not claimed byte-identical when a fresh procedure succeeds.
    Every old version/application must remain an exact ordered prefix. A new
    version must chain from the old head and cite a known fresh P08 job.
    """
    from hive.memory_store import _sha
    details = {}
    if not isinstance(new, dict):
        return False, {'error': 'procedure table missing'}
    for pid, before in old.items():
        after = new.get(pid, {})
        old_versions, old_apps = before['versions'], before['applications']
        versions, apps = after.get('versions', []), after.get('applications', [])
        stable = all(after.get(k) == v for k, v in before.items()
                     if k not in ('version', 'current_ref', 'content_sha256', 'versions', 'applications'))
        prefix = versions[:len(old_versions)] == old_versions and apps[:len(old_apps)] == old_apps
        valid = stable and prefix and after.get('version') == before['version'] + len(versions) - len(old_versions)
        valid = valid and bool(versions) and after.get('current_ref') == versions[-1]
        previous, added = before['current_ref'], []
        try:
            # read_artifact verifies content-addressed bytes, including old versions.
            for ref in old_versions:
                read_artifact(ref)
            for index, ref in enumerate(versions[len(old_versions):], before['version'] + 1):
                version = read_artifact(ref)
                checked = (version.get('parent') == previous and version.get('version') == index
                           and version.get('procedure_id') == pid and version.get('family') == before['family']
                           and version.get('actions') == before['actions'] and version.get('status') == 'checked'
                           and version.get('source_job') in authorized_jobs and bool(version.get('check_refs')))
                valid = valid and checked
                added.append({'ref': ref, 'version': index, 'source_job': version.get('source_job'), 'checked': checked})
                previous = ref
            valid = valid and all(a.get('job_id') in authorized_jobs and bool(a.get('check_refs'))
                                  and isinstance(a.get('version'), int)
                                  and before['version'] <= a['version'] <= after.get('version', -1)
                                  for a in apps[len(old_apps):])
            if versions == old_versions:
                valid = valid and after.get('content_sha256') == before['content_sha256']
            else:
                current = read_artifact(after['current_ref'])
                contract = {k: v for k, v in current.items()
                            if k not in ('schema', 'version', 'parent', 'status', 'source_episode', 'source_job', 'check_refs', 'at')}
                valid = valid and _sha(contract) == after.get('content_sha256')
        except (OSError, ValueError, KeyError, TypeError):
            valid = False
        details[pid] = {'retained': bool(valid), 'old_head': before['current_ref'], 'current_head': after.get('current_ref'),
                        'old_versions_exact_prefix': versions[:len(old_versions)] == old_versions,
                        'old_applications_exact_prefix': apps[:len(old_apps)] == old_apps,
                        'added_versions': added, 'added_applications': len(apps) - len(old_apps)}
    return all(v['retained'] for v in details.values()), details


def main():
    tag = 'cohesive-p09-final-audit-' + str(time.time_ns())
    dest = OUT.parent / 'autonomous/operational-snapshots' / tag
    # Small checkpoint files are within the already-live admitted coordinator report destination.
    # This readback adds no native execution/temp or separate disk allocation.
    from hive.storage import _start_token
    from hive.executable_skills import ReadOnlyStore
    shared = json.loads((OUT / 'p09-coordinator-admission.json').read_bytes())
    s = ReadOnlyStore(STORE)
    try:
        lease = s.get(D.REC + shared['rid'])
        if not lease or lease['state'] != 'RESERVED' or _start_token(lease['pid']) != lease['token']:
            raise RuntimeError('live coordinator report reservation required')
    finally:
        s.close()
    proc, outcome = None, 'unknown'
    try:
        env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'), PYTHONDONTWRITEBYTECODE='1')
        proc = subprocess.Popen([sys.executable, '-B', '-X', 'utf8', str(OUT.parent / 'autonomous/capture_operational_snapshot.py'), '--label', tag],
                                cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8')
        stdout, stderr = proc.communicate(timeout=90)
        if proc.returncode: raise RuntimeError(stderr)
        report = json.loads((dest / 'snapshot.json').read_bytes())
        files = {p.relative_to(ROOT).as_posix(): sha(p) for p in sorted((ROOT / 'src/hive').rglob('*.py'))}
        report['source_files'] = files
        report['source_aggregate_sha256'] = hashlib.sha256(json.dumps(files, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        con = sqlite3.connect('file:' + (STORE / 'hive.sqlite3').as_posix() + '?mode=ro', uri=True)
        def get(k, default=None):
            row = con.execute('SELECT value FROM kv WHERE key=?', (k,)).fetchone()
            return json.loads(row[0]) if row else default
        report['disk_holds'] = [get('resources/disk/' + rid) for rid in get('resources/disk-index', [])
                                if get('resources/disk/' + rid)['state'] != 'RELEASED']
        report['bodies'] = [json.loads(r[0]) for r in con.execute("SELECT value FROM kv WHERE key LIKE 'body/inv/%'")]
        report['android'] = {jid: get('source/job/' + jid)['state'] for jid in ('sj-206f16fc3b21', 'sj-ad0176f5abf1')}
        report['p02_artifacts'] = []
        for jid in ('wo-0ab27e440c0e0a7d', 'wo-50796f748763f471'):
            j = get('workorder/job/' + jid)
            for step in j['steps']:
                folder = Path(step['accepted']).parent
                report['p02_artifacts'].append(dict(job_id=jid, state=j['state'], attempts=len(step['attempts']),
                    manifest_equal=W.manifest(folder) == step['output_manifest'],
                    scene_sha256=sha(folder / 'scene.blend'), preview_sha256=sha(folder / 'preview.png')))
        repair = get('source/job/sj-0ca26f96a515')
        report['p03_delivery'] = dict(job_id=repair['job_id'], state=repair['state'], outcome=repair['outcome'],
            patch_sha256=sha('D:/hive-jobs/sj-0ca26f96a515/deliver/change.patch'),
            rollback_sha256=sha('D:/hive-jobs/sj-0ca26f96a515/deliver/rollback.patch'))
        baseline = json.loads((OUT / 'p06-resume.json').read_bytes())
        initial = json.loads((OUT.parent / 'autonomous/operational-snapshots' / baseline['snapshot']).read_bytes())
        report['p04_zip_sha256'] = sha('D:/hive-work/p04-checks/p04-verified-wo-530e2eece0b4e727.zip')
        report['p05_delivery'] = dict(job_id='sj-f37f0b3aa94a', record_unchanged=get('source/job/sj-f37f0b3aa94a') == baseline['p05_task'],
            patch_sha256=sha('D:/hive-jobs/sj-f37f0b3aa94a/deliver/change.patch'),
            rollback_sha256=sha('D:/hive-jobs/sj-f37f0b3aa94a/deliver/rollback.patch'))
        report['historical_cohort'] = {jid:get('source/job/' + jid)['state'] for jid in baseline['historical_cohort']}
        def retained(old, new):
            if isinstance(old, dict): return isinstance(new, dict) and all(k in new and retained(v, new[k]) for k,v in old.items())
            if isinstance(old, list): return isinstance(new, list) and all(v in new for v in old)
            return old == new
        report['incumbents_retained'] = {k:retained(v, get(k)) for k,v in baseline['incumbents'].items()}
        refs = set()
        def collect_refs(value):
            if isinstance(value, dict):
                for k,v in value.items(): collect_refs(k); collect_refs(v)
            elif isinstance(value, list):
                for v in value: collect_refs(v)
            elif isinstance(value, str) and value.startswith('artifacts/') and value.endswith('.json'): refs.add(value)
        collect_refs(baseline['incumbents'])
        report['incumbent_artifact_hashes'] = {r:sha(STORE/r) for r in sorted(refs)}
        report['preservation_checks'] = dict(
            p02_equal=report['p02_artifacts']==initial['p02_artifacts'],
            p03_equal=report['p03_delivery']==initial['p03_delivery'],
            p04_zip_equal=report['p04_zip_sha256']==baseline['p04_zip_sha256'],
            p05_record_equal=report['p05_delivery']['record_unchanged'],
            p05_patch_equal=report['p05_delivery']['patch_sha256']=='18416786ac2cbfd077b77f6c452656e58c3954d2efad77712722cf8349f92fd0',
            historical_cohort_equal=report['historical_cohort']==baseline['historical_cohort'],
            incumbents_retained=all(report['incumbents_retained'].values()),
            incumbent_artifacts_content_addressed=all(Path(r).stem==h for r,h in report['incumbent_artifact_hashes'].items()))
        p07base = json.loads((OUT / 'p07-preservation-baseline.json').read_bytes())
        runtime_state = OUT / 'p08-runtime-state.json'
        known_p08 = json.loads(runtime_state.read_bytes())['jobs'] if runtime_state.exists() else []
        fresh_orders = [json.loads((OUT / name).read_bytes()) for name in
                        ('p08-procedure-fresh.order.json', 'p08-procedure-qualified.order.json')]
        authorized_procedure_jobs = set()
        for jid in known_p08:
            job = get('workorder/job/' + jid, {})
            definition = json.loads((STORE / job['definition_ref']).read_bytes()) if job.get('definition_ref') else {}
            if (job.get('state') == 'VERIFIED' and definition.get('order') in fresh_orders
                    and sha(STORE / job['definition_ref']) == Path(job['definition_ref']).stem):
                authorized_procedure_jobs.add(jid)
        def pinned_artifact(ref):
            path = STORE / ref
            if not ref.startswith('artifacts/') or path.suffix != '.json' or sha(path) != path.stem:
                raise ValueError('procedure artifact not content addressed')
            return json.loads(path.read_bytes())
        procedures_ok, report['p06_procedure_history'] = procedure_history_retained(
            p07base['records'].get('memory/procedures', {}), get('memory/procedures', {}),
            pinned_artifact, authorized_procedure_jobs)
        report['p06_preservation'] = dict(
            jobs_equal={jid:get('workorder/job/' + jid)==j for jid,j in p07base['jobs'].items()},
            accepted_artifacts_equal={p:sha(p)==h for p,h in p07base['artifacts'].items()},
            memory_records_retained={k:(procedures_ok if k == 'memory/procedures' else retained(v,get(k))) for k,v in p07base['records'].items()
                if k.startswith(('memory/', 'knowledge/'))})
        report['preservation_checks']['p06_equal'] = all(all(v.values()) for v in report['p06_preservation'].values())
        con.close()
        plans = json.loads((OUT / 'source-plans.json').read_bytes())
        report['plan_hashes_match'] = all(sha(p['path']) == p['sha256'] for p in plans['plans'])
        binding = json.loads((OUT / 'mom-task.acceptance.json').read_bytes())
        order = json.loads((OUT / binding['order']).read_bytes())
        report['bound_order_equal'] = sha(OUT / binding['order']) == binding['order_sha256']
        report['bound_inputs_equal'] = all(sha(Path(order['input']) / n) == e['sha256'] for n, e in binding['input_manifest'].items())
        report['accepted_artifacts'] = []
        for name in ('artifact-a-v2-inspect.stdout.json', 'artifact-b-inspect.stdout.json'):
            old = json.loads((OUT.parent / name).read_bytes())
            for step in old['steps']:
                folder = Path(step['accepted']).parent
                report['accepted_artifacts'].append(dict(job_id=old['job_id'], accepted=step['accepted'],
                    manifest_equal=W.manifest(folder) == step['output_manifest'],
                    scene_sha256=sha(folder / 'scene.blend'), preview_sha256=sha(folder / 'preview.png')))
        report['disk_free_bytes'] = {p: shutil.disk_usage(p).free for p in ('C:/', 'D:/')}
        p08base = json.loads((OUT / 'p08-preservation-baseline.json').read_bytes())
        con2 = sqlite3.connect('file:' + (STORE / 'hive.sqlite3').as_posix() + '?mode=ro', uri=True)
        report['p07_preservation'] = {
            'records_equal': {k: json.loads(con2.execute('SELECT value FROM kv WHERE key=?', (k,)).fetchone()[0]) == v for k,v in p08base['records'].items()},
            'artifacts_equal': {p: sha(p) == h for p,h in p08base['artifacts'].items()}}
        con2.close()
        report['preservation_checks']['p07_equal'] = all(all(v.values()) for v in report['p07_preservation'].values())
        report['audit_disk_rid'] = lease['rid']
        (dest / 'snapshot.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        outcome = 'ok'
        print(json.dumps(dict(snapshot=str(dest / 'snapshot.json'), sha256=sha(dest / 'snapshot.json'),
            source=report['source_aggregate_sha256'], owner=report['canonical']['supervisor_instance'],
            control=report['canonical']['supervisor_control'], owner_check=report['canonical'].get('supervisor_process_check'),
            full_config_equal=report['gpt_original_full_config_equal'], disk_free=report['disk_free_bytes'],
            other_disk_holds=[r for r in report['disk_holds'] if r['rid'] != lease['rid']],
            unsettled_model=report['canonical']['nonsettled_leases'], bodies=len(report['bodies']), android=report['android'],
            accepted_artifacts=report['accepted_artifacts'], plans_equal=report['plan_hashes_match'],
            bound_order_equal=report['bound_order_equal'], bound_inputs_equal=report['bound_inputs_equal'],
            preservation_checks=report['preservation_checks'])))
    finally:
        print(json.dumps(dict(shared_audit_hold=lease['rid'], state='RETAINED_FOR_COORDINATOR', outcome=outcome)))


if __name__ == '__main__': main()
