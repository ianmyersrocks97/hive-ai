import base64
import json
import re


def run(env):
    def dec(s):
        def one(m):
            return bytes.fromhex(m.group(0).replace('%', '')).decode('utf-8', 'replace')
        return re.sub('(?:%[0-9A-Fa-f]{2})+', one, s)

    try:
        files = env['files']
        if not isinstance(files, list) or len(files) != 1:
            return 'ERROR'
        doc = json.loads(base64.b64decode(files[0]['data']).decode('utf-8'))
        if not isinstance(doc, dict) or doc.get('schema') != 'raw-ref-table-v1':
            return 'ERROR'
        commit = doc.get('commit')
        pages = doc.get('pages')
        refs = doc.get('refs')
        if not isinstance(commit, str) or isinstance(pages, bool) or not isinstance(pages, int):
            return 'ERROR'
        if not isinstance(refs, list):
            return 'ERROR'
        for r in refs:
            if not isinstance(r, dict):
                return 'ERROR'
            for k in ('kind', 'page', 'raw'):
                if not isinstance(r.get(k), str):
                    return 'ERROR'
    except Exception:
        return 'ERROR'
    out = []
    for r in refs:
        raw = r['raw']
        page = r['page']
        cls = 'local'
        target = None
        sm = re.match('[A-Za-z][A-Za-z0-9+.\\-]*:', raw)
        if raw.startswith('#'):
            cls = 'anchor'
        elif raw.startswith('//'):
            cls = 'external'
        elif sm:
            cls = 'external' if sm.group(0)[:-1].lower() in ('http', 'https') else 'scheme'
        else:
            path = re.split('[?#]', raw, maxsplit=1)[0]
            if path == '':
                cls = 'anchor'
            else:
                d = dec(path)
                if d.startswith('/'):
                    segs = []
                else:
                    segs = [s for s in page.split('/')[:-1] if s != '']
                for s in d.split('/'):
                    if s == '' or s == '.':
                        continue
                    if s == '..':
                        if not segs:
                            cls = 'escapes-root'
                            break
                        segs.pop()
                    else:
                        segs.append(s)
                if cls == 'local':
                    last = d.rsplit('/', 1)[-1]
                    if d.endswith('/') or last == '.' or last == '..':
                        target = '/'.join(segs) + '/' if segs else '/'
                    else:
                        target = '/'.join(segs)
        out.append({'class': cls, 'kind': r['kind'], 'page': page, 'raw': raw, 'target': target})
    return json.dumps({'schema': 'ref-table-v1', 'commit': commit, 'pages': pages, 'refs': out},
                      sort_keys=True, separators=(',', ':'))
