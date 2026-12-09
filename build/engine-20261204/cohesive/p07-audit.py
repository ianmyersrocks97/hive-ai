"""Admitted readback of the existing canonical owner, configuration and preservation boundaries."""
import hashlib, json, os, shutil, sqlite3, subprocess, sys, time
from pathlib import Path
from hive import disk_admission as D, work_orders as W

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
STORE = Path('C:/hive-work/demo/c5d')


def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    tag = 'cohesive-p07-audit-' + str(time.time_ns())
    dest = OUT.parent / 'autonomous/operational-snapshots' / tag
    # Small checkpoint files are within the already-live admitted coordinator report destination.
    # This readback adds no native execution/temp or separate disk allocation.
    from hive.storage import Store, _start_token
    shared = json.loads((OUT / 'p07-coordinator-admission.json').read_bytes())
    s = Store(STORE)
    try:
        lease = s.get(D.REC + shared['rid'])
        if not lease or lease['state'] != 'RESERVED' or _start_token(lease['pid']) != lease['token']:
            raise RuntimeError('live coordinator report reservation required')
    finally:
        s.close()
    proc, outcome = None, 'unknown'
    try:
        env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'), PYTHONDONTWRITEBYTECODE='1')
        proc = subprocess.Popen([sys.executable, str(OUT.parent / 'autonomous/capture_operational_snapshot.py'), '--label', tag],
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
        report['p06_preservation'] = dict(
            jobs_equal={jid:get('workorder/job/' + jid)==j for jid,j in p07base['jobs'].items()},
            accepted_artifacts_equal={p:sha(p)==h for p,h in p07base['artifacts'].items()},
            memory_records_retained={k:retained(v,get(k)) for k,v in p07base['records'].items()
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
