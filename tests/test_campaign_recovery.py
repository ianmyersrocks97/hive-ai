from hive import work_orders as W


def _submit(tmp_path):
    source = tmp_path / 'source'
    source.mkdir()
    (source / 'index.html').write_text('<html>hello</html>')
    return W.submit(tmp_path / 'state', {'goal': 'audit site', 'input': str(source), 'steps': [{'capability': 'site.audit'}], 'save_as': 'example'})


def test_losing_claim_cannot_reopen_verified_job(tmp_path, monkeypatch):
    root = tmp_path / 'state'
    job = _submit(tmp_path)
    original_mut, original_park = W._mut, W._park
    raced = False
    terminal_commits = []
    def race(s, jid, owner, fn):
        nonlocal raced
        if owner is None and not raced:
            raced = True
            assert W.run_job(root, jid)['state'] == 'VERIFIED'
        return original_mut(s, jid, owner, fn)
    def record(s, jid, owner, state, reason):
        if state == 'VERIFIED':
            terminal_commits.append(state)
        return original_park(s, jid, owner, state, reason)
    monkeypatch.setattr(W, '_mut', race)
    monkeypatch.setattr(W, '_park', record)
    assert W.run_job(root, job['job_id'])['state'] == 'VERIFIED'
    assert len(terminal_commits) == 1


def test_workflow_evidence_requires_terminal_verified_origin(tmp_path, monkeypatch):
    root = tmp_path / 'state'
    job = _submit(tmp_path)
    original = W.C.terminal
    def fail_terminal(s, job, state, reason):
        if state == 'VERIFIED':
            raise RuntimeError('simulated interruption inside terminal transaction')
        return original(s, job, state, reason)
    monkeypatch.setattr(W.C, 'terminal', fail_terminal)
    assert W.run_job(root, job['job_id'])['state'] == 'BLOCKED'
    assert 'example' not in W.workflows(root)
