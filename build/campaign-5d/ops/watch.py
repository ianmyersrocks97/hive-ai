"""Print one line per job state change / maintenance record / supervisor death (read-only poll of the store kv)."""
import json, sqlite3, sys, time
db, seen = sys.argv[1], {}
while True:
    try:
        c = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=10)
        rows = dict(c.execute("SELECT key,value FROM kv WHERE key LIKE 'supervisor/job/%' OR key LIKE 'supervisor/maintenance/%' OR key LIKE 'maintenance/improvement/%'").fetchall())
        c.close()
    except Exception as e:
        print("watch-error", type(e).__name__, flush=True); time.sleep(20); continue
    for k, v in rows.items():
        v = json.loads(v)
        sig = (v.get("state"), v.get("checkpoint"), v.get("decision"), (v.get("result") or {}).get("decision") if isinstance(v.get("result"), dict) else None)
        if seen.get(k) != sig:
            seen[k] = sig
            print(k[-40:], sig, (v.get("reason") or "")[:160] if isinstance(v.get("reason"), str) else "", flush=True)
    time.sleep(15)
