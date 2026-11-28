import sys, json, functools, time, pickle, warnings
warnings.simplefilter("ignore")
sys.path.insert(0,"D:/tmp/c5d-w04")
import lab, methods as M
dev=lab.dev_cases(); syn=lab.synth_cases(200,25)
METHODS={
 "A block8 pearson (white+black)": (M.feats_block,M.dist_block,dict(g=8,m=0.06,gray=False)),
 "B dHash 16x16 hamming (white+black)": (M.feats_dh,M.dist_dh,dict(w=16,h=16,m=0.06)),
 "C grid16 outlier-frac, shift<=1 cell, no crop search": (M.feats_grid,M.dist_grid,dict(g=16,m=0.08)),
 "D aligned grid16 outlier-frac (crop search)": (M.feats_al,functools.partial(M.dist_al,kind="bad",g=16),{}),
 "E aligned + 32-grid neighbourhood-tolerant outliers": (M.feats_al,M.dist_al2,{}),
}
def matrices(cases,feats,dist,kw):
    out=[]
    for name,env,exp in cases:
        F=[feats(f,**kw) for f in env["files"]]; n=len(F)
        out.append((name,env,exp,[[dist(F[i],F[j]) if i<j else 0 for j in range(n)] for i in range(n)]))
    return out
def cluster(env,D,thr,sizes):
    fs=env["files"];n=len(fs);par=list(range(n))
    def find(x):
        while par[x]!=x: par[x]=par[par[x]];x=par[x]
        return x
    for i in range(n):
        for j in range(i+1,n):
            if D[i][j]<=thr: par[find(i)]=find(j)
    gr={}
    for i in range(n): gr.setdefault(find(i),[]).append(i)
    groups=[];sing=[]
    for g in gr.values():
        names=sorted(fs[i]["name"] for i in g)
        if len(g)<2: sing.append(names[0]);continue
        kp=sorted(g,key=lambda i:(-sizes[i],fs[i]["name"]))[0]
        groups.append((names,fs[kp]["name"]))
    groups.sort(key=lambda t:t[0][0])
    return json.dumps({"schema":"image-match-manifest-v1","groups":[{"id":"g%03d"%(k+1),"keeper":kp,"members":m} for k,(m,kp) in enumerate(groups)],"singletons":sorted(sing)},sort_keys=True,separators=(",",":"))
import base64
if __name__=="__main__":
    res={}
    for tag,(fe,di,kw) in METHODS.items():
        t=time.time()
        md=matrices(dev,fe,di,kw); ms=matrices(syn,fe,di,kw)
        def sc(mats,thr):
            ok=0;bad=[]
            for name,env,exp,D in mats:
                sz=[len(base64.b64decode(f["data"])) for f in env["files"]]
                if cluster(env,D,thr,sz)==exp: ok+=1
                else: bad.append(name)
            return ok,bad
        allv=sorted({round(D[i][j],4) for _,_,_,D in md+ms for i in range(len(D)) for j in range(i+1,len(D)) if D[i][j]<5})
        best=None
        for thr in [0.005*k for k in range(1,80)]:
            d=sc(md,thr)[0]; s=sc(ms,thr)[0]
            if best is None or (d+s,d)>(best[1]+best[2],best[1]): best=(thr,d,s)
        thr,d,s=best
        print("%s | best thr %.3f dev %d/%d synth %d/%d  (%.0fs)  dev fails %s"%(tag,thr,d,len(dev),s,len(syn),time.time()-t,sc(md,thr)[1]),flush=True)
