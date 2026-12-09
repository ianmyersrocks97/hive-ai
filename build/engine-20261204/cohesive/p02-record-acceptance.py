"""Record observed P02 acceptance without changing canonical jobs or historical receipts."""
import hashlib, json, time
from pathlib import Path
from hive import disk_admission as D
from hive.storage import Store

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
CANON = Path('C:/hive-work/demo/c5d')
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p): return json.loads(Path(p).read_bytes())
def write(p, text): Path(p).write_text(text, encoding='utf-8')
def append(p, marker, text):
    prior = Path(p).read_text(encoding='utf-8')
    if marker not in prior: write(p, prior.rstrip() + '\n\n' + marker + '\n\n' + text.strip() + '\n')
def lead(p, marker, text):
    prior = Path(p).read_text(encoding='utf-8')
    if marker not in prior:
        first, rest = prior.split('\n', 1)
        write(p, first + '\n\n' + marker + '\n\n' + text.strip() + '\n\n' + rest.lstrip())

lease = D.reserve(CANON, 'p02-acceptance-record:' + str(time.time_ns()), [
    dict(path=str(ROOT / 'build/engine-20261204'), bytes=12 << 20, kind='output', observe_growth=False),
    dict(path=str(ROOT / 'docs'), bytes=2 << 20, kind='output', observe_growth=False),
    dict(path=str(CANON), bytes=4 << 20, kind='output', observe_growth=False)])
try:
    audit_path = OUT.parent / 'autonomous/operational-snapshots/cohesive-p02-audit-1796447482231948700/snapshot.json'
    audit = read(audit_path)
    source = {p.relative_to(ROOT).as_posix(): sha(p) for p in sorted((ROOT / 'src/hive').rglob('*.py'))}
    assert source == audit['source_files'], 'source changed since real acceptance'
    s = Store(CANON)
    cases = {}
    try:
        for case, jid, reopened in [('A', 'wo-0ab27e440c0e0a7d', 'p02-acceptance-reopen-1796447322668162500.json'),
                                    ('B', 'wo-50796f748763f471', 'p02-acceptance-reopen-1796447482000952400.json')]:
            vpath = OUT / f'p02-test-verify-{case}-{jid}.json'
            v = read(vpath); binding = s.read_artifact(v['binding_ref']); reopen = read(OUT / reopened)
            assert v['all_checks_pass'] and v['projection']['matches_current'] and not v['projection']['gaps']
            assert binding['source_aggregate_sha256'] == audit['source_aggregate_sha256']
            assert reopen['result']['manifest_equal'] and reopen['result']['receipt_outputs_match']
            folder = CANON / 'output/workorders' / jid / 'step-1/attempt-1'
            assert {n: sha(folder / n) for n in v['outputs']} == v['outputs']
            cases[case] = dict(job_id=jid, verification=v, binding=binding, verification_file=vpath.name,
                verification_sha256=sha(vpath), reopen_file=reopened, reopen_sha256=sha(OUT / reopened),
                visual=dict(reviewer='Codex coordinator, image-capable direct inspection with view_image',
                    inspected_files=[str(folder / 'preview.png')], output_hashes=v['outputs'],
                    pass_=True, observation='Full crowned character, both feet, sceptre, purple frame, stem and stage base visible with clear margin. No clipping or unintended visual artifacts observed. Black horizontal floor line is stage geometry. Wide portrait composition is 720x1280.',
                    qualification='Actual image inspection, separate from the deterministic observer. The original observer visual_review_pending field is preserved; this is appended review evidence.'))
    finally: s.close()
    held = read(OUT / 'p02-acceptance-verify-held-1796447401435604500.json')
    resume = read(OUT / 'p02-acceptance-resume-held-1796447419620611100.json')
    assert held['result']['held_ok'] and held['result']['restart_observed'] and resume['result']['stale_resume_kept_record_equal']
    summary = dict(schema='hive-p02-coordinator-acceptance-v1', status='ACCEPTED_SCOPED', at=time.time(),
        source_head='561aa33f0887cd6b1d135939e04327a4ba83fd87', source_aggregate_sha256=audit['source_aggregate_sha256'],
        source_files=source, audit=str(audit_path), audit_sha256=sha(audit_path), cases=cases,
        held_pause=dict(intent='ctl-dca3bec68b59', restart_verified=True, wrong_resume_rejected=True, matching_resume_only=True,
            verify_file='p02-acceptance-verify-held-1796447401435604500.json', resume_file='p02-acceptance-resume-held-1796447419620611100.json'),
        tests=dict(final_regressions='p02-test-final-review-repro.json', passed=49, e2e='e2e-p02-1796447219065899300/receipt.json', e2e_passed=2),
        limits=['Canonical c5d Blender topology only; generic adapters and other Store topologies are not qualified.',
                'Unknown effects keep resource holds. Cancellation request, acknowledgement, observed exit and resource release remain distinct.',
                'No R1/R2 result, model-weight training, P03 runtime repair or held evaluation follows from this P02 acceptance.',
                'Native disk reservation estimates are not measured native peaks or OS quotas.'], disk_rid=lease['rid'])
    write(OUT / 'p02-acceptance-summary.json', json.dumps(summary, indent=2))
    write(OUT / 'p02-visual-review.json', json.dumps({k:v['visual'] for k,v in cases.items()}, indent=2))
    common = '''Prompt02 is **ACCEPTED_SCOPED** for the canonical c5d persistent Blender Body. [Acceptance summary](cohesive/p02-acceptance-summary.json) binds exact inputs, requirement, source and outputs. Tested dirty source aggregate is `5f7881ea5a7de4ced3ffce527e53059667f798f068fcc0cbe4039c989b2f0293` on `561aa33` / `build/prototype`; no publication or live MOM edits.

Case A `wo-0ab27e440c0e0a7d` kept runner PID11084/token134409208854787576 and Blender PID15956/token134409208858343208 healthy after the designated Mind exited. Generation2 reattached to that same operation; VERIFIED with one attempt, one native execute and released resources. Case B `wo-50796f748763f471` suppressed acknowledgement after one real native effect, then recovered by completed-marker/output-hash readback with one native start; VERIFIED/RECONCILED. Its held pause survived a registered supervisor restart, rejected a wrong resume intent without changing the job, and continued only on the matching intent. Both isolated projections rebuild from canonical history without clearing Store (12 typed events each, no gaps, equal current records). Fresh Blender observers reopened both native scenes, and the coordinator inspected both images; purple/wide 720x1280 outputs include the full character, feet, sceptre and stage.

Final review findings were fixed and exercised: 49 focused regression tests and both existing separate-process CLI e2e journeys passed. Earlier broad-suite baseline failures remain reported separately. [Preservation snapshot](autonomous/operational-snapshots/cohesive-p02-audit-1796447482231948700/snapshot.json) confirms seven plans/bound input and order/accepted A/B unchanged, both Android jobs AWAITING_CHECK, full loaded GPT configuration equal, and no other disk/model holds at that checkpoint. This snapshot predates the newly running P03 source job.

P03 remains IN_PROGRESS. Ordinary source job `sj-7e258885e768` uses the pinned `ce512f7` defective base and derived contract `d019a7a09b79c723e21c4d392363a5a60ef32e066ba1bfca8b95539a6f03eb69`. Its first actual OpenCode/local-model route is now running through shared admission; delivery, separate held evaluation and actual Codex/Claude host routes are still unqualified. R1/R2 and actual model-weight training remain open. Historical receipts/counters/provider mislabels are retained; corrections append observed identities.'''
    for name in ('ENGINE_BUILD_RESULT.md', 'HIVE_PRESSURE_TEST_RESULTS.md', 'HIVE_LEARNING_AND_MODEL_LIFECYCLE.md', 'HIVE_RESUME_HANDOFF.md'):
        lead(OUT.parent / name, '## Current cohesive P02 acceptance / P03 execution checkpoint', common)
    p = OUT / 'PROMPT_LEDGER.md'; t = p.read_text(encoding='utf-8')
    lines = t.splitlines()
    for i, line in enumerate(lines):
        if line.startswith('| 02 persistent recovery |'):
            lines[i] = '| 02 persistent recovery | ACCEPTED_SCOPED | Real same healthy Blender Body through Mind replacement, lost-ack readback, held pause/restart/matching resume, isolated projections, fresh observer and actual image inspection. [Exact evidence](p02-acceptance-summary.json). |'
        if line.startswith('| 03 useful source/harnesses |'):
            lines[i] = '| 03 useful source/harnesses | IN_PROGRESS | Adapter/bridge and admission integrated; ordinary source job sj-7e258885e768 executing the real pinned history repair. Real route qualification, useful delivery and independent held evaluation pending. |'
    write(p, '\n'.join(lines) + '\n')
    append(p, '## P02 accepted / P03 actual execution checkpoint', common.replace('(cohesive/', '(').replace('(autonomous/', '(../autonomous/') + '\n\nAll previously named implementation/review workers are completed. Coordinator owns released source. Final Opus review actual identity is claudeAgent/claude-opus-5-5; effective effort is not observable. All twelve objectives and all 48/15 dispositions remain. PID4284/token134409210008232856 claimed the P03 job; the existing cooperative stop flag requests exit after that job. Re-observe current ownership before controls.')
    append(OUT / 'P02_REVIEW_RESOLUTION.md', '## Final Opus findings resolved and native acceptance', '''The final review completed as actual claudeAgent/claude-opus-5-5. Its full text and byte hashes remain in p02-final-integration-review.md and identity JSON. The three further findings were fixed before native acceptance: unexpected Mind-side Body plumbing errors retain a RUNNING recoverable attempt and unknown disk outcome; Popen/dispatch failure calls the registration-fenced abandon CAS; cancel/retry preserves a held pause until its matching resume. Regressions exercise a completed Body followed by acknowledgement Store failure without a second effect, failed launch, and pause/cancel/retry. The alleged double count was not reproduced: a GPU-concurrency2 regression with one physical unknown hold leaves one slot eligible.

Final exact-candidate run p02-test-final-review-repro.json has 49 passes; e2e-p02-1796447219065899300/receipt.json has two CLI journey passes. Real cases A/B/C and image inspection then passed at the same source aggregate; p02-acceptance-summary.json is coordinator ACCEPTED_SCOPED. All earlier pending/active statements are historical. No generic-adapter topology or full-suite acceptance is implied.''')
    append(OUT / 'P02_SHARED_CONTRACT.md', '## Exercised canonical contract', 'All prior file ownership has returned to the coordinator. p02-acceptance-summary.json qualifies same live runner/native identity, generation reattachment, one-effect lost-ack reconciliation, held pause across restart and typed projection reconstruction on canonical c5d. The runner retains ordinary containment and owns its native guard. Unknown disk/effect holds remain charged; abandoned unregistered launch does not itself prove every possible refusal writer exited. Superseded revision and late controls are evidence only. Other Store topologies and native families remain later qualifications.')
    cap = OUT / 'CAPABILITY_DELTA.md'; t = cap.read_text(encoding='utf-8')
    cut = t.index('Inspected source:')
    t = '# Cohesive capability delta — P02 acceptance / P03 execution\n\nPrompt02 canonical native recovery is accepted with [exact receipts](p02-acceptance-summary.json). P03 ordinary runtime repair sj-7e258885e768 is running; A02/A03/A04 and F42 useful repair remain pending. All 48 capability rows and 15 principle dispositions are retained. The inspected baseline below is historical.\n\n' + t[cut:]
    updates = {
        'B12':'| B12 | V narrow typed work/source controls; held pause survives registered restart, wrong intent rejected | Native task-specific steer/cancel expansion: P04 |',
        'C18':'| C18 | V canonical same healthy Body survives Mind loss, generation2 reattaches and finishes | Portable context/two-harness semantic continuation: P05 |',
        'C21':'| C21 | V fenced amendments/events; both native jobs rebuild isolated projections from canonical history, no gaps | Broader task graphs and portable state: P04/P05 |',
        'E35':'| E35 | V same Blender PID/start token survives designated Mind death and finishes at new generation; p02-acceptance-summary.json | Other native families/topologies and task controls: P04/P07 |',
        'E36':'| E36 | V atomic intent/outbox, strict native lost-ack readback proves one effect; unknown holds retained | Other effect families need their own receipts: P07 |',
        'F41':'| F41 | V canonical Blender Body continuity, fresh observer and actual image review; P02 acceptance | Native coding-harness continuity: P03 |',
    }
    lines = t.splitlines()
    for i,line in enumerate(lines):
        for key, val in updates.items():
            if line.startswith('| '+key+' |'): lines[i] = val
        if line.startswith('| P11 |'): lines[i] = '| P11 | V canonical healthy Body reattachment, strict lost-ack readback and held pause/restart; other effect families require qualification. |'
    write(cap, '\n'.join(lines) + '\n')
    assert sum(1 for l in lines if l.startswith('| ') and len(l)>6 and l[2] in 'ABCDEF' and l[3:5].isdigit()) == 48
    assert sum(1 for l in lines if l.startswith('| P') and l[3:5].isdigit()) == 15
    runbook = '''Canonical cases are recorded in `build/engine-20261204/cohesive/p02-acceptance-summary.json`. Use Python311 with explicit cwd `C:/hive-work/cmp`, `PYTHONPATH=C:/hive-work/cmp/src`, `PYTHONDONTWRITEBYTECODE=1`. The admitted helper `p02-test-acceptance-helper.py` used:

```
submit-mom
mind-replace --job wo-0ab27e440c0e0a7d --kill --restart --resume-queue --pause-after-reattach
verify --job wo-0ab27e440c0e0a7d --case A
reopen --job wo-0ab27e440c0e0a7d
submit-probe
fault --job wo-50796f748763f471
hold --job wo-50796f748763f471
restart
verify-held --job wo-50796f748763f471
resume-held --job wo-50796f748763f471
verify --job wo-50796f748763f471 --case B
reopen --job wo-50796f748763f471
```

These are receipts of completed labelled cases; do not blindly repeat fault controls on accepted jobs. The Mind replacement helper first pins the live canonical PID/start token and confirms a healthy runner/native identity, terminates only that Mind, then starts the same registered task. **Do not use Task Scheduler End/Stop or a tree kill while a Body runs**: that terminates the Body too. Ordinary restart uses cooperative stop and positively observes old-owner exit. Cancellation request, acknowledgement, native exit and resource release are separate facts. Unknown holds require proof of actual writer completion, never a dead Mind alone. Fresh observer reopen and actual image review are separate acceptance steps; append exact output hashes rather than editing earlier observer facts.'''
    for name in ('WORK_ORDER_RUNBOOK.md', 'ENGINE_RUNBOOK.md'):
        append(ROOT / 'docs' / name, '## Exercised P02 canonical recovery runbook', runbook)
    print(json.dumps(dict(summary=str(OUT/'p02-acceptance-summary.json'), sha256=sha(OUT/'p02-acceptance-summary.json'), source=summary['source_aggregate_sha256'], disk_rid=lease['rid'])))
finally:
    print(json.dumps(dict(disk_state=D.release(CANON, lease['rid'], 'ok')['state'])))
