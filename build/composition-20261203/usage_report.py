import json
from contextlib import closing
from hive.storage import Store
from hive import resource_leases as R
with closing(Store('C:/hive-work/demo/c5d')) as s:
    start = R._ts(s.get(R.AMEND)['validation_window']['start'])
    for rid in s.get(R.IDX):
        row = s.get(R.LEASE + rid)
        if row['reserved_at'] >= start:
            print(json.dumps({k:row.get(k) for k in ('rid','op_key','category','outcome','settled_usage')}))
