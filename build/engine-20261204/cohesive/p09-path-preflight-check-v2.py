"""Independent public whole-result check for the real source-prepare path defect.

Run with the candidate workspace and an admitted scratch root. This checker is
external to the allowed source file. It uses real git archives and extraction.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('workspace')
    ap.add_argument('scratch')
    args = ap.parse_args()
    workspace = Path(args.workspace).resolve()
    scratch = Path(args.scratch).resolve() / ('check-' + uuid.uuid4().hex[:8])
    scratch.mkdir(parents=True)
    sys.path.insert(0, str(workspace / 'src'))
    from hive import source_workflow as SW
    assert Path(SW.__file__).resolve() == workspace / 'src/hive/source_workflow.py'
    if os.name != 'nt':
        raise RuntimeError('This frozen operational case requires Windows; no platform substitution')
    import winreg
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'SYSTEM\CurrentControlSet\Control\FileSystem') as key:
        enabled = winreg.QueryValueEx(key, 'LongPathsEnabled')[0]
    if enabled != 0:
        raise RuntimeError('Frozen observed failure has LongPathsEnabled=0; requalify separately on another configuration')
    repo = scratch / 'repo'
    repo.mkdir()
    def git(*argv):
        return subprocess.run(['git', '-C', str(repo), *argv], check=True, capture_output=True, text=True).stdout.strip()
    git('init', '-q')
    git('config', 'core.autocrlf', 'false')
    git('config', 'user.email', 'fixture@local.invalid')
    git('config', 'user.name', 'Independent preflight fixture')
    members = ['00-safe.txt', 'zz/' + 'a' * 55 + '/' + 'b' * 55 + '/file.txt',
               'zz/' + 'a' * 55 + '/' + 'b' * 55 + '/second.txt']
    expected = {}
    for index, rel in enumerate(members):
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        raw = ('member-' + str(index) + '\n').encode()
        target.write_bytes(raw)
        expected[rel] = hashlib.sha256(raw).hexdigest()
    git('add', '.')
    git('commit', '-qm', 'frozen whole-result fixture')
    c = {'repository': {'path': str(repo), 'revision': git('rev-parse', 'HEAD')},
         'allowed_files': ['00-safe.txt'], 'regions': [{'file': '00-safe.txt', 'start': 1, 'end': 1}],
         'checks': [{'name': 'python', 'argv': [sys.executable], 'timeout_s': 30}]}
    results = []
    short = scratch / 'short'
    short.mkdir()
    assert max(len(str(short / 'work' / name)) for name in members) < 260
    prepared = SW._prepare(None, {}, c, short, None)
    actual = {name: hashlib.sha256((short / 'work' / name).read_bytes()).hexdigest() for name in members}
    assert actual == expected and prepared['revision'] == c['repository']['revision']
    baseline_bytes = (short / 'baseline.json').read_bytes()
    repeated = SW._prepare(None, {}, c, short, None)
    assert repeated == prepared and (short / 'baseline.json').read_bytes() == baseline_bytes
    results.append({'case': 'short-root-and-prepared-resume', 'passed': True, 'members': actual})
    # Keep the root itself legal; two later archive members exceed MAX_PATH.
    needed = max(1, 270 - len(str(scratch / 'long' / 'job' / 'work' / members[1])))
    long = scratch / 'long' / ('r' * needed) / 'job'
    long.mkdir(parents=True)
    work = long / 'work'
    work.mkdir()
    sentinel = work / 'preexisting-sentinel.txt'
    sentinel.write_bytes(b'preserve before refusal\n')
    offenders = [name for name in members if len(str(work / name)) >= 260]
    assert len(offenders) == 2 and len(str(work)) < 248
    before = {p.relative_to(work).as_posix(): p.read_bytes() for p in work.rglob('*') if p.is_file()}
    caught = None
    try:
        SW._prepare(None, {}, c, long, None)
    except SW.PreparationRepairable as exc:
        caught = {'type': type(exc).__name__, 'reason': str(exc), 'items': exc.items, 'next_action': exc.next_action}
    except Exception as exc:
        caught = {'type': type(exc).__name__, 'reason': str(exc), 'items': [], 'next_action': None}
    after = {p.relative_to(work).as_posix(): p.read_bytes() for p in work.rglob('*') if p.is_file()}
    result = {'case': 'long-root-preflight', 'passed': False, 'caught': caught,
              'offending_members': offenders, 'work_unchanged': before == after,
              'unexpected_written_members': sorted(set(after) - set(before)),
              'baseline_absent': not (long / 'baseline.json').exists()}
    if caught and caught['type'] == 'PreparationRepairable':
        item_text = json.dumps(caught['items']).replace('\\\\', '/').replace('\\', '/')
        action = str(caught['next_action'] or '').lower()
        result['passed'] = (all(name in item_text for name in offenders) and
                            ('workdir_root' in action or 'short' in action) and
                            before == after and result['baseline_absent'])
    results.append(result)
    report = {'schema': 'p09-independent-path-preflight-check-v1', 'candidate_workspace': str(workspace),
              'candidate_source_sha256': hashlib.sha256((workspace / 'src/hive/source_workflow.py').read_bytes()).hexdigest(),
              'checker_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              'scratch': str(scratch), 'platform': sys.platform, 'long_paths_enabled': enabled,
              'classification': 'controlled_fixture_from_real_operational_defect',
              'independent_dataset_holdout': False, 'cases': results, 'passed': all(r['passed'] for r in results)}
    print(json.dumps(report, indent=2))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
