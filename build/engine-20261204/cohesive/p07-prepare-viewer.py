"""Prepare the admitted, tiny source repository for actual HIVE native children; no canonical jobs."""
import hashlib,json,os,subprocess,time
from pathlib import Path
from hive.storage import Store,_start_token
from hive import disk_admission as D,source_workflow as SW
OUT=Path(__file__).resolve().parent
BASE=Path('C:/hive-work/p07-apps/media')
PY='C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe'
NODE='C:/Program Files/nodejs/node.exe'
s=Store('C:/hive-work/demo/c5d')
for name in ('coordinator','apps'):
 a=json.loads((OUT/('p07-'+name+'-admission.json')).read_bytes());h=s.get(D.REC+a['rid'])
 assert h['state']=='RESERVED' and _start_token(h['pid'])==h['token']
s.close()
repo=BASE/'runtime-project'
assert not repo.exists(),'never overwrite a source scenario'
repo.mkdir(); (repo/'.hive-checks').mkdir()
(repo/'viewer.js').write_text('// HIVE P07 viewer behavior placeholder\n',encoding='utf-8')
(repo/'viewer.css').write_text('/* HIVE P07 viewer style placeholder */\n',encoding='utf-8')
(repo/'TASK.md').write_text('''# Tub Flight replay review
Build a useful, accessible review interface around an existing five-second video with id clip.
The independent behavior worker owns viewer.js; the style worker owns viewer.css. HIVE alone applies returned edits.
Behavior: add heading Tub Flight replay and a .review-controls section; real buttons with ids replay-play,
replay-pause, replay-restart, a labeled range replay-seek, and an aria-live replay-status text.
Play starts the existing video, Pause pauses it, Restart pauses and sets currentTime=0, seek uses seconds and
clamps to duration. Sync slider/status to timeupdate, durationchange/loadedmetadata and play/pause/ended.
Use safe textContent, no network, dependencies or autoplay. Keep native video controls too.
Browser script must execute with this DOM at load. The provided functional check simulates real video events;
final acceptance also uses an actual browser and pixels. Expose no implementation-only product language.
Style: readable dark review page, responsive 320px video at its natural 320x420 aspect, wrapping controls,
visible keyboard focus, no hidden video or clipping. Initial accent is amber #f59e0b. If an addressed
authoritative amendment changes the accent, the current amendment wins. Use :root --accent and --surface variables.
No modification to checker, task, source evidence, unrelated files or accepted outputs.
''',encoding='utf-8')
check=r'''const fs=require('fs'),vm=require('vm'),assert=require('assert');
const mode=process.argv[2], root=process.argv[3];
if(mode==='css') {
 const s=fs.readFileSync(root+'/viewer.css','utf8');
 assert(s.includes('--accent')&&s.includes('--surface'),'theme variables missing');
 assert(/focus-visible|:focus/.test(s),'keyboard focus missing');
 assert(/video/.test(s)&&/flex-wrap|grid-template|@media/.test(s),'responsive layout missing');
 assert(!/@import|url\(\s*https?:/.test(s),'external stylesheet resources forbidden');
 console.log(JSON.stringify({ok:true,scope:'CSS source constraints; real render is separate'})); process.exit(0);
}
class Element {
 constructor(tag,id=''){this.tagName=tag.toUpperCase();this.id=id;this.children=[];this.listeners={};this.attrs={};this.style={};this.textContent='';this.value='0';this.disabled=false;this.classList={add(){},remove(){},toggle(){}};}
 addEventListener(k,f){(this.listeners[k]??=[]).push(f)}
 dispatch(k){for(const f of this.listeners[k]||[])f({target:this,currentTarget:this,preventDefault(){}})}
 appendChild(e){this.children.push(e);e.parentNode=this;return e} append(...a){a.forEach(e=>this.appendChild(e))}
 insertBefore(e){return this.appendChild(e)} after(e){this.parentNode.appendChild(e)}
 setAttribute(k,v){this.attrs[k]=String(v);if(k==='id')this.id=v} getAttribute(k){return this.attrs[k]??null}
 querySelector(q){return find(this,q)}
}
const body=new Element('body'),video=new Element('video','clip');body.appendChild(video);
video.duration=5;video.currentTime=0;video.paused=true;video.ended=false;
video.play=()=>{video.paused=false;video.dispatch('play');return Promise.resolve()};
video.pause=()=>{video.paused=true;video.dispatch('pause')};
function find(e,q){if(q[0]==='#'&&e.id===q.slice(1))return e;if(e.tagName===q.toUpperCase())return e;for(const c of e.children||[]){const r=find(c,q);if(r)return r}return null}
const doc={body,readyState:'complete',createElement:t=>new Element(t),getElementById:id=>find(body,'#'+id),querySelector:q=>find(body,q),addEventListener:(k,f)=>{if(k==='DOMContentLoaded')f()}};
const context={document:doc,console,Math,Number,String,setTimeout,clearTimeout};context.window=context;
vm.runInNewContext(fs.readFileSync(root+'/viewer.js','utf8'),context,{timeout:2000});
const el=id=>{const e=doc.getElementById(id);assert(e,'missing '+id);return e};
video.dispatch('loadedmetadata');
el('replay-play').dispatch('click');assert(!video.paused,'play did not start video');
el('replay-pause').dispatch('click');assert(video.paused,'pause did not pause');
el('replay-seek').value='3.25';el('replay-seek').dispatch('input');assert.equal(video.currentTime,3.25,'seek did not set seconds');
el('replay-seek').value='99';el('replay-seek').dispatch('input');assert.equal(video.currentTime,5,'seek must clamp to duration');
video.currentTime=2.5;video.dispatch('timeupdate');assert.equal(Number(el('replay-seek').value),2.5,'timeline did not follow video');
el('replay-restart').dispatch('click');assert(video.paused&&video.currentTime===0,'restart must stop at start');
assert(el('replay-status').getAttribute('aria-live'),'status must be announced');
console.log(JSON.stringify({ok:true,scope:'event-driven transport behavior; browser rendering is separate'}));
'''
(repo/'.hive-checks/check.cjs').write_text(check,encoding='utf-8')
def git(*args):return subprocess.check_output(['git','-C',str(repo),*args],text=True).strip()
git('init','--initial-branch=p07-viewer')
git('add','TASK.md','viewer.js','viewer.css','.hive-checks/check.cjs')
git('-c','user.name=HIVE staged qualification','-c','user.email=hive-local@invalid','commit','-m','Pin P07 replay review inputs and functional oracle')
rev=git('rev-parse','HEAD')
contracts={}
for kind in ('js','css'):
 c=dict(schema='hive-source-contract-v1',objective='Implement the '+('accessible replay transport behavior' if kind=='js' else 'responsive amber replay review styling')+' in viewer.'+kind+' as specified by TASK.md and current authoritative amendments.',source_group='hive-p07-viewer-'+kind,
 repository={'path':str(repo),'revision':rev},allowed_files=['viewer.'+kind],regions=[{'file':'viewer.'+kind,'start':1,'end':500}],context_files=['TASK.md'],
 constraints=['Own only viewer.'+kind+'; return JSON edits, do not modify the native HIVE workspace.','No dependencies, network, publication, accepted-artifact edits or checker changes.'],
 checks=[{'name':'viewer-'+kind+'-behavior','argv':[NODE,'{work}/.hive-checks/check.cjs',kind,'{work}'],'timeout_s':30}],
 workdir_root=str(BASE/'hive-jobs'),harness={'route':'t3-claude','model':'claude-sonnet-5-5','timeout_s':1800,'read_files':['TASK.md','.hive-checks/check.cjs']},
 authorized_harness_routes=[{'route':'t3-claude','model':'claude-sonnet-5-5'}],
 artifacts={'how_to_run':'Load the final integrated index.html via the owned local HTTP server.','limitations':'HIVE source checker covers event behavior/constraints; actual media/browser/pixels are separate.'})
 assert not SW.contract_problems(c),SW.contract_problems(c);contracts[kind]=c
parent=BASE/'parent-input';parent.mkdir();(parent/'review.txt').write_text('Integrate the two checked contributions with the source-bound native Tub Flight capture.\n',encoding='utf-8')
result={'at':time.time(),'repository':str(repo),'revision':rev,'contracts':contracts,'source_manifest':{p.relative_to(repo).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in repo.rglob('*') if p.is_file() and '.git' not in p.parts}}
(OUT/'p07-viewer-contracts.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
print(json.dumps({'repository':str(repo),'revision':rev,'contract_names':list(contracts)}))
