"""Operator validation driver: normal CLI requests, no scripted model replies."""
import json
import os
from pathlib import Path
import subprocess
import sys
from hive import local_profile as P, m2_model as M, resource_leases as RL

ROOT = Path('C:/hive-work/cmp')
OUT = ROOT / 'build/composition-20261203'
STORE = 'C:/hive-work/demo/c5d'
AUTHORITY = 'Ian: Authorize these build limits (2026-12-03): 120000 development tokens, up to 12 Codex worker dispatches, 1800-second local validation capped at 24000 runtime tokens, USD 0 additional paid API spend.'
def save(name, value):
    (OUT / (name + '.json')).write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')
    return value
def cli(*args):
    p = subprocess.run([sys.executable, '-m', 'hive', '--store', STORE, *args], cwd=ROOT,
                       capture_output=True, text=True, check=True, timeout=800)
    return json.loads(p.stdout)
def contract(name, source, goal, research=None, mode='local'):
    order = {'schema':'hive-work-order-v1', 'goal':goal, 'input':source, 'wall_s':600,
             'composition':{'mode':mode}, 'steps':[{'capability':'site.audit'}, {'capability':'site.preview'}]}
    if research:
        order['research_sources'] = research
    save(name + '-order', order)
    return str(OUT / (name + '-order.json'))

if sys.argv[1] == 'prepare':
    save('resources-before', RL.status(STORE))
    save('attempts-before', M.campaign_attempts())
    save('obs-profile-before', P.check(STORE, 'local_inference'))
    contract('coach', 'D:/HIVE-operator-inputs/mom-site/0b3854a/coach-setup',
             'Prepare the Coach activation handoff: audit local page and CSS dependencies and deliver a byte-faithful preview ZIP for review. Report missing references without editing source.')
    contract('gala', 'D:/HIVE-operator-inputs/mom-site/0b3854a/gala',
             'Prepare the Gala handoff: use applicable verified procedures to audit local page and CSS dependencies and deliver a byte-faithful preview ZIP. Report missing references without editing source.')
    contract('research', 'D:/HIVE-operator-inputs/mom-site/0b3854a/gala',
             'Determine whether Gala background-image dependencies require style-level auditing by reading gala.css. Apply the retrieved evidence to choose the audit action, then deliver a checked byte-faithful preview ZIP. Report missing references without editing source.', ['gala.css'])
    contract('later', 'D:/HIVE-operator-inputs/mom-site/0b3854a/coach-setup',
             'Deliver a checked Coach setup review package for the activation handoff, including the local page and CSS dependency audit and faithful source preview.', mode='replay')
    save('BUILD_AUTHORIZATION', {'authority':AUTHORITY, 'development_token_cap':120000, 'worker_dispatch_cap':12,
         'worker_dispatches':4, 'local_validation_seconds':1800, 'runtime_tokens':24000, 'additional_paid_api_spend':0,
         'prior_development_remainder':'unknown; not reset or claimed available',
         'development_meter':'provider usage telemetry unavailable to this agent; no fabricated used/remainder total',
         'workers':'Codex gpt-6.1-sol, explicit authorized fallback from Ruflo heuristic/default recommendations',
         'runtime_window':'starts only on explicit open action; idempotent authorization id'})
    print(json.dumps({'prepared':True,'profile':P.check(STORE,'local_inference')}))
elif sys.argv[1] == 'open':
    print(json.dumps(save('window', cli('work', 'validation-window', '--authorization-id','hive-composition-build-20261203',
                                     '--seconds','1800','--tokens','24000','--authority',AUTHORITY))))
elif sys.argv[1] == 'checkpoint':
    job = cli('work','submit','--contract',str(OUT / 'coach-order.json'))
    save('coach-submitted', job)
    result = save('coach-checkpoint', cli('work','run','--job',job['job_id'],'--max-steps','1'))
    print(json.dumps({'job_id':result['job_id'],'state':result['state'],'blocker':result['blocker'],'usage':result['usage']}))
elif sys.argv[1] == 'inspect':
    name = sys.argv[2]
    old = json.loads((OUT / (name + '-submitted.json')).read_text())
    result = save(name + '-result', cli('work','inspect',old['job_id']))
    print(json.dumps({'job_id':result['job_id'],'state':result['state'],'blocker':result['blocker'],
                     'usage':result['usage'],'composition':result.get('composition')}))
elif sys.argv[1] == 'submit':
    name = sys.argv[2]
    result = save(name + '-submitted', cli('work','submit','--contract',str(OUT / (name + '-order.json'))))
    print(json.dumps({'job_id':result['job_id'],'state':result['state']}))
elif sys.argv[1] == 'research-required':
    order = json.loads((OUT / 'research-order.json').read_text())
    order['composition']['require_research'] = True
    save('research-required-order', order)
    result = save('research-required-submitted', cli('work','submit','--contract',str(OUT / 'research-required-order.json')))
    result = save('research-required-result', cli('work','run','--job',result['job_id']))
    print(json.dumps({'job_id':result['job_id'],'state':result['state'],'blocker':result['blocker'],
                     'usage':result['usage'],'evidence':result['composition']['evidence'],'decisions':result['composition']['decisions']}))
elif sys.argv[1] == 'research-bounded':
    model_dir = Path(STORE) / 'output/workorders/wo-15490bd1f889e959/model'
    assert not (model_dir / 'model_calls.jsonl').exists()
    ledger = [json.loads(x) for x in (model_dir / 'usage-ledger.jsonl').read_text().splitlines()]
    assert [x['kind'] for x in ledger] == ['reservation', 'release']
    save('no-dispatch-reconciliation', RL.confirm_not_dispatched(STORE, 'rl-849f0948a4a7',
         'Operator correction from verified pre-dispatch evidence; no increase to authorized 24000 token cap',
         {'job':'wo-15490bd1f889e959','reason':'campaign day 5 attempt cap reached',
          'model_calls_file_exists':False,'spend_ledger':ledger,'bugfix':'source_call now checks dispatch_ticket.used'}, 6.347))
    order = json.loads((OUT / 'research-order.json').read_text())
    order['goal'] = 'Read gala.css to determine which local background-image dependencies need style-level auditing, then deliver the verified dependency audit. Preserve source files.'
    order['steps'] = [{'capability':'site.audit'}]
    order['composition'].update(require_research=True, reply_tokens=128)
    save('research-bounded-order', order)
    result = save('research-bounded-submitted', cli('work','submit','--contract',str(OUT / 'research-bounded-order.json')))
    result = save('research-bounded-result', cli('work','run','--job',result['job_id']))
    print(json.dumps({'job_id':result['job_id'],'state':result['state'],'blocker':result['blocker'],
                     'usage':result['usage'],'evidence':result['composition']['evidence'],'decisions':result['composition']['decisions']}))
elif sys.argv[1] == 'finish':
    save('resources-after', RL.status(STORE)); save('attempts-after', M.campaign_attempts())
    save('obs-profile-after', P.check(STORE, 'local_inference'))
    save('adapter-plan', cli('work','adapter-plan'))
    save('recipes', cli('work','recipes'))
    print(json.dumps(RL.status(STORE)['remaining']))
