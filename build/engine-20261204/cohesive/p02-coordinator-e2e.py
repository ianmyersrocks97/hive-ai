"""Existing tools-only CLI journeys under canonical disk admission; no model calls."""
import hashlib, json, os, subprocess, sys, time
from pathlib import Path
from hive import disk_admission as D

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
STORE = Path('C:/hive-work/demo/c5d')

def main():
    dest = OUT / ('e2e-p02-' + str(time.time_ns()))
    lease = D.reserve(STORE, dest.name, [dict(path=str(dest), bytes=64 << 20, kind='temp'),
        dict(path=str(STORE), bytes=4 << 20, kind='output', observe_growth=False)])
    hashes = lambda: {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT/'src/hive').rglob('*.py')}
    before = hashes()
    tmp = dest / 'tmp'; tmp.mkdir(parents=True)
    env = dict(os.environ, PYTHONPATH=str(ROOT/'src'), PYTHONDONTWRITEBYTECODE='1', HIVE_PYTHON=sys.executable,
               HIVE_RESOURCE_FIXTURE='1', TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp), npm_config_cache=str(dest/'npm-cache'))
    argv = ['C:/Program Files/nodejs/node.exe', 'C:/Program Files/nodejs/node_modules/npm/bin/npx-cli.js', '--no-install', 'e2e',
        'run', 'tests/e2e/work-orders.e2e.ts', 'tests/e2e/compositions.e2e.ts', '--workers', '1', '--retries', '0',
        '--output', str(dest/'report'), '--no-cache', '--trace=on']
    outcome = 'unknown'
    try:
        p = subprocess.run(argv, cwd=ROOT, env=env, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=120)
        outcome = 'ok'
        (dest/'run.log').write_text(p.stdout + '\n' + p.stderr, encoding='utf-8')
        after = hashes()
        report = dict(argv=argv, exit=p.returncode, disk_rid=lease['rid'], source_before=before, source_after=after,
                      same_source=before == after, classification='tools-only CLI e2e; isolated Stores; no inference')
        (dest/'receipt.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        print(json.dumps(dict(receipt=str(dest/'receipt.json'), exit=p.returncode, same_source=before == after)))
        return p.returncode
    finally:
        settled = D.release(STORE, lease['rid'], outcome)
        print(json.dumps(dict(disk_rid=lease['rid'], state=settled['state'])))

if __name__ == '__main__': raise SystemExit(main())
