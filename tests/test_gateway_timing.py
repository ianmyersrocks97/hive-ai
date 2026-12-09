import json
import urllib.request
from types import SimpleNamespace

import pytest
from hive import m2_model as M


def test_localhost_prefers_ipv4_and_falls_back_only_before_send(monkeypatch):
    calls = []
    class Response:
        status, reason, headers = 200, 'OK', {}
        def __init__(self): self.done = False
        def read1(self, n):
            if self.done: return b''
            self.done = True
            return b'{}'
        def close(self): pass
    class Connection:
        def __init__(self, host, port, timeout):
            self.host, self.sock = host, SimpleNamespace(shutdown=lambda *_: None)
            calls.append(('construct', host))
        def connect(self):
            calls.append(('connect', self.host))
            if self.host == '127.0.0.1': raise ConnectionRefusedError()
        def request(self, *a, **k): calls.append(('request', self.host))
        def getresponse(self): return Response()
        def close(self): pass
    monkeypatch.setattr(M.http.client, 'HTTPConnection', Connection)
    assert M._local_response(urllib.request.Request('http://localhost:1234/v1/models'), 5) == b'{}'
    assert [x for x in calls if x[0] == 'connect'] == [('connect', '127.0.0.1'), ('connect', 'localhost')]
    assert [x for x in calls if x[0] == 'request'] == [('request', 'localhost')]


def test_post_failure_after_connect_is_never_retried(monkeypatch):
    calls = []
    class Connection:
        def __init__(self, host, port, timeout):
            self.host, self.sock = host, SimpleNamespace(shutdown=lambda *_: None)
        def connect(self): calls.append(('connect', self.host))
        def request(self, *a, **k):
            calls.append(('request', self.host))
            raise OSError('failure after possible send')
        def close(self): pass
    monkeypatch.setattr(M.http.client, 'HTTPConnection', Connection)
    req = urllib.request.Request('http://localhost:1234/v1/chat/completions', data=b'{}')
    with pytest.raises(OSError, match='possible send'):
        M._local_response(req, 5)
    assert calls == [('connect', '127.0.0.1'), ('request', '127.0.0.1')]


def test_http_timing_excludes_accounting_and_legacy_name_is_preserved(monkeypatch):
    now = [10.0]
    monkeypatch.setattr(M.time, 'monotonic', lambda: now[0])
    model = M.Model.__new__(M.Model)
    model.pol = {'model': {'id': 'test'}, 'transport_retries': 0, 'sampling': {'max_tokens': 10}}
    model.hosted, model.stub, model.live = False, True, False
    model.collect_stats, model.endpoint, model.timeout = False, 'http://localhost:1234/v1', 10
    monkeypatch.setattr(model, 'body', lambda messages, seed: {'messages': messages})
    monkeypatch.setattr(model, '_key', lambda: None)
    monkeypatch.setattr(model, '_headers', lambda key: {})
    monkeypatch.setattr(model, '_cap', lambda: None)
    monkeypatch.setattr(model, '_reserve', lambda *args: (None, 'reservation'))
    def fetch(req, timeout):
        now[0] += .12
        M._HTTP_RESPONSE_WALL.set(.12)
        return json.dumps({'model':'test', 'choices':[{'message':{'content':'ok'}}], 'usage':{'prompt_tokens':1,'completion_tokens':1}}).encode()
    monkeypatch.setattr(model, '_fetch', fetch)
    def log(*args): now[0] += 2
    def settle(*args): now[0] += 3
    monkeypatch.setattr(model, '_log', log)
    monkeypatch.setattr(model, '_settle', settle)
    result = model.call('test', [{'role':'user','content':'hello'}], 1)
    assert result['http_response_wall_s'] == .12
    assert result['request_wall_s'] == 5.12


def test_gateway_total_includes_reservation_and_settlement(monkeypatch, tmp_path):
    from hive import discovery as D, resource_leases as RL
    now = [10.0]
    monkeypatch.setattr(M.time, 'monotonic', lambda: now[0])
    monkeypatch.setattr(D, 'pol', lambda: {'model': {'id': 'test'}, 'sampling': {}, 'approval_path': 'fixture'})
    def reserve(*a, **kw):
        now[0] += 4
        return {'rid': 'rf-test', 'in': 4096, 'out': 10, 'timeout_s': 30}
    def settle(*a, **kw): now[0] += 3
    monkeypatch.setattr(RL, 'reserve', reserve)
    monkeypatch.setattr(RL, 'settle', settle)
    class Model:
        hosted = False
        def __init__(self, *a, **k): self.pol = k["pol"]
        def list_models(self): pass
        def call(self, *a):
            now[0] += 2
            return {'status': 'ok', 'content': 'ok', 'usage': {'prompt_tokens': 1, 'completion_tokens': 1}, 'request_wall_s': 2, 'http_response_wall_s': 1}
        def ledger(self): return []
    monkeypatch.setattr(M, 'Model', Model)
    result = M.source_call(tmp_path, tmp_path, [{'role': 'user', 'content': 'hello'}], 'test-op', 1, out_limit=10, timeout_s=30, stub_endpoint='http://127.0.0.1:1/v1')
    assert result['active_s'] == 2
    assert result['timing']['total_wall_s'] == 2
    assert result['timing']['gateway_total_wall_s'] == 9
    assert result['timing']['http_response_wall_s'] == 1
