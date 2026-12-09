"""Import independent receipts and integrate their reviewed source patch locally.

Selection remains the existing pipeline. Code integration is an explicit development
action; controlled evidence cannot promote the canonical policy checkpoint.
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import time

from hive import operational_learning as OL, operator_runtime as O
from hive import selection_pipeline as SP, source_workflow as SW, supervisor as SV
from hive.storage import Store, _start_token

OUT = Path(__file__).resolve().parent
ROOT = Path('C:/hive-work/cmp')
CAN = Path('C:/hive-work/demo/c5d')
HID = 'ol-d67c8ab8f10b5455'
JID = 'sj-b5e23e47217a'
REVIEW_SHA = '89b89aef2ad03900599e741704f694d96d522ad8bd51d8a59baf2b0d0a3a1de1'


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def digest(v):
    return hashlib.sha256(json.dumps(v, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def read(p):
    return json.loads(Path(p).read_bytes())


def save(name, v):
    with (OUT / name).open('x', encoding='utf-8') as f:
        json.dump(v, f, indent=2)


def live(s):
    h = s.get('resources/disk/dk-bb2e4055a3ec')
    assert h['state'] == 'RESERVED' and _start_token(h['pid']) == h['token']
    assert s.get(SV.CTL)['pause'] and s.get(SV.CTL)['maintenance_hold']
    assert SW.next_runnable(s) is None
    assert subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip() == '561aa33f0887cd6b1d135939e04327a4ba83fd87'
    assert subprocess.check_output(['git', 'branch', '--show-current'], cwd=ROOT, text=True).strip() == 'build/prototype'
    owner = s.get(SV.INST)
    assert _start_token(owner['pid']) == owner['token']
    return owner


def evidence():
    p = OUT / 'p09-path-preflight-independent-review.json'
    assert sha(p) == REVIEW_SHA
    review = read(p)
    freeze = read(OUT / 'p09-path-preflight-comparison-freeze.json')
    assert sha(OUT / 'p09-path-preflight-comparison-freeze.json') == review['freeze_sha256']
    assert review['verdict'] == 'PASS_SCOPED'
    return review, freeze


def integrate():
    review, freeze = evidence()
    cid = freeze['comparison_id']
    s = Store(CAN)
    try:
        owner = live(s)
        before = s.get('current_checkpoint')
        spec, fref = SP.frozen(s, cid)
        assert not s.get('selection/outcomes/' + cid)
        assert len(review['receipts']) == 4
        expected = {(c, x['case_id']) for c in spec['candidates'] for x in spec['cases']}
        seen, refs = set(), []
        review_ref = s.put_artifact(review)
        for r in review['receipts']:
            key = r['candidate'], r['case_id']
            assert key in expected and key not in seen
            seen.add(key)
            assert digest({k: v for k, v in r.items() if k != 'receipt_sha256'}) == r['receipt_sha256']
            assert r['comparison_id'] == cid and r['frozen_ref'] == fref
            assert r['output_ref'] == freeze['output_refs'][r['role']]
            assert r['output_sha256'] == Path(r['output_ref']).stem
            assert all(r['evaluator'][k] == spec['evaluator'][k] for k in ('identity', 'version', 'sha256', 'manifest_sha256'))
            assert sha(r['run_report_path']) == r['run_report_sha256']
            run = read(r['run_report_path'])
            case = next(x for x in run['cases'] if x['case'] == r['case_id'])
            assert digest(case) == r['case_result_sha256']
            assert r['status'] == ('PASS' if case['passed'] else 'FAIL')
            raw_ref = s.put_artifact(r)
            rr = s.put_artifact(dict(kind='p09_normalized_independent_receipt', comparison=cid,
                candidate=r['candidate'], case_id=r['case_id'], output_sha256=r['output_sha256'],
                evaluator_sha256=r['evaluator']['sha256'], evaluator_manifest_sha256=r['evaluator']['manifest_sha256'],
                verdict=r['status'], raw_receipt_ref=raw_ref, review_ref=review_ref,
                translation='status PASS/FAIL is mapped without altering the retained independent receipt'))
            check = SP.make_check(s, comparison=cid, candidate=r['candidate'], case_id=r['case_id'],
                output_ref=r['output_ref'], evaluator_sha256=spec['evaluator']['sha256'],
                checker=spec['evaluator']['identity'], independence_key='assigned-p09-path-preflight-evaluator',
                scope='whole_result', output_type='code', verdict=r['status'], receipt_refs=[rr])
            refs.append(SP.ingest(s, cid, dict(comparison=cid, frozen_ref=fref, candidate=r['candidate'],
                case_id=r['case_id'], attempt=1, evaluator=spec['evaluator'], status='COMPLETED',
                output_ref=r['output_ref'], check_refs=[check], effort=None,
                detail={'raw_receipt_ref': raw_ref, 'review_ref': review_ref,
                        'effort_scope': 'Both cases share one native checker run; do not add its elapsed time twice.'})))
        assert seen == expected
    finally:
        s.close()
    attached = OL.attach_comparison(CAN, HID, cid)
    save('p09-path-preflight-receipts-import.json', dict(at=time.time(), comparison=cid,
        reports=refs, attached=attached, helper_sha256=sha(__file__)))
    # The operator triggers one existing runtime learning tick. The supervisor is
    # held from ordinary maintenance; there is no source work to dispatch.
    s = Store(CAN)
    try:
        assert live(s) == owner
        with O._txn(s):
            ctl = s.get(SV.CTL)
            ctl['pause'] = False
            s.set(SV.CTL, ctl)
    finally:
        s.close()
    try:
        result = OL.tick(CAN, observe=False, kinds=('oplearn_evaluate',))
    finally:
        SV.control(CAN, pause=True, maintenance_hold=True)
    s = Store(CAN)
    try:
        live(s)
        state = s.get(OL.STATE + HID)
        assert state['state'] == 'SELECTED_AWAITING_ACTIVATION', state
        decision = SP.decide(s, cid)
        assert decision['decision'] == 'SELECTED' and decision['winner'] == freeze['candidates']['candidate']
        assert s.get('current_checkpoint') == before
        save('p09-path-preflight-selection.json', dict(at=time.time(), comparison=cid, decision=decision,
            learning_tick=result, hypothesis=state, invocation='coordinator-triggered existing runtime tick, not supervisor cadence',
            canonical_checkpoint_before=before, canonical_checkpoint_after=s.get('current_checkpoint'),
            production_promoted=False, review_sha256=REVIEW_SHA, helper_sha256=sha(__file__)))
        print(json.dumps({'comparison': cid, 'decision': decision['decision'], 'hypothesis_state': state['state'], 'production_promoted': False}))
    finally:
        s.close()


def apply_reviewed():
    review, freeze = evidence()
    selection = read(OUT / 'p09-path-preflight-selection.json')
    assert selection['decision']['winner'] == freeze['candidates']['candidate']
    source = ROOT / 'src/hive/source_workflow.py'
    parent = review['parent_compat']['parent_sha256']
    patched = review['parent_compat']['patched_sha256']
    assert sha(source) == parent
    dv = Path('D:/hive-jobs') / JID / 'deliver'
    assert sha(dv / 'change.patch') == review['identities']['deliver']['change.patch']
    assert sha(dv / 'rollback.patch') == review['identities']['deliver']['rollback.patch']
    s = Store(CAN)
    try:
        owner = live(s)
        protected = {k: s.get(k) for (k,) in s.db.execute("SELECT key FROM kv WHERE key LIKE 'source/job/%' OR key LIKE 'work/order/%'").fetchall()}
        cp = s.get('current_checkpoint')
        save('p09-path-preflight-parent-before.json', {'sha256': parent, 'source': source.read_text(encoding='utf-8'),
            'byte_snapshot_path': str(OUT / 'p09-path-preflight-parent-before.py'), 'at': time.time()})
        with (OUT / 'p09-path-preflight-parent-before.py').open('xb') as f:
            f.write(source.read_bytes())
        runs = []
        for patch_name, want in [('change.patch', patched), ('rollback.patch', parent), ('change.patch', patched)]:
            assert _start_token(owner['pid']) == owner['token'] and s.get(SV.CTL)['pause']
            for check in (True, False):
                cmd = ['git', '-c', 'core.autocrlf=false', 'apply'] + (['--check'] if check else []) + [str(dv / patch_name)]
                t = time.perf_counter()
                r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
                runs.append({'argv': cmd, 'exit': r.returncode, 'stdout': r.stdout, 'stderr': r.stderr,
                             'wall_s': time.perf_counter() - t})
                assert r.returncode == 0, runs[-1]
            assert sha(source) == want
            compile(source.read_bytes(), str(source), 'exec')
        assert protected == {k: s.get(k) for k in protected}
        assert cp == s.get('current_checkpoint')
        record = dict(kind='source_development_integration', at=time.time(), job_id=JID, hypothesis=HID,
            comparison=freeze['comparison_id'], decision_ref=selection['decision']['decision_ref'],
            author='runtime-owned source job via native host assistance', activation_authority='p09-coordinator',
            integration_scope='reviewed local development source; not policy checkpoint promotion',
            parent_sha256=parent, active_source_sha256=patched, rollback_restored_exact_parent=True,
            later_retry_and_exclusive_intent_preserved=True, protected_jobs_unchanged=True,
            production_promoted=False, canonical_checkpoint=cp, supervisor=owner, runs=runs,
            limits=['Controlled ASCII path fixture, same-source mechanism retention; not independent dataset holdout',
                    'Non-BMP Windows path lengths, asset/base-patch/delivery destinations remain outside this checked scope'])
        ref = s.put_artifact(record)
        assert s.get('source/integration/' + JID) is None
        s.set('source/integration/' + JID, ref)
        save('p09-path-preflight-source-integration.json', {**record, 'artifact_ref': ref, 'helper_sha256': sha(__file__)})
        print(json.dumps({'source_sha256': patched, 'rollback_confirmed': True, 'integration_ref': ref, 'policy_promoted': False}))
    finally:
        s.close()


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('action', choices=['integrate', 'apply-reviewed'])
    a = ap.parse_args()
    try:
        integrate() if a.action == 'integrate' else apply_reviewed()
    except BaseException as e:
        save('p09-path-preflight-integration-failure-' + str(time.time_ns()) + '.json',
             {'at': time.time(), 'action': a.action, 'error': repr(e), 'helper_sha256': sha(__file__)})
        raise
