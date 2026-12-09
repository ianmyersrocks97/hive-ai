"""Independent root readback of retained pass 1; makes no inference request."""
import hashlib
import json
import subprocess
import time
from pathlib import Path

from hive import adapter_runtime as AR, disk_admission as DA
from hive.executable_skills import ReadOnlyStore
from hive.storage import _start_token

P = Path(__file__).parent
ROOT = Path('C:/hive-work/p10-residency/run-001')
read = lambda p: json.loads(Path(p).read_bytes())
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
digest = lambda x: hashlib.sha256(json.dumps(x, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()


def main():
    req = read(P / 'p10-residency-requirements.json')
    e = read(P / 'p10-residency-pass1-evidence.json')
    r = read(ROOT / 'out/report.json')
    q = read(P / 'p10-residency-pass1-qualification.json')
    assert r == e['report'] and digest(r) == e['report_sha256']
    assert sha(P / 'p10-residency-run.py') == '7f334560ca8950edd393ce03f07e872382d183ba9c9aeed1014617336418c2ad'
    assert sha(P / 'p10-residency-requirements.json') == 'a4899594a1d75d3844921800bd3a0893ac0178938d05b609d4ecb5f417a09fe5'
    for f, h in req['frozen_pins'].items():
        if f != 'rule': assert sha(f) == h
    arms = r['arms']
    assert [len(arms[a]['processes']) for a in r['order']] == [1, 5]
    base = req['inputs_run003']
    binding = {k: base[k] for k in ('base_sha256', 'tokenizer_sha256', 'template_sha256', 'runtime_sha256')}
    binding.update(base_id=base['base_record_id'], adapter_id=None, adapter_sha256=None)
    outputs, tokens, ports, procs = {}, {'input': 0, 'output': 0}, set(), []
    pids = {r['admission']['owner_pid']}
    for a in r['order']:
        arm = arms[a]
        assert len(arm['steps']) == 5 and arm['failed'] is None
        outputs[a] = []
        for frozen, st in zip(req['sequence']['steps'], arm['steps']):
            want = dict(binding)
            if frozen['binding'] == 'adapter':
                want.update(adapter_id=base['adapter_record_id'], adapter_sha256=base['adapter_sha256'])
            body, response = st['request'], st['response']
            assert body['hive_binding'] == response['hive_binding'] == want
            assert body['messages'] == (AR.FIXTURE['messages'] if frozen['messages'] == 'FIXTURE' else AR.RETENTION)
            assert (body['max_tokens'], body['seed'], body['temperature'], body['top_k'], body['top_p']) == (24, 1, 0.0, 1, 1.0)
            assert digest(body) == st['request_sha256'] and st['http_status'] == 200
            assert response['model'] == body['model']
            text = response['choices'][0]['message']['content']
            assert text == st['content'] and hashlib.sha256(text.encode()).hexdigest() == st['content_sha256']
            eng = response['hive_engine']
            assert eng['adapter_state_before'] == eng['adapter_state_after'] == 'base'
            assert eng['adapter_state_during'] == (base['adapter_record_id'] if frozen['binding'] == 'adapter' else 'base')
            assert response['hive_cache']['prefill'] == 'fresh' and response['hive_cache']['cached_tokens'] is None
            outputs[a].append(text)
            tokens['input'] += response['usage']['prompt_tokens']
            tokens['output'] += response['usage']['completion_tokens']
            for sample in ('rss_before', 'rss_after'):
                pids.update(v['pid'] for v in st[sample]['processes'])
            pids.update(v['pid'] for v in st['listener']['listeners'])
            ports.add(st['listener']['port'])
            assert st['listener']['ok'] and all(v['owned'] for v in st['listener']['listeners'])
        assert outputs[a][0] == outputs[a][2] == outputs[a][4]
        assert outputs[a][1] != AR.FIXTURE['target'] and outputs[a][3] == AR.FIXTURE['target']
        for proc in arm['processes']:
            assert proc['exit_confirmed'] and proc['gone'] and not proc['errors']
            pids.add(proc['pid']); procs.append(proc)
            child = next(c for c in r['children'] if c['pid'] == proc['pid'])
            assert child['start_token'] == proc['token'] and child['argv_sha256'] == proc['argv_sha256']
            assert child['job_assigned_before_resume'] and child['created_suspended'] and child['env_CUDA_VISIBLE_DEVICES'] == '-1'
    assert outputs['A_resident'] == outputs['B_full_reload']
    assert len({(p['pid'], p['token']) for p in procs}) == 6
    for left, right in zip(procs, procs[1:]): assert left['exit_epoch'] <= right['spawn_epoch']
    fresh = {str(pid): _start_token(pid) for pid in sorted(pids)}
    assert all(v is None for v in fresh.values()), fresh
    net = subprocess.run(['netstat', '-ano', '-p', 'tcp'], capture_output=True, text=True, check=True).stdout
    listeners = [line.strip() for line in net.splitlines() if 'LISTENING' in line and int(line.split()[1].rsplit(':', 1)[1]) in ports]
    assert not listeners, listeners
    s = ReadOnlyStore('C:/hive-work/demo/c5d')
    try:
        h = s.get(DA.REC + 'dk-bb2e4055a3ec')
        assert h['state'] == 'RESERVED' and _start_token(h['pid']) == h['token']
        disk = s.get(DA.REC + r['admission']['disk_rid'])
        lease = s.get('resources/lease/' + r['admission']['lease_rid'])
        assert disk['state'] == 'RELEASED' and disk['outcome'] == 'ok'
        assert lease['state'] == 'SETTLED' and lease['outcome'] == 'ok'
        assert lease['settled_usage']['active_s'] == r['closing']['active_s']
        assert s.get('current_checkpoint') is None
        out = dict(schema='p10-root-measurement-readback-v1', at=time.time(), status='PASS_SCOPED_RECONCILIATION',
                   evidence_sha256=sha(P / 'p10-residency-pass1-evidence.json'), report_file_sha256=sha(ROOT / 'out/report.json'),
                   report_canonical_json_sha256=digest(r), qualification_sha256=sha(P / 'p10-residency-pass1-qualification.json'),
                   request_pairs=5, actual_http_requests=10, response_usage=tokens, response_content_equal=True,
                   owned_processes=6, fresh_process_tokens=fresh, ports_without_listeners=sorted(ports),
                   canonical_lease={k: lease.get(k) for k in ('rid', 'state', 'outcome', 'settled_usage')},
                   canonical_disk={k: disk.get(k) for k in ('rid', 'state', 'outcome', 'observed_growth')},
                   closing=r['closing'], arm_wall_s=r['comparison']['arm_wall_s'],
                   peak_basis=arms['A_resident']['peak_basis'], observed_peak_working_set_mib=r['comparison']['peak_tree_working_set_mib'],
                   outputs=outputs, canonical_checkpoint=None, limits=q['limits'],
                   prior_root_readback_attempt='An inline readback wrongly compared canonical JSON digest to the formatted report file digest and stopped before writes. Both distinct hashes are now explicit. No model run was repeated.',
                   independence='Root rederived retained raw requests/responses and fresh canonical/process readback; no requests or models rerun. Author qualification remains same-process evidence.')
        with (P / 'p10-residency-pass1-root-readback.json').open('x', encoding='utf-8') as f: json.dump(out, f, indent=2)
        print(json.dumps({k: out[k] for k in ('status', 'actual_http_requests', 'response_usage', 'arm_wall_s', 'canonical_lease', 'canonical_disk')}))
    finally:
        s.close()


if __name__ == '__main__': main()
