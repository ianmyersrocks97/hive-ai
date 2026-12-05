"""Independent focused validation and read-only projection of the saved real Ornith job."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
import uuid

from hive import source_workflow as SW

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
OUT = HERE / 'source-provenance-final-review'
OUT.mkdir(exist_ok=False)
temp = Path('C:/hive-test-provenance-root-' + uuid.uuid4().hex)
argv = [sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider',
        '--basetemp', str(temp), '--junitxml', str(OUT / 'tests.xml'),
        'tests/test_source_provenance.py', 'tests/test_source_python_guard.py',
        'tests/test_source_workflow.py']
started = time.monotonic()
p = subprocess.run(argv, cwd=REPO, capture_output=True, encoding='utf-8')
(OUT / 'tests.log').write_text(p.stdout, encoding='utf-8')
(OUT / 'tests.stderr.txt').write_text(p.stderr, encoding='utf-8')
raw = HERE / 'maintenance-ornith-escalation/ornith-run.stdout.json'
contract = Path('C:/hive-work/demo/c5d') / json.loads(raw.read_bytes())['contract_ref']
before = {str(x): hashlib.sha256(x.read_bytes()).hexdigest() for x in (raw, contract)}
j = json.loads(raw.read_bytes())
c = json.loads(contract.read_bytes())
projected = SW._episode_models(j, c)
assert projected['model'] == 'unknown (no provider-reported model identity)'
assert projected['requested_models'] == ['ornith-1.0-9b']
assert projected['model_identity_coverage'] == {'recorded_calls': 3, 'provider_reported_calls': 0, 'missing_provider_identity_calls': 3}
assert before == {str(x): hashlib.sha256(x.read_bytes()).hexdigest() for x in (raw, contract)}
report = {'observed_at': datetime.now(timezone.utc).isoformat(),
          'head': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=REPO, text=True).strip(),
          'command': argv, 'exit_code': p.returncode, 'elapsed_s': round(time.monotonic()-started, 3),
          'legacy_job_id': j['job_id'], 'legacy_stored_model': j['episode']['provenance']['model'],
          'read_only_projection': projected, 'unchanged_input_sha256': before,
          'interpretation': 'Old receipt lacked identity and is preserved. Independent gateway evidence establishes actual Ornith separately. This projection does not backfill the canonical Store or establish a new live source run.'}
(OUT / 'result.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
print(json.dumps(report))
print(p.stdout)
sys.exit(p.returncode)
