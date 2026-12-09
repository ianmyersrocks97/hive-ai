"""Package the sole prior accepted native capture; reopen and compare exact bytes."""
import hashlib,json,sys,zipfile
from pathlib import Path
FILES=('recipe.json','replay.json','project.html','project.json','Tub-Flight.mp4','frame-0.png','frame-112.png','frame-113.png','frame-149.png','report.json','capture-receipt.json')
def expected(p):
    if p['action']!='package' or p.get('args',{}):raise ValueError('fixed package action only')
    if len(p.get('prior_artifacts',[]))!=1:raise ValueError('exactly one accepted capture required')
    prior=Path(p['prior_artifacts'][0])
    if prior.name!='capture-receipt.json':raise ValueError('wrong capture artifact')
    data={n:(prior.parent/n).read_bytes() for n in FILES}
    if json.loads(data['recipe.json'])!=json.loads((Path(p['input'])/'recipe.json').read_bytes()):raise ValueError('capture input changed')
    hashes={n:hashlib.sha256(b).hexdigest() for n,b in data.items()}
    data['bundle-manifest.json']=json.dumps({'schema':'p07-native-capture-bundle-v1','source_artifact':str(prior),'members':hashes},sort_keys=True,indent=2).encode()
    return data
def main():
    p=json.load(sys.stdin);members=expected(p)
    if sys.argv[1]=='body':
        with zipfile.ZipFile(p['artifact'],'w',zipfile.ZIP_DEFLATED) as z:
            for n,b in members.items():z.writestr(n,b)
        print(json.dumps({'packaged':len(members),'native_editable':True}))
    elif sys.argv[1]=='verify':
        with zipfile.ZipFile(p['artifact']) as z:
            ok=len(z.namelist())==len(members) and set(z.namelist())==set(members) and z.testzip() is None and all(z.read(n)==b for n,b in members.items())
        print(json.dumps({'ok':ok,'discrepancy':'' if ok else 'member or byte mismatch','facts':{'members':len(members),'native_editable':['project.html','project.json','recipe.json','replay.json'],'exact_bytes':ok}}))
    else:raise ValueError('body or verify required')
if __name__=='__main__':main()
