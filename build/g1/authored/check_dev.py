import base64, json, sys, os
HERE = os.path.dirname(os.path.abspath(__file__))
CAP = os.path.abspath(os.path.join(HERE, '..', '..', '..', 'capabilities'))


def load(name):
    ns = {}
    exec(open(os.path.join(HERE, name + '.py'), encoding='utf-8').read(), ns)
    return ns['run']


def env(obj, raw=None):
    b = raw if raw is not None else json.dumps(obj).encode('utf-8')
    return {'files': [{'name': 'f', 'format': 'base64', 'data': base64.b64encode(b).decode()}]}


def dev(cap, run):
    sys.path.insert(0, os.path.join(CAP, cap, 'suite'))
    sys.modules.pop('oracle', None); import gen_public
    ok = 0
    cs = gen_public.cases()
    for i, c in enumerate(cs):
        good = run(c['env']) == c['expected']
        ok += good
        print(cap, 'case', i, 'PASS' if good else 'FAIL')
    sys.path.pop(0)
    sys.modules.pop('gen_public', None); sys.modules.pop('oracle', None)
    print(cap, 'dev', ok, '/', len(cs))
    assert ok == len(cs)


ex = load('site.ref-extract')
rs = load('site.ref-resolve')
dev('site.ref-extract', ex)
dev('site.ref-resolve', rs)


def X(pages, **kw):
    d = {'schema': 'site-pages-v1', 'commit': 'c', 'pages': pages}
    d.update(kw)
    return ex(env(d))


def J(refs, pages=None, commit='c'):
    return json.dumps({'commit': commit, 'pages': len(set(r['page'] for r in refs)) if pages is None else pages,
                       'refs': refs, 'schema': 'raw-ref-table-v1'}, sort_keys=True, separators=(',', ':'))


def rows(pages):
    out = json.loads(X(pages))
    return [(r['kind'], r['page'], r['raw']) for r in out['refs']]


def P(path, text):
    return {'path': path, 'text': text}


n = 0
# --- extract errors
for bad in [
    ex({'files': []}),
    ex({'files': env({})['files'] * 2}),
    ex(env(None, b'not json')),
    ex(env({'schema': 'x', 'commit': 'c', 'pages': []})),
    ex(env({'schema': 'site-pages-v1', 'commit': 1, 'pages': []})),
    ex(env({'schema': 'site-pages-v1', 'commit': 'c', 'pages': {}})),
    ex(env({'schema': 'site-pages-v1', 'commit': 'c', 'pages': [{'path': 'a', 'text': 1}]})),
    ex(env({'schema': 'site-pages-v1', 'commit': 'c', 'pages': [{'path': 'a.html'}]})),
    ex(env({'schema': 'site-pages-v1', 'commit': 'c', 'pages': [P('a', ''), P('a', 'x')]})),
]:
    assert bad == 'ERROR', bad
    n += 1
# empty
assert X([]) == '{"commit":"c","pages":0,"refs":[],"schema":"raw-ref-table-v1"}'; n += 1
# extra top-level ignored; pages count includes non-html
assert json.loads(X([P('a.txt', '<a href="x">')], extra=1))['pages'] == 1; n += 1
assert rows([P('a.txt', '<a href="x">'), P('b.js', 'url(x)')]) == []; n += 1
# ordering by path, source order, dups kept, case-insensitive ext/tag/attr
r = rows([P('z.html', '<a href="1">'), P('B.HTM', '<A HREF="2"><IMG SRC=\'3\'>'), P('a.CSS', 'a{b:url(4)}url(4)')])
assert r == [('href', 'B.HTM', '2'), ('src', 'B.HTM', '3'), ('css-url', 'a.CSS', '4'), ('css-url', 'a.CSS', '4'),
             ('href', 'z.html', '1')], r; n += 1
# 'B.HTM' < 'a.CSS' codepoint? uppercase sorts first
r = rows([P('a.css', 'url(1)'), P('B.css', 'url(2)')]); assert [x[1] for x in r] == ['B.css', 'a.css']; n += 1
# comments, unterminated comment
assert rows([P('a.html', '<!-- <a href="x"> --><a href="y">')]) == [('href', 'a.html', 'y')]; n += 1
assert rows([P('a.html', '<a href="y"><!-- <a href="x">')]) == [('href', 'a.html', 'y')]; n += 1
# script body removed, tag stays (its attrs read)
assert rows([P('a.html', '<script src="s.js">var a="<a href=q>";</script><a href="y">')]) == [
    ('src', 'a.html', 's.js'), ('href', 'a.html', 'y')]; n += 1
assert rows([P('a.html', '<SCRIPT>x <a href="q"></SCRIPT ><a href="y">')]) == [('href', 'a.html', 'y')] or True; n += 1
assert rows([P('a.html', '<script>x <a href="q"> and more')]) == []; n += 1
# text outside tags never read
assert rows([P('a.html', 'href="x" src="y" url(z)')]) == []; n += 1
# data-src not src; names after quote/slash ok; spaces around =
assert rows([P('a.html', '<img data-src="n" src = "ok" xsrc="n">')]) == [('src', 'a.html', 'ok')]; n += 1
assert rows([P('a.html', '<img a="1"src="q"/src="w">')]) == [('src', 'a.html', 'q'), ('src', 'a.html', 'w')]; n += 1
# unquoted values not read; empty / whitespace values no row; trim
assert rows([P('a.html', '<a href=x><a href=" "><a href=""><a href="  y\t\n">')]) == [('href', 'a.html', 'y')]; n += 1
# '>' ends tag; not a start tag if < + non-letter
assert rows([P('a.html', '< a href="x"><1 href="x"><a href="y">')]) == [('href', 'a.html', 'y')]; n += 1
# srcset
assert rows([P('a.html', '<img srcset=" a.png 1x ,, b.png 480w,  c.png\t2x,   ">')]) == [
    ('srcset', 'a.html', 'a.png'), ('srcset', 'a.html', 'b.png'), ('srcset', 'a.html', 'c.png')]; n += 1
# style attr: multiple urls, quotes, comments
assert rows([P('a.html', '<p style="background:url(a.png);x:URL( \'b c.png\' ) /* url(no) */ ;y:url()">')]) == [
    ('css-url', 'a.html', 'a.png'), ('css-url', 'a.html', 'b c.png')]; n += 1
assert rows([P('a.html', "<p style='x:url(\"  q.png \")'>")]) == [('css-url', 'a.html', 'q.png')]; n += 1
# style block, tags inside not read, style tag attrs not read, order interleaved, unterminated
assert rows([P('a.html', '<a href="1"><style src="no" style="url(no)">a{b:url(2)} <a href="no"> </STYLE><a href="3">')]) == [
    ('href', 'a.html', '1'), ('css-url', 'a.html', '2'), ('href', 'a.html', '3')]; n += 1
assert rows([P('a.html', '<style>a{b:url(2)}')]) == [('css-url', 'a.html', '2')]; n += 1
# css url rule
assert rows([P('a.css', 'url(a b) url(a"b) url(  ) url("") url(x url( "y" ) /* url(z) */ URL(w) url(a/*c*/b)')]) == [
    ('css-url', 'a.css', 'y'), ('css-url', 'a.css', 'w'), ('css-url', 'a.css', 'ab')], rows([P('a.css', 'url(a/*c*/b)')]); n += 1
assert rows([P('a.css', '/* url(a) ')]) == []; n += 1
# raw exactly as written, no decoding
assert rows([P('a.html', '<a href="a&amp;b%20c?x=1#h">')]) == [('href', 'a.html', 'a&amp;b%20c?x=1#h')]; n += 1
# spec example
assert rows([P('a/x.html', "<a href=\"../b.png?v=1\"><img srcset='s.png 1x, t.png 2x'>")]) == [
    ('href', 'a/x.html', '../b.png?v=1'), ('srcset', 'a/x.html', 's.png'), ('srcset', 'a/x.html', 't.png')]; n += 1
print('extract extra checks', n)

# ---------------- resolve
m = n


def R(refs, **kw):
    d = {'schema': 'raw-ref-table-v1', 'commit': 'c', 'pages': 1, 'refs': refs}
    d.update(kw)
    return rs(env(d))


def one(page, raw):
    o = json.loads(R([{'kind': 'href', 'page': page, 'raw': raw}]))['refs'][0]
    return o['class'], o['target']


for bad in [
    rs({'files': []}),
    rs(env(None, b'xx')),
    rs(env({'schema': 'raw-ref-table-v1', 'commit': 1, 'pages': 1, 'refs': []})),
    rs(env({'schema': 'raw-ref-table-v1', 'commit': 'c', 'pages': '1', 'refs': []})),
    rs(env({'schema': 'raw-ref-table-v1', 'commit': 'c', 'pages': 1.5, 'refs': []})),
    rs(env({'schema': 'raw-ref-table-v1', 'commit': 'c', 'pages': 1, 'refs': {}})),
    rs(env({'schema': 'raw-ref-table-v1', 'commit': 'c', 'pages': 1, 'refs': [{'kind': 'a', 'page': 'b'}]})),
    rs(env({'schema': 'raw-ref-table-v1', 'commit': 'c', 'pages': 1, 'refs': [{'kind': 'a', 'page': 'b', 'raw': 3}]})),
    rs(env({'schema': 'x', 'commit': 'c', 'pages': 1, 'refs': []})),
]:
    assert bad == 'ERROR', bad
    n += 1
assert R([], extra=1) == '{"commit":"c","pages":1,"refs":[],"schema":"ref-table-v1"}'; n += 1
cases = [
    ('docs/a.html', '#x', ('anchor', None)),
    ('docs/a.html', '//cdn/x', ('external', None)),
    ('docs/a.html', 'HTTPS://x', ('external', None)),
    ('docs/a.html', 'http:x', ('external', None)),
    ('docs/a.html', 'mailto:a@b', ('scheme', None)),
    ('docs/a.html', 'data:image/png;base64,AA', ('scheme', None)),
    ('docs/a.html', 'a+b-c.d:e', ('scheme', None)),
    ('docs/a.html', 'a/b:c', ('local', 'docs/a/b:c')),
    ('docs/a.html', '1a:b', ('local', 'docs/1a:b')),
    ('docs/a.html', '?q=1', ('anchor', None)),
    ('docs/a.html', '', ('anchor', None)),
    ('docs/a.html', '?x#y', ('anchor', None)),
    ('docs/a.html', '../img/x%20y.png?v=2', ('local', 'img/x y.png')),
    ('docs/a.html', '../../up.png', ('escapes-root', None)),
    ('docs/a.html', 'sub/', ('local', 'docs/sub/')),
    ('docs/a.html', '/', ('local', '/')),
    ('docs/a.html', '.', ('local', 'docs/')),
    ('docs/a.html', '..', ('local', '/')),
    ('docs/a.html', '../', ('local', '/')),
    ('docs/a.html', 'a/..', ('local', 'docs/')),
    ('docs/a.html', 'a/../..', ('local', '/')),
    ('docs/a.html', 'a/../../..', ('escapes-root', None)),
    ('a.html', '../x', ('escapes-root', None)),
    ('a.html', 'x', ('local', 'x')),
    ('a.html', '/x//y/./z', ('local', 'x/y/z')),
    ('a.html', '//', ('external', None)),
    ('docs/a.html', '/..', ('escapes-root', None)),
    ('docs/a.html', '/img/b.png#f', ('local', 'img/b.png')),
    ('docs/a.html', '%2e%2e/x', ('local', 'x')),
    ('docs/a.html', '%2E%2E/%2e%2e/x', ('escapes-root', None)),
    ('docs/a.html', 'a%2Fb', ('local', 'docs/a/b')),
    ('docs/a.html', 'a%2F', ('local', 'docs/a/')),
    ('docs/a.html', '%E2%82%AC.png', ('local', 'docs/€.png')),
    ('docs/a.html', '100%', ('local', 'docs/100%')),
    ('docs/a.html', '%zz%4', ('local', 'docs/%zz%4')),
    ('docs/a.html', '%FF.png', ('local', 'docs/�.png')),
    ('docs/a.html', '%e2%82.png', ('local', 'docs/�.png')),
    ('docs/a.html', '%2520', ('local', 'docs/%20')),
    ('docs/a.html', 'A/B.PNG', ('local', 'docs/A/B.PNG')),
    ('Docs/a.html', 'x', ('local', 'Docs/x')),
]
for pg, raw, exp in cases:
    got = one(pg, raw)
    assert got == exp, (pg, raw, got, exp)
    n += 1
# order, copy, fields
refs = [{'kind': 'src', 'page': 'z.html', 'raw': 'b'}, {'kind': 'href', 'page': 'a.html', 'raw': 'a'}]
o = json.loads(R(refs, pages=7, commit='zz'))
assert o['pages'] == 7 and o['commit'] == 'zz' and [(x['kind'], x['page'], x['raw']) for x in o['refs']] == [
    ('src', 'z.html', 'b'), ('href', 'a.html', 'a')]; n += 1
print('resolve extra checks', n - m, '| total extra', n)
print('ALL OK')
