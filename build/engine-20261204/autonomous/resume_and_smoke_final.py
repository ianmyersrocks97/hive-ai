"""Resume the original registered service and enqueue one repeated ordinary contract."""
from datetime import datetime, timezone
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

from hive import supervisor as SV
from hive.storage import _alive, _start_token, Store

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
STORE = Path('C:/hive-work/demo/c5d')
OUT = HERE / 'post-restore-smoke'
OUT.mkdir(exist_ok=False)
started = time.time()
control = SV.control(STORE, pause=False, stop=False)
p = subprocess.run(['powershell.exe', '-NoProfile', '-Command',
    "Enable-ScheduledTask -TaskName 'HIVE-supervisor-c5d' | Out-Null; Start-ScheduledTask -TaskName 'HIVE-supervisor-c5d'; Get-ScheduledTask -TaskName 'HIVE-supervisor-c5d' | Select-Object TaskName,State,@{Name='Enabled';Expression={$_.Settings.Enabled}} | ConvertTo-Json -Compress"],
    capture_output=True, encoding='utf-8', check=True)
instance = None
for _ in range(30):
    s = Store(STORE)
    try: instance = s.get('supervisor/instance')
    finally: s.close()
    if instance and instance['pid'] != 33260 and _alive(instance['pid']) and _start_token(instance['pid']) == instance['token']:
        break
    time.sleep(1)
else:
    raise RuntimeError('new supervisor owner not observed; no smoke submitted')
observed = time.time()
stop = json.loads((HERE / 'maintenance-ornith-escalation/stop-request.json').read_bytes())
resume = {'requested_at': datetime.fromtimestamp(started, timezone.utc).isoformat(),
    'observed_at': datetime.fromtimestamp(observed, timezone.utc).isoformat(),
    'stop_request_to_new_owner_observed_s': round(observed - stop['at'], 3),
    'interpretation': 'Whole planned pause includes model trial, exact GPT restore, provenance repair and independent focused verification; not process exit latency.',
    'control_result': control, 'task': {'exit_code':p.returncode, 'stdout':p.stdout, 'stderr':p.stderr},
    'new_instance':instance, 'alive':_alive(instance['pid']), 'actual_start_token':_start_token(instance['pid'])}
(HERE / 'maintenance-ornith-escalation/resumed.json').write_text(json.dumps(resume, indent=2), encoding='utf-8')
contracts = HERE / 'sustained-pressure-20261204-v2/sustain/sustained-85m-02/contracts'
source, original = next((path, json.loads(path.read_bytes())) for path in sorted(contracts.glob('*.json'))
    if json.loads(path.read_bytes()).get('composition', {}).get('mode') == 'local')
contract = copy.deepcopy(original)
contract['save_as'] = 'final-restoration-smoke-20261205'
assert {k:v for k,v in original.items() if k != 'save_as'} == {k:v for k,v in contract.items() if k != 'save_as'}
cp = OUT / 'contract.json'
cp.write_text(json.dumps(contract, indent=2), encoding='utf-8')
(OUT / 'preparation.json').write_text(json.dumps({'original_contract':str(source), 'original_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
    'diff':[{'path':'/save_as','before':original.get('save_as'),'after':contract['save_as']}],
    'classification':'Repeated previously exercised local/research/audit/preview contract, submitted after original service restart; not an unseen acceptance case.'}, indent=2), encoding='utf-8')
argv = [sys.executable, '-m', 'hive', '--store', str(STORE), 'work', 'submit', '--contract', str(cp)]
stamp = time.monotonic()
sub = subprocess.run(argv, cwd=REPO, capture_output=True, encoding='utf-8')
(OUT / 'submit.stdout.json').write_text(sub.stdout, encoding='utf-8')
(OUT / 'submit.stderr.txt').write_text(sub.stderr, encoding='utf-8')
(OUT / 'submit.command.json').write_text(json.dumps({'argv':argv, 'exit_code':sub.returncode, 'elapsed_s':round(time.monotonic()-stamp,3)},indent=2), encoding='utf-8')
print(json.dumps(resume))
print(sub.stdout)
sys.exit(sub.returncode)
