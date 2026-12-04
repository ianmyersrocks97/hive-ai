"""Generate read-only held-out comparison contracts; this script never submits work."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
EXPECTED_CAPABILITIES = ["site.audit", "site.preview"]


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def load_campaign(folder: Path):
    manifest_path = folder / "campaign.json"
    manifest = read(manifest_path)
    if manifest.get("data_origin") != "real source snapshot" or not manifest.get("source_snapshot", {}).get("sha256"):
        raise ValueError(f"campaign is not a frozen real-source campaign: {folder}")
    contract_path = folder / manifest["cases"]["ordinary"]["contract"]
    contract = read(contract_path)
    steps = contract.get("steps", [])
    if [s.get("capability") for s in steps] != EXPECTED_CAPABILITIES:
        raise ValueError(f"ordinary contract is not the supported same-family audit: {contract_path}")
    if not Path(contract.get("input", "")).is_dir():
        raise ValueError(f"ordinary contract input is missing: {contract.get('input')}")
    return manifest, contract


def local_backend_ids():
    config = read(ROOT / "configs" / "model_dispatch.json")
    items = config.get("backends", {}).get("list", [])
    return {item["id"] for item in items if isinstance(item, dict) and isinstance(item.get("id"), str)
            and item.get("class") != "hosted" and not item.get("endpoint", "").startswith("https://")}


def generate(train: Path, heldout: Path, out: Path, round_id: str, backend: str):
    train_manifest, train_contract = load_campaign(train.resolve())
    heldout_manifest, heldout_contract = load_campaign(heldout.resolve())
    train_receipt = train.resolve() / "evidence" / "ordinary.job.json"
    if not train_receipt.is_file() or read(train_receipt).get("state") != "VERIFIED":
        raise ValueError("training campaign ordinary job must have a saved VERIFIED receipt")
    if train_manifest["source_snapshot"]["sha256"] == heldout_manifest["source_snapshot"]["sha256"]:
        raise ValueError("training and held-out snapshots must have different content hashes")
    if train_contract["input"] == heldout_contract["input"]:
        raise ValueError("training and held-out input paths must differ")
    if backend not in local_backend_ids():
        raise ValueError(f"backend is not registered as a local model in configs/model_dispatch.json: {backend}")
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise ValueError(f"output must be a new or empty directory: {out}")
    out.mkdir(parents=True, exist_ok=True)
    contracts = out / "contracts"
    contracts.mkdir(exist_ok=True)
    safe = "".join(c for c in round_id if c.isascii() and (c.isalnum() or c == "-"))[:48].strip("-") or "comparison"
    arms = []
    for name, use_memory in (("memory", True), ("no-memory", False)):
        order = {k: heldout_contract[k] for k in ("schema", "goal", "input", "steps") if k in heldout_contract}
        # Remove fixed actions from both arms so the retained route or current
        # deterministic default can choose among the real adapter's actions.
        order["steps"] = [{k: v for k, v in step.items() if k != "action"} for step in order["steps"]]
        order["save_as"] = f"heldout-{safe}-{name}"[:80]
        order["composition"] = {"mode": "local", "backend": backend, "use_memory": use_memory, "collect_stats": True}
        filename = name + ".json"
        (contracts / filename).write_text(json.dumps(order, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        arms.append({"name": name, "use_memory": use_memory, "contract": "contracts/" + filename,
                     "execution_order": len(arms) + 1, "input": order["input"], "backend": backend})
    plan = {"schema": 1, "round_id": safe, "generated_at": datetime.now(timezone.utc).isoformat(),
            "train_campaign": str(train.resolve()), "train_source_sha256": train_manifest["source_snapshot"]["sha256"],
            "heldout_campaign": str(heldout.resolve()), "heldout_source_sha256": heldout_manifest["source_snapshot"]["sha256"],
            "capability_family": EXPECTED_CAPABILITIES, "backend": backend,
            "control": "Both arms use the held-out contract and backend; use_memory is the sole intended composition difference.",
            "action_policy": "No action is fixed in either contract; HIVE's retained route and ordinary action choice remain observable.",
            "arms": arms, "execution_started": False,
            "prerequisites": ["training ordinary job is VERIFIED", "the training verified recipe is active and matches this backend/family",
                               "both source snapshots are authorized for this local audit", "submission-time approval/resource checks pass"],
            "claim_boundary": "Contract generation only. No job is submitted, no model is called, and memory transfer is not asserted until runtime receipts show it."}
    (out / "comparison.json").write_text(json.dumps(plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return plan


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--train-campaign", required=True, type=Path)
    p.add_argument("--heldout-campaign", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--round-id", required=True)
    p.add_argument("--backend", default="openai/gpt-oss-20b")
    args = p.parse_args(argv)
    try:
        value = generate(args.train_campaign, args.heldout_campaign, args.out, args.round_id, args.backend)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}), file=sys.stderr)
        return 2
    print(json.dumps({"comparison": str(args.out.resolve()), "arms": len(value["arms"]), "execution_started": False}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
