import importlib.util
from pathlib import Path
import pytest
from hive.storage import Store

path=Path(__file__).parents[1]/'p08-runtime.py'
spec=importlib.util.spec_from_file_location('p08_runtime_test',path)
R=importlib.util.module_from_spec(spec);spec.loader.exec_module(R)

def test_control_transaction_and_owner_change(tmp_path,monkeypatch):
    s=Store(tmp_path/'store');owner={'owner':'expected','pid':123,'token':'old-token'}
    try:
        monkeypatch.setattr(R.B,'identity_state',lambda _: 'alive')
        s.set('supervisor/instance',owner);s.set(R.SV.CTL,{'pause':True,'stop':False,'other':'preserved'})
        R.control_owned(s,owner,pause=False,stop=True)
        assert s.get(R.SV.CTL)=={'pause':False,'stop':True,'other':'preserved'}
        s.set('supervisor/instance',dict(owner,token='reused-pid-new-token'))
        with pytest.raises(AssertionError):R.control_owned(s,owner,pause=True)
        assert s.get(R.SV.CTL)=={'pause':False,'stop':True,'other':'preserved'}
        s.set('supervisor/instance',{})
        monkeypatch.setattr(R.B,'identity_state',lambda _: 'alive')
        with pytest.raises(AssertionError):R.control_owned(s,owner,pause=False)
        R.control_owned(s,owner,pause=True)
        monkeypatch.setattr(R.B,'identity_state',lambda _: 'dead')
        R.control_owned(s,owner,pause=True)
        assert s.get(R.SV.CTL)=={'pause':True,'stop':True,'other':'preserved'}
    finally:s.close()

def test_empty_queue_refuses_before_unpause(tmp_path,monkeypatch):
    s=Store(tmp_path/'store')
    try:
        initial={'pause':True,'stop':True}
        s.set(R.SV.CTL,initial)
        monkeypatch.setattr(R.SW,'next_runnable',lambda _:None)
        monkeypatch.setattr(R.W,'next_runnable',lambda _:None)
        monkeypatch.setattr(R.WG,'pending_hooks',lambda _:[])
        with pytest.raises(AssertionError,match='no runnable P08'):
            R.require_pending(s,{'wo-old'})
        assert s.get(R.SV.CTL)==initial
        monkeypatch.setattr(R.W,'next_runnable',lambda _:'wo-unrelated')
        with pytest.raises(AssertionError,match='unrelated'):
            R.require_pending(s,{'wo-old'})
        monkeypatch.setattr(R.W,'next_runnable',lambda _:'wo-new')
        R.require_pending(s,{'wo-new'})
        monkeypatch.setattr(R.W,'next_runnable',lambda _:None)
        monkeypatch.setattr(R.WG,'pending_hooks',lambda _:[{'hook_id':'pending','binding':{'task_id':'unrelated'}}])
        with pytest.raises(AssertionError,match='unrelated pending hook'):
            R.require_pending(s,{'wo-old'})
        monkeypatch.setattr(R.WG,'pending_hooks',lambda _:[{'hook_id':'pending','binding':{'task_id':'wo-old'}}])
        R.require_pending(s,{'wo-old'})
        assert s.get(R.SV.CTL)==initial
    finally:s.close()

@pytest.mark.parametrize('present',[False,True])
@pytest.mark.parametrize('state',['dead','unknown'])
def test_no_permissive_control_without_live_owner(tmp_path,monkeypatch,present,state):
    s=Store(tmp_path/'store');owner={'owner':'expected','pid':123,'token':'old-token'}
    try:
        s.set('supervisor/instance',owner if present else {})
        initial={'pause':True,'stop':True,'other':'preserved'}
        s.set(R.SV.CTL,initial)
        monkeypatch.setattr(R.B,'identity_state',lambda _:state)
        for values in ({'pause':False},{'stop':False},{'pause':True,'stop':False}):
            with pytest.raises(AssertionError):R.control_owned(s,owner,**values)
            assert s.get(R.SV.CTL)==initial
        if state=='dead':R.control_owned(s,owner,pause=True,stop=True)
        else:
            with pytest.raises(AssertionError):R.control_owned(s,owner,pause=True,stop=True)
        assert s.get(R.SV.CTL)==initial
    finally:s.close()
