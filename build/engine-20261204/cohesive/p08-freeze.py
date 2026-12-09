"""Freeze two admitted P08 comparisons before any candidate outcome. No native execution."""
import hashlib
import importlib.util
import json
import time
from contextlib import closing
from pathlib import Path

from hive import selection_pipeline as SP
from hive.checkpoint_manager import Checkpoints
from hive.storage import Store

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
CANON = Path('C:/hive-work/demo/c5d')
APPS = Path('C:/hive-work/p08-apps')
AUTHOR = 'p08-coordinator-author'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def save(path, value):
    with Path(path).open('x', encoding='utf-8') as f:
        json.dump(value, f, indent=2)


def binding(name):
    path = OUT / ('p08-' + name + '-binding.json')
    b = read(path)
    if 'stage_root' in b:
        stage = Path(b['stage_root'])
        assert stage.resolve().is_relative_to(APPS.resolve())
        assert {p.relative_to(stage).as_posix(): sha(p) for p in stage.rglob('*') if p.is_file()} == b['files']
        assert sha(b['archive_path']) == b['archive_sha256']
    else:
        assert Path(b['module_path']).resolve().is_relative_to(APPS.resolve())
        assert sha(b['module_path']) == b['module_sha256']
    return path, b


def frozen_lane(store, lane, evaluator, public, methods, requirement, exposed, cases, predictions, conditions):
    exposed_ref = store.put_artifact(exposed)
    pred_ref = store.put_artifact(predictions)
    candidates, outputs, bindings, meta = {}, {}, {}, {}
    predecessor = None
    for name, lineage, preconditions, prediction in methods:
        path, b = binding(name)
        assert b['requirement_sha256'] == requirement['public_requirement_sha256']
        artifact = {'kind': 'p08-frozen-output-binding', 'binding': b,
                    'original_binding_sha256': sha(path), 'evidence_class': 'controlled_fixture'}
        if b.get('archive_sha256'):
            artifact['stage_zip_sha256'] = b['archive_sha256']
        output_ref = store.put_artifact(artifact)
        method_ref = store.put_artifact({'kind': 'p08-method', 'binding_ref': output_ref,
                                        'prediction_ref': pred_ref, 'method_lineage': lineage})
        candidate = SP.register_candidate(store, kind='artifact_method', requirement=requirement,
            candidate_ref=method_ref, output_refs=[output_ref], method_lineage=[lineage],
            source_refs=[exposed_ref], applicability={'preconditions': preconditions,
                'source_group': b['source_group'], 'classification': 'controlled_fixture'},
            predictions=[{'claim': p} for p in prediction], author=AUTHOR,
            predecessor=predecessor if lane == 'activation' else None)
        if lane == 'activation' and predecessor is None:
            predecessor = candidate
        candidates[name], outputs[name], bindings[path.name] = candidate, output_ref, sha(path)
        meta[name] = {'alias': b['candidate_id'], 'binding_file': {'path': str(path), 'sha256': sha(path)}}
    cases = [{**c, 'refs': [exposed_ref], 'hidden_refs': [public['private_cases_sha256']]} for c in cases]
    incumbent = candidates[methods[0][0]]
    cid = SP.freeze(store, requirement=requirement, candidates=list(candidates.values()), incumbent=incumbent,
        evaluator=evaluator, cases=cases, operating_conditions=conditions,
        retention={'holder': evaluator['identity'], 'case_ids': [c['case_id'] for c in cases if c['split'] == 'retention']},
        output_type='media' if lane == 'media' else 'code', author='p08-coordinator-comparison',
        evidence_class='controlled_fixture', retention_mode='same_source_mechanism', exposed_inputs=[exposed_ref])
    spec, ref = SP.frozen(store, cid)
    mapping = {'schema': 'p08-comparison-export-map-v1', 'comparison_id': cid,
               'comparison_spec': {'path': str(store.root / ref), 'sha256': Path(ref).stem},
               'evaluator_sha256': evaluator['sha256'], 'entries': []}
    for name, candidate in candidates.items():
        for case in cases:
            mapping['entries'].append({'candidate': candidate, 'candidate_alias': meta[name]['alias'],
                'case_id': case['case_id'], 'lane': lane, 'output_ref': outputs[name],
                'output_artifact': {'path': str(store.root / outputs[name]), 'sha256': Path(outputs[name]).stem},
                'binding_file': meta[name]['binding_file']})
    label = 'media' if lane == 'media' else 'fixture'
    map_path = OUT / ('p08-' + label + '-export-map.json')
    save(map_path, mapping)
    record = {'state': 'FROZEN_BEFORE_OUTCOMES', 'frozen_at': time.time(), 'store': str(store.root),
        'comparison_id': cid, 'comparison_ref': ref, 'candidates': candidates, 'outputs': outputs,
        'bindings': bindings, 'exposed_input_ref': exposed_ref, 'prediction_ref': pred_ref,
        'evaluator_sha256': evaluator['sha256'], 'evaluator_manifest_sha256': spec['evaluator']['manifest_sha256'],
        'mapping': {'path': str(map_path), 'sha256': sha(map_path)}, 'independent_dataset_holdout': False,
        'classification': 'controlled_fixture', 'source_group': exposed['source_group'], 'helper_sha256': sha(__file__)}
    save(OUT / ('p08-' + label + '-comparison-freeze.json'), record)
    return record


def main():
    assert not (OUT / 'p08-media-comparison-freeze.json').exists()
    assert not (OUT / 'p08-fixture-comparison-freeze.json').exists()
    rt_spec = importlib.util.spec_from_file_location('p08_controls', OUT / 'p08-runtime.py')
    controls = importlib.util.module_from_spec(rt_spec)
    rt_spec.loader.exec_module(controls)
    v1 = read(OUT / 'p08-evaluator-public.json')
    v2path = OUT / 'p08-evaluator-public-v2.json'
    v2 = read(v2path)
    assert sha(v2path) == 'b1dddf2819e4c0916a07e256275b4fec3e8edf0cc1baac6c9efb3e670fe65487'
    evaluator = {'identity': '/root/p08_independent_evaluator', 'version': 'p08-independent-v2',
                 'path': str(v2path), 'sha256': sha(v2path), 'dependencies': v2['dependency_pins']}
    assert len(evaluator['dependencies']) == 15
    for pin in evaluator['dependencies']:
        assert sha(pin['path']) == pin['sha256']  # hash private bytes without inspecting their contents
    native_paths = {
        'node': 'C:/Program Files/nodejs/node.exe',
        'chromium': 'C:/Users/ianmy/AppData/Local/ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-win64/chrome-headless-shell.exe',
        'ffmpeg': 'C:/Users/ianmy/AppData/Local/Microsoft/WinGet/Packages/Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe/ffmpeg-9.0-full_build/bin/ffmpeg.EXE',
        'ffprobe': 'C:/Users/ianmy/AppData/Local/Microsoft/WinGet/Packages/Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe/ffmpeg-9.0-full_build/bin/ffprobe.EXE'}
    conditions = {'native_binaries': {k: {'path': p, 'sha256': sha(p)} for k, p in native_paths.items()},
        'local_only': True, 'model_calls_planned': 0, 'native_usage': None,
        'matched': 'same installed machine/browser/clip/UI and checks; method-specific server profile explicit',
        'holdouts': 'one source component; independent evaluator/parameter cases, no independent dataset claim',
        'selection_rule': 'both pass under declared profiles => inconclusive; one-run timings never select'}
    with closing(Store(CANON)) as s:
        proof = controls.checked(s)
        assert proof['control']['pause'], 'supervisor must remain held'
        save(OUT / ('p08-freeze-preflight-' + str(time.time_ns()) + '.json'), proof)
        a = binding('range-http')[1]
        b = binding('bounded-blob')[1]
        assert a['source_clip_sha256'] == b['source_clip_sha256'] and a['recipe_sha256'] == b['recipe_sha256']
        media_public = {'private_cases_sha256': next(x['sha256'] for x in v1['frozen_files'] if Path(x['path']).name == 'cases.json')}
        media = frozen_lane(s, 'media', evaluator, media_public,
            [('range-http', 'p07-range-server-to-p08-v1', ['owned range-aware loopback host', 'clip <=8MiB'], ['valid206 ranges and nonempty browser seekability']),
             ('bounded-blob', 'p08-bounded-stream-fetch-blob-v1', ['complete clip <=8MiB', 'fetch streaming and Blob supported'], ['basic no-range host works after full fetch', 'oversize response refuses'])],
            {'id': 'p08-small-local-seekable-review-v1', 'revision': 1, 'public_requirement_sha256': v1['requirements_sha256']},
            {'kind': 'exposed_task_input', 'source_group': a['source_group'], 'group_aliases': ['p08-generated-cue-review-1'],
             'clip_sha256': a['source_clip_sha256'], 'recipe_sha256': a['recipe_sha256'],
             'public_requirement_sha256': v1['requirements_sha256'], 'known_shared_by_all_candidates_and_cases': True},
            [{'case_id': 'P08-RD-01', 'group': a['source_group'], 'split': 'evaluation'},
             {'case_id': 'P08-RM-01', 'group': a['source_group'], 'split': 'retention'}],
            read(OUT / 'p08-method-predictions.json'), conditions)
    fixture_root = APPS / 'activation-fixture/store'
    assert not (fixture_root / 'hive.sqlite3').exists(), 'fresh isolated fixture Store required'
    with closing(Store(fixture_root)) as s:
        Checkpoints(s).mark_fixture('P08 controlled wrong-majority and compatible activation/revert; never natural training')
        public = read(OUT / 'p08-evaluator-private/activation-public.json')  # explicitly public, no private cases
        fixture = frozen_lane(s, 'activation', evaluator, public,
            [('ignored_range', 'p08-deliberate-range-ignoring-incumbent-v1', ['isolated controlled fixture'], ['fails nontrivial valid and malformed ranges despite repeated claims']),
             ('checked_range', 'p08-single-range-parser-authored-v1', ['single bytes range, positive representation size'], ['whole-module checks satisfy valid and invalid inputs'])],
            {'id': 'p08-inclusive-http-range-fixture', 'revision': 1, 'public_requirement_sha256': public['requirements_sha256']},
            {'kind': 'exposed_task_input', 'source_group': 'p08-range-parser-controlled-v1',
             'group_aliases': ['p08-http-range-controlled-fixture'], 'public_requirement_sha256': public['requirements_sha256'],
             'public_api': public['requirements']['api'], 'known_shared_by_all_candidates_and_cases': True},
            [{'case_id': c['case_id'], 'group': c['source_group'], 'split': c['split']} for c in public['assigned_cases']],
            read(OUT / 'p08-fixture-predictions.json'), {'python': 'Python311 -B -X utf8', 'native_model_usage': None,
                'controlled_wrong_majority': 'five unsupported correlated author claims, one origin; runtime checks decide'})
    print(json.dumps({'media': media['comparison_id'], 'fixture': fixture['comparison_id'], 'state': 'FROZEN_BEFORE_OUTCOMES'}))


if __name__ == '__main__':
    try:
        main()
    except BaseException as exc:
        save(OUT / ('p08-freeze-failure-' + str(time.time_ns()) + '.json'),
             {'error': repr(exc), 'helper_sha256': sha(__file__), 'at': time.time(), 'native_execution': False})
        raise
