"""Admitted readback of the existing canonical owner, configuration and preservation boundaries."""
import hashlib, json, os, shutil, sqlite3, subprocess, sys, time
from pathlib import Path
from hive import disk_admission as D, work_orders as W

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
STORE = Path('C:/hive-work/demo/c5d')


def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    tag = 'cohesive-p02-audit-' + str(time.time_ns())
    dest = OUT.parent / 'autonomous/operational-snapshots' / tag
    lease = D.reserve(STORE, tag, [dict(path=str(dest), bytes=8 << 20, kind='output'),
                                 dict(path=str(STORE), bytes=8 << 20, kind='output', observe_growth=False)])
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
            bound_order_equal=report['bound_order_equal'], bound_inputs_equal=report['bound_inputs_equal'])))
    finally:
        result = D.release(STORE, lease['rid'], outcome if proc is None or proc.poll() is not None else 'unknown')
        print(json.dumps(dict(audit_hold=result['rid'], state=result['state'])))


if __name__ == '__main__': main()
