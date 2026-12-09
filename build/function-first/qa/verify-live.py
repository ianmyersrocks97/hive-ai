import concurrent.futures, hashlib, json, time, urllib.request
from pathlib import Path
site=Path("D:/site-work/hive-function-first-20261129/hive")
manifest=json.loads((site/"implementation/function-first-publication.json").read_text("utf-8"))
nonce=str(time.time_ns())
def fetch(path):
    url="https://mominc.online/hive/"+path
    req=urllib.request.Request(url+"?verify="+nonce,headers={"Cache-Control":"no-cache","User-Agent":"HIVE-publication-verification"})
    digest=hashlib.sha256(); n=0; chunks=[]
    with urllib.request.urlopen(req,timeout=45) as r:
        while chunk:=r.read(1024*1024):
            digest.update(chunk); n+=len(chunk)
            if path not in {manifest["download"],manifest["provisional_mom_artifact"]["download"]}: chunks.append(chunk)
        row={"url":url,"http":r.status,"bytes":n,"sha256":digest.hexdigest()}
    return path,row,b"".join(chunks)
expected=dict(manifest["files"])
expected[manifest["download"]]=manifest["download_sha256"]
expected[manifest["provisional_mom_artifact"]["download"]]=manifest["provisional_mom_artifact"]["sha256"]
expected["implementation/function-first-publication.json"]=hashlib.sha256((site/"implementation/function-first-publication.json").read_bytes()).hexdigest()
extra=["CURRENT_STATUS.json","index.html","notes/FUNCTIONFIRST/index.html","llms.txt"]
results=[]
with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
    for path,row,data in pool.map(fetch,[*expected,*extra]):
        if path in expected: assert row["sha256"]==expected[path],(path,row["sha256"],expected[path])
        elif path=="CURRENT_STATUS.json":
            status=json.loads(data); assert status["latest_engineering_checkpoint"]["note_id"]=="FUNCTIONFIRST"
            assert status["latest_accepted_evidence"]["note_id"]=="M2" and status["latest_packaged_runtime"]["note_id"]=="PROTOFINAL"
        else: assert b"FUNCTIONFIRST" in data,path
        row["verified"]=True; results.append(row)
receipt={"schema":"hive-live-publication-verification-v1","at_utc":time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime()),"merge_commit":"1c6f0a0a9a24c67e7b30756996a44794a4784bae","pr":"https://github.com/MomInc-MBS/mominc-mbs.github.io/pull/108","results":results,"all_verified":True,"app_acceptance":"MISSING: public artifact remains provisional"}
Path("C:/hive-work/cmp/build/function-first/receipts/live-publication.json").write_text(json.dumps(receipt,indent=2)+"\n",encoding="utf-8")
print(json.dumps({"all_verified":True,"resources":len(results),"source_zip_sha256":manifest["download_sha256"],"review_zip_sha256":manifest["provisional_mom_artifact"]["sha256"],"at_utc":receipt["at_utc"]}))
