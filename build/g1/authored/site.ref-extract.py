import base64
import json
import re


def run(env):
    W = ' \t\n\r\f\v'
    WC = '[ \\t\\n\\r\\f\\v]'

    def urls(css):
        css = re.sub(r'/\*.*?(?:\*/|\Z)', '', css, flags=re.S)
        out = []
        pat = 'url\\(' + WC + '*(?:"([^"]*)"|\'([^\']*)\'|([^)"\' \\t\\n\\r\\f\\v]+))' + WC + '*\\)'
        for m in re.finditer(pat, css, flags=re.I | re.A):
            g = m.group(1)
            if g is None:
                g = m.group(2)
            if g is None:
                g = m.group(3)
            g = g.strip(W)
            if g:
                out.append(g)
        return out

    def html(text):
        rows = []
        t = re.sub(r'<!--.*?(?:-->|\Z)', '', text, flags=re.S)
        spat = '(<script(?:[ \\t\\n\\r\\f\\v/][^>]*)?>).*?(?:</script>|\\Z)'
        t = re.sub(spat, '\\1', t, flags=re.S | re.I | re.A)
        closers = [m.start() for m in re.finditer('</style>', t, flags=re.I | re.A)]
        ci = 0
        skip = 0
        apat = '(?<=[ \\t\\n\\r\\f\\v"\'/])(href|srcset|src|style)' + WC + '*=' + WC + '*(?:"([^"]*)"|\'([^\']*)\')'
        for m in re.finditer('<[A-Za-z][^>]*>', t):
            if m.start() < skip:
                continue
            tag = m.group(0)
            if re.match('<style[ \\t\\n\\r\\f\\v/>]', tag, flags=re.I | re.A):
                b = m.end()
                while ci < len(closers) and closers[ci] < b:
                    ci += 1
                if ci < len(closers):
                    e = closers[ci]
                else:
                    e = len(t)
                skip = e
                for u in urls(t[b:e]):
                    rows.append(('css-url', u))
                continue
            for a in re.finditer(apat, tag, flags=re.I | re.A):
                name = a.group(1).lower()
                v = a.group(2)
                if v is None:
                    v = a.group(3)
                v = v.strip(W)
                if not v:
                    continue
                if name == 'href':
                    rows.append(('href', v))
                elif name == 'src':
                    rows.append(('src', v))
                elif name == 'srcset':
                    for piece in v.split(','):
                        piece = piece.strip(W)
                        u = re.split(WC, piece, maxsplit=1)[0]
                        if u:
                            rows.append(('srcset', u))
                else:
                    for u in urls(v):
                        rows.append(('css-url', u))
        return rows

    try:
        files = env['files']
        if not isinstance(files, list) or len(files) != 1:
            return 'ERROR'
        doc = json.loads(base64.b64decode(files[0]['data']).decode('utf-8'))
        if not isinstance(doc, dict) or doc.get('schema') != 'site-pages-v1':
            return 'ERROR'
        commit = doc.get('commit')
        pages = doc.get('pages')
        if not isinstance(commit, str) or not isinstance(pages, list):
            return 'ERROR'
        seen = {}
        for p in pages:
            if not isinstance(p, dict):
                return 'ERROR'
            pa = p.get('path')
            tx = p.get('text')
            if not isinstance(pa, str) or not isinstance(tx, str) or pa in seen:
                return 'ERROR'
            seen[pa] = tx
    except Exception:
        return 'ERROR'
    refs = []
    for pa in sorted(seen):
        lo = pa.lower()
        if lo.endswith('.html') or lo.endswith('.htm'):
            rows = html(seen[pa])
        elif lo.endswith('.css'):
            rows = [('css-url', u) for u in urls(seen[pa])]
        else:
            rows = []
        for k, r in rows:
            refs.append({'kind': k, 'page': pa, 'raw': r})
    return json.dumps({'schema': 'raw-ref-table-v1', 'commit': commit, 'pages': len(pages), 'refs': refs},
                      sort_keys=True, separators=(',', ':'))
