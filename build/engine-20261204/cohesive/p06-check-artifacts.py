"""Independent P06 output check. No HIVE tool/observer imports or effect execution."""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import time
import zipfile

OUT = Path(__file__).resolve().parent
STORE = Path('C:/hive-work/demo/c5d')
BASE = Path('D:/hive-work/p06-scenario')
EXTENSIONS = set('.html .css .js .mjs .json .xml .svg .png .webp .jpg .jpeg .gif .ico .woff .woff2 .ttf .mp4 .webm .mp3 .wav .ogg .wasm .map .txt'.split())

def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def inspect(job_id, variant):
    assert variant in ('gala-v1', 'gala-v2')
    frozen = json.loads((OUT / 'p06-scenario-inputs.json').read_bytes())
    root = BASE / variant
    actual_input = {p.relative_to(root).as_posix(): dict(sha256=sha(p), bytes=p.stat().st_size)
                    for p in sorted(root.rglob('*')) if p.is_file()}
    assert actual_input == frozen['variants'][variant], 'bound input changed'
    db = sqlite3.connect('file:' + (STORE / 'hive.sqlite3').as_posix() + '?mode=ro', uri=True)
    db.execute('BEGIN')
    row = db.execute('SELECT value FROM kv WHERE key=?', ('workorder/job/' + job_id,)).fetchone()
    assert row, 'canonical work order missing'
    job = json.loads(row[0]); db.close()
    assert job['state'] == 'VERIFIED', job.get('blocker')
    definition = json.loads((STORE / job['definition_ref']).read_bytes())
    assert Path(definition['order']['input']).resolve() == root.resolve()
    assert [s['capability'] for s in definition['order']['steps']] == ['site.audit', 'site.preview']
    assert len(job['steps']) == 2
    audit = Path(job['steps'][0]['accepted'])
    archive = Path(job['steps'][1]['accepted'])
    assert audit.name == 'audit.md' and archive.name == 'preview.zip'
    text = audit.read_text(encoding='utf-8')
    assert 'Action: `styles`' in text and 'CSS `url()` level examined: yes' in text
    assert 'no srcset, imports, generated URLs, or nested page traversal' in text
    # Frozen manually from the 15 conventional href/src references in this index.html.
    html = {
        '/tv/game-loader.js?v=1': 'tv/game-loader.js',
        '/tv/retro-pointer.js': 'tv/retro-pointer.js',
        '/tv/mbs-channels.js': 'tv/mbs-channels.js',
        '/tv/state.js?mbs-rev=visit-hour-2': 'tv/state.js',
        '/tv/dj-identity.js': 'tv/dj-identity.js',
        'gala.css?v=menus1': 'gala.css',
        'armory.css?v=menus1': 'armory.css',
        '/tv/phone-layout.js': 'tv/phone-layout.js',
        '/tv/run-progress.js': 'tv/run-progress.js',
        '/gala/weapon-station.css?v=training1': 'gala/weapon-station.css',
        '/tv/?ch=goon': 'tv',
        '/tv/assets/mom-inc-mark.png': 'tv/assets/mom-inc-mark.png',
        '/play/djscratch/': 'play/djscratch',
        '/shader-effects.css': 'shader-effects.css',
        '/shader-entry.mjs': 'shader-entry.mjs',
    }
    expected = {('html', ref, path, 'present' if path in ('gala.css', 'armory.css') else 'missing')
                for ref, path in html.items()}
    font = 'vt323.ttf' if variant == 'gala-v1' else 'vt323-2026.ttf'
    for name in (font, 'anton.ttf'):
        expected.add(('css:gala.css', '/handborne/fonts/' + name, 'handborne/fonts/' + name, 'missing'))
    rows = []
    for line in text.splitlines():
        if line.startswith('| html |') or line.startswith('| css:') or line.startswith('| inline-css |'):
            rows.append(tuple(v.strip().strip('`') for v in line.strip('|').split('|')))
    assert len(rows) == len(expected) and set(rows) == expected, {'expected': sorted(expected), 'actual': rows}
    assert 'CSS files: `armory.css`, `gala.css`' in text
    expected_members = {n: e['sha256'] for n, e in actual_input.items()
                        if not any(part.startswith('.') for part in Path(n).parts)
                        and Path(n).suffix.lower() in EXTENSIONS}
    with zipfile.ZipFile(archive) as z:
        names = z.namelist()
        assert len(names) == len(set(names)), 'duplicate ZIP members'
        assert set(names) == set(expected_members), 'ZIP members differ from bound public input'
        actual_members = {n: hashlib.sha256(z.read(n)).hexdigest() for n in names}
        assert actual_members == expected_members, 'ZIP member bytes differ'
    for step in job['steps']:
        assert step['attempts'][-1]['observation']['ok']
        assert step['attempts'][-1]['state'] == 'ACCEPTED'
    return dict(schema='hive-p06-independent-artifact-check-v1', at=time.time(), job_id=job_id,
                variant=variant, passed=True, checker_sha256=sha(__file__), input_manifest_sha256=sha(OUT/'p06-scenario-inputs.json'),
                audit_sha256=sha(audit), archive_sha256=sha(archive), expected_rows=sorted(expected),
                members=actual_members, attempts=[len(s['attempts']) for s in job['steps']],
                scope='Exact selected archived public directory, conventional index refs and one-level CSS URL coverage; missing shared files reported. Review ZIP is not a standalone/offline or visually certified site.',
                independent_of='Does not import HIVE site_tools, execute an observer or replay an action.')

if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('job'); ap.add_argument('variant', choices=['gala-v1', 'gala-v2'])
    args = ap.parse_args(); result = inspect(args.job, args.variant)
    path = OUT / ('p06-artifact-check-' + args.variant + '-' + args.job + '.json')
    assert not path.exists(), 'preserve each check receipt; use import for an intentional read-only recheck'
    path.write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps(dict(passed=True, receipt=str(path), checker_sha256=result['checker_sha256'], audit_sha256=result['audit_sha256'], archive_sha256=result['archive_sha256'], members=len(result['members']))))
