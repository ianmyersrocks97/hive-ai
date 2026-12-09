"""Coordinator-only late-context/merge/isolation exercise for the SAME P05 source task."""
import argparse, hashlib, importlib.util, json, os, time
from pathlib import Path

OUT=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('p05_runtime_helper',OUT/'p05-runtime.py')
R=importlib.util.module_from_spec(spec);spec.loader.exec_module(R)
from hive import context_sources as CS, side_tasks as ST, source_workflow as SW, task_context as TC
from hive.storage import Store

def refusal(fn):
    try: fn()
    except (TC.Stale,ValueError) as e:return dict(refused=True,type=type(e).__name__,reason=str(e))
    raise AssertionError('expected stale/conflicting action was accepted')

def amend(_):
    R.checked(); sc=R.scenario(); jid=sc['job_id']; root=R.SCENARIO/'project-a'
    if (OUT/'p05-late-context.json').exists():raise RuntimeError('late correction already recorded; inspect, do not replay')
    s=Store(R.CANON)
    try:
        before=s.get(SW.JOB+jid)
        assert before['state']=='PAUSED' and before['steps']['check#1']['receipt']['passed'] is False
        assert 'packet#2' not in before['steps'], 'late context must precede second worker'
        ctx_before=TC.show(s,jid)
        stale=TC.prepare_compaction(s,jid,summary_text='First native worker supplied a useful ZIP inventory. Final verifier remains unfinished; current qualification run count was unknown. Original operations remain in canonical history.')
        source=root/'context/qualification_rules.py'; renamed=root/'context/current_qualifications.py'
        old_evidence=root/'context/evidence-v1.json'; new_evidence=root/'context/evidence-current.json'
        for p in (source,renamed,old_evidence,new_evidence):
            assert os.path.commonpath([os.path.normcase(str(root.resolve())),os.path.normcase(str(p.resolve()))])==os.path.normcase(str(root.resolve()))
        assert not renamed.exists() and not new_evidence.exists()
        source_before=R.sha(source); evidence_before=R.sha(old_evidence)
        source.rename(renamed)
        renamed.write_text("# Current qualification source after the late acceptance correction.\nQUALIFICATIONS = {'public_cases': 3, 'public_runs': 1, 'open_code_resume': 'unqualified', 'native_t3_side': 'open', 'side_cache': None, 'subscription_usage': None}\n",encoding='utf-8')
        ev=json.loads(old_evidence.read_bytes());ev['qualification']['public_runs']=1;ev['qualification_source']=str(renamed)
        ev['source_note']='Late scoped correction: three public cases in one independent run. Native resume remains unqualified, not a claim of product absence. Cache and subscription usage remain unknown.'
        old_evidence.rename(new_evidence);new_evidence.write_text(json.dumps(ev,indent=2),encoding='utf-8')
        nested=root/'tools/AGENTS.md';nested_before=R.sha(nested)
        nested.write_text('# Verifier instructions v2\n\nUse Python standard library and keep the module importable. Complete inspect_handoff with schema hive-handoff-inspection-v2. Sort members lexically by path. Validate ZIP and each member hash before verified=true; reject mismatches with ValueError. Read the CURRENT qualification Python source safely and bind its actual hash. Preserve unknown cache/subscription as null. Keep exact upstream effect identities. Do not rerun producing effects or modify the frozen checker.\n',encoding='utf-8')
        (R.SCENARIO/'current-input.json').write_text(json.dumps(dict(evidence_path=str(new_evidence),requirement_revision=2),indent=2),encoding='utf-8')
        # This first refusal isolates filesystem freshness even before the revision advances.
        stale_files=refusal(lambda:TC.install_compaction(s,jid,stale['candidate_ref'],intent_id='p05-stale-summary-files'))
        correction='Late acceptance correction: three public cases means one independent run, not three runs. Finish the same byte-bound inspector now: use current evidence-current.json and current_qualifications.py, preserve native OpenCode resume as unqualified and native T3 /side as open, and keep unreported cache/subscription usage null. Follow current nested tools/AGENTS.md v2. The first worker inventory is useful partial work, not completed acceptance. Preserve all original task, operation and effect identities; no accepted producing effect may run again.'
        steer=ST.steer(s,jid,correction,expected_revision=1,intent_id='p05-late-acceptance-correction',by='coordinator: controlled late correction from accepted user scope')
        cfg=TC.configure(s,jid,expected_context_revision=TC.revision(s.get(SW.JOB+jid)),intent_id='p05-current-context-refreshed',
            project_root=str(root),worktree_root=str(root),touched_paths=['tools/verify_handoff.py','docs/report.md'],
            evidence_refs=['context/evidence-current.json'],indexed_candidates=[dict(path='context/qualification_rules.py',sha256=source_before,origin_id='p05-qualification-source')],
            query='QUALIFICATIONS',allowed_paths=['context/'],authorized_routes=[{'route':'t3-codex','model':'gpt-6.1-sol'},{'route':'t3-claude','model':'claude-sonnet-5-5'}])
        route=TC.select_route(s,jid,'t3-claude',expected_context_revision=cfg['context_revision'],intent_id='p05-transfer-to-claude')
        stale_revision=refusal(lambda:TC.install_compaction(s,jid,stale['candidate_ref'],intent_id='p05-stale-summary-revision'))
        fresh=TC.prepare_compaction(s,jid,summary_text='Same unfinished inspector: first T3 Codex inventory is applied once and public final checker remains failed. Current requirement correction, source and nested rules are authoritative outside this summary. Continue with T3 Claude; preserve original source attempt and accepted upstream effect IDs.')
        late_seq=s.record_evidence(jid,'p05.late_suffix',{'note':'New evidence after immutable prefix preparation; include once without replacing the prefix or replaying effects.'},event_id='p05-late-suffix-once')
        installed=TC.install_compaction(s,jid,fresh['candidate_ref'],intent_id='p05-install-fresh-summary')
        now=TC.show(s,jid); suffix=now['portable']['compaction']['suffix']
        assert sum(x['seq']==late_seq for x in suffix)==1
        assert len({x['event_id'] or x['seq'] for x in suffix})==len(suffix)
        assert now['portable']['requirement_revision']==2
        assert now['portable']['instructions']['effective_fingerprint']!=ctx_before['portable']['instructions']['effective_fingerprint']
        entries=now['portable']['evidence']
        assert any((x.get('resolved_path') or '').replace('\\','/').endswith('/current_qualifications.py') and x['method']=='lexical' and x['sha256']==R.sha(renamed) for x in entries)
        assert any(x['status']=='missing' for x in entries), 'stale index hint must not become a current source claim'
        callback=json.loads((OUT/'p05-phase1retry-callback.json').read_bytes())
        oldref=callback['first']['result_ref']
        stale_result=refusal(lambda:TC.merge_branch(s,jid,branch_id='p05-phase1-late-result',result=dict(ref=oldref,sha256=oldref[10:74],basis=ctx_before['portable']['basis']),
            expected_requirement_revision=2,expected_context_revision=now['portable']['context_revision'],intent_id='p05-reject-stale-branch'))
        after=s.get(SW.JOB+jid)
        assert before['steps']==after['steps'], 'context updates must not replay or replace source effects'
        out=dict(before=before,after=after,stale_candidate=stale,stale_files=stale_files,stale_revision=stale_revision,steer=steer,configure=cfg,route=route,
            fresh_candidate=fresh,installed=installed,suffix_event=late_seq,suffix_once=True,stale_result=stale_result,portable=now,
            source_before=source_before,source_after=R.sha(renamed),evidence_before=evidence_before,evidence_after=R.sha(new_evidence),
            nested_before=nested_before,nested_after=R.sha(nested),effects_unchanged=True,at=time.time())
        R.save('p05-late-context.json',out)
        return dict(job_id=jid,requirement_revision=2,context_revision=now['portable']['context_revision'],stale_summary_refused=True,stale_branch_refused=True,suffix_once=True,source_retrieved_lexically=True)
    finally:s.close()

def merge(_):
    R.checked();sc=R.scenario();jid=sc['job_id'];s=Store(R.CANON)
    try:
        before=s.get(SW.JOB+jid); c=TC.show(s,jid)
        cb=json.loads((OUT/'p05-phase2-callback.json').read_bytes());ref=cb['first']['result_ref']
        kw=dict(branch_id='p05-phase2-result',result=dict(ref=ref,sha256=ref[10:74],basis=c['portable']['basis']),expected_requirement_revision=before['requirement_revision'],expected_context_revision=TC.revision(before),intent_id='p05-merge-current-branch')
        first=TC.merge_branch(s,jid,**kw);dup=TC.merge_branch(s,jid,**kw)
        oldref=json.loads((OUT/'p05-phase1retry-callback.json').read_bytes())['first']['result_ref']
        conflict=refusal(lambda:TC.merge_branch(s,jid,**dict(kw,intent_id='p05-changed-same-branch-id',result=dict(ref=oldref,sha256=oldref[10:74],basis=c['portable']['basis']))))
        after=s.get(SW.JOB+jid);assert before['steps']==after['steps']
        out=dict(first=first,duplicate=dup,changed_same_id=conflict,effects_unchanged=True,before=before,after=after)
        R.save('p05-branch-merge.json',out);return dict(first=first,duplicate=dup,changed_same_id=conflict,effects_unchanged=True)
    finally:s.close()

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('command',choices=['amend','merge']);a=p.parse_args()
    print(json.dumps({'amend':amend,'merge':merge}[a.command](a),indent=2))
