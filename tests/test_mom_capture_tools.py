import json
from pathlib import Path
import pytest
from hive import mom_capture_tools as M


def packet(tmp_path):
    source = tmp_path / 'input'
    source.mkdir()
    (source / 'recipe.json').write_bytes((M.PROVIDER / 'inputs/positive.json').read_bytes())
    return {'goal':'Capture owned replay', 'action':'capture', 'args':{}, 'input':str(source),
            'artifact':str(tmp_path / 'output/capture-receipt.json')}


def test_no_model_selected_command_or_unfrozen_recipe(tmp_path):
    p = packet(tmp_path)
    p['args'] = {'command':'arbitrary-shell-command'}
    with pytest.raises(ValueError, match='empty args'):
        M.execute(p)
    p['args'] = {}
    recipe = json.loads((Path(p['input'])/'recipe.json').read_text())
    recipe['replay']['frames'] = 100000
    (Path(p['input'])/'recipe.json').write_text(json.dumps(recipe))
    with pytest.raises(ValueError, match='frozen Tub Flight'):
        M.execute(p)


def test_changed_pinned_worker_refused(tmp_path, monkeypatch):
    p = packet(tmp_path)
    monkeypatch.setattr(M, 'PINS', {'tools/capture.mjs':'0'*64})
    with pytest.raises(ValueError, match='dependency changed'):
        M.execute(p)


def test_observer_refuses_artifact_changed_after_receipt(tmp_path, monkeypatch):
    p = packet(tmp_path)
    root, cfg, recipe, artifact = M.contract(p)
    monkeypatch.setattr(M, 'contract', lambda _: (root,cfg,recipe,artifact))
    for name in M.OUTPUTS:
        (artifact.parent/name).write_bytes(b'fixture artifact')
    hashes = {name:M.digest(artifact.parent/name) for name in M.OUTPUTS}
    artifact.write_text(json.dumps({'schema':'mom-work-capture-v1','recipe':recipe,'outputs':hashes}))
    (artifact.parent/'Tub-Flight.mp4').write_bytes(b'modified video')
    monkeypatch.setattr(M, '_run', lambda *a,**kw: pytest.fail('corrupt output must be rejected before verifier process'))
    with pytest.raises(ValueError, match='artifact changed'):
        M.observe(p)
