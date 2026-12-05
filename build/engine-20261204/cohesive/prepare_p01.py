"""Prepare immutable coordinator evidence; no inference, queue or service mutation."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json
import shutil
import sqlite3
import subprocess

ROOT = Path('C:/hive-work/cmp')
OUT = ROOT / 'build/engine-20261204/cohesive'
ATTACH = Path('C:/Users/ianmy/.t3/userdata/attachments')
PREFIX = '6e859436-9522-4682-859c-5f55f5f61324-'
PLANS = [
    ('HIVE_Cohesive_Master_Build_Plan_2026-12-04 (2).md', '36596299-ab18-4fdf-ba9a-2b57f7147dd4'),
    ('HIVE_Remaining_Build_Prompts_2026-12-04.md', 'f87a61de-df00-44a9-b051-1090ea1ec367'),
    ('HIVE_Build_Plan_Review_and_Gaps_2026-12-04.md', '6e681a2a-8953-4444-8782-80f57cf0a8c5'),
    ('HIVE_Cohesive_Master_Build_Plan_2026-12-04 (1).md', 'fb689967-6a7c-431f-bb53-6a1daa8a5133'),
    ('HIVE_Quantum_Principles_Ranked_Integration_2026-12-04.md', '6b0cc47b-e5ec-402b-ba29-b8ccdf0e9657'),
    ('HIVE_Ranked_Priorities_and_Complete_Build_Plan_2026-12-04.md', 'cd0bb66a-13f7-41ff-8acb-039d767fb32f'),
    ('HIVE_Harness_Architecture_Research_Agenda_2026-12-04.md', '7cd0157c-b8fa-4a87-85a9-9dba01f8014b'),
]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def dump(path, value):
    with path.open('x', encoding='utf-8', newline='\n') as f:
        f.write(json.dumps(value, indent=2, ensure_ascii=False) + '\n')


def command(argv, cwd=ROOT):
    p = subprocess.run(argv, cwd=cwd, capture_output=True, encoding='utf-8', timeout=30)
    return {'argv': argv, 'cwd': str(cwd), 'exit_code': p.returncode,
            'stdout': p.stdout, 'stderr': p.stderr}


def main():
    now = datetime.now(timezone.utc).isoformat()
    plans = []
    for name, ident in PLANS:
        p = ATTACH / (PREFIX + ident + '-md.md')
        data = p.read_bytes()
        plans.append({'name': name, 'path': str(p), 'bytes': len(data), 'sha256': sha(data)})
    assert plans[0]['sha256'] == plans[3]['sha256'], 'master copies differ; reconcile first'
    dump(OUT / 'source-plans.json', {
        'at': now, 'requirement_revision': 'hive-cohesive-20261204-r1', 'plans': plans,
        'master_duplicates_identical': True,
        'authority': 'Current Ian instruction, remaining-prompts common directive, cohesive specification; other attached documents retained as source detail.'})

    source_input = ROOT / 'build/engine-20261204/input'
    manifest = {p.name: {'bytes': p.stat().st_size, 'sha256': sha(p.read_bytes())}
                for p in sorted(source_input.iterdir()) if p.is_file()}
    order = {
        'schema': 'hive-work-order-v1', 'input': str(source_input),
        'goal': 'Create an editable purple, wide Prompt Emperor caller studio variant for MOM with softbox lighting and a separate 720x1280 preview. Preserve the accepted purple/tight and amber/wide originals.',
        'wall_s': 900,
        'steps': [{'capability': 'engine.blender.studio',
                   'args': {'accent': 'purple', 'framing': 'wide'}, 'action': 'studio_softbox'}],
        'save_as': 'prompt-emperor-purple-wide-cohesive-r1',
    }
    dump(OUT / 'mom-task.order.json', order)
    dump(OUT / 'mom-task.acceptance.json', {
        'schema': 'hive-cohesive-task-binding-v1', 'at': now,
        'requirement_revision': 'hive-cohesive-20261204-r1',
        'order': 'mom-task.order.json', 'order_sha256': sha((OUT / 'mom-task.order.json').read_bytes()),
        'input_manifest': manifest, 'classification': 'New output on exposed development input, NOT fresh evaluation.',
        'state': 'BOUND_NOT_SUBMITTED', 'registry': 'configs/engine-tools.example.json',
        'entrypoint': 'python -m hive --store C:/hive-work/demo/c5d work submit --contract build/engine-20261204/cohesive/mom-task.order.json --registry configs/engine-tools.example.json',
        'acceptance_version': 'prompt-emperor-purple-wide-r1',
        'required_checks': [
            'Exact input/registry/tool/source/requirement identities retained with outputs.',
            'Existing independent observer reopens scene.blend in a fresh Blender process.',
            'Packed subject bytes match original; purple accent, wide framing, softbox lights and 720x1280 dimensions.',
            'Actual image review: full character, feet, sceptre and stage visible; no clipping or unintended artifacts.',
            'Final independent review binds exact scene.blend and preview.png hashes.',
            'Previously accepted A/B artifact hashes and reopen checks remain valid.',
        ],
        'integration_requirements': 'Prompt04 uses this task together with Prompt02 same-Body recovery and Prompt03 qualified coding route. Ordinary art output alone does not close R1/R2.',
    })

    # Fresh scoped public-source evaluation input. No source text goes to a model,
    # no oracle labels are created, and this reservation is never submitted/trained.
    site = Path('D:/site-work/hive-proto-20261126')
    tv = site / 'tv'
    selected = sorted(p for p in tv.iterdir() if p.is_file() and
                      not p.name.startswith(('.', '_')) and
                      p.suffix.lower() in {'.html', '.css', '.js', '.mjs', '.json'})
    assert any(p.name == 'index.html' for p in selected)
    assert not any(p.is_symlink() or p.lstat().st_file_attributes & 0x400 for p in selected)
    size = sum(p.stat().st_size for p in selected)
    assert size < 4 * 1024 * 1024, 'unexpected evaluation input growth'
    destination = Path('C:/hive-work/eval-private/cohesive-p01-tv-shell-r1')
    assert not destination.exists(), 'reservation must not overwrite an existing set'
    free_before = shutil.disk_usage(destination.parent).free
    assert free_before - size > 512 * 1024 * 1024, 'insufficient measured disk headroom'
    source_hashes = {p.name: sha(p.read_bytes()) for p in selected}
    canonical_bytes = json.dumps(source_hashes, sort_keys=True, ensure_ascii=False,
                                separators=(',', ':'), allow_nan=False).encode('utf-8')
    manifest_hash = sha(canonical_bytes)
    store = Path('C:/hive-work/demo/c5d')
    db = sqlite3.connect('file:' + (store / 'hive.sqlite3').as_posix() + '?mode=ro', uri=True)
    db.execute('BEGIN')
    jobs = db.execute("SELECT value FROM kv WHERE key LIKE 'workorder/job/%'").fetchall()
    duplicate_jobs = []
    checked = 0
    for (value,) in jobs:
        job = json.loads(value)
        definition = json.loads((store / job['definition_ref']).read_bytes())
        prior = definition.get('input_manifest')
        if prior is not None:
            checked += 1
            if prior == source_hashes:
                duplicate_jobs.append(job['job_id'])
    db.close()
    assert not duplicate_jobs, 'evaluation input already occurs in canonical work history'
    destination.mkdir()
    for p in selected:
        shutil.copyfile(p, destination / p.name)
    assert source_hashes == {p.name: sha((destination / p.name).read_bytes()) for p in selected}
    dump(OUT / 'evaluation-reservation.json', {
        'schema': 'hive-evaluation-reservation-v1', 'at': now,
        'owner': 'independent evaluator; not implementation workers',
        'state': 'RESERVED_UNEXERCISED', 'input': str(destination),
        'source_root': str(tv), 'source_revision': command(['git', 'rev-parse', 'HEAD'], site)['stdout'].strip(),
        'scope': 'Public TV shell top-level web files only; audit and exact preview package evaluation, not standalone/offline TV application closure.',
        'files': len(selected), 'bytes': size, 'input_manifest_sha256': manifest_hash,
        'input_manifest': source_hashes,
        'freshness_evidence': {'canonical_work_orders_compared': checked,
                               'duplicate_manifest_jobs': duplicate_jobs,
                               'source_text_sent_to_models': False,
                               'prior_debug_exposure_in_this_campaign': False},
        'freshness_limit': 'Fresh relative to inspected HIVE work-order history and this campaign; no claim of globally unseen public source or training-data independence.',
        'evaluation_contract_version': 'site-audit-preview-scoped-r1',
        'acceptance': ['Built-in audit correctly accounts for page/inline/linked CSS references within declared scope.',
                       'Missing/out-of-scope/external references are reported honestly, not silently omitted.',
                       'Preview ZIP has every supported scoped input path with exact bytes, no extras.',
                       'Independent evaluator freezes expected results before evaluating frozen candidates.'],
        'exclusion': 'Do not submit to work/research/procedure memory, training or model/debug workers before evaluation. Any exposure must be recorded and retires untouched status.',
        'disk_manual_preparation_admission': {'free_before': free_before, 'incremental_bytes': size,
                                              'reserve_bytes': 512 * 1024 * 1024,
                                              'free_after': shutil.disk_usage(destination).free},
    })
    dump(OUT / 'p01-environment.json', {
        'at': now, 'volumes': {v: shutil.disk_usage(v)._asdict() for v in ['C:/', 'D:/']},
        'head': command(['git', 'rev-parse', 'HEAD']),
        'tracked_dirty_state': command(['git', 'status', '--porcelain', '--untracked-files=no']),
        'untracked_paths': command(['git', 'ls-files', '--others', '--exclude-standard']),
        'lms_cli_version': command(['C:/Users/ianmy/.lmstudio/bin/lms.exe', '--version']),
        'installed_runtimes': command(['C:/Users/ianmy/.lmstudio/bin/lms.exe', 'runtime', 'ls']),
        'python': command(['C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe', '--version']),
        'runtime_limit': 'Selected installed engine is not attestation of exact running engine Git build; full load config is in baseline snapshot.',
    })
    print(json.dumps({'plans': len(plans), 'master_duplicates_identical': True,
                      'task_bound': 'mom-task.order.json', 'evaluation_state': 'RESERVED_UNEXERCISED',
                      'evaluation_files': len(selected), 'evaluation_bytes': size,
                      'canonical_manifests_compared': checked, 'duplicate_jobs': duplicate_jobs}))


if __name__ == '__main__':
    main()
