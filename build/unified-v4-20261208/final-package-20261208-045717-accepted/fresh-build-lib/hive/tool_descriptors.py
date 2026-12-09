"""Pure, deterministic tool descriptors for HIVE work orders (Prompt07).

snapshot -> project -> expand -> assert_current. No Store, launch, network or
file access; inputs are never mutated and every output is an independent copy.
The helper never decides authorization: callers pass authorized ids and this
module only refuses selections outside them. Actual dispatch must reload the
authorized registry and built-in specs freshly and call assert_current again.

Legacy tools have no parameter schema. Descriptors say so explicitly; no remote
MCP schema is negotiated or invented.
"""
from __future__ import annotations

import hashlib
import json

SNAPSHOT_SCHEMA = "hive-tool-descriptors-v1"
PROJECTION_SCHEMA = "hive-tool-projection-v1"
DEFAULT_TIMEOUT_S = 60  # matches work_orders: spec.get("timeout_s", 60)
PARAMETERS = {"status": "unavailable", "contract": "legacy-packet-v1", "schema": None,
              "note": "legacy tool: free-form args object (<=2048 UTF-8 bytes) in the HIVE packet; no parameter schema, no live MCP negotiation"}


class DescriptorStale(ValueError):
    """A selected descriptor or projection no longer matches the current snapshot."""


def canonical(x):
    try:
        return json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as e:
        raise ValueError("value is not canonical JSON: " + str(e)) from e


def sha256(x):
    return hashlib.sha256(canonical(x).encode("utf-8")).hexdigest()


def _copy(x):
    return json.loads(canonical(x))


def _ids(ids, what):
    if isinstance(ids, (str, bytes)) or ids is None:
        raise ValueError(what + " must be a collection of tool ids")
    out = set(ids)
    if not all(isinstance(i, str) and i for i in out):
        raise ValueError(what + " must contain non-empty string ids")
    return out


def _descriptor(tid, spec, source, pins, shared_pins):
    spec = _copy(spec)
    if not isinstance(spec, dict) or not isinstance(spec.get("actions"), dict) or not spec["actions"]:
        raise ValueError("tool %s needs a spec with actions" % tid)
    argvs = [a for a in [*spec["actions"].values(), spec.get("verify")] if a]
    used = {x for argv in argvs for x in argv if isinstance(x, str)}
    source_pins = {**shared_pins, **{p: d for p, d in pins.items() if p in used}}
    repeat_safe = bool(spec.get("repeat_safe"))
    body = {
        "id": tid, "source": source, "spec": spec, "file": spec.get("file"), "expectations": spec.get("expect"),
        "actions": spec["actions"], "verify": spec.get("verify"),
        "timeout_s": spec.get("timeout_s", DEFAULT_TIMEOUT_S), "repeat_safe": repeat_safe,
        "can_revise": bool(spec.get("can_revise")),
        # work_orders: only registry tools can be persistent bodies; default is "not repeat_safe".
        "persistent_body": source == "registry" and bool(spec.get("persistent_body", not repeat_safe)),
        "source_pins": dict(sorted(source_pins.items())), "parameters": dict(PARAMETERS),
    }
    body["semantics_sha256"] = sha256({k: v for k, v in body.items() if k != "id"})
    body["descriptor_sha256"] = sha256(body)
    return body


def _self_hash(d):
    return sha256({k: v for k, v in d.items() if k != "descriptor_sha256"})


def _revision(tools):
    return sha256({"schema": SNAPSHOT_SCHEMA, "tools": {k: v["descriptor_sha256"] for k, v in sorted(tools.items())}})


def snapshot(registry, builtin_specs, builtin_pins=None):
    """registry: work_orders-style {"capabilities","pins",...} (None = empty); builtin_specs: {id: spec};
    builtin_pins: optional {id: {implementation_path: sha256}} naming the code that actually executes/verifies a built-in
    (e.g. hive.goal -> goal_runner.py + work_orders.py). The caller re-hashes those files; this module stays pure."""
    registry = {} if registry is None else registry
    builtin_pins = {} if builtin_pins is None else builtin_pins
    if not isinstance(registry, dict) or not isinstance(builtin_specs, dict) or not isinstance(builtin_pins, dict):
        raise ValueError("registry, builtin_specs and builtin_pins must be objects")
    if set(builtin_pins) - set(builtin_specs) or not all(isinstance(v, dict) and all(isinstance(a, str) and isinstance(b, str) for a, b in v.items()) for v in builtin_pins.values()):
        raise ValueError("builtin_pins must map built-in tool ids to {path: sha256}")
    caps, pins = registry.get("capabilities", {}), registry.get("pins", {})
    if not isinstance(caps, dict) or not isinstance(pins, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in pins.items()):
        raise ValueError("registry needs capabilities and pins objects")
    if set(caps) & set(builtin_specs):
        raise ValueError("registry cannot replace a built-in tool: " + ", ".join(sorted(set(caps) & set(builtin_specs))))
    # Pins not used by any tool's argv (e.g. the registry file) apply to every registry tool.
    claimed = {x for s in caps.values() if isinstance(s, dict) and isinstance(s.get("actions"), dict)
               for a in [*s["actions"].values(), s.get("verify")] if a for x in a if isinstance(x, str)}
    shared = {p: d for p, d in pins.items() if p not in claimed}
    tools = {}
    for tid, spec in builtin_specs.items():
        tools[tid] = _descriptor(tid, spec, "builtin", {}, dict(builtin_pins.get(tid, {})))
    for tid, spec in caps.items():
        tools[tid] = _descriptor(tid, spec, "registry", pins, shared)
    tools = dict(sorted(tools.items()))
    return {"schema": SNAPSHOT_SCHEMA, "revision": _revision(tools), "tools": tools}


def _check_snapshot(s):
    if not isinstance(s, dict) or s.get("schema") != SNAPSHOT_SCHEMA or not isinstance(s.get("tools"), dict):
        raise ValueError("not a %s snapshot" % SNAPSHOT_SCHEMA)
    for tid, d in s["tools"].items():
        if not isinstance(d, dict) or d.get("id") != tid or d.get("descriptor_sha256") != _self_hash(d):
            raise ValueError("snapshot descriptor %s fails its hash" % tid)
    if s.get("revision") != _revision(s["tools"]):
        raise ValueError("snapshot revision does not match its tools")


def _check_projection(p):
    if not isinstance(p, dict) or p.get("schema") != PROJECTION_SCHEMA:
        raise ValueError("not a %s projection" % PROJECTION_SCHEMA)
    if p.get("projection_sha256") != sha256({k: v for k, v in p.items() if k != "projection_sha256"}):
        raise ValueError("projection fails its hash")
    if sorted(p.get("descriptors", {})) != p.get("tool_ids"):
        raise ValueError("projection descriptors do not match tool_ids")
    for tid, d in p["descriptors"].items():
        if not isinstance(d, dict) or d.get("id") != tid or d.get("descriptor_sha256") != _self_hash(d):
            raise ValueError("projection descriptor %s fails its hash" % tid)


def project(snapshot, authorized_ids, wanted_ids):
    """Select wanted tools. Wanted must be authorized (else ValueError) and present (else DescriptorStale)."""
    _check_snapshot(snapshot)
    auth, wanted = _ids(authorized_ids, "authorized_ids"), _ids(wanted_ids, "wanted_ids")
    if wanted - auth:
        raise ValueError("unauthorized tool ids: " + ", ".join(sorted(wanted - auth)))
    tools = snapshot["tools"]
    if wanted - set(tools):
        raise DescriptorStale("tool ids removed from the current snapshot: " + ", ".join(sorted(wanted - set(tools))))
    out = {"schema": PROJECTION_SCHEMA, "snapshot_revision": snapshot["revision"], "tool_ids": sorted(wanted),
           "descriptors": {t: _copy(tools[t]) for t in sorted(wanted)},
           "expandable_ids": sorted((auth & set(tools)) - wanted)}
    out["projection_sha256"] = sha256(out)
    return out


def expand(snapshot, projection, requested_ids, authorized_ids):
    """Keep every prior selected tool and add the explicitly requested ones against the CURRENT snapshot."""
    _check_snapshot(snapshot)
    _check_projection(projection)
    if projection["snapshot_revision"] != snapshot["revision"]:
        raise DescriptorStale("projection was built from a different snapshot revision")
    auth, req = _ids(authorized_ids, "authorized_ids"), _ids(requested_ids, "requested_ids")
    prior = set(projection["tool_ids"])
    if prior - auth:
        raise ValueError("prior selected tools are no longer authorized: " + ", ".join(sorted(prior - auth)))
    for tid, d in projection["descriptors"].items():
        assert_current(d, snapshot)
    if req - auth:
        raise ValueError("unauthorized tool ids: " + ", ".join(sorted(req - auth)))
    if req - prior - set(projection["expandable_ids"]):
        raise ValueError("tool ids not expandable from this projection: " + ", ".join(sorted(req - prior - set(projection["expandable_ids"]))))
    return project(snapshot, auth, prior | req)


def assert_current(selected_descriptor, current_snapshot):
    """Raise DescriptorStale unless the selected descriptor is byte-identical to the current snapshot's."""
    _check_snapshot(current_snapshot)
    d = selected_descriptor
    if not isinstance(d, dict) or not isinstance(d.get("id"), str) or d.get("descriptor_sha256") != _self_hash(d):
        raise ValueError("selected descriptor fails its hash")
    cur = current_snapshot["tools"].get(d["id"])
    if cur is None:
        raise DescriptorStale("tool removed from the current snapshot: " + d["id"])
    if cur["descriptor_sha256"] != d["descriptor_sha256"] or cur != d:
        raise DescriptorStale("tool descriptor changed since selection: " + d["id"])
