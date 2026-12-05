"""Read-only independent checks of frozen HIVE acceptance artifacts; no dispatch."""
import argparse, hashlib, html.parser, json, os, pathlib, posixpath, sys, urllib.parse, zipfile
ROOT = pathlib.Path(__file__).resolve().parent
PUBLIC = frozenset('.html .css .js .mjs .json .xml .svg .png .webp .jpg .jpeg .gif .ico .woff .woff2 .ttf .mp4 .webm .mp3 .wav .ogg .wasm .map .txt'.split())
def sha(data): return hashlib.sha256(data).hexdigest()
def snapshot(root):
    result = {}
    for path in sorted(root.rglob('*')):
        rel = path.relative_to(root)
        if any(p.startswith('.') for p in rel.parts): continue
        if path.is_symlink(): raise ValueError('symlink refused')
        if path.is_file(): result[rel.as_posix()] = sha(path.read_bytes())
    return result
class Refs(html.parser.HTMLParser):
    def __init__(self): super().__init__(convert_charrefs=True); self.values=[]
    def handle_starttag(self, tag, attrs):
        self.values += [v.strip() for k,v in attrs if k.lower() in {'href','src','poster','data'} and v is not None]
def verify_audit(root, artifact):
    data=(root/'index.html').read_bytes(); facts=json.loads(artifact.with_name('audit.json').read_text(encoding='utf-8'))
    if facts['index_sha256'] != sha(data): raise ValueError('audit input SHA mismatch')
    parser=Refs(); parser.feed(data.decode('utf-8-sig')); expected={}; external=set()
    for raw in parser.values:
        u=urllib.parse.urlsplit(raw)
        if u.scheme or u.netloc or raw.startswith('//'): external.add(raw); continue
        if not u.path: continue
        decoded=urllib.parse.unquote(u.path, errors='strict')
        if '\\' in decoded or '\x00' in decoded: raise ValueError('unsafe input reference')
        normalized=posixpath.normpath(decoded.lstrip('/') if decoded.startswith('/') else decoded)
        if normalized=='..' or normalized.startswith('../'): path,status='out-of-scope','escaping'
        elif any(part.startswith('.') for part in pathlib.PurePosixPath(normalized).parts): path,status='hidden','excluded'
        else:
            candidate=root.joinpath(*pathlib.PurePosixPath(normalized).parts)
            if candidate.is_dir(): candidate=candidate/'index.html'
            path=candidate.relative_to(root).as_posix(); status='present' if candidate.is_file() else 'missing'
        expected[raw]=(path,status)
    actual={r['reference']:(r['path'],r['status']) for r in facts['references'] if r['source']=='html'}
    if actual!=expected or set(facts['external'])!=external: raise ValueError('HTML reference audit differs from independent parser')
    if not artifact.read_text(encoding='utf-8').startswith('# Site audit'): raise ValueError('audit markdown missing')
    return {'independent_html_references':len(expected),'external_references':len(external),'css_scope':'production observer only'}
def verify_zip(root, artifact):
    expected={p.relative_to(root).as_posix():p.read_bytes() for p in root.rglob('*') if p.is_file() and not p.is_symlink() and not any(x.startswith('.') for x in p.relative_to(root).parts) and p.suffix.lower() in PUBLIC}
    with zipfile.ZipFile(artifact) as z:
        names=z.namelist()
        if len(names)!=len(set(names)) or set(names)!=set(expected) or z.testzip() is not None: raise ValueError('ZIP paths, duplicates or CRC differ')
        if any(z.read(k)!=v for k,v in expected.items()): raise ValueError('ZIP bytes differ')
    return {'zip_entries':len(expected),'zip_bytes_match':True}
def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--case',choices=['A','B-memory','B-control','C']); parser.add_argument('--job-record',type=pathlib.Path); parser.add_argument('--check-freeze',action='store_true');args=parser.parse_args()
    freeze=json.loads((ROOT/'freeze.json').read_text(encoding='utf-8'))
    for name, expected in freeze['files'].items():
        if sha((ROOT/name).read_bytes())!=expected: raise ValueError('frozen file changed: '+name)
    for case in freeze['inputs'].values():
        if snapshot(pathlib.Path(case['path']))!=case['files']: raise ValueError('frozen input changed: '+case['path'])
    if args.check_freeze and not args.case: print(json.dumps({'freeze_valid':True}));return
    if not args.case or not args.job_record: parser.error('--case and --job-record required')
    data=args.job_record.read_bytes(); job=json.loads(data.decode('utf-16' if data.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8-sig'))
    contract=json.loads((ROOT/(args.case+'.json')).read_text(encoding='utf-8')); src=pathlib.Path(contract['input'])
    if job.get('state')!='VERIFIED' or job.get('goal')!=contract['goal']: raise ValueError('wrong or unverified work order')
    ref=job.get('definition_ref',''); parts=pathlib.PurePosixPath(ref)
    if len(parts.parts)!=2 or parts.parts[0]!='artifacts' or len(parts.stem)!=64 or parts.suffix!='.json': raise ValueError('invalid definition reference')
    raw=(pathlib.Path('C:/hive-work/demo/c5d')/ref).read_bytes()
    if sha(raw)!=parts.stem: raise ValueError('definition hash mismatch')
    actual_order=json.loads(raw)['order']; expected_order={**contract,'schema':'hive-work-order-v1','input':str(src.absolute())}
    if actual_order != expected_order: raise ValueError('job definition differs from frozen contract')
    expected_caps=[s['capability'] for s in contract['steps']]
    if [s['capability'] for s in job['steps']]!=expected_caps: raise ValueError('capability sequence differs')
    results=[]
    for step in job['steps']:
        artifact=pathlib.Path(step['accepted'])
        job_root=(pathlib.Path('C:/hive-work/demo/c5d/output/workorders')/job['job_id']).resolve()
        if not artifact.resolve().is_relative_to(job_root) or snapshot(artifact.parent)!=step['output_manifest']:
            raise ValueError('accepted output location or manifest differs')
        results.append(verify_audit(src,artifact) if step['capability']=='site.audit' else verify_zip(src,artifact))
    print(json.dumps({'case':args.case,'job_id':job['job_id'],'verified':True,'independent_checks':results,'retrieved':job.get('composition',{}).get('retrieved',[]),'decisions':job.get('composition',{}).get('decisions',[]),'usage':job.get('usage',{})},indent=2))
if __name__=='__main__': main()
