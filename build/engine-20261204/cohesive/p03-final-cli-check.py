"""Read the real harness operator CLI with canonical disk admission and unchanged job proof."""
import hashlib, json, os, subprocess, sys, time
from pathlib import Path
from hive import disk_admission as D
from hive.storage import Store

ROOT=Path('C:/hive-work/cmp'); OUT=ROOT/'build/engine-20261204/cohesive'; CANON='C:/hive-work/demo/c5d'

def main():
    tag='p03-final-cli-'+str(time.time_ns())
    hold=D.reserve(CANON,tag,[dict(path=str(OUT),bytes=8<<20,kind='output',observe_growth=False),dict(path=CANON,bytes=4<<20,kind='output',observe_growth=False)])
    outcome='unknown'
    try:
        s=Store(CANON)
        try: before=s.get('source/job/sj-0ca26f96a515')
        finally: s.close()
        hashes=lambda:{p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT/'src/hive').rglob('*.py')}
        source_before=hashes(); calls=[]
        for args in [('harness-pending',),('harness-status','75b7b4adf1b047efb19cf0c39113d072')]:
            argv=[sys.executable,'-m','hive','--store',CANON,'work',*args]
            r=subprocess.run(argv,cwd=ROOT,env=dict(os.environ,PYTHONPATH=str(ROOT/'src'),PYTHONDONTWRITEBYTECODE='1'),capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=30)
            calls.append(dict(argv=argv,exit=r.returncode,stdout=r.stdout,stderr=r.stderr))
        s=Store(CANON)
        try: after=s.get('source/job/sj-0ca26f96a515')
        finally: s.close()
        report=dict(calls=calls,source_before=source_before,source_after=hashes(),source_job_unchanged=before==after,job_state=after['state'],disk_rid=hold['rid'])
        dest=OUT/(tag+'.json'); dest.write_text(json.dumps(report,indent=2),encoding='utf-8')
        outcome='ok'
        assert before==after and after['state']=='DELIVERED' and report['source_before']==report['source_after'] and all(x['exit']==0 for x in calls)
        print(json.dumps(dict(receipt=str(dest),sha256=hashlib.sha256(dest.read_bytes()).hexdigest(),all_passed=True,job_unchanged=True)))
    finally:
        print(json.dumps(dict(disk=D.release(CANON,hold['rid'],outcome)['state'])))

if __name__=='__main__':main()
