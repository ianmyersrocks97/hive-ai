"""Fixed local OBS rehearsal on an admitted portable copy; legacy tool packet."""
import base64, ctypes, hashlib, json, os, shutil, socket, subprocess, sys, time, uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'scripts'))
from resource_profile import Obs
from hive.storage import Store, _start_token
from hive import disk_admission as D

BASE = Path('C:/hive-work/p07-apps/obs')
NATIVE = BASE / 'portable'
EXE = NATIVE / 'bin/64bit/obs64.exe'
ORIGINAL = Path('C:/Users/ianmy/AppData/Roaming/obs-studio')
PORT = 27071
SESSION = BASE / 'current-owned-session.json'


class StaleApplication(ValueError): pass


class GuardedObs:
    def __init__(self, native, identity): self.native, self.identity = native, identity

    def request(self, kind, data=None):
        current = json.loads(SESSION.read_bytes())
        if current != self.identity or _start_token(current['pid']) != current['token']:
            raise StaleApplication('stale application session generation')
        command = "@(Get-NetTCPConnection -LocalPort " + str(PORT) + " -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique) | ConvertTo-Json -Compress"
        raw = subprocess.check_output(['powershell','-NoProfile','-NonInteractive','-Command',command], text=True).strip()
        owners = json.loads(raw) if raw else []
        if not isinstance(owners,list): owners=[owners]
        if set(owners) != {current['pid']}: raise StaleApplication('listener ownership changed')
        if sha(EXE) != current['exe_sha256']: raise StaleApplication('native executable changed')
        if kind in ('CreateInput','StartRecord'):
            if sha(current['input_image']) != current['input_sha256']: raise StaleApplication('input changed before application effect')
            admitted()
        return self.native.request(kind, data)

    def close(self): self.native.close()


class ExclusiveSession:
    def __enter__(self):
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.CreateMutexW.restype=ctypes.c_void_p
        self.kernel=kernel; self.handle=kernel.CreateMutexW(None,True,'Local\\HIVE_P07_OBS_portable')
        if not self.handle: raise ctypes.WinError(ctypes.get_last_error())
        if ctypes.get_last_error()==183:
            kernel.CloseHandle(ctypes.c_void_p(self.handle)); self.handle=None
            raise RuntimeError('another coordinator owns the portable OBS recipe')
        try:
            for p in BASE.glob('owned-process-*.json'):
                old=json.loads(p.read_bytes())
                if old.get('token') and _start_token(old['pid']) == old['token']:
                    raise RuntimeError('prior owned OBS remains live; reconcile '+str(old['pid']))
            with socket.socket() as sock:
                if sock.connect_ex(('127.0.0.1',PORT))==0: raise RuntimeError('portable port already owned before configuration')
            return self
        except BaseException:
            self.__exit__(None,None,None); raise

    def __exit__(self,*_):
        if self.handle:
            self.kernel.ReleaseMutex(ctypes.c_void_p(self.handle)); self.kernel.CloseHandle(ctypes.c_void_p(self.handle)); self.handle=None


def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def dump(p, v): Path(p).write_text(json.dumps(v, indent=2), encoding='utf-8')
def at(): return time.time()


def admitted():
    s = Store('C:/hive-work/demo/c5d')
    try:
        for name in ('p07-coordinator-admission.json', 'p07-apps-admission.json', 'p07-apps-supplement-admission.json'):
            a = json.loads((OUT / name).read_bytes()); h = s.get(D.REC + a['rid'])
            if not h or h['state'] != 'RESERVED' or _start_token(h['pid']) != h['token']:
                raise RuntimeError('admission owner not live: ' + name)
    finally: s.close()


def original_equal(binding):
    old = binding['original_configuration_hashes']
    names = {p.relative_to(ORIGINAL).as_posix() for p in ORIGINAL.rglob('*') if p.is_file()}
    return names == set(old) and all(sha(ORIGINAL / n) == v['sha256'] for n, v in old.items())


def contract(packet):
    admitted()
    if packet.get('action') != 'rehearse' or packet.get('args', {}): raise ValueError('fixed rehearse action only')
    inp, artifact = Path(packet['input']), Path(packet['artifact'])
    if inp.is_symlink() or artifact.is_symlink() or artifact.name != 'obs-receipt.json': raise ValueError('unsafe packet paths')
    recipe = json.loads((inp / 'recipe.json').read_bytes())
    image = inp / 'preview.png'
    if image.is_symlink() or sha(image) != recipe['image_sha256']: raise ValueError('image changed')
    binding = json.loads((BASE / 'source-binding-v2.json').read_bytes())
    for n, v in binding['files'].items():
        if sha(NATIVE / n) != v['sha256']: raise ValueError('native portable source changed: ' + n)
    if not original_equal(binding): raise ValueError('original OBS configuration changed since baseline')
    from PIL import Image
    with Image.open(image) as im:
        if im.size != (720, 1280): raise ValueError('expected preserved portrait preview')
    return inp, artifact, recipe, binding


def prepare(output):
    cfg = NATIVE / 'config/obs-studio'
    profile = cfg / 'basic/profiles/P07'; profile.mkdir(parents=True, exist_ok=True)
    scenes = cfg / 'basic/scenes'; scenes.mkdir(parents=True, exist_ok=True)
    websocket = cfg / 'plugin_config/obs-websocket'; websocket.mkdir(parents=True, exist_ok=True)
    secret = os.urandom(24).hex()
    dump(websocket / 'config.json', dict(server_enabled=True, server_port=PORT, auth_required=True,
                                       server_password=secret, alerts_enabled=False, first_load=False))
    (NATIVE / 'portable_mode.txt').write_text('', encoding='utf-8')
    (cfg / 'global.ini').write_text('[General]\nEnableAutoUpdates=false\nBrowserHWAccel=false\nLastVersion=537001986\n', encoding='utf-8')
    (cfg / 'user.ini').write_text('[General]\nFirstRun=true\nConfirmOnExit=false\nWarnedAboutClosingDocks=true\n'
        '[Basic]\nProfile=P07\nProfileDir=P07\nSceneCollection=P07\nSceneCollectionFile=P07\nConfigOnNewProfile=false\n', encoding='utf-8')
    (profile / 'basic.ini').write_text('[General]\nName=P07\n[Output]\nMode=Simple\n'
        '[SimpleOutput]\nFilePath=' + str(output.resolve()) + '\nRecFormat2=mkv\nRecQuality=Small\nRecEncoder=x264\n'
        'StreamEncoder=x264\nVBitrate=2500\nABitrate=128\nUseAdvanced=false\nRecRB=false\n'
        '[Video]\nBaseCX=720\nBaseCY=1280\nOutputCX=720\nOutputCY=1280\nFPSType=0\nFPSCommon=30\n'
        'ColorFormat=NV12\nColorSpace=709\nColorRange=Partial\n[Audio]\nSampleRate=48000\nChannelSetup=Stereo\n', encoding='utf-8')
    scene = dict(name='P07', sources=[dict(name='P07', id='scene', settings=dict(items=[]))], groups=[],
                 scene_order=[dict(name='P07')], current_scene='P07', current_program_scene='P07',
                 current_transition='Fade', transition_duration=0, transitions=[], quick_transitions=[],
                 saved_projectors=[], preview_locked=False, modules={}, version=2)
    for key in ('DesktopAudioDevice1','DesktopAudioDevice2','AuxAudioDevice1','AuxAudioDevice2','AuxAudioDevice3','AuxAudioDevice4'):
        scene[key] = None
    dump(scenes / 'P07.json', scene)
    return secret


def launch(secret, image, expected_exe, expected_input):
    admitted()
    if sha(EXE)!=expected_exe or sha(image)!=expected_input: raise StaleApplication('accepted launch input or native executable changed')
    with socket.socket() as sock:
        if sock.connect_ex(('127.0.0.1', PORT)) == 0: raise RuntimeError('portable OBS port already owned')
    info = subprocess.STARTUPINFO(); info.dwFlags |= subprocess.STARTF_USESHOWWINDOW; info.wShowWindow = 0
    temp = Path('C:/hive-work/p07-apps/tmp/obs'); temp.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp), PYTHONDONTWRITEBYTECODE='1')
    argv = [str(EXE), '--portable', '--profile', 'P07', '--collection', 'P07', '--scene', 'P07',
            '--minimize-to-tray', '--disable-updater', '--only-bundled-plugins', '--disable-missing-files-check']
    identity=None
    proc = subprocess.Popen(argv, cwd=EXE.parent, env=env, startupinfo=info, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        token=_start_token(proc.pid)
        if not token: raise RuntimeError('new native process start token unavailable')
        identity = dict(pid=proc.pid, token=token, argv=argv, started_at=at(),
                        generation=uuid.uuid4().hex, exe_sha256=expected_exe,
                        input_image=str(image.resolve()), input_sha256=expected_input)
        dump(BASE / ('owned-process-' + str(proc.pid) + '.json'), identity)
        dump(SESSION, identity)
        deadline = time.monotonic() + 35
        while proc.poll() is None and time.monotonic() < deadline:
            try:
                native=Obs.connect(port=PORT,password=secret,timeout=2)
                guarded=GuardedObs(native,identity)
                try: guarded.request('GetVersion')
                except BaseException:
                    native.close(); raise
                return proc,identity,guarded
            except (OSError, ConnectionError): time.sleep(.25)
        raise RuntimeError('owned OBS did not expose its isolated websocket')
    except BaseException as exc:
        failure=dict(identity=identity,error=repr(exc),at=at())
        try:
            if identity is None:
                # Popen owns the OS process handle: no PID/name lookup can target another process.
                if proc.poll() is None: proc.terminate()
                failure['exit']=dict(pid=proc.pid,code=proc.wait(timeout=20),exited=True,method='failed-launch owned Popen handle')
            else: failure['exit']=close_owned(proc,identity)
        finally: dump(BASE/('launch-failure-'+str(proc.pid)+'.json'),failure)
        raise


def close_owned(proc, identity):
    if proc.poll() is not None: return dict(pid=proc.pid, exited=True, code=proc.returncode)
    if _start_token(proc.pid) != identity['token']: raise RuntimeError('OBS owner identity changed')
    callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def callback(hwnd, _):
        pid = ctypes.c_ulong(); ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == proc.pid: ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)
        return True
    ctypes.windll.user32.EnumWindows(callback_type(callback), 0)
    try: code = proc.wait(timeout=20)
    except subprocess.TimeoutExpired: raise RuntimeError('owned OBS did not exit; keep its admission and reconcile')
    return dict(pid=proc.pid, token=identity['token'], exited=True, code=code, ended_at=at())


def screen(obs, output):
    data = obs.request('GetSourceScreenshot', dict(sourceName='P07', imageFormat='png', imageWidth=720, imageHeight=1280))
    raw = base64.b64decode(data['imageData'].split(',', 1)[1]); Path(output).write_bytes(raw)
    return dict(path=str(output), sha256=sha(output), captured_at=at(), method='OBS GetSourceScreenshot actual composed scene')


def readback(obs, image):
    settings=obs.request('GetInputSettings',dict(inputName='Accepted P02 portrait'))
    expected=str(image.resolve())
    if settings['inputKind'] != 'image_source' or str(Path(settings['inputSettings']['file']).resolve()) != expected:
        raise ValueError('source settings differ from bound file')
    items=obs.request('GetSceneItemList',dict(sceneName='P07'))['sceneItems']
    if len(items)!=1 or items[0]['sourceName']!='Accepted P02 portrait' or not items[0]['sceneItemEnabled']:
        raise ValueError('unexpected scene membership')
    return dict(settings=settings,items=items,input_sha256=sha(image))


def _execute(packet):
    inp, artifact, recipe, binding = contract(packet); output = artifact.parent; output.mkdir(parents=True, exist_ok=True)
    secret = prepare(output)
    receipt = dict(schema='p07-isolated-obs-v1', input_image_sha256=recipe['image_sha256'], native_exe_sha256=sha(EXE),
                   started_at=at(), native_root=str(NATIVE), original_configuration_equal_before=True,
                   original_owner_policy='Separate portable profile/collection, no camera/mic/desktop capture, no streaming')
    expected_exe=binding['files']['bin/64bit/obs64.exe']['sha256']
    proc, ident, obs = launch(secret,inp/'preview.png',expected_exe,recipe['image_sha256']); receipt['first_launch'] = ident
    try:
        receipt['version'] = obs.request('GetVersion')
        receipt['initial_inputs'] = obs.request('GetInputList')['inputs']
        if receipt['initial_inputs']: raise ValueError('unexpected input in isolated empty scene')
        obs.request('CreateInput', dict(sceneName='P07', inputName='Accepted P02 portrait', inputKind='image_source',
                    inputSettings=dict(file=str((inp / 'preview.png').resolve())), sceneItemEnabled=True))
        receipt['scene'] = obs.request('GetCurrentProgramScene')
        receipt['inputs'] = obs.request('GetInputList')
        receipt['input_readback']=readback(obs,inp/'preview.png')
        if receipt['scene']['currentProgramSceneName'] != 'P07': raise ValueError('wrong scene')
        time.sleep(1)
        receipt['capture'] = screen(obs, output / 'obs-scene.png')
        receipt['stream_before'] = obs.request('GetStreamStatus')
        if receipt['stream_before']['outputActive']: raise ValueError('unexpected streaming state')
        obs.request('StartRecord'); receipt['record_started_at'] = at()
        time.sleep(5)
        stopped = obs.request('StopRecord'); receipt['record_stopped_at'] = at()
        video = Path(stopped['outputPath'])
        if video.resolve().parent != output.resolve(): raise ValueError('unexpected recording destination')
        receipt['native_recording'] = dict(path=str(video), copy_policy='copy only after the owned recorder exits and closes its muxer')
        receipt['record_after'] = obs.request('GetRecordStatus'); receipt['stream_after'] = obs.request('GetStreamStatus')
    finally:
        try: obs.close()
        finally:
            try: receipt['first_exit'] = close_owned(proc, ident)
            finally: dump(output / 'obs-progress.json', receipt)
    target = output / 'obs-rehearsal.mkv'
    if not video.is_file() or video.stat().st_size == 0: raise ValueError('closed native recording is empty')
    shutil.copyfile(video, target)
    receipt['video'] = dict(path=str(target), sha256=sha(target), bytes=target.stat().st_size)
    stale=obs
    proc, ident, obs = launch(secret,inp/'preview.png',expected_exe,recipe['image_sha256']); receipt['reopen_launch'] = ident
    try:
        receipt['reopened_scene'] = obs.request('GetCurrentProgramScene')
        receipt['reopened_inputs'] = obs.request('GetInputList')
        receipt['reopened_readback']=readback(obs,inp/'preview.png')
        before=obs.request('GetInputList')
        try: stale.request('CreateInput',dict(sceneName='P07',inputName='must-not-exist-stale',inputKind='image_source',inputSettings={},sceneItemEnabled=True))
        except StaleApplication as exc: receipt['stale_action_refused']=dict(reason=str(exc),attempted_at=at(),old_generation=stale.identity['generation'],current_generation=ident['generation'])
        else: raise ValueError('stale action reached reconnected application')
        receipt['stale_action_state_unchanged']=before==obs.request('GetInputList')
        time.sleep(.5); receipt['reopen_capture'] = screen(obs, output / 'obs-reopened.png')
        receipt['reopened_record_state'] = obs.request('GetRecordStatus')
    finally:
        try: obs.close()
        finally: receipt['reopen_exit'] = close_owned(proc, ident)
    shutil.copyfile(NATIVE / 'config/obs-studio/basic/scenes/P07.json', output / 'P07.scene.json')
    shutil.copyfile(NATIVE / 'config/obs-studio/basic/profiles/P07/basic.ini', output / 'P07.profile.ini')
    receipt['original_configuration_equal_after'] = original_equal(binding)
    receipt['ended_at'] = at()
    receipt['outputs'] = {n:sha(output/n) for n in ('obs-rehearsal.mkv','obs-scene.png','obs-reopened.png','P07.scene.json','P07.profile.ini')}
    dump(artifact, receipt)
    return dict(produced=str(artifact), native='OBS portable isolated local recording')


def execute(packet):
    admitted()
    with ExclusiveSession(): return _execute(packet)


def observe(packet):
    inp, artifact, recipe, binding = contract(packet); r = json.loads(artifact.read_bytes()); output = artifact.parent
    if r['schema'] != 'p07-isolated-obs-v1' or r['input_image_sha256'] != recipe['image_sha256']: raise ValueError('receipt binding changed')
    if any(sha(output/n) != h for n,h in r['outputs'].items()): raise ValueError('output changed')
    if not r['original_configuration_equal_after'] or not r['first_exit']['exited'] or not r['reopen_exit']['exited']: raise ValueError('ownership unresolved')
    if r['record_after']['outputActive'] or r['stream_after']['outputActive'] or r['reopened_record_state']['outputActive']: raise ValueError('unexpected active output')
    if r['reopened_scene']['currentProgramSceneName'] != 'P07': raise ValueError('reopen scene mismatch')
    if not r.get('stale_action_refused') or not r.get('stale_action_state_unchanged'): raise ValueError('reconnect stale action not refused')
    if r['input_readback']['input_sha256']!=recipe['image_sha256'] or r['reopened_readback']['input_sha256']!=recipe['image_sha256']: raise ValueError('reopen input changed')
    cfg = json.loads(Path('C:/Users/ianmy/AppData/Local/MOM-Consolidation-20261203/runtime.json').read_bytes())
    video = output/'obs-rehearsal.mkv'
    p = subprocess.run([cfg['ffprobe'],'-v','error','-show_streams','-show_format','-of','json',str(video)],capture_output=True,check=True,text=True)
    probe=json.loads(p.stdout); vs=[s for s in probe['streams'] if s['codec_type']=='video']
    if len(vs)!=1 or (vs[0]['width'],vs[0]['height'])!=(720,1280) or float(probe['format']['duration'])<4: raise ValueError('recording format/duration')
    subprocess.run([cfg['ffmpeg'],'-v','error','-xerror','-i',str(video),'-f','null','-'],capture_output=True,check=True)
    from PIL import Image, ImageChops, ImageStat
    expected=Image.open(inp/'preview.png').convert('RGB')
    errors={}
    for n in ('obs-scene.png','obs-reopened.png'):
        actual=Image.open(output/n).convert('RGB'); error=sum(ImageStat.Stat(ImageChops.difference(actual,expected)).mean)/3
        errors[n]=error
        if error>8: raise ValueError('OBS composition pixels differ from preserved source')
    decoded=subprocess.run([cfg['ffmpeg'],'-v','error','-ss','1','-i',str(video),'-frames:v','1','-f','rawvideo','-pix_fmt','rgb24','pipe:1'],capture_output=True,check=True).stdout
    actual=Image.frombytes('RGB',(720,1280),decoded)
    errors['decoded_video']=sum(ImageStat.Stat(ImageChops.difference(actual,expected)).mean)/3
    if errors['decoded_video']>10: raise ValueError('recorded pixels differ from source')
    return dict(ok=True,discrepancy='',facts=dict(full_decode=True,mean_rgb_errors=errors,scene_reopened=True,
                duration=float(probe['format']['duration']),original_configuration_equal=True,
                native_editable=['P07.scene.json','P07.profile.ini'],coexistence='not evaluated; Prompt10 remains'))


if __name__=='__main__':
    packet=json.loads(sys.stdin.read()); fn={'execute':execute,'observe':observe}[sys.argv[1]]
    print(json.dumps(fn(packet)))
