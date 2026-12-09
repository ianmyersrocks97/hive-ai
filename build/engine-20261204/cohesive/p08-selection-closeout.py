"""Admitted P08 metadata integration and isolated fixture activation; no candidate execution."""
import argparse
import hashlib
import importlib.util
import json
import time
from contextlib import closing
from pathlib import Path

from hive import selection_pipeline as SP
from hive.storage import Store

OUT = Path(__file__).resolve().parent
CANON = Path('C:/hive-work/demo/c5d')
FIXTURE = Path('C:/hive-work/p08-apps/activation-fixture/store')
AUTHOR = 'p08-coordinator-author'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def save(name, value):
    path = OUT / name
    with path.open('x', encoding='utf-8') as f:
        json.dump(value, f, indent=2)
    return str(path)


def checked():
    spec = importlib.util.spec_from_file_location('p08_controls', OUT / 'p08-runtime.py')
    controls = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(controls)
    with closing(Store(CANON)) as s:
        proof = controls.checked(s)
        assert proof['control']['pause'], 'registered supervisor must remain held'
        proof['canonical_checkpoint'] = s.get('current_checkpoint')
    save('p08-selection-preflight-' + str(time.time_ns()) + '.json', proof)
    return proof


def ingest_public(store, freeze, manifest, wrong_majority=False):
    cid = freeze['comparison_id']
    spec, ref = SP.frozen(store, cid)
    assert manifest['comparison'] == cid
    assert manifest['mapping_sha256'] == freeze['mapping']['sha256']
    assert manifest['evaluator_sha256'] == spec['evaluator']['sha256']
    assert not manifest.get('errors')
    assert not store.get('selection/outcomes/' + cid), 'fresh evidence ingestion required; retained attempts must not be replaced'
    rows, per_case, runs = [], {}, {}
    for entry in manifest['receipts']:
        assert sha(entry['path']) == entry['sha256'], 'changed public receipt'
        receipt = read(entry['path'])
        candidate, case_id = receipt['candidate'], receipt['case_id']
        assert receipt['comparison'] == cid
        assert receipt['evaluator_sha256'] == spec['evaluator']['sha256']
        assert receipt['evaluator_manifest_sha256'] == spec['evaluator']['manifest_sha256']
        assert receipt['mapping_sha256'] == freeze['mapping']['sha256']
        assert receipt['classification'] == 'controlled_fixture'
        assert receipt['output_ref'] == freeze['outputs'][next(k for k, v in freeze['candidates'].items() if v == candidate)]
        assert receipt['output_sha256'] == Path(receipt['output_ref']).stem
        # Hash private immutable run bytes only: do not inspect answers, traces or expected cases.
        assert sha(receipt['run_receipt']['path']) == receipt['run_receipt']['sha256']
        rr = store.put_artifact(receipt)
        checks = []
        if receipt['status'] == 'COMPLETED':
            assert receipt['scope'] == 'whole_result'
            checks.append(SP.make_check(store, comparison=cid, candidate=candidate, case_id=case_id,
                output_ref=receipt['output_ref'], evaluator_sha256=spec['evaluator']['sha256'],
                checker=spec['evaluator']['identity'], independence_key='independent-frozen-evaluator',
                scope='whole_result', output_type=spec['output_type'], verdict=receipt['verdict'], receipt_refs=[rr]))
            if wrong_majority and candidate == freeze['candidates']['ignored_range']:
                for n in range(5):
                    checks.append(SP.make_check(store, comparison=cid, candidate=candidate, case_id=case_id,
                        output_ref=receipt['output_ref'], evaluator_sha256=spec['evaluator']['sha256'],
                        checker=AUTHOR, independence_key='one-correlated-unsupported-fixture-origin',
                        scope='claim', output_type='code', verdict='PASS',
                        note=f'Controlled repeated unsupported assertion {n + 1}/5, preregistered; no independent evidence.'))
        key = (candidate, case_id)
        per_case[key] = per_case.get(key, 0) + 1
        run_id = receipt['attempt_id']
        run = {'run_receipt': receipt['run_receipt'], 'effort': receipt['effort']}
        assert run_id not in runs or runs[run_id] == run, 'inconsistent shared run accounting'
        runs[run_id] = run
        report = {'comparison': cid, 'frozen_ref': ref, 'candidate': candidate, 'case_id': case_id,
            'attempt': per_case[key], 'evaluator': spec['evaluator'], 'status': receipt['status'],
            'output_ref': receipt['output_ref'], 'check_refs': checks, 'effort': None,
            'detail': {'public_receipt_ref': rr, 'actual_attempt_id': run_id,
                'effort_scope': 'Per-case attribution unavailable; shared full-run effort retained exactly once in integration receipt.'}}
        rows.append({'report_ref': SP.ingest(store, cid, report), 'public_receipt_ref': rr,
            'candidate': candidate, 'case_id': case_id, 'actual_attempt_id': run_id})
    result = SP.decide(store, cid)
    return {'comparison': cid, 'decision': result, 'reports': rows, 'shared_runs_once': runs,
        'independent_dataset_holdout': False, 'classification': 'controlled_fixture',
        'pipeline_zero_measured_effort_is_not_total_effort': True, 'at': time.time()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('command', choices=['fixture-evidence', 'fixture-activate', 'fixture-read-active',
        'fixture-revert', 'fixture-read-restored', 'media-evidence', 'old-media-infra'])
    ap.add_argument('--freeze')
    ap.add_argument('--summary')
    ap.add_argument('--output')
    args = ap.parse_args()
    before = checked()
    freeze = read(OUT / 'p08-fixture-comparison-freeze.json')
    if args.command.startswith('fixture-'):
        assert Path(freeze['store']).resolve() == FIXTURE.resolve()
        with closing(Store(FIXTURE)) as s:
            if args.command == 'fixture-evidence':
                manifest = read(OUT / 'p08-evaluator-public-receipts/fixture-001/export-summary.json')
                result = ingest_public(s, freeze, manifest, wrong_majority=True)
                assert result['decision']['decision'] == 'SELECTED'
                assert result['decision']['winner'] == freeze['candidates']['checked_range']
                assert all('5 ignored' in r['why'] for r in result['decision']['verdicts'] if r['candidate'] == freeze['candidates']['ignored_range'])
            elif args.command == 'fixture-activate':
                assert s.get('current_checkpoint') is None, 'fixture already active'
                result = SP.activate(s, freeze['comparison_id'], fixture=True)
                assert result['promoted'] and SP.active(s)['active'] == freeze['candidates']['checked_range']
            elif args.command == 'fixture-revert':
                activation = read(OUT / 'p08-fixture-activate.json')['result']
                current, incumbent = activation['checkpoint'], activation['incumbent_checkpoint']
                assert s.get('current_checkpoint') == current
                refused = []
                for target, expected in [(incumbent, incumbent), (current, current)]:
                    try:
                        SP.revert(s, target, expected)
                    except ValueError as exc:
                        refused.append(str(exc))
                    else:
                        raise AssertionError('stale/incompatible revert unexpectedly accepted')
                    assert s.get('current_checkpoint') == current
                assert refused[0].startswith('stale revert:') and refused[1].startswith('incompatible revert:')
                result = {'refused': refused, 'revert': SP.revert(s, incumbent, current)}
                assert SP.active(s)['active'] == freeze['candidates']['ignored_range']
            else:
                expected = 'checked_range' if args.command == 'fixture-read-active' else 'ignored_range'
                result = {'checkpoint': s.get('current_checkpoint'), 'active': SP.active(s), 'fresh_process': True}
                assert result['active']['active'] == freeze['candidates'][expected]
        name = 'p08-' + args.command + '.json'
    elif args.command == 'media-evidence':
        assert args.freeze and args.summary and args.output
        freeze = read(OUT / args.freeze)
        assert Path(freeze['store']).resolve() == CANON.resolve()
        with closing(Store(CANON)) as s:
            result = ingest_public(s, freeze, read(OUT / args.summary))
        name = args.output
    else:
        freeze = read(OUT / 'p08-media-comparison-freeze.json')
        path = OUT / 'p08-evaluator-public-receipts/native-attempts-001/manifest.json'
        assert sha(path) == 'b521607e2cc815f91c3bad07e56aeb366734e19a262ca03a49acccddff6eeb80'
        manifest = read(path)
        run = manifest['attempts_ordered_by_actual_execution'][0]
        assert run['attempt_id'] == 'media-range-001' and run['status'] == 'failed_or_incomplete'
        assert manifest['media_infrastructure_failure']['browser_started'] is False
        assert sha(run['native_result']['path']) == run['native_result']['sha256']
        with closing(Store(CANON)) as s:
            cid = freeze['comparison_id']; spec, fref = SP.frozen(s, cid)
            assert not s.get('selection/outcomes/' + cid)
            public_ref = s.put_artifact(manifest)
            refs = []
            for case in spec['cases']:
                refs.append(SP.ingest(s, cid, {'comparison': cid, 'frozen_ref': fref,
                    'candidate': freeze['candidates']['range-http'], 'case_id': case['case_id'], 'attempt': 1,
                    'evaluator': spec['evaluator'], 'status': 'FAILED_INFRA', 'output_ref': freeze['outputs']['range-http'],
                    'check_refs': [], 'effort': None, 'detail': {'actual_attempt_id': 'media-range-001',
                    'public_run_manifest_ref': public_ref, 'reason': manifest['media_infrastructure_failure']['observed_error'],
                    'unattempted_alternative': 'bounded-blob remains unknown; no failed result invented'}}))
            result = {'decision': SP.decide(s, cid), 'reports': refs, 'shared_run_once': run}
            assert result['decision']['decision'] == 'INCONCLUSIVE'
        name = 'p08-media-v2-infrastructure-decision.json'
    with closing(SP.open_readonly(CANON)) as s:
        after = s.get('current_checkpoint')
    assert after == before['canonical_checkpoint'], 'canonical checkpoint changed'
    assert Path(name).name == name and name.startswith('p08-'), 'output must be an admitted report basename'
    record = {'result': result, 'canonical_checkpoint_before': before['canonical_checkpoint'],
        'canonical_checkpoint_after': after, 'helper_sha256': sha(__file__), 'at': time.time()}
    print(json.dumps({'receipt': save(name, record), 'command': args.command}))


if __name__ == '__main__':
    try:
        main()
    except BaseException as exc:
        save('p08-selection-closeout-failure-' + str(time.time_ns()) + '.json',
             {'error': repr(exc), 'at': time.time(), 'helper_sha256': sha(__file__)})
        raise
