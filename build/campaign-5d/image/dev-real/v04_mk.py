import json,os
D="C:/hive-work/demo/o7/inputs/images"
A="apps-"
G=[["apps-alarm-icon-192.png","apps-alarm-icon-512.png"],
["apps-coach-icons-coach-2d-192.png","apps-coach-icons-coach-2d-512.png","apps-coach-icons-coach-2d-apple.png","docs-moms-suite-coach-myr5-icons-icon-192.png","docs-moms-suite-coach-myr5-icons-icon-512.png"],
["apps-coach-models-previews-high-incline-pushup.png","apps-coach-models-previews-low-incline-pushup.png"],
["apps-coach-models-previews-pause-squat.png","apps-coach-models-previews-slow-squat.png"],
["apps-corgi-icon-192.png","apps-corgi-icon-512.png"],
["apps-fuel-icon-192.png","apps-fuel-icon-512.png"],
["apps-misinformation-icon-192.png","apps-misinformation-icon-512.png"],
["little-boyfriend-app-icons-apple-touch-icon-180.png","little-boyfriend-app-icons-icon-192.png","little-boyfriend-app-icons-icon-512.png"]]
def manifest(names,truth=G):
    names=sorted(names);gs=[]
    for g in truth:
        m=sorted(x for x in g if x in names)
        if len(m)>1:gs.append(m)
    inn={x for g in gs for x in g}
    gs.sort()
    out=[]
    for i,m in enumerate(gs):
        k=sorted(m,key=lambda n:(-os.path.getsize(f"{D}/{n}"),n))[0]
        out.append({"id":"g%03d"%(i+1),"keeper":k,"members":m})
    return json.dumps({"schema":"image-match-manifest-v1","groups":out,"singletons":[n for n in names if n not in inn]},sort_keys=True,separators=(",",":"))
ALL=sorted(os.listdir(D));ALL=[f for f in ALL if f.endswith(".png")]
S={
"A-icons-mixed":["apps-alarm-icon-192.png","apps-alarm-icon-512.png","apps-corgi-icon-192.png","apps-fuel-icon-512.png","apps-misinformation-icon-192.png","apps-misinformation-icon-512.png"],
"B-coach-gnome-family":["apps-coach-icons-coach-2d-192.png","apps-coach-icons-coach-2d-512.png","apps-coach-icons-coach-2d-apple.png","docs-moms-suite-coach-myr5-icons-icon-192.png","apps-alarm-icon-512.png"],
"C-previews-transparent":["apps-coach-models-previews-high-incline-pushup.png","apps-coach-models-previews-low-incline-pushup.png","apps-coach-models-previews-pause-squat.png","apps-coach-models-previews-slow-squat.png"],
"D-no-matches":["apps-alarm-icon-192.png","apps-corgi-icon-512.png","apps-fuel-icon-192.png","apps-misinformation-icon-512.png","little-boyfriend-app-icons-icon-192.png","apps-coach-icons-coach-2d-192.png","apps-coach-models-previews-pause-squat.png"],
"E-lb-corgi-fuel":["little-boyfriend-app-icons-apple-touch-icon-180.png","little-boyfriend-app-icons-icon-192.png","little-boyfriend-app-icons-icon-512.png","apps-corgi-icon-192.png","apps-corgi-icon-512.png","apps-fuel-icon-192.png","apps-fuel-icon-512.png"],
}
if __name__=="__main__":
    B="C:/hive-work/cmp/build/campaign-5d/image/dev-real/"
    open(B+"o7-expected.json","w").write(manifest(ALL)+"\n")
    json.dump({k:{"files":v,"expected":manifest(v)} for k,v in S.items()},open(B+"groups.json","w"),indent=1)
    print(manifest(ALL))
