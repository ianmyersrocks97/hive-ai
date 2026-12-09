"""Temporary accounting bridge for final report/brain writes, then self-release."""
import hashlib
import json
from pathlib import Path
import time

from hive import disk_admission as DA
from hive.executable_skills import ReadOnlyStore
from hive.storage import _alive, _start_token

CAN = Path('C:/hive-work/demo/c5d')
COH = Path('C:/hive-work/cmp/build/engine-20261204/cohesive')
ROOT_RID = 'dk-bb2e4055a3ec'
ROOT_TOKEN = '134410452943140077'
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()


def record(rid):
    s = ReadOnlyStore(CAN)
    try:
        return s.get('resources/disk/' + rid)
    finally:
        s.close()


root = record(ROOT_RID)
assert root['state'] == 'RESERVED' and root['pid'] == 21792 and root['token'] == ROOT_TOKEN
assert _alive(21792) and _start_token(21792) == ROOT_TOKEN
hold = DA.reserve(str(CAN), 'pa-root-finalization-' + str(time.time_ns()), [
    {'path': str(COH.parent), 'bytes': 8 << 20, 'kind': 'output', 'observe_growth': False},
    {'path': str(CAN), 'bytes': 4 << 20, 'kind': 'output', 'observe_growth': False},
    {'path': 'D:/MIcroMillionaire/07 - Agentic AI/Brain', 'bytes': 4 << 20, 'kind': 'output', 'observe_growth': False},
    {'path': 'D:/Tools/studio-brain', 'bytes': 4 << 20, 'kind': 'output', 'observe_growth': False},
    {'path': 'D:/Tools/studio-brain/cache/ian', 'bytes': 32 << 20, 'kind': 'output', 'observe_growth': False}], fixture=False)


def write_new(name, body):
    assert DA.held_by_me(str(CAN), hold['rid'])
    with (COH / name).open('x', encoding='utf-8') as f:
        json.dump(body, f, indent=2)


write_new('p09-pa-finalization-admission.json', hold)
write_new('p09-coordinator-release.request.json', {'rid': ROOT_RID, 'owner_token': ROOT_TOKEN,
          'writers_complete': True, 'outcome': 'ok', 'continuing_bookkeeping_reservation': hold['rid']})
print(json.dumps({'bridge_ready': hold['rid'], 'pid': hold['pid'], 'token': hold['token'], 'root_release_requested': True}), flush=True)
try:
    # Existing keeper performs its own canonical release; never force-stop it.
    while record(ROOT_RID)['state'] != 'RELEASED':
        assert DA.held_by_me(str(CAN), hold['rid'])
        time.sleep(.5)
    while _alive(21792) and _start_token(21792) == ROOT_TOKEN:
        time.sleep(.2)
    prior = json.loads((COH / 'p09-pa-integrated-receipt.json').read_text('utf-8'))
    closed = {rid: record(rid) for rid in prior['resources']}
    assert all(x['state'] == 'RELEASED' for x in closed.values())
    assert all(not (_alive(x['pid']) and _start_token(x['pid']) == x['token']) for x in closed.values())
    s = ReadOnlyStore(CAN)
    try:
        controls = s.get('supervisor/control')
        assert controls['pause'] and controls['maintenance_hold'] and not controls['stop']
        checkpoint = s.get('current_checkpoint')
        unsettled = s.db.execute("SELECT count(*) FROM kv WHERE key LIKE 'resources/lease/%' AND json_extract(value,'$.state') IN ('RESERVED','UNKNOWN')").fetchone()[0]
        other_holds = [rid for rid in s.get('resources/disk-index', []) if rid != hold['rid'] and s.get('resources/disk/' + rid, {}).get('state') != 'RELEASED']
    finally:
        s.close()
    assert not other_holds and not unsettled and checkpoint is None
    closure = {'schema': 'pa-root-resource-closure-v1', 'at': time.time(), 'root': record(ROOT_RID),
               'root_owner_gone': True, 'operation_and_pa_reservations': closed,
               'bridge': hold, 'bridge_terminal_authority': 'resources/disk/' + hold['rid'],
               'controls': controls, 'checkpoint': checkpoint, 'unsettled_model_leases': unsettled,
               'other_unreleased_disk_holds': other_holds,
               'integration_receipt_sha256': sha(COH / 'p09-pa-integrated-receipt.json'),
               'bridge_scope': 'only final report and brain writes; release last after finish request',
               'allocated_growth': None, 'independent_descendant_extinction': None}
    write_new('p09-pa-resource-closure.json', closure)
    ledger_path = COH / 'p09-work-ledger.json'
    ledger_bytes = ledger_path.read_bytes()
    with (COH / 'p09-work-ledger.before-root-release.json').open('xb') as f:
        f.write(ledger_bytes)
    ledger = json.loads(ledger_bytes.decode('utf-8-sig'))
    ledger['coordinator_release'] = {'rid': ROOT_RID, 'state': 'RELEASED', 'outcome': closure['root']['outcome'],
        'owner_gone': True, 'readback': 'p09-pa-resource-closure.json', 'readback_sha256': sha(COH / 'p09-pa-resource-closure.json'),
        'finalization_bridge': hold['rid'], 'bridge_terminal_authority': 'resources/disk/' + hold['rid']}
    ledger['updated_at'] = time.time()
    assert DA.held_by_me(str(CAN), hold['rid'])
    ledger_path.write_text(json.dumps(ledger, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    write_new('p09-pa-finalization-checkpoint.json', {'root_release': closure['root'],
        'resource_closure_sha256': sha(COH / 'p09-pa-resource-closure.json'),
        'ledger_before_sha256': hashlib.sha256(ledger_bytes).hexdigest(), 'ledger_after_sha256': sha(ledger_path),
        'bridge': hold['rid'], 'at': time.time()})
    print(json.dumps({'root_released': ROOT_RID, 'root_owner_gone': True, 'closure_sha256': sha(COH / 'p09-pa-resource-closure.json'),
                      'bridge': hold['rid'], 'pid': hold['pid'], 'token': hold['token']}), flush=True)
    finish = COH / 'p09-pa-finalization-finish.request.json'
    while not finish.exists():
        assert DA.held_by_me(str(CAN), hold['rid'])
        time.sleep(.5)
    message = json.loads(finish.read_text('utf-8-sig'))
    assert message['rid'] == hold['rid'] and message['owner_token'] == hold['token'] and message['writers_complete'] is True
    terminal = DA.release(str(CAN), hold['rid'], 'ok')
    print(json.dumps({'finalization_released': terminal}), flush=True)
except BaseException:
    # No child writers are spawned by this bookkeeping process.
    if DA.held_by_me(str(CAN), hold['rid']):
        DA.release(str(CAN), hold['rid'], 'error')
    raise
