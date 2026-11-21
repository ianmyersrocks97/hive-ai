"""The mission wrapper must honor STOP and never mistake a complete report for a pause."""
import importlib.util
from pathlib import Path

import pytest


def module():
    spec = importlib.util.spec_from_file_location('v03_e0', Path(__file__).parents[2] / 'scripts/v03_e0.py')
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def test_missing_approval_never_invokes_prepare_or_inference(monkeypatch):
    mission = module()
    monkeypatch.setattr(mission, 'prepare', lambda: pytest.fail('unapproved prepare'))
    with pytest.raises(ValueError, match='operator approval'):
        mission.run(None)


def test_finished_runtime_report_without_state_replays_without_new_calls(tmp_path, monkeypatch):
    mission = module()
    monkeypatch.setattr(mission, 'STORE', tmp_path / 'store')
    monkeypatch.setattr(mission, 'RESULTS', tmp_path / 'results')
    monkeypatch.setattr(mission, 'prepare', lambda: {'mission_id': 'synthetic'})
    calls = []
    status = iter([
        {'adaptive': None}, {'kill_switch': True, 'budget': {'requests': 0}},
        {'adaptive': {'state': 'FINISHED'}, 'budget': {'requests': 30}},
        {'adaptive': {'state': 'FINISHED'}, 'budget': {'requests': 30}},
    ])
    report = {'stop_reason': 'completed finite preregistered schedule'}
    def cli(*args):
        calls.append(args[0])
        if args[0] == 'status':
            return next(status)
        if args[0] == 'adaptive':
            return report
        return {}
    monkeypatch.setattr(mission, 'cli', cli)
    result = mission.run('synthetic test authorization only')
    assert result['decision'] == 'PASS_RUNTIME_REPRODUCTION_ONLY'
    assert calls == ['status', 'stop', 'adaptive', 'status', 'resume', 'adaptive', 'status', 'adaptive', 'status']
    assert result['replay_new_requests'] == 0
