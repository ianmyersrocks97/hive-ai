"""Owned-root only: sparse-checkout the planned build subset (dirs + root files) of the pinned commit FETCH_HEAD. Prints counts."""
import subprocess,json
R='C:/hive-work/opengame-native-04d426f'
g=lambda *a,inp=None: subprocess.run(['git','-C',R,*a],capture_output=True,input=inp)
assert g('rev-parse','FETCH_HEAD').stdout.decode().strip()=='04d426f094d2a77374c3f3307514343dc63d6c9b'
root=[l.split('\t',1)[1] for l in g('ls-tree','FETCH_HEAD').stdout.decode().splitlines() if ' blob ' in l]
dirs=['studio','mcp-ui','web','packages','scripts','shared','gateway','tracking','skills','docs/readme']
pat=['/'+f for f in root]+['/'+d+'/' for d in dirs]
r=g('sparse-checkout','set','--no-cone','--stdin',inp='\n'.join(pat).encode()); print('sparse rc',r.returncode,r.stderr.decode()[-200:])
c=g('checkout','FETCH_HEAD'); print('checkout rc',c.returncode,c.stderr.decode()[-300:])
print(json.dumps({'root_files':len(root),'dirs':dirs,'head':g('rev-parse','HEAD').stdout.decode().strip(),'status':g('status','--short').stdout.decode()[:300]}))
