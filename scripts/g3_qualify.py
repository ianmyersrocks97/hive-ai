"""G3 qualification: capability composition. The store already holds an admitted picture-matching capability (a copy of the G2 gate store).

  python scripts/g3_qualify.py --phase acquire   --store S --out DIR [--admit-key PATH] [--model ID] [--private DIR] [--seed N]
  python scripts/g3_qualify.py --phase composite --store S --out DIR --unseen-seed N        (the held-out composite goal, retained capabilities only)
  python scripts/g3_qualify.py --phase repeat    --store S --out DIR --unseen-seed M        (run again in a NEW process with another unseen seed)
  python scripts/g3_qualify.py --phase baseline  --store B --out DIR --unseen-seed N [--acquire-manifest DIR/manifest.json]
                                                    (B = a store copy WITHOUT the retained capabilities; same goal, records what happens)

acquire    two typed gaps (a property table of picture files; a report from one manifest and one property table) go through the normal path: goal with
           discovery -> typed gap -> experiment (contract found by the gap signature) -> local model with repair/carry-best (a second experiment is seeded
           with the best candidate of the first) -> independent evaluator -> admission (only with --admit-key; otherwise the admit command is printed).
composite  ONE goal whose deliverable no capability produces by itself and for which no route exists in any code: the planner composes the retained
           capabilities (fan-out over the pictures, join by type) and run_goal executes it with per-step independent verification. Zero model calls.
           Recorded: plan and ranking, estimated cost, per-step receipts (cached replay vs fresh execution), model calls, wall time, and a final check by the
           suites' own oracles applied to the oracle outputs of the upstream steps.
repeat     same as composite in a fresh process on another unseen seed (a seed already used in this run's manifest is refused).
baseline   the same goal where nothing is retained: what the planner says, whether acquisition is possible, what it would cost (from the acquire manifest).
Writes <out>/manifest.json (cumulative over phases). The fixture author is a conductor-side agent, not Ian. Seeds are recorded only as hashes."""
from __future__ import annotations

import argparse
import base64
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
import g2_qualify as Q  # noqa: E402
from hive import capability_registry as CR, capcontract as CC, discovery as D, goal_runner as G, operator_runtime as O  # noqa: E402
from hive.storage import Store  # noqa: E402

MATCH, PROPS, RECON = "image.asset-match", "asset.properties", "report.reconcile"
GOALS = {"properties": "Write the image properties table for these pictures", "reconcile": "Write a reconciliation report using these two files",
         "composite": "Write a reconciliation report: which of these pictures are copies, and how much space can I reclaim?"}
SCHEMA = "hive-g3-run-v1"
sha, DISCLOSURE = Q.sha, Q.DISCLOSURE


def oracle(cap):
    return CC.load_module("oracle", CC.get(cap)).expected


def _file(name, text):
    return {"name": name, "format": "base64", "data": base64.b64encode(text.encode("utf-8")).decode("ascii")}


def picture_env(seed):
    return CC.load_module("gen_private", CC.get(MATCH)).generate(seed, 1)[0]["env"]


def pictures(seed):
    return [(f["name"], "file", base64.b64decode(f["data"])) for f in picture_env(seed)["files"]]


def upstream_outputs(seed):
    """What each upstream capability's own oracle says for this picture set, and the final report the reconcile oracle derives from them."""
    env = picture_env(seed)
    manifest, table = oracle(MATCH)(env), oracle(PROPS)(env)
    return manifest, table, oracle(RECON)({"files": [_file("manifest.json", manifest), _file("properties.json", table)]})


def snapshot(store):
    s = Store(store)
    try:
        return {"counters": O._counters(s), "experiments": len(D.experiments(s))}
    finally:
        s.close()


def retained(store, cap):
    s = Store(store)
    try:
        r = CR.resolve_discovered(s, cap)
        return {"cap_id": cap, "version": r["version"], "statement_sha": r["statement_sha"]}
    except O.Refused:
        return None
    finally:
        s.close()


# ---------------------------------------------------------------- acquire
CAMPAIGN = "g3-composition-campaign"
EXP_BUDGET = {"calls": 3, "proposals": 3, "container_runs": 10, "in_tokens": 24000, "out_tokens": 6000, "wall_s": 900, "max_tokens_per_call": 4096,
              "max_prompt_tokens": 8000}


def acquire_gap(a, store, label, cap, goal, ins, coop=None, seed_base=None):
    """coop: a discovery coop recipe id (cooperative round per experiment); seed_base: shifts every proposer seed (a distinct repeat). Both None = as before."""
    out = {"label": label, "capability": cap, "goal": goal}
    have = retained(store, cap)
    if have:
        return dict(out, state="ALREADY_RETAINED", retained=have)
    # The goal records the typed gap without auto-opening discovery: the store-wide ad-hoc discovery allowance (discovery.BUDGET via the
    # global ledger) belongs to operator one-offs. G3 acquisitions run as a declared campaign (acq_run = CAMPAIGN) with the same frozen
    # per-experiment budget an acquisition attempt gets (within discovery.APPROVAL_CAPS), recorded in the manifest.
    r = G.run_goal(store, G.make_contract(goal, ins, allow_discovery=False), ins)
    out.update(goal_id=r["goal_id"], goal_state=r["state"], reason=r["reason"], gap_ref=r.get("gap_ref"), missing_step=r.get("missing_step"),
               campaign=CAMPAIGN, experiment_budget=EXP_BUDGET)
    if not r.get("gap_ref"):
        return dict(out, state="GOAL_NOT_QUEUED")
    s = Store(store)
    try:
        exp = D.open_experiment(s, r["gap_ref"], private_dir=a.private, budget=dict(EXP_BUDGET), acq_run=CAMPAIGN, proposer_model=a.model, coop=coop, seed_base=seed_base)["exp_id"]
    finally:
        s.close()
    attempts, kw = [], dict({"requested_model": a.model} if a.model else {}, **({"stub_endpoint": a.stub_endpoint} if a.stub_endpoint else {}))
    for n in range(3):  # at most three experiments per gap; each later one is seeded with the best candidate so far (repair / carry-best)
        t0 = time.monotonic()
        d = D.run_experiment(store, exp, private_dir=a.private, **kw)
        attempts.append({"exp_id": exp, "state": d["state"], "reason": d.get("reason"), "ledger": d["ledger"], "wall_s": round(time.monotonic() - t0, 1),
                         "receipt": d.get("receipt") and {k: d["receipt"].get(k) for k in ("pass_count", "n", "verdict", "receipt_sha256")},
                         "best_dev_pass": (d.get("best") or {}).get("dev_pass"), "seeded_with_best": n > 0})
        if d["state"] == "CANDIDATE_PASSED" or n == 2 or d["state"] not in ("NO_QUALIFYING_CANDIDATE", "BUDGET_EXHAUSTED"):
            break
        s = Store(store)
        try:
            best = d.get("best")
            exp = D.open_experiment(s, r["gap_ref"], private_dir=a.private, budget=dict(EXP_BUDGET), acq_run=CAMPAIGN, proposer_model=a.model, coop=coop, seed_base=seed_base,
                                    seed_best={"body": best["body"], "dev_pass": best["dev_pass"], "feedback": d.get("feedback") or ""} if best else None)["exp_id"]
        finally:
            s.close()
    out.update(attempts=attempts, cost=tally_attempts(attempts), state=attempts[-1]["state"])
    if attempts[-1]["state"] == "CANDIDATE_PASSED":
        exp_id = attempts[-1]["exp_id"]
        if a.admit_key:
            import hive_admission as H
            out["admission"] = H.admit(store, exp_id, a.admit_key)
            out["state"] = "ADMITTED"
        else:
            out["next"] = f"python scripts/hive_admission.py admit --store {store} --exp {exp_id} --key <external key>   (then repeat this phase: already-retained gaps are skipped)"
    return out


def tally_attempts(attempts):
    return {k: round(sum(x["ledger"][k] for x in attempts), 1) for k in ("calls", "proposals", "container_runs", "in_tokens", "out_tokens", "wall_s")}


def phase_acquire(a, m):
    seed = a.seed
    env = picture_env(seed)
    manifest, table, _ = upstream_outputs(seed)
    pair = [("manifest.json", "file", manifest.encode("utf-8")), ("properties.json", "file", table.encode("utf-8"))]
    gaps = [acquire_gap(a, a.store, "properties", PROPS, GOALS["properties"], pictures(seed)),
            acquire_gap(a, a.store, "reconcile", RECON, GOALS["reconcile"], pair)]
    return {"gaps": gaps, "seed_sha256": sha(seed), "pictures": len(env["files"]), "retained_after": {c: retained(a.store, c) for c in (MATCH, PROPS, RECON)},
            "ok": all(g["state"] in ("ADMITTED", "ALREADY_RETAINED") for g in gaps)}


# ---------------------------------------------------------------- composite / repeat / baseline
def run_composite(a, seed, **kw):
    ins = pictures(seed)
    contract = G.make_contract(GOALS["composite"], ins, **kw)
    before, t0 = snapshot(a.store), time.monotonic()
    res = G.run_goal(a.store, contract, ins)
    wall = round(time.monotonic() - t0, 2)
    return contract, res, before, snapshot(a.store), wall


def phase_composite(a, m):
    seed = a.unseen_seed
    contract, res, before, after, wall = run_composite(a, seed)
    manifest, table, report = upstream_outputs(seed)
    want = {MATCH: manifest, PROPS: table}
    steps = []
    for sr in res.get("steps", []):
        art = next((x for x in sr["artifacts"] if x["name"] != "report.json" and not x["name"].endswith(".report.json")), None)
        text = (Path(a.store) / art["ref"]).read_text(encoding="utf-8") if art else None
        steps.append({"step": sr["step_id"], "op": sr["op"], "kind": sr["kind"], "mode": sr["mode"], "state": sr["state"], "verdict": sr["verdict"],
                      "capability": sr.get("capability"), "task_id": sr.get("task_id"), "fresh_execution": sr["mode"] == "retained_capability_execution",
                      "cached_replay": sr["mode"] == "saved_result_replay", "matches_oracle_output": None if sr["op"] not in want else text == want[sr["op"]],
                      "artifacts": sr["artifacts"], "verification": {k: (sr.get("verification") or {}).get(k) for k in ("verdict", "evaluator", "pin", "expected_sha256")}})
    final = next((x for x in res.get("deliverable") or [] if not x["name"].endswith("report.json")), None)
    final_text = (Path(a.store) / final["ref"]).read_text(encoding="utf-8") if final else None
    delta = {k: after["counters"][k] - before["counters"][k] for k in ("model_calls", "proposal_calls", "container_runs", "executions", "replays")}
    plan = res.get("plan") or {}
    ok = (res["state"] == "VERIFIED" and final_text == report and delta["model_calls"] == 0 and delta["proposal_calls"] == 0
          and after["experiments"] == before["experiments"] and all(x["verdict"] == "PASS" for x in steps if x["kind"] == "discovered")
          and all(x["matches_oracle_output"] in (None, True) for x in steps))
    return {"ok": ok, "goal_id": contract["contract_id"], "goal": contract["goal_text"], "state": res["state"], "reason": res["reason"], "seed_sha256": sha(seed),
            "pictures": len(contract["inputs"]), "plan": {"dag": plan.get("dag"), "steps": [{"id": x["step_id"], "op": x["op"], "inputs": x["inputs"]} for x in plan.get("steps", [])],
                                                          "estimate": plan.get("estimate"), "ranking": plan.get("ranking"), "excluded": plan.get("excluded")},
            "steps": steps, "final_artifact": final, "final_verified_by_independent_oracles": final_text == report if final_text is not None else False,
            "model_calls": delta["model_calls"], "proposal_calls": delta["proposal_calls"], "new_experiments": after["experiments"] - before["experiments"],
            "counter_delta": delta, "usage": res.get("usage"), "mode": res.get("mode"), "wall_s": wall,
            "cached_steps": sum(x["cached_replay"] for x in steps), "fresh_steps": sum(x["fresh_execution"] for x in steps), "fresh_process": True}


def phase_baseline(a, m):
    seed = a.unseen_seed
    held = [c for c in (MATCH, PROPS, RECON) if retained(a.store, c)]
    contract, res, before, after, wall = run_composite(a, seed, allow_discovery=True)
    cost = None
    if a.acquire_manifest:
        gaps = json.loads(Path(a.acquire_manifest).read_text(encoding="utf-8")).get("phases", {}).get("acquire", {}).get("gaps", [])
        cost = {"to_acquire_the_missing_capabilities": {k: round(sum((g.get("cost") or {}).get(k, 0) for g in gaps), 1) for k in ("calls", "proposals", "container_runs", "in_tokens", "out_tokens", "wall_s")},
                "source": "acquire phase of the retained run"}
    return {"ok": res["state"] != "VERIFIED" and not held, "retained_in_this_store": held, "state": res["state"], "reason": res["reason"], "missing_step": res.get("missing_step"),
            "gap_ref": res.get("gap_ref"), "experiment_opened": res.get("experiment_id"), "plan_steps": len((res.get("plan") or {}).get("steps", [])), "wall_s": wall,
            "model_calls": after["counters"]["model_calls"] - before["counters"]["model_calls"], "seed_sha256": sha(seed),
            "what_it_means": "no capability produces the deliverable: the goal is UNRESOLVED and needs acquisition before it can run" if res["state"] == "UNRESOLVED" else None,
            "acquisition_cost": cost}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--phase", choices=("acquire", "composite", "repeat", "baseline"), required=True)
    ap.add_argument("--store", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=404, help="acquire: picture set the two acquisition goals are made from")
    ap.add_argument("--unseen-seed", type=int, default=505)
    ap.add_argument("--model")
    ap.add_argument("--private")
    ap.add_argument("--admit-key")
    ap.add_argument("--acquire-manifest")
    ap.add_argument("--stub-endpoint", help="test seam: a stub model endpoint instead of LM Studio")
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    mf = out / "manifest.json"
    m = json.loads(mf.read_text(encoding="utf-8")) if mf.is_file() else {"schema": SCHEMA, "phases": {}, "fixture_author": DISCLOSURE, "commands": []}
    fresh = not (Path(a.store) / "hive.sqlite3").exists()
    s = Store(a.store)
    try:
        if fresh:
            O.import_bundle(s)  # a brand-new store gets the registry's built-in operations, once
    finally:
        s.close()
    if a.phase in ("composite", "repeat"):
        used = [p.get("seed_sha256") for k, p in m["phases"].items() if k in ("composite", "repeat", "baseline")]
        if sha(a.unseen_seed) in used:
            print(json.dumps({"ok": False, "reason": "this seed was already used in this run: the inputs must be unseen"}))
            return 4
    t0 = time.monotonic()
    rec = {"acquire": phase_acquire, "composite": phase_composite, "repeat": phase_composite, "baseline": phase_baseline}[a.phase](a, m)
    rec.update(phase=a.phase, wall_s_this_invocation=round(time.monotonic() - t0, 1), command=" ".join([sys.executable, *sys.argv]), environment=Q.env_info(),
               at=time.strftime("%Y-%m-%dT%H:%M:%S%z"))
    m["phases"][a.phase] = rec
    m["commands"].append(rec["command"])
    mf.write_text(json.dumps(m, sort_keys=True, indent=1), encoding="utf-8", newline="\n")
    print(json.dumps({k: rec.get(k) for k in ("phase", "ok", "state", "reason", "model_calls", "wall_s", "cached_steps", "fresh_steps")} | {"manifest": str(mf)}, indent=1))
    return 0 if rec.get("ok") else 3


if __name__ == "__main__":
    sys.exit(main())
