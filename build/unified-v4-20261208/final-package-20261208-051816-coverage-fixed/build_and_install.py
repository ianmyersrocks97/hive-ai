"""Offline accepted-package build + install evidence.

Adapted from final-package-20261208-1325/build_and_install.py. No repository mutation except
setuptools egg-info (recorded). No network, service, model, Store, or Git mutation (read-only rev-parse only).

Refuses to run unless the caller passes the frozen pantheon_coverage.py SHA-256 released by the root:
    python -B build_and_install.py --coverage-sha256 <sha256-of-src/hive/pantheon_coverage.py>
"""
import argparse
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
assert OUT.is_relative_to(ROOT / 'build/unified-v4-20261208') and OUT.name.startswith('final-package-') and OUT.name.endswith('-coverage-fixed'), OUT
ACCEPTED_DIR = ROOT / 'build/unified-v4-20261208/final-package-20261208-045717-accepted'
ACCEPTED_WHEEL = ACCEPTED_DIR / 'wheel/hive_local-0.4.0.dev1-py3-none-any.whl'
ACCEPTED_SHA = '5843ccacb403cc08d48de750ab9b87b34c8910f654c712b2188d92069da28cad'
ACCEPTED_VENV = Path('C:/Users/ianmy/AppData/Local/Temp/hive-final-v4-20261208-0u3tp5tl/venv')
OLD_COVERAGE_SHA = '5deb99d44e1c8ac38d30b420ab71a6bb6895f3f32e4a1857eafea9ade6b2d0a5'
HEAD = '561aa33f0887cd6b1d135939e04327a4ba83fd87'
BRANCH = 'build/prototype'
# Frozen pins from the root handoff (parent-repaired selection source + accepted verifier/work-order source).
PINS = {
    'src/hive/pantheon_selection_bridge.py': '18fa1c7182851b417cad5c225b8d25b5ae08c0871dba5ef362544e4fb5a0c258',
    'src/hive/selection_pipeline.py': 'db33926faeb7661a27ae2a33c95c0be52d2753db8140f5617636302e9bb8e802',
    'src/hive/pantheon_verification.py': 'cd65f589e6d15401f42e888f8780eac4f0e82066a875b2cd680caff0171178fd',
    'src/hive/work_orders.py': '47725be7d83b7a8b789eae3fa1b7436610a8bb46e64b3f559a8da0d19bbd325c',
}
STALE_WHEEL = ROOT / 'build/unified-v4-20261208/final-package-20261208-1325/wheel/hive_local-0.4.0.dev1-py3-none-any.whl'
STALE_SHA = '368770375d9d628dad67c0fc50cd20a6f9dbeacaffd3568f45fecf3eeb3b5d69'
STALE_VENV = Path('C:/Users/ianmy/AppData/Local/Temp/hive-final-v4-20261208-dw_zrbgj/venv')

ap = argparse.ArgumentParser()
ap.add_argument('--coverage-sha256', required=True, help='frozen SHA-256 of src/hive/pantheon_coverage.py (root release)')
ARGS = ap.parse_args()

ENV = dict(os.environ, HIVE_RESOURCE_FIXTURE='1', HIVE_RUNTIME_PROFILE='development',
           PYTHONDONTWRITEBYTECODE='1', PYTHONIOENCODING='utf-8', PIP_DISABLE_PIP_VERSION_CHECK='1',
           PIP_NO_INDEX='1', PIP_CONFIG_FILE=os.devnull)
ENV.pop('PYTHONPATH', None)


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def snapshot(base):
    return {p.relative_to(ROOT).as_posix(): sha(p) for p in sorted(base.rglob('*')) if p.is_file() and '__pycache__' not in p.parts}


def manifest():
    out = snapshot(ROOT / 'src/hive') | snapshot(ROOT / 'configs')
    for rel in ('setup.py', 'pyproject.toml', 'tools/build_portable_wheel.py'):
        out[rel] = sha(ROOT / rel)
    return out


def run(name, args, cwd=ROOT):
    p = subprocess.run(list(map(str, args)), cwd=cwd, env=ENV, text=True, encoding='utf-8', capture_output=True, timeout=240)
    (OUT / (name + '.log')).write_text(p.stdout + '\nSTDERR:\n' + p.stderr, encoding='utf-8')
    assert p.returncode == 0, (name, p.returncode, p.stdout[-1000:], p.stderr[-2000:])
    return p.stdout


# --- target identity (dirty-tree pins only; no clean-Git claim, no `git status`, no mutation) ---
head = run('git-head', ['git', 'rev-parse', 'HEAD']).strip()
branch = run('git-branch', ['git', 'branch', '--show-current']).strip()
assert head == HEAD and branch == BRANCH, (head, branch)

before = manifest()
for rel, digest in PINS.items():
    assert before[rel] == digest, ('frozen source pin mismatch', rel, before[rel])
assert before['src/hive/pantheon_coverage.py'] == ARGS.coverage_sha256, ('coverage source differs from the released freeze', before['src/hive/pantheon_coverage.py'])
assert sha(STALE_WHEEL) == STALE_SHA and STALE_VENV.exists(), 'historical wheel/venv must be preserved untouched'
assert sha(ACCEPTED_WHEEL) == ACCEPTED_SHA and ACCEPTED_VENV.exists(), 'previously accepted (now historical) wheel/venv must be preserved untouched'
accepted_venv_coverage = sha(ACCEPTED_VENV / 'Lib/site-packages/hive/pantheon_coverage.py')
assert accepted_venv_coverage == OLD_COVERAGE_SHA
assert ARGS.coverage_sha256 != OLD_COVERAGE_SHA
old_manifest = json.loads((ACCEPTED_DIR / 'source-before.json').read_text(encoding='utf-8'))
changed_vs_accepted = sorted(k for k in before.keys() | old_manifest.keys() if before.get(k) != old_manifest.get(k))
assert changed_vs_accepted == ['src/hive/pantheon_coverage.py'], changed_vs_accepted
assert len(before) == len(old_manifest) == 214, (len(before), len(old_manifest))
assert old_manifest['src/hive/pantheon_coverage.py'] == OLD_COVERAGE_SHA
egg_before = snapshot(ROOT / 'src/hive_local.egg-info')
(OUT / 'source-before.json').write_text(json.dumps(before, indent=2), encoding='utf-8')
(OUT / 'egg-info-before.json').write_text(json.dumps(egg_before, indent=2), encoding='utf-8')

# --- fresh build tree and wheel directory: asserted nonexistent and physically under this directory ---
build_lib = OUT / 'fresh-build-lib'
wheel_dir = OUT / 'wheel'
for target in (build_lib, wheel_dir):
    assert not target.exists() and target.resolve().is_relative_to(OUT), target
run('build-py', [sys.executable, '-B', 'setup.py', 'build_py', '--build-lib', build_lib])
run('wheel', [sys.executable, '-B', 'tools/build_portable_wheel.py', '--build-lib', build_lib, '--wheel-dir', wheel_dir])
wheels = list(wheel_dir.glob('*.whl'))
assert len(wheels) == 1, wheels
wheel = wheels[0]
assert wheel.resolve().is_relative_to(OUT) and wheel.resolve() not in (STALE_WHEEL.resolve(), ACCEPTED_WHEEL.resolve())
assert sha(wheel) not in (STALE_SHA, ACCEPTED_SHA)
# Compare against the previously accepted wheel: only hive/pantheon_coverage.py and wheel metadata may differ.
with zipfile.ZipFile(wheel) as zn, zipfile.ZipFile(ACCEPTED_WHEEL) as zo:
    new_names, old_names = zn.namelist(), zo.namelist()
    assert sorted(new_names) == sorted(old_names), sorted(set(new_names) ^ set(old_names))
    differing = sorted(n for n in new_names if zn.read(n) != zo.read(n))
    assert differing == ['hive/pantheon_coverage.py', 'hive_local-0.4.0.dev1.dist-info/RECORD'], differing
    old_cov = zo.read('hive/pantheon_coverage.py').replace(b'tools = O.list_tools()', b'tools = copy.deepcopy(O.list_tools())')
    assert old_cov == zn.read('hive/pantheon_coverage.py') and zo.read('hive/pantheon_coverage.py').count(b'tools = O.list_tools()') == 1
    wheel_vs_accepted = dict(differing=differing, entries=len(new_names), one_line_replacement_reproduces_new_module=True)

checked = []
with zipfile.ZipFile(wheel) as z:
    names = z.namelist()
    assert len(names) == len(set(names))
    # packaged python/config bytes vs frozen source bytes
    for rel, digest in before.items():
        if rel.startswith('src/hive/') and (rel.endswith('.py') or rel.endswith('.ps1')):
            name = rel.removeprefix('src/')
        elif rel.startswith('configs/') and ('hive/_data/' + rel.removeprefix('configs/')) in names:
            name = 'hive/_data/' + rel.removeprefix('configs/')
        else:
            continue
        assert hashlib.sha256(z.read(name)).hexdigest() == digest, name
        checked.append(name)
    # the wheel carries no stray hive python/ps1 the source tree lacks
    src_code = {rel.removeprefix('src/') for rel in before if rel.startswith('src/hive/') and (rel.endswith('.py') or rel.endswith('.ps1'))}
    wheel_code = {n for n in names if n.startswith('hive/') and not n.startswith('hive/_data/') and (n.endswith('.py') or n.endswith('.ps1'))}
    assert wheel_code == src_code, sorted(wheel_code ^ src_code)
    # every RECORD row: names, hashes, lengths
    rows = list(csv.reader(io.StringIO(z.read('hive_local-0.4.0.dev1.dist-info/RECORD').decode())))
    assert len(rows) == len(names) and {r[0] for r in rows} == set(names)
    for name, digest, size in rows:
        if name.endswith('/RECORD'):
            assert not digest and not size
            continue
        data = z.read(name)
        actual = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b'=').decode()
        assert digest == 'sha256=' + actual and size == str(len(data)), name
    required = ['hive/pantheon_guide.py', 'hive/pantheon_operators.py', 'hive/pantheon_trials.py', 'hive/pantheon_coverage.py',
                'hive/pantheon_selection_bridge.py', 'hive/selection_pipeline.py', 'hive/_data/pantheon-model-catalog.json',
                'hive/_data/pantheon-verifiers.yaml', 'hive/_data/pantheon-trial-example/README.md',
                'hive/_data/pantheon-trial-example/plan.json', 'hive/_data/pantheon-trial-example/later-public.json']
    required += ['hive/_data/pantheon-fixtures/pantheon.' + t + '.json' for t in ['arith', 'pyast', 'lexrank', 'fields', 'contradict', 'docparse']]
    for name in required:
        assert name in names, name
    # all shipped resources byte-for-byte (themes, examples, trial example, fixtures)
    resources = 0
    for folder in ['theme-packs', 'pantheon-example', 'pantheon-operator-example', 'pantheon-trial-example', 'pantheon-fixtures']:
        for p in (ROOT / 'configs' / folder).rglob('*'):
            if p.is_file():
                assert z.read('hive/_data/' + p.relative_to(ROOT / 'configs').as_posix()) == p.read_bytes(), str(p)
                resources += 1
    for name in ['slots.yaml', 'pantheon-capabilities.yaml', 'pantheon-verifiers.yaml', 'pantheon-model-catalog.json', 'agent_context_policy.yaml', 'capability_types.json']:
        assert z.read('hive/_data/' + name) == (ROOT / 'configs' / name).read_bytes(), name

# --- fresh external venv; reuse installed PyYAML; own wheel only, no index, no deps, not editable ---
venv = Path(tempfile.mkdtemp(prefix='hive-final-v4-20261208-')) / 'venv'
assert not venv.is_relative_to(ROOT) and venv != STALE_VENV
run('venv', [sys.executable, '-B', '-m', 'venv', '--system-site-packages', venv])
python = venv / 'Scripts/python.exe'
run('install', [python, '-B', '-m', 'pip', 'install', '--no-deps', '--no-index', wheel], venv.parent)
identity = json.loads(run('installed-identity', [python, '-B', '-c',
    'import hive,yaml,json,sys,hive.pantheon_coverage as c; from hive.resources import config_path; '
    'print(json.dumps(dict(hive=hive.__file__,coverage=c.__file__,yaml=yaml.__version__,yaml_file=yaml.__file__,python=sys.executable,'
    'path=sys.path,resources=str(config_path("pantheon-trial-example")))))'], venv.parent))
site = (venv / 'Lib/site-packages').resolve()
assert Path(identity['hive']).resolve().is_relative_to(site) and Path(identity['coverage']).resolve().is_relative_to(site), identity
assert identity['yaml'] == '6.0.3', identity['yaml']
assert not any(Path(p).resolve().is_relative_to(ROOT) for p in identity['path'] if p), identity['path']
dist = next(site.glob('hive_local-*.dist-info'))
assert 'editable' not in (dist / 'direct_url.json').read_text(encoding='utf-8').lower() if (dist / 'direct_url.json').exists() else True
assert not list(site.glob('*.egg-link')) and not list(site.glob('__editable__*'))
installed_bytes = {n: sha(site / n) for n in ['hive/' + Path(p).name for p in PINS]}
for rel, digest in PINS.items():
    assert installed_bytes['hive/' + Path(rel).name] == digest, rel
assert sha(site / 'hive/pantheon_coverage.py') == ARGS.coverage_sha256

after = manifest()
assert before == after, 'Source changed during build; wheel is stale'
assert sha(STALE_WHEEL) == STALE_SHA and STALE_VENV.exists()
assert sha(ACCEPTED_WHEEL) == ACCEPTED_SHA and sha(ACCEPTED_VENV / 'Lib/site-packages/hive/pantheon_coverage.py') == OLD_COVERAGE_SHA
egg_after = snapshot(ROOT / 'src/hive_local.egg-info')
result = dict(wheel=str(wheel), wheel_sha256=sha(wheel), stale_wheel_sha256=STALE_SHA, historical_accepted_wheel_sha256=ACCEPTED_SHA,
              changed_vs_accepted_manifest=changed_vs_accepted, wheel_vs_accepted=wheel_vs_accepted, venv=str(venv), python=str(python), identity=identity,
              head=head, branch=branch, dirty_pins_only=True, frozen_pins=PINS, coverage_sha256=ARGS.coverage_sha256,
              source_config_files_checked=len(checked), resource_files_checked=resources, record_entries_checked=len(rows),
              required_resources=required, source_before_after_equal=True, source_manifest_entries=len(before),
              egg_info_changes={k: dict(before=egg_before.get(k), after=egg_after.get(k)) for k in egg_before | egg_after if egg_before.get(k) != egg_after.get(k)})
(OUT / 'build-result.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
print(json.dumps(result, indent=2))
