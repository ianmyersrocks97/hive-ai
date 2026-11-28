import sys, json, sqlite3
sys.path.insert(0,"C:/hive-work/cmp/src")
from pathlib import Path
from hive import discovery as D
from hive.storage import Store
STORE=Path("D:/tmp/c5d-w04/store")
D.PRIVATE=Path("D:/tmp/c5d-w04/priv")
con=sqlite3.connect("file:C:/hive-work/demo/proto1/hive.sqlite3?mode=ro&immutable=1",uri=True)
rec=json.loads(con.execute("select value from kv where key like 'operator/discovery/d-8a53d5b3%'").fetchone()[0])
env=rec["frozen"]["environment"]
body=D._read_lf(Path("C:/hive-work/cmp/build/campaign-5d/image/candidate.py"))
s=Store(STORE)
try: exp=D.open_authored(s,"image.asset-match","EXTERNAL_DEVELOPER WO-04",body,env)["exp_id"]
finally: s.close()
print("exp",exp,flush=True)
r=D.run_experiment(STORE,exp)
print(r["state"],"|",r.get("reason"))
print(json.dumps({"proposals":[{k:v for k,v in p.items() if k in("static","dev","acceptance")} for p in r.get("proposals",[])]},indent=1)[:1500])
