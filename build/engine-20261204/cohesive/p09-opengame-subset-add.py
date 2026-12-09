"""Owned-root only: add dirs (named by an actual build error) to the sparse set of the pinned commit. argv: dir..."""
import subprocess,sys,json
R='C:/hive-work/opengame-native-04d426f'
g=lambda *a,inp=None: subprocess.run(['git','-C',R,*a],capture_output=True,input=inp)
assert g('rev-parse','FETCH_HEAD').stdout.decode().strip()=='04d426f094d2a77374c3f3307514343dc63d6c9b'
cur=g('sparse-checkout','list').stdout.decode().split()
new=cur+['/'+d.strip('/')+'/' for d in sys.argv[1:]]
r=g('sparse-checkout','set','--no-cone','--stdin',inp='\n'.join(new).encode()); c=g('checkout','FETCH_HEAD')
print(json.dumps({'added':sys.argv[1:],'rc':[r.returncode,c.returncode],'err':c.stderr.decode()[-200:]}))
