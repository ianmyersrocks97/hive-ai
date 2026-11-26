import json

from hive import discovery as D


def test_first_diff_lines():
    a = json.dumps({"refs": [{"raw": "x"}, {"raw": "a.png"}]})
    b = json.dumps({"refs": [{"raw": "x"}, {"raw": "a.png?v=1"}]})
    assert D._first_diff(a, b) == 'at refs[1] expected {"raw": "a.png"} got {"raw": "a.png?v=1"}'  # the whole wrong row
    assert "expected length 2 got length 1, first differing index 1" in D._first_diff("[1,2]", "[1]")
    assert "missing keys ['b']" in D._first_diff('{"a":1,"b":2}', '{"a":1}')
    t = D._first_diff("hello world", "hello there")
    assert "char 6" in t and "'hello world'" in t and "'hello there'" in t
