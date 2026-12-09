"""P09 laneD native OpenGame MCP stdio driver (no model/GPU/network of its own).
usage: python -B -X utf8 p09-opengame-driver.py LABEL STEPS.json
STEPS.json = [{"method":..., "params":{...}, "notify":false, "timeout":60}, ...]  (ids assigned here)
Starts the NATIVE entry `node --experimental-strip-types mcp.ts` from the owned root with the owned data/home/temp env,
records pid + start token, per-step durations, raw responses, stderr; ends the child it started by fresh pid+token."""
import json, os, subprocess, sys, threading, time, queue
from pathlib import Path
sys.path.insert(0, 'C:/hive-work/cmp/src')
from hive.storage import _start_token
R = 'C:/hive-work/opengame-native-04d426f'
OUT = Path(__file__).resolve().parent / 'p09-opengame-logs'
NODE = 'C:/Program Files/nodejs/node.exe'
S = R + '/_scratch'


def env():
    e = {k: v for k, v in os.environ.items() if k.upper() in ('SYSTEMROOT', 'WINDIR', 'COMSPEC', 'PATHEXT', 'PROCESSOR_ARCHITECTURE', 'NUMBER_OF_PROCESSORS', 'OS')}
    e['PATH'] = 'C:/Program Files/nodejs;C:/Windows/System32;C:/Windows'
    for d in ('home', 'appdata', 'localappdata'):
        os.makedirs(f'{S}/{d}', exist_ok=True)
    e.update(HOME=f'{S}/home', USERPROFILE=f'{S}/home', APPDATA=f'{S}/appdata', LOCALAPPDATA=f'{S}/localappdata',
             TEMP=f'{S}/tmp', TMP=f'{S}/tmp', MOTION_DATA_DIR=f'{S}/data', OPENMOTION_TELEMETRY='0',
             OPENDESIGN_MCP_KERNEL='v2', NO_COLOR='1', PORT='48731', HYPERFRAMES_NO_TELEMETRY='1', DO_NOT_TRACK='1')
    return e


def owned_children():
    q = "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*opengame-native-04d426f*' -and $_.Name -eq 'node.exe' } | Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress"
    o = subprocess.run(['powershell', '-NoProfile', '-Command', q], capture_output=True, text=True).stdout.strip()
    if not o: return []
    v = json.loads(o); v = v if isinstance(v, list) else [v]
    return [{'pid': x['ProcessId'], 'token': _start_token(x['ProcessId']), 'cmd': x['CommandLine'][:200]} for x in v]


def main(label, steps_file):
    steps = json.loads(Path(steps_file).read_text(encoding='utf-8'))
    argv = [NODE, '--experimental-strip-types', 'mcp.ts']
    t0 = time.time()
    p = subprocess.Popen(argv, cwd=R, env=env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
    tok = _start_token(p.pid)
    rec = {'label': label, 'argv': argv, 'cwd': R, 'pid': p.pid, 'start_token': tok, 'started_at': t0, 'steps': []}
    q, err = queue.Queue(), []
    threading.Thread(target=lambda: [q.put(l) for l in iter(p.stdout.readline, b'')] or q.put(None), daemon=True).start()
    threading.Thread(target=lambda: err.append(p.stderr.read()), daemon=True).start()
    nid = 0
    try:
        for st in steps:
            if 'http' in st:  # functional check against the owned preview service on the dedicated loopback port
                import urllib.request, hashlib
                row = {'http': st['http'], 't_send': time.time() - t0}
                try:
                    with urllib.request.urlopen(st['http'], timeout=30) as r: b = r.read(); row.update(status=r.status, bytes=len(b), sha256=hashlib.sha256(b).hexdigest(), ctype=r.headers.get('Content-Type'))
                except Exception as e: row['error'] = repr(e)
                rec['steps'].append(row); continue
            row = {'method': st['method'], 'params': st.get('params')}
            msg = {'jsonrpc': '2.0', 'method': st['method']}
            if 'params' in st: msg['params'] = st['params']
            if not st.get('notify'):
                nid += 1; msg['id'] = nid; row['id'] = nid
            row['t_send'] = time.time() - t0
            p.stdin.write((json.dumps(msg) + '\n').encode()); p.stdin.flush()
            if st.get('notify'):
                rec['steps'].append(row); continue
            deadline = time.time() + st.get('timeout', 60)
            while True:
                try: line = q.get(timeout=max(.1, deadline - time.time()))
                except queue.Empty: row['timeout'] = True; break
                if line is None: row['stdout_closed'] = True; break
                try: r = json.loads(line)
                except Exception: row.setdefault('non_json', []).append(line.decode('utf8', 'replace')[:500]); continue
                if r.get('id') == nid: row['response'] = r; break
            row['t_recv'] = time.time() - t0
            rec['steps'].append(row)
            if row.get('timeout') or row.get('stdout_closed'): break
    finally:
        rec['children_before_stop'] = owned_children()
        rec['alive_at_end_of_steps'] = p.poll() is None
        if p.poll() is None:
            try: p.stdin.close()
            except Exception: pass
            try: p.wait(15); rec['stop'] = 'stdin-eof'
            except subprocess.TimeoutExpired:
                if _start_token(p.pid) == tok: p.terminate(); rec['stop'] = 'terminate(fresh pid+token verified)'
                try: p.wait(10)
                except subprocess.TimeoutExpired:
                    if _start_token(p.pid) == tok: p.kill(); rec['stop'] = 'kill(fresh pid+token verified)'
        stopped = []
        for c in owned_children():  # detached preview service(s) this lane started: stop by fresh pid + start token only
            known = [k for k in rec['children_before_stop'] if k['pid'] == c['pid'] and k['token'] == c['token']]
            if known and c['pid'] != p.pid:
                subprocess.run(['taskkill', '/PID', str(c['pid']), '/T', '/F'], capture_output=True); stopped.append(c)
        time.sleep(1); rec['children_stopped_by_token'] = stopped; rec['children_after_stop'] = owned_children()
        rec['exit_code'] = p.poll(); rec['duration_s'] = time.time() - t0
        time.sleep(.3); rec['stderr'] = (err[0] if err else b'').decode('utf8', 'replace')[-4000:]
    OUT.mkdir(exist_ok=True)
    f = OUT / f'native-{label}.json'
    assert not f.exists(), f
    f.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps({k: rec[k] for k in ('label', 'pid', 'exit_code', 'duration_s', 'stop') if k in rec}), '->', f)


main(sys.argv[1], sys.argv[2])
