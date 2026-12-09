"""Bounded read-only coverage reconciliation; associations never grant authority.

Packaged contracts and operator registrations describe scope. Catalog categories
are descriptive hints. Optional inventory, links and registry snapshots are
caller-supplied data, never live qualification or authenticated admissions.
No Store is opened: the legacy registry queries insert a Store UUID and recheck
implementation files. This module deliberately exposes only reported bookkeeping.
"""
from __future__ import annotations

import argparse
import copy
from datetime import date
import hashlib
import json
from pathlib import Path
import re

from . import pantheon_catalog as C
from . import pantheon_contracts as PC
from . import pantheon_operators as O
from . import pantheon_verification as V
from .resources import config_path

SCHEMA = "hive-pantheon-coverage-v1"
MAPPING_SCHEMA = "hive-pantheon-coverage-links-v1"
SNAPSHOT_SCHEMA = "hive-pantheon-registry-snapshot-v1"
MAX_BYTES = 2 * 1024 * 1024
MAX_LINKS = 2048
CAP_IDS = {f"hive:cap:C{i:02d}" for i in range(1, 27)}
SYS_IDS = {f"hive:sys:SYS{i:02d}" for i in range(1, 12)}
INV_IDS = {f"inv:cap:{chr(65 + i // 8)}{i + 1:02d}" for i in range(48)}
# Exact seed-category names only; no substring/fuzzy/parameter-size matching.
# These are metadata hints, not equivalence, availability or coverage evidence.
CATEGORY_HINTS = {
    "language": "hive:cap:C01", "language-micro": "hive:cap:C01",
    "coding": "hive:cap:C03",
    "routing": "hive:cap:C04", "classification": "hive:cap:C05",
    "embedding": "hive:cap:C06", "reranking": "hive:cap:C07",
    "extraction": "hive:cap:C08", "summarization": "hive:cap:C10",
    "translation": "hive:cap:C11", "vision-detection": "hive:cap:C12",
    "vision-classification": "hive:cap:C13", "segmentation": "hive:cap:C14",
    "vision-depth": "hive:cap:C15", "ocr": "hive:cap:C20",
    "speech-asr": "hive:cap:C23", "speech-tts": "hive:cap:C24",
}
LIMITATIONS = [
    "Readiness is UNKNOWN; no catalog, fixture, link or snapshot qualifies a broad capability.",
    "Inventory is a supplied historical public snapshot, not live verification; namespaces never join on short IDs.",
    "Owner-supplied links are explicit reported associations; their authority is not authenticated here.",
    "Catalog category hints are descriptive metadata only; installation and model eligibility remain unobserved/ineligible.",
    "Registry snapshots are UNVERIFIED reported bookkeeping; missing snapshots mean unknown, not zero revocations.",
    "Legacy registry queries insert a Store UUID and recheck implementation files; no Store or global authority files are read here.",
    "No scans, network, inference, verifier execution, activation, acquisition or retirement are performed.",
]


class CoverageError(ValueError):
    """Unsafe, malformed or unsupported reconciliation input."""


def _need(ok, reason):
    if not ok:
        raise CoverageError(reason)


def _obj(value, fields):
    _need(isinstance(value, dict) and set(value) == set(fields), "invalid coverage input fields")


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _bounded(value):
    # Also bounds direct Python API input, not just files. Never stringify an
    # arbitrary object's repr or copy opaque caller values to public output.
    def walk(v, depth=0):
        _need(depth <= 48, "coverage input nesting limit")
        if isinstance(v, dict):
            _need(all(type(k) is str for k in v), "invalid JSON key")
            for child in v.values():
                walk(child, depth + 1)
        elif isinstance(v, list):
            for child in v:
                walk(child, depth + 1)
        else:
            _need(v is None or type(v) in (str, bool, int, float), "non-JSON coverage input")
    try:
        walk(value)
        raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (RecursionError, ValueError, OverflowError) as exc:
        raise CoverageError("invalid bounded coverage JSON") from exc
    _need(len(raw) <= MAX_BYTES, "coverage JSON exceeds bounded input limit")
    return raw


def read_json(path):
    """Read one explicitly selected regular JSON file; refuse duplicate keys."""
    try:
        p = Path(path)
        _need(p.is_file() and not p.is_symlink(), "coverage input must be a regular file")
        with p.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        _need(len(raw) <= MAX_BYTES, "coverage JSON exceeds bounded input limit")
        def pairs(items):
            result = {}
            for k, v in items:
                _need(k not in result, "duplicate coverage JSON key")
                result[k] = v
            return result
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=pairs,
                          parse_constant=lambda _: (_ for _ in ()).throw(CoverageError("nonfinite coverage JSON")))
        _bounded(data)
        return data, _sha(raw)
    except (OSError, UnicodeError, ValueError, RecursionError) as exc:
        # Do not echo paths, input contents, parser snippets or credential values.
        raise CoverageError("invalid or unreadable bounded coverage JSON") from exc


def _day(value):
    _need(type(value) is str and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value), "invalid snapshot date")
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise CoverageError("invalid snapshot date") from exc
    return value


def _digest(value):
    _need(type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value), "invalid snapshot digest")
    return value


def _public_id(value):
    # Reuse the catalog's public path/URL sanitation, plus credential syntax.
    clean = C._public_text(value)
    if clean != value or re.search(r"(?i)(?:sk-[A-Za-z0-9]{12,}|(?:token|password|secret|api[_-]?key)[=:])", value):
        return "redacted:sha256:" + _sha(value.encode("utf-8"))
    return value


def validate_inventory(data):
    """Validate the projection's exact 48/15/12 namespace scope, no prose import."""
    _bounded(data)
    _obj(data, ("schema", "as_of", "source_inventory_sha256", "scope", "later_addenda",
                "capability_rows", "principle_rows", "objective_rows", "conditional_extensions"))
    _need(data["schema"] == "hive-public-capability-inventory-v1", "unsupported inventory schema")
    _day(data["as_of"])
    _digest(data["source_inventory_sha256"])
    groups = (("capability_rows", {x[8:] for x in INV_IDS}),
              ("principle_rows", {f"P{i:02d}" for i in range(1, 16)}),
              ("objective_rows", {f"{i:02d}" for i in range(1, 13)}),
              ("conditional_extensions", {"X12", "X14", "X15"}))
    for key, ids in groups:
        rows = data[key]
        _need(isinstance(rows, list) and len(rows) == len(ids) and
              all(isinstance(r, dict) and type(r.get("id")) is str for r in rows) and
              {r["id"] for r in rows} == ids, "incomplete or ambiguous inventory namespace")
    return {"as_of": data["as_of"], "source_inventory_sha256": data["source_inventory_sha256"],
            "counts": {key: len(data[key]) for key, _ in groups},
            "capability_refs": sorted(INV_IDS),
            "principle_refs": [f"inv:principle:P{i:02d}" for i in range(1, 16)],
            "objective_refs": [f"inv:objective:{i:02d}" for i in range(1, 13)],
            "extension_refs": ["inv:ext:X12", "inv:ext:X14", "inv:ext:X15"]}


def _registry_ref(value):
    _need(type(value) is str and re.fullmatch(r"registry:cap:[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", value), "invalid registry capability reference")
    _need(_public_id(value) == value, "private registry identity")
    return value


def registry_bookkeeping(snapshot=None):
    """Fold reported versions/revocations without authenticating or activating.

    Mirrors the existing registry's previous-unrevoked-version and duplicate
    semantics. A current snapshot row is not an eligible_discovered receipt.
    Provenance matching requires a complete exact triple; no fuzzy model join.
    """
    if snapshot is None:
        return {"status": "unknown", "authority": "NONE", "source_sha256": None,
                "as_of": None, "capabilities": None, "revocation_count": None,
                "duplicate_groups": None}
    raw = _bounded(snapshot)
    _obj(snapshot, ("schema", "as_of", "store_id", "capabilities", "revocations"))
    _need(snapshot["schema"] == SNAPSHOT_SCHEMA, "unsupported registry snapshot")
    _day(snapshot["as_of"])
    uid = snapshot["store_id"]
    _need(type(uid) is str and re.fullmatch(r"[a-zA-Z0-9_-]{1,96}", uid), "invalid snapshot Store identity")
    caps = snapshot["capabilities"]
    revocations = snapshot["revocations"]
    _need(isinstance(caps, list) and len(caps) <= 512 and isinstance(revocations, list) and len(revocations) <= MAX_LINKS, "snapshot row limit")
    seen, normalized = set(), {}
    for row in caps:
        _obj(row, ("cap_id", "current_version", "versions", "chain_revoked_versions"))
        cid = _registry_ref(row["cap_id"])
        _need(cid not in seen, "duplicate registry capability")
        seen.add(cid)
        versions = row["versions"]
        _need(isinstance(versions, list) and len(versions) <= 128, "snapshot version limit")
        by_version = {}
        for v in versions:
            _obj(v, ("version", "statement_sha256", "impl_sha256", "contract_sha256", "provenance"))
            n = v["version"]
            _need(type(n) is int and 1 <= n <= 1000000 and n not in by_version, "invalid or duplicate registry version")
            for key in ("statement_sha256", "impl_sha256", "contract_sha256"):
                _digest(v[key])
            provenance = v["provenance"]
            if provenance is not None:
                _obj(provenance, ("repo", "revision", "tree_sha256"))
                _need(all(type(provenance[k]) is str and 0 < len(provenance[k]) <= 512 for k in provenance), "incomplete registry provenance")
                _digest(provenance["tree_sha256"])
            by_version[n] = v
        cur = row["current_version"]
        _need(cur is None or type(cur) is int and cur in by_version, "unknown current registry version")
        revoked = row["chain_revoked_versions"]
        _need(isinstance(revoked, list) and all(type(n) is int and n in by_version for n in revoked) and len(set(revoked)) == len(revoked), "unknown or duplicate chain revocation")
        normalized[cid] = (by_version, set(revoked), cur)
    seen_revocations = set()
    for r in revocations:
        _obj(r, ("cap_id", "version", "scope", "store_id", "statement_sha256", "impl_sha256"))
        _need(type(r["cap_id"]) is str and r["cap_id"] in normalized and type(r["version"]) is int and r["version"] > 0, "unknown revocation target")
        _need(r["scope"] in ("global", "store"), "unknown revocation scope")
        _need(r["store_id"] is None if r["scope"] == "global" else type(r["store_id"]) is str and bool(re.fullmatch(r"[A-Za-z0-9_-]{1,96}", r["store_id"])), "invalid revocation Store scope")
        for key in ("statement_sha256", "impl_sha256"):
            if r[key] is not None:
                _digest(r[key])
        token = json.dumps(r, sort_keys=True)
        _need(token not in seen_revocations, "duplicate registry revocation")
        seen_revocations.add(token)
    result, current = [], []
    for cid, (versions, revoked, cur) in sorted(normalized.items()):
        for r in revocations:
            if r["cap_id"] != cid:
                continue
            applies = r["scope"] == "global" or r["store_id"] == uid
            if applies:
                revoked.add(r["version"])
                if r["impl_sha256"] is not None:
                    revoked.update(n for n, v in versions.items() if v["impl_sha256"] == r["impl_sha256"])
            if r["scope"] == "store" and r["statement_sha256"] is not None:
                revoked.update(n for n, v in versions.items() if v["statement_sha256"] == r["statement_sha256"])
        active = None if cur in revoked else cur
        earlier = [n for n in versions if n not in revoked and (active is None or n < active)]
        result.append({"cap_id": cid, "reported_current_version": cur, "reported_unrevoked_current_version": active,
                       "reported_revoked_versions": sorted(revoked),
                       "reported_rollback_candidate": max(earlier) if earlier else None,
                       "authority": "UNVERIFIED", "eligible": False})
        if active is not None:
            current.append((cid, versions[active]))
    duplicates = []
    for i, (cid, v) in enumerate(current):
        for other, w in current[:i]:
            match = "contract_sha256" if v["contract_sha256"] == w["contract_sha256"] else "provenance" if v["provenance"] is not None and v["provenance"] == w["provenance"] else None
            if match:
                duplicates.append({"cap_ids": [other, cid], "match": match, "authority": "UNVERIFIED"})
    return {"status": "supplied_snapshot", "authority": "UNVERIFIED", "source_sha256": _sha(raw),
            "as_of": snapshot["as_of"], "capabilities": result,
            "revocation_count": len(revocations), "duplicate_groups": duplicates}


def validate_links(data, *, inventory_present, model_ids, registry_ids):
    _bounded(data)
    _obj(data, ("schema", "authority_ref", "inventory_links", "catalog_links", "registry_links"))
    _need(data["schema"] == MAPPING_SCHEMA, "unsupported coverage links")
    _need(type(data["authority_ref"]) is str and re.fullmatch(r"note:[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", data["authority_ref"]), "invalid association authority reference")
    _need(_public_id(data["authority_ref"]) == data["authority_ref"], "private association authority reference")
    for group, source, target, sources, targets in (
        ("inventory_links", "source", "target", INV_IDS if inventory_present else set(), CAP_IDS | SYS_IDS),
        ("catalog_links", "model_id", "target", model_ids, CAP_IDS | SYS_IDS),
        ("registry_links", "model_id", "cap_id", model_ids, registry_ids),
    ):
        rows = data[group]
        _need(isinstance(rows, list) and len(rows) <= MAX_LINKS, "coverage link limit")
        seen = set()
        for row in rows:
            _obj(row, (source, target))
            _need(type(row[source]) is str and type(row[target]) is str and row[source] in sources and row[target] in targets, "unknown or malformed coverage link namespace/target")
            # Conservative single-target links prevent ambiguous source mappings.
            _need(row[source] not in seen, "duplicate or ambiguous coverage link")
            seen.add(row[source])
    return copy.deepcopy(data)


def _fixtures(tools):
    result = []
    for tool in tools:
        data, sha = read_json(config_path("pantheon-fixtures", tool["tool_id"] + ".json"))
        _need(isinstance(data, dict) and data.get("schema") == "hive-pantheon-fixture-v1" and
              data.get("synthetic") is True and data.get("tool_id") == tool["tool_id"] and
              data.get("capability") == tool["capability"] and isinstance(data.get("cases"), list) and
              len(data["cases"]) <= 256, "invalid packaged public fixture")
        result.append({"tool_id": tool["tool_id"], "capability": tool["capability"],
                       "source_sha256": sha, "scope": data["scope"], "case_count": len(data["cases"]),
                       "regime": "public_synthetic_development", "executed": False,
                       "qualification": "UNKNOWN"})
    return result


def reconcile(*, inventory=None, links=None, registry_snapshot=None, catalog=None,
              inventory_sha256=None):
    """Return detached public coverage; performs only bounded explicit/config reads.

    ``inventory_sha256`` optionally binds a file's exact bytes; API-only inputs
    otherwise receive a canonical-JSON digest. No default historical file path
    or implicit global --store is consulted.
    """
    caps = PC.load_capabilities()
    tools = copy.deepcopy(O.list_tools())
    verifiers = V.list_verifiers()
    fixtures = _fixtures(tools)
    if catalog is None:
        catalog, catalog_sha = read_json(config_path("pantheon-model-catalog.json"))
    else:
        catalog_sha = _sha(_bounded(catalog))
    catalog = C.validate_catalog(catalog)
    # Reuse sanitized catalog projection; output only identity/closed statuses,
    # never free-form source assertions, URLs, local provenance or raw prose.
    public = C._public_catalog(catalog)
    inv = validate_inventory(inventory) if inventory is not None else None
    registry = registry_bookkeeping(registry_snapshot)
    registry_ids = {r["cap_id"] for r in registry["capabilities"] or []}
    mapping = validate_links(links, inventory_present=inv is not None,
                             model_ids={m["model_id"] for m in catalog["models"]},
                             registry_ids=registry_ids) if links is not None else None
    il = {r["source"]: r["target"] for r in mapping["inventory_links"]} if mapping else {}
    cl = {r["model_id"]: r["target"] for r in mapping["catalog_links"]} if mapping else {}
    rl = {r["model_id"]: r["cap_id"] for r in mapping["registry_links"]} if mapping else {}
    candidates = []
    for m, sanitized in zip(catalog["models"], public["models"]):
        hint = CATEGORY_HINTS.get(m.get("category"))
        public_id = _public_id(m["model_id"])
        if sanitized["model_id"] != m["model_id"]:
            public_id = "redacted:sha256:" + _sha(m["model_id"].encode("utf-8"))
        candidates.append({"model_id": public_id,
                           "category": _public_id(sanitized["category"]) if sanitized.get("category") is not None else None,
                           "metadata_hint_target": hint, "hint_scope": "descriptive_metadata_only",
                           "explicit_target": cl.get(m["model_id"]),
                           "registry_cap_id": rl.get(m["model_id"]),
                           "registry_association": "reported_link" if m["model_id"] in rl else "not_reconciled",
                           "category_association": "HINT_ONLY" if hint else "UNMAPPED",
                           "conflicted": m["conflicted"], "installation": "not_observed",
                           "license_verified": False, "runtime_verified": False,
                           "qualification": "UNKNOWN", **{k: v for k, v in C.evaluate_fit(m).items() if k != "model_id"}})
    rows = []
    for seed in caps["capabilities"] + caps["system_areas"]:
        tid = seed["id"]
        associated = [t for t in tools if t["capability"] == tid]
        # Generic JSON properties apply only through a known JSON operator
        # output, not automatically to every capability with a JSON-like schema.
        scoped = [{"id": v["id"], "status": v["status"], "method": v["method"],
                   "supported_scope": v["supported_scope"], "allowed_promotion_scope": v["allowed_promotion_scope"],
                   "calibration": v["calibration"], "applies_to": [t["tool_id"] for t in associated],
                   "qualification": "UNKNOWN"} for v in verifiers["verifiers"]] if associated else []
        rows.append({"id": tid, "name": seed["name"], "readiness": "UNKNOWN",
                     "verifier": seed.get("verifiers", "NONE"), "registry_readiness": seed["readiness"],
                     "qualification": "UNKNOWN", "tools": associated,
                     "scoped_verifier_candidates": scoped,
                     "fixtures": [f for f in fixtures if f["capability"] == tid],
                     "inventory_refs": [ref for ref, target in sorted(il.items()) if target == tid],
                     "inventory_association": "REPORTED_LINK" if tid in il.values() else "UNMAPPED" if inv else "UNKNOWN",
                     "catalog_hint_model_ids": [m["model_id"] for m in candidates if m["metadata_hint_target"] == tid],
                     "catalog_explicit_model_ids": [m["model_id"] for m in candidates if m["explicit_target"] == tid],
                     "unresolved": ["broad_capability_qualification_unmeasured"] +
                         ([] if tid in il.values() else ["inventory_association_not_supplied"]) +
                         ([] if associated else ["no_deterministic_operator_registration"])})
    inv_result = {"status": "not_supplied", "sha256": None, "as_of": None, "counts": None, "rows": None}
    if inv is not None:
        digest = _digest(inventory_sha256) if inventory_sha256 is not None else _sha(_bounded(inventory))
        inv_result = {"status": "supplied_historical_public", "sha256": digest,
                      **{k: v for k, v in inv.items() if k != "capability_refs"},
                      "rows": [{"id": ref, "target": il.get(ref), "association": "REPORTED_LINK" if ref in il else "UNMAPPED"}
                               for ref in inv["capability_refs"]]}
    return {"schema": SCHEMA, "generated_by": "hive.pantheon_coverage", "authority": "NONE",
            "coverage_rows": rows, "catalog": {"sha256": catalog_sha, "candidate_count": len(candidates),
                "conflict_count": len(catalog["conflicts"]), "candidates": candidates,
                "installation_observed_count": None, "eligible_count": 0,
                "unmapped_category_count": sum(m["category_association"] == "UNMAPPED" for m in candidates)},
            "inventory": inv_result, "registry": registry,
            "links": {"status": "supplied_unverified" if mapping else "not_supplied",
                      "authority_ref": mapping["authority_ref"] if mapping else None,
                      "sha256": _sha(_bounded(mapping)) if mapping else None},
            "verifier_registry_sha256": verifiers["registry_sha256"], "limitations": list(LIMITATIONS)}


def add_arguments(parser):
    parser.add_argument("--inventory", help="explicit historical public inventory JSON")
    parser.add_argument("--mapping", help="strict owner-supplied qualified association JSON")
    parser.add_argument("--registry-snapshot", help="explicit UNVERIFIED registry bookkeeping JSON; no Store access")
    return parser


def cli(args):
    inventory, sha = read_json(args.inventory) if args.inventory else (None, None)
    return reconcile(inventory=inventory, inventory_sha256=sha,
                     links=read_json(args.mapping)[0] if args.mapping else None,
                     registry_snapshot=read_json(args.registry_snapshot)[0] if args.registry_snapshot else None)


def main(argv=None):
    parser = add_arguments(argparse.ArgumentParser(description=__doc__))
    try:
        print(json.dumps(cli(parser.parse_args(argv)), indent=2, sort_keys=True, allow_nan=False))
        return 0
    except (ValueError, OSError, KeyError) as exc:
        import sys
        print(json.dumps({"error": type(exc).__name__, "reason": "coverage reconciliation refused"}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
