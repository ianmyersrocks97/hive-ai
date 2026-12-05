"""Bounded metadata inventory of actual declared consumers, no full-drive scan."""
from pathlib import Path
from datetime import datetime, timezone
import json
import os
import subprocess

ROOT = Path('C:/hive-work/cmp')
OUT = ROOT / 'build/engine-20261204/cohesive/footprint-baseline.json'
COMPONENTS = [
    ('python', 'C:/Users/ianmy/AppData/Local/Programs/Python/Python311', 'canonical supervisor, CLI, source/work orders; entire existing environment, including optional packages'),
    ('blender', 'C:/Program Files/Blender Foundation/Blender 4.5', 'engine.blender.studio creation and independent reopen'),
    ('lmstudio_app', 'C:/Users/ianmy/AppData/Local/Programs/LM Studio', 'resident GPT endpoint; entire installed application'),
    ('selected_backend', 'C:/Users/ianmy/.lmstudio/extensions/backends/llama.cpp-win-x86_64-nvidia-cuda12-avx2-2.83.0', 'selected installed inference backend, not running Git-build attestation'),
    ('shared_backend_vendor', 'C:/Users/ianmy/.lmstudio/extensions/backends/vendor', 'shared installed vendor pool; exact subset used by running engine unknown'),
    ('lms_cli', 'C:/Users/ianmy/.lmstudio/bin/lms.exe', 'operator inventory/runtime diagnostics'),
    ('node', 'C:/Program Files/nodejs', 'installed Node runtime used by LM Studio lifecycle control'),
    ('lmstudio_sdk', 'C:/hive-tools/node_modules', '@lmstudio/sdk 2.1.0 and installed dependency closure for lifecycle capture/control'),
    ('gpt_weights', 'D:/LMStudio/models/lmstudio-community/gpt-oss-20b-GGUF/gpt-oss-20b-MXFP4.gguf', 'shared resident source/composition model, counted once'),
    ('scene_inputs', str(ROOT / 'build/engine-20261204/input'), 'Prompt Emperor input to existing Blender capability'),
]


def measure(path):
    root = Path(path)
    if not root.exists():
        return {'state': 'missing', 'files': 0, 'bytes': None}
    if root.is_file():
        return {'state': 'observed', 'files': 1, 'bytes': root.stat().st_size, 'skipped_links': [], 'errors': []}
    count = size = 0
    links, errors = [], []
    for dp, dirs, names in os.walk(root, followlinks=False, onerror=lambda e: errors.append(str(e))):
        for d in list(dirs):
            p = Path(dp) / d
            if p.is_symlink() or getattr(p.lstat(), 'st_file_attributes', 0) & 0x400:
                links.append(str(p)); dirs.remove(d)
        for name in names:
            p = Path(dp) / name
            try:
                stat = p.lstat()
                if p.is_symlink() or getattr(stat, 'st_file_attributes', 0) & 0x400:
                    links.append(str(p)); continue
                count += 1; size += stat.st_size
            except OSError as e:
                errors.append(str(e))
    return {'state': 'partial' if links or errors else 'observed', 'files': count,
            'bytes': size, 'skipped_links': links, 'errors': errors}


def main():
    head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    tree = subprocess.check_output(['git', 'ls-tree', '-rl', head, '--', 'src/hive', 'scripts', 'configs'], cwd=ROOT, text=True)
    rows = [line.split(None, 4) for line in tree.splitlines()]
    report = {
        'at': datetime.now(timezone.utc).isoformat(), 'source_revision': head,
        'capability_profile': 'Existing canonical work/source runtime, resident local inference, web audit/preview, Blender create/reopen and lifecycle diagnostics.',
        'tracked_source': {'scope': ['src/hive', 'scripts', 'configs'], 'files': len(rows),
                           'git_blob_bytes': sum(int(row[3]) for row in rows)},
        'components': [dict(id=i, root=p, consumers=c, **measure(p)) for i, p, c in COMPONENTS],
        'comparison_contract': 'Compare this SAME installed-root union and capability profile after consumer migration; shared model counted once. Retain unique donor behavior and include still-required packs. Zero deletion performed.',
        'limits': 'Logical file lengths, not NTFS allocated/compressed sizes. Installed environments include unused optional content. OS/driver/GUI state and Docker historical mission images excluded; this does not prove an exact minimal dependency closure or whole-machine footprint.',
        'runtime_dependencies': [], 'new_dependencies_added_by_P01': [],
    }
    with OUT.open('x', encoding='utf-8') as f:
        json.dump(report, f, indent=2)
    print(json.dumps({'path': str(OUT), 'tracked_source': report['tracked_source'],
                      'components': [{k: c[k] for k in ('id', 'state', 'files', 'bytes')} for c in report['components']]}))


if __name__ == '__main__':
    main()
