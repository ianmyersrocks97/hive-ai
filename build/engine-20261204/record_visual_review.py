"""File the coordinator's completed image review; this script is not a visual checker."""
import hashlib
import json
from pathlib import Path
import sys
import time
from hive.storage import Store
from hive.work_orders import manifest

ROOT=Path('C:/hive-work/cmp/build/engine-20261204')
label=sys.argv[1]
assert label in {'artifact-a-v2','artifact-b'}
j=json.loads((ROOT/(label+'-inspect.stdout.json')).read_text())
assert j['state']=='VERIFIED'
step=j['steps'][0]
folder=Path(step['accepted']).parent
assert manifest(folder)==step['output_manifest']
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
facts=step['attempts'][-1]['observation']['facts']
assert facts['reopened_native'] and facts['fresh_blender_process']
findings=(['Complete crown and monitor face visible; purple background accent visible.',
           'Tight shoulders/upper-chest framing; no waist or legs. Headphone and sceptre sides crop.',
           'Portrait image is nonblank, subject legible, and native image dependency is packed.']
          if label=='artifact-a-v2' else
          ['Amber background frame and plinth visibly replace the purple accent.',
           'Wider camera shows the full character, feet, sceptre, stage and surrounding background.',
           'Crown and monitor face remain legible; no missing-image texture or blank render.'])
receipt={'schema':'hive-engine-visual-review-v1','job_id':j['job_id'],'at_unix':time.time(),
         'checker':'image-capable Codex coordinator; exact provider model not exposed by view_image',
         'method':'Actual PNG pixel content delivered by functions.view_image to the coordinator before this receipt was filed.',
         'development_review':True,'local_runtime_vision':False,'image':str(folder/'preview.png'),
         'image_sha256':sha(folder/'preview.png'),'native_scene_sha256':sha(folder/'scene.blend'),
         'dimensions':[720,1280],'observation_ref':step['attempts'][-1]['observation_ref'],
         'findings':findings,'artifact_acceptance':'ACCEPTED','visual_review_pending':False,
         'limits':'Editable 2.5D scene template using an existing cutout; no rig, animation or production-promotion claim. Runtime structural receipts remain immutable.'}
s=Store('C:/hive-work/demo/c5d')
ref=s.put_artifact(receipt)
s.set('composition/visual_review/'+j['job_id'],{'ref':ref,'artifact_acceptance':'ACCEPTED'})
s.close()
(ROOT/(label+'-visual-review.json')).write_text(json.dumps({**receipt,'store_ref':ref},indent=2),encoding='utf-8')
print(json.dumps({'job':j['job_id'],'visual_review_ref':ref,'artifact_acceptance':'ACCEPTED'}))
