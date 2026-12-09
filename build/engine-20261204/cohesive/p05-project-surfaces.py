"""Actual canonical CLI/HTTP isolation and reference-removal readback; no execution worker."""
import hashlib, http.client, importlib.util, json, os, subprocess, sys, threading, time
from pathlib import Path
from urllib.parse import urlencode
OUT=Path(__file__).resolve().parent
sp=importlib.util.spec_from_file_location('p05runtime',OUT/'p05-runtime.py');R=importlib.util.module_from_spec(sp);sp.loader.exec_module(R)
from hive.console import create_console_server
from hive import context_sources as CS, task_context as TC, source_workflow as SW
from hive.storage import Store

def manifest(root):
    return {p.relative_to(root).as_posix():R.sha(p) for p in sorted(root.rglob('*')) if p.is_file()}

def main():
    R.checked();sc=R.scenario();s=Store(R.CANON)
    ids=[sc['job_id'],sc['project_b_task']]; roots=[R.SCENARIO/'project-a',R.SCENARIO/'project-b']
    before={j:s.get(SW.JOB+j) for j in ids}; files=[manifest(p) for p in roots]
    views=[TC.show(s,j) for j in ids]
    assert 'PROJECT_B_ONLY' not in views[0]['text'] and 'PROJECT_B_ONLY' in views[1]['text']
    for v,p in zip(views,roots):
        assert all(Path(e['resolved_path']).is_relative_to(p) for e in v['portable']['evidence'] if e.get('resolved_path'))
    assert views[0]['portable']['project']['project_id']!=views[1]['portable']['project']['project_id']
    escaped=CS.retrieve_current(str(roots[0]),exact_refs=['../project-b/artifact.txt'])
    assert escaped['ok'] is False and escaped['entries'][0]['status']=='refused' and escaped['stats']['files_read']==0
    env=dict(os.environ,PYTHONPATH=str(R.ROOT/'src'),PYTHONDONTWRITEBYTECODE='1')
    def cli(*args):
        r=subprocess.run([sys.executable,'-B','-m','hive','--store',str(R.CANON),'task',*args],cwd=R.ROOT,env=env,capture_output=True,text=True,encoding='utf-8',timeout=30)
        if r.returncode:raise RuntimeError(r.stderr)
        return json.loads(r.stdout)
    def server():
        h=create_console_server(R.CANON,canonical=True,port=0);t=threading.Thread(target=h.serve_forever,kwargs={'poll_interval':.01},daemon=True);t.start()
        assert h.console.thread is None
        return h,t
    def req(h,method,path,query=None,body=None):
        c=http.client.HTTPConnection('127.0.0.1',h.server_port,timeout=15)
        c.request(method,path+('?' +urlencode(query) if query else ''),body=json.dumps(body) if body else None,
                  headers={'Authorization':'Bearer '+h.console.token,'Content-Type':'application/json'})
        r=c.getresponse();code=r.status;data=r.read();c.close();assert code==200,(code,data)
        return json.loads(data)
    def close(h,t):h.shutdown();h.server_close();t.join(3);assert not t.is_alive()
    initial=cli('projects');pid=views[1]['portable']['project']['project_id'];h,t=server()
    try:
        for jid,v in zip(ids,views):
            cli_v=cli('context','show',jid);http_v=req(h,'GET','/api/canonical/context',{'task':jid})
            assert cli_v['text_sha256']==http_v['text_sha256']==v['text_sha256']
        detached=req(h,'POST','/api/canonical/project',body={'project_id':pid,'detached':True})
        assert detached['detached'] is True
    finally:close(h,t)
    h,t=server()
    try:
        reopened=req(h,'GET','/api/canonical/projects')
        row=next(x for x in reopened['projects'] if x['project_id']==pid);assert row['reference']['detached'] is True
        assert {x['task_id'] for x in row['tasks']}=={ids[1]}
        for row in reopened['projects']:
            if row['project_id']==views[0]['portable']['project']['project_id']:assert {x['task_id'] for x in row['tasks']}=={ids[0]}
        assert cli('context','show',ids[1])['text_sha256']==views[1]['text_sha256']
        attached=cli('project',pid,'--attach');assert attached['detached'] is False
    finally:close(h,t)
    assert all(s.get(SW.JOB+j)==before[j] for j in ids)
    assert [manifest(p) for p in roots]==files
    out=dict(schema='hive-p05-project-surface-proof-v1',at=time.time(),tasks=ids,roots=[str(p) for p in roots],
        initial=initial,reopened=reopened,detached=detached,restored=attached,escape=escaped,
        instruction_fingerprints=[v['portable']['instructions']['effective_fingerprint'] for v in views],
        source_manifests=files,source_and_artifacts_unchanged=True,canonical_tasks_unchanged=True,
        model_calls=0,execution_worker=False,scope='Actual canonical CLI and authenticated loopback HTTP, including server close/reopen. Native T3 UI not claimed.')
    R.save('p05-project-surface-proof.json',out);s.close()
    print(json.dumps({'receipt':str(OUT/'p05-project-surface-proof.json'),'isolated':True,'detach_preserves_source_tasks_artifacts':True,'surface_restart_readback':True}))
if __name__=='__main__':main()
