"""P09 media evaluator freeze. Writes the diagnosis, equivalence record, public descriptor, export map and freeze
record BEFORE any p09 candidate outcome. Metadata only: no Store mutation, no native work, no candidate execution.
Every output is created with exclusive mode so an existing freeze is never overwritten."""
import difflib, hashlib, json, sqlite3, time
from pathlib import Path
from hive.storage import _start_token

OUT = Path(__file__).resolve().parent
PRIV = OUT / 'p09-evaluator-private'
P8 = OUT / 'p08-evaluator-private'
STORE = Path('C:/hive-work/demo/c5d')
COORD = ('dk-bb2e4055a3ec', 21792, '134410452943140077')


def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p): return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def canon(x): return json.dumps(x, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()
def fwd(p): return str(p).replace('\\', '/')
def save(path, value):
    with Path(path).open('x', encoding='utf-8') as f: f.write(json.dumps(value, indent=2, allow_nan=False) + '\n')
def pin(path, role): return {'path': fwd(path), 'sha256': sha(path), 'role': role}


def live(rid, pid=None, token=None):
    c = sqlite3.connect('file:C:/hive-work/demo/c5d/hive.sqlite3?mode=ro', uri=True)
    try: r = json.loads(c.execute('SELECT value FROM kv WHERE key=?', ('resources/disk/' + rid,)).fetchone()[0])
    finally: c.close()
    assert r['state'] == 'RESERVED' and _start_token(r['pid']) == r['token'], 'admission not live: ' + rid
    assert pid is None or (r['pid'], r['token']) == (pid, token), 'admission owner changed: ' + rid
    return r


def main():
    live(*COORD)
    native = read(OUT / 'p09-native-admission.json'); nh = live(native['rid'], native['pid'], native['token'])
    for name in ['p09-evaluator-public-v1.json', 'p09-media-export-map.json', 'p09-media-freeze.json', 'p09-media-diagnosis.json', 'p09-media-equivalence-freeze.json']:
        assert not (OUT / name).exists(), name + ' already exists; freeze is write-once'
    v4 = read(OUT / 'p08-evaluator-public-v4.json')
    for item in v4['dependency_pins']: assert sha(item['path']) == item['sha256'], 'v4 pin moved: ' + item['path']
    old_freeze = read(OUT / 'p08-media-v4-comparison-freeze.json'); old_map = read(OUT / 'p08-media-v4-export-map.json')
    assert sha(OUT / 'p08-media-v4-export-map.json') == old_freeze['mapping']['sha256']
    spec = read(STORE / old_freeze['comparison_ref'])
    assert spec['kind'] == 'selection_comparison' and sha(STORE / old_freeze['comparison_ref']) == old_freeze['comparison_id']

    # --- equivalence of retained evaluator source to P08 v4 (private content never printed; hashes/counts only)
    pairs = [('viewer_v4.e2e.ts', 'viewer_p09.e2e.ts', 'snapshot serialization of non-finite video.duration only'),
             ('prepare_v4.py', 'prepare_p09.py', 'descriptor path only'),
             ('finalize_v4.py', 'finalize_p09.py', 'imports; per-case outcomes recorded before the whole-result decision'),
             ('evidence_packaging_v4.py', 'evidence_packaging_p09.py', 'capture producer binding for runner failure captures; coded refusal reasons'),
             ('export_public_v4.py', 'export_public_p09.py', 'p09 descriptor/coordinator hold, no comparison id, duration state validation, retained P08 attempts by reference'),
             ('e2e_v4.config.mts', 'e2e_p09.config.mts', 'file names and project id'),
             ('integrity_v4.mjs', 'integrity_p09.mjs', 'descriptor path'),
             ('browser_compat_v4_final.mts', 'browser_compat_p09.mts', 'none'),
             ('cases.json', 'cases.json', 'none'), ('requirements.json', 'requirements.json', 'none')]
    table = []
    for a, b, why in pairs:
        la, lb = (P8 / a).read_text(encoding='utf8').splitlines(), (PRIV / b).read_text(encoding='utf8').splitlines()
        d = [x for x in difflib.unified_diff(la, lb, lineterm='', n=0) if x[:1] in '+-' and x[:3] not in ('+++', '---')]
        table.append({'v4_path': fwd(P8 / a), 'v4_sha256': sha(P8 / a), 'p09_path': fwd(PRIV / b), 'p09_sha256': sha(PRIV / b),
                      'status': 'byte_identical' if sha(P8 / a) == sha(PRIV / b) else 'modified',
                      'changed_line_count': len(d), 'diff_sha256': hashlib.sha256('\n'.join(d).encode()).hexdigest(), 'purpose': why})
    assert all(r['status'] == 'byte_identical' for r in table if r['purpose'] == 'none')
    va, vb = (P8 / 'viewer_v4.e2e.ts').read_text(encoding='utf8').splitlines(), (PRIV / 'viewer_p09.e2e.ts').read_text(encoding='utf8').splitlines()
    ea, eb = [x for x in va if 'expect' in x], [x for x in vb if 'expect' in x]
    assert ea == eb, 'assertion lines changed'
    snap_a = [i for i, x in enumerate(va) if x.lstrip().startswith('return {time:v.currentTime')]
    snap_b = [i for i, x in enumerate(vb) if x.lstrip().startswith('return {time:v.currentTime')]
    assert len(snap_a) == len(snap_b) == 1
    rest_a = va[:snap_a[0]] + va[snap_a[0] + 1:]
    start_b = snap_b[0] - 2  # two added lines (const + comment) precede the return line
    rest_b = vb[:start_b] + vb[snap_b[0] + 1:]
    assert rest_a == rest_b, 'viewer differs outside the snapshot hunk'
    cases = read(PRIV / 'cases.json')
    equivalence = {'schema': 'p09-media-equivalence-freeze-v1', 'frozen_at': time.time(), 'state': 'FROZEN_BEFORE_P09_CANDIDATE_OUTCOMES',
                   'original_candidate_bytes_retained': True, 'retained_v4_source_dir': fwd(P8), 'file_equivalence': table,
                   'viewer_assertion_equivalence': {'assertion_line_count': len(ea), 'ordered_assertion_lines_sha256': hashlib.sha256('\n'.join(ea).encode()).hexdigest(),
                                                    'identical': True, 'lines_outside_snapshot_hunk_identical': True, 'v4_viewer_sha256': sha(P8 / 'viewer_v4.e2e.ts'), 'p09_viewer_sha256': sha(PRIV / 'viewer_p09.e2e.ts')},
                   'case_identity': {'case_ids': [c['id'] for c in cases['cases']] + [cases['cap_case']['id']], 'cases_sha256_v4': sha(P8 / 'cases.json'), 'cases_sha256_p09': sha(PRIV / 'cases.json'),
                                     'requirements_sha256_v4': sha(P8 / 'requirements.json'), 'requirements_sha256_p09': sha(PRIV / 'requirements.json'), 'pipeline_cases': [c['id'] for c in cases['cases']], 'supplemental_b_only': [cases['cap_case']['id']]},
                   'no_assertion_relaxation': True, 'added_assertions': [], 'added_exporter_checks': ['journey snapshots must be finite 5.9-6.1 s', 'cap duration state self-consistent'],
                   'independent_dataset_holdout': False, 'classification': 'controlled_fixture'}
    save(OUT / 'p09-media-equivalence-freeze.json', equivalence)

    # --- diagnosis of the retained P08 Blob original oversized-input outcome (hashes/codes only)
    run = P8 / 'runs' / 'media-v4-blob-001'; report = read(run / 'e2e' / 'report.json'); rr = report.get('run', report)
    cap = next(r for r in rr['results'] if 'P08-CAP-01' in r['titlePath']); att = cap['attempts'][0]
    arts = {a['kind']: a for a in att['artifacts']}
    exp = OUT / 'p08-evaluator-public-receipts' / 'media-v4-001'
    diagnosis = {'schema': 'p09-media-diagnosis-v1', 'created_at': time.time(), 'subject': 'P08 v4 Blob attempt media-v4-blob-001',
                 'cap_case_error': att['error'], 'failed_step': next(s for s in att['steps'] if s['status'] == 'failed')['api'],
                 'steps_before_failure': [s['api'] + ':' + s['status'] for s in att['steps']],
                 'root_cause_1': 'evaluator snapshot returned HTMLMediaElement.duration, NaN with no loaded media; installed runner refuses non-finite evaluate results; the page itself had already shown the size refusal (status text observed by a passed toContainText step)',
                 'root_cause_2': 'v4 packaging rejected the runner failure capture (producer kind attempt, bound by attempt.failure.screenshot) as lacking an app.screenshot step; that error aborted whole-run packaging, so completed Range-journey receipts for the same run became FAILED_INFRA / MISSING_OR_UNREADABLE_UNDERLYING_EVIDENCE',
                 'failure_capture_producer': arts['screenshot']['producer'], 'attempt_failure_binding': att['failure'],
                 'completed_cases_in_same_run': [r['titlePath'][-1] + ':' + r['status'] for r in rr['results']],
                 'retained_evidence': {'result_json': {'path': fwd(run / 'result.json'), 'sha256': sha(run / 'result.json')}, 'report_json': {'path': fwd(run / 'e2e' / 'report.json'), 'sha256': sha(run / 'e2e' / 'report.json')},
                                       'p08_export_summary': {'path': fwd(exp / 'export-summary.json'), 'sha256': sha(exp / 'export-summary.json')},
                                       'blob_rd_receipt': {'path': fwd(exp / 'media-v4-blob-001-P08-RD-01.json'), 'sha256': sha(exp / 'media-v4-blob-001-P08-RD-01.json')},
                                       'blob_rm_receipt': {'path': fwd(exp / 'media-v4-blob-001-P08-RM-01.json'), 'sha256': sha(exp / 'media-v4-blob-001-P08-RM-01.json')}},
                 'offline_replay': 'v4 packaging raises ValueError(screenshot lacks actual capture step) on the retained report; p09 packaging accepts it as failure_capture and still refuses an attempt-produced screenshot on a passed attempt or one whose id is not attempt.failure.screenshot',
                 'candidate_blame': 'none established: the retained failure is evaluator-side; no candidate code or stage was changed',
                 'requalification_required_for': ['Blob RD/RM/CAP whole result', 'Range RD/RM (shared snapshot and packaging behavior changed)']}
    save(OUT / 'p09-media-diagnosis.json', diagnosis)

    # --- descriptor
    new = [(PRIV / n, r) for n, r in [('prepare_p09.py', 'code'), ('finalize_p09.py', 'code'), ('evidence_packaging_p09.py', 'code'), ('export_public_p09.py', 'code'), ('p09_hosts.py', 'code'),
                                      ('p09_admission_owner.py', 'code'), ('viewer_p09.e2e.ts', 'code'), ('browser_compat_p09.mts', 'code'), ('e2e_p09.config.mts', 'config'), ('integrity_p09.mjs', 'code'),
                                      ('cases.json', 'case'), ('requirements.json', 'data')]]
    new += [(OUT / n, 'data') for n in ['p09-media-setup.md', 'p09-media-diagnosis.json', 'p09-media-equivalence-freeze.json', 'p08-evaluator-public-v4.json', 'p08-media-v4-export-map.json', 'p08-media-v4-comparison-freeze.json',
                                        'p08-range-http-binding.json', 'p08-bounded-blob-binding.json']]
    new += [(exp / 'export-summary.json', 'data'), (run / 'result.json', 'data'), (run / 'e2e' / 'report.json', 'data')]
    pins = [dict(p) for p in v4['dependency_pins']]
    have = {p['path'].casefold().replace('\\', '/') for p in pins}
    for path, role in new:
        q = pin(path, role)
        if q['path'].casefold() not in have: pins.append(q); have.add(q['path'].casefold())
    assert len(have) == len(pins)
    files = [{'path': p['path'], 'sha256': p['sha256']} for p in pins]
    bundle = hashlib.sha256(canon(sorted([p['path'], p['sha256']] for p in pins))).hexdigest()
    d = {k: v for k, v in v4.items() if k not in ('frozen_files', 'dependency_pins', 'frozen_dependencies', 'exporter', 'actual_runtime_entrypoints', 'preserved_v3_descriptor', 'preserved_v2_activation_export',
                                                  'compatibility_public_report', 'pipeline_registration', 'execution_instructions', 'preserved_old_comparison_outcomes', 'validation', 'privacy', 'semantic_delta', 'identity', 'schema', 'version', 'freeze_revision', 'frozen_at', 'state', 'evaluator_bundle_sha256')}
    d.update({
        'schema': 'p09-independent-evaluator-descriptor-v1', 'version': 'p09-independent-media-v1', 'freeze_revision': 'p09-nonfinite-snapshot-and-capture-producer-binding-before-candidate-outcomes',
        'frozen_at_utc': time.strftime('%Y-%m-%dT%H:%M:%S+00:00', time.gmtime()), 'state': 'frozen_no_p09_candidate_media_executed',
        'identity': {'evaluator': '/root/p09_independent_media_evaluator', 'runtime': 'Claude Code test sub-agent', 'requested_model': 'test sub-agent per coordinator packet',
                     'actual_model': 'claude-sonnet-5-5 (self-reported by the runtime; not independently metered)', 'provider': 'Anthropic via Claude Code; native tokens not independently metered',
                     'routing_advice': 'none; assigned independent evaluator for P09 lane D media only'},
        'target': {'root': 'C:/hive-work/cmp', 'branch': 'build/prototype', 'head': '561aa33f0887cd6b1d135939e04327a4ba83fd87'},
        'requirements_path': fwd(PRIV / 'requirements.json'), 'evaluator_bundle_sha256': bundle,
        'evaluator_bundle_formula': 'sha256(canonical-json(sorted([path, sha256] of frozen_files)))',
        'semantic_delta': {'snapshot_serialization': 'video.duration reported as duration_state finite|nonfinite:NaN|nonfinite:+Infinity|nonfinite:-Infinity with duration null unless finite; no assertion added or relaxed',
                           'capture_producer_binding': 'runner failure captures accepted only when bound by attempt.failure.screenshot on a non-passed attempt; recorded as failure_capture, never counted as a passing capture',
                           'exporter': 'journey snapshots must be finite 5.9-6.1 s; cap duration state must be self-consistent; no comparison id in receipts; retained P08 attempts referenced by hash',
                           'equivalence_record': {'path': fwd(OUT / 'p09-media-equivalence-freeze.json'), 'sha256': sha(OUT / 'p09-media-equivalence-freeze.json')},
                           'case_requirement_oracle_hashes_unchanged': True, 'no_assertion_relaxation': True},
        'diagnosis': {'path': fwd(OUT / 'p09-media-diagnosis.json'), 'sha256': sha(OUT / 'p09-media-diagnosis.json')},
        'exporter': {'path': fwd(PRIV / 'export_public_p09.py'), 'sha256': sha(PRIV / 'export_public_p09.py'), 'role': 'code'},
        'actual_runtime_entrypoints': {k: pin(PRIV / n, r) for k, n, r in [('prepare', 'prepare_p09.py', 'code'), ('browser_config', 'e2e_p09.config.mts', 'config'), ('browser_test', 'viewer_p09.e2e.ts', 'code'),
                                                                        ('browser_integrity_helper', 'integrity_p09.mjs', 'code'), ('browser_API_adapter', 'browser_compat_p09.mts', 'code'),
                                                                        ('artifact_packaging_helper', 'evidence_packaging_p09.py', 'code'), ('finalize', 'finalize_p09.py', 'code'), ('public_export', 'export_public_p09.py', 'code'),
                                                                        ('hosts', 'p09_hosts.py', 'code'), ('admission_owner', 'p09_admission_owner.py', 'code')]},
        'preserved_p08_descriptor': pin(OUT / 'p08-evaluator-public-v4.json', 'data'),
        'preserved_p08_outcomes': {'v4_export_summary': pin(exp / 'export-summary.json', 'data'), 'v4_blob_result': pin(run / 'result.json', 'data'), 'v4_blob_report': pin(run / 'e2e' / 'report.json', 'data')},
        'execution_instructions': pin(OUT / 'p09-media-setup.md', 'data'),
        'receipt_contract': {'schema': 'p09-public-evaluator-receipt-v1', 'comparison_field': 'omitted; the existing selection_pipeline accepts an absent comparison and the parent binds a NEW comparison to this descriptor',
                             'binds': ['candidate', 'case_id', 'output_sha256', 'output_ref', 'evaluator_sha256', 'evaluator_manifest_sha256', 'verdict', 'status', 'run_receipt', 'attempt_id'], 'failed_infra': 'verdict null; unknown, never a qualifying PASS'},
        'dependency_pins': pins, 'frozen_dependencies': pins, 'frozen_files': files,
        'pipeline_registration': {'path': fwd(OUT / 'p09-evaluator-public-v1.json'), 'sha256': 'exact descriptor byte SHA256 after freeze', 'identity': '/root/p09_independent_media_evaluator', 'version': 'p09-independent-media-v1',
                                  'dependencies': 'frozen_dependencies verbatim', 'evidence_class': 'controlled_fixture', 'retention_mode': 'same_source_mechanism', 'new_comparison_and_map_required': True},
        'validation': 'AST-only parse of Python at freeze; offline replay of retained P08 Blob report through v4 and p09 packaging; no p09 candidate native execution before this freeze',
        'privacy': 'Only descriptors, setup, diagnosis, equivalence record and structured receipts are coordinator-readable; private case/test/exporter source, observations and traces stay evaluator-owned.'})
    save(OUT / 'p09-evaluator-public-v1.json', d)
    dsha = sha(OUT / 'p09-evaluator-public-v1.json')

    # --- export map (same candidate outputs and original bindings as the retained P08 v4 comparison)
    entries = json.loads(json.dumps(old_map['entries']))
    mp = {'schema': 'p09-media-export-map-v1', 'origin_comparison': {'id': old_freeze['comparison_id'], 'path': str(STORE / old_freeze['comparison_ref']), 'sha256': old_freeze['comparison_id']},
          'evaluator_sha256': dsha, 'entries': entries, 'note': 'No new canonical comparison exists yet; receipts omit comparison and bind candidate/case/output/evaluator. Parent registers a new comparison with this descriptor.'}
    for e in entries: assert sha(e['binding_file']['path']) == e['binding_file']['sha256'] and sha(e['output_artifact']['path']) == e['output_artifact']['sha256']
    save(OUT / 'p09-media-export-map.json', mp)
    manifest = hashlib.sha256(canon({'entrypoint': dsha, 'dependencies': sorted([p['role'], p['sha256']] for p in pins)})).hexdigest()
    rec = {'schema': 'p09-media-freeze-v1', 'state': 'FROZEN_BEFORE_P09_CANDIDATE_OUTCOMES', 'frozen_at': time.time(), 'descriptor': {'path': fwd(OUT / 'p09-evaluator-public-v1.json'), 'sha256': dsha},
           'evaluator_manifest_sha256': manifest, 'evaluator_bundle_sha256': bundle, 'pin_count': len(pins), 'mapping': {'path': fwd(OUT / 'p09-media-export-map.json'), 'sha256': sha(OUT / 'p09-media-export-map.json')},
           'equivalence': {'path': fwd(OUT / 'p09-media-equivalence-freeze.json'), 'sha256': sha(OUT / 'p09-media-equivalence-freeze.json')}, 'diagnosis': {'path': fwd(OUT / 'p09-media-diagnosis.json'), 'sha256': sha(OUT / 'p09-media-diagnosis.json')},
           'candidates': old_freeze['candidates'], 'candidate_bindings': old_freeze['bindings'], 'candidate_outputs': old_freeze['outputs'], 'origin_comparison': old_freeze['comparison_id'], 'independent_dataset_holdout': False,
           'classification': 'controlled_fixture', 'native_admission_rid': native['rid'], 'coordinator_admission_rid': COORD[0], 'helper_sha256': sha(__file__), 'p09_candidate_outcomes_executed': False}
    save(OUT / 'p09-media-freeze.json', rec); print(json.dumps(rec))


if __name__ == '__main__':
    main()
