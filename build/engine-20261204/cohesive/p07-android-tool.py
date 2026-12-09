"""Bounded source-to-debug-APK rehearsal; installation and UI are separate."""
import hashlib, json, os, subprocess, sys, time, zipfile
from pathlib import Path
from hive.storage import Store, _start_token
from hive import disk_admission as D

OUT=Path(__file__).resolve().parent
BASE=Path('C:/hive-work/p07-apps/android')
SOURCE=BASE/'source'
ORIGINAL=Path('D:/Repos/little-boyfriend-live')
JAVA=Path('C:/Tools/jdk-21')
SDK=Path('D:/Tools/Android')


def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def dump(p,v): Path(p).write_text(json.dumps(v,indent=2),encoding='utf-8')


def admitted():
    s=Store('C:/hive-work/demo/c5d')
    try:
        for name in ('p07-coordinator-admission.json','p07-apps-admission.json','p07-apps-supplement-admission.json'):
            a=json.loads((OUT/name).read_bytes());h=s.get(D.REC+a['rid'])
            if h['state']!='RESERVED' or _start_token(h['pid'])!=h['token']: raise RuntimeError('admission not live')
    finally:s.close()


def contract(packet):
    admitted()
    if packet.get('action')!='assemble' or packet.get('args',{}): raise ValueError('fixed assemble action only')
    recipe=json.loads((Path(packet['input'])/'recipe.json').read_bytes())
    if sha(BASE/'source-binding.json')!=recipe['source_binding_sha256']: raise ValueError('source binding changed')
    binding=json.loads((BASE/'source-binding.json').read_bytes())
    for n,v in binding['source_files'].items():
        if sha(SOURCE/n)!=v['sha256'] or sha(ORIGINAL/n)!=v['sha256']: raise ValueError('source changed '+n)
    if sha(SOURCE/'local.properties')!=recipe['local_properties_sha256']: raise ValueError('SDK recipe changed')
    artifact=Path(packet['artifact'])
    if artifact.name!='android-receipt.json' or artifact.is_symlink(): raise ValueError('wrong artifact')
    return artifact,recipe,binding


def execute(packet):
    artifact,recipe,binding=contract(packet);out=artifact.parent;out.mkdir(parents=True,exist_ok=True)
    if artifact.exists(): raise ValueError('retain prior attempt; do not overwrite accepted build')
    temp=BASE/'tmp';temp.mkdir(exist_ok=True)
    user=BASE/'android-user';user.mkdir(exist_ok=True)
    env=dict(os.environ,JAVA_HOME=str(JAVA),ANDROID_HOME=str(SDK),ANDROID_SDK_ROOT=str(SDK),
             ANDROID_USER_HOME=str(user),GRADLE_USER_HOME='C:/Users/ianmy/.gradle',
             TEMP=str(temp),TMP=str(temp),TMPDIR=str(temp),PYTHONDONTWRITEBYTECODE='1')
    env['PATH']=str(JAVA/'bin')+os.pathsep+env.get('PATH','')
    env.pop('ANDROID_SDK_HOME',None)
    argv=['cmd.exe','/d','/c',str(SOURCE/'gradlew.bat'),'--offline','--no-daemon','--stacktrace','--max-workers=2',
          '-Dorg.gradle.jvmargs=-Xmx2g -XX:MaxMetaspaceSize=512m','-Pandroid.builder.sdkDownload=false',
          'testDebugUnitTest','assembleDebug']
    identity_files=[JAVA/'bin/java.exe',JAVA/'release',SOURCE/'gradle/wrapper/gradle-wrapper.jar',
                    SOURCE/'gradle/wrapper/gradle-wrapper.properties',SDK/'build-tools/36.0.0/aapt.exe',
                    SDK/'build-tools/36.0.0/apksigner.bat',SDK/'cmake/3.31.6/bin/cmake.exe',
                    SDK/'ndk/29.0.14206865/source.properties',SDK/'platforms/android-37.0/package.xml']
    r=dict(schema='p07-android-native-build-v1',started_at=time.time(),argv=argv,cwd=str(SOURCE),
           source_binding_sha256=sha(BASE/'source-binding.json'),head=binding['head'],branch=binding['branch'],
           dirty=binding['dirty'],toolchain_files={str(p):sha(p) for p in identity_files},
           toolchain_scope='Named installed executables/metadata/wrapper identities; not a hash of every SDK/JDK byte',
           recipe=recipe,environment={k:env.get(k) for k in ('JAVA_HOME','ANDROID_HOME','ANDROID_SDK_ROOT','ANDROID_USER_HOME','ANDROID_SDK_HOME','GRADLE_USER_HOME','TEMP','TMP')},
           java_version=subprocess.run([str(JAVA/'bin/java.exe'),'-version'],env=env,capture_output=True,text=True).stderr,
           install='not attempted: device screenshot hub unavailable',update='not attempted',runtime='not checked',visual='not checked',
           target=dict(host='local',serial='emulator-5554',name='MYR5_Pixel_API35',physical=False))
    with (out/'gradle.stdout.txt').open('w',encoding='utf-8') as so,(out/'gradle.stderr.txt').open('w',encoding='utf-8') as se:
        p=subprocess.Popen(argv,cwd=SOURCE,env=env,stdout=so,stderr=se)
        r['process']=dict(pid=p.pid,token=_start_token(p.pid));dump(out/'build-start.json',r)
        r['exit']=p.wait()
    r['ended_at']=time.time();r['stdout_sha256']=sha(out/'gradle.stdout.txt');r['stderr_sha256']=sha(out/'gradle.stderr.txt')
    r['original_source_unchanged']=all(sha(ORIGINAL/n)==v['sha256'] for n,v in binding['source_files'].items())
    r['staged_source_unchanged']=all(sha(SOURCE/n)==v['sha256'] for n,v in binding['source_files'].items())
    apk=SOURCE/'app/build/outputs/apk/debug/app-debug.apk'
    if r['exit']==0 and apk.exists():
        r['apk']=dict(path=str(apk),sha256=sha(apk),bytes=apk.stat().st_size)
        r['badging']=subprocess.run([str(SDK/'build-tools/36.0.0/aapt.exe'),'dump','badging',str(apk)],env=env,capture_output=True,text=True).stdout
        cert=subprocess.run(['cmd.exe','/d','/c',str(SDK/'build-tools/36.0.0/apksigner.bat'),'verify','--verbose','--print-certs',str(apk)],env=env,capture_output=True,text=True)
        r['signature']=dict(exit=cert.returncode,stdout=cert.stdout,stderr=cert.stderr)
        results=SOURCE/'app/build/test-results/testDebugUnitTest'
        r['unit_test_xml']={str(p.relative_to(SOURCE)):sha(p) for p in sorted(results.glob('*.xml'))}
    dump(artifact,r)
    return dict(produced=str(artifact),exit=r['exit'],apk=r.get('apk'),install=r['install'])


def observe(packet):
    artifact,recipe,binding=contract(packet);r=json.loads(artifact.read_bytes())
    if r.get('schema')!='p07-android-native-build-v1' or r.get('recipe')!=recipe: raise ValueError('wrong build identity')
    if r.get('exit')!=0 or not r.get('apk'): return dict(ok=False,discrepancy='native offline build failed; retain logs',facts=dict(exit=r.get('exit'),install='not attempted',visual='not checked'))
    apk=Path(r['apk']['path'])
    if apk.resolve()!= (SOURCE/'app/build/outputs/apk/debug/app-debug.apk').resolve() or sha(apk)!=r['apk']['sha256']: raise ValueError('APK binding changed')
    if r['signature']['exit']!=0 or not r['original_source_unchanged'] or not r['staged_source_unchanged']: raise ValueError('build/check identity failed')
    if sha(artifact.parent/'gradle.stdout.txt')!=r['stdout_sha256'] or sha(artifact.parent/'gradle.stderr.txt')!=r['stderr_sha256']: raise ValueError('build logs changed')
    if any(sha(p)!=h for p,h in r['toolchain_files'].items()): raise ValueError('toolchain changed')
    import xml.etree.ElementTree as ET
    count=0
    for name,h in r['unit_test_xml'].items():
        p=SOURCE/name
        if sha(p)!=h: raise ValueError('test XML changed')
        tree=ET.parse(p).getroot()
        if int(tree.get('failures','0')) or int(tree.get('errors','0')): raise ValueError('unit check failure')
        count+=int(tree.get('tests','0'))
    if not count: raise ValueError('no unit checks executed')
    with zipfile.ZipFile(apk) as z:
        if z.testzip() is not None or 'AndroidManifest.xml' not in z.namelist(): raise ValueError('invalid APK archive')
    if "package: name='com.mominc.littleboyfriend' versionCode='8' versionName='0.8.0'" not in r['badging']: raise ValueError('unexpected package/version')
    return dict(ok=True,discrepancy='',facts=dict(source_to_apk=True,apk=r['apk'],unit_tests=count,
         install='not attempted',update='not attempted',runtime='not checked',visual='not checked',
         target=r['target'],scope='offline debug build only; no install/update/runtime/visual acceptance'))


if __name__=='__main__':
    packet=json.loads(sys.stdin.read());print(json.dumps({'execute':execute,'observe':observe}[sys.argv[1]](packet)))
