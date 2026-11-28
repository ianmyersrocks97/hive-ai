import sys,json,base64,hashlib
sys.path.insert(0,"C:/hive-work/cmp/src");sys.path.insert(0,"D:/tmp/c5d-v04")
from hive import experiment_compare as EC
import mk
C="C:/hive-work/cmp/build/campaign-5d/image/candidate.py"
raw=open(C,"rb").read();assert hashlib.sha256(raw).hexdigest()=="0a3cf6a4ade8f9220899d22f07b9eebda410f7107a98d5aee28a4f9908ead345"
body=raw.decode().replace("\r\n","\n")
sys.path.insert(0,"C:/hive-work/cmp/evaluator/g2");import harness
def env(names):return {"files":[{"name":n,"format":"base64","data":base64.b64encode(open(mk.D+"/"+n,"rb").read()).decode()} for n in names]}
sets={"FULL20":(mk.ALL,mk.manifest(mk.ALL))}
for k,v in mk.S.items():sets[k]=(v,mk.manifest(v))
res={}
for k,(names,exp) in sets.items():
    r=json.loads(EC.run_isolated(harness.wrap_dev(body),json.dumps([env(names)]),{},timeout=120,backend="container",operator_class="generated",image={"id":"sha256:c3b522d253acff18d055389835d24ba926b8480cc82b20fc7a5b1764dbca9452"},limits={"memory_mb":512,"cpu_count":2,"pids":64,"tmpfs_mb":64},inputs="read-only"))
    out=r["out"][0];print(k,"ERR" if r["err"][0] else "", r["err"][0] or "")
    ok=out==exp;print(k,"MATCH" if ok else "DIFF")
    if not ok:print(" exp",exp,"\n got",out)
    res[k]=out
json.dump(res,open("D:/tmp/c5d-v04/out.json","w"))
