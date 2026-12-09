"""Owned loopback-only comparison hosts. No external process signalling or HIVE control."""
import functools, hashlib, http.server, importlib.util, json, os, sys, threading, time
from pathlib import Path
from hive import disk_admission as D
from hive.storage import Store, _start_token

OUT=Path(__file__).resolve().parent
BASE=Path('C:/hive-work/p08-apps')
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def main():
 s=Store('C:/hive-work/demo/c5d')
 try:
  a=json.loads((OUT/'p08-apps-admission.json').read_bytes());h=s.get(D.REC+a['rid'])
  assert h['state']=='RESERVED' and _start_token(h['pid'])==h['token'],'app admission not live'
 finally:s.close()
 frozen=json.loads((OUT/'p08-media-comparison-freeze.json').read_bytes())
 assert frozen['state']=='FROZEN_BEFORE_OUTCOMES'
 stop=BASE/'hosts.stop.json';assert not stop.exists(),'old stop marker; do not restart an accepted interval'
 pid=os.getpid();token=_start_token(pid);assert token
 servers=[];threads=[];started=time.time();record={'pid':pid,'token':token,'started_at':started,'disk_rid':a['rid'],'hosts':[],'helper_sha256':sha(__file__)}
 original_stdout=sys.stdout
 with (BASE/'hosts-native.log').open('x',encoding='utf-8') as log:
  sys.stdout=log
  try:
   for name,port in [('range-http',27108),('bounded-blob',27109)]:
    p=OUT/('p08-'+name+'-binding.json');assert sha(p)==frozen['bindings'][p.name]
    b=json.loads(p.read_bytes());stage=Path(b['stage_root']);assert stage.resolve().is_relative_to(BASE.resolve())
    assert {q.relative_to(stage).as_posix():sha(q) for q in stage.rglob('*') if q.is_file()}==b['files']
    spec=importlib.util.spec_from_file_location('p08_'+name.replace('-','_'),stage/'server.py');mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    server=http.server.ThreadingHTTPServer(('127.0.0.1',port),functools.partial(mod.Handler,directory=str(stage)))
    server.daemon_threads=True;servers.append(server)
    thread=threading.Thread(target=server.serve_forever,name='p08-'+name,daemon=True);threads.append(thread);thread.start()
    record['hosts'].append({'method':name,'url':b['base_url'],'stage':str(stage),'server_sha256':sha(stage/'server.py'),'binding_sha256':sha(p)})
   (OUT/'p08-hosts-start.json').write_text(json.dumps(record,indent=2),encoding='utf-8')
   print(json.dumps(record),file=original_stdout,flush=True)
   while not stop.exists():
    assert all(t.is_alive() for t in threads),'owned serving thread ended unexpectedly'
    time.sleep(.5)
   marker=json.loads(stop.read_bytes());assert marker['pid']==pid and marker['token']==token and _start_token(pid)==token,'stop marker does not bind this owned process'
  finally:
   for server in servers:server.shutdown();server.server_close()
   for thread in threads:thread.join(timeout=10)
   sys.stdout=original_stdout
   ended={**record,'ended_at':time.time(),'all_threads_stopped':all(not t.is_alive() for t in threads),'shutdown':'same owned server objects; no external PID signal'}
   (OUT/'p08-hosts-ended.json').write_text(json.dumps(ended,indent=2),encoding='utf-8')
   print(json.dumps({'state':'STOPPED','all_threads_stopped':ended['all_threads_stopped'],'pid':pid,'token':token}),flush=True)

if __name__=='__main__':main()
