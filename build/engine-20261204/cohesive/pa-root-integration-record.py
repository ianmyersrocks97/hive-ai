"""Record the additive integration without rewriting frozen evidence."""
import copy
import hashlib
import json
from pathlib import Path
import re
import time

from hive.executable_skills import ReadOnlyStore
from hive.storage import _alive, _start_token

ROOT = Path('C:/hive-work/cmp')
COH = ROOT / 'build/engine-20261204/cohesive'
WORK = Path('C:/hive-work/amendment-20261206-bde864c5')
CAN = Path('C:/hive-work/demo/c5d')
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
read = lambda p: json.loads(Path(p).read_text('utf-8-sig'))
canon = lambda x: json.dumps(x, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')


def hold():
    s = ReadOnlyStore(CAN)
    try:
        r = s.get('resources/disk/dk-bb2e4055a3ec')
        assert r['state'] == 'RESERVED' and r['pid'] == 21792
        assert _alive(r['pid']) and _start_token(r['pid']) == r['token'] == '134410452943140077'
        return r
    finally:
        s.close()


def write_new(path, value):
    hold()
    with Path(path).open('xb') as f:
        f.write(value if isinstance(value, bytes) else (json.dumps(value, indent=2, ensure_ascii=False) + '\n').encode('utf-8'))


hold()
stage_path = Path('C:/hive-work/p09-checks/pa-root-stage-1796603377839470600/receipt.json')
land_path = Path('C:/hive-work/p09-checks/pa-root-land-1796603531870009400/receipt.json')
smoke_path = Path('C:/hive-work/p09-checks/pa-root-status-1796603774838553800/receipt.json')
assert sha(stage_path) == '33166998435e5e6e9c5d47466fa5b9ff2d2a30c8cd225b92dad8180f782dca64'
assert sha(land_path) == 'ae115f981f0f3cb371ec0b6c37bbe8fa2810bbeb75e5f2198447ce149905f6f3'
assert sha(smoke_path) == '4552c20af15614c61ab23a43e393d75e40590c32407f756df01a0dd0f4b7c281'
stage, land, smoke = map(read, [stage_path, land_path, smoke_path])
assert stage['status'] == 'PASS_SCOPED_STAGE' and stage['guarded_stage_rollback']
assert land['test_counts'][0]['tests'] == '280' and land['test_counts'][0]['failures'] == '0'
assert land['child_imports']['closure_valid'] and land['calls'][-1]['label'] == 'readonly-smoke'
assert smoke['status'] == 'PASS_SCOPED_READONLY_SMOKE' and smoke['smoke']['unchanged']
parent_path = COH / 'p09-p12-final-source-manifest.json'
assert sha(parent_path) == '52bcd2669485337ccba164cbbf08f167c91045abbfb2e2141d2327bb41b6e015'
parent = read(parent_path)
assert len(parent['files']) == 466
for rel, item in parent['files'].items():
    assert sha(ROOT / rel) == item['sha256'], rel
files = copy.deepcopy(parent['files'])
for row in land['payload']:
    expected = land['landed_hash_overrides'].get(row['target'], row['sha256'])
    assert sha(ROOT / row['target']) == expected
    files[row['target']] = {'sha256': expected, 'bytes': (ROOT / row['target']).stat().st_size}
assert len(files) == 489
manifest = {'schema': 'pa-root-integrated-source-manifest-v1', 'at': time.time(), 'branch': parent['branch'],
            'head': parent['head'], 'historical_parent_manifest': str(parent_path), 'historical_parent_sha256': sha(parent_path),
            'unchanged_parent_files': 466, 'added_files': 23, 'count': len(files), 'files': files,
            'aggregate_sha256': hashlib.sha256(canon(files)).hexdigest(),
            'aggregate_method': 'SHA256 of UTF-8 sorted-key compact JSON files mapping; not an equivalence claim to older aggregate methods'}
manifest_path = COH / 'p09-pa-integrated-source-manifest.json'
write_new(manifest_path, manifest)
delivery_names = ['AMENDMENT_RECONCILIATION.md', 'RESEARCH_ADOPTION_REGISTRY.jsonl', 'LEARNING_EXPERIMENT_MANIFEST.json',
                  'LEARNING_COMPARISONS.md', 'INTEGRATED_AMENDMENT_RECEIPT.md', 'NEXT_ACTIONS.md',
                  'RESOURCE_CLOSURE.json', 'PATCH_HANDOFF.json', 'INTEGRATION_PROPOSAL.md', 'AGENT_RETURN.json',
                  'receipts/pa09/FOLLOWUP_REVIEW.json', 'receipts/x3/x3p-20261206T154448-d74962/receipt.json']
delivery = {name: sha(WORK / name) for name in delivery_names}
assert delivery['receipts/pa09/FOLLOWUP_REVIEW.json'] == 'd304ffea7ce4361502cc8e16ed407cdea5407d3901d83368c0549451b4ee53ae'
assert delivery['RESOURCE_CLOSURE.json'] == 'a306337847544030fa3cc6e2477929b5b62ab251919170ac82eba9719067e1d6'
assert delivery['receipts/x3/x3p-20261206T154448-d74962/receipt.json'] == 'd53e22b1ffde17f497019a1f354c643e0c104368258a14b77077db287b4dd84a'
registry = [json.loads(x) for x in (WORK / 'RESEARCH_ADOPTION_REGISTRY.jsonl').read_text('utf-8-sig').splitlines() if x.strip()]
agenda = sorted({x for row in registry for x in row['agenda_ids']})
assert len(agenda) == 38
protected = {str(p): sha(p) for p in [COH / 'p09-p12-capability-delta-final.json', COH / 'p10-obs-allowance-r1b-root-review.json',
              Path('C:/hive-work/p10-obs/run-004/receipt.json')]}
assert protected[str(COH / 'p09-p12-capability-delta-final.json')] == '830de04697bdf176a1293161f5bf3c27ce1002a1a2e6451c058cd421d657bcfc'
assert protected['C:\\hive-work\\p10-obs\\run-004\\receipt.json'] == '58f7f77290322abc08b9c03b517396444bc70b202092e4a3b9234263d6a13536'
bytecode_before = {x['path'].replace('\\', '/'): x['sha256'] for x in parent['bytecode_current']}
bytecode_now = {p.relative_to(ROOT).as_posix(): sha(p) for area in ['src', 'scripts', 'tests'] for p in (ROOT / area).rglob('*.pyc')}
assert bytecode_before == bytecode_now
own_rids = ['dk-51c25a764dd2', 'dk-4d4ca5a9adb3', 'dk-c59b4bd57541', 'dk-72dc42e480fe', 'dk-0d630f6a88b7']
pa_rids = ['dk-3c93d48a9a98', 'dk-ea2c5759ea15', 'dk-6bdbb300c9b1', 'dk-5f830f4c9a48', 'dk-4f0497ddfa4f']
s = ReadOnlyStore(CAN)
try:
    resources = {rid: s.get('resources/disk/' + rid) for rid in own_rids + pa_rids}
    assert all(r['state'] == 'RELEASED' for r in resources.values())
    assert all(not (_alive(r['pid']) and _start_token(r['pid']) == r['token']) for r in resources.values())
    controls = s.get('supervisor/control')
    assert controls['pause'] and controls['maintenance_hold'] and not controls['stop']
    assert s.get('current_checkpoint') is None
    assert s.db.execute("SELECT count(*) FROM kv WHERE key LIKE 'resources/lease/%' AND json_extract(value,'$.state') IN ('RESERVED','UNKNOWN')").fetchone()[0] == 0
finally:
    s.close()
evidence = {str(p): sha(p) for p in [stage_path, land_path, smoke_path]}
result = {'schema': 'pa-root-integrated-receipt-v1', 'at': time.time(), 'workstream': 'P09-P12-PA-20261206-bde864c5',
          'status': 'INTEGRATED_SCOPED_ENGINEERING', 'learning_status': 'OPEN_UNMEASURED',
          'target': str(ROOT), 'branch': parent['branch'], 'head': parent['head'], 'source_manifest': str(manifest_path),
          'source_manifest_sha256': sha(manifest_path), 'delivery_workspace': str(WORK), 'delivery_pins': delivery,
          'independent_review_scope': 'Frozen 12 runtime modules unchanged. Root corrected one test source-location line; all original assertions retained.',
          'portability_correction': land['portability_correction'], 'source_files_added': 12, 'test_files_added': 11,
          'parent_files_unchanged': 466, 'tested_source_count': 489, 'receipts': evidence,
          'stage': {'passed': 216, 'failed': 0, 'skip': 0, 'rollback': 'both source patches reversed after exact-byte check'},
          'landed': {'passed': 280, 'portable': 216, 'existing_affected': 64, 'failed': 0, 'skip': 0,
                     'imported_modules': len(land['child_imports']['imports']), 'tests': land['tested_files']},
          'canonical_smoke': smoke['smoke'], 'canonical_controls': controls, 'canonical_checkpoint': None,
          'candidate_evaluations': 0, 'learning_acceptance': False, 'model_calls': 0, 'runtime_activation': False,
          'supervisor_restarted': False, 'production_deployment': False,
          'registry_records': len(registry), 'agenda_ids': agenda, 'protected_baseline_pins': protected,
          'bytecode': {'scope': 'src/scripts/tests', 'files': len(bytecode_now), 'added': 0, 'removed': 0, 'changed': 0,
                       'historical_writers': 'remain unknown; this does not revise earlier campaign attribution'},
          'retained_attempts': [
              {'receipt': 'C:/hive-work/p09-checks/pa-root-stage-1796602970277174300/receipt.json', 'outcome': '215 passed, one nonportable test failed; import inventory also incomplete'},
              {'receipt': 'C:/hive-work/p09-checks/pa-root-stage-1796603198801793000/receipt.json', 'outcome': '216 passed; harness omitted six nested packages from before-hashes, so closure refused'},
              {'receipt': str(land_path), 'outcome': '280 passed; initial smoke harness required query_only from a mode=ro helper; later fresh smoke fixed the harness only'}],
          'resources': resources, 'root_hold_at_receipt': 'RESERVED; released only after final report/brain writes; canonical disk record is terminal authority',
          'independent_descendant_extinction': None, 'native_provider_usage': None, 'additional_paid_api_calls': 0,
          'logical_output_bytes_before_receipts': {str(p): read(p).get('logical_bytes_before_receipt') for p in [stage_path, land_path]},
          'allocated_growth': None, 'canonical_growth': None, 'remaining': read(WORK / 'AGENT_RETURN.json')['unresolved']}
result['remaining'][0] = 'No measured campaign candidate, learning acceptance or canonical promotion; shared source integration is now scoped PASS.'
result_path = COH / 'p09-pa-integrated-receipt.json'
write_new(result_path, result)
md = f'''# PA source integration — scoped engineering pass

The master integrated 12 runtime modules and 11 tests locally on `build/prototype` at `{parent['head']}`. All 466 prior source/config/script/test/pyproject files are byte-identical. The new 489-file manifest is `p09-pa-integrated-source-manifest.json` ({sha(manifest_path)}).

**Validation:** 216 portable tests passed in a clean stage, followed by exact guarded reversal of both patches. The landed tree passed **280 tests** (216 portable + 64 existing integration tests), with no failures or skips. A fresh query-only process read all seven canonical comparisons; learning/checkpoint/control state was unchanged. All seven correctly return `unverified: source_manifest_binding_missing`, with no learning claim. The existing supervisor stayed paused and held, without a restart or checkpoint change.

The frozen independent review covers the unchanged runtime modules. Root found and fixed one test portability defect: the authority scan now reads the imported module files rather than a workspace-only `overlay` directory. Its assertions are unchanged. The original delivered patch and test are retained, as are the failed first stage, root harness import-inventory refusal, and initial smoke-harness refusal. The historical 280-pass run receipt remains FAILED for its separate smoke step; the later smoke receipt completes the evidence instead of relabelling it.

Evidence:
- Clean stage: `{stage_path}` (SHA256 `{sha(stage_path)}`).
- Landed tests: `{land_path}` (SHA256 `{sha(land_path)}`).
- Corrected fresh smoke: `{smoke_path}` (SHA256 `{sha(smoke_path)}`).
- Full integration and closure readback: `p09-pa-integrated-receipt.json` (SHA256 `{sha(result_path)}`).
- Frozen independent review: `{WORK / 'receipts/pa09/FOLLOWUP_REVIEW.json'}`.

The six owner deliverables remain frozen in the amendment workspace. The registry retains 57 source records covering all **38 agenda IDs**. Twelve objectives, 48 capability rows and 15 principle dispositions retain their prior baseline. OBS run004 remains mechanically accepted and its useful source output remains rejected. The 1,779-test P12 result and clean source-layout stage remain historical evidence for their original bytes; they were not relabelled or broadly repeated.

| Package | Integrated scope | Still open |
|---|---|---|
| A0 | Parent pins and existing authority preserved | Recovery acceptance T-A0-01/02 |
| A1 | Record/preregistration, fixture and candidate-skill APIs | Physical incumbent, trusted registry wiring, measured B0–B3 and restart/reuse |
| A2 | Delta memory and collapse fixtures | Measured later-task learning and retention |
| A3 | Metadata/backend preflight | Physical binding, compatibility execution and G7 eligible data |
| A4 | Prediction/selector/mock-instrument fixtures | Curriculum, successive halving and measured yield |
| A5 | Receipt-qualified descendant lineage | Real descendants and L2 comparison |
| A6 | Research registry and query-only status reader | Production view wiring, hidden-result custody API and complete real bindings |

PA remains **OPEN/unmeasured**, with zero candidate evaluations. X3 v2 proves its five hostile fixture cases only; ledger-ordered commitments, strict output-flood containment, a trusted result interface and physical incumbent binding remain prerequisites. No hidden checker corpus or fixture Store was imported into c5d. A3/G7 and X4 real kill/rollback smoke remain open. Root's direct-child evidence includes kill-on-close containment; independent descendant enumeration and attributable allocation are unknown.

All five integration operation holds and all five PA holds are RELEASED, with recorded owners gone. The master hold is retained only through final handoff writes; the final canonical `resources/disk/dk-bb2e4055a3ec` record and `p09-pa-resource-closure.json` govern its subsequent closure. All 372 existing pyc files under src/scripts/tests are unchanged during this integration; historical writer attribution remains unknown.

Rollback is source-only: first check all 23 landed hashes against the new manifest, reverse `pa-root-portability.patch` with `--check`, then reverse the frozen `pa-additive.patch` with `--check`. Never reverse over changed later work. No canonical pointer rollback is needed for these inert additions. Next work follows the frozen `NEXT_ACTIONS.md`: custody and baseline prerequisites before any measured comparison.
'''
write_new(COH / 'p09-pa-integrated-receipt.md', md.encode('utf-8'))
ledger_path = COH / 'p09-work-ledger.json'
ledger_bytes = ledger_path.read_bytes()
ledger = json.loads(ledger_bytes.decode('utf-8-sig'))
protected_rows = {k: copy.deepcopy(ledger[k]) for k in ['objectives', 'principles', 'capability_dispositions']}
backup = COH / ('pa-integration-handoff-before-' + str(time.time_ns()))
hold(); backup.mkdir(exist_ok=False)
write_new(backup / ledger_path.name, ledger_bytes)
ws = ledger['amendment_workstreams']['P09-P12-PA-20261206-bde864c5']
ws.update(status='INTEGRATED_SCOPED_ENGINEERING_OPEN_UNMEASURED', source_integration=True,
          integration_receipt=result_path.name, integration_receipt_sha256=sha(result_path),
          source_manifest=manifest_path.name, source_manifest_sha256=sha(manifest_path),
          landed_tests=280, canonical_smoke_comparisons=7, candidate_evaluations=0,
          X3='PASS_SCOPED_NATIVE_HOSTILE_FIXTURE; campaign custody prerequisites remain open',
          PA07_corrections='Integrated research/status APIs; seven existing comparisons correctly unverified, canonical state unchanged',
          worker_holds='all released, owners gone', historical_final_source_manifest=ledger['final_source_manifest'])
ledger['state'] = 'EXISTING_CHECKPOINT_RECONCILED_WITH_ADDITIVE_PA_INTEGRATED'
ledger['updated_at'] = time.time()
ledger['final_source_manifest'] = {'path': str(manifest_path), 'sha256': sha(manifest_path), 'count': 489, 'historical_parent': str(parent_path)}
ledger['source_aggregate_sha256'] = manifest['aggregate_sha256']
assert protected_rows == {k: ledger[k] for k in protected_rows}
hold(); ledger_path.write_bytes((json.dumps(ledger, indent=2, ensure_ascii=False) + '\n').encode('utf-8'))
paths = [ROOT / 'build/engine-20261204' / n for n in ['ENGINE_BUILD_RESULT.md', 'HIVE_PRESSURE_TEST_RESULTS.md', 'HIVE_LEARNING_AND_MODEL_LIFECYCLE.md', 'HIVE_RESUME_HANDOFF.md']] + [COH / 'PROMPT_LEDGER.md']
pattern = re.compile(rb'(<!-- p09-current:start -->)(.*?)(<!-- p09-current:end -->)', re.S)
blocks = [pattern.search(p.read_bytes()).group(2) for p in paths]
assert len(set(blocks)) == 1
old = blocks[0].decode('utf-8')
cut = old.index("Ian's December6 unified HIVE/Pantheon directive")
new = old[:cut]
new = new.replace('No core source/config changed after the integrated freeze.', 'Those 466 existing files remain unchanged; the additive PA integration below has a separate 489-file manifest.')
new = new.replace('root reservation dk-bb2e4055a3ec remains live for ongoing writers.', 'root reservation dk-bb2e4055a3ec covers final handoff writes; its terminal canonical record governs release.')
new += '''Ian's December6 directive remains one workstream, P09-P12-PA-20261206-bde864c5. Owner implementation and independent review are frozen; the master integrated 23 new files (12 modules/11 tests), with all 466 prior files unchanged. One authority-scan test now binds the actual imported modules rather than the isolated workspace path; runtime modules retain their independent-review hashes. A clean stage passed216 portable tests and guarded patch reversal. The exact landed tree passed280 tests (216 portable +64 existing), with complete import bindings. A fresh query-only c5d smoke read all7 comparisons without changing learning/checkpoint/control state; all7 correctly remain unverified for missing source-manifest bindings. The supervisor stayed paused/held and was not restarted. No model, candidate evaluation, training, promotion or deployment ran.

PA is INTEGRATED_SCOPED_ENGINEERING but OPEN/unmeasured. Frozen X3 v2 proves five hostile fixture cases; ledger-ordered custody commitments, output-flood containment, physical incumbent binding, production registry/result adapters and later learning comparisons remain open. A3/G7, A4 curriculum/successive halving and X4 real kill/rollback remain unproved. All38 agenda IDs,12 objectives and48/15 dispositions remain. Six logical owner deliverables stay immutable in C:/hive-work/amendment-20261206-bde864c5. All PA and integration operation holds are released; master closure follows final handoff writes, with canonical state authoritative. See cohesive/p09-pa-integrated-receipt.md/.json, p09-pa-integrated-source-manifest.json and p09-pa-resource-closure.json. Preserve the original failed portability run, import-harness refusal and smoke-harness refusal; their later corrections do not relabel those receipts. No broad1779-test repeat or learning-effectiveness claim was made.

'''
updates = []
for p in paths:
    original = p.read_bytes(); match = pattern.search(original)
    write_new(backup / p.name, original)
    changed = original[:match.start(2)] + new.encode('utf-8') + original[match.end(2):]
    hold(); p.write_bytes(changed)
    newer = pattern.search(changed)
    assert original[:match.start(2)] == changed[:newer.start(2)] and original[match.end(2):] == changed[newer.end(2):]
    updates.append({'path': str(p), 'before': hashlib.sha256(original).hexdigest(), 'after': sha(p), 'outside_block_unchanged': True})
write_new(COH / 'p09-pa-handoff-update.json', {'backup': str(backup), 'reports': updates,
          'ledger_before_sha256': hashlib.sha256(ledger_bytes).hexdigest(), 'ledger_after_sha256': sha(ledger_path),
          'objectives_principles_dispositions_unchanged': True, 'result_sha256': sha(result_path)})
print(json.dumps({'receipt': str(result_path), 'sha256': sha(result_path), 'manifest_sha256': sha(manifest_path),
                  'aggregate': manifest['aggregate_sha256'], 'markdown_sha256': sha(COH / 'p09-pa-integrated-receipt.md'),
                  'ledger_sha256': sha(ledger_path), 'handoff_update_sha256': sha(COH / 'p09-pa-handoff-update.json')}))
