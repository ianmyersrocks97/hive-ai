"""Offline build evidence; no repository mutation except setuptools egg-info."""
import base64
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path('C:/hive-work/cmp').resolve()
OUT = Path(__file__).resolve().parent
assert OUT.is_relative_to(ROOT / 'build/unified-v4-20261208')
ENV = dict(os.environ, HIVE_RESOURCE_FIXTURE='1', HIVE_RUNTIME_PROFILE='development',
           PYTHONDONTWRITEBYTECODE='1', PYTHONIOENCODING='utf-8', PIP_DISABLE_PIP_VERSION_CHECK='1')
ENV.pop('PYTHONPATH', None)
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def snapshot(base):
    return {p.relative_to(ROOT).as_posix(): sha(p) for p in sorted(base.rglob('*')) if p.is_file() and '__pycache__' not in p.parts}
def run(name, args, cwd=ROOT):
    p = subprocess.run(list(map(str,args)), cwd=cwd, env=ENV, text=True, encoding='utf-8', capture_output=True, timeout=240)
    (OUT / (name+'.log')).write_text(p.stdout+'\nSTDERR:\n'+p.stderr, encoding='utf-8')
    assert p.returncode == 0, (name, p.returncode, p.stdout[-1000:], p.stderr[-2000:])
    return p.stdout

before = snapshot(ROOT/'src/hive') | snapshot(ROOT/'configs') | {'setup.py':sha(ROOT/'setup.py')}
egg_before = snapshot(ROOT/'src/hive_local.egg-info')
(OUT/'source-before.json').write_text(json.dumps(before, indent=2), encoding='utf-8')
(OUT/'egg-info-before.json').write_text(json.dumps(egg_before, indent=2), encoding='utf-8')
build_lib = OUT/'fresh-build-lib'
assert not build_lib.exists() and build_lib.resolve().is_relative_to(OUT)
run('build-py', [sys.executable,'-B','setup.py','build_py','--build-lib',build_lib])
run('wheel', [sys.executable,'-B','tools/build_portable_wheel.py','--build-lib',build_lib,'--wheel-dir',OUT/'wheel'])
wheel = next((OUT/'wheel').glob('*.whl'))
checked = []
with zipfile.ZipFile(wheel) as z:
    for rel, digest in before.items():
        if rel.startswith('src/hive/') and (rel.endswith('.py') or rel.endswith('.ps1')):
            name = rel.removeprefix('src/')
        elif rel.startswith('configs/') and ('hive/_data/'+rel.removeprefix('configs/')) in z.namelist():
            name = 'hive/_data/'+rel.removeprefix('configs/')
        else: continue
        assert hashlib.sha256(z.read(name)).hexdigest()==digest, name
        checked.append(name)
    rows=list(csv.reader(io.StringIO(z.read('hive_local-0.4.0.dev1.dist-info/RECORD').decode())))
    assert len(rows)==len(z.namelist()) and {r[0] for r in rows}==set(z.namelist())
    for name,digest,size in rows:
        if name.endswith('/RECORD'): assert not digest and not size; continue
        data=z.read(name)
        actual=base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b'=').decode()
        assert digest=='sha256='+actual and size==str(len(data)), name
    required=['hive/pantheon_guide.py','hive/pantheon_operators.py','hive/pantheon_trials.py','hive/_data/pantheon-model-catalog.json',
              'hive/_data/pantheon-verifiers.yaml','hive/_data/pantheon-trial-example/README.md',
              'hive/_data/pantheon-trial-example/plan.json','hive/_data/pantheon-trial-example/later-public.json']
    required += ['hive/_data/pantheon-fixtures/pantheon.'+t+'.json' for t in ['arith','pyast','lexrank','fields','contradict','docparse']]
    for name in required: assert name in z.namelist(),name
    for folder in ['theme-packs','pantheon-example','pantheon-operator-example','pantheon-trial-example','pantheon-fixtures']:
        for p in (ROOT/'configs'/folder).rglob('*'):
            if p.is_file(): assert z.read('hive/_data/'+p.relative_to(ROOT/'configs').as_posix())==p.read_bytes(),str(p)

venv=Path(tempfile.mkdtemp(prefix='hive-final-v4-20261208-'))/'venv'
assert not venv.is_relative_to(ROOT)
run('venv', [sys.executable,'-B','-m','venv','--system-site-packages',venv])
python=venv/'Scripts/python.exe'
run('install',[python,'-B','-m','pip','install','--no-deps','--no-index',wheel],venv.parent)
identity=json.loads(run('installed-identity',[python,'-B','-c',
    'import hive,yaml,json,sys; from hive.resources import config_path; print(json.dumps(dict(hive=hive.__file__,yaml=yaml.__version__,python=sys.executable,resources=str(config_path("pantheon-trial-example")))))'],venv.parent))
assert Path(identity['hive']).resolve().is_relative_to(venv/'Lib/site-packages'),identity
after=snapshot(ROOT/'src/hive') | snapshot(ROOT/'configs') | {'setup.py':sha(ROOT/'setup.py')}
assert before==after,'Source changed during build; wheel is stale'
egg_after=snapshot(ROOT/'src/hive_local.egg-info')
result=dict(wheel=str(wheel),wheel_sha256=sha(wheel),venv=str(venv),python=str(python),identity=identity,
            source_config_files_checked=len(checked),record_entries_checked=len(rows),required_resources=required,
            source_before_after_equal=True,egg_info_changes={k:dict(before=egg_before.get(k),after=egg_after.get(k)) for k in egg_before|egg_after if egg_before.get(k)!=egg_after.get(k)})
(OUT/'build-result.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
print(json.dumps(result,indent=2))
