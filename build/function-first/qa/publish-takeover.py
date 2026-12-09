import hashlib
import json
import shutil
import zipfile
from pathlib import Path

repo = Path('C:/hive-work/cmp')
site = Path('D:/site-work/hive-function-first-20261129/hive')
folder = site / 'implementation/function-first-20261130'
folder.mkdir(exist_ok=True)
evidence = repo / 'docs/function-first-20261130'

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def write(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')

for path in evidence.iterdir():
    if path.is_file():
        shutil.copy2(path, folder / path.name)
shutil.copy2(repo / 'build/function-first/receipts/exported-checks-20261130.xml', folder / 'exported-checks.xml')
report = (repo / 'docs/FUNCTION_FIRST_CHECKPOINT_2026-11-30.md').read_text('utf-8')
report = report.replace('(function-first-20261130/', '(').replace('(../scripts/qa/banner-probe/', '(qa/')
(folder / 'FUNCTION_FIRST_CHECKPOINT.md').write_text(report, encoding='utf-8')
runbook = (repo / 'docs/RUNTIME_RUNBOOK.md').read_text('utf-8').replace('(FUNCTION_FIRST_CHECKPOINT_2026-11-30.md)', '(FUNCTION_FIRST_CHECKPOINT.md)')
(folder / 'RUNTIME_RUNBOOK.md').write_text(runbook, encoding='utf-8')
shutil.copytree(repo / 'scripts/qa/banner-probe', folder / 'qa', dirs_exist_ok=True)
source = repo / 'build/function-first/package/HIVE_Function_First_Source_a44fd84.zip'
artifacts = repo / 'build/function-first/package/MOM_Banner_Verified_20261130.zip'
for path in (source, artifacts):
    shutil.copy2(path, site / 'downloads' / path.name)
with zipfile.ZipFile(source) as archive:
    snapshot = json.loads(archive.read('SNAPSHOT_MANIFEST.json'))
    assert not snapshot['tracked_dirty'] and snapshot['source_commit'].startswith('a44fd84')
    assert not any(p.endswith(('.sqlite3', '.key', '.p12', '.pfx')) or '/.hive/' in p for p in archive.namelist())
(folder / 'SOURCE_SNAPSHOT_MANIFEST.json').write_text(json.dumps(snapshot, indent=2) + '\n', encoding='utf-8')
manifest = {
    'schema_version': 1, 'date': '2026-11-30', 'status': 'CORE_WORKFLOW_CONNECTED_SPECIALIST_COLLECTING_DATA',
    'source_commit': snapshot['source_commit'], 'code_commit': '4f28035dcda3c55888c76587bb58f3a79ca3187a',
    'branch': 'build/prototype', 'campaign_id': 'c5d-20261128',
    'runtime_version': 'function-first source checkpoint a44fd84', 'function_complete': False,
    'task_accepted': True, 'learning_gain_demonstrated': False, 'parameter_learning_gain_demonstrated': False,
    'download': 'downloads/' + source.name, 'download_sha256': digest(source), 'download_bytes': source.stat().st_size,
    'source_snapshot_manifest': 'implementation/function-first-20261130/SOURCE_SNAPSHOT_MANIFEST.json',
    'package_scope': 'Clean public source checkpoint, 1357 files. Existing allowlist omits some historical capability-laboratory assets. No stores, ledgers, evaluator holdouts or signing keys. Not a general runtime release.',
    'verified_development_artifacts': {'download': 'downloads/' + artifacts.name, 'sha256': digest(artifacts), 'bytes': artifacts.stat().st_size,
        'jobs': ['sj-10b4b5a5cc5b', 'sj-d535ad2bd121'], 'outcome': 'VERIFIED', 'release_feed_modified': False,
        'scope': 'Debug APKs; emulator before/after and native callbacks. Related task is teacher-assisted derived development, with QA-only landscape override; no physical phone or updater-flow check.'},
    'verification': {'focused': '101 passed, 1 skipped (Windows symlink privilege)', 'exported_source': '33 passed, 1 skipped; no model calls',
        'cli_e2e': '1 passed, zero model calls, Tester Army 0.21.1', 'formal_evaluation': 'NOT_STARTED: specialist data connection incomplete'},
    'unmet': ['Real specialist needs 10 more labelled examples, including existing class/real-data minima, and 2 more source groups',
        'Retained adaptation candidate regression needs 6144 reserved tokens; 3249 calibration tokens remain. No grant or promotion.'],
    'new_local_runtime_calls': 6, 'remaining_calibration_tokens': 3249,
    'money': 'Previous Claude configured list estimate $130.7223; current coding/overseer/invoice costs unknown. $500 ceiling and $125/$50 protected allocations retained; paid runtime remains blocked.',
    'files': {'implementation/function-first-20261130/' + p.relative_to(folder).as_posix(): digest(p) for p in sorted(folder.rglob('*')) if p.is_file()},
}
write(site / 'implementation/function-first-20261130-publication.json', manifest)
article = '''---
id: HIVE-FUNCTION-FIRST-2026-11-30
schema_version: "1.0"
title: "Function-first continuation: verified MOM delivery, real skill reuse and scheduled recovery"
date: 2026-11-30
status: "core workflow connected; real specialist collecting data; no learning-gain claim"
project: HIVE
artifact_type: evidence_report
---

# Function-first continuation — 30 November 2026

**The first MOM banner repair and its narrowed related development artifact are now accepted. The real specialist is still collecting data, so the full prototype milestone is incomplete.** This continues campaign `c5d-20261128` and amendment `A1-resource-leases` v2. No allowance was renewed, and no learning gain is claimed. The [29 November partial checkpoint](/hive/notes/FUNCTIONFIRST/) remains as its original dated record.

## Useful work and actual reuse

The exact first HIVE APK passed a pristine-source comparison: its banner text moved from 20 pixels to 83 pixels against a 63-pixel status bar, and a real visible tap reached the native callback. The required visual receipt is filed. It grounds and reinstates executable skill `sk-d5874fbcac51` v1.

![Pristine banner overlaps the status bar](/hive/implementation/function-first-20261130/banner-baseline-20261130.png)
![Verified HIVE banner clears the status bar](/hive/implementation/function-first-20261130/banner-inset-verified-20261130.png)

A fresh process retrieved and invoked that skill for the related side-inset task. Its first three edits failed compilation. A fixed source window had cut off an enlarged listener during repair, and the visual gate had hidden the compile failure as “awaiting check.” The continuation adds explicit end boundaries, correct failure classification, delayed visual labels, and current-state replay without duplicate inference. After teacher-assisted narrowing to the padding line, two local calls produced an APK that passed Gradle unit/build, file boundary, patch application, rollback, visual and tap checks. Fresh replay reports VERIFIED without another call.

The app remains portrait-locked. This related task is derived development work: QA overrides orientation at runtime and enables Android's Double cutout setting. Actual emulated cutouts measured 84 pixels at each side. The first APK had only 24-pixel padding; the related artifact has 108 pixels and passes the native callback. The cutout setting was restored, the app relaunched in portrait, and free play/return to reminders checked. No source manifest orientation change was made.

![Related artifact clears emulated side cutouts](/hive/implementation/function-first-20261130/banner-cutout-after-20261130.png)

[Download both verified development artifacts](/hive/downloads/MOM_Banner_Verified_20261130.zip): debug APKs, patches, reverse patches, final source, acceptance receipts and visual evidence. The signed app update feed and original source checkout are unchanged. The previous ordinary related APK remains provisional; another APK's receipt was not used to accept it. Physical-phone and actual updater/download/install checks were not performed.

## Adaptation, idle work and operation

Real idle cycles consolidated the compiler failure, generated candidate `imp-58c1e4ab74eb0e`, and recorded blocked regression verification. The candidate is retained and unpromoted. No material was eligible for cleanup. Windows task `HIVE-supervisor-c5d` is registered and running through the existing canonical launcher. A scheduled process started, stopped cleanly and restarted with a new PID and the same Store. This is a same-host process check; no host reboot was simulated.

The real dataset now has **one grounded failure and one grounded success, in one source group**. The specialist needs ten more labels, including the existing class/real-data minima, and two more source groups. It has no real weights. Earlier fixture training and the adverse fixture shadow result remain fixture evidence, not demonstrated improvement.

## Checks and resources

Focused checks: **101 passed, one Windows symlink-privilege skip**. Exported source: **33 passed, one skipped**. Tester Army CLI queue/stop/resume/verify/restore: **one passed, zero model calls**. The emulator used native instrumentation plus the shared Device controls. Formal acceptance, broad comparisons and improvement evaluation stay deferred.

Six new local runtime calls settled 4,683 input / 2,196 output tokens and 51.290 active seconds. **3,249 calibration tokens and 374.521 active seconds remain**, with no outstanding reservations. Candidate regression needs a 6,144-token reservation and was refused without inference. The $500 ceiling and protected allocations stay intact. Earlier Claude configured list-price estimate is $130.7223; current coding, overseer and invoice cost are unknown. Paid runtime remains blocked. Delegated engineering, QA and task narrowing are teacher assistance.

[Download clean source checkpoint a44fd84](/hive/downloads/HIVE_Function_First_Source_a44fd84.zip). This uses the existing public allowlist, excludes stores, ledgers, evaluator holdouts and signing keys, and omits some historical capability-laboratory assets. It is a source checkpoint, not a newly accepted general runtime release.

Evidence: [ten connections and compact handoff](/hive/implementation/function-first-20261130/FUNCTION_FIRST_CHECKPOINT.md), [aggregate checkpoint](/hive/implementation/function-first-20261130/checkpoint.json), [real dataset](/hive/implementation/function-first-20261130/real-skill-dataset-20261130.json), [scheduled recovery](/hive/implementation/function-first-20261130/scheduled-launch-recovery-20261130.json), [operator runbook](/hive/implementation/function-first-20261130/RUNTIME_RUNBOOK.md), [publication manifest](/hive/implementation/function-first-20261130-publication.json).
'''
article_path = site / 'updates/HIVE_Function_First_Continuation_2026-11-30.md'
article_path.write_text(article, encoding='utf-8')
index_path = site / 'updates/index.json'
index = json.loads(index_path.read_text('utf-8'))
assert not any(e['id'] == 'FUNCTIONFIRST2' for e in index['entries'])
index['entries'].append({'id': 'FUNCTIONFIRST2', 'source_id': 'HIVE-FUNCTION-FIRST-2026-11-30',
    'path': 'updates/' + article_path.name, 'title': 'Function-first: verified delivery, real skill reuse and scheduled recovery',
    'type': 'framework', 'status': 'measured', 'evidence_status': 'measured_engineering_result', 'implementation_status': 'partial',
    'date': '2026-11-30', 'citation_label': 'HIVE function-first continuation (30 November 2026)', 'sha256': digest(article_path),
    'tags': ['hive', 'function-first', 'prototype', 'evidence']})
index['edges'].extend([{'source': 'STATUS', 'target': 'FUNCTIONFIRST2', 'relation': 'related_to'},
    {'source': 'FUNCTIONFIRST', 'target': 'FUNCTIONFIRST2', 'relation': 'related_to'}])
write(index_path, index)
status_path = site / 'CURRENT_STATUS.json'
status = json.loads(status_path.read_text('utf-8')); status['as_of'] = '2026-11-30'
status['latest_engineering_checkpoint'] = {'note_id': 'FUNCTIONFIRST2', 'title': 'Function-first source a44fd84: core workflow connected',
    'status': manifest['status'], 'summary': '30 Nov: first MOM banner APK and narrowed related skill-executed artifact accepted on emulator. Real failure/success labels, idle adaptation candidate and scheduled process restart checked. 101 focused checks pass; specialist still needs varied data, candidate regression is resource-blocked; no learning-gain claim.',
    'publication_manifest': 'implementation/function-first-20261130-publication.json'}
write(status_path, status)
print(json.dumps({'source_zip': manifest['download'], 'source_sha256': manifest['download_sha256'], 'artifact_sha256': manifest['verified_development_artifacts']['sha256'], 'evidence_files': len(manifest['files'])}))
