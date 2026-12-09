import os,sys,json,hashlib,shutil,subprocess,time
from pathlib import Path
R=Path('C:/hive-work/cmp'); S=Path(sys.argv[1]); OLD=Path('C:/hive-work/p12-stage-20261206T130959-38792')
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
for d in ('evidence','bootstrap','wheels','snapshot','cache'): (S/d).mkdir()
pins={p.relative_to(R).as_posix():sha(p) for p in (R/'src/hive').rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix != '.pyc'}
for rel in ('configs/capability_types.json','pyproject.toml'): pins[rel]=sha(R/rel)
for rel,h in pins.items():
 p=S/'snapshot'/rel;p.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(R/rel,p);assert sha(p)==h
wheel='pyyaml-6.0.3-cp311-cp311-win_amd64.whl'; installer='pip-24.0-py3-none-any.whl'
assert sha(OLD/'wheels'/wheel)=='9f3bfb4965eb874431221a3ff3fdcddc7e74e3b07799e0e84ca4a0f867d449bf'
assert sha(OLD/'bootstrap'/installer)=='ba0d021a166865d2265246961bec0152ff124de910c5cc39f1156ce3fa7c69dc'
for rel in ('wheels/'+wheel,'bootstrap/'+installer,'requirements-runtime.lock','smoke.py'): shutil.copyfile(OLD/rel,S/rel)
env=dict(os.environ);env.pop('PYTHONPATH',None);env.pop('PYTHONHOME',None);env.update(PYTHONDONTWRITEBYTECODE='1',PYTHONUTF8='1',PIP_NO_INDEX='1',PIP_DISABLE_PIP_VERSION_CHECK='1',PIP_CACHE_DIR=str(S/'cache'))
runs=[]
def run(label,argv):
 p=S/'evidence'/(label+'.log');t=time.time()
 with p.open('w',encoding='utf-8') as f:r=subprocess.run(argv,cwd=S,env=env,stdout=f,stderr=subprocess.STDOUT)
 runs.append({'label':label,'argv':argv,'exit':r.returncode,'wall_s':time.time()-t,'log':str(p),'sha256':sha(p)})
 assert r.returncode==0,p.read_text(encoding='utf-8')[-2000:]
run('01-fresh-venv',[sys.executable,'-B','-X','utf8','-I','-m','venv','--without-pip',str(S/'venv')])
py=str(S/'venv/Scripts/python.exe')
run('02-offline-runtime-install',[py,'-B','-X','utf8','-I','-c',"import runpy,sys; sys.path.insert(0,sys.argv.pop(1)); runpy.run_module('pip',run_name='__main__')",str(S/'bootstrap'/installer),'--isolated','--disable-pip-version-check','--no-cache-dir','install','--no-index','--no-deps','--no-compile','--require-hashes','--find-links',str(S/'wheels'),'-r',str(S/'requirements-runtime.lock')])
run('03-staged-cli-shared-reader',[py,'-B','-X','utf8','-I',str(S/'smoke.py'),str(S)])
smoke=json.loads((S/'evidence/03-staged-cli-shared-reader.log').read_text(encoding='utf-8').splitlines()[-1]);assert smoke['stage_distributions']==[['PyYAML','6.0.3']]
assert all(sha(R/p)==h and sha(S/'snapshot'/p)==h for p,h in pins.items())
pycs=list(S.rglob('*.pyc'));assert not pycs
report={'schema':'p12-final-clean-stage-v1','status':'PASS_SCOPED_FINAL_CORE_SOURCE_LAYOUT','stage':str(S),'source_manifest':pins,'source_manifest_count':len(pins),'runs':runs,'smoke':smoke,'smoke_status_note':'Unmodified reused smoke prints PRELIMINARY as its historical label; this invocation uses the exact final integrated core source bytes, as pinned here.','bytecode_files':[],'logical_stage_bytes':sum(p.stat().st_size for p in S.rglob('*') if p.is_file()),'no_hive_wheel_packaging_claim':True,'network':False,'models':False,'prior_missing_yaml_failure_retained':'p12-clean-stage-20261206T130959-38792.json','prior_smoke_sha256':sha(OLD/'smoke.py'),'runtime_wheel_sha256':sha(S/'wheels'/wheel)}
(S/'result.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps({'stage':str(S),'payloads':len(pins),'bytecode':0,'logical_bytes':report['logical_stage_bytes'],'status':report['status']}),flush=True)
