"""New immutable media comparison after the retained v3 SDK failure; metadata only."""
import argparse
import copy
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


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def save(name, value):
    with (OUT / name).open('x', encoding='utf-8') as f:
        json.dump(value, f, indent=2)


def validate_retained_inputs(prior, old, descriptor, mapping, store_root):
    norm = lambda p: str(Path(p).resolve()).casefold()
    old_pins = {norm(p['path']): (p['role'], p['sha256']) for p in prior['evaluator']['dependencies']}
    new_pins = {norm(p['path']): (p['role'], p['sha256']) for p in descriptor['dependency_pins']}
    assert all(new_pins.get(p) == value for p, value in old_pins.items()), 'all original evaluator pins must be retained unchanged'
    assert {p: v for p, v in new_pins.items() if v[0] == 'case'} == {p: v for p, v in old_pins.items() if v[0] == 'case'}, 'private case lineage changed'
    requirement = prior['requirement']['public_requirement_sha256']
    assert descriptor['requirements_sha256'] == requirement
    assert new_pins[norm(descriptor['requirements_path'])] == ('data', requirement)
    assert {c['case_id'] for c in descriptor['assigned_cases'] if c['case_id'] != 'P08-CAP-01'} == {c['case_id'] for c in prior['cases']}
    assert mapping['comparison_id'] == old['comparison_id']
    assert mapping['comparison_spec'] == {'path': str(store_root / old['comparison_ref']), 'sha256': Path(old['comparison_ref']).stem}
    assert mapping['evaluator_sha256'] == prior['evaluator']['sha256']
    expected = {(candidate, c['case_id']) for candidate in prior['candidates'] for c in prior['cases']}
    assert len(mapping['entries']) == len(expected)
    assert {(x['candidate'], x['case_id']) for x in mapping['entries']} == expected
    outputs = {old['candidates'][name]: value for name, value in old['outputs'].items()}
    for entry in mapping['entries']:
        output = outputs[entry['candidate']]
        assert entry['lane'] == 'media' and entry['output_ref'] == output
        assert entry['output_artifact'] == {'path': str(store_root / output), 'sha256': Path(output).stem}
        assert sha(store_root / output) == Path(output).stem
        pin = entry['binding_file']; name = Path(pin['path']).name
        assert norm(pin['path']) == norm(OUT / name)
        assert pin['sha256'] == old['bindings'][name] == sha(pin['path'])
        assert read(pin['path'])['candidate_id'] == entry['candidate_alias']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--evaluator-sha256', required=True)
    args = ap.parse_args()
    assert not (OUT / 'p08-media-v4-comparison-freeze.json').exists()
    assert not (OUT / 'p08-media-v4-export-map.json').exists()
    path = OUT / 'p08-evaluator-public-v4.json'
    assert sha(path) == args.evaluator_sha256
    descriptor = read(path)
    for pin in descriptor['dependency_pins']:
        assert sha(pin['path']) == pin['sha256']  # hash private bytes only
    ev = {'identity': '/root/p08_independent_evaluator', 'version': 'p08-independent-media-v4',
        'path': str(path), 'sha256': sha(path), 'dependencies': descriptor['dependency_pins']}
    old = read(OUT / 'p08-media-v3-comparison-freeze.json')
    proof = read(OUT / 'p08-media-v3-infrastructure-decision.json')
    assert proof['result']['decision']['comparison'] == old['comparison_id']
    assert proof['result']['decision']['decision'] == 'INCONCLUSIVE'
    spec = importlib.util.spec_from_file_location('p08_controls', OUT / 'p08-runtime.py')
    controls = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(controls)
    with closing(Store(CANON)) as s:
        preflight = controls.checked(s)
        assert preflight['control']['pause']
        save('p08-media-v4-preflight.json', preflight)
        prior, _ = SP.frozen(s, old['comparison_id'])
        assert sha(OUT / 'p08-media-v3-export-map.json') == old['mapping']['sha256'], 'original map changed'
        mapping = read(OUT / 'p08-media-v3-export-map.json')
        validate_retained_inputs(prior, old, descriptor, mapping, s.root)
        conditions = copy.deepcopy(prior['operating_conditions'])
        for pin in conditions['native_binaries'].values():
            assert sha(pin['path']) == pin['sha256']
        conditions['prior_comparison'] = old['comparison_id']
        conditions['retained_prior_outcome'] = {'path': str(OUT / 'p08-media-v3-infrastructure-decision.json'),
            'sha256': sha(OUT / 'p08-media-v3-infrastructure-decision.json')}
        conditions['evaluator_change'] = 'Versioned installed browser SDK compatibility repair; same candidate outputs and private case lineage. Prior failed infrastructure attempts retained.'
        cid = SP.freeze(s, requirement=prior['requirement'], candidates=prior['candidates'],
            incumbent=prior['incumbent'], evaluator=ev, cases=prior['cases'], operating_conditions=conditions,
            retention=prior['retention'], output_type=prior['output_type'], author=prior['author'],
            evidence_class=prior['evidence_class'], min_groups=prior['min_groups'],
            retention_mode=prior['retention_mode'], exposed_inputs=prior['exposed_task_inputs'])
        current, ref = SP.frozen(s, cid)
        assert cid != old['comparison_id'] and not s.get('selection/outcomes/' + cid)
        mapping.update(comparison_id=cid, comparison_spec={'path': str(s.root / ref), 'sha256': Path(ref).stem},
            evaluator_sha256=ev['sha256'])
        save('p08-media-v4-export-map.json', mapping)
        record = {**old, 'comparison_id': cid, 'comparison_ref': ref, 'frozen_at': time.time(),
            'state': 'FROZEN_BEFORE_V4_OUTCOMES', 'prior_comparison': old['comparison_id'],
            'evaluator_sha256': ev['sha256'], 'evaluator_manifest_sha256': current['evaluator']['manifest_sha256'],
            'mapping': {'path': str(OUT / 'p08-media-v4-export-map.json'), 'sha256': sha(OUT / 'p08-media-v4-export-map.json')},
            'helper_sha256': sha(__file__), 'candidate_outputs_unchanged': True}
        save('p08-media-v4-comparison-freeze.json', record)
    print(json.dumps(record))


if __name__ == '__main__':
    try:
        main()
    except BaseException as exc:
        save('p08-media-v4-freeze-failure-' + str(time.time_ns()) + '.json',
            {'error': repr(exc), 'at': time.time(), 'helper_sha256': sha(__file__)})
        raise
