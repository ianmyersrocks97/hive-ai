"""Fresh bounded review scenario. No accepted effect or original input is replayed."""
import datetime, hashlib, json, os, shutil, subprocess, time, zipfile
from pathlib import Path
from hive import disk_admission as D
from hive.storage import Store, _start_token

OUT=Path(__file__).resolve().parent
BASE=Path('C:/hive-work/p08-apps')
FFMPEG=Path('C:/Users/ianmy/AppData/Local/Microsoft/WinGet/Packages/Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe/ffmpeg-9.0-full_build/bin/ffmpeg.EXE')
RECIPE={'schema':'p08-cue-clip-v1','width':320,'height':240,'fps':30,'duration_s':6,
 'scenes':[{'start_s':0,'end_s':2,'color':'#d22b4c','label':'ONE'},
           {'start_s':2,'end_s':4,'color':'#1ba78b','label':'TWO'},
           {'start_s':4,'end_s':6,'color':'#435bd9','label':'THREE'}],
 'lineage_group':'p08-generated-cue-review-1', 'classification':'controlled fresh workload motivated by retained real P07 transport failure'}

HTML='''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Fresh cue replay</title><link rel="stylesheet" href="viewer.css"><main><h1>Fresh cue replay</h1>
<p>Six seconds. Three cues. Pause and inspect any moment.</p><video id="replay-video" playsinline preload="auto" aria-label="Cue replay"></video>
<div class="controls"><button id="replay-play" disabled>Play</button><button id="replay-pause" disabled>Pause</button><button id="replay-restart" disabled>Restart</button></div>
<label for="replay-seek">Position</label><input id="replay-seek" type="range" min="0" max="6" step="0.01" value="0" disabled>
<p id="replay-status" role="status">Preparing replay…</p><p><a href="project.html">Editable replay</a> · <a href="recipe.json">Recipe</a></p></main><script src="loader.js"></script><script src="viewer.js"></script></html>'''
CSS='''*{box-sizing:border-box}body{margin:0;background:#10131e;color:#eef1fa;font:17px/1.5 system-ui,sans-serif}main{max-width:680px;margin:32px auto;padding:20px}h1{font-size:clamp(25px,7vw,38px);line-height:1.1}video,canvas{display:block;width:100%;max-width:480px;aspect-ratio:4/3;background:#020305;border-radius:12px;margin:20px auto}button{padding:12px 18px;min-height:44px;font:inherit;border:0;border-radius:8px;background:#a991ff;color:#100d1d}button:disabled{opacity:.45}.controls{display:flex;flex-wrap:wrap;gap:10px}input[type=range]{display:block;width:100%;min-height:44px}a{color:#bfaeff}textarea{width:100%;min-height:180px}#replay-status{min-height:1.5em}@media(max-width:400px){main{margin:8px auto;padding:16px}}'''
JS='''"use strict";
const video=document.querySelector('#replay-video'),seek=document.querySelector('#replay-seek'),status=document.querySelector('#replay-status');
const play=document.querySelector('#replay-play'),pause=document.querySelector('#replay-pause'),restart=document.querySelector('#replay-restart');
const t0=performance.now();window.p08Metrics={ready_ms:null,method:window.p08Method,bytes_fetched:null};
function show(){seek.value=String(video.currentTime);status.textContent=(video.paused?'Paused':'Playing')+' · '+video.currentTime.toFixed(2)+' / '+video.duration.toFixed(2)+' seconds';}
video.addEventListener('timeupdate',show);video.addEventListener('seeked',show);video.addEventListener('pause',show);video.addEventListener('play',show);
play.addEventListener('click',()=>video.play().catch(e=>{status.textContent=e.message;}));pause.addEventListener('click',()=>video.pause());restart.addEventListener('click',()=>{video.pause();video.currentTime=0;show();});
seek.addEventListener('input',()=>{video.currentTime=Number(seek.value);});
video.addEventListener('loadeddata',()=>{video.pause();seek.max=String(video.duration);for(const x of [play,pause,restart,seek])x.disabled=false;window.p08Metrics.ready_ms=performance.now()-t0;show();},{once:true});
video.addEventListener('error',()=>{status.textContent='Replay could not load';});
window.p08Load(video).catch(e=>{status.textContent='Replay unavailable: '+e.message;});
'''
DIRECT='''window.p08Method='range-http';window.p08Load=async(video)=>{video.src='replay.mp4';video.load();};'''
BLOB='''window.p08Method='bounded-blob';window.p08Load=async(video)=>{const cap=8*1024*1024,controller=new AbortController();
const response=await fetch('replay.mp4',{signal:controller.signal,cache:'no-store'});if(!response.ok)throw Error('HTTP '+response.status);
const size=Number(response.headers.get('content-length'));if(size>cap){controller.abort();throw Error('Clip exceeds 8 MiB');}
if(!response.body)throw Error('Streaming fetch is unavailable');const reader=response.body.getReader(),chunks=[];let n=0;
try{while(true){const part=await reader.read();if(part.done)break;n+=part.value.byteLength;if(n>cap){controller.abort();throw Error('Clip exceeds 8 MiB');}chunks.push(part.value);}}finally{reader.releaseLock();}
window.p08Metrics.bytes_fetched=n;const url=URL.createObjectURL(new Blob(chunks,{type:'video/mp4'}));video.src=url;video.load();window.addEventListener('pagehide',()=>URL.revokeObjectURL(url),{once:true});};'''
PROJECT='''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Editable cue replay</title><link rel="stylesheet" href="viewer.css"><main><h1>Editable cue replay</h1><canvas width="320" height="240"></canvas><label>Recipe<textarea id="recipe"></textarea></label><button id="apply">Apply recipe</button><button id="toggle">Play / pause</button><p id="message" role="status"></p><a href="index.html">Back to review</a></main><script>
const c=document.querySelector('canvas'),ctx=c.getContext('2d'),editor=document.querySelector('#recipe');let recipe,t=0,playing=false,last=performance.now();
function draw(){const s=recipe.scenes.find(s=>t>=s.start_s&&t<s.end_s)||recipe.scenes.at(-1);ctx.fillStyle=s.color;ctx.fillRect(0,0,320,240);ctx.strokeStyle='white';ctx.lineWidth=4;ctx.strokeRect(12,12,296,216);ctx.fillStyle='white';ctx.textAlign='center';ctx.font='bold 32px Arial';ctx.fillText(s.label,160,132);}
fetch('recipe.json').then(r=>r.json()).then(r=>{recipe=r;editor.value=JSON.stringify(r,null,2);draw();});
document.querySelector('#apply').onclick=()=>{try{const r=JSON.parse(editor.value);if(!Array.isArray(r.scenes)||!r.scenes.length||!(r.duration_s>0))throw Error('Recipe needs scenes and a duration');recipe=r;t=0;draw();document.querySelector('#message').textContent='Recipe applied';}catch(e){document.querySelector('#message').textContent=e.message;}};
document.querySelector('#toggle').onclick=()=>{playing=!playing;};function tick(now){if(recipe&&playing){t=(t+(now-last)/1000)%recipe.duration_s;draw();}last=now;requestAnimationFrame(tick);}requestAnimationFrame(tick);
</script></html>'''
SERVER='''import functools,http.server,json,sys,time
from pathlib import Path
class Handler(http.server.SimpleHTTPRequestHandler):
 range_enabled=RANGE_ENABLED
 def log_message(self,fmt,*args):
  print(json.dumps({'at':time.time(),'message':fmt%args,'range':self.headers.get('Range')}),flush=True)
 def send_head(self):
  self.remaining=None
  path=Path(self.translate_path(self.path))
  if self.range_enabled and path.suffix=='.mp4' and path.is_file():
   f=path.open('rb');size=path.stat().st_size;value=self.headers.get('Range');start=0;end=size-1
   if value:
    try:
     assert value.startswith('bytes=') and ',' not in value
     left,right=value[6:].split('-',1)
     if left:start=int(left);end=min(int(right),end) if right else end
     else:start=max(0,size-int(right))
     assert 0<=start<=end<size
    except Exception:
     f.close();self.send_response(416);self.send_header('Content-Range',f'bytes */{size}');self.send_header('Content-Length','0');self.end_headers();return None
   self.send_response(206 if value else 200);self.send_header('Content-Type','video/mp4');self.send_header('Accept-Ranges','bytes');self.send_header('Content-Length',str(end-start+1))
   if value:self.send_header('Content-Range',f'bytes {start}-{end}/{size}')
   self.end_headers();f.seek(start);self.remaining=end-start+1;return f
  return super().send_head()
 def copyfile(self,source,outputfile):
  if self.remaining is None:return super().copyfile(source,outputfile)
  while self.remaining:
   data=source.read(min(65536,self.remaining))
   if not data:break
   outputfile.write(data);self.remaining-=len(data)
if __name__=='__main__':
 root=Path(sys.argv[1]).resolve();port=int(sys.argv[2]);server=http.server.ThreadingHTTPServer(('127.0.0.1',port),functools.partial(Handler,directory=str(root)));server.serve_forever()
'''

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def guard():
 s=Store('C:/hive-work/demo/c5d')
 try:
  for name in ('coordinator','apps'):
   a=json.loads((OUT/f'p08-{name}-admission.json').read_bytes());h=s.get(D.REC+a['rid'])
   assert h['state']=='RESERVED' and _start_token(h['pid'])==h['token']
 finally:s.close()

def main():
 guard();started=datetime.datetime.now(datetime.timezone.utc).isoformat();BASE.mkdir(exist_ok=True);(BASE/'tmp').mkdir(exist_ok=True)
 source=BASE/'cue-source';assert not source.exists(),'keep every attempt; use a new scenario revision';source.mkdir()
 (source/'recipe.json').write_text(json.dumps(RECIPE,indent=2),encoding='utf-8')
 from PIL import Image,ImageDraw,ImageFont
 font=ImageFont.truetype('C:/Windows/Fonts/arialbd.ttf',32)
 argv=[str(FFMPEG),'-hide_banner','-nostdin','-y','-f','rawvideo','-pixel_format','rgb24','-video_size','320x240','-framerate','30','-i','pipe:0','-an','-c:v','libx264','-crf','20','-pix_fmt','yuv420p','-movflags','+faststart',str(source/'replay.mp4')]
 env=dict(os.environ,TEMP=str(BASE/'tmp'),TMP=str(BASE/'tmp'),TMPDIR=str(BASE/'tmp'),PYTHONDONTWRITEBYTECODE='1')
 with (source/'ffmpeg.stderr.txt').open('wb') as err:
  p=subprocess.Popen(argv,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=err,env=env)
  for n in range(180):
   scene=RECIPE['scenes'][min(n//60,2)];im=Image.new('RGB',(320,240),scene['color']);d=ImageDraw.Draw(im);d.rectangle((12,12,308,228),outline='white',width=4);d.text((160,120),scene['label'],font=font,fill='white',anchor='mm');p.stdin.write(im.tobytes())
  p.stdin.close();assert p.wait(timeout=90)==0,'native clip render failed; retain stderr'
 bindings=[]
 for method,loader,port in [('range-http',DIRECT,27108),('bounded-blob',BLOB,27109)]:
  stage=BASE/method;stage.mkdir();files={'index.html':HTML,'viewer.css':CSS,'viewer.js':JS,'loader.js':loader,'project.html':PROJECT,'server.py':SERVER.replace('RANGE_ENABLED',str(method=='range-http'))}
  for name,text in files.items():(stage/name).write_text(text,encoding='utf-8')
  for name in ('recipe.json','replay.mp4'):shutil.copyfile(source/name,stage/name)
  members={p.name:sha(p) for p in sorted(stage.iterdir()) if p.is_file()};archive=BASE/(method+'.zip')
  with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED) as z:
   for name in members:z.write(stage/name,name)
  binding={'schema':'p08-media-candidate-v1','candidate_id':'p08-'+method+'-v1','method':method,'stage_root':str(stage),'archive_path':str(archive),'archive_sha256':sha(archive),'files':members,'source_clip_sha256':sha(source/'replay.mp4'),'recipe_sha256':sha(source/'recipe.json'),'lineage_group':RECIPE['lineage_group'],'url':f'http://127.0.0.1:{port}','classification':'fresh controlled native workload; real P07 failure is the motivation, not natural accuracy evidence','method_lineage':('p07-range-server-to-p08-v1' if method=='range-http' else 'p08-bounded-stream-fetch-blob-v1')}
  path=OUT/('p08-'+method+'-binding.json');path.write_text(json.dumps(binding,indent=2),encoding='utf-8');bindings.append(str(path))
 # Changed useful review input: keep all research dependencies byte-identical,
 # add a real publicly packaged release note and a link; copies remain one source group.
 prior=Path('D:/hive-work/p06-scenario/gala-v2');fresh=BASE/'procedure/gala-v3';assert not fresh.exists();shutil.copytree(prior,fresh,copy_function=shutil.copyfile)
 note='Prompt08 local review revision. This bundle adds this release note and its index link. Shared font dependencies remain outside the local copy; no publication or visual completeness is certified.\n'
 (fresh/'p08-review-note.txt').write_text(note,encoding='utf-8');index=fresh/'index.html';body=index.read_text(encoding='utf-8');assert '</body>' in body
 index.write_text(body.replace('</body>','<p><a href="p08-review-note.txt">Local review revision notes</a></p></body>'),encoding='utf-8')
 old_order=json.loads((OUT/'p06-gala-v2.order.json').read_bytes());old_order['input']=str(fresh);old_order['goal']='Audit current linked CSS dependencies and package the fresh local review revision including p08-review-note.txt. Reuse the versioned checked procedure only after every original evidence/tool precondition is revalidated. Missing shared files remain explicit; no visual completeness or publication claim.';old_order['composition']['mode']='replay';old_order['composition']['require_research']=False
 (OUT/'p08-procedure-fresh.order.json').write_text(json.dumps(old_order,indent=2),encoding='utf-8')
 report={'started_at':started,'ended_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'generator_sha256':sha(__file__),'generator_argv':argv,'ffmpeg_sha256':sha(FFMPEG),'bindings':bindings,'new_clip':{'path':str(source/'replay.mp4'),'sha256':sha(source/'replay.mp4'),'bytes':(source/'replay.mp4').stat().st_size},'fresh_procedure':{'input':str(fresh),'parent':str(prior),'split_group':'p06-gala-dependency-research','new_files':['p08-review-note.txt'],'changed_files':['index.html'],'unchanged_research':{name:sha(fresh/name)==sha(prior/name) for name in ('gala.css','.research/gala-mirror.css','.research/site_tools.py')}},'measurement_scope':'generation only; viewer and whole-result acceptance not yet checked'}
 (OUT/'p08-stage-generation.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps(report))

if __name__=='__main__':main()
