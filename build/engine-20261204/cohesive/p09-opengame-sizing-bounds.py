import json,statistics as st
d=json.load(open('C:/hive-work/opengame-native-04d426f/_scratch/sizing/rows.json'))
C=[r for r in d['rows'] if r['compatible']]
noU=[r for r in C if r.get('unpackedSize') is None]; noF=[r for r in C if r.get('fileCount') is None]; noC=[r for r in C if r.get('compressed') is None]
print('compatible',len(C),'missing unpackedSize',len(noU),'missing fileCount',len(noF),'missing compressed',len(noC),'manifest non-200',sum(1 for r in C if r.get('manifest_status')!=200))
ok=[r for r in C if r.get('unpackedSize') and r.get('compressed')]
ratio=sorted(r['unpackedSize']/r['compressed'] for r in ok); q=lambda p: ratio[int(p*(len(ratio)-1))]
print('unpacked/compressed ratio n',len(ratio),'p50',round(q(.5),2),'p90',round(q(.9),2),'p99',round(q(.99),2),'max',round(ratio[-1],1))
okf=[r for r in C if r.get('fileCount') and r.get('compressed')]
fpm=sorted(r['fileCount']/(r['compressed']/1e6) for r in okf); qf=lambda p: fpm[int(p*(len(fpm)-1))]
print('files per compressed MB p50',round(qf(.5),1),'p90',round(qf(.9),1))
cm=sum(r['compressed'] or 0 for r in noU); print('compressed bytes of rows missing unpackedSize',cm,'(',round(cm/1e6,1),'MB)', 'largest',[(r['name'],r['compressed']) for r in sorted(noU,key=lambda r:-(r['compressed'] or 0))[:5]])
def scen(sel,label):
    meas_u=sum(r['unpackedSize'] or 0 for r in sel); meas_f=sum(r['fileCount'] or 0 for r in sel); comp=sum(r['compressed'] or 0 for r in sel)
    miss=[r for r in sel if r.get('unpackedSize') is None]; mc=sum(r['compressed'] or 0 for r in miss)
    mf=[r for r in sel if r.get('fileCount') is None]; mfc=sum(r['compressed'] or 0 for r in mf)
    out={}
    for tag,p in (('p50',.5),('p90',.9),('p99',.99)):
        u=meas_u+mc*q(p); f=meas_f+(mfc/1e6)*qf(.9 if p>=.9 else .5)
        out[tag]=dict(unpacked=round(u),files=round(f),alloc_low=round(u+f*2048),alloc_high=round(u+f*4096))
    print(label,'compressed',comp,'measured unpacked',meas_u,'meas files',meas_f,'rows w/o unpacked',len(miss),'(compressed',mc,')',json.dumps(out))
    return dict(label=label,compressed=comp,measured_unpacked=meas_u,measured_files=meas_f,rows_missing_unpacked=len(miss),compressed_of_missing=mc,estimates=out)
res={'ratio_p50':q(.5),'ratio_p90':q(.9),'ratio_p99':q(.99),'ratio_max':ratio[-1],'files_per_MB_p50':qf(.5),'files_per_MB_p90':qf(.9),'missing_unpacked':len(noU),'missing_filecount':len(noF),'missing_compressed':len(noC),'compressed_of_missing_unpacked':cm}
res['S1']=scen(C,'S1 full'); res['S2']=scen([r for r in C if not r['dev']],'S2 omit dev'); res['S3']=scen([r for r in C if not r['dev'] and not r['optional'] and not r['devOptional']],'S3 omit dev+optional')
res['vela_win32']=[(r['name'],r['unpackedSize'],r['compressed']) for r in C if 'vela-cli-win32' in r['name']]
json.dump(res,open('C:/hive-work/opengame-native-04d426f/_scratch/sizing/bounds.json','w'),indent=1)
