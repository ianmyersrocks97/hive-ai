"""Read-only exact-byte auditor for one sustained campaign; never dispatches."""
import collections, hashlib, json, pathlib, sqlite3, sys, zipfile
P=pathlib.Path(__file__).resolve().parent
STORE=pathlib.Path('C:/hive-work/demo/c5d')
PUBLIC=set('.html .css .js .mjs .json .xml .svg .png .webp .jpg .jpeg .gif .ico .woff .woff2 .ttf .mp4 .webm .mp3 .wav .ogg .wasm .map .txt'.split())
def sha(b): return hashlib.sha256(b).hexdigest()
def files(root):
 out={}
 for f in root.rglob('*'):
  rel=f.relative_to(root)
  if any(x.startswith('.') for x in rel.parts): continue
  if f.is_symlink(): raise ValueError('linked file '+str(f))
  if f.is_file():out[rel.as_posix()]=f.read_bytes()
 return out
def main():
 campaign=json.loads((P/'campaign.json').read_text(encoding='utf8')); events=[json.loads(l) for l in (P/'events.jsonl').read_text(encoding='utf8').splitlines() if l]; submitted=[x for x in events if x.get('type')=='submitted']; final='--final' in sys.argv
 if final and (not campaign.get('finished_at') or not any(x.get('type')=='submission_window_closed' for x in events)): raise ValueError('window has not closed')
 if final and campaign.get('submission_count') != len(submitted): raise ValueError('campaign submission count differs from event cohort')
 assert len({x['job_id'] for x in submitted})==len(submitted)
 snapshots={}; errors=[]; counts=collections.Counter(); checked=members=0
 db=sqlite3.connect('file:C:/hive-work/demo/c5d/hive.sqlite3?mode=ro',uri=True)
 for row in submitted:
  jid=row['job_id']
  try:
   root=pathlib.Path(row['source_snapshot']); key=str(root)
   if key not in snapshots:
    source=files(root); hashes={k:sha(v) for k,v in source.items()};snapshots[key]=(source,sha(json.dumps(hashes,sort_keys=True,separators=(',',':')).encode()),sum(map(len,source.values())))
   source,digest,size=snapshots[key]; assert digest==row['source_sha256'] and size==row['source_bytes'], 'source receipt mismatch'
   x=db.execute('select value from kv where key=?',('workorder/job/'+jid,)).fetchone();assert x, 'missing job';j=json.loads(x[0]); counts[j['state']]+=1
   ref=j['definition_ref']; data=(STORE/ref).read_bytes();assert sha(data)==pathlib.Path(ref).stem,'definition hash';definition=json.loads(data);assert definition['input_manifest']=={k:sha(v) for k,v in source.items()},'definition input mismatch'
   contract=json.loads(pathlib.Path(row['contract']).read_text(encoding='utf8'));expected={**contract,'schema':'hive-work-order-v1','input':str(pathlib.Path(contract['input']).absolute())};assert definition['order']==expected,'definition contract mismatch'
   if j['state']!='VERIFIED':
    if final: errors.append({'job_id':jid,'error':'state '+j['state']})
    continue
   assert j['lease'] is None,'terminal lease'; found=0
   for step in j['steps']:
    a=pathlib.Path(step['accepted']);base=(STORE/'output/workorders'/jid).resolve();assert a.resolve().is_relative_to(base),'output path';actual=files(a.parent);assert {k:sha(v) for k,v in actual.items()}==step['output_manifest'],'manifest mismatch'
    if step['capability']=='site.preview':
     expected_zip={k:v for k,v in source.items() if pathlib.PurePosixPath(k).suffix.lower() in PUBLIC}
     with zipfile.ZipFile(a) as z:
      names=z.namelist();assert len(names)==len(set(names)) and set(names)==set(expected_zip) and z.testzip() is None,'ZIP paths/CRC'
      assert all(z.read(k)==v for k,v in expected_zip.items()),'ZIP content';members+=len(names);found+=1
   assert found==1,'missing preview';checked+=1
  except Exception as e: errors.append({'job_id':jid,'error':type(e).__name__+': '+str(e)})
 db.close();result={'window_finished':bool(campaign.get('finished_at')),'submitted':len(submitted),'source_snapshots':len(snapshots),'unique_source_hashes':len({x['source_sha256'] for x in submitted}),'repeated_submissions':sum(bool(x['repeated_source_content']) for x in submitted),'states':dict(counts),'verified_artifacts_checked':checked,'zip_members_checked':members,'errors':errors,'final':final,'scope':'85-minute cohort only; excludes separate burst, acceptance and recovery fixtures'};print(json.dumps(result,indent=2));return 1 if errors else 0
if __name__=='__main__':sys.exit(main())
