"""Error-driven retry: run build:studio; if the error is 'Could not resolve "<rel path>"' add exactly that file's directory from the pinned commit and retry.
Any other error stops the loop. Every attempt keeps its own run-build-studio-N files. argv: first_attempt_number max_attempts"""
import subprocess,sys,re,os,json
H='C:/hive-work/cmp/build/engine-20261204/cohesive'; PY='C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe'
n0,mx=int(sys.argv[1]),int(sys.argv[2]); added=[]
for n in range(n0,n0+mx):
    r=subprocess.run([PY,'-B','-X','utf8',f'{H}/p09-opengame-run.py',f'build-studio-{n}','1500','--','C:/Program Files/nodejs/npm.cmd','run','build:studio'],capture_output=True,text=True,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'})
    rec=json.load(open(f'{H}/p09-opengame-logs/run-build-studio-{n}.json')); err=open(f'{H}/p09-opengame-logs/run-build-studio-{n}.stderr.txt',encoding='utf8',errors='replace').read()
    print(n,rec['outcome'],rec['duration_s'],'s growth',rec['growth_bytes'],flush=True)
    if rec['exit_code']==0: print('BUILD OK'); break
    m=re.search(r'Could not resolve "((?:\.\./)+)([^"?]+)',err)
    if not m: print('STOP non-resolve error:',err[-600:]); break
    p=m.group(2); d=os.path.dirname(p)
    print('named by error:',p,'-> add',d,flush=True); added.append(d)
    a=subprocess.run([PY,'-B','-X','utf8',f'{H}/p09-opengame-run.py',f'source-add-b{n}','600','--',PY,'-B','-X','utf8',f'{H}/p09-opengame-subset-add.py',d],capture_output=True,text=True,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'})
    print(open(f'{H}/p09-opengame-logs/run-source-add-b{n}.stdout.txt').read().strip()[-200:],flush=True)
print('added dirs',added)
