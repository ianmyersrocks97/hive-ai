"""Focused P08 checks: C: scratch; C: metadata/reports inside live edit hold.

Does not lower the 512 MiB reserve. A separately live P01 coordinator edit
reservation must cover small C: source/report/Store growth before this runs.
Only new C: temp demand is admitted here. No models or runtime jobs are run.
"""
import argparse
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

CANONICAL = Path('C:/hive-work/demo/c5d')


def hashes():
    return {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted((ROOT / 'src/hive').rglob('*.py'))}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('label')
    parser.add_argument('--mib', type=int, default=32)
    separator = sys.argv.index('--')
    args = parser.parse_args(sys.argv[1:separator])
    pytest_args = sys.argv[separator + 1:]
    if not args.label.replace('-', '').replace('_', '').isalnum():
        raise ValueError('simple label required')
    shared = json.loads((OUT / 'p08-coordinator-admission.json').read_bytes())
    s = Store(CANONICAL)
    try:
        hold = s.get(D.REC + shared['rid'])
        if (not hold or hold['state'] != 'RESERVED' or not hold.get('token')
                or _start_token(hold.get('pid')) != hold['token']):
            raise RuntimeError('shared C: edit/metadata hold must still have a positively live owner')
    finally:
        s.close()
    tag = 'p08-' + args.label + '-' + uuid.uuid4().hex[:8]
    base = Path('C:/hive-work/p08-checks') / tag
    lease = D.reserve(CANONICAL, tag, [dict(path=str(base), bytes=args.mib << 20, kind='temp')])
    before, outcome, proc = hashes(), 'unknown', None
    started = time.time()
    try:
        tmp = base / 'tmp'
        tmp.mkdir(parents=True)
        xml = OUT / (tag + '.xml')
        argv = [sys.executable, '-B', '-X', 'utf8', '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
                '--basetemp', str(base / 'pytest'), '--junitxml', str(xml), *pytest_args]
        env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'), PYTHONDONTWRITEBYTECODE='1',
                   TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp))
        with (base / 'stdout.txt').open('w', encoding='utf-8') as so, (base / 'stderr.txt').open('w', encoding='utf-8') as se:
            proc = subprocess.Popen(argv, cwd=ROOT, env=env, stdout=so, stderr=se)
            code = proc.wait(timeout=1800)
        outcome = 'ok'
        measured = sum(f.stat().st_size for f in base.rglob('*') if f.is_file())
        after = hashes()
        report = dict(label=args.label, argv=argv, exit=code, started_at=started, ended_at=time.time(),
                      base=str(base), disk_rid=lease['rid'], declared_bytes=args.mib << 20,
                      measured_bytes=measured, shared_c_hold=shared['rid'],
                      shared_c_scope='small report/Store metadata writes already admitted; no new C: temp',
                      source_before=before, source_after=after, same_source=before == after,
                      classification='focused fixture tests; no actual model or canonical task execution')
        path = OUT / (tag + '.json')
        path.write_text(json.dumps(report, indent=2), encoding='utf-8')
        print(json.dumps(dict(receipt=str(path), exit=code, same_source=before == after,
                              declared_bytes=args.mib << 20, measured_bytes=measured)))
        print((base / 'stdout.txt').read_text(encoding='utf-8')[-5000:])
        print((base / 'stderr.txt').read_text(encoding='utf-8')[-1000:])
        return code if before == after else 2
    finally:
        released = D.release(CANONICAL, lease['rid'], outcome if proc is None or proc.poll() is not None else 'unknown')
        print(json.dumps(dict(disk_rid=lease['rid'], state=released['state'])))


if __name__ == '__main__':
    raise SystemExit(main())
