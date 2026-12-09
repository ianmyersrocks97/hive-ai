import hashlib
from hive import executable_skills as ES, skill_specialist as SS
from hive.storage import Store

def snapshot(root):
    return {str(p.relative_to(root)):(p.stat().st_mtime_ns,hashlib.sha256(p.read_bytes()).hexdigest()) for p in root.rglob('*') if p.is_file()}

def test_readonly_justified_declines_end_to_end(tmp_path,monkeypatch):
    root=tmp_path/'store';s=Store(root)
    ep=s.put_artifact({'grounded_failure':True})
    doc=s.put_artifact({'declines':[{'id':'learned_bad','learned_from':'imp1'}]})
    s.set(ES.K_REC+'sk1',{'active_version':1,'versions':{'1':doc},'candidates':[]})
    s.set(ES.K_IMP+'imp1',{'failure_class':'CHECK_FAILED','episode_ref':ep})
    base={'skill_id':'sk1','version':1,'state':'DECLINED','data_kind':'real','decline_justified':True,'source_group':'decline-fixture','features':{},'stats':{},'prereq_ok':True}
    s.set(ES.K_INV+'learned',dict(base,inv_id='learned',decline='learned_bad'))
    s.set(ES.K_INV+'structural',dict(base,inv_id='structural',decline='extension_outside_skill',basis={'contract_extensions':['.py'],'skill_extensions':['.kt']}))
    s.set(ES.K_INV+'heuristic',dict(base,inv_id='heuristic',decline='objective_unrelated'))
    s.close();before=snapshot(root)
    def forbidden(*a,**k):raise AssertionError('writable Store used during readonly decline')
    monkeypatch.setattr(ES,'Store',forbidden);monkeypatch.setattr(SS,'Store',forbidden)
    ds=SS.export_dataset(root,readonly=True)
    assert {e['id'] for e in ds['examples']}=={'learned','structural'}
    assert all(e['label']==0 and e['provenance']['kind']=='justified_decline' for e in ds['examples'])
    assert ds['excluded_counts']=={'unknown_label':1}
    assert snapshot(root)==before
    (root/ep).write_bytes(b'tampered')
    ds2=SS.export_dataset(root,readonly=True)
    assert {e['id'] for e in ds2['examples']}=={'structural'}
    assert ds2['excluded_counts']=={'unknown_label':2}


def test_missing_contract_reader_and_trainer_agree(tmp_path):
    from hive import outcome_learning as OL
    root=tmp_path/'missing-contract';s=Store(root);tid='sj-000000000099'
    s.set(ES.SRC_JOB+tid,{'job_id':tid,'state':'FAILED','outcome':'FAILED','contract_ref':None,'skills':{'invoked':'sk1'},'steps':{'check#1':{'state':'DONE','receipt':{'passed':False,'diagnostic':{'kind':'CHECK_FAILED'},'checks':[{'name':'unit','status':'FAIL'}]}}}})
    s.set(ES.K_INV+'missing-contract',{'inv_id':'missing-contract','skill_id':'sk1','version':1,'job_id':tid,'state':'AWAITING_CHECK','data_kind':'real','source_group':'g','features':{},'stats':{}})
    s.close()
    rec=OL.collect(root,[tid])['records'][0]
    ds=SS.export_dataset(root,readonly=True)
    assert rec['outcome']['skill_applicability_label'] is None
    assert ds['examples']==[], 'trainer still emits negative label despite missing contract; reader suppresses it'
