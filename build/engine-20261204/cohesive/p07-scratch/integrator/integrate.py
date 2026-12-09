"""Fixed P07 integration of checked native child sources and byte-bound captured media."""
import hashlib,json,sys,zipfile
from pathlib import Path
sha=lambda b:hashlib.sha256(b).hexdigest()
MEDIA=('recipe.json','replay.json','project.html','project.json','Tub-Flight.mp4','frame-0.png','frame-112.png','frame-113.png','frame-149.png','report.json','capture-receipt.json')
def expected(p):
 if p.get('action')!='bundle' or p.get('args',{}):raise ValueError('fixed bundle action only')
 binding=json.loads((Path(p['input'])/'media-binding.json').read_bytes())
 media=Path(binding['path']);members={}
 if set(binding['files'])!=set(MEDIA):raise ValueError('incomplete native media binding')
 for n in MEDIA:
  data=(media/n).read_bytes()
  if sha(data)!=binding['files'][n]:raise ValueError('native media changed: '+n)
  members[n]=data
 refs={}
 for row in p['graph']['inputs']:
  for f in sorted((Path(row['path'])/'final').rglob('*')):
   if not f.is_file():continue
   name=f.name
   if name not in ('viewer.js','viewer.css'):continue
   if name in refs:raise ValueError('duplicate child contribution '+name)
   members[name]=f.read_bytes();refs[name]={k:row[k] for k in ('node','job_id','output_sha256')}
 if set(refs)!={'viewer.js','viewer.css'}:raise ValueError('both child contributions required')
 members['index.html']=b'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Tub Flight replay</title><link rel="stylesheet" href="viewer.css"><body><main><video id="clip" src="Tub-Flight.mp4" controls preload="metadata" playsinline aria-label="Tub Flight replay"></video><nav aria-label="Project files"><a href="project.html">Editable replay</a> <a href="recipe.json">Capture recipe</a></nav></main><script src="viewer.js"></script></body></html>'''
 man={'schema':'p07-media-review-v1','members':{n:sha(b) for n,b in members.items()},'inputs':refs,'graph_revision':p['graph']['revision'],'media_binding_sha256':sha((Path(p['input'])/'media-binding.json').read_bytes())}
 members['bundle-manifest.json']=json.dumps(man,indent=2,sort_keys=True).encode()
 return members,man
def body(p):
 members,man=expected(p)
 with zipfile.ZipFile(p['artifact'],'w',zipfile.ZIP_DEFLATED) as z:
  for n,b in members.items():z.writestr(n,b)
 print(json.dumps({'members':sorted(members),'native_editable':['project.html','project.json','recipe.json','replay.json']}))
def verify(p):
 members,man=expected(p)
 with zipfile.ZipFile(p['artifact']) as z:
  same=len(z.namelist())==len(members) and set(z.namelist())==set(members) and all(z.read(n)==b for n,b in members.items()) and z.testzip() is None
 print(json.dumps({'ok':same,'discrepancy':'' if same else 'integrated members differ from exact dependency/media bytes','facts':{'members':man['members'],'inputs':man['inputs'],'native_editable':True,'check':'exact-member reopen and source-byte equality; browser/semantic pixels separate'}}))
if __name__=='__main__':(body if sys.argv[1]=='body' else verify)(json.load(sys.stdin))
