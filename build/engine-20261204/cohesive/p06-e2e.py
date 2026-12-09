"""Run existing CLI journeys with new scratch admitted on D:, using live C: metadata hold."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'src'))
from hive import disk_admission as D
from hive.storage import Store, _start_token

STORE = Path('C:/hive-work/demo/c5d')


def hashes():
    return {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted((ROOT / 'src/hive').rglob('*.py'))}


def main():
    shared = json.loads((OUT / 'p06-coordinator-admission.json').read_bytes())
    s = Store(STORE)
    try:
        h = s.get(D.REC + shared['rid'])
        if not h or h['state'] != 'RESERVED' or not h.get('token') or _start_token(h['pid']) != h['token']:
            raise RuntimeError('live shared C: metadata admission required')
    finally:
        s.close()
    sys.stdout.reconfigure(errors='replace')
    tag = 'p06-e2e-' + uuid.uuid4().hex[:8]
    dest = Path('D:/hive-work/p06-checks') / tag
    report_dir = OUT / tag  # runner requires in-project reports; existing C: report allowance
    lease = D.reserve(STORE, tag, [dict(path=str(dest), bytes=32 << 20, kind='temp')])
    before, outcome, proc = hashes(), 'unknown', None
    try:
        tmp = dest / 'tmp'
        tmp.mkdir(parents=True)
        env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'), PYTHONDONTWRITEBYTECODE='1', HIVE_PYTHON=sys.executable,
                   HIVE_RESOURCE_FIXTURE='1', TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp),
                   npm_config_cache=str(dest / 'npm-cache'), E2E_CACHE_DIR=str(dest / 'e2e-cache'))
        files = sys.argv[1:] or ['tests/e2e/work-orders.e2e.ts', 'tests/e2e/compositions.e2e.ts']
        argv = ['C:/Program Files/nodejs/node.exe', 'C:/Program Files/nodejs/node_modules/npm/bin/npx-cli.js',
                '--no-install', 'e2e', 'run', *files, '--workers', '1', '--retries', '0', '--output',
                str(report_dir), '--no-cache', '--trace=on']
        start = time.time()
        with (dest / 'stdout.txt').open('w', encoding='utf-8') as so, (dest / 'stderr.txt').open('w', encoding='utf-8') as se:
            proc = subprocess.Popen(argv, cwd=ROOT, env=env, stdout=so, stderr=se)
            code = proc.wait(timeout=180)
        outcome = 'ok'
        after = hashes()
        report = dict(argv=argv, exit=code, elapsed_s=time.time() - start, disk_rid=lease['rid'],
                      shared_c_hold=shared['rid'], declared_bytes=32 << 20,
                      measured_bytes=sum(p.stat().st_size for p in dest.rglob('*') if p.is_file()),
                      source_before=before, source_after=after, same_source=before == after,
                      result_report=str(report_dir / 'report.json'),
                      report_bytes=sum(p.stat().st_size for p in report_dir.rglob('*') if p.is_file()), classification='tools-only separate-process CLI journeys, isolated Stores, zero model calls')
        receipt = OUT / (tag + '.json')
        receipt.write_text(json.dumps(report, indent=2), encoding='utf-8')
        print(json.dumps({k: v for k, v in report.items() if k not in ('source_before', 'source_after')} | {'receipt': str(receipt)}))
        print((dest / 'stdout.txt').read_text(encoding='utf-8')[-3000:])
        print((dest / 'stderr.txt').read_text(encoding='utf-8')[-1000:])
        return code if before == after else 2
    finally:
        r = D.release(STORE, lease['rid'], outcome if proc is None or proc.poll() is not None else 'unknown')
        print(json.dumps(dict(disk_rid=lease['rid'], state=r['state'])))


if __name__ == '__main__':
    raise SystemExit(main())
