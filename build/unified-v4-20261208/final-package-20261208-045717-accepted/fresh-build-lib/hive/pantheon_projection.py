"""Sanitized v4 public projection. Query only; no Store, runtime or network access.

The explicit root is an operator-trusted *published* tree, not an arbitrary
runtime directory. Hashes prove integrity within that trust boundary, not an
issuer's identity. A status query supplies publication pointers, never authority.
Only claims in hash-bound public projection receipts can classify a row.
"""
from __future__ import annotations

import copy
from datetime import date
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import tempfile

from .pantheon_contracts import MARKERS, READINESS, load_capabilities
from .slot_registry import load_registry

SCHEMA = "hive-public-projection-v1"
SPEC = "HIVE_Pantheon_Unified_Spec_v4_2026-12-08"
QUERY_SCHEMA = "hive-public-projection-query-v1"
RECEIPT_SCHEMA = "hive-public-projection-receipt-v1"
PROFILES = tuple("profile." + p for p in ("client_only", "cpu", "gpu_small", "gpu_large", "unified", "federated"))
DEVICE_ROLES = tuple("device.role." + p for p in ("client", "worker", "coordinator"))
DEVICE_CHILDREN = tuple(f"hive:rtx:RT-X{i:02d}" for i in range(1, 8))
DISPOSITIONS = ("implemented_verified", "partial", "planned", "blocked", "unknown")
LIMITATIONS = ("PUBLISHED_SNAPSHOT_NOT_LIVE_VERIFICATION", "UNMEASURED_VALUES_UNKNOWN",
              "LEARNING_COMPARISON_NOT_OVERALL_READINESS", "PUBLICATION_HASHES_NOT_ISSUER_SIGNATURES")
_HEX = re.compile(r"[0-9a-f]{64}\Z")
_MAX_BYTES = 4 * 1024 * 1024
_FORBIDDEN = {"private", "evaluator", "evaluators", "holdout", "holdouts", "credentials", "secrets", "memory", "memories", ".env", ".hive"}


class ProjectionError(ValueError):
    """Unsafe, unresolved or malformed projection input."""


def _need(condition, message):
    if not condition:
        raise ProjectionError(message)


def _object(value, keys, required=None):
    _need(isinstance(value, dict) and all(isinstance(k, str) for k in value), "expected object")
    _need(set(value) <= set(keys) and set(keys if required is None else required) <= set(value), "unexpected or missing fields")


def _digest(value):
    _need(isinstance(value, str) and _HEX.fullmatch(value), "invalid SHA-256")
    return value


def _date(value):
    _need(isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value), "invalid public date")
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise ProjectionError("invalid public date") from exc
    return value


def _relative(value):
    _need(isinstance(value, str) and len(value) < 240 and re.fullmatch(r"[A-Za-z0-9_./-]+", value), "invalid public relative path")
    p = PurePosixPath(value)
    _need(not p.is_absolute() and value == p.as_posix() and all(x not in (".", "..") for x in value.split("/")), "unsafe public path")
    _need(not any(x.casefold() in _FORBIDDEN or x.startswith(".") or
                  re.search(r"private|evaluator|holdout|credential|secret|memor(?:y|ies)|canonical.store", x, re.IGNORECASE)
                  for x in p.parts), "private public path")
    _need(p.parts[0] in ("implementation", "updates", "CURRENT_STATUS.json", "CURRENT_RELEASE.json"), "path outside public allowlist")
    return p


def _root(value):
    p = Path(value).absolute()
    # Reject reparse points, including Windows junctions, at EVERY ancestor.
    for item in reversed((p, *p.parents)):
        try:
            s = item.lstat()
        except OSError as exc:
            raise ProjectionError("public root unavailable") from exc
        _need(not stat.S_ISLNK(s.st_mode) and not (getattr(s, "st_file_attributes", 0) & 0x400), "linked public root")
    _need(p.is_dir(), "public root must be a directory")
    return p


def _read(root, relative, expected=None):
    p = root
    for part in _relative(relative).parts:
        p = p / part
        try:
            s = p.lstat()
        except OSError as exc:
            raise ProjectionError("public evidence missing") from exc
        _need(not stat.S_ISLNK(s.st_mode) and not (getattr(s, "st_file_attributes", 0) & 0x400), "linked public evidence")
    _need(p.resolve().is_relative_to(root.resolve()) and p.is_file(), "public evidence escapes root")
    _need(p.stat().st_size <= _MAX_BYTES, "public evidence too large")
    raw = p.read_bytes()
    if expected is not None:
        _need(hashlib.sha256(raw).hexdigest() == _digest(expected), "public evidence hash mismatch")
    return raw


def _json(raw):
    def pairs(items):
        d = {}
        for key, value in items:
            _need(key not in d, "duplicate JSON field")
            d[key] = value
        return d
    try:
        return json.loads(raw, object_pairs_hook=pairs,
                          parse_constant=lambda _: (_ for _ in ()).throw(ProjectionError("nonfinite JSON")))
    except (ValueError, UnicodeError) as exc:
        raise ProjectionError("invalid public JSON") from exc


def _publication(root, evidence):
    _object(evidence, ("note_id", "manifest", "sha256"))
    note = evidence["note_id"]
    _need(isinstance(note, str) and re.fullmatch(r"note:[A-Za-z0-9][A-Za-z0-9._-]{0,79}", note), "invalid published note ID")
    manifest = evidence["manifest"]
    _need(isinstance(manifest, str) and re.fullmatch(r"implementation/[A-Za-z0-9_-]+-publication\.json", manifest), "invalid publication path")
    # A caller cannot turn a new local manifest into a published receipt merely
    # by hashing it. Existing publication pointers select the admissible set.
    def pointers(value):
        if isinstance(value, dict):
            for key, child in value.items():
                if key == "publication_manifest" and isinstance(child, str):
                    yield child
                else:
                    yield from pointers(child)
        elif isinstance(value, list):
            for child in value:
                yield from pointers(child)
    published = set()
    for pointer_file in ("CURRENT_STATUS.json", "CURRENT_RELEASE.json"):
        published.update(pointers(_json(_read(root, pointer_file))))
    _need(manifest in published, "manifest is not selected by public publication pointers")
    m = _json(_read(root, manifest, _digest(evidence["sha256"])))
    _need(isinstance(m, dict) and m.get("schema") == "hive-publication-v1" and isinstance(m.get("files"), dict), "invalid publication manifest")
    _date(m.get("as_of"))
    index = _json(_read(root, "updates/index.json"))
    entries = index.get("entries", []) if isinstance(index, dict) else []
    matches = [n for n in entries if isinstance(n, dict) and n.get("id") == note[5:]]
    _need(len(matches) == 1, "published note reference missing or ambiguous")
    n = matches[0]
    _need(isinstance(n.get("path"), str) and n["path"].startswith("updates/"), "invalid published note path")
    pin = m["files"].get(n["path"])
    _need(isinstance(pin, dict) and pin.get("sha256") == n.get("sha256"), "note not bound by publication")
    _read(root, n["path"], _digest(pin.get("sha256")))
    return m


def _inventory(root, ref=None):
    # The current pointer selects a published snapshot; it is not live evidence.
    status = _json(_read(root, "CURRENT_STATUS.json"))
    _need(isinstance(status, dict), "invalid public status pointer")
    checkpoint = status.get("latest_engineering_checkpoint", {})
    _need(isinstance(checkpoint, dict), "invalid public checkpoint pointer")
    manifest = checkpoint.get("publication_manifest")
    _need(isinstance(manifest, str), "inventory publication pointer missing")
    raw = _read(root, manifest)
    evidence = {"note_id": "note:" + str(checkpoint.get("note_id", "")), "manifest": manifest,
                "sha256": hashlib.sha256(raw).hexdigest()}
    m = _publication(root, evidence)
    candidates = [p for p in m["files"] if isinstance(p, str) and p.endswith("/capability-inventory.json")]
    _need(len(candidates) == 1, "inventory publication missing or ambiguous")
    path = candidates[0]
    _need(isinstance(m["files"][path], dict), "invalid inventory publication pin")
    selected = {"path": path, "sha256": _digest(m["files"][path].get("sha256"))}
    _need(ref is None or ref == selected, "inventory reference does not match publication")
    inv = _json(_read(root, path, selected["sha256"]))
    _need(isinstance(inv, dict), "invalid inventory object")
    expected = {f"{chr(65 + i // 8)}{i + 1:02d}" for i in range(48)}
    _need(inv.get("schema") == "hive-public-capability-inventory-v1" and
          {r.get("id") for r in inv.get("capability_rows", [])} == expected and
          len(inv["capability_rows"]) == 48 and len(inv.get("principle_rows", [])) == 15 and
          len(inv.get("objective_rows", [])) == 12, "invalid published inventory scope")
    return selected


def _registry():
    reg, caps = load_registry(), load_capabilities()
    def slots(kind):
        rows = []
        for s in reg.of_kind(kind):
            r = {"id": s.canonical, "key": s.key, "plain_name": s.plain_name, "job": s.job}
            if kind == "position":
                r.update(advanced=not s.core, lock=s.lock)
            if kind == "place":
                r["required"] = s.required
            rows.append(r)
        return rows
    return {"slots_version": reg.version, "positions": slots("position"), "places": slots("place"),
            "domains": slots("domain"),
            "capabilities": [{"id": r["id"], "name": r["name"]} for r in caps["capabilities"]],
            "system_areas": [{"id": r["id"], "name": r["name"]} for r in caps["system_areas"]],
            "recipe_templates": [{"id": r["id"], "name": r["name"],
                                   "topology_class": r["topologies"][0] if len(r.get("topologies", [])) == 1 else None}
                                  for r in caps["templates"]],
            "editions": [{"id": eid, "max_level": ceiling} for eid, ceiling in reg.editions.items()]}


def _empty_status(registry):
    def row(rid, key="readiness", value="UNKNOWN", measured=False):
        r = {"id": rid, key: value, "scope": None, "as_of": None, "evidence": []}
        if measured:
            r.update(verifier="NONE", tested=None, held_out=None)
        return r
    result = {group: [row(r["id"], measured=True) for r in registry[group]]
              for group in ("capabilities", "system_areas", "recipe_templates")}
    result["milestones"] = [row(f"hive:ms:MS{i}", "state") for i in range(1, 5)]
    result["gaps"] = [row(f"hive:gap:N{i:02d}", "disposition", "unknown") for i in range(1, 7)]
    result["profiles"] = [{"id": p, "edition_panels": [
        {"edition": e["id"], "state": "UNKNOWN", "scope": None, "as_of": None, "evidence": []}
        for e in registry["editions"]]} for p in PROFILES]
    result["device_roles"] = [row(p, "state") for p in (*DEVICE_ROLES, *DEVICE_CHILDREN)]
    return result


def _scope(scope):
    _object(scope, ("kind", "regime", "profile", "edition"), ("kind", "regime"))
    _need(scope["kind"] in ("engineering", "smoke", "trial", "qualification", "build", "profile", "device"), "invalid public scope kind")
    _need(scope["regime"] in ("synthetic", "public_fixture", "historical_public", "measured_public"), "invalid public scope regime")
    _need(scope.get("profile") in (None, *PROFILES) and scope.get("edition") in (None, "edition.butler", "edition.genie", "edition.pantheon"), "invalid public scope ID")


def _validate_row(row, section, allowed_ids, *, panel=False):
    measured = section in ("capabilities", "system_areas", "recipe_templates")
    key = "readiness" if measured else "disposition" if section == "gaps" else "state"
    idkey = "edition" if panel else "id"
    fields = (idkey, key, "scope", "as_of", "evidence") + (("verifier", "tested", "held_out") if measured else ())
    _object(row, fields)
    _need(isinstance(row[idkey], str) and row[idkey] in allowed_ids, "unknown projection row ID")
    values = DISPOSITIONS if section == "gaps" else READINESS
    _need(isinstance(row[key], str) and row[key] in values, "invalid projection status enum")
    unknown = row[key] == ("unknown" if section == "gaps" else "UNKNOWN")
    _need(isinstance(row["evidence"], list) and len(row["evidence"]) <= 32, "invalid row evidence")
    if measured:
        _need(row["verifier"] == "NONE" or (isinstance(row["verifier"], str) and re.fullmatch(r"hive:verifier:[a-z][a-z0-9_-]{0,63}@v[1-9][0-9]*", row["verifier"])), "invalid public verifier")
        for k in ("tested", "held_out"):
            _need(row[k] is None or type(row[k]) is int and row[k] >= 0, "invalid measured count")
    if unknown:
        _need(row["scope"] is None and row["as_of"] is None and row["evidence"] == [], "UNKNOWN has no measured receipt")
        if measured:
            _need(row["tested"] is None and row["held_out"] is None and row["verifier"] == "NONE", "unmeasured values must be null")
    else:
        _scope(row["scope"])
        _date(row["as_of"])
        _need(bool(row["evidence"]), "measured status requires evidence")
    return unknown


def _claims(root, evidence):
    manifest = _publication(root, evidence)
    result = []
    for path, pin in manifest["files"].items():
        if not isinstance(path, str) or not path.endswith(".public-projection-receipt.json"):
            continue
        _need(isinstance(pin, dict), "invalid public receipt pin")
        receipt = _json(_read(root, path, _digest(pin.get("sha256"))))
        _object(receipt, ("schema", "note_id", "claims"))
        _need(receipt["schema"] == RECEIPT_SCHEMA and isinstance(receipt["note_id"], str), "public receipt binding mismatch")
        # A release may contain receipts for several separately indexed notes.
        if receipt["note_id"] != evidence["note_id"]:
            continue
        _need(isinstance(receipt["claims"], list) and len(receipt["claims"]) <= 1024, "invalid public claims")
        for claim in receipt["claims"]:
            _object(claim, ("section", "row", "profile"), ("section", "row"))
            _need(isinstance(claim["section"], str), "invalid public claim section")
            result.append(claim)
    return result, manifest["as_of"]


def _all_rows(status):
    for section, rows in status.items():
        if section == "profiles":
            for profile in rows:
                for panel in profile["edition_panels"]:
                    yield section, panel, profile["id"]
        else:
            for row in rows:
                yield section, row, None


def validate_projection(projection, public_evidence_root):
    """Validate shape, current registry equality and every public evidence claim.

    Returns a detached validated dict. Does not read runtime stores or write files.
    """
    root = _root(public_evidence_root)
    p = projection
    _object(p, ("schema", "as_of", "generated_by", "source_head", "spec", "inventory_ref", "enums", "registry", "status", "limitations"))
    _need(p["schema"] == SCHEMA and p["spec"] == SPEC and p["generated_by"] == "hive.pantheon_projection", "invalid projection identity")
    _date(p["as_of"])
    _need(p["source_head"] is None or isinstance(p["source_head"], str) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", p["source_head"]), "invalid source head")
    _need(p["enums"] == {"markers": list(MARKERS), "readiness": list(READINESS)}, "projection enums differ from registry")
    _need(p["registry"] == _registry(), "projection registry differs from authoritative config")
    _need(p["limitations"] == list(LIMITATIONS), "invalid public limitations")
    _inventory(root, p["inventory_ref"])
    expected = _empty_status(p["registry"])
    _object(p["status"], expected)
    for section, seed_rows in expected.items():
        rows = p["status"][section]
        _need(isinstance(rows, list) and len(rows) <= 2048, "invalid status row collection")
        ids = {r["id"] for r in seed_rows}
        _need(all(isinstance(r, dict) and isinstance(r.get("id"), str) for r in rows), "invalid status row")
        _need({r["id"] for r in rows} == ids, "incomplete status row coverage")
        if section == "profiles":
            _need(len(rows) == len(ids), "duplicate public profile")
            editions = {e["id"] for e in p["registry"]["editions"]}
            for profile in rows:
                _object(profile, ("id", "edition_panels"))
                panels = profile["edition_panels"]
                _need(isinstance(panels, list) and all(isinstance(r, dict) for r in panels) and {r.get("edition") for r in panels} == editions, "incomplete edition panels")
                for row in panels:
                    _validate_row(row, section, editions, panel=True)
        else:
            for row in rows:
                _validate_row(row, section, ids)
    cache = {}
    for section, row, profile in _all_rows(p["status"]):
        for evidence in row["evidence"]:
            _object(evidence, ("note_id", "manifest", "sha256"))
            token = json.dumps(evidence, sort_keys=True)
            if token not in cache:
                cache[token] = _claims(root, evidence)
            claims, publication_date = cache[token]
            _need(row["as_of"] <= publication_date <= p["as_of"], "claim date outside publication scope")
            bare = {k: v for k, v in row.items() if k != "evidence"}
            _need(any(c["section"] == section and c.get("profile") == profile and c["row"] == bare for c in claims), "status is not an authenticated scoped public claim")
    # Validation must not permit a caller to remove a rejected/revoked outcome
    # while retaining another row backed by the same public publication.
    emitted = list(_all_rows(p["status"]))
    for token, (claims, _) in cache.items():
        for claim in claims:
            _need(any(section == claim["section"] and profile == claim.get("profile") and
                      {k: v for k, v in row.items() if k != "evidence"} == claim["row"] and
                      any(json.dumps(e, sort_keys=True) == token for e in row["evidence"])
                      for section, row, profile in emitted), "scoped publication outcome omitted")
    return copy.deepcopy(p)


def build_projection(public_evidence_root, *, inventory_ref=None, status_source=None, as_of=None, source_head=None):
    """Build from config and an optional zero-argument query-only status source.

    Query shape: {schema: hive-public-projection-query-v1, evidence: [pointers]}.
    Readiness dicts and the one-comparison learning status are never authority.
    A receipt artifact named *.public-projection-receipt.json must be SHA-pinned
    in a publication manifest and bind the published note and exact scoped rows.
    """
    root = _root(public_evidence_root)
    reg = _registry()
    p = {"schema": SCHEMA, "as_of": as_of or date.today().isoformat(), "generated_by": "hive.pantheon_projection",
         "source_head": source_head, "spec": SPEC, "inventory_ref": _inventory(root, inventory_ref),
         "enums": {"markers": list(MARKERS), "readiness": list(READINESS)}, "registry": reg,
         "status": _empty_status(reg), "limitations": list(LIMITATIONS)}
    if status_source is not None:
        _need(callable(status_source), "status source must be a query callable, never a readiness dict")
        query = status_source()
        _need(isinstance(query, dict), "status query must return object")
        if query.get("schema") == QUERY_SCHEMA:
            _object(query, ("schema", "evidence"))
            _need(isinstance(query["evidence"], list) and len(query["evidence"]) <= 64, "invalid query evidence")
            for evidence in query["evidence"]:
                claims, _ = _claims(root, evidence)
                for claim in claims:
                    section = claim["section"]
                    _need(section in p["status"], "unknown public claim section")
                    r = copy.deepcopy(claim["row"])
                    _need(isinstance(r, dict) and "evidence" not in r, "invalid public claim row")
                    r["evidence"] = [copy.deepcopy(evidence)]
                    if section == "profiles":
                        _need(claim.get("profile") in PROFILES, "unknown public profile")
                        target = next(x["edition_panels"] for x in p["status"][section] if x["id"] == claim["profile"])
                        idkey = "edition"
                    else:
                        _need("profile" not in claim, "unexpected profile binding")
                        target = p["status"][section]
                        idkey = "id"
                    allowed = {x[idkey] for x in target}
                    _need(not _validate_row(r, section, allowed, panel=section == "profiles"), "receipt cannot classify UNKNOWN")
                    # Preserve every scoped outcome, including failures/revocations.
                    target[:] = [x for x in target if not (x[idkey] == r[idkey] and not x["evidence"])]
                    if r not in target:
                        target.append(r)
        # All other query schemas are intentionally ignored, with a stable public
        # limitation. No local strings, IDs, paths or per-case fields are copied.
    return validate_projection(p, root)


def export_projection(path, public_evidence_root, **kwargs):
    """Validate completely, then atomically replace only the explicit destination.

    Never writes a website/publication manifest automatically. Caller owns target
    selection and the existing release flow. Returns the detached projection.
    """
    target = Path(path)
    _need(target.parent.is_dir() and not target.is_symlink(), "invalid export target")
    p = build_projection(public_evidence_root, **kwargs)
    raw = (json.dumps(p, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    # An export must not replace any input from the explicitly read-only root.
    _need(not target.resolve().is_relative_to(_root(public_evidence_root).resolve()), "export destination overlaps evidence root")
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".projection-", suffix=".tmp", delete=False) as stream:
            tmp = Path(stream.name)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, target)
    finally:
        if tmp is not None and tmp.exists():
            tmp.unlink()
    return p
