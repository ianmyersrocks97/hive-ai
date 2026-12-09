"""Deliver the frozen native T3 result through the existing HIVE source job."""
import hashlib, json, time
from pathlib import Path
from hive import harness_bridge as H, source_workflow as S, supervisor as SV, body_jobs as B, disk_admission as D
from hive.storage import Store

OUT = Path(__file__).resolve().parent
ROOT = 'C:/hive-work/demo/c5d'
JID = 'sj-0ca26f96a515'
IID = '75b7b4adf1b047efb19cf0c39113d072'
result_path = Path('D:/hive-work/p03-claude-candidate/p03-host-result.json')
source_path = result_path.parent / 'src/hive/supervisor.py'
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    assert sha(result_path) == 'b417de6a239f381b29e2d8556938fc5cc4355a75b2c4ac97d741cd39728cd953'
    assert sha(source_path) == 'ef107a40120e1dd218db325600025c7f928d9fb9e9c1cfe18e161790778a1805'
    native = json.loads((OUT / 'p03-claude-native-receipts.json').read_bytes())
    st = native['status']
    assert st['status'] == 'completed' and st['executedModel'] == 'claude-sonnet-5-5'
    receipts = {'delegate': {'task_id': st['taskId'], 'child_thread_id': st['childThreadId'], 'provider': st['providerInstanceId'], 'model': st['executedModel']},
                'read': {'child_thread_id': st['childThreadId'], 'final_json': json.loads(result_path.read_bytes()), 'turn': native['recentRuns'][0]['ordinal'],
                         'event_cursor': native['cursor'], 'usage': None, 'usage_semantics': 'T3 native usage unreported'},
                'control': [{'action': 'observe_completed', 'task_id': st['taskId'], 'ack': {'status': st['status'], 'activeRunId': None, 'run_id': st['childRunId']}}]}
    lease = D.reserve(ROOT, 'p03-host-finalize:' + str(time.time_ns()), [
        dict(path=str(OUT), bytes=8<<20, kind='output', observe_growth=False), dict(path=ROOT, bytes=8<<20, kind='output', observe_growth=False)])
    s = Store(ROOT)
    try:
        owner = s.get('supervisor/instance') or {}
        if owner and B.identity_state(owner) != 'dead': raise RuntimeError('existing supervisor is alive or unknown; do not compete for source execution')
        before = s.get(S.JOB + JID)
        assert before['state'] == 'BLOCKED' and before['blocker']['kind'] == 'host', before['state']
        first = H.supply_host_result(s, IID, receipts)
        assert first['accepted'] and first['status'] == 'OK', first
        duplicate = H.supply_host_result(s, IID, receipts)
        assert duplicate['accepted'] and duplicate['duplicate'], duplicate
        after_callback = s.get(S.JOB + JID)
        assert after_callback == before, 'host callbacks must not mutate the source projection'
        SV.control(ROOT, pause=False, stop=True)
        # This is the existing `hive work run <job>` path. No supervisor or native T3 execution is created.
        delivered = S.run_job(ROOT, JID)
        record = dict(job_id=JID, invocation_id=IID, native_source_sha256=sha(source_path), native_result_sha256=sha(result_path),
                      native_receipts=str(OUT/'p03-claude-native-receipts.json'), first_callback=first, duplicate_callback=duplicate,
                      callback_kept_source_projection=True, previous_supervisor=owner, before=before, after=delivered,
                      source_inspection=S.inspect(ROOT,JID), disk_rid=lease['rid'])
        path = OUT / 'p03-claude-runtime-delivery.json'
        path.write_text(json.dumps(record, indent=2), encoding='utf-8')
        print(json.dumps({'state':delivered['state'], 'blocker':delivered.get('blocker'), 'generation':delivered.get('generation'),
                          'delivery':record['source_inspection'], 'receipt':str(path)}, indent=2))
    finally:
        SV.control(ROOT, pause=True, stop=True)
        s.close()
        print(json.dumps({'disk_rid':lease['rid'],'state':D.release(ROOT,lease['rid'],'ok')['state']}))

if __name__ == '__main__': main()
