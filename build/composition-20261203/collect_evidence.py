import hashlib
import json
from pathlib import Path
import shutil
from contextlib import closing
from hive.storage import Store
from hive import compositions as C, resource_leases as R, work_orders as W, supervisor as S

ROOT = Path('C:/hive-work/cmp')
B = ROOT / 'build/composition-20261203'
D = ROOT / 'docs/composition-20261203'
D.mkdir(parents=True, exist_ok=True)
sha = lambda path: hashlib.sha256(Path(path).read_bytes()).hexdigest()
read = lambda name: json.loads((B / name).read_text(encoding='utf-8-sig'))
def public_value(value):
    if isinstance(value, dict):
        return {k: public_value(v) for k,v in value.items() if k not in {'token', 'api_key', 'authorization_header'}}
    if isinstance(value, list):
        return [public_value(v) for v in value]
    return value

save = lambda name,value: (D / name).write_text(json.dumps(public_value(value),indent=2)+'\n', encoding='utf-8', newline='\n')
with closing(Store('C:/hive-work/demo/c5d')) as s:
    jobs=[]
    for name in ('coach','gala','research','research-required','research-bounded','later'):
        source=read(name+'-submitted.json')
        job=W.inspect(s,source['job_id']); comp=job['composition']
        record={'label':name,'job_id':job['job_id'],'state':job['state'],'blocker':job['blocker'],'usage':job['usage'],
                'recipe_ref':comp['recipe_ref'],'episode_ref':comp['episode_ref'],'reuse':comp['reuse'],
                'retained_update':comp.get('retained_update'),'used_procedure':comp.get('used_procedure'),
                'evidence': [s.read_artifact(x) for x in comp['evidence']], 'decisions':comp['decisions'],
                'actions':[[a['action'] for a in step['attempts']] for step in job['steps']]}
        if job['state']=='VERIFIED':
            record['artifacts']=[]
            for step in job['steps']:
                path=Path(step['accepted'])
                target=(B/'deliverables' if path.suffix=='.zip' else D)/(name+'-'+path.name)
                target.parent.mkdir(exist_ok=True)
                shutil.copyfile(path,target)
                record['artifacts'].append({'filename':target.name,'bytes':target.stat().st_size,'sha256':sha(target)})
        jobs.append(record)
    before=read('resources-before.json'); after=R.status(s)
    window=after['validation_window']; baseline=window['baseline']
    usage={k:round(after['settled'][k]-baseline[k],3) for k in baseline}
    leases=[s.get(R.LEASE+rid) for rid in s.get(R.IDX)]
    leases=[x for x in leases if x['reserved_at']>=R._ts(window['start'])]
    runtime={'actual_provider_calls':sum(x['outcome']=='ok' for x in leases), 'reservation_settlements':usage['calls'],
             'processed_tokens':usage['in']+usage['out'],'input_tokens':usage['in'],'output_tokens':usage['out'],
             'active_s':usage['active_s'],'remaining_tokens':after['remaining']['tokens_window'],'window_end':after['window_end'],
             'additional_paid_api_spend':0,'development_tokens_used':None,'development_remainder':None,
             'development_meter':'unavailable; no fabricated total','codex_worker_dispatches':5,
             'pre_dispatch_reconciliation':read('no-dispatch-reconciliation.json'),
             'legacy_source_job_tokens':sum(x['settled_usage']['in']+x['settled_usage']['out'] for x in leases if x['op_key'].startswith('sj-'))}
    checkpoint=read('coach-checkpoint.json'); coach=W.inspect(s,checkpoint['job_id'])
    continuity={'checkpoint_state':checkpoint['state'],'checkpoint_cursor':checkpoint['cursor'],
                'completed_step_unchanged':checkpoint['steps'][0]==coach['steps'][0],
                'old_supervisor_pid':28172,'restarted_supervisor_pid':5588,
                'later_request_used_retained_recipe':jobs[-1]['reuse']=='candidate_procedure_reuse',
                'later_process':True,'host_reboot':False,'rollback':read('rollback.json')['rollbacks'][-1]}
    continuity['final_supervisor'] = S.supervisor_status(s)
    composition=C.status(s)
    save('acceptance.json', {'status':'PARTIAL_COMPOSITION_BUILD','integrated_release_complete':False,
         'jobs':jobs,'continuity':continuity,'cycles':composition['improvement_cycles'],'runtime':runtime,
         'obs':{'before':read('obs-profile-before.json'),'after':read('obs-profile-after.json'),
                'selected_profile':'Bestiary Studio Part 2, 1920x1080, 30fps','scope':'actual loaded OBS scene/browser workload alongside inference; no recording/stream throughput test'},
         'adapter':read('adapter-plan.json'), 'next_action':'Resume the saved research correction after a new explicitly authorized runtime window; no automatic renewal',
         'limitations':['Research source retrieval worked, but the research-dependent task did not finish within the authorized resources.',
                        'No adapter tensors trained or served; four qualified examples from two input groups.',
                        'OpenGame native service/project integration unverified; owned HTML/MP4 consumers verified.',
                        'Small deterministic recipe comparison; no general intelligence or parameter-learning gain claim.']})
    save('recipes.json', composition)
    save('resources.json',after)
for source,target in [('CONSOLIDATION.json','consolidation.json'),('BUILD_AUTHORIZATION.json','authorization.json'),
                      ('final-regression.xml','checks.xml')]:
    shutil.copyfile(B/source,D/target)
auth=json.loads((D/'authorization.json').read_text());auth['worker_dispatches']=5;save('authorization.json',auth)
shutil.copyfile(B/'final-e2e/report.json',D/'e2e-report.json')
for path in D.iterdir():
    if path.is_file():path.write_bytes(path.read_bytes().replace(b'\r\n',b'\n'))
print(json.dumps({'jobs':[(j['label'],j['state']) for j in jobs],'runtime':runtime,'continuity':continuity},indent=2))
