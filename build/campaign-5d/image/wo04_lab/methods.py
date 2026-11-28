import io, base64, json, math
from PIL import Image

def load(f):
    raw = base64.b64decode(f["data"])
    im = Image.open(io.BytesIO(raw)); im.load()
    return raw, im.convert("RGBA")

def comps(im):
    out = []
    for bg in ((255,255,255,255),(0,0,0,255)):
        b = Image.new("RGBA", im.size, bg); b.alpha_composite(im); out.append(b.convert("RGB"))
    return out

def central(im, m):
    w,h = im.size
    return im.crop((round(w*m), round(h*m), w-round(w*m), h-round(h*m))) if m else im

def blocksig(rgb, g=8, m=0.06, gray=False):
    im = central(rgb, m)
    if gray: im = im.convert("L")
    im = im.resize((g,g), Image.BOX)
    return [float(v) for px in im.getdata() for v in (px if isinstance(px, tuple) else (px,))]

def pearson(a,b):
    n=len(a); ma=sum(a)/n; mb=sum(b)/n
    va=sum((x-ma)**2 for x in a); vb=sum((y-mb)**2 for y in b)
    if va<1e-9 and vb<1e-9: return 1.0
    if va<1e-9 or vb<1e-9: return 0.0
    return sum((x-ma)*(y-mb) for x,y in zip(a,b))/math.sqrt(va*vb)

def dhash(rgb, w=16, h=16, m=0.06):
    im = central(rgb, m).convert("L").resize((w+1,h), Image.BOX)
    px = list(im.getdata()); bits=[]
    for y in range(h):
        for x in range(w): bits.append(1 if px[y*(w+1)+x] > px[y*(w+1)+x+1]+1 else (0))
    return bits
def ham(a,b): return sum(x!=y for x,y in zip(a,b))/len(a)

def feats_block(f, **kw):
    raw, im = load(f); c = comps(im)
    return {"n": len(raw), "s": [blocksig(x, **kw) for x in c]}
def dist_block(a,b): return max(1-pearson(x,y) for x,y in zip(a["s"],b["s"]))
def feats_dh(f, **kw):
    raw, im = load(f); c = comps(im)
    return {"n": len(raw), "s": [dhash(x, **kw) for x in c]}
def dist_dh(a,b): return max(ham(x,y) for x,y in zip(a["s"],b["s"]))

def make_run(feats, dist, thr, **kw):
    def run(env):
        fs = env["files"]; F=[feats(f, **kw) for f in fs]; n=len(fs)
        par=list(range(n))
        def find(x):
            while par[x]!=x: par[x]=par[par[x]]; x=par[x]
            return x
        for i in range(n):
            for j in range(i+1,n):
                if dist(F[i],F[j])<=thr: par[find(i)]=find(j)
        gr={}
        for i in range(n): gr.setdefault(find(i),[]).append(i)
        groups=[];sing=[]
        for g in gr.values():
            names=sorted(fs[i]["name"] for i in g)
            if len(g)<2: sing.append(names[0]); continue
            keeper=sorted(g,key=lambda i:(-F[i]["n"],fs[i]["name"]))[0]
            groups.append((names,fs[keeper]["name"]))
        groups.sort(key=lambda t:t[0][0])
        return json.dumps({"schema":"image-match-manifest-v1","groups":[{"id":"g%03d"%(k+1),"keeper":kp,"members":m} for k,(m,kp) in enumerate(groups)],"singletons":sorted(sing)},sort_keys=True,separators=(",",":"))
    return run

# ---- method C: fine colour grid, local-outlier fraction, small shift search
def grid(rgb, g, m):
    im = central(rgb, m).resize((g,g), Image.BOX)
    d = list(im.getdata())
    return [[d[y*g+x] for x in range(g)] for y in range(g)]
def feats_grid(f, g=16, m=0.08):
    raw, im = load(f); c = comps(im)
    return {"n": len(raw), "s": [grid(x,g,m) for x in c], "g": g}
def cell_bad(p,q,rel,ab):
    for a,b in zip(p,q):
        if abs(a-b) > rel*max(a,b)+ab: return 1
    return 0
def dist_grid(A,B,rel=0.2,ab=14,sh=1,stat="frac"):
    g=A["g"]; best=9.0
    for dy in range(-sh,sh+1):
        for dx in range(-sh,sh+1):
            tot=0;cnt=0
            for ca,cb in zip(A["s"],B["s"]):
                for y in range(max(0,dy),min(g,g+dy)):
                    for x in range(max(0,dx),min(g,g+dx)):
                        tot+=cell_bad(ca[y][x],cb[y-dy][x-dx],rel,ab); cnt+=1
            v=tot/cnt
            if v<best: best=v
    return best

# ---- method D: aligned (crop-hypothesis) fine-grid comparison
def win(im, g, box):
    w,h = im.size
    x0,y0,x1,y1 = box
    return im.resize((g,g), Image.BOX, box=(x0*w,y0*h,x1*w,y1*h))
def feats_al(f):
    raw, im = load(f); c = comps(im); return {"n": len(raw), "raw": raw, "c": c, "s": [blocksig(x, g=8, m=0.06) for x in c], "cache": {}}
def tile(F, ml, mt, mr, mb, g, cache):
    cache=F['cache']; k=(ml,mt,mr,mb,g)
    if k not in cache:
        cache[k]=[list(win(c,g,(ml,mt,1-mr,1-mb)).getdata()) for c in F["c"]]
    return cache[k]
def stat(ta, tb, kind):
    if kind=="bad":
        t=0;c=0
        for ca,cb in zip(ta,tb):
            for p,q in zip(ca,cb):
                c+=1
                if any(abs(a-b)>0.2*max(a,b)+14 for a,b in zip(p,q)): t+=1
        return t/c
    if kind=="pear":
        return max(1-pearson([v for p in ca for v in p],[v for p in cb for v in p]) for ca,cb in zip(ta,tb))
    if kind=="mad":
        s=0;c=0
        for ca,cb in zip(ta,tb):
            for p,q in zip(ca,cb):
                for a,b in zip(p,q): s+=abs(a-b)/(max(a,b)+20); c+=1
        return s/c
def dist_al(A,B,g=16,kind="bad",step=0.02,rng_=0.08,shave=0.02,gate=0.25):
    if A["raw"]==B["raw"]: return 0.0
    if dist_block(A,B)>gate: return 9.0
    def ev(d):  # d = (dl,dt,dr,db) deltas
        ma=[shave+max(x,0) for x in d]; mb=[shave+max(-x,0) for x in d]
        return stat(tile(A,*ma,g,None),tile(B,*mb,g,None),kind)
    d=[0.0]*4; best=ev(d)
    vals=[i*step for i in range(-int(rng_/step+.5),int(rng_/step+.5)+1)]
    for _ in range(2):
        for s in range(4):
            for v in vals:
                dd=list(d); dd[s]=v; e=ev(dd)
                if e<best-1e-12: best=e; d=dd
    return best

# ---- method E: D's alignment, then a neighbourhood-tolerant fine comparison
def dist_al2(A,B,g=16,step=0.02,rng_=0.08,shave=0.02,gate=0.25,fg=32,tol=(0.2,14),r=1):
    if A["raw"]==B["raw"]: return 0.0
    if dist_block(A,B)>gate: return 9.0
    d=[0.0]*4
    def ev(d):
        ma=[shave+max(x,0) for x in d]; mb=[shave+max(-x,0) for x in d]
        return stat(tile(A,*ma,g,None),tile(B,*mb,g,None),"bad")
    best=ev(d); vals=[i*step for i in range(-int(rng_/step+.5),int(rng_/step+.5)+1)]
    for _ in range(2):
        for s in range(4):
            for v in vals:
                dd=list(d); dd[s]=v; e=ev(dd)
                if e<best-1e-12: best=e; d=dd
    ma=[shave+max(x,0) for x in d]; mb=[shave+max(-x,0) for x in d]
    ta=tile(A,*ma,fg,None); tb=tile(B,*mb,fg,None)
    rel,ab=tol; worst=0.0
    for p,q in ((ta,tb),(tb,ta)):
        bad=0;cnt=0
        for cp,cq in zip(p,q):
            for y in range(fg):
                for x in range(fg):
                    a=cp[y*fg+x]; ok=False
                    for yy in range(max(0,y-r),min(fg,y+r+1)):
                        for xx in range(max(0,x-r),min(fg,x+r+1)):
                            b=cq[yy*fg+xx]
                            if all(abs(u-v)<=rel*max(u,v)+ab for u,v in zip(a,b)): ok=True;break
                        if ok:break
                    cnt+=1; bad+= (not ok)
        worst=max(worst,bad/cnt)
    return worst
