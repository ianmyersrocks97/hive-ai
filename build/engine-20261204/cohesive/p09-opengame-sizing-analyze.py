import json,collections
d=json.load(open('C:/hive-work/opengame-native-04d426f/_scratch/sizing/rows.json'))
rows=d['rows']; C=[r for r in rows if r['compatible']]; I=[r for r in rows if not r['compatible']]
bad=[r for r in C if r.get('manifest_status')!=200 or r.get('range_status') not in (200,206) or r.get('compressed') is None or r.get('unpackedSize') is None]
print('rows',len(rows),'compatible(win32-x64)',len(C),'platform-skipped',len(I),'incomplete metadata',len(bad),[ (r['name'],r.get('manifest_status'),r.get('range_status')) for r in bad][:10])
print('registry integrity != lock:',sum(1 for r in C if r.get('integrity_registry_matches_lock') is False))
def tot(sel,label):
    n=len(sel); comp=sum(r['compressed'] or 0 for r in sel); unp=sum(r['unpackedSize'] or 0 for r in sel); fc=sum(r['fileCount'] or 0 for r in sel)
    hit=[r for r in sel if r['cache_hit']]; hitb=sum(r['cache_bytes'] or 0 for r in hit)
    alloc_lo=unp+fc*2048; alloc_hi=unp+fc*4096  # per-file slack avg 2 KiB (cluster 4 KiB), upper = full extra cluster
    miss_comp=sum(r['compressed'] or 0 for r in sel if not r['cache_hit'])
    print(f"{label}: pkgs {n} files {fc} compressed {comp/1e6:.1f}MB unpacked {unp/1e6:.1f}MB alloc~{alloc_lo/1e6:.1f}-{alloc_hi/1e6:.1f}MB | cache hits {len(hit)} ({hitb/1e6:.1f}MB cached bytes) misses {n-len(hit)} download {miss_comp/1e6:.1f}MB")
    return dict(label=label,packages=n,files=fc,compressed=comp,unpacked=unp,alloc_low=alloc_lo,alloc_high=alloc_hi,cache_hits=len(hit),cache_hit_bytes=hitb,cache_misses=n-len(hit),download_compressed_bytes=miss_comp)
S={}
S['full_npm_ci']=tot(C,'S1 full npm ci (prod+dev+optional, win32-x64)')
S['omit_dev']=tot([r for r in C if not r['dev']],'S2 --omit=dev')
S['omit_dev_optional']=tot([r for r in C if not r['dev'] and not r['optional'] and not r['devOptional']],'S3 --omit=dev --omit=optional')
S['dev_only']=tot([r for r in C if r['dev']],'   dev-only subset')
S['mcp_modern_subset']=tot([r for r in C if r['name'] in('@modelcontextprotocol/server','@modelcontextprotocol/core','zod') or r['path'].startswith('node_modules/@modelcontextprotocol/server/node_modules')],'   modern-protocol subset (server+core+zod, as hoisted in lock)')
print('platform-skipped by os/cpu:',collections.Counter((tuple(r['os'] or []),tuple(r['cpu'] or [])) for r in I).most_common(12))
ins=[r for r in C if r['hasInstallScript']]
print('hasInstallScript among installable',len(ins),sorted(r['name']+'@'+r['version'] for r in ins))
big=sorted(C,key=lambda r:-(r['unpackedSize'] or 0))[:15]
print('largest unpacked:',[(r['name'],round((r['unpackedSize'] or 0)/1e6,1)) for r in big])
plat=[r for r in C if r['os'] or r['cpu']]
print('win32-x64 platform-specific installable',len(plat),sum(r['unpackedSize'] or 0 for r in plat)/1e6,'MB',[r['name'] for r in plat][:20])
json.dump({'scenarios':S,'platform_skipped':len(I),'install_scripts':[r['name']+'@'+r['version'] for r in ins],'largest':[(r['name'],r['unpackedSize'],r['compressed']) for r in big],'incomplete':[r['path'] for r in bad]},open('C:/hive-work/opengame-native-04d426f/_scratch/sizing/scenarios.json','w'),indent=1)
