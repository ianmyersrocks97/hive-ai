"""Import independently frozen P09 receipts into the existing comparison pipeline."""
import copy
import hashlib
import json
import time
from contextlib import closing
from pathlib import Path

from hive import selection_pipeline as SP
from hive.storage import Store, _start_token

OUT = Path(__file__).resolve().parent
ROOT = Path('C:/hive-work/demo/c5d')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def save(name, value):
    with (OUT / name).open('x', encoding='utf-8') as f:
        json.dump(value, f, indent=2)


def main():
    freeze = read(OUT / 'p09-media-freeze.json')
    descriptor_path = OUT / 'p09-evaluator-public-v1.json'
    assert sha(descriptor_path) == freeze['descriptor']['sha256']
    descriptor = read(descriptor_path)
    mapping = read(OUT / 'p09-media-export-map.json')
    assert sha(OUT / 'p09-media-export-map.json') == freeze['mapping']['sha256']
    export_path = OUT / 'p09-evaluator-public-receipts/p09-media-001/export-summary.json'
    export = read(export_path)
    assert export['status'] == 'complete' and not export['errors']
    assert export['evaluator_sha256'] == freeze['descriptor']['sha256']
    assert export['mapping_sha256'] == freeze['mapping']['sha256']
    expected = {(e['candidate'], e['case_id']): e for e in mapping['entries']}
    assert len(expected) == len(export['receipts']) == 4
    ev = dict(identity='/root/p09_independent_media_evaluator', version='p09-independent-media-v1',
              path=str(descriptor_path), sha256=sha(descriptor_path), dependencies=descriptor['frozen_dependencies'])
    with closing(Store(ROOT)) as s:
        hold = s.get('resources/disk/dk-bb2e4055a3ec')
        assert hold['state'] == 'RESERVED' and _start_token(hold['pid']) == hold['token']
        assert s.get('supervisor/control')['pause']
        before = s.get('current_checkpoint')
        prior, _ = SP.frozen(s, mapping['origin_comparison']['id'])
        conditions = copy.deepcopy(prior['operating_conditions'])
        conditions.update(prior_comparison=mapping['origin_comparison']['id'],
                          evaluator_precommit=freeze, evaluator_change=descriptor['semantic_delta'],
                          registration_timing='canonical metadata import after independently frozen execution; precommit precedes both outcomes')
        retention = dict(prior['retention'], holder=ev['identity'])
        cid = SP.freeze(s, requirement=prior['requirement'], candidates=prior['candidates'],
                        incumbent=prior['incumbent'], evaluator=ev, cases=prior['cases'],
                        operating_conditions=conditions, retention=retention, output_type=prior['output_type'],
                        author='p09-coordinator-integration', evidence_class='controlled_fixture',
                        min_groups=prior['min_groups'], retention_mode='same_source_mechanism',
                        exposed_inputs=prior['exposed_task_inputs'])
        spec, fref = SP.frozen(s, cid)
        assert spec['evaluator']['manifest_sha256'] == export['evaluator_manifest_sha256']
        assert not s.get('selection/outcomes/' + cid)
        save('p09-media-comparison-registration.json', dict(comparison_id=cid, comparison_ref=fref,
             registered_at=time.time(), precommitted_at=freeze['frozen_at'],
             precommit_sha256=sha(OUT / 'p09-media-freeze.json'), mapping_sha256=export['mapping_sha256'],
             evaluator_manifest_sha256=spec['evaluator']['manifest_sha256'],
             registration_after_outcomes=True, helper_sha256=sha(__file__)))
        reports = []
        seen = set()
        for entry in export['receipts']:
            assert sha(entry['path']) == entry['sha256']
            receipt = read(entry['path'])
            key = (receipt['candidate'], receipt['case_id'])
            assert key in expected and key not in seen
            seen.add(key)
            assert receipt['output_ref'] == expected[key]['output_ref']
            assert receipt['output_sha256'] == Path(receipt['output_ref']).stem
            assert receipt['evaluator_sha256'] == ev['sha256']
            assert receipt['evaluator_manifest_sha256'] == spec['evaluator']['manifest_sha256']
            assert receipt['mapping_sha256'] == export['mapping_sha256']
            assert receipt['scope'] == 'whole_result' and receipt['status'] == 'COMPLETED'
            assert receipt['classification'] == 'controlled_fixture'
            assert receipt['verdict'] in ('PASS', 'FAIL')
            # Hash opaque private receipt bytes only; do not open the evaluator's answers.
            assert sha(receipt['run_receipt']['path']) == receipt['run_receipt']['sha256']
            rr = s.put_artifact(receipt)
            check = SP.make_check(s, comparison=cid, candidate=key[0], case_id=key[1],
                output_ref=receipt['output_ref'], evaluator_sha256=ev['sha256'], checker=ev['identity'],
                independence_key='assigned-p09-media-evaluator', scope='whole_result', output_type='media',
                verdict=receipt['verdict'], receipt_refs=[rr])
            reports.append(SP.ingest(s, cid, dict(comparison=cid, frozen_ref=fref, candidate=key[0],
                case_id=key[1], attempt=1, evaluator=spec['evaluator'], status='COMPLETED',
                output_ref=receipt['output_ref'], check_refs=[check], effort=None,
                detail={'public_receipt_ref': rr, 'actual_attempt_id': receipt['attempt_id'],
                        'effort_scope': 'Full run shared across cases; preparation-only legacy field is not end-to-end time.'})))
        supplemental = []
        for entry in export['supplemental_receipts']:
            assert sha(entry['path']) == entry['sha256']
            supplemental.append(s.put_artifact(read(entry['path'])))
        decision = SP.decide(s, cid)
        assert decision['decision'] == 'INCONCLUSIVE'
        assert s.get('current_checkpoint') == before
        save('p09-media-decision.json', dict(at=time.time(), comparison=cid, reports=reports,
             supplemental_receipts=supplemental, decision=decision, promoted=False,
             canonical_checkpoint_before=before, canonical_checkpoint_after=s.get('current_checkpoint'),
             export_sha256=sha(export_path), helper_sha256=sha(__file__),
             limitations=['One clip/source family; same-source retention', 'No method winner or performance advantage']))
        print(json.dumps({'comparison': cid, 'decision': decision, 'reports': len(reports), 'promoted': False}))


if __name__ == '__main__':
    try:
        main()
    except BaseException as exc:
        save('p09-media-integration-failure-' + str(time.time_ns()) + '.json',
             {'at': time.time(), 'error': repr(exc), 'helper_sha256': sha(__file__)})
        raise
