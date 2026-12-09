from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
from hive import resource_leases as R, supervisor as S
from hive.storage import Store

with closing(Store('C:/hive-work/demo/c5d')) as s:
    resources = R.status(s)
    window = resources['validation_window']
    now = datetime.now(timezone.utc)
    deadline = datetime.fromisoformat(window['end'].replace('Z','+00:00'))
    assert now >= deadline, 'Window has not yet expired'
    assert not resources['live_leases'] and not resources['unknown_leases']
    baseline = window['baseline']
    tokens = sum(resources['settled'][x] - baseline[x] for x in ('in','out'))
    assert tokens == 22960
    supervisor = S.supervisor_status(s)
    assert supervisor['alive'] and not any(supervisor['control'].values())
    record = {'at': now.isoformat(), 'window_expired': True, 'window_end': window['end'],
              'runtime_tokens': tokens, 'unused_tokens': resources['remaining']['tokens_window'],
              'remaining_tokens_usable_after_expiry': False, 'unknown_leases': 0, 'live_leases': 0,
              'supervisor': supervisor, 'source_commit': '0c1dfbb2bfc9b15e79e1c46c6935912c4233cfcf'}
    Path(__file__).with_name('final-runtime-status.json').write_text(json.dumps(record,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(record,indent=2))
