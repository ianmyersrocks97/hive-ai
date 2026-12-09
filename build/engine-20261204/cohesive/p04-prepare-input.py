"""Prepare a new useful local handoff input from accepted artifacts; no effect replay."""
import hashlib
import html
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'src'))
from hive import disk_admission as D
from hive.storage import _start_token

STORE = Path('C:/hive-work/demo/c5d')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    db = sqlite3.connect('file:' + (STORE / 'hive.sqlite3').as_posix() + '?mode=ro', uri=True)
    def get(key):
        row = db.execute('SELECT value FROM kv WHERE key=?', (key,)).fetchone()
        if not row:
            raise KeyError(key)
        return json.loads(row[0])
    shared = json.loads((OUT / 'p04-edit-admission.json').read_bytes())
    hold = get(D.REC + shared['rid'])
    assert hold['state'] == 'RESERVED' and hold['token'] and _start_token(hold['pid']) == hold['token']
    p02 = json.loads((OUT / 'p02-acceptance-summary.json').read_bytes())
    p03 = json.loads((OUT / 'p03-acceptance-summary.json').read_bytes())
    assert p02['status'] == p03['status'] == 'ACCEPTED_SCOPED'
    art = get('workorder/job/wo-0ab27e440c0e0a7d')
    repair = get('source/job/sj-0ca26f96a515')
    assert art['state'] == 'VERIFIED' and repair['state'] == 'DELIVERED'
    step = art['steps'][0]
    native_dir = Path(step['accepted']).parent
    for name in ('preview.png', 'scene.blend'):
        assert sha(native_dir / name) == step['output_manifest'][name]
    delivery = json.loads((STORE / repair['artifact_refs']['manifest_ref']).read_bytes())
    deliver_dir = Path(delivery['dir'])
    for name, digest in delivery['files'].items():
        assert sha(deliver_dir / name) == digest
    tag = 'p04-handoff-' + uuid.uuid4().hex[:8]
    target = Path('D:/hive-work/p04-inputs') / tag
    lease = D.reserve(STORE, tag, [dict(path=str(target), bytes=4 << 20, kind='output')])
    outcome = 'unknown'
    try:
        target.mkdir(parents=True)
        (target / 'preview.png').write_bytes((native_dir / 'preview.png').read_bytes())
        (target / 'change.patch.txt').write_bytes((deliver_dir / 'change.patch').read_bytes())
        (target / 'rollback.patch.txt').write_bytes((deliver_dir / 'rollback.patch').read_bytes())
        evidence = {
            'schema': 'hive-p04-composed-input-v1', 'requirement_revision': 'hive-cohesive-20261204-r1',
            'purpose': 'Local MOM artifact and useful repair handoff; preserve original effects and qualifications.',
            'art': {'job_id': art['job_id'], 'state': art['state'], 'operation_id': step['operation_id'],
                    'scene_path': str(native_dir / 'scene.blend'), 'scene_sha256': step['output_manifest']['scene.blend'],
                    'preview_sha256': step['output_manifest']['preview.png'],
                    'checks': ['native observer reopened scene', 'direct image inspection accepted full character, feet, sceptre and stage',
                               'same healthy Body survived designated Mind replacement'],
                    'scope': 'canonical c5d Blender topology; one attempt, one native effect'},
            'repair': {'job_id': repair['job_id'], 'state': repair['state'],
                       'candidate_sha256': p03['ordinary_delivery']['candidate_sha256'],
                       'actual_provider': 'claudeAgent', 'actual_model': 'claude-sonnet-5-5',
                       'patch_sha256': delivery['files']['change.patch'], 'rollback_sha256': delivery['files']['rollback.patch'],
                       'held_cases_passed': 4, 'public_cases_passed': 3, 'usage_coverage': 'unknown'},
            'local_coding': {'model': 'openai/gpt-oss-20b', 'harness': 'OpenCode 1.18.33',
                             'qualified': 'actual read/edit/check on isolated pinned input; checker passed3/3',
                             'session_resume': 'UNQUALIFIED', 'ordinary_source_delivery': False},
            'limits': ['Native T3 /side has no exposed pre-generation HIVE routing hook.',
                       'P04 bridge must establish its own exact scope; CLI projection cannot close missing native integration.',
                       'Generic two-harness semantic continuation belongs to P05 and remains open.',
                       'No model-weight training, publication or live MOM change is claimed.'],
            'acceptance_refs': [{'path': str(OUT / n), 'sha256': sha(OUT / n)}
                                for n in ('p02-acceptance-summary.json', 'p03-acceptance-summary.json', 'p03-route-coverage.json')]
        }
        (target / 'evidence.json').write_text(json.dumps(evidence, indent=2), encoding='utf-8')
        page = '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>MOM local asset handoff</title><style>body{font:17px/1.5 system-ui;margin:32px auto;max-width:820px;padding:0 20px;background:#13151d;color:#edf0f7}a{color:#c6adff}img{width:min(100%,360px);height:auto}code{overflow-wrap:anywhere}li{margin:8px 0}</style><h1>MOM local asset handoff</h1><p>Accepted purple/wide Prompt Emperor scene and independently checked maintenance-history repair. This package records local staging evidence.</p><img src="preview.png" alt="Accepted full-height purple Prompt Emperor studio preview"><h2>Editable scene</h2><p>Open the original local scene at <code>SCENE_PATH</code>. Its hash and producing operation are in the <a href="evidence.json">evidence manifest</a>.</p><h2>Useful source repair</h2><p>The Claude-authored patch passed four frozen held cases and all three public checker cases through HIVE's ordinary source workflow.</p><p><a href="change.patch.txt">Forward patch</a> · <a href="rollback.patch.txt">Rollback patch</a></p><h2>Current limits</h2><ul><li>OpenCode read/edit/check is qualified; OpenCode session resume remains unqualified.</li><li>T3 owns its native sessions. Native /side does not expose a HIVE routing hook.</li><li>Portable semantic continuation and actual model-weight training remain open.</li><li>Local staging only; no public release or live MOM edit.</li></ul></html>'''
        (target / 'index.html').write_text(page.replace('SCENE_PATH', html.escape(str(native_dir / 'scene.blend'))), encoding='utf-8')
        order = {'schema': 'hive-work-order-v1', 'input': str(target),
                 'goal': 'Audit this local MOM handoff page and deliver a byte-faithful preview ZIP containing the accepted purple/wide preview, forward and rollback repair patches, and exact evidence manifest. Preserve all qualification limits.',
                 'wall_s': 600, 'composition': {'mode': 'local', 'use_memory': False, 'perspective': 'inspect_evidence', 'reply_tokens': 256},
                 'steps': [{'capability': 'site.audit', 'attempts': 1}, {'capability': 'site.preview', 'attempts': 1}]}
        order_path = OUT / 'p04-handoff.order.json'
        order_path.write_text(json.dumps(order, indent=2), encoding='utf-8')
        report = {'schema': 'hive-p04-input-binding-v1', 'prepared_at': time.time(), 'input': str(target),
                  'input_manifest': {p.name: sha(p) for p in sorted(target.iterdir())},
                  'input_bytes': sum(p.stat().st_size for p in target.iterdir()),
                  'order_path': str(order_path), 'order_sha256': sha(order_path), 'disk_rid': lease['rid'],
                  'shared_c_hold': shared['rid'], 'native_effects_replayed': 0, 'submitted': False,
                  'private_evaluators_opened': False}
        (OUT / 'p04-handoff-input.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        outcome = 'ok'
        print(json.dumps(report))
    finally:
        db.close()
        released = D.release(STORE, lease['rid'], outcome)
        print(json.dumps({'disk_rid': lease['rid'], 'state': released['state']}))


if __name__ == '__main__':
    main()
