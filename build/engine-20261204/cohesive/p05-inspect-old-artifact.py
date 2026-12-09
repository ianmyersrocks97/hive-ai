"""Resolve an accepted older artifact to actual producing bytes and dispatched evidence, no effects."""
import hashlib, json, sqlite3, time, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
STORE = Path('C:/hive-work/demo/c5d')

def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(ref):
    path = (STORE/ref).resolve()
    if not path.is_relative_to(STORE): raise ValueError('artifact escaped Store')
    digest = sha(path)
    if digest != Path(ref).stem: raise ValueError('content-addressed artifact changed')
    return json.loads(path.read_bytes())

def main():
    c=sqlite3.connect('file:'+str(STORE/'hive.sqlite3').replace('\\','/')+'?mode=ro',uri=True)
    raw=c.execute('SELECT value FROM kv WHERE key=?',('workorder/job/wo-530e2eece0b4e727',)).fetchone()[0]
    job=json.loads(raw); step=job['steps'][1]; attempt=step['attempts'][0]
    definition=read(job['definition_ref']); binding=read(job['binding_ref']); request=read(attempt['request_ref'])
    artifact=Path(step['accepted']); assert sha(artifact)==step['output_manifest']['preview.zip']
    source=Path(definition['order']['input'])
    actual_inputs={name:sha(source/name) for name in definition['input_manifest']}
    with zipfile.ZipFile(artifact) as z:
        members={name:hashlib.sha256(z.read(name)).hexdigest() for name in z.namelist()}
    assert actual_inputs==members==definition['input_manifest']==binding['input_manifest']
    packet=request['packet']
    assert str(source)==packet['input']
    # Use the original implementation's canonical packet hash, not a reconstructed estimate.
    from hive import work_orders as W
    assert W._sha(packet)==attempt['input_digest']
    amendments=[dict(a, current_file_sha256=sha(STORE/a['note_ref'])) for a in packet['amendments']]
    supplied=[]
    for ev in packet['attached_evidence']:
        path=Path(ev.get('path') or STORE/ev['ref']); assert sha(path)==ev['sha256']
        supplied.append(dict(ev, revalidated_sha256=sha(path)))
    checks=[dict(x, hash_equal=sha(x['path'])==x['sha256']) for x in binding['public_evidence']['acceptance_refs']]
    assert all(x['hash_equal'] for x in checks)
    producing_calls=[]
    for key,call in job['composition']['calls'].items():
        refs={k:v for k,v in call.items() if isinstance(v,str) and k.endswith('_ref')}
        for ref in refs.values(): read(ref)
        producing_calls.append(dict(key=key,refs=refs,state=call.get('state'),usage=call.get('usage'),lease=call.get('lease')))
    report=dict(schema='hive-p05-older-artifact-provenance-v1',at=time.time(),artifact=str(artifact),artifact_sha256=sha(artifact),
        task_id=job['job_id'],operation_id=attempt['operation_id'],invocation_id=attempt['invocation_id'],producing_requirement_revision=attempt['requirement_revision'],
        current_task_revision=job['requirement_revision'],definition_ref=job['definition_ref'],binding_ref=job['binding_ref'],
        request_ref=attempt['request_ref'],input_digest=attempt['input_digest'],input_root=str(source),input_manifest=actual_inputs,zip_member_manifest=members,
        supplied_amendments=amendments,supplied_evidence=supplied,compiled_dispatch=request['compiled'],gate=request['gate'],
        producing_composition_calls=producing_calls,upstream=binding['public_evidence'],acceptance_refs=checks,
        provenance_limits=['Legacy P04 dispatch did not record a generic path-scoped instruction fingerprint; it remains unknown.',
          'Producing request shows its actual last-three/four context scope; P05 does not retroactively claim a portable packet was used.',
          'No accepted Blender, repair or preview effect was replayed.'])
    assert c.execute('SELECT value FROM kv WHERE key=?',('workorder/job/'+job['job_id'],)).fetchone()[0]==raw
    c.close(); path=OUT/'p05-older-artifact-provenance.json';path.write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(dict(report=str(path),artifact_sha256=report['artifact_sha256'],members=len(members),request_ref=report['request_ref'],all_inputs_equal=True,task_unchanged=True)))

if __name__=='__main__':main()
