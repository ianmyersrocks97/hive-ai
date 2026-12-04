import json
from pathlib import Path

import pytest

from hive import mom_work_tools as M
from hive import work_orders as W


def packet(tmp_path, variant='clean-8'):
    source = tmp_path / 'input'
    source.mkdir()
    (source / 'recipe.json').write_bytes((M.PROVIDER / 'inputs' / ('sprite-' + variant + '.json')).read_bytes())
    return {'goal': 'Recover copied owned sprite', 'input': str(source), 'args': {},
            'action': 'recover', 'artifact': str(tmp_path / 'result' / 'sprite-receipt.json')}


def test_registry_workorder_reopens_real_fixture(tmp_path):
    p = packet(tmp_path)
    registry = Path(__file__).resolve().parents[1] / 'configs/mom-work-tools.example.json'
    job = W.submit(tmp_path / 'state', {'goal': p['goal'], 'input': p['input'],
        'steps': [{'capability': 'mom.sprite'}]}, registry=registry)
    result = W.run_job(tmp_path / 'state', job['job_id'])
    assert result['state'] == 'VERIFIED', result.get('blocker')
    p['artifact'] = result['steps'][0]['accepted']
    assert M.observe(p)['facts']['consumers'] == 2
    target = Path(p['artifact']).parent / 'pickup.png'
    target.write_bytes(b'changed after execution')
    with pytest.raises(ValueError, match='changed'):
        M.observe(p)


def test_rejects_unfrozen_recipe_and_action(tmp_path):
    p = packet(tmp_path)
    p['args'] = {'script': 'anything.py'}
    with pytest.raises(ValueError, match='empty args'):
        M.execute(p)
    p['args'] = {}
    recipe_path = Path(p['input']) / 'recipe.json'
    recipe = json.loads(recipe_path.read_text())
    recipe['source'] = '../../outside.png'
    recipe_path.write_text(json.dumps(recipe))
    with pytest.raises(ValueError, match='frozen contracts'):
        M.execute(p)


def test_damaged_fixture_and_semantic_observer(tmp_path):
    p = packet(tmp_path, 'damaged-12')
    M.execute(p)
    assert M.observe(p)['ok']
    from PIL import Image
    image_path = Path(p['artifact']).parent / 'preview-corgi-native.png'
    with Image.open(image_path) as image:
        image = image.convert('RGBA')
    image.putpixel((0, 0), (1, 2, 3, 4))
    image.save(image_path)
    receipt = json.loads(Path(p['artifact']).read_text())
    receipt['outputs'][image_path.name] = M.digest(image_path)
    Path(p['artifact']).write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match='preview pixels'):
        M.observe(p)
