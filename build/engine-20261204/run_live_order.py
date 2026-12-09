"""Campaign harness: ordinary HIVE CLI plus existing resource sampler, no engine logic."""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

ROOT = Path('C:/hive-work/cmp')
OUT = ROOT / 'build/engine-20261204'
sys.path.insert(0, str(ROOT))
from scripts.resource_profile import sample, summarize

env = os.environ.copy()
env['PYTHONPATH'] = str(ROOT / 'src')
base = [sys.executable, '-m', 'hive', '--store', 'C:/hive-work/demo/c5d']

def cli(name, args, timeout=910):
    start = time.time()
    result = subprocess.run(base + args, cwd=ROOT, env=env, capture_output=True, text=True, timeout=timeout)
    (OUT / (name + '.stdout.json')).write_text(result.stdout, encoding='utf-8')
    (OUT / (name + '.stderr.txt')).write_text(result.stderr, encoding='utf-8')
    (OUT / (name + '.command.json')).write_text(json.dumps({'argv':base+args,'cwd':str(ROOT),'PYTHONPATH':env['PYTHONPATH'],'started':start,'elapsed_s':time.time()-start,'returncode':result.returncode},indent=2), encoding='utf-8')
    if result.returncode:
        raise RuntimeError(name + ': ' + result.stderr[:700] + result.stdout[:700])
    return json.loads(result.stdout)

def main(label):
    saved_submit=OUT/(label+'-submit.stdout.json')
    submitted = json.loads(saved_submit.read_text()) if saved_submit.exists() else cli(label+'-submit', ['work','submit','--contract',str(OUT/(label+'.order.json')),'--registry',str(ROOT/'configs/engine-tools.example.json')])
    jid = submitted['job_id']
    done = threading.Event()
    rows=[]
    def sampler():
        with (OUT/(label+'-resources.jsonl')).open('w',encoding='utf-8') as stream:
            while not done.is_set():
                row=sample(); rows.append(row); stream.write(json.dumps(row)+'\n'); stream.flush()
                done.wait(1)
    thread=threading.Thread(target=sampler); thread.start()
    try:
        result=cli(label+'-run',['work','run','--job',jid])
    finally:
        done.set(); thread.join(timeout=20)
        if thread.is_alive():
            raise RuntimeError('resource sampler did not stop')
        (OUT/(label+'-resource-summary.json')).write_text(json.dumps(summarize(rows),indent=2),encoding='utf-8')
    cli(label+'-inspect',['work','inspect',jid])
    cli(label+'-ledger',['work','resources'])
    print(json.dumps({'job':jid,'state':result.get('state'),'blocker':result.get('blocker'),'receipt':str(OUT/(label+'-inspect.stdout.json'))},indent=2))

if __name__ == '__main__':
    main(sys.argv[1])
