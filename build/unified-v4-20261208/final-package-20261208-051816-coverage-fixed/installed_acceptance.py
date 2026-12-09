"""Real installed subprocess acceptance, public synthetic fixtures only.

Adapted from final-package-20261208-1325/installed_acceptance.py (the 42-process happy path) plus a
coverage smoke and stronger idempotence/byte checks. Run with the fresh venv Python OUTSIDE the checkout;
no source import path, no mock, no network, no service, no model. Optional read-only public inventory:
set HIVE_COVERAGE_INVENTORY to an explicit JSON file (never created or modified here).
"""
import copy
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import traceback

OUT = Path(__file__).resolve().parent
BUILD = json.loads((OUT / 'build-result.json').read_text())
VENV = Path(BUILD['venv'])
ROOT = Path('C:/hive-work/cmp')
assert Path(sys.executable).resolve() == Path(BUILD['python']).resolve()
import hive
from hive.resources import config_path
from hive import pantheon_operators as PO, pantheon_catalog as C
assert Path(hive.__file__).resolve().is_relative_to(VENV / 'Lib/site-packages')
# sys.path[0] is this script's own owned directory (only the two harness scripts + JSON/logs, no importable package); everything else must be outside the checkout.
assert not any(p and Path(p).resolve() != OUT and Path(p).resolve().is_relative_to(ROOT) for p in sys.path), sys.path
assert not [f.name for f in OUT.glob('*.py') if f.name not in ('build_and_install.py', 'installed_acceptance.py')], 'unexpected importable module beside the harness'
ENV = dict(os.environ, HIVE_RESOURCE_FIXTURE='1', HIVE_RUNTIME_PROFILE='development',
           PYTHONDONTWRITEBYTECODE='1', PYTHONIOENCODING='utf-8')
ENV.pop('PYTHONPATH', None)
WORK = VENV.parent / 'installed-acceptance'
assert not WORK.exists(), 'fresh acceptance work area expected'
WORK.mkdir()
CWD = WORK / 'hostile-cwd'
CWD.mkdir()
(CWD / 'configs').mkdir()
for name in ['slots.yaml', 'pantheon-capabilities.yaml', 'pantheon-verifiers.yaml', 'pantheon-model-catalog.json', 'agent_context_policy.yaml', 'capability_types.json']:
    (CWD / 'configs' / name).write_text('HOSTILE_UNRELATED_INVALID_CONFIG', encoding='utf-8')
(CWD / 'configs/theme-packs').mkdir()
(CWD / 'configs/theme-packs/starship.yaml').write_text('HOSTILE_UNRELATED_INVALID_PACK', encoding='utf-8')
assert not CWD.is_relative_to(ROOT)
LOG = OUT / 'acceptance-commands'
LOG.mkdir(exist_ok=True)
CALLS = []
CHECKS = []
VERIFY_EVENT = 'pantheon.verification.issued'
DETACH = r'''
import copy, json
from hive import pantheon_coverage as K, pantheon_operators as O
registry_before = copy.deepcopy(O.list_tools())
report = K.reconcile()
def mutate(x):
    if isinstance(x, dict):
        for k in list(x):
            mutate(x[k])
        x["__m"] = 1
    elif isinstance(x, list):
        for y in list(x):
            mutate(y)
        x.append("__m")
mutate(report)
print(json.dumps({"registry_unchanged": O.list_tools() == registry_before,
                  "second_report_unchanged": "__m" not in json.dumps(K.reconcile())}))
'''


def dump(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding='utf-8')
    return path


def _exec(command, rc):
    p = subprocess.run(command, cwd=CWD, env=ENV, capture_output=True, text=True, encoding='utf-8', timeout=180)
    n = len(CALLS) + 1
    item = dict(index=n, argv=command, cwd=str(CWD), returncode=p.returncode, expected=rc)
    CALLS.append(item)
    dump(LOG / f'{n:03d}.json', dict(item, stdout=p.stdout, stderr=p.stderr))
    dump(OUT / 'commands.json', CALLS)
    assert p.returncode == rc, (n, command, p.returncode, p.stdout[-3000:], p.stderr[-3000:])
    return json.loads(p.stdout) if rc == 0 else json.loads(p.stderr)


def cli(store, *args, standalone=False, rc=0):
    command = [sys.executable, '-B', '-m', 'hive.pantheon_trials' if standalone else 'hive', '--store', str(store)]
    command += list(map(str, args)) if standalone else ['pantheon', *map(str, args)]
    return _exec(command, rc)


def coverage_module(*args, rc=0):
    """Standalone installed module entry point; takes no --store."""
    return _exec([sys.executable, '-B', '-m', 'hive.pantheon_coverage', *map(str, args)], rc)


def checked(name, details):
    CHECKS.append(dict(check=name, details=details))
    dump(OUT / 'acceptance-progress.json', CHECKS)
    print('PASS ' + name, flush=True)


def tree(root):
    return {p.relative_to(root).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest()) for p in sorted(root.rglob('*')) if p.is_file()}


def ro(root):
    return sqlite3.connect((root / 'hive.sqlite3').as_uri() + '?mode=ro&immutable=1', uri=True)


def kv(root):
    db = ro(root)
    try:
        return {k: json.loads(v) for k, v in db.execute('SELECT key,value FROM kv')}
    finally:
        db.close()


def counts(root):
    rows = kv(root)
    return {prefix: sum(k.startswith(prefix) for k in rows) for prefix in ['pantheon/verdict/', 'pantheon/policy/', 'invocation/']}


def issue_events(root, job):
    db = ro(root)
    try:
        # S05 issue events are owner events keyed by the verdict key (pantheon/verdict/<id>), not by the job id (attempt 2 learned this).
        return db.execute("SELECT COUNT(*) FROM events WHERE job_id LIKE 'pantheon/verdict/%' AND state=?", (VERIFY_EVENT,)).fetchone()[0]
    finally:
        db.close()


def sidecars(root):
    return sorted(p.name for p in root.iterdir() if p.name.endswith(('-wal', '-shm', '-journal')))


def source_check():
    before = json.loads((OUT / 'source-before.json').read_text())
    after = {rel: hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() for rel in before}
    dump(OUT / 'source-after.json', after)
    assert before == after, 'Source changed; wheel stale'


def run():
    missing = WORK / 'never-created'
    registry = cli(missing, 'registry')
    assert registry['counts'] == {'position': 21, 'place': 14, 'domain': 9}, registry['counts']
    interface = cli(missing, 'interface', '--edition', 'edition.genie', '--level', 'simple', '--pack', 'starship')
    assert len(interface['controls']) == 7
    guide = cli(missing, 'guide', '--edition', 'edition.genie', '--level', 'simple', '--pack', 'starship')
    assert len(guide['tutorial']['acts']) == 12 and len(guide['controls']) == 7 and guide['progress']['completed'] is False
    inventory = cli(missing, 'verifier', 'list')
    assert len(inventory['verifiers']) == 3 and all(v['status'] == 'active' for v in inventory['verifiers'])
    for v in inventory['verifiers']:
        assert cli(missing, 'verifier', 'describe', v['id'])['id'] == v['id']
    supported = cli(missing, 'supported')
    assert len([k for k in supported['executable']['tools'] if k.startswith('pantheon.')]) == 6
    assert not missing.exists()
    checked('packaged registry, interface, guide, verifier inventory from hostile unrelated cwd',
            dict(counts=registry['counts'], acts=12, controls=7, verifiers=3, no_store_created=True))

    catalog = cli(missing, 'catalog', 'list')
    packaged = json.loads(config_path('pantheon-model-catalog.json').read_text(encoding='utf-8'))
    assert catalog['count'] == 338 and len(packaged['conflicts']) == 1
    hints = Counter(m['evidence_status'] for m in catalog['models'])
    assert hints == {'primary listing checked; weights not tested': 120, 'candidate; source/size needs recheck': 218}, hints
    assert all(m['installation'] == 'not_observed' and not C.evaluate_fit(m)['eligible'] for m in catalog['models'])
    assert cli(missing, 'catalog', 'query', '--require-license', 'MIT')['count'] == 0
    assert not missing.exists()
    checked('catalog metadata remains unobserved and ineligible', dict(models=338, conflicts=1, evidence_hints=dict(hints), eligible=0))

    # ---- six operators: submit / duplicate / halt+STOP / refused run / resume / 3-step checkpoint / complete / replay ----
    example = config_path('pantheon-operator-example')
    task = json.loads((example / 'task.json').read_text(encoding='utf-8'))
    recipe = json.loads((example / 'recipe.json').read_text(encoding='utf-8'))
    order = json.loads((example / 'order.json').read_text(encoding='utf-8'))
    metas = {t['tool_id']: t for t in PO.list_tools()}
    tools = ['pantheon.arith', 'pantheon.pyast', 'pantheon.lexrank', 'pantheon.fields', 'pantheon.contradict', 'pantheon.docparse']
    ids = {'pantheon.arith': 'arith-ord-2', 'pantheon.pyast': 'pyast-ord-1', 'pantheon.lexrank': 'lex-ord-1', 'pantheon.fields': 'fields-ord-1', 'pantheon.contradict': 'contra-ord-1', 'pantheon.docparse': 'doc-ord-1'}
    task['task_id'] = 'hive:task:installed-six-operators'
    task['budget']['attempts'] = 6
    task['capability_ids'] = [metas[t]['capability'] for t in tools]
    task['acceptance']['checks'] = []
    recipe['nodes'] = []
    order['steps'] = []
    inputs = WORK / 'six-inputs'
    inputs.mkdir(exist_ok=True)
    order['input'] = str(inputs)
    for n, tool in enumerate(tools, 1):
        fixture = json.loads((config_path('pantheon-fixtures') / (tool + '.json')).read_text(encoding='utf-8'))
        case = next(c for c in fixture['cases'] if c['id'] == ids[tool])
        payload = copy.deepcopy(case['input'])
        reference = copy.deepcopy(case['expected'])
        compare = case.get('compare', fixture['compare_default'])
        if tool == 'pantheon.lexrank':
            payload['method'] = 'tokenized_bm25'
            # This rank list comes solely from the packaged hand-written fixture, never producer/checker execution.
            ranks = reference['arms']['tokenized_bm25']['ranked_ids']
            reference = {'status': 'ok', 'result': {'method': 'tokenized_bm25', 'ranking': [{'id': r, 'rank': i + 1} for i, r in enumerate(ranks)]}}
            compare = 'subset'
        dump(inputs / f'step-{n}.input.json', payload)
        meta = metas[tool]
        recipe['nodes'].append(dict(id=f'n{n}', operator=meta['operator'], operator_kind=meta['operator_kind'], inputs={'input': meta['operator_input_schema']},
                                    outputs={'result': meta['operator_output_schema']}, settings={'work_order_step': n}))
        order['steps'].append(dict(capability=tool, attempts=1, args={'input': f'step-{n}.input.json'}))
        task['acceptance']['checks'].append(dict(step=n, output='envelope.json', verifier=recipe['verifier'],
                                                 acceptance=dict(kind='operator-envelope-reference', tool_id=tool, compare=compare),
                                                 reference=reference, reference_kind='synthetic_fixture'))
    docs = WORK / 'six-documents'
    paths = [dump(docs / (name + '.json'), doc) for name, doc in [('task', task), ('recipe', recipe), ('order', order)]]
    flags = ['--task', paths[0], '--recipe', paths[1], '--order', paths[2]]
    store = WORK / 'six-store'
    assert cli(store, 'validate', *flags)['support']['executable']
    submitted = cli(store, 'submit', *flags, '--intent-id', 'installed-six-1')
    jid = submitted['job_id']
    duplicate = cli(store, 'submit', *flags, '--intent-id', 'installed-six-1')
    assert duplicate['job_id'] == jid and duplicate['duplicate']
    pre = cli(store, 'inspect', jid)
    assert not pre['markers']['issued'] and all(not e['gate']['ready'] for e in pre['effects'])
    cli(store, 'halt', jid, '--reason', 'restart acceptance', '--intent-id', 'hold-installed', '--stop')
    assert (store / 'STOP').exists()
    halted = cli(store, 'run', jid)
    assert not halted['run']['attempted']
    cli(store, 'status', jid)
    cli(store, 'resume', jid, '--pause-intent', 'hold-installed', '--clear-stop')
    assert not (store / 'STOP').exists()
    partial = cli(store, 'run', jid, '--max-steps', '3')
    assert sum(s['state'] == 'ACCEPTED' for s in partial['steps']) == 3
    partial_outputs = {p: entry for p, entry in tree(store).items() if p.startswith('output/')}
    ran = cli(store, 'run', jid)
    assert ran['canonical']['state'] == 'VERIFIED' and not ran['problems'] and not ran['run']['verification_errors'], ran
    assert ran['markers']['issued'] == ['OBS', 'VER'] and ran['acceptance']['verified'] and ran['acceptance']['met']
    assert [c['outcome'] for c in ran['verification']['checks']] == ['accepted'] * 6
    assert all(s['state'] == 'ACCEPTED' and s['verified_on_disk'] and s['observation_ok'] for s in ran['steps'])
    assert all(e['gate']['ready'] and e['gate']['policy_receipt'] for e in ran['effects'])
    assert ran['qualification']['status'] == 'UNKNOWN' and ran['result']['recorded']
    assert ran['costs']['model_calls'] == 0 and ran['costs']['spend'] == 0 and ran['costs']['input_tokens'] is None
    assert all(tree(store)[p] == entry for p, entry in partial_outputs.items())
    # checkpoint idempotence: exactly six authenticated S05 verdict rows, six S08 policy receipts and six issue events (not 3+6)
    done_counts = counts(store)
    assert done_counts['pantheon/verdict/'] == 6 and done_counts['pantheon/policy/'] == 6, done_counts
    assert issue_events(store, jid) == 6, issue_events(store, jid)
    before = tree(store)
    side_before = sidecars(store)
    cli(store, 'inspect', jid, '--canonical')
    cli(store, 'status', jid)
    cli(store, 'list')
    cli(store, 'verifier', 'status')
    cli(store, 'guide', '--job', jid)
    assert before == tree(store), 'query-only CLI changed Store bytes/sizes/mtimes or added files'
    assert side_before == sidecars(store), 'query-only CLI created or removed SQLite sidecars'
    before_counts = counts(store)
    usage = (store / 'workorder-usage.jsonl').read_bytes()
    outputs = {p: e for p, e in tree(store).items() if p.startswith('output/')}
    for _ in range(2):
        replay = cli(store, 'run', jid)
        assert not replay['run']['attempted'] and replay['result']['same'] and not replay['result']['recorded']
    assert counts(store) == before_counts and (store / 'workorder-usage.jsonl').read_bytes() == usage
    assert issue_events(store, jid) == 6
    assert outputs == {p: e for p, e in tree(store).items() if p.startswith('output/')}
    checked('six installed operators submit/halt/resume/checkpoint/run/inspect/replay with S05 and S08',
            dict(store=str(store), job=jid, tools=tools, markers=ran['markers']['issued'], counts=before_counts, issue_events=6,
                 query_store_bytes_unchanged=True, no_new_sidecars=True, zero_model_calls_declared=True, qualification='UNKNOWN'))

    wrong_task = copy.deepcopy(task)
    wrong_recipe = copy.deepcopy(recipe)
    wrong_order = copy.deepcopy(order)
    wrong_task['task_id'] = 'hive:task:installed-wrong-reference'
    wrong_task['capability_ids'] = [metas[tools[0]]['capability']]
    wrong_task['acceptance']['checks'] = wrong_task['acceptance']['checks'][:1]
    wrong_task['acceptance']['checks'][0]['reference']['result']['canonical'] = '999'
    wrong_recipe['nodes'] = wrong_recipe['nodes'][:1]
    wrong_order['steps'] = wrong_order['steps'][:1]
    wp = [dump(WORK / 'wrong-documents' / (n + '.json'), d) for n, d in [('task', wrong_task), ('recipe', wrong_recipe), ('order', wrong_order)]]
    wrong_store = WORK / 'wrong-store'
    wrong_sub = cli(wrong_store, 'submit', '--task', wp[0], '--recipe', wp[1], '--order', wp[2], '--intent-id', 'wrong-ref')
    wrong = cli(wrong_store, 'run', wrong_sub['job_id'])
    assert wrong['verification']['checks'][0]['outcome'] == 'refuted' and 'REF' in wrong['markers']['issued']
    assert not wrong['acceptance']['verified'] and not wrong['acceptance']['met']
    checked('wrong hand reference produces durable REF', dict(job=wrong_sub['job_id'], markers=wrong['markers']['issued'], acceptance=wrong['acceptance']))

    # ---- trials lifecycle under repaired retained-selection-history authentication ----
    trial_store = WORK / 'trial-store'
    plan = config_path('pantheon-trial-example') / 'plan.json'
    later = config_path('pantheon-trial-example') / 'later-public.json'
    cli(trial_store, 'init', '--label', 'installed public synthetic acceptance', standalone=True)
    assert cli(trial_store, 'trials', 'validate', '--plan', plan)['valid']
    trial = cli(trial_store, 'freeze', '--plan', plan, standalone=True)
    cid = trial['comparison']
    assert trial['fixture_only'] and trial['qualification'] == 'UNKNOWN' and trial['natural_learning_acceptance'] is False
    assert set(trial['unverified_reasons']) == {'source_not_cleanly_pinned', 'controlled_fixture_only', 'independent_learning_receipt_chain_missing'}
    source = json.loads((trial_store / trial['source_manifest_ref']).read_text(encoding='utf-8'))
    assert source['layout'] == 'installed_byte_snapshot' and source['git_commit'] is None and source['dirty'] is None
    cli(trial_store, 'trials', 'run', cid)
    snapshot = tree(trial_store)
    trial_view = cli(trial_store, 'inspect', cid, standalone=True)
    assert tree(trial_store) == snapshot and not trial_view['problems']
    assert trial_view['metrics']['baseline']['accepted_exact_reference'] == 1 and trial_view['metrics']['challenger']['accepted_exact_reference'] == 2
    assert not trial_view['evaluation']['unknown'] and trial_view['evaluation']['winner'] == trial['candidates']['challenger']
    activation = cli(trial_store, 'trials', 'activate', cid)
    assert activation['fixture_only'] and activation['promoted']
    reuse = cli(trial_store, 'reuse', cid, '--case', later, standalone=True)
    assert reuse['fixture_only'] and reuse['qualification'] == 'UNKNOWN' and reuse['acceptance']['verified']
    assert reuse['reuse_kind'] == 'deterministic_recipe_replay' and reuse['model_assisted'] is False
    before_replay = counts(trial_store)
    usage = (trial_store / 'workorder-usage.jsonl').read_bytes()
    cli(trial_store, 'trials', 'freeze', '--plan', plan)
    cli(trial_store, 'trials', 'run', cid)
    cli(trial_store, 'trials', 'reuse', cid, '--case', later)
    assert cli(trial_store, 'trials', 'activate', cid)['duplicate']
    assert counts(trial_store) == before_replay and (trial_store / 'workorder-usage.jsonl').read_bytes() == usage
    rollback = cli(trial_store, 'trials', 'rollback', '--target', activation['incumbent_checkpoint'], '--expected-current', activation['checkpoint'])
    final = cli(trial_store, 'trials', 'inspect', cid)
    assert final['checkpoint'] == activation['incumbent_checkpoint']
    checked('installed trials initialize/validate/freeze/run/inspect/fixture activate/later disjoint reuse/rollback',
            dict(store=str(trial_store), comparison=cid, source_identity=source, metrics=trial_view['metrics'], activation=activation, reuse_job=reuse['job_id'],
                 rollback=rollback, natural_learning_acceptance=False, qualification='UNKNOWN', inspect_store_bytes_unchanged=True, replay_new_usage=False))

    # ---- installed coverage smoke (NEW): `hive pantheon coverage` and `python -m hive.pantheon_coverage`; no Store created ----
    hostile_before = tree(CWD)
    cov = cli(missing, 'coverage')
    mod = coverage_module()
    assert cov == mod, 'CLI and standalone coverage module outputs differ'
    assert cov['authority'] == 'NONE' and cov['schema'] == 'hive-pantheon-coverage-v1'
    rows = cov['coverage_rows']
    assert len(rows) == 37 and len({r['id'] for r in rows}) == 37, len(rows)
    assert all(r['readiness'] == 'UNKNOWN' and r['qualification'] == 'UNKNOWN' for r in rows)
    covered_tools = sorted(t['tool_id'] for r in rows for t in r['tools'])
    assert covered_tools == sorted(tools), covered_tools
    assert all(f['executed'] is False and f['qualification'] == 'UNKNOWN' for r in rows for f in r['fixtures'])
    cat = cov['catalog']
    assert cat['candidate_count'] == 338 and cat['conflict_count'] == 1 and cat['eligible_count'] == 0 and cat['installation_observed_count'] is None
    assert all(c['installation'] == 'not_observed' and c['qualification'] == 'UNKNOWN' and c['eligible'] is False for c in cat['candidates'])
    assert cov['inventory']['status'] == 'not_supplied' and cov['links']['status'] == 'not_supplied'
    assert not missing.exists() and tree(CWD) == hostile_before
    inventory_path = os.environ.get('HIVE_COVERAGE_INVENTORY')
    inventory_note = None
    if inventory_path:
        file = Path(inventory_path)
        stat0 = (file.stat().st_size, file.stat().st_mtime_ns, hashlib.sha256(file.read_bytes()).hexdigest())
        with_inv = cli(missing, 'coverage', '--inventory', file)
        assert with_inv == coverage_module('--inventory', file)
        assert with_inv['inventory']['status'] == 'supplied_historical_public' and with_inv['inventory']['sha256'] == stat0[2]
        assert len(with_inv['coverage_rows']) == 37 and all(r['qualification'] == 'UNKNOWN' for r in with_inv['coverage_rows'])
        assert (file.stat().st_size, file.stat().st_mtime_ns, hashlib.sha256(file.read_bytes()).hexdigest()) == stat0
        assert not missing.exists()
        inventory_note = dict(file=str(file), sha256=stat0[2], rows=len(with_inv['inventory']['rows'] or []), counts=with_inv['inventory']['counts'])
    checked('installed coverage smoke (hive pantheon coverage == python -m hive.pantheon_coverage), no Store created',
            dict(rows=37, tools=covered_tools, catalog_candidates=338, conflicts=1, eligible=0, authority='NONE', inventory=inventory_note or 'not_supplied (default)'))

    # ---- (new in this package) installed coverage output must equal the previously accepted wheel's coverage output (semantic JSON) ----
    old_logs = ROOT / 'build/unified-v4-20261208/final-package-20261208-045717-accepted/acceptance-commands'
    old_default = json.loads((old_logs / '043.json').read_text(encoding='utf-8'))['stdout']
    old_default_mod = json.loads((old_logs / '044.json').read_text(encoding='utf-8'))['stdout']
    assert json.loads(old_default) == json.loads(old_default_mod) == cov, 'installed default coverage differs from the previously accepted wheel output'
    old_inv = json.loads(json.loads((old_logs / '045.json').read_text(encoding='utf-8'))['stdout'])
    assert old_inv == with_inv, 'installed inventory coverage differs from the previously accepted wheel output'
    checked('installed coverage JSON (default and public inventory) semantically equals the previously accepted wheel output',
            dict(default_equal=True, inventory_equal=True, old_logs=str(old_logs)))

    # ---- (new) F1 detachment probe, run from the INSTALLED hive in the hostile cwd; DETACH is copied verbatim from tests/test_pantheon_coverage_recheck.py ----
    where = _exec([sys.executable, '-B', '-c', 'import json,hive,hive.pantheon_coverage as K,hive.pantheon_operators as O,sys; '
                   'print(json.dumps(dict(hive=hive.__file__,coverage=K.__file__,operators=O.__file__,path=sys.path)))'], 0)
    site = (VENV / 'Lib/site-packages').resolve()
    assert all(Path(where[k]).resolve().is_relative_to(site) for k in ('hive', 'coverage', 'operators')), where
    assert not any(p and Path(p).resolve().is_relative_to(ROOT) for p in where['path']), where['path']
    probe = _exec([sys.executable, '-B', '-c', DETACH], 0)
    assert probe == {'registry_unchanged': True, 'second_report_unchanged': True}, probe
    checked('installed F1 detachment probe: mutating the returned report leaves the operator registry and the next report unchanged',
            dict(modules={k: where[k] for k in ('hive', 'coverage', 'operators')}, probe=probe))

    source_check()
    dump(OUT / 'acceptance-result.json', dict(passed=True, checks=CHECKS, processes=len(CALLS), module=str(hive.__file__), python=sys.executable, cwd=str(CWD),
                                              source_before_after_equal=True,
                                              environment={k: ENV[k] for k in ['HIVE_RESOURCE_FIXTURE', 'HIVE_RUNTIME_PROFILE', 'PYTHONDONTWRITEBYTECODE', 'PYTHONIOENCODING']},
                                              pythonpath_present='PYTHONPATH' in ENV))
    print('ALL INSTALLED ACCEPTANCE PASSED', flush=True)


try:
    run()
except Exception:
    dump(OUT / 'acceptance-failure.json', dict(traceback=traceback.format_exc(), checks=CHECKS, processes=len(CALLS)))
    raise
