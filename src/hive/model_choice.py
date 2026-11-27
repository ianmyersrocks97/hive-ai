"""Opt-in proposer model choice from measured outcomes (docs/GAP_MODEL_CHOICE.md). Pure over (config, evidence); never changes a default route,
approval, cap or the spend gate. Evidence = build/coop/model_choice_evidence_v1.json (scripts/model_evidence.py): numbers and enums only."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from . import m2_model as M
from . import model_dispatch as MD

EVIDENCE = Path(__file__).resolve().parents[2] / "build" / "coop" / "model_choice_evidence_v1.json"
USD_BASIS = ("local_zero", "probe_per_call_estimate", "unknown")
_ID = re.compile(r"^[A-Za-z0-9._/-]{1,100}$")
_NUM = ("campaigns", "sealed_pass", "calls", "wall_s", "out_tokens")
_NAMES = ("pass_rate", "calls_per_pass", "wall_per_pass", "usd_per_pass", "tie_local_first")


def _num(x): return isinstance(x, (int, float)) and not isinstance(x, bool) and x >= 0


def check_evidence(ev):
    """Raises ValueError unless every row is ids + non-negative numbers + a usd number-or-null + a basis enum (no free text rides along)."""
    if not (isinstance(ev, dict) and ev.get("schema") == "hive-model-choice-evidence-v1" and isinstance(ev.get("rows"), list)):
        raise ValueError("evidence: bad schema")
    for r in ev["rows"]:
        if not (isinstance(r, dict) and set(r) == {"capability", "backend", "usd", "usd_basis", *_NUM}):
            raise ValueError("evidence: row fields")
        if not (_ID.match(str(r["capability"])) and _ID.match(str(r["backend"])) and all(_num(r[k]) for k in _NUM)
                and (r["usd"] is None or _num(r["usd"])) and r["usd_basis"] in USD_BASIS and r["sealed_pass"] <= r["campaigns"]):
            raise ValueError("evidence: row values")
    return ev


def load_evidence(path=None):
    """(evidence, sha256 of the file); (empty evidence, None) when the file is absent. A present but malformed file raises."""
    p = Path(path or EVIDENCE)
    if not p.is_file(): return {"schema": "hive-model-choice-evidence-v1", "rows": []}, None
    raw = p.read_bytes()
    return check_evidence(json.loads(raw.decode("utf-8"))), hashlib.sha256(raw).hexdigest()


def eligible(cfg=None):
    """[{"id", "hosted"}] in ladder order (default first): MD-qualified (measured + evidence) AND the backend's approval passes M.approval_problems."""
    from . import discovery as D  # late: discovery imports this package's m2_model/model_dispatch at load
    cfg = MD.load(cfg)
    ok = {m for m, e in cfg["qualified"].items() if isinstance(e, dict) and e.get("measured") is True and e.get("evidence")}
    out = []
    for b in M.list_backends(cfg):
        if b not in ok: continue
        try:
            if not M.approval_problems(None, M.apply_backend(D.pol(), b, cfg)): out.append({"id": b, "hosted": M.is_hosted(b, cfg)})
        except Exception:  # unknown/incomplete pins or a refused endpoint: not eligible
            continue
    return out


def _key(r, hosted):
    inf, p = float("inf"), r["sealed_pass"]
    usd = r["usd"] / p if p and r["usd"] is not None else None
    return (-p / r["campaigns"] if r["campaigns"] else 0, r["calls"] / p if p else inf, r["wall_s"] / p if p else inf, (usd is None, usd or 0.0), hosted)


def rank(evidence, cap, elig):
    """Ordered [{"backend", "reason"}] for `cap` over `elig` ([{"id","hosted"}]). Reason enum = the criterion that placed it above the next entry
    (last: "last_ranked"; sole: "only_eligible"; no evidence at all: "no_evidence_default_ladder"; a backend with no row among evidenced ones: "no_evidence_for_backend")."""
    rows = {r["backend"]: r for r in check_evidence(evidence)["rows"] if r["capability"] == cap}
    ladder = sorted(elig, key=lambda e: e["hosted"])  # stable: local before hosted, config order inside each
    if not any(e["id"] in rows for e in elig):
        return [{"backend": e["id"], "reason": "no_evidence_default_ladder"} for e in ladder]
    seen = sorted((e for e in elig if e["id"] in rows), key=lambda e: _key(rows[e["id"]], e["hosted"]))
    keys = [_key(rows[e["id"]], e["hosted"]) for e in seen]
    out = [{"backend": e["id"], "reason": "only_eligible" if len(elig) == 1 else "last_ranked" if i == len(seen) - 1 else
            _NAMES[next(j for j in range(5) if keys[i][j] != keys[i + 1][j])]} for i, e in enumerate(seen)]
    rest = [e for e in ladder if e["id"] not in rows]
    if rest: out[-1]["reason"] = "evidence_beats_none"
    return out + [{"backend": e["id"], "reason": "no_evidence_for_backend"} for e in rest]


def choose(cap, evidence=None, cfg=None, elig=None):
    """{"backend", "reason", "rank", "evidence_sha256"}; backend None when nothing is eligible (the caller ends MODEL_UNAVAILABLE)."""
    ev, h = (evidence, None) if evidence is not None else load_evidence()
    rk = rank(ev, cap, eligible(cfg) if elig is None else elig)
    return {"backend": rk[0]["backend"] if rk else None, "reason": rk[0]["reason"] if rk else "no_eligible_backend", "rank": rk, "evidence_sha256": h}
