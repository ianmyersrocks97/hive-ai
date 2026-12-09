"""Consolidate existing evidence; never execute a model, editor, or queued job."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json
import shutil
import subprocess
import xml.etree.ElementTree as ET

ROOT = Path('C:/hive-work/cmp')
BASE = ROOT / 'build/engine-20261204'
STORE = Path('C:/hive-work/demo/c5d')
HISTORY = BASE / 'history'
HISTORY.mkdir(exist_ok=True)
PYTHON = 'C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe'
now = datetime.now(timezone.utc)

def read(path):
    raw = Path(path).read_bytes()
    return json.loads(raw.decode('utf-16') if raw[:2] in (b'\xff\xfe', b'\xfe\xff') else raw.decode('utf-8-sig'))

def write(name, data):
    path = BASE / name
    if path.exists() and not (HISTORY / name).exists():
        shutil.copy2(path, HISTORY / name)
    path.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')

def sha(path):
    return hashlib.file_digest(Path(path).open('rb'), 'sha256').hexdigest()

def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT, text=True).strip()

owned = ['src/hive/engine_tools.py', 'src/hive/blender_scene.py', 'configs/engine-tools.example.json',
         'tests/test_engine_tools.py', 'src/hive/work_orders.py', 'tests/test_work_orders.py',
         'configs/local_profile.json', 'tests/test_local_profile.py', 'configs/model_dispatch.json',
         'configs/campaign_limits.json', 'src/hive/resource_leases.py', 'src/hive/cli.py',
         'src/hive/source_workflow.py', 'tests/test_resource_leases.py', 'docs/ENGINE_RUNBOOK.md']
baseline = '0c1dfbb2bfc9b15e79e1c46c6935912c4233cfcf'
assert git('branch', '--show-current') == 'build/prototype'
artifacts = {}
for label in ('artifact-a-v2', 'artifact-b'):
    job = read(BASE / (label + '-inspect.stdout.json'))
    visual = read(BASE / (label + '-visual-review.json'))
    step = job['steps'][0]
    folder = Path(step['accepted']).parent
    for filename, expected in step['output_manifest'].items():
        assert sha(folder / filename) == expected, filename
    native = read(folder / 'engine-receipt.json')
    assert job['state'] == 'VERIFIED' and step['attempts'][-1]['observation']['ok']
    assert visual['artifact_acceptance'] == 'ACCEPTED'
    assert visual['image_sha256'] == native['outputs']['preview.png']
    assert visual['native_scene_sha256'] == native['outputs']['scene.blend']
    artifacts[label] = {'job_id': job['job_id'], 'state': job['state'], 'folder': str(folder),
        'native': str(folder/'scene.blend'), 'preview': str(folder/'preview.png'),
        'hashes': native['outputs'], 'args': native['args'], 'body_elapsed_s': native['body_elapsed_s'],
        'job_active_s': job['usage']['active_s'], 'composition': job['composition'],
        'visual_receipt': visual['store_ref'], 'observation_ref': step['attempts'][-1]['observation_ref'],
        'definition_ref': job['definition_ref'], 'output_manifest_preserved': True}
a, b = artifacts.values()
assert b['composition']['used_procedure'] == a['composition']['retained_update']
assert b['composition']['reuse'] == 'parameterized_reuse'
assert read(STORE/a['definition_ref'])['registry'] == read(STORE/b['definition_ref'])['registry']
asset = read(BASE/'authorization-and-baseline.json')['source_asset']
assert sha(asset['path']) == asset['sha256']

resources = read(BASE/'resources-final.stdout.json')
window = resources['validation_window']
assert window['closed_at'] and not resources['live_leases'] and not resources['unknown_leases']
delta = {k: round(resources['settled'][k] - window['baseline'][k], 3) for k in ('in','out','calls','active_s')}
assert delta['in'] + delta['out'] == 6744
supervisor = read(BASE/'supervisor-restored.stdout.json')
assert supervisor['alive'] and supervisor['control'] == {'pause':False,'stop':False}
assert not read(BASE/'obs-closed.json')['alive']

source_bytes = []
for name in owned:
    old = subprocess.run(['git','show',baseline+':'+name],cwd=ROOT,capture_output=True).stdout
    current = (ROOT/name).read_bytes()
    source_bytes.append({'path':name,'before_bytes':len(old),'after_bytes':len(current),
                         'delta_bytes':len(current)-len(old),'sha256':hashlib.sha256(current).hexdigest()})
footprint = {'files':source_bytes,'source_config_test_doc_delta_bytes':sum(x['delta_bytes'] for x in source_bytes),
    'new_provider_code_and_registry_bytes':sum((ROOT/n).stat().st_size for n in owned[:3]),
    'added_external_dependency_bytes':0,'added_model_bytes':0,'reclaimed_disk_bytes':0,
    'canonical_owners':['work_orders.py queue/dispatch/pins','compositions.py recipe/retrieval/checker',
        'store.py immutable artifacts','resource_leases.py admissions/accounting','model_dispatch.py inference','supervisor.py lifecycle'],
    'effect':'Capability addition using existing owners; no duplicate complete client/runtime introduced or removed.',
    'historical_ledger':'docs/composition-20261203/consolidation.json remains historical; its size reduction is not a new saving.',
    'retained_storage':'Original projects, model weights, donor staging, previous output and preexisting untracked history preserved.',
    'accepted_artifact_bytes':{label:sum(Path(x['folder']).joinpath(n).stat().st_size for n in ('scene.blend','preview.png','engine-receipt.json')) for label,x in artifacts.items()}}
write('consolidation-effect.json',footprint)

summaries = {label:read(BASE/(label+'-resource-summary.json')) for label in ('artifact-a','artifact-a-final','artifact-a-v2','artifact-b')}
resource_summary = {'gpu_total_mib':16303,'ram_total_mib':65438,'observed_samples':sum(x['samples'] for x in summaries.values()),
    'peak_total_gpu_used_mib':max(x['peak_vram_used_mib'] for x in summaries.values()),
    'min_free_gpu_mib':min(x['min_free_vram_mib'] for x in summaries.values()),
    'min_available_ram_mib':min(x['fields']['ram_avail_mib']['min'] for x in summaries.values()),
    'obs_profile':'Bestiary Studio Part 2','obs_collection':'Bestiary Studio Part 2','obs_scene':'Bestiary Calls',
    'obs_video':'1920x1080 at 30fps preview; neither recording nor streaming',
    'obs_new_skipped_render_frames':sum(x['render_skipped'] for x in summaries.values()),
    'obs_recording_throughput':'UNVERIFIED; encoder inactive','cold_load_s':None,'unload_s':None,'model_reload_count':0,
    'resident_model_context':32768,'hive_request_input_cap':4096,'reply_cap':1024,
    'scope':'Sampled total desktop/model/OBS/engine residency, not isolated model allocation; sub-sample transient peaks unknown.',
    'body_wall_s':{'A':a['body_elapsed_s'],'B':b['body_elapsed_s']},'pure_render_wall_s':None,
    'final_a_warm_model_s':[read(STORE/v['raw_ref'])['active_s'] for v in a['composition']['calls'].values()],
    'runtime_list':'lmstudio-runtime.txt','selected_installed_runtime':'llama.cpp-win-x86_64-nvidia-cuda12-avx2@2.83.0',
    'loaded_engine_exact_build':'not exposed by residency receipt; installed selected runtime is not proof of a Git revision',
    'resident_base_sha256':'65d06d31a3977d553cb3af137b5c26b5f1e9297a6aaa29ae7caa98788cde53ab'}
write('resource-summary.json',resource_summary)

research = read(BASE/'research-run.stdout.json')
attempt = research['steps'][0]['attempts'][-1]
assert research['state']=='VERIFIED' and attempt['action']=='styles' and attempt['observation']['ok']
write('inherited-lanes.json', {'schema':2,'recorded_at':now.isoformat(),'research':{
    'status':'IMPLEMENTED_AND_EXERCISED','job_id':research['job_id'],'artifact_acceptance':'ACCEPTED',
    'source_evidence':research['composition']['evidence'], 'source_reads':1,
    'claim':'The original page-only audit omitted CSS url() coverage. The retained source and styles action now support a complete scoped dependency audit.',
    'finding':'gala.css has no background-image URLs; font URLs are included by the styles audit. Missing root-relative files are missing from the copied fragment, not established missing on the live site.',
    'source_path':'D:/HIVE-operator-inputs/mom-site/0b3854a/gala/gala.css','source_sha256':'78b4a317385870d79c3c1493b04b1d9dcbb7b087c71c02a3136b2cb9d763c6ca',
    'source_retrieved_at':'2026-12-04T04:39:55Z','source_date':'2026-11-26',
    'artifact':research['steps'][0]['accepted'],'observation_ref':attempt['observation_ref'],
    'procedure_ref':research['composition']['retained_update'],'prior_runtime_tokens':2167,'new_runtime_tokens':2777,
    'total_runtime_usage':research['composition']['usage'],'historical_errors_preserved':True},
    'training':{'status':'BLOCKED','continuation':'training-job.json'},
    'native_opengame':{'status':'BLOCKED','continuation':'provider-readiness.json'}})

plan = read(BASE/'adapter-plan-final.stdout.json')
dataset = read(STORE/plan['dataset_ref'])
training = read(BASE/'training-job.json')
training.update(recorded_at=now.isoformat(),status='BLOCKED')
training['dataset'].update(ref=plan['dataset_ref'],qualified_examples=plan['qualified_examples'],groups=plan['groups'],
    group_ids=sorted({e['source_group'] for e in dataset['examples']}),excluded=plan['excluded'],
    holdout='MISSING: all three current source groups have persisted train assignments. Acquire a new independently accepted source group with an untouched holdout assignment; do not relabel used training examples as held out.')
training['exact_blocker']='No untouched held-out group; torch/transformers/peft/safetensors absent in selected Python; trainable checkpoint/tokenizer/template/target modules unresolved; actual serving adapter export/selection/cache identity unverified.'
training['executable_preflight']={'argv':[PYTHON,'-m','hive','--store',str(STORE),'work','adapter-plan'],
    'cwd':str(ROOT),'env':{'PYTHONPATH':str(ROOT/'src')},'expected':'Content-addressed dataset and persisted prerequisite queue; BLOCKED until prerequisites are resolved.'}
training['trainer_argv']=None
training['trainer_argv_reason']='No compatible exact trainable base or trainer exists in the selected environment; do not fabricate a runnable weight-update command.'
training['training_spec_not_dispatched']['output']='C:/hive-work/demo/c5d/output/training/engine-20261204/adapter (reserved specification only; no weights created)'
training['next_command']={'owner':'HIVE training prerequisite lane','command':training['executable_preflight'],
    'when':'Preflight is runnable now without inference; trainer dispatch remains blocked.'}
write('training-job.json',training)

providers = read(BASE/'provider-readiness.json')
providers['recorded_at']=now.isoformat()
providers['blender'].update(status='IMPLEMENTED_AND_EXERCISED',artifact_acceptance='ACCEPTED',jobs=[a['job_id'],b['job_id']],
    native_script_sha256=sha(ROOT/'src/hive/blender_scene.py'),blender_executable_sha256='72705e52bef8b8cf6a23459f82a37824d4fe1c1851050ec1ba028edba5e7a0dd',
    mcp_status='NOT_STARTED: native scripting was used; official MCP not installed or exercised')
providers['unity']['status']='BLOCKED'
providers['unreal']['status']='NOT_STARTED'
providers['inkling']['status']='BLOCKED'
providers['inkling']['profile_implementation']='IMPLEMENTED_NOT_EXERCISED: disabled candidate in configs/model_dispatch.json'
providers['opengame']['status']='BLOCKED'
providers['opengame']['tree']='Partial retained donor; complete pinned Git object/dependency closure is unavailable.'
providers['opengame']['native_integration']='Actual native entry point attempted once; exit 1 before tool discovery. No native editable project or reopen result.'
providers['opengame']['next_command_owner']='HIVE OpenGame dependency lane'
providers['opengame']['next_command']={
    'argv':['C:/Program Files/nodejs/node.exe','--experimental-strip-types','mcp.ts'],
    'cwd':providers['opengame']['checkout'],'expected_now':'ERR_MODULE_NOT_FOUND for shared/inline-video-result.js; already reproduced.',
    'unblock_prerequisites':['Complete exact 04d426f094d2a77374c3f3307514343dc63d6c9b source tree in isolated C:/hive-work/opengame-native-04d426f',
       'Pinned dependency closure including @modelcontextprotocol/server@2.4.0; current donor has no lockfile or complete Git object closure',
       'Capacity receipt before materializing/installing; current low disk space excludes a blind large download'],
    'after_source_and_lockfile_verified':{'argv':['C:/Program Files/nodejs/npm.cmd','ci','--ignore-scripts','--offline'],
       'cwd':'C:/hive-work/opengame-native-04d426f','expected':'Pinned install, or exact offline package miss; then run the native MCP entry point and discover its own editable-project operation'}}
providers['opengame']['queued_source_recovery']={'owner':'HIVE OpenGame dependency lane','executed':False,
    'precondition':'A new finite work allowance and measured disk capacity; preserve original donor.',
    'commands':[
        ['git','init','C:/hive-work/opengame-native-04d426f'],
        ['git','-C','C:/hive-work/opengame-native-04d426f','remote','add','origin','https://github.com/nexu-io/opengame.git'],
        ['git','-C','C:/hive-work/opengame-native-04d426f','fetch','--depth=1','--filter=blob:none','origin','04d426f094d2a77374c3f3307514343dc63d6c9b'],
        ['git','-C','C:/hive-work/opengame-native-04d426f','ls-tree','-r','FETCH_HEAD','--','shared/inline-video-result.js','package-lock.json','package.json','mcp.ts']],
    'expected':'Verify whether the exact pinned source contains the missing module and a lockfile before checkout/install. Missing upstream files or a failed fetch remain explicit blockers; no lockfile is invented.'}
providers['resources']['measurement_scope']='Historical baseline before the campaign-owned OBS workload; see resource-summary.json for exercised coexistence.'
providers['resources']['current_receipt']='resource-summary.json'
providers['unsloth']={'status':'NOT_STARTED','reason':'No installed server identified; existing LM Studio/HIVE loop retained. No second server-owned tool loop.'}
providers['policy']='This campaign exercised existing local inference and native Blender; no new dependency/model downloads, swaps, paid API, publication or production migration.'
write('provider-readiness.json',providers)
authority=read(BASE/'authorization-and-baseline.json')
authority['workers']=authority['workers'][:2]+[
    {'dispatch':3,'role':'independent boundary review','actual_model':'Claude Opus 5.5 medium','provider':'Claude Max subscription','receipt':'independent-review-1.json','owned':[]},
    {'dispatch':4,'role':'focused adapter repair','actual_model':'Codex gpt-6.1-sol high','owned':['src/hive/engine_tools.py','src/hive/blender_scene.py','tests/test_engine_tools.py']},
    {'dispatch':5,'role':'independent recovery recheck','actual_model':'Claude Opus 5.5 medium','provider':'Claude Max subscription','receipt':'independent-review-2.json','owned':[]}]
authority['dispatch_accounting']={'productive_assignments':5,'failed_t3_launcher_attempts':2,'conservative_attempt_count':7,'limit':8,
    'failed_launcher_reason':'Unsupported project/workspace override; diagnosed parent D:/ runtime and verified source path before productive launch.'}
authority['routing']['review_1']='Ruflo weak coder46%/Sonnet55%; authorized independent Claude Opus5.5 selected for recovery judgment.'
authority['routing']['review_2']='Ruflo Opus60%; actual Claude Opus5.5 medium via verified subscription.'
write('authorization-and-baseline.json',authority)

telemetry_path=Path('C:/Users/ianmy/.codex/sessions/2026/12/04/rollout-2026-12-04T07-21-25-01a241a5-5b99-7341-ada0-65aec9b20867.jsonl')
latest=None;events=0
with telemetry_path.open(encoding='utf-8') as stream:
    for line in stream:
        if '"token_count"' not in line:
            continue
        event=json.loads(line)
        if event.get('type')=='event_msg' and event.get('payload',{}).get('type')=='token_count':
            info=event['payload'].get('info')
            if info and info.get('total_token_usage'):
                latest={'at':event['timestamp'],**info};events+=1
assert latest
tokens=latest['total_token_usage']
elapsed=round((now-datetime(2026,12,4,17,44,9,tzinfo=timezone.utc)).total_seconds()+180,1)
write('current-state-and-budget.json',{'schema':2,'status':'IMPLEMENTED_AND_EXERCISED','recorded_at':now.isoformat(),
    'source':{'root':str(ROOT),'branch':git('branch','--show-current'),'head':git('rev-parse','HEAD'),'baseline':baseline,
        'owned_file_manifest':'consolidation-effect.json','tracked_diff':git('diff','--name-only')},
    'authority':'Ian replied Yes to replacing development-token caps while retaining 90 active minutes, 8 worker dispatches, 24000 HIVE runtime tokens and USD0 additional metered spend.',
    'deadline':'2026-12-04T19:11:00Z','active_elapsed_s':elapsed,'waiting_for_authorization_excluded':True,
    'initial_preparation_s_estimate':180,'runtime':{'ceiling':24000,'actual_new_calls':9,'charged_zero_token_predispatch_refusals':1,
        'delta':delta,'total_tokens':6744,'engine_calls':6,'engine_tokens_including_superseded_runs':3967,
        'research_calls':3,'research_tokens':2777,'final_A_tokens':1322,'B_tokens':0,
        'tokens_per_final_native_artifact_including_engine_rework':1983.5,'closure_reserve':6000,
        'unused_closed_tokens':17256,'closed_at':window['closed_at'],'live_leases':0,'unknown_leases':0,
        'cached_input_tokens':None,'historical_counters_preserved':True},
    'development':{'cap_replaced_by_user':True,'coordinator_session':str(telemetry_path),'latest_snapshot':latest,
        'events_read':events,'scope':'Provider cumulative coordinator totals only, including before approval. Worker totals, hidden unavailable usage and later handoff calls are not included. This is not a complete campaign or invoice total.',
        'cached_input_is_subset':True,'reasoning_output_is_subset':True,
        'cached_input_share':round(tokens.get('cached_input_tokens',0)/tokens['input_tokens'],4),
        'packet_compliance':'Worker task packets were bounded; exact tokenizer/context totals unavailable. Host coordinator context replay and automatic compaction did not enforce the requested 8000-input/500-token-summary ceilings.',
        'retrieval_bytes_and_tokens':None,'useful_retrieval':'B selected A procedure; research used retained source once; general retrieval efficiency not measured'},
    'dispatch':{'productive_assignments':5,'failed_launcher_attempts':2,'conservative_total_attempts':7,'limit':8,'maximum_concurrent_agents':3,
        'roles':['gpt-6.1-sol high adapter','gpt-6-luna medium inherited lanes','Claude Opus 5.5 medium independent review','gpt-6.1-sol high repair','Claude Opus 5.5 medium independent recheck']},
    'spend':{'additional_metered_usd':0,'review_provider':'Verified existing Claude Max subscription','invoice_allocation':'unknown'},
    'repairs':{'boundary_defects':1,'visual_framing':1,'immutable_workflow_name':1,'per_defect_limit':2},
    'services':{'supervisor':supervisor,'obs':'Original collection/program restored; owned instance closed, then lingering owned shutdown process terminated after identity check. Originally not running.','model':'Resident model retained; no swap/reload'},
    'historical_initial_block':'history/current-state-and-budget.json preserves original exceeded-cap stop; it is superseded by the explicit continuation.'})
write('artifact-acceptance.json',{'schema':1,'status':'IMPLEMENTED_AND_EXERCISED','at':now.isoformat(),
    'source_revision':git('rev-parse','HEAD'),'artifacts':artifacts,'registry_identical':True,
    'source_asset_preserved':True,'E1':'Real local model chose studio_softbox via normal HIVE submission.',
    'E2':'Native body and fresh Blender observation share job/action IDs.',
    'E3':'Saved native A and 720x1280 PNG reopened and structurally verified.',
    'E4':'Actual PNG pixels inspected by image-capable coordinator; separate immutable image/hash-bound visual receipts.',
    'E5':'Actual supervisor restart to PID32104; ordinary changed request retrieved A procedure without an ID and produced B.',
    'E6':'A/B output manifests intact; previous procedures and uncertain-action markers preserved.',
    'E7':'Exact versions, partial development telemetry, settled runtime use, measured OBS coexistence and explicit unknowns recorded.'})
tests=[]
for path in sorted(BASE.glob('*checks.xml')):
    for suite in ET.parse(path).getroot().iter('testsuite'):
        tests.append({'receipt':path.name,**suite.attrib})
write('verification-summary.json',{'recorded_at':now.isoformat(),'junit':tests,
    'final_engine_work_order_checks':{'passed':31,'source':'Worker execution result retained in conversation; independent reviewer inspected code but did not execute tests.', 'junit_receipt':None},
    'counting':'Overlapping scopes at different revisions; do not sum as unique tests. Historical149 not rerun.',
    'e2e':{'receipt':'e2e/report.json','status':read(BASE/'e2e/report.json')['run']['status'],'journeys':2,'kind':'real CLI flows using fixtures, separate from live Blender proof'},
    'independent_review':'independent-review-2.json','review_outcome':'PASS, no blockers; actual Claude Opus 5.5 via existing Claude Max subscription',
    'live_proof':'artifact-acceptance.json; actual canonical A/B plus research job',
    'unexercised':'No live timeout intentionally induced; boundary failure behavior covered by mocks/tests and independent code review.'})
print(json.dumps({'revision':git('rev-parse','HEAD'),'runtime_tokens':6744,'development_snapshot_total':tokens['total_tokens'],
    'active_minutes':round(elapsed/60,2),'source_delta_bytes':footprint['source_config_test_doc_delta_bytes'],
    'artifacts_preserved':True,'supervisor_pid':supervisor['pid'],'obs_closed':True},indent=2))
