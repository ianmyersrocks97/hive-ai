"""P09 laneD supervised runner for ONE owned command in the owned root (npm ci / build). No model/GPU/network of its own.
usage: python -B -X utf8 p09-opengame-run.py LABEL TIMEOUT_S -- argv...
- env is rebuilt from scratch (HOME/USERPROFILE/APPDATA/LOCALAPPDATA/TEMP/TMP/npm cache all under R/_scratch); no managed-runtime vars
- child runs BELOW_NORMAL priority, its pid + start token are recorded; the tree is stopped only after a fresh token check
- yields (stops the owned tree) if OBS starts or measured idle CPU collapses below 2 cores for 3 consecutive samples
- samples owned-root growth every 30 s into p09-opengame-logs/run-LABEL.samples.jsonl"""
import json, os, subprocess, sys, time, shutil
from pathlib import Path
sys.path.insert(0, 'C:/hive-work/cmp/src')
from hive.storage import _start_token
from hive.local_profile import cpu_sample
R = 'C:/hive-work/opengame-native-04d426f'
S = R + '/_scratch'
OUT = Path(__file__).resolve().parent / 'p09-opengame-logs'


def env():
    e = {k: v for k, v in os.environ.items() if k.upper() in ('SYSTEMROOT', 'WINDIR', 'COMSPEC', 'PATHEXT', 'PROCESSOR_ARCHITECTURE', 'NUMBER_OF_PROCESSORS', 'OS')}
    e['PATH'] = 'C:/Program Files/nodejs;C:/Program Files/Git/cmd;C:/Windows/System32;C:/Windows'
    for d in ('home', 'appdata', 'localappdata', 'tmp', 'npm-cache', 'data'):
        os.makedirs(f'{S}/{d}', exist_ok=True)
    e.update(HOME=f'{S}/home', USERPROFILE=f'{S}/home', APPDATA=f'{S}/appdata', LOCALAPPDATA=f'{S}/localappdata', TEMP=f'{S}/tmp', TMP=f'{S}/tmp',
             npm_config_cache=f'{S}/npm-cache', npm_config_update_notifier='false', npm_config_fund='false', npm_config_audit='false',
             MOTION_DATA_DIR=f'{S}/data', OPENMOTION_TELEMETRY='0', NO_COLOR='1', UV_THREADPOOL_SIZE='4', NODE_OPTIONS='--max-old-space-size=4096', CI='1')
    for bad in ('OPENMOTION_MANAGED_RUNTIME', 'MOTION_DESKTOP_APP'): assert bad not in e
    return e


def tree_bytes(p):
    n = 0
    for dp, _, fs in os.walk(p):
        for f in fs:
            try: n += os.lstat(os.path.join(dp, f)).st_size
            except OSError: pass
    return n


def obs():
    return '"obs64.exe"' in subprocess.run(['tasklist', '/FI', 'IMAGENAME eq obs64.exe', '/FO', 'CSV', '/NH'], capture_output=True, text=True, timeout=10).stdout.lower()


def main():
    label, timeout = sys.argv[1], int(sys.argv[2]); argv = sys.argv[sys.argv.index('--') + 1:]
    OUT.mkdir(exist_ok=True)
    of, ef, sf = OUT / f'run-{label}.stdout.txt', OUT / f'run-{label}.stderr.txt', OUT / f'run-{label}.samples.jsonl'
    for f in (of, ef, sf): assert not f.exists(), f
    t0 = time.time(); base = tree_bytes(R)
    p = subprocess.Popen(argv, cwd=R, env=env(), stdin=subprocess.DEVNULL, stdout=open(of, 'wb'), stderr=open(ef, 'wb'), creationflags=0x4000 | 0x200)  # BELOW_NORMAL | NEW_PROCESS_GROUP
    tok = _start_token(p.pid)
    rec = {'label': label, 'argv': argv, 'cwd': R, 'pid': p.pid, 'start_token': tok, 'started_at': t0, 'root_bytes_before': base}
    print(json.dumps({'started': label, 'pid': p.pid, 'token': tok}), flush=True)
    low = 0; last = 0; outcome = None
    while p.poll() is None:
        time.sleep(2)
        now = time.time()
        if now - last >= 30:
            last = now
            try:
                idle = cpu_sample()['cpu_idle_cores']; o = obs()
                row = {'t': round(now - t0, 1), 'root_bytes': tree_bytes(R), 'idle_cores': round(idle, 2), 'obs': o}
                open(sf, 'a').write(json.dumps(row) + '\n')
                low = low + 1 if idle < 2 else 0
                if o or low >= 3: outcome = 'yielded:' + ('obs' if o else 'cpu'); break
            except Exception as e: open(sf, 'a').write(json.dumps({'sample_error': repr(e)}) + '\n')
        if now - t0 > timeout: outcome = 'timeout'; break
    if p.poll() is None:
        if _start_token(p.pid) == tok:
            subprocess.run(['taskkill', '/PID', str(p.pid), '/T', '/F'], capture_output=True)
            rec['stopped_by'] = 'taskkill tree after fresh pid+token check'
        try: p.wait(30)
        except Exception: pass
    rec.update(exit_code=p.poll(), outcome=outcome or ('ok' if p.returncode == 0 else 'error'), duration_s=round(time.time() - t0, 1), root_bytes_after=tree_bytes(R))
    rec['growth_bytes'] = rec['root_bytes_after'] - base
    rec['free_c_bytes'] = shutil.disk_usage('C:/').free
    (OUT / f'run-{label}.json').write_text(json.dumps(rec, indent=1) + '\n', encoding='utf-8')
    print(json.dumps({k: rec[k] for k in ('label', 'exit_code', 'outcome', 'duration_s', 'growth_bytes')}), flush=True)


main()
