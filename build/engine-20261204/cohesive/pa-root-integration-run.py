"""Stage or land the frozen additive PA patch with the existing HIVE lifecycle."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import traceback
import xml.etree.ElementTree as ET

sys.dont_write_bytecode = True
REPO = Path('C:/hive-work/cmp')
WORK = Path('C:/hive-work/amendment-20261206-bde864c5')
COH = REPO / 'build/engine-20261204/cohesive'
CAN = Path('C:/hive-work/demo/c5d')
sys.path.insert(0, str(REPO / 'src'))
from hive import disk_admission as DA, adapter_runtime as AR, local_profile as LP
from hive.selection_pipeline import open_readonly
from hive.storage import _alive, _start_token

sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
read = lambda p: json.loads(Path(p).read_text(encoding='utf-8-sig'))
HEAD = '561aa33f0887cd6b1d135939e04327a4ba83fd87'
MANIFEST = COH / 'p09-p12-final-source-manifest.json'
MANIFEST_SHA = '52bcd2669485337ccba164cbbf08f167c91045abbfb2e2141d2327bb41b6e015'
PATCH_SHA = '72cf1241bf82cb460bf8f615214899f905b5df585ceda96c8ea82f5fd1b5509f'
PATCH_RECEIPT_SHA = '58c3b03c9a8844d81fc57f199cd0edf9bb98619eb8f526cb002a098b5ac3cd3e'
DEMAND = {'device': 'cpu', 'ram_mib': 512, 'cpu_threads': 1}
ADJACENT = ['tests/test_selection_pipeline.py', 'tests/test_executable_skills.py',
            'tests/test_lineage.py', 'tests/test_adapter_selection.py', 'tests/unit/test_storage.py']


def root_hold():
    s = open_readonly(CAN)
    try:
        rec = s.get('resources/disk/dk-bb2e4055a3ec')
        assert rec and rec['state'] == 'RESERVED'
        assert rec['pid'] == 21792 and rec['token'] == '134410452943140077'
        assert _alive(rec['pid']) and _start_token(rec['pid']) == rec['token']
        coverage = {str(Path(d['path']).resolve()).casefold() for d in rec['demands']}
        assert {str((REPO / p).resolve()).casefold() for p in ['src', 'tests', 'build/engine-20261204']} <= coverage
        return rec
    finally:
        s.close()


def foreground_clear():
    assert not (CAN / 'STOP').exists() and not (REPO / 'STOP').exists(), 'STOP present'
    s = open_readonly(CAN)
    try:
        ctl = s.get('supervisor/control', {})
        assert not ctl.get('stop'), 'supervisor STOP'
        assert ctl.get('pause') and ctl.get('maintenance_hold'), 'master controls must remain held'
        for sql in ["SELECT count(*) FROM jobs WHERE state IN ('QUEUED','RUNNING','VERIFYING')",
                    "SELECT count(*) FROM kv WHERE (key LIKE 'source/job/%' OR key LIKE 'supervisor/job/%') AND json_extract(value,'$.state') IN ('QUEUED','RUNNING','VERIFYING')",
                    "SELECT count(*) FROM kv WHERE key LIKE 'resources/lease/%' AND json_extract(value,'$.state') IN ('RESERVED','UNKNOWN')"]:
            assert s.db.execute(sql).fetchone()[0] == 0, 'foreground or unsettled resource work'
        return ctl
    finally:
        s.close()


def verify_parent(manifest):
    assert sha(MANIFEST) == MANIFEST_SHA
    bad = [p for p, v in manifest['files'].items() if not (REPO / p).is_file() or sha(REPO / p) != v['sha256']]
    assert not bad, ('parent drift', bad)
    return len(manifest['files'])


def verify_payload(payload, root, absent=False, overrides=None):
    for row in payload:
        rel = Path(row['target'])
        assert not rel.is_absolute() and '..' not in rel.parts
        assert rel.parts[0] in ('src', 'tests') and row['expected_parent_sha256'] is None
        assert sha(WORK / row['source']) == row['sha256']
        target = root / rel
        if absent:
            assert not target.exists(), ('target already exists', target)
        else:
            expected = (overrides or {}).get(row['target'], row['sha256'])
            assert target.is_file() and sha(target) == expected, ('payload mismatch', target)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['stage', 'land'])
    ap.add_argument('--stage-receipt')
    ap.add_argument('--stage-sha256')
    args = ap.parse_args()
    root_before = root_hold()
    controls = foreground_clear()
    assert subprocess.check_output(['git', '-C', str(REPO), 'rev-parse', 'HEAD'], text=True).strip() == HEAD
    assert subprocess.check_output(['git', '-C', str(REPO), 'branch', '--show-current'], text=True).strip() == 'build/prototype'
    manifest = read(MANIFEST)
    verify_parent(manifest)
    handoff = read(WORK / 'PATCH_HANDOFF.json')
    patch = WORK / handoff['patch']
    pr = WORK / handoff['receipt']
    assert sha(patch) == handoff['patch_sha256'] == PATCH_SHA
    assert sha(pr) == handoff['receipt_sha256'] == PATCH_RECEIPT_SHA
    payload = read(pr)['payload']
    assert len(payload) == 23
    correction = read(COH / 'pa-root-portability.json')
    correction_patch = COH / 'pa-root-portability.patch'
    assert sha(correction_patch) == correction['patch_sha256']
    assert next(r['sha256'] for r in payload if r['target'] == correction['target']) == correction['before_sha256']
    overrides = {correction['target']: correction['after_sha256']}
    verify_payload(payload, REPO, absent=True)
    if args.mode == 'land':
        assert args.stage_receipt and sha(args.stage_receipt) == args.stage_sha256
        stage_receipt = read(args.stage_receipt)
        assert stage_receipt['status'] == 'PASS_SCOPED_STAGE' and stage_receipt['patch_sha256'] == PATCH_SHA
        assert stage_receipt['portability_correction'] == correction
        s = open_readonly(CAN)
        try:
            stage_hold = s.get('resources/disk/' + stage_receipt['disk_reservation']['rid'])
            assert stage_hold['state'] == 'RELEASED' and stage_hold['outcome'] == 'ok'
        finally:
            s.close()
    else:
        stage_receipt = None
    profile = LP.check(REPO, 'maintenance', demand=DEMAND)
    run = Path('C:/hive-work/p09-checks') / ('pa-root-' + args.mode + '-' + str(time.time_ns()))
    assert not run.exists()
    reservation = DA.reserve(str(CAN), run.name, [
        {'path': str(run), 'bytes': 256 << 20, 'kind': 'temp', 'observe_growth': True},
        {'path': str(CAN), 'bytes': 4 << 20, 'kind': 'output', 'observe_growth': False}], fixture=False)
    job, monitor = None, None
    result = {'schema': 'pa-root-integration-v1', 'mode': args.mode, 'status': 'FAILED', 'run': str(run),
              'parent_manifest_sha256': MANIFEST_SHA, 'patch_sha256': PATCH_SHA, 'payload': payload,
              'disk_reservation': reservation, 'root_reservation': root_before['rid'], 'profile': profile,
              'stage_receipt': args.stage_receipt, 'stage_receipt_sha256': args.stage_sha256,
              'portability_correction': correction, 'landed_hash_overrides': overrides,
              'scope': 'additive source integration and synthetic engineering checks; zero candidate evaluations',
              'calls': [], 'failure': None, 'candidate_evaluations': 0, 'model_calls': 0,
              'independent_descendant_extinction': None, 'allocated_growth': None}
    started = time.monotonic()
    exited = True
    try:
        run.mkdir(parents=True, exist_ok=False)
        (run / 'admission.json').write_text(json.dumps(reservation, indent=2), encoding='utf-8')
        harness = COH / 'pa-root-integration-child.py'
        pins = {str(p): sha(p) for p in [Path(__file__), harness, patch, pr, MANIFEST, correction_patch, COH / 'pa-root-portability.json']}
        result['harness_before'] = pins
        source = run / 'stage' if args.mode == 'stage' else REPO
        if args.mode == 'stage':
            for p in manifest['files']:
                target = source / p
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(REPO / p, target)
        cfg = run / 'pytest.ini'
        cfg.write_text('[pytest]\n', encoding='utf-8')
        env = AR.child_env(run, 1)
        env.update(PYTHONPATH=str(source / 'src'), PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',
                   HIVE_RESOURCE_FIXTURE='1', HIVE_RUNTIME_PROFILE='development')
        job = AR.ChildJob(run / 'children.jsonl')

        def sample():
            root_hold()
            assert DA.held_by_me(str(CAN), reservation['rid'])
            foreground_clear()
            return LP.check(REPO, 'maintenance', demand=DEMAND)['measured']

        monitor = AR.YieldMonitor(run / 'yield.flag', profile['limits']['ram_reserve_mib'], interval=2,
                                  sampler=sample, on_yield=lambda _: job.kill(), deadline=started + 300).start()

        def call(argv, label):
            sample()
            assert not monitor.triggered, monitor.triggered
            log = run / (label + '.log')
            proc, handle = job.start([str(x) for x in argv], env, log, label)
            try:
                rc = proc.wait(timeout=max(1, 310 - (time.monotonic() - started)))
            finally:
                if handle:
                    handle.close()
            result['calls'].append({'label': label, 'argv': [str(x) for x in argv], 'pid': proc.pid,
                                    'returncode': rc, 'log_sha256': sha(log)})
            assert rc == 0, f'{label} failed: see {log}'

        call(['git', '-C', source, '-c', 'core.autocrlf=false', 'apply', '--check', patch], 'apply-check')
        root_hold()
        verify_parent(manifest)
        verify_payload(payload, source, absent=True)
        call(['git', '-C', source, '-c', 'core.autocrlf=false', 'apply', patch], 'apply')
        verify_payload(payload, source)
        result['applied_payload_exact'] = True
        call(['git', '-C', source, '-c', 'core.autocrlf=false', 'apply', '--check', correction_patch], 'portability-check')
        call(['git', '-C', source, '-c', 'core.autocrlf=false', 'apply', correction_patch], 'portability-apply')
        verify_payload(payload, source, overrides=overrides)
        verify_parent(manifest)
        tests = [row['target'] for row in payload if row['target'].startswith('tests/')]
        if args.mode == 'land':
            tests += ADJACENT
        result['tested_files'] = {p: sha(source / p) for p in tests}
        pytest_args = ['-c', cfg, '-o', 'pythonpath=' + str(source / 'src'), '-p', 'no:cacheprovider',
                       '--basetemp', run / 'tmp/pytest', '--junitxml', run / 'junit.xml', '--runxfail', '-q']
        call([sys.executable, '-B', '-Xutf8', harness, source, run, 'tests', *pytest_args,
              *[source / p for p in tests]], 'pytest')
        result['test_counts'] = [s.attrib for s in ET.parse(run / 'junit.xml').getroot().iter('testsuite')]
        child_imports = read(run / 'tests-imports.json')
        assert child_imports['closure_valid']
        result['child_imports'] = child_imports
        if args.mode == 'land':
            call([sys.executable, '-B', '-Xutf8', harness, source, run, 'smoke'], 'readonly-smoke')
            result['smoke'] = read(run / 'smoke.json')
            assert read(run / 'smoke-imports.json')['closure_valid']
        else:
            verify_payload(payload, source, overrides=overrides)
            call(['git', '-C', source, '-c', 'core.autocrlf=false', 'apply', '--reverse', '--check', correction_patch], 'portability-reverse-check')
            call(['git', '-C', source, '-c', 'core.autocrlf=false', 'apply', '--reverse', correction_patch], 'portability-reverse')
            call(['git', '-C', source, '-c', 'core.autocrlf=false', 'apply', '--reverse', '--check', patch], 'reverse-check')
            verify_payload(payload, source)
            call(['git', '-C', source, '-c', 'core.autocrlf=false', 'apply', '--reverse', patch], 'reverse')
            verify_payload(payload, source, absent=True)
            result['guarded_stage_rollback'] = True
        result['parent_files_checked'] = verify_parent(manifest)
        if args.mode == 'land':
            verify_payload(payload, REPO, overrides=overrides)
        result['controls_unchanged'] = foreground_clear() == controls
        assert result['controls_unchanged']
        result['harness_after'] = {p: sha(p) for p in pins}
        assert pins == result['harness_after']
        runner_rows = []
        for name, module in list(sys.modules.items()):
            if (name == 'hive' or name.startswith('hive.')) and getattr(module, '__file__', None):
                p = Path(module.__file__).resolve()
                rel = p.relative_to(REPO).as_posix()
                runner_rows.append({'module': name, 'path': rel, 'before': manifest['files'][rel]['sha256'], 'after': sha(p)})
        assert all(r['before'] == r['after'] for r in runner_rows)
        result['runner_imports'] = runner_rows
        assert not monitor.triggered
        result['status'] = 'PASS_SCOPED_STAGE' if args.mode == 'stage' else 'PASS_SCOPED_INTEGRATED'
    except BaseException:
        result['failure'] = traceback.format_exc()
    finally:
        if monitor:
            monitor.halt()
        if job:
            exited = job.confirm_exited()
            result['children'] = job.records()
        if monitor:
            result['monitor'] = monitor.stop()
        result['direct_children_exited'] = exited
        result['exit_scope'] = 'direct-child confirmation and kill-on-close containment; independent descendant census unknown'
        if not exited or result.get('monitor', {}).get('triggered'):
            result['status'] = 'FAILED'
        result['wall_s'] = time.monotonic() - started
        root_hold()
        assert DA.held_by_me(str(CAN), reservation['rid'])
        result['logical_bytes_before_receipt'] = sum(p.stat().st_size for p in run.rglob('*') if p.is_file())
        receipt = run / 'receipt.json'
        receipt.write_text(json.dumps(result, indent=2), encoding='utf-8')
        outcome = ('ok' if result['status'].startswith('PASS') else 'error') if exited else 'unknown'
        released = DA.release(str(CAN), reservation['rid'], outcome=outcome)
        print(json.dumps({'receipt': str(receipt), 'receipt_sha256': sha(receipt), 'status': result['status'],
                          'disk': released, 'failure': result['failure'], 'tests': result.get('test_counts')}), flush=True)
    return 0 if result['status'].startswith('PASS') else 1


if __name__ == '__main__':
    raise SystemExit(main())
