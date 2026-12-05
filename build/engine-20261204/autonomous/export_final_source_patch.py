"""Export the final tested source candidate without adding unrelated local evidence."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
BASE = 'e6c19f1a42b60c3a7423d91f0c09c69f838139cf'
HEAD = 'f541db43b2422a005de516599699081af8d9ab01'
def git(*args):
    return subprocess.check_output(['git', *args], cwd=REPO)
assert git('rev-parse', 'HEAD').decode().strip() == HEAD
assert not git('status', '--short', '--untracked-files=no').strip()
previous = HERE / 'source-change-manifest-final.json'
old = json.loads(previous.read_bytes())
assert old['source_revision'].startswith('b529632')
copy = HERE / 'source-change-manifest-b529632.json'
assert not copy.exists()
copy.write_bytes(previous.read_bytes())
patch = HERE / 'source-changes-e6c19f1-to-f541db4.patch'
assert not patch.exists()
patch.write_bytes(git('diff', '--binary', '--full-index', BASE, HEAD))
check = subprocess.run(['git', 'apply', '--reverse', '--check', str(patch)], cwd=REPO, capture_output=True, encoding='utf-8')
assert check.returncode == 0, check.stderr
manifest = {'generated_at':datetime.now(timezone.utc).isoformat(), 'baseline':BASE,
    'source_revision':HEAD, 'runtime_source_revision':HEAD, 'branch':git('branch','--show-current').decode().strip(),
    'patch':patch.name, 'bytes':patch.stat().st_size, 'sha256':hashlib.sha256(patch.read_bytes()).hexdigest(),
    'commits':git('log','--format=%H %s',f'{BASE}..{HEAD}').decode().splitlines(),
    'changed_paths':git('diff','--name-only',BASE,HEAD).decode().splitlines(),
    'reverse_apply_check':{'exit_code':check.returncode, 'stdout':check.stdout, 'stderr':check.stderr, 'mutates_worktree':False},
    'validation_boundary':'Broad regression at 55cf917; later UTF-8, claim history, report accounting and source provenance have separately documented focused and independent validation. Final local evidence commit follows this source candidate.'}
previous.write_text(json.dumps(manifest,indent=2),encoding='utf-8')
print(json.dumps({'revision':HEAD,'commits':len(manifest['commits']),'changed_paths':len(manifest['changed_paths']),'bytes':manifest['bytes'],'sha256':manifest['sha256'],'reverse_apply_exit':check.returncode}))
