"""P09 laneD sizing, metadata only. Reads the pinned lockfile + local npm cache index (read-only), asks the official npm registry for
pinned-version manifests (dist.unpackedSize/fileCount) and a 1-byte Range probe of each tarball URL (Content-Range total = compressed bytes;
NO tarball body is fetched, NO npm cache is written). Responses stay in memory; only compact rows are written under R/_scratch/sizing.
usage: python -B -X utf8 p09-opengame-sizing.py rows"""
import json, os, sys, time, urllib.request, urllib.error, concurrent.futures as cf, hashlib, subprocess
R = 'C:/hive-work/opengame-native-04d426f'
OUTD = R + '/_scratch/sizing'
UA = {'User-Agent': 'hive-sizing-metadata/1'}
CACHE = 'D:/Caches/npm/_cacache/index-v5'


def lock():
    p = R + '/package-lock.json'
    raw = open(p, 'rb').read()
    oid = hashlib.sha1(b'blob %d\0' % len(raw) + raw).hexdigest()
    return json.loads(raw), oid


def cache_index():
    out = {}
    for dp, _, fs in os.walk(CACHE):
        for f in fs:
            for line in open(os.path.join(dp, f), encoding='utf-8', errors='replace'):
                i = line.find('{')
                if i < 0: continue
                try: e = json.loads(line[i:])
                except Exception: continue
                out[e['key']] = e.get('size')
    return out


def compatible(v, plat='win32', cpu='x64'):
    def ok(field, val):
        a = v.get(field)
        if not a: return True
        a = [a] if isinstance(a, str) else a
        neg = [x[1:] for x in a if x.startswith('!')]
        pos = [x for x in a if not x.startswith('!')]
        return val not in neg and (not pos or val in pos)
    return ok('os', plat) and ok('cpu', cpu)


def get(url, headers=None, method='GET', tries=4):
    for t in range(tries):
        try:
            req = urllib.request.Request(url, headers={**UA, **(headers or {})}, method=method)
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.status, dict(r.headers), r.read()
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and t < tries - 1: time.sleep(1.5 * (t + 1)); continue
            return e.code, {}, b''
        except Exception as e:
            if t == tries - 1: return 0, {'err': repr(e)}, b''
            time.sleep(1.5 * (t + 1))


def probe(item):
    k, v = item
    name = k.rsplit('node_modules/', 1)[1]
    row = {'path': k, 'name': name, 'version': v['version'], 'dev': bool(v.get('dev')), 'optional': bool(v.get('optional')), 'devOptional': bool(v.get('devOptional')),
           'peer': bool(v.get('peer')), 'hasInstallScript': bool(v.get('hasInstallScript')), 'os': v.get('os'), 'cpu': v.get('cpu'), 'compatible': compatible(v), 'resolved': v['resolved']}
    if not row['compatible']: return row
    s, h, b = get(f"https://registry.npmjs.org/{name}/{v['version']}")
    row['manifest_status'] = s
    if s == 200:
        d = json.loads(b).get('dist', {})
        row['unpackedSize'] = d.get('unpackedSize'); row['fileCount'] = d.get('fileCount'); row['integrity_registry_matches_lock'] = d.get('integrity') == v.get('integrity')
    s2, h2, _ = get(v['resolved'], {'Range': 'bytes=0-0'})
    row['range_status'] = s2
    cr = h2.get('Content-Range', '')
    row['compressed'] = int(cr.rsplit('/', 1)[1]) if '/' in cr and cr.rsplit('/', 1)[1].isdigit() else None
    return row


def main():
    t0 = time.time()
    L, oid = lock()
    assert oid.startswith('090fcae7'), oid  # exact pinned lockfile blob
    items = [(k, v) for k, v in L['packages'].items() if k and v.get('resolved') and not v.get('link')]
    cache = cache_index()
    rows = []
    with cf.ThreadPoolExecutor(10) as ex:
        for r in ex.map(probe, items): rows.append(r)
    for r in rows: r['cache_hit'] = 'make-fetch-happen:request-cache:' + r['resolved'] in cache; r['cache_bytes'] = cache.get('make-fetch-happen:request-cache:' + r['resolved'])
    os.makedirs(OUTD, exist_ok=True)
    out = {'lock_blob_sha1': oid, 'entries': len(L['packages']), 'probed': len(rows), 'seconds': time.time() - t0, 'node': 'win32-x64', 'rows': rows}
    f = OUTD + '/rows.json'; assert not os.path.exists(f)
    open(f, 'w', encoding='utf-8').write(json.dumps(out))
    print(json.dumps({k: out[k] for k in ('lock_blob_sha1', 'entries', 'probed', 'seconds')}))


if sys.argv[1] == 'rows': main()
