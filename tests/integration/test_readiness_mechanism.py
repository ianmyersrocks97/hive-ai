"""Synthetic mechanism check; test-only approvals do not authorize production."""
import json
import os
import subprocess
import sys
from pathlib import Path

from hive.checkpoint_manager import Checkpoints
from hive.learning_policy import Policy
from hive.orchestrator import DEFAULT_CONFIG, Executor, config_hash, inspect_evidence
from hive.task_spec import load_tasks


def test_verified_feedback_drives_executed_route_restart_and_restore(tmp_path):
    config = dict(DEFAULT_CONFIG, allow_fixtures=True, routes=['fixture_bad', 'tool'], max_retries=0)
    ex = Executor(tmp_path, config)
    tasks = [t for t in load_tasks('development') if t['category'] == 'math']
    assert len(tasks) >= 3
    parent = Policy('greedy')
    parent.observe('math', 'fixture_bad', 1, 1)
    checkpoints = Checkpoints(ex.store)
    parent_ref = checkpoints.save(parent.snapshot(), {'test_only': True}, approved=True)
    checkpoints.promote(parent_ref)
    before_job = ex.enqueue(tasks[0])
    before = ex.loop(1)[0]
    assert before['route'] == 'fixture_bad' and not before['passed']
    # This independently re-verifies the execution artifact; a claimed reward is insufficient.
    evidence = inspect_evidence(ex.store, before_job)
    assert not evidence['verification']['passed']
    candidate = ex.store.get('policy')
    assert candidate['counts']['math']['fixture_bad']['n'] == 1
    candidate_ref = checkpoints.save(candidate, {'test_only': True, 'feedback_job': before_job}, approved=True)
    checkpoints.promote(candidate_ref)
    after_job = ex.enqueue(tasks[1])
    after = ex.loop(1)[0]
    assert after['route'] == 'tool' and after['passed']
    assert inspect_evidence(ex.store, after_job)['route'] == 'tool'
    candidate_hash = config_hash(candidate)
    ex.close()
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2] / 'src'))
    code = '''import json,sys\nfrom hive.storage import Store\nfrom hive.checkpoint_manager import Checkpoints\nfrom hive.learning_policy import Policy\nfrom hive.orchestrator import config_hash\ns=Store(sys.argv[1]); p=Checkpoints(s).current()["policy"]; print(json.dumps([config_hash(p),Policy(state=p).choose("math",["tool","fixture_bad"])])); s.close()'''
    process = subprocess.run([sys.executable, '-c', code, str(tmp_path)], env=env, capture_output=True, text=True, check=True)
    assert json.loads(process.stdout) == [candidate_hash, 'tool']
    ex = Executor(tmp_path, config)
    Checkpoints(ex.store).rollback(parent_ref)
    restored_job = ex.enqueue(tasks[2])
    restored = ex.loop(1)[0]
    assert restored['route'] == 'fixture_bad' and not restored['passed']
    assert inspect_evidence(ex.store, restored_job)['route'] == 'fixture_bad'
    ex.close()
