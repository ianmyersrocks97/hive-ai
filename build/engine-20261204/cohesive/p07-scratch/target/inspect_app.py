"""Read only the locally staged review page through its current HTTP server."""
import hashlib,json,sys,time,urllib.request
from pathlib import Path
URL='http://127.0.0.1:27107/'
def read(p):
    if p['action']!='inspect' or set(p.get('args',{}))!={'target','target_binding'}:raise ValueError('fixed bound target inspection only')
    source=Path(p['input'])/'index.html'
    data=urllib.request.urlopen(URL,timeout=5).read(1048577)
    if len(data)>1048576 or data!=source.read_bytes():raise ValueError('served page differs from staged input')
    return {'url':URL,'index_sha256':hashlib.sha256(data).hexdigest(),'target_binding':p['target_binding']}
def main():
    p=json.load(sys.stdin);facts=read(p)
    if sys.argv[1]=='body':
        Path(p['artifact']).write_text(json.dumps(facts|{'acquired_at':time.time()},indent=2),encoding='utf-8')
        print(json.dumps({'inspected':True}))
    elif sys.argv[1]=='verify':
        saved=json.loads(Path(p['artifact']).read_bytes());ok=all(saved.get(k)==v for k,v in facts.items())
        print(json.dumps({'ok':ok,'discrepancy':'' if ok else 'staged page or binding changed','facts':facts}))
    else:raise ValueError('body or verify required')
if __name__=='__main__':main()
