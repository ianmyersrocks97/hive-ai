"""Bind final P03 evidence and update the existing campaign reports, ledger and map."""
import argparse, collections, hashlib, json, re, time
from pathlib import Path
from hive import disk_admission as D
from hive import work_orders as W
from hive.storage import Store

ROOT=Path('C:/hive-work/cmp'); OUT=ROOT/'build/engine-20261204/cohesive'; CANON='C:/hive-work/demo/c5d'
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p):return json.loads(Path(p).read_bytes())
def write(p,t):Path(p).write_text(t,encoding='utf-8')
def dump(p,x):write(p,json.dumps(x,indent=2))
def section(p,title,body,leading=False):
    text=Path(p).read_text(encoding='utf-8')
    if title in text:
        a=text.index(title); end=text.find('\n## ',a+len(title)); end=len(text) if end<0 else end
        text=text[:a]+title+'\n\n'+body.rstrip()+'\n'+text[end:]
    elif leading:
        a=text.index('\n');text=text[:a+1]+'\n'+title+'\n\n'+body.rstrip()+'\n'+text[a+1:]
    else:text=text.rstrip()+'\n\n'+title+'\n\n'+body.rstrip()+'\n'
    write(p,text)

def main():
    ap=argparse.ArgumentParser()
    for x in ('snapshot','checks','e2e','restart','cli'):ap.add_argument('--'+x,required=True)
    a=ap.parse_args()
    snap,checks,e2e=read(a.snapshot),read(a.checks),read(a.e2e)
    cli,restart=read(a.cli),read(a.restart)['result']
    head=snap['git_head']
    if isinstance(head,dict):
        assert head['exit_code']==0
        head=head['stdout'].strip()
    assert head=='561aa33f0887cd6b1d135939e04327a4ba83fd87'
    snap['git_head']=head
    assert checks['exit_code']==0 and checks['source_before']==checks['source_after']
    assert e2e['exit']==0 and e2e['same_source']
    files={p.relative_to(ROOT).as_posix():sha(p) for p in (ROOT/'src/hive').rglob('*.py')}
    assert files==snap['source_files']==checks['source_after']==e2e['source_after']
    assert cli['source_before']==cli['source_after']==files and cli['source_job_unchanged'] and cli['job_state']=='DELIVERED'
    assert all(c['exit']==0 for c in cli['calls'])
    assert restart['old_identity_observed_dead'] and restart['new_identity_observed_alive']
    assert all(restart['after'][k]==snap['canonical']['supervisor_instance'][k] for k in ('owner','pid','token'))
    assert snap['gpt_original_full_config_equal'] and snap['plan_hashes_match'] and snap['bound_order_equal'] and snap['bound_inputs_equal']
    assert not snap['canonical']['nonsettled_leases']
    assert snap['canonical']['supervisor_control']['pause'] is True
    assert snap['canonical']['supervisor_process_check']['start_token_matches']
    assert set(snap['android'].values())=={'AWAITING_CHECK'} and all(x['manifest_equal'] for x in snap['accepted_artifacts'])
    assert not [x for x in snap['disk_holds'] if x['rid']!=snap['audit_disk_rid']]
    local=read(OUT/'p03-opencode-qualification-7e6b57d8a9.json');native=local['result']
    assert native['status']=='OK' and local['verdict']=='CURRENT' and local['native_final_check_passed']
    assert local['independent_public_check']['exit']==0 and local['source_input_unchanged'] and local['source_job_unchanged']
    delivered=read(OUT/'p03-claude-runtime-delivery.json');evaluation=read(OUT/'p03-independent-evaluation.json')
    assert delivered['after']['state']=='DELIVERED' and evaluation['aggregate_verdict']=='PASS'
    assert sha('D:/hive-jobs/sj-0ca26f96a515/deliver/final/src/hive/supervisor.py')=='ef107a40120e1dd218db325600025c7f928d9fb9e9c1cfe18e161790778a1805'
    assert (OUT/'p03-bridge-review-fixes.md').exists()
    historical=read(OUT.parent/'autonomous/source-workflow-outcomes-20-47.json')
    p02=read(OUT/'p02-acceptance-summary.json');protected=[]
    for name in ('body_jobs.py','work_orders.py','engine_tools.py','storage.py','bounded.py','compositions.py'):
        key='src/hive/'+name
        assert files[key]==p02['source_files'][key]
    s=Store(CANON)
    try:
        for case,receipt in p02['cases'].items():
            job=s.get(W.JOB+receipt['job_id']);assert job['state']=='VERIFIED'
            st=job['steps'][0];folder=Path(st['accepted']).parent
            assert len(st['attempts'])==receipt['verification']['attempt_count']==1
            assert W.manifest(folder)==st['output_manifest']
            outputs={n:sha(folder/n) for n in ('scene.blend','preview.png')}
            assert outputs==receipt['visual']['output_hashes']
            protected.append(dict(case=case,job_id=job['job_id'],state=job['state'],attempt_count=1,outputs=outputs))
        cohort=[dict(job_id=x['job_id'],before=x['state'],now=s.get('source/job/'+x['job_id'])['state']) for x in historical['rows']]
        assert all(x['before']==x['now'] for x in cohort)
        assert dict(collections.Counter(x['now'] for x in cohort))=={'FAILED':9,'DELIVERED':3}
    finally:s.close()
    hold=D.reserve(CANON,'p03-final-docs:'+str(time.time_ns()),[
        dict(path=str(OUT.parent),bytes=12<<20,kind='output',observe_growth=False),
        dict(path=str(ROOT/'docs'),bytes=4<<20,kind='output',observe_growth=False),
        dict(path=CANON,bytes=4<<20,kind='output',observe_growth=False)])
    try:
        refs=[a.snapshot,a.checks,a.e2e,a.restart,a.cli,str(OUT/'p02-acceptance-summary.json'),str(OUT/'p03-claude-runtime-delivery.json'),str(OUT/'p03-independent-evaluation.json'),str(OUT/'p03-opencode-qualification-7e6b57d8a9.json'),str(OUT/'p03-local-qualified-resource-proof.json'),str(OUT/'p03-codex-control-recovery.json'),str(OUT/'p03-final-integration-review.md'),str(OUT/'p03-bridge-review-fixes.md')]
        acceptance=dict(schema='hive-p03-coordinator-acceptance-v1',status='ACCEPTED_SCOPED',at=time.time(),source_head=snap['git_head'],source_aggregate_sha256=snap['source_aggregate_sha256'],source_files=files,
            support_files={'scripts/lmstudio_lifecycle.mjs':sha(ROOT/'scripts/lmstudio_lifecycle.mjs')},
            final_check_files={p:sha(ROOT/p) for p in checks['args'] if p.endswith('.py')},evidence_sha256={p:sha(p) for p in refs},
            ordinary_delivery=dict(job_id='sj-0ca26f96a515',operation_id='sj-0ca26f96a515/r1/propose#1',invocation_id='75b7b4adf1b047efb19cf0c39113d072',actual_provider='claudeAgent',actual_model='claude-sonnet-5-5',state='DELIVERED',candidate_sha256=evaluation['candidate']['supervisor_deliver_final']['sha256'],usage_coverage='unknown',held_evaluator_cases=4,public_checker_cases=3),
            local_qualification=dict(invocation_id=native['invocation_id'],operation_id=native['operation_id'],native=native['native'],generation=native['generation'],event_cursor=native['event_cursor'],candidate_sha256=local['independent_public_check']['candidate_sha256'],usage=native['usage'],ordinary_source_delivery=False),
            historical_cohort=cohort,p02_preserved=protected,canonical_owner=snap['canonical']['supervisor_instance'],canonical_control=snap['canonical']['supervisor_control'],disk_free_bytes=snap['disk_free_bytes'],
            limits=['R1/R2 await Prompt04 composition and controls; actual model-weight training remains open','OpenCode session resume unqualified; Codex continuation is T3-owned with raw provider identity/usage unobservable','Local candidate checks have user OS permissions; diff is scoped to the workspace, not an OS sandbox','LM Studio logical API identity/full load configuration verified; physical bundle mapping and GPU-byte attestation unverified','One known uncertain-send test fails identically at untouched HEAD; historical G2 cause remains unresolved','Held evaluator freshness is relative to the original public checker; reserved TV shell remains unused','No exact-final full suite, publication, push, model swap or cleanup claimed'],disk_rid=hold['rid'])
        dump(OUT/'p03-acceptance-summary.json',acceptance)
        matrix=read(OUT/'p03-route-coverage.json');matrix['implementation_status']='ACCEPTED_SCOPED: final review fixes, operator proof controls, exact-source focused checks and CLI journeys completed.';matrix['acceptance']='p03-acceptance-summary.json';dump(OUT/'p03-route-coverage.json',matrix)
        snapshot_rel=Path(a.snapshot).resolve().relative_to(OUT.parent).as_posix()
        source=snap['source_aggregate_sha256'];owner=snap['canonical']['supervisor_instance']
        common=f'''Prompts02 and03 are **ACCEPTED_SCOPED** in local staging. [P02 acceptance](cohesive/p02-acceptance-summary.json) preserves the real same-Body Blender replacement/lost-ack/pause cases and image inspection. [P03 acceptance](cohesive/p03-acceptance-summary.json) binds the current source aggregate `{source}` at `{snap['git_head']}` on `C:/hive-work/cmp`, branch `build/prototype`. Source changes remain uncommitted; no push or publication.

Ordinary HIVE source job **sj-0ca26f96a515** delivered the runtime Claude-authored history repair against pinned `ce512f7`, preserving forward/rollback patches. Actual author `claudeAgent/claude-sonnet-5-5`; a different frozen evaluator passed 4/4 held cases and the immutable public checker passed 3/3. Candidate SHA256 `ef107a40120e1dd218db325600025c7f928d9fb9e9c1cfe18e161790778a1805`. T3 owns its session; the same invocation reattached at generation2 and usage stayed explicitly unknown. Developer adapter/recovery fixes are separate from that runtime delivery.

OpenCode1.18.33 with resident `openai/gpt-oss-20b` completed actual read/edit/check on an isolated copy of the existing pinned input. Invocation `{native['invocation_id']}`, native session `{native['native']['session_id']}`, ten turns, cursor31: the checker passed after the final edit and an independent rerun passed3/3. This local qualification is not another ordinary source-job delivery. Ten measured requests used85,389 input /1,118 output tokens; native output plus reasoning exactly matched gateway output and was never added twice. Earlier failed local proposals,26 total actual local requests/249,185 input/3,386 output, pre-send refusals and provider corrections remain recorded. [Route matrix](cohesive/p03-route-coverage.json) also records supported Codex start/observe/cancel/observed interruption/same-T3-thread continuation on actual `gpt-6.1-sol`; raw provider session identity and usage are unknown.

Final focused checks are [{Path(a.checks).name}](cohesive/{Path(a.checks).name}); both existing separate-process CLI journeys passed at the same source. Final [runtime snapshot]({snapshot_rel}) SHA256 `{sha(a.snapshot)}` confirms full original loaded-model configuration equality, no unsettled model/disk holds other than its own released audit reservation, all seven plans/bindings and accepted A/B artifacts unchanged, and both Android jobs AWAITING_CHECK. Existing registered supervisor was cooperatively restarted onto these bytes and is held paused: PID{owner['pid']}/start token{owner['token']} at that observation only. Re-observe before controls.

All twelve objectives and48/15 dispositions remain. R1/R2, OpenCode session resume, generic two-harness semantic continuation and actual model-weight training remain open. The historical12-job source cohort is still3 DELIVERED/9 FAILED. Reserved TV evaluator inputs were not opened. The coordinator has finished this prompt boundary; no implementation worker remains active. Resume Prompt04 from the ledger and refreshed packet without a new permission gate.'''
        for name in ('ENGINE_BUILD_RESULT.md','HIVE_PRESSURE_TEST_RESULTS.md','HIVE_LEARNING_AND_MODEL_LIFECYCLE.md','HIVE_RESUME_HANDOFF.md'):
            p=OUT.parent/name;t=p.read_text(encoding='utf-8').replace('## Current cohesive P02 acceptance / P03 execution checkpoint','## Historical P02 acceptance / P03 execution checkpoint').replace('## Current handoff — cohesive Prompt 01 accepted','## Historical handoff — cohesive Prompt 01 accepted');write(p,t)
            section(p,'## Current cohesive P02/P03 acceptance and prompt boundary',common,leading=True)
        p=OUT/'PROMPT_LEDGER.md';text=p.read_text(encoding='utf-8');lines=text.splitlines()
        for i,line in enumerate(lines):
            if line.startswith('| 03 useful source/harnesses |'):lines[i]='| 03 useful source/harnesses | ACCEPTED_SCOPED | Ordinary runtime Claude repair DELIVERED,4/4 held+3/3 public checks; actual resident OpenCode read/edit/check and T3 Codex controls/continuation qualified. [Exact scope](p03-acceptance-summary.json). |'
            if line.startswith('| 04 side tasks/control |'):lines[i]='| 04 side tasks/control | READY_AFTER_02_03 | Next prompt: native task projection, pre-reply routing, independent cancel, promotion and composed R1/R2 useful result. |'
        assert sum(bool(re.match(r'^\| (?:0[1-9]|1[0-2]) ',x)) for x in lines)==12
        write(p,'\n'.join(lines)+'\n');section(p,'## Current P02/P03 acceptance and next prompt',common.replace('(cohesive/','(').replace(']('+snapshot_rel,'](../'+snapshot_rel),leading=True)
        p=OUT/'CAPABILITY_DELTA.md';t=p.read_text(encoding='utf-8');t='# Cohesive capability delta — P02/P03 accepted scope\n\nPrompts02/03 are accepted for the evidence in [P02](p02-acceptance-summary.json), [P03](p03-acceptance-summary.json) and the [route matrix](p03-route-coverage.json). All48 capability and15 principle dispositions remain; R1/R2 are for Prompt04. The inspected baseline below is historical.\n\n'+t[t.index('Inspected source:'):]
        updates={
            'A02':'| A02 | V T3-owned native Codex gpt-6.1-sol start/observe/cancel, observed interruption and same-thread continuation | Raw provider session/usage unobservable; portable context and task UI: P04/P05 |',
            'A03':'| A03 | V runtime T3 Claude host callback, same-invocation generation2 adoption, ordinary HIVE DELIVERED; separate held evaluator4/4+public3/3 | General task controls/context: P04/P05; usage unknown |',
            'A04':'| A04 | V installed OpenCode1.18.33 + resident GPT read/edit/check, public3/3, ten fully accounted requests | OpenCode session resume unqualified; broader task routing: P05/P08 |',
            'E38':'| E38 | V pinned runtime source repair, exact forward/rollback and delivery hashes; historical cohort retained | Expected-revision activation of useful new changes: P07/P11 |',
            'F41':'| F41 | V Blender Body continuity/reopen/images and T3-owned Codex native control/continuation | Composed R1/R2 and portable continuation: P04/P05 |',
            'F42':'| F42 | V ordinary runtime Claude useful repair,4/4 independent held and3/3 public cases; local OpenCode public3/3 | Historical cohort3 DELIVERED/9 FAILED preserved; broader lineage-separated evaluation: P08 |',
            'P01':'| P01 | V scoped real persistent Body and ordinary runtime useful source repair; composed user journeys P04/P07. |',
            'P05':'| P05 | V canonical all-attempt local usage; native output+reasoning compared without double counting; T3 unknowns explicit. |'}
        lines=t.splitlines()
        for i,line in enumerate(lines):
            for k,v in updates.items():
                if line.startswith('| '+k+' |'):lines[i]=v
        assert sum(bool(re.match(r'^\| [A-F]\d\d \|',x)) for x in lines)==48
        assert sum(bool(re.match(r'^\| P\d\d \|',x)) for x in lines)==15
        write(p,'\n'.join(lines)+'\n')
        resolution='''Coordinator acceptance follows the historical reviews below; their earlier pending statements are time-bound, not current status. The final Opus review (`p03-final-integration-review.md`) found no high-severity replay/release/booking defect and identified ten further issues. Final fixes and evidence:

| Finding | Final disposition |
|---|---|
| Capture failure froze an unsent invocation; capture held SQLite write lock | Capture precedes the write transaction; known OS/JSON/subprocess failures are REFUSED. Regression performs another Store write/lease during capture and proves final resource admission still fences it. |
| Disk refusal became UNKNOWN | Known pre-native disk refusal is REFUSED and reaches ordinary BLOCKED(disk) with dynamic wake. Post-start uncertainty remains held. |
| Shared capture request file/full environment | Read-only SDK request goes over stdin in a distinct admitted capture directory with a minimal environment. No inherited API keys/NODE_OPTIONS. Candidate checks still have user OS access; no whole-machine sandbox claim. |
| Operator recovery dead ends | Thin harness pending/status/supply/supersede/reconcile CLI; redo/accept retain old invocation/history and require resolved holds plus structured native terminal proof when uncertain. A dead/parked Mind or absent local holds cannot prove a T3 child stopped. No implicit hold release. Accept without a candidate carries a diagnostic and still cannot bypass apply/check. |
| Response model not compared | Missing/wrong response model freezes further calls and withholds edits; completed measured usage remains booked and the physical slot settles. Restart retains the mismatch. |
| Late T3 callback accepted | Deadline-bound late callbacks are evidence only; on-time durable results remain recoverable after deadline. |
| Non-object T3 result crashed | Diagnosed FAILED result retains usage; no edits. |
| Native Windows home/AppData missing | HOME/USERPROFILE/APPDATA/LOCALAPPDATA point into admitted invocation paths. Real Python home test and installed native runs pass. |
| Nested .git sizing mismatch | Sizing/staging/hash scopes agree; nested .git changes remain visible. |
| Resource provenance indirect | Exact lease IDs, logical resident identity/config hashes and capture artifact references reach bridge/source receipts. |

Root check `p02-test-p03-root-final-fixes` ran152 cases:148 passed, four new assertions used the wrong status dictionary key. Those assertions were corrected and all four passed in `p02-test-p03-capture-assertion-fix`; runtime bytes did not change. All real installed OpenCode stub cases passed. Only the disjoint bridge changed during that run, so it is not an exact-whole-tree pass claim. The final stable-source check/e2e receipts and p03-bridge-review-fixes.md close integration. The known pre-existing uncertain-send test failure remains separate, reproduced earlier at untouched HEAD.

Actual qualification includes the retained environment failure, failed syntax candidate, changed placement-first packet and final local public3/3 pass. Claude's separately frozen candidate delivered through ordinary source apply/check/behavior/deliver and passed held4/4/public3/3. OpenCode session recovery and unobservable T3 raw provider identifiers/usage remain named limits. See p03-acceptance-summary.json for exact hashes and current scope.'''
        section(OUT/'P03_REVIEW_RESOLUTION.md','## Current accepted scope and final review resolution',resolution,leading=True)
        section(OUT/'P03_REVIEW_RESOLUTION.md','## Final fixture capacity and disk accounting','The wider bridgefix-9 run retained three failures: the independently reproduced baseline uncertain-send failure, and two Body fault tests that reached the real disk refusal before their injected fault. Their isolated fixture capacity is now deterministic; production admission and the canonical outer test reservation are unchanged. The final stable-source receipt records their rerun with the bridge/source/CLI checks. That earlier wider run measured 54,186,467 bytes against its 40 MiB temp estimate; this is a documented estimate overrun, not an OS quota claim. The final focused run declared 48 MiB temp plus 8 MiB report/Store overhead, and its measured footprint and released hold are retained in the receipt. No files were deleted to obtain a pass.')
        section(OUT/'P02_SHARED_CONTRACT.md','## P03 exercised bridge and ownership release','All P02/P03 source ownership has returned to the coordinator. Native local read/edit/check, T3-owned Codex control/continuation, and ordinary source Claude delivery are bound in p03-acceptance-summary.json. Intent/outbox, invocation identity, generation reattachment, usage book-once and late result evidence share the canonical Store. Structured operator native-exit proof does not replace actual observation, stop a process or release a resource hold. No second scheduler, queue or supervisor was introduced.')
        runbook='''P03 acceptance and exact receipts are in `build/engine-20261204/cohesive/p03-acceptance-summary.json` and `p03-route-coverage.json`. Use explicit cwd `C:/hive-work/cmp`, Python311, `PYTHONPATH=C:/hive-work/cmp/src`, and `PYTHONDONTWRITEBYTECODE=1`. Prefix these commands with `python -m hive --store C:/hive-work/demo/c5d`:

```
work harness-pending
work harness-status INVOCATION
work harness-supply INVOCATION --receipts HOST_RECEIPTS.json
work harness-reconcile RESERVATION --authority OPERATOR --evidence COMPLETION_PROOF
work disk-release RESERVATION --authority OPERATOR --evidence WRITER_EXIT_PROOF
work harness-supersede INVOCATION --authority OPERATOR --evidence OBSERVATION --native-proof NATIVE_PROOF.json
work reconcile JOB --step propose#N --redo --authority OPERATOR --evidence OBSERVATION --native-proof NATIVE_PROOF.json
```

Pending/status are read-only. For T3 routes, the authenticated parent owns delegate/read/control, records the actual provider/model and native task/thread/run/cursor receipts, then supplies them. HIVE does not create a second T3 session owner or daemon. Late callbacks remain evidence; an on-time durable result can be recovered after its deadline. Unknown usage stays unknown. Local gateway usage is authoritative; native output plus reasoning is a comparison, never added again.

Before supersede/redo, positively observe native execution and result writers stopped and resolve each matching model/disk hold through its own evidence path. A stop request, dead Mind, absent directory, parked source job, or empty hold list is insufficient. `--native-proof` takes a JSON object (or list for several invocations), schema `hive-harness-native-proof-v1`: exact invocation/task/operation/route/native request digest; native terminal state (`completed`, `interrupted`, `cancelled`), `active_run_id: null`, task/session/thread identity, last cursor or terminal receipt ref; observer and Unix time. T3 requires the provider, echoed request digest and every known task/thread identity. Local proof additionally binds the invocation directory, `writers.exited: true`, writer-exit evidence, and retained native session if present. The refusal prints the exact template. Proof is persisted and hashed; validation checks structure and binding, while the operator owns the truth of the observation. These commands stop nothing and do not implicitly release holds. `--accept` without a candidate records a diagnostic; it cannot bypass ordinary apply/check.

Local OpenCode read/edit/check passed on the pinned isolated historical input. Session `-s` resume remains unqualified. Candidate checks execute with user OS access; the post-run tree diff constrains delivered workspace changes and is not an OS sandbox. LM Studio logical resident identity and complete load configuration are captured; physical bundle-to-GGUF mapping is explicitly unverified. Preserve all native ledgers, session stores, failed candidates, forward/rollback patches and held evaluator boundaries.

For source reload, use the existing cooperative `p02-test-acceptance-helper.py restart` only after a fresh owner/start-token observation, global pause, and no healthy Body. It observes old-owner exit before starting the same registered task. Keep the boundary pause in place; never substitute a Task Scheduler End or tree kill for designated Mind replacement.'''
        for name in ('WORK_ORDER_RUNBOOK.md','ENGINE_RUNBOOK.md'):
            section(ROOT/'docs'/name,'## Exercised P03 harness routes and operator recovery',runbook)
        packet=f'''Prompt02 and03 are complete for their recorded scope. Resume Prompt04, then Prompt05 only after its dependencies are exercised. This is a prompt-boundary context handoff, not a new permission gate.

First read PROMPT_LEDGER.md, P02/P03 acceptance summaries and review resolutions, P02_SHARED_CONTRACT.md, DISK_POLICY.md, P01_BINDINGS.md and p03-route-coverage.json. The exact seven source plans/hashes remain in source-plans.json: read the common directive plus exact Prompt04/05 and their named master sections before new assignments. Keep all twelve objectives and48/15 dispositions.

Source C:/hive-work/cmp, branch build/prototype, HEAD{snap['git_head']}, authorized uncommitted aggregate `{source}`. Never reset to earlier source. Last snapshot `{snapshot_rel}` (relative to build/engine-20261204), SHA256{sha(a.snapshot)}. Canonical Store C:/hive-work/demo/c5d. Existing HIVE-supervisor-c5d owner PID{owner['pid']}/token{owner['token']} was paused/alive; that is evidence, not future signal authority. Re-observe actual dirty state, owner/token, holds, disk and complete loaded-model config. No workers remain active. Source ownership is released.

P02 real Blender cases wo-0ab27e440c0e0a7d and wo-50796f748763f471 are accepted: same healthy native identity across designated Mind replacement, one-effect lost-ack readback, matching held-pause resume, isolated projections, observer reopen and actual image inspection. Do not rerun accepted effects. P03 ordinary runtime Claude repair sj-0ca26f96a515 is DELIVERED/VERIFIED and held-evaluated4/4, public3/3. OpenCode real read/edit/check and T3 Codex start/observe/control/continuation are qualified at the matrix's scope. Historical12 source jobs remain3 DELIVERED/9 FAILED; preserve all failures/counters/provider labels with corrective actual identities appended.

R1/R2 remain open: Prompt04 must compose the useful native/coding results with native task projection, pre-first-reply task routing, independent side controls and once-only promotion. Do not declare them done merely from P02/P03. Prompt05 owns portable current context/compaction and actual two-harness semantic continuation. OpenCode -s resume is unqualified, T3 owns its Codex/Claude sessions, and no HIVE-callable authenticated delegate endpoint exists: use the host callback, never another owner/daemon. The new harness operator CLI records structured native proof; no dead Mind or bare cancel proves a writer stopped.

Call studio-brain context on resume; read only relevant named notes/skills. Before every new delegate call both Ruflo route hooks, retain weak/default status and actual provider/model identity. Use fresh Sol diagnosis and scoped authorized Claude workers with explicit file ownership. T3 parent metadata remains D:/; FIRST child command must use cwd C:/hive-work/cmp and prove root/branch/HEAD. No project rebind/worktree/provider change is needed for that metadata mismatch.

Local staging/$0 extra spend only. No push/publication/live MOM edits, model swap, broad deletion or unrelated interruption. Last free bytes{snap['disk_free_bytes']}; remeasure and declare actual new destinations/demands under P01 before native writes. A proposed deletion of five unchanged copies was automatically rejected (sandbox approval disabled); nothing was deleted. Retain them. Heavy caches/Docker/weights remain separately unqualified. Preserve old A/B, P02 A/B and Android AWAITING_CHECK. Held source evaluator material remains separate; parent/implementers must not open it. Reserved TV evaluation is still unused and is not a repair oracle. Actual model-weight training remains open. Use these existing reports/ledger, not another task authority.'''
        p=OUT/'NEXT_PROMPT_PACKETS.md';old=p.read_text(encoding='utf-8');old=old.replace('# Fresh coordinator entry — Prompts 02 and 03','# Historical coordinator entry — Prompts 02 and 03',1)
        write(p,'# Fresh coordinator entry — Prompt04 after accepted02/03\n\n'+packet+'\n\n'+old)
        print(json.dumps(dict(summary=str(OUT/'p03-acceptance-summary.json'),sha256=sha(OUT/'p03-acceptance-summary.json'),source=source,ledger_objectives=12,capabilities=48,principles=15)))
    finally:print(json.dumps(dict(disk=D.release(CANON,hold['rid'],'ok')['state'])))

if __name__=='__main__':main()
