import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import gate_p2  # noqa: E402


def test_gate_p2_against_tmp_tiers(tmp_path):
    hot, cold, cache = tmp_path / "hot", tmp_path / "cold", tmp_path / "cache"
    hot.mkdir(); cache.mkdir()
    (cache / "c.bin").write_bytes(b"x" * 5000)
    (hot / "other.bin").write_bytes(b"y" * 20000)
    cfg = {"reserve_pct": 15, "tiers": {"HOT": {"h": str(hot)}, "CACHE": {"c": str(cache)}}}
    rec = gate_p2.run_gate(cfg, hot, cold, tmp_path / "out", protected=[str(tmp_path / "prod")], junk_mb=1)
    assert rec["passed"], rec["checks"]
    assert json.loads((tmp_path / "out" / "gate_p2_receipt.json").read_text())["passed"]
    assert (cold / "gate-p2-dummy" / "result.json").exists() and not (hot / "gate-p2-dummy").exists()
