"""c5d coding-agent spend (list price) = conductor session + its subagents, via scripts/agent_usage_tally.tally()."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
from agent_usage_tally import tally, PRICES
root = Path.home() / ".claude/projects/D--"
sid = sys.argv[1] if len(sys.argv) > 1 else "1a18e7c2-46c8-473b-81ec-c7f491c43337"
files = [root / f"{sid}.jsonl"] + sorted((root / sid / "subagents").glob("*.jsonl"))
tot, by = 0.0, {}
for f in files:
    for model, u in tally(f).items():
        p = next((v for k, v in PRICES.items() if model.startswith(k)), None)
        usd = sum(u[k] * p[k] for k in ("uncached_input", "cache_write", "cached_read", "output")) / 1e6 if p else 0.0
        b = by.setdefault(model, {"usd": 0.0, "in": 0, "cache_read": 0, "cache_write": 0, "out": 0})
        b["usd"] += usd; b["in"] += u["uncached_input"]; b["cache_read"] += u["cached_read"]; b["cache_write"] += u["cache_write"]; b["out"] += u["output"]
        tot += usd
print(json.dumps({"session": sid, "files": len(files), "total_usd_list": round(tot, 2), "by_model": {k: {kk: (round(vv, 2) if kk == "usd" else vv) for kk, vv in v.items()} for k, v in by.items()}}, indent=1))
