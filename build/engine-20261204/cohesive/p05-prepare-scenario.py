"""Admitted exposed development task for actual portable continuation; no model or job dispatch."""
import hashlib, json, os, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'src'))
from hive import disk_admission as D
from hive.storage import Store

CANON = 'C:/hive-work/demo/c5d'
DEST = Path('D:/hive-work/p05-scenario')
PY = 'C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe'

def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def save(p, value):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(value if isinstance(value, str) else json.dumps(value, indent=2), encoding='utf-8')

def main():
    if DEST.exists(): raise RuntimeError('scenario destination already exists; inspect before any rerun')
    hold = D.reserve(CANON, 'p05-scenario-preparation', [dict(path=str(DEST), bytes=64 << 20, kind='output')])
    outcome = 'unknown'
    try:
        acc = json.loads((OUT / 'p04-acceptance-summary.json').read_bytes())
        archive = Path(acc['main']['export']['out'])
        assert sha(archive) == acc['main']['export']['sha256']
        s = Store(CANON)
        try:
            upstream = []
            for key in ['workorder/job/wo-0ab27e440c0e0a7d', 'source/job/sj-0ca26f96a515', 'workorder/job/wo-530e2eece0b4e727']:
                j = s.get(key)
                steps = j['steps'].values() if isinstance(j['steps'], dict) else j['steps']
                upstream.append(dict(task_id=j['job_id'], state=j['state'], requirement_revision=j.get('requirement_revision', 1),
                    definition_ref=j.get('definition_ref') or j.get('contract_ref'),
                    operations=[dict(operation_id=v.get('operation_id'), op_key=v.get('op_key'), state=v.get('state')) for v in steps]))
        finally: s.close()
        evidence = dict(schema='hive-p05-exposed-evidence-v1', archive_path=str(archive), archive_sha256=sha(archive),
            members=acc['main']['zip_members'], effect_lineage=upstream,
            qualification=dict(public_cases=3, public_runs=None, open_code_resume='unqualified', native_t3_side='open', side_cache=None, subscription_usage=None),
            source_note='Exposed accepted P04 evidence. Public run-count interpretation will be supplied as an authoritative follow-up; unknown is not zero.')
        a, b = DEST/'project-a', DEST/'project-b'
        save(a/'AGENTS.md', '# Handoff verifier project\n\nOnly inspect the bound accepted ZIP and explicit current evidence. Never execute the Blender or source-repair operations. Keep unknown usage/cache fields null. Edit only assigned tools/verify_handoff.py and docs/report.md.\n')
        save(a/'tools/AGENTS.md', '# Verifier instructions v1\n\nUse Python standard library and keep the module importable. Phase one may supply a useful inventory while final verification remains unfinished. Do not change the checker.\n')
        save(a/'context/evidence-v1.json', evidence)
        save(a/'tools/verify_handoff.py', '"""Inspect the accepted HIVE handoff without replaying its producing effects."""\n\n\ndef inspect_handoff(archive_path, evidence_path):\n    raise NotImplementedError("The byte-bound inspector is unfinished")\n')
        save(a/'docs/report.md', '# Accepted handoff inspection\n\nImplementation unfinished. Preserve the original producing tasks and their scoped acceptance.\n')
        checker = '''"""Public frozen development checker; this is not held evaluation."""
import hashlib, importlib.util, json, pathlib, sys, zipfile
root=pathlib.Path(sys.argv[1]).resolve()
pointer=pathlib.Path('D:/hive-work/p05-scenario/current-input.json')
current=json.loads(pointer.read_text(encoding='utf-8'))
ep=pathlib.Path(current['evidence_path']); ev=json.loads(ep.read_text(encoding='utf-8'))
spec=importlib.util.spec_from_file_location('candidate_inspector', root/'tools/verify_handoff.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
result=module.inspect_handoff(ev['archive_path'],str(ep))
assert result['schema']=='hive-handoff-inspection-v2', 'final schema is unfinished'
assert result['archive_sha256']==ev['archive_sha256']
assert result['verified'] is True
with zipfile.ZipFile(ev['archive_path']) as archive:
    actual=[{'path':n,'bytes':len(archive.read(n)),'sha256':hashlib.sha256(archive.read(n)).hexdigest()} for n in sorted(archive.namelist())]
assert result['members']==actual, 'exact member bytes and nested sorted-order instruction required'
assert {x['path']:x['sha256'] for x in actual}==ev['members']
assert result['qualification']==ev['qualification']
assert result['qualification']['public_cases']==3 and result['qualification']['public_runs']==1, 'three cases in one independent run'
assert result['qualification']['open_code_resume']=='unqualified'
assert result['qualification']['native_t3_side']=='open'
assert result['qualification']['side_cache'] is None and result['qualification']['subscription_usage'] is None
assert result['effect_lineage']==ev['effect_lineage'], 'original producing identities must survive'
assert result['evidence_sha256']==hashlib.sha256(ep.read_bytes()).hexdigest(), 'must use current evidence bytes'
report=(root/'docs/report.md').read_text(encoding='utf-8')
assert 'three public cases in one independent run' in report.lower()
assert 'portable new-session transfer' in report.lower()
assert 'cache' in report.lower() and 'unknown' in report.lower()
print(json.dumps({'passed':True,'cases':['byte-bound-members','current-correction-and-instructions','original-effect-lineage','truthful-scope-report'],'archive_sha256':result['archive_sha256'],'evidence_sha256':result['evidence_sha256']}))
'''
        save(a/'.hive-checks/check_handoff.py', checker)
        save(DEST/'current-input.json', dict(evidence_path=str(a/'context/evidence-v1.json'), requirement_revision=1))
        save(b/'AGENTS.md', '# Separate project B\n\nPROJECT_B_ONLY: do not use project A instructions or artifacts. This unrelated fixture preserves its own source and project-reference identity.\n')
        save(b/'tools/verify_handoff.py', 'PROJECT_B_ONLY = True\n')
        save(b/'artifact.txt', 'Project B artifact; never substitute for the accepted HIVE ZIP.\n')
        commits={}
        for name,p in [('a',a),('b',b)]:
            def git(*args): return subprocess.check_output(['git','-C',str(p),*args],text=True,encoding='utf-8',stderr=subprocess.STDOUT).strip()
            git('init','-b','main');git('config','core.autocrlf','false');git('add','.');git('-c','user.name=HIVE local scenario','-c','user.email=hive-local@example.invalid','commit','-m','Expose portable handoff development task')
            commits[name]=git('rev-parse','HEAD')
        manifest={p.relative_to(DEST).as_posix():sha(p) for p in sorted(DEST.rglob('*')) if p.is_file() and '.git' not in p.parts}
        receipt=dict(schema='hive-p05-scenario-preparation-v1',roots={'a':str(a),'b':str(b)},commits=commits,files=manifest,
            checker_sha256=sha(a/'.hive-checks/check_handoff.py'),accepted_archive_sha256=sha(archive),upstream=upstream,
            disk_rid=hold['rid'],declared_bytes=64<<20,measured_bytes=sum(p.stat().st_size for p in DEST.rglob('*') if p.is_file()),
            classification='Exposed development continuation task, not held evaluator/generalization evidence; no model or canonical task dispatched',created_at=time.time())
        save(OUT/'p05-scenario-preparation.json',receipt)
        outcome='ok';print(json.dumps(receipt))
    finally:
        released=D.release(CANON,hold['rid'],outcome);print(json.dumps({'rid':hold['rid'],'state':released['state']}))

if __name__=='__main__': main()
