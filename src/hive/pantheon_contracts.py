"""Pure Pantheon v4 contracts; no persistence, dispatch, promotion or authority creation.

Validators return detached JSON dictionaries and reject unknown structural fields.
``recipe_id`` is SHA-256 of the effective graph (display labels are excluded).
Qualification and run fingerprints are deliberately separate. AuthorityContext is
an explicit trust boundary: its resolver MUST read authenticated, already validated
owner receipts. Never construct it from a model response or a request's flags.
This module checks receipt applicability; it cannot authenticate an external store.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

import yaml
from .resources import config_path

MARKERS = ("OBS", "VER", "MEM", "INF", "HYP", "SIM", "DRM", "DIS", "UNK", "REF")
READINESS = ("UNKNOWN", "NOT_DISCOVERED", "DISCOVERED", "AVAILABLE", "SMOKE_PASSED",
             "TRIAL_READY", "QUALIFIED_SCOPED", "INCONCLUSIVE", "BLOCKED", "REJECTED", "REVOKED")
MODES = ("duty", "practice", "experiment", "dream", "stress", "training")
ACTIVITIES = ("RESEARCH", "PRACTICE", "EXPERIMENT")
TOPOLOGIES = ("RULES", "SOLO", "PANEL", "CHORUS", "RELAY", "NESTED")
OPERATOR_KINDS = ("rules", "parser", "calculator", "symbolic_solver", "classical_search",
                  "vector_index", "classifier", "ranker", "detector", "segmenter", "tracker",
                  "encoder", "decoder", "generative_model", "controller", "external_tool",
                  "verifier", "aggregator")
LEARNED_KINDS = frozenset({"classifier", "ranker", "detector", "segmenter", "tracker",
                           "encoder", "decoder", "generative_model"})
EFFECT_CLASSES = ("transactional", "idempotent", "reconcilable", "ambiguous")
TEMPLATE_TOPOLOGIES = {
    "hive:rcp:RCP01": ("RULES",), "hive:rcp:RCP02": ("RULES",),
    "hive:rcp:RCP03": ("RELAY",), "hive:rcp:RCP04": ("SOLO",),
    "hive:rcp:RCP05": ("SOLO",), "hive:rcp:RCP06": ("RELAY",),
    "hive:rcp:RCP07": ("RELAY", "PANEL"), "hive:rcp:RCP08": ("RELAY",),
    "hive:rcp:RCP09": ("RELAY",), "hive:rcp:RCP10": ("CHORUS", "NESTED"),
}
_REF = re.compile(r"(?:[a-z][a-z0-9_-]*:)+[A-Za-z0-9][A-Za-z0-9_.@/+-]*|(?:profile|edition|device\.role)\.[A-Za-z0-9_.-]+")
_HEX = re.compile(r"[0-9a-f]{64}")


class ContractError(ValueError):
    """Malformed contract or inapplicable authority receipt."""


def _fail(message):
    raise ContractError(message)


def _obj(value, allowed, required=(), name="object"):
    if not isinstance(value, Mapping) or any(not isinstance(k, str) for k in value):
        _fail(f"{name}: expected string-keyed mapping")
    if set(value) - set(allowed):
        _fail(f"{name}: unknown fields {sorted(set(value) - set(allowed))}")
    if set(required) - set(value):
        _fail(f"{name}: missing fields {sorted(set(required) - set(value))}")
    return copy.deepcopy(dict(value))


def _text(value, name):
    if not isinstance(value, str) or not value.strip():
        _fail(f"{name}: expected nonempty string")
    return value


def qualified_reference(value, *, prefix=None):
    """Validate cross-record IDs; node IDs and port names are graph-local."""
    if not isinstance(value, str) or not _REF.fullmatch(value):
        _fail(f"reference must be namespace-qualified: {value!r}")
    if prefix and not value.startswith(prefix):
        _fail(f"reference must start with {prefix}: {value!r}")
    return value


def _refs(values, name, prefix=None):
    if not isinstance(values, list):
        _fail(f"{name}: expected list")
    result = [qualified_reference(v, prefix=prefix) for v in values]
    if len(result) != len(set(result)):
        _fail(f"{name}: duplicate references")
    return result


def _enum(value, choices, name):
    if value not in choices or not isinstance(value, str):
        _fail(f"{name}: expected one of {choices}")
    return value


def canonical_json(value):
    """Canonical UTF-8 JSON; rejects NaN, infinity and non-JSON settings."""
    def check(v):
        if v is None or type(v) in (str, int, bool):
            return
        if type(v) is float and math.isfinite(v):
            return
        if isinstance(v, list):
            for x in v: check(x)
            return
        if isinstance(v, dict) and all(isinstance(k, str) for k in v):
            for x in v.values(): check(x)
            return
        _fail("contract contains non-JSON or nonfinite value")
    check(value)
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _hash(value):
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _digest(value, name):
    if not isinstance(value, str) or not _HEX.fullmatch(value):
        _fail(f"{name}: expected lowercase SHA-256")
    return value


def load_capabilities(path=None):
    """Load the versioned seed catalog; UNKNOWN is an unmeasured projection."""
    path = Path(path) if path is not None else config_path("pantheon-capabilities.yaml")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ContractError(f"cannot load capabilities: {exc}") from exc
    catalog = _obj(raw, ("schema_version", "capabilities", "system_areas", "templates", "families"),
                   ("schema_version", "capabilities", "system_areas", "templates", "families"), "catalog")
    if catalog["schema_version"] != 1 or type(catalog["schema_version"]) is not int:
        _fail("unsupported catalog schema")
    specs = (("capabilities", 26, "hive:cap:C"), ("system_areas", 11, "hive:sys:SYS"),
             ("templates", 10, "hive:rcp:RCP"), ("families", 10, "hive:family:"))
    seen = set()
    for group, count, prefix in specs:
        rows = catalog[group]
        if not isinstance(rows, list) or len(rows) != count:
            _fail(f"{group}: expected {count} entries")
        for row in rows:
            _obj(row, ("id", "name", "readiness", "verifiers", "input_schema", "output_schema", "topologies"),
                 ("id", "name", "readiness"), group)
            ref = qualified_reference(row["id"], prefix=prefix)
            if ref in seen: _fail(f"duplicate catalog ID {ref}")
            seen.add(ref)
            _text(row["name"], "catalog.name")
            _enum(row["readiness"], READINESS, "readiness")
            if row.get("verifiers") != "NONE": _refs(row.get("verifiers", []), "verifiers")
            for key in ("input_schema", "output_schema"):
                if key in row: qualified_reference(row[key], prefix="schema:")
            for topology in row.get("topologies", []): _enum(topology, TOPOLOGIES, "topology")
        if group != "families" and {r["id"] for r in rows} != {f"{prefix}{i:02d}" for i in range(1, count + 1)}:
            _fail(f"{group}: stable IDs are incomplete")
        if group == "families" and any(not r["id"].endswith("@v1") for r in rows):
            _fail("seed families must be versioned @v1")
    canonical_json(catalog)
    return catalog


def validate_task_contract(mapping):
    """Validate a task revision without executing or inventing acceptance evidence."""
    task = _obj(mapping, ("task_id", "task_rev", "objective", "family", "capability_ids", "modality",
                         "domain", "slot", "mode", "activity", "constraints", "acceptance", "risk", "budget", "regime"),
                ("task_id", "task_rev", "objective", "family", "capability_ids", "mode", "activity", "constraints", "acceptance", "risk", "budget"), "task")
    qualified_reference(task["task_id"])
    if type(task["task_rev"]) is not int or task["task_rev"] < 1: _fail("task_rev must be positive integer")
    _text(task["objective"], "objective")
    qualified_reference(task["family"], prefix="hive:family:")
    if not re.fullmatch(r"hive:family:[a-z][a-z0-9_-]*@v[1-9][0-9]*", task["family"]): _fail("family must include version")
    caps = _refs(task["capability_ids"], "capability_ids", "hive:cap:")
    if any(not re.fullmatch(r"hive:cap:C(?:0[1-9]|1[0-9]|2[0-6])", c) for c in caps): _fail("unknown capability")
    for field, prefix in (("slot", "slot:"), ("domain", "slot:domain:")):
        if field in task:
            qualified_reference(task[field], prefix=prefix)
            from .slot_registry import validate_reference
            try:
                task[field] = validate_reference(task[field])
            except ValueError as exc:
                raise ContractError(f"{field}: {exc}") from exc
    _enum(task["mode"], MODES, "mode")
    _enum(task["activity"], ACTIVITIES, "activity")
    _enum(task["risk"], ("R0", "R1", "R2", "R3"), "risk")
    if task["mode"] == "dream" and task["activity"] != "EXPERIMENT": _fail("dream requires EXPERIMENT activity")
    if task["mode"] == "training" and task.get("slot"): _fail("training cannot bind a consumer slot")
    for key in ("constraints", "acceptance", "budget"):
        if not isinstance(task[key], dict): _fail(f"{key}: expected mapping")
    budget = _obj(task["budget"], ("input_tokens", "output_tokens", "context_tokens", "wall_seconds", "spend", "attempts"), name="budget")
    for key, value in budget.items():
        if value is not None and (type(value) not in (int, float) or not math.isfinite(value) or value < 0): _fail(f"budget.{key}: nonnegative number or null required")
    canonical_json(task)
    return task


def _ports(value, name):
    if not isinstance(value, dict): _fail(f"{name}: expected port-to-schema mapping")
    for port, schema in value.items():
        _text(port, "port")
        qualified_reference(schema, prefix="schema:")
    return value


def validate_recipe(mapping, *, slot_admitter=None, authority_part=True):
    """Return effective graph hash and derived topology; never register or promote.

    Nodes expose ``inputs``/``outputs`` port-schema maps. Edges use ``source``,
    ``source_port``, ``target``, ``target_port``. Conversion requires an explicit
    adapter node, not an edge flag. A bound position requires a trusted registry
    admission callback, called as ``admit_recipe(slot_id, recipe,
    authority_part=...)``. Without a callback the versioned slot registry is used.
    ``authority_part=False`` selects a split slot's advisory member only; it never
    grants authority to issue receipts. Qualification metadata is descriptive and
    never qualifies a recipe; owner-validated qualification is a separate record.
    """
    if type(authority_part) is not bool: _fail("authority_part must be boolean")
    recipe = _obj(mapping, ("recipe_id", "template", "topology_class", "nodes", "edges", "combine", "run", "verifier",
                           "context_policy", "binding", "qualification"),
                  ("nodes", "edges", "combine", "verifier", "context_policy"), "recipe")
    if recipe.get("template") is not None:
        if not re.fullmatch(r"hive:rcp:RCP(?:0[1-9]|10)", qualified_reference(recipe["template"])): _fail("unknown template")
    if not isinstance(recipe["nodes"], list) or not recipe["nodes"]: _fail("recipe needs nodes")
    nodes = {}
    for raw in recipe["nodes"]:
        node = _obj(raw, ("id", "operator", "operator_kind", "inputs", "outputs", "settings", "effect_class", "resources", "preconditions",
                          "member_role", "member_label", "member_config", "child_recipe"),
                    ("id", "operator", "operator_kind", "inputs", "outputs"), "node")
        nid = _text(node["id"], "node.id")
        if nid in nodes: _fail("duplicate node ID")
        qualified_reference(node["operator"])
        if "@" not in node["operator"]: _fail("operator must pin a version")
        _enum(node["operator_kind"], OPERATOR_KINDS, "operator_kind")
        _ports(node["inputs"], "node.inputs"); _ports(node["outputs"], "node.outputs")
        if "effect_class" in node: _enum(node["effect_class"], EFFECT_CLASSES, "effect_class")
        config = _obj(node.get("member_config", {}), ("base", "adapter", "steering", "language", "decode_preset", "quantization", "tokenizer", "prompt", "runtime", "adapter_base"), name="member_config")
        learned = node["operator_kind"] in LEARNED_KINDS
        if learned and not config.get("base"): _fail("learned operator requires exact base reference")
        if not learned and any(config.get(k) not in (None, "NONE") for k in ("base", "adapter", "steering")): _fail("non-model operator has model settings")
        for field in ("base", "adapter", "steering", "tokenizer", "prompt", "runtime"):
            if config.get(field) not in (None, "NONE"): qualified_reference(config[field])
        if config.get("adapter") not in (None, "NONE"):
            if config.get("adapter_base") != config.get("base"): _fail("adapter compatibility is missing or mismatched")
        for key in ("base", "adapter", "steering"):
            config[key] = None if config.get(key) in (None, "NONE") else config[key]
        node["member_config"] = config
        if "child_recipe" in node:
            node["child_recipe"] = validate_recipe(node["child_recipe"], slot_admitter=slot_admitter, authority_part=authority_part)
        nodes[nid] = node
    if not isinstance(recipe["edges"], list): _fail("edges must be list")
    edges, incoming, outgoing, connected_ports = [], {k: set() for k in nodes}, {k: set() for k in nodes}, set()
    for raw in recipe["edges"]:
        edge = _obj(raw, ("source", "source_port", "target", "target_port", "kind", "condition", "dependency_revision", "join", "on_error"),
                    ("source", "source_port", "target", "target_port", "kind"), "edge")
        src, dst = edge["source"], edge["target"]
        _text(src, "edge.source"); _text(dst, "edge.target")
        if src not in nodes or dst not in nodes: _fail("edge references unknown node")
        if edge["kind"] not in ("data", "claim"): _fail("edge kind must be data or claim")
        sp, tp = edge["source_port"], edge["target_port"]
        _text(sp, "edge.source_port"); _text(tp, "edge.target_port")
        if sp not in nodes[src]["outputs"] or tp not in nodes[dst]["inputs"]: _fail("edge references unknown port")
        if nodes[src]["outputs"][sp] != nodes[dst]["inputs"][tp]: _fail("schema mismatch: explicit adapter node required")
        if (dst, tp) in connected_ports and edge.get("join") not in ("all", "any", "first_success"): _fail("multiple producers require join semantics")
        connected_ports.add((dst, tp)); incoming[dst].add(src); outgoing[src].add(dst); edges.append(edge)
    pending = {k: set(v) for k, v in incoming.items()}
    order = []
    while pending:
        ready = sorted(k for k, v in pending.items() if not v)
        if not ready: _fail("recipe graph contains a cycle")
        order.extend(ready)
        for key in ready: del pending[key]
        for deps in pending.values(): deps.difference_update(ready)
    learned_count = sum(n["operator_kind"] in LEARNED_KINDS for n in nodes.values())
    combine = _text(recipe["combine"], "combine")
    if any("child_recipe" in n for n in nodes.values()): topology = "NESTED"
    elif learned_count == 0: topology = "RULES"
    elif combine in ("median", "majority", "judge", "select_candidate", "check_each"): topology = "CHORUS"
    elif any(n.get("member_role") == "dispatcher" and len(outgoing[k]) > 1 for k, n in nodes.items()) and any(e.get("condition") is not None for e in edges): topology = "PANEL"
    elif learned_count == 1: topology = "SOLO" if not edges else "RELAY"
    else: topology = "RELAY"
    if recipe.get("topology_class", topology) != topology: _fail("topology_class does not match effective graph")
    if recipe.get("template") is not None and topology not in TEMPLATE_TOPOLOGIES[recipe["template"]]:
        _fail("template topology does not match effective graph")
    recipe["topology_class"] = topology
    recipe["nodes"] = [nodes[k] for k in order]
    recipe["edges"] = sorted(edges, key=canonical_json)
    if recipe["verifier"] != "NONE": qualified_reference(recipe["verifier"])
    if not isinstance(recipe["context_policy"], dict): _fail("context_policy must be mapping")
    def effective_graph(graph):
        # Template IDs identify experiment templates, not executable prompts.
        # Prompt/template revisions in member_config remain material settings.
        result = {k: v for k, v in graph.items() if k not in ("recipe_id", "qualification", "binding", "template")}
        result["nodes"] = [{k: v for k, v in n.items() if k != "member_label"} for n in graph["nodes"]]
        for n in result["nodes"]:
            if "child_recipe" in n: n["child_recipe"] = effective_graph(n["child_recipe"])
        return result
    effective = effective_graph(recipe)
    identifier = _hash(effective)
    if recipe.get("recipe_id", identifier) != identifier: _fail("recipe_id does not match effective graph")
    recipe["recipe_id"] = identifier
    if "binding" in recipe:
        binding = _obj(recipe["binding"], ("slot", "family", "activity", "regime", "champion", "pointer_state"), ("slot", "family", "activity", "regime"), "binding")
        qualified_reference(binding["slot"], prefix="slot:"); qualified_reference(binding["family"], prefix="hive:family:")
        _enum(binding["activity"], ACTIVITIES, "binding.activity")
        if "pointer_state" in binding: _enum(binding["pointer_state"], ("candidate", "champion", "retired"), "pointer_state")
        if "champion" in binding: _digest(binding["champion"], "binding.champion")
        if not isinstance(binding["regime"], dict): _fail("binding.regime must be mapping")
        mode = _enum(binding["regime"].get("mode"), MODES, "binding.mode")
        if mode in ("dream", "training"): _fail("dream and training recipes cannot bind consumer slots")
        if slot_admitter is None:
            try:
                from .slot_registry import admit_recipe
            except ImportError as exc:
                raise ContractError("binding requires trusted slot registry admission") from exc
            slot_admitter = admit_recipe
        try:
            result = slot_admitter(binding["slot"], recipe, authority_part=authority_part)
        except ValueError as exc:
            raise ContractError(f"slot registry refused recipe: {exc}") from exc
        if result is False or result is None: _fail("slot registry refused recipe")
    canonical_json(recipe)
    return recipe


def qualification_fingerprint(recipe, scope):
    """Hash material configuration only; scope must not contain individual inputs."""
    validated = validate_recipe({k: v for k, v in recipe.items() if k != "binding"})
    scope = _obj(scope, ("family", "capability_ids", "fixture_version", "acceptance_version", "regime", "runtime", "hardware", "driver", "components", "tool_schemas", "verifier", "data_provenance"),
                 ("family", "fixture_version", "acceptance_version", "regime"), "qualification scope")
    qualified_reference(scope["family"], prefix="hive:family:")
    return _hash({"recipe_id": validated["recipe_id"], "scope": scope})


def run_fingerprint(recipe, scope, *, inputs, seeds=None, environment=None, dependency_receipts=None):
    """Hash qualification plus exact per-run inputs, seeds, environment and receipts."""
    return _hash({"qualification": qualification_fingerprint(recipe, scope), "inputs": inputs,
                  "seeds": seeds, "environment": environment, "dependency_receipts": dependency_receipts})


@dataclass(frozen=True)
class AuthorityContext:
    """Trusted integration provides an authenticated receipt resolver, not flags.

    resolver(receipt_id) -> owner-validated receipt mapping or None. Construction
    does not authenticate anything. Callers MUST NOT expose this to model input.
    Receipts need id, kind, issuer, status=active, subject, scope and evidence_ids.
    Verdicts additionally pin artifact_digest, producer_lineage, evaluator_lineage,
    method and outcome; empirical verdicts provide adjudicated_accepts/errors.
    """
    resolver: Callable[[str], Mapping | None]

    def receipt(self, receipt_id, *, kind, issuer=None, subject=None, scope=None):
        qualified_reference(receipt_id)
        if not callable(self.resolver): _fail("authority resolver is not callable")
        receipt = self.resolver(receipt_id)
        if not isinstance(receipt, Mapping): _fail("authority receipt unavailable")
        result = copy.deepcopy(dict(receipt))
        if result.get("id") != receipt_id or result.get("kind") != kind or result.get("status") != "active": _fail("invalid, stale or revoked authority receipt")
        qualified_reference(result.get("issuer"))
        if issuer is not None and result["issuer"] != issuer: _fail("wrong receipt issuer")
        if subject is not None and result.get("subject") != subject: _fail("receipt subject mismatch")
        if scope is not None and result.get("scope") != scope: _fail("receipt scope mismatch")
        if not _refs(result.get("evidence_ids", []), "receipt evidence"): _fail("authority receipt lacks evidence")
        return result


def _authority(value):
    if not isinstance(value, AuthorityContext): _fail("trusted AuthorityContext required")
    return value


def _empirical_upper(n, errors):
    if type(n) is not int or type(errors) is not int or n < 1 or not 0 <= errors <= n: _fail("invalid calibration counts")
    if errors == n: return 1.0
    lo, hi = 0.0, 1.0
    for _ in range(70):
        p = (lo + hi) / 2
        cdf = sum(math.exp(math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1) + k * math.log(p) + (n - k) * math.log1p(-p)) for k in range(errors + 1))
        if cdf > .05: lo = p
        else: hi = p
    return hi


def validate_claim(mapping, *, artifact_bytes=None, authority=None, sources=None):
    """Validate one immutable scoped assertion and derive its marker projection.

    Sources are prior validated claim records supplied by the evidence layer.
    Summary/translation/retrieval preserve origin, scope and source IDs. Fresh
    independent verification creates a new claim, never mutates the source.
    """
    claim = _obj(mapping, ("claim_id", "artifact_id", "artifact_revision", "artifact_digest", "span", "origin", "derivation", "markers",
                          "scope", "evidence_ids", "verification", "conflict_state", "freshness", "run_id", "action_authorisation", "token_view"),
                 ("claim_id", "artifact_id", "artifact_revision", "artifact_digest", "origin", "derivation", "scope", "evidence_ids"), "claim")
    for key in ("claim_id", "artifact_id"): qualified_reference(claim[key])
    if type(claim["artifact_revision"]) is not int or claim["artifact_revision"] < 1: _fail("invalid artifact revision")
    _digest(claim["artifact_digest"], "artifact_digest")
    if claim["scope"] is None: _fail("claim scope is required")
    evidence = _refs(claim["evidence_ids"], "evidence_ids")
    origin = _obj(claim["origin"], ("kind", "receipt_id", "episode_id", "recipe_id", "mode", "source", "observed_at", "quality", "simulator", "seed", "assumptions", "input_refs"), ("kind",), "origin")
    kind = _enum(origin["kind"], ("observed", "generated", "user", "simulated", "dream", "unknown"), "origin.kind")
    derivation = _obj(claim["derivation"], ("kind", "premise_claim_ids", "method", "assumptions", "preserves", "receipt_id"), ("kind",), "derivation")
    _enum(derivation["kind"], ("direct", "hypothesis", "inference", "summary", "translation", "retrieval", "independently_checked"), "derivation.kind")
    premises = _refs(derivation.get("premise_claim_ids", []), "premises")
    if claim["claim_id"] in premises: _fail("a derived claim must have a new ID")
    markers = set()
    if "span" in claim:
        span = _obj(claim["span"], ("unit", "start", "end_exclusive"), ("unit", "start", "end_exclusive"), "span")
        if span["unit"] != "utf8_byte": _fail("text span must use UTF-8 byte offsets")
        start, end = span["start"], span["end_exclusive"]
        if type(start) is not int or type(end) is not int or not 0 <= start < end: _fail("invalid half-open span")
        if not isinstance(artifact_bytes, bytes): _fail("artifact bytes required to validate text spans")
        if hashlib.sha256(artifact_bytes).hexdigest() != claim["artifact_digest"]: _fail("artifact digest mismatch")
        if end > len(artifact_bytes): _fail("span exceeds artifact")
        try:
            artifact_bytes.decode("utf-8"); artifact_bytes[:start].decode("utf-8"); artifact_bytes[:end].decode("utf-8")
        except UnicodeDecodeError as exc: raise ContractError("span is not on UTF-8 boundaries") from exc
    if "token_view" in claim:
        view = _obj(claim["token_view"], ("tokenizer", "invocation_id", "start", "end_exclusive", "alignment"), ("tokenizer", "invocation_id", "start", "end_exclusive", "alignment"), "token_view")
        qualified_reference(view["tokenizer"]); qualified_reference(view["invocation_id"])
        if type(view["start"]) is not int or type(view["end_exclusive"]) is not int or not 0 <= view["start"] < view["end_exclusive"]: _fail("bad token offsets")
        _enum(view["alignment"], ("exact", "partial", "unknown"), "token alignment")
    propagation = derivation["kind"] in ("summary", "translation", "retrieval")
    if kind == "observed" and not propagation:
        receipt = _authority(authority).receipt(origin.get("receipt_id"), kind="observation", subject=claim["artifact_id"], scope=claim["scope"])
        if receipt.get("artifact_digest") != claim["artifact_digest"]: _fail("observation artifact mismatch")
        qualified_reference(origin.get("source"))
        if not origin.get("observed_at") or "quality" not in origin: _fail("observation requires source, time and quality")
        if any(receipt.get(key) != origin[key] for key in ("source", "observed_at", "quality")):
            _fail("observation provenance differs from receipt")
        markers.add("OBS")
    elif kind == "dream":
        qualified_reference(origin.get("episode_id"))
        if origin.get("mode") != "dream": _fail("dream origin must pin mode")
        markers.update(("DRM", "HYP"))
    elif kind == "simulated":
        qualified_reference(origin.get("simulator"))
        if "@" not in origin["simulator"]: _fail("simulator version is required")
        if "seed" not in origin or "assumptions" not in origin or "input_refs" not in origin: _fail("simulation requires seed, assumptions and inputs")
        _refs(origin["input_refs"], "simulation inputs")
        markers.update(("SIM", "HYP"))
    elif kind in ("generated", "user"): markers.add("HYP")
    elif kind == "observed" and propagation: pass  # inherited from validated sources below
    else: markers.add("UNK")
    if propagation or premises:
        if not premises or not isinstance(sources, Mapping): _fail("derivation requires validated source claims")
        for pid in premises:
            source = sources.get(pid)
            if not isinstance(source, Mapping) or source.get("claim_id") != pid: _fail("missing source claim")
            # Relaying text cannot delete provenance or scope. Independent checks
            # are new records and are separately receipt-gated below.
            if propagation and source.get("origin") != origin: _fail("propagation changed immutable origin")
            if propagation and source.get("scope") != claim["scope"]: _fail("propagation changed claim scope")
            if propagation:
                if not set(source.get("evidence_ids", [])).issubset(evidence): _fail("propagation dropped evidence")
                markers.update(set(source.get("markers", [])) - {"VER", "REF", "OBS"})
                if "OBS" in source.get("markers", []): markers.add("OBS")
                if "REF" in source.get("markers", []): markers.update(("UNK", "DIS"))
            if "DRM" in source.get("markers", []) and derivation["kind"] != "independently_checked": markers.update(("DRM", "HYP"))
        if derivation["kind"] == "retrieval":
            receipt = _authority(authority).receipt(derivation.get("receipt_id"), kind="memory", issuer="slot:position:S04", subject=claim["claim_id"], scope=claim["scope"])
            if receipt.get("source_claim_ids") != premises: _fail("memory receipt source mismatch")
            markers.add("MEM")
        if propagation and set(derivation.get("preserves", [])) != {"negation", "conditions", "source_ids", "scope"}: _fail("propagation must preserve negation, conditions, source IDs and scope")
        if derivation["kind"] in ("summary", "translation"): markers.add("HYP")
    if derivation["kind"] == "inference":
        if not premises or not derivation.get("method") or "assumptions" not in derivation: _fail("inference requires premises, method and assumptions")
        markers.add("INF")
    verification = _obj(claim.get("verification", {}), ("verdict_id", "scope", "method"), name="verification")
    verdict_id = verification.get("verdict_id")
    if verdict_id:
        verdict = _authority(authority).receipt(verdict_id, kind="verdict", issuer="slot:position:S05", subject=claim["claim_id"], scope=claim["scope"])
        if kind == "dream" or ("DRM" in markers and derivation["kind"] != "independently_checked"): _fail("dream output requires a new independently checked claim")
        if verdict.get("artifact_digest") != claim["artifact_digest"]: _fail("verdict artifact mismatch")
        for field in ("artifact_id", "artifact_revision"):
            if field in verdict and verdict[field] != claim[field]: _fail(f"verdict {field} mismatch")
        if not set(verdict["evidence_ids"]).issubset(evidence): _fail("claim dropped verdict evidence")
        if not verdict.get("producer_lineage") or not verdict.get("evaluator_lineage") or verdict["producer_lineage"] == verdict["evaluator_lineage"]: _fail("verdict is not independent")
        method = verdict.get("method")
        if method == "calibrated_empirical":
            if _empirical_upper(verdict.get("adjudicated_accepts"), verdict.get("false_accepts")) > .05: _fail("calibration below acceptance gate")
        elif method != "exact_scoped": _fail("unqualified verdict method")
        if verification.get("scope", claim["scope"]) != claim["scope"] or verification.get("method", method) != method: _fail("verification projection differs from receipt")
        outcome = _enum(verdict.get("outcome"), ("accepted", "refuted"), "verdict outcome")
        markers.discard("HYP"); markers.discard("UNK")
        markers.add("VER" if outcome == "accepted" else "REF")
    conflict = _enum(claim.get("conflict_state", "none_known"), ("none_known", "disputed", "refuted"), "conflict_state")
    if conflict == "disputed": markers.add("DIS"); markers.discard("VER")
    if conflict == "refuted" and "REF" not in markers: _fail("refutation requires authority receipt")
    freshness = claim.get("freshness", {})
    freshness = _obj(freshness, ("observed_at", "expires_at", "status"), name="freshness")
    if "status" in freshness: _enum(freshness["status"], ("current", "stale", "revoked", "unknown"), "freshness.status")
    if freshness.get("status") in ("stale", "revoked", "unknown"):
        markers.add("UNK"); markers.discard("VER")
    if claim.get("action_authorisation", "none") != "none": _fail("claims do not grant action authority")
    projected = [m for m in MARKERS if m in markers]
    if "markers" in claim and claim["markers"] != projected: _fail("forged or inconsistent marker projection")
    claim["markers"] = projected
    canonical_json(claim)
    return claim


def risk_for_operation(operation):
    """Compute per-operation risk, taking the maximum for composite actions."""
    if isinstance(operation, str): operation = {"permission": operation}
    op = _obj(operation, ("operation_id", "permission", "scope", "target", "sensitive", "external", "touches_user_files", "sandbox", "direction", "actions", "effect_class", "receipts", "reconcile_state", "amount"), name="operation")
    for flag in ("sensitive", "external", "touches_user_files", "sandbox"):
        if flag in op and type(op[flag]) is not bool: _fail(f"{flag}: boolean required")
    risks = []
    if "actions" in op:
        if not isinstance(op["actions"], list) or not op["actions"]: _fail("actions must be nonempty list")
        risks.extend(risk_for_operation(a) for a in op["actions"])
    if "permission" in op:
        p = _enum(op["permission"], ("Look", "Sense", "Make", "Run", "Reach", "Change", "Remove", "Control", "Erase", "Sign in", "Spend", "Reforge"), "permission")
        if p in ("Look", "Sense"): risk = "R0"
        elif p == "Make": risk = "R1"
        elif p == "Run": risk = "R3" if op.get("external") else "R2" if op.get("touches_user_files") else "R1" if op.get("sandbox") else None
        elif p == "Reach": risk = "R1" if op.get("direction") == "fetch" else "R3" if op.get("direction") == "send" else None
        elif p in ("Change", "Remove"): risk = "R2"
        elif p == "Control": risk = "R3" if op.get("sensitive") else "R2"
        else: risk = "R3"
        if risk is None: _fail("operation context insufficient to classify risk")
        risks.append(risk)
    if not risks: _fail("operation requires permission or actions")
    return max(risks)


def gate_effect(operation, *, authority=None):
    """Return applicable requirements and receipt-backed readiness, never execute.

    R2 readiness includes completed exact pre/post checks and a restorable backup;
    before execution this deliberately remains incomplete until postcheck exists.
    An action-specific grant is required for R3; default deny applies throughout.
    """
    risk = risk_for_operation(operation)
    if not isinstance(operation, Mapping): _fail("effect gate requires operation mapping")
    qualified_reference(operation.get("operation_id"))
    if "actions" in operation: _fail("gate each leaf operation with its own operation_id and scope")
    if operation.get("scope") is None: _fail("effect scope required")
    effect = _enum(operation.get("effect_class"), EFFECT_CLASSES, "effect_class")
    required = ["policy"]
    permission = operation["permission"]
    if risk == "R2": required.extend(("precheck", "postcheck", "backup"))
    if risk == "R3" or permission in ("Sense", "Control") or operation.get("sensitive") or permission == "Reach": required.append("grant")
    if effect == "ambiguous": required.append("reconciliation")
    refs = operation.get("receipts", {})
    if not isinstance(refs, dict) or set(refs) - set(required): _fail("unexpected effect receipt kind")
    missing, accepted = [], []
    for kind in required:
        ref = refs.get(kind)
        if not ref:
            missing.append(kind); continue
        receipt = _authority(authority).receipt(ref, kind=kind, subject=operation["operation_id"], scope=operation["scope"])
        if receipt.get("decision") == "deny": _fail("deny overrides allow")
        if kind in ("policy", "grant"):
            if receipt.get("issuer") != "slot:position:S08" or receipt.get("decision") != "allow" or receipt.get("permission") != permission: _fail("inapplicable grant/policy")
            if permission == "Remove" and receipt.get("actor") != "slot:position:S06": _fail("Remove belongs only to S06")
            if kind == "grant":
                # S08 enforces a user's consent; it cannot manufacture consent.
                action = _authority(authority).receipt(receipt.get("user_action_id"), kind="user_action", subject=operation["operation_id"], scope=operation["scope"])
                if not action["issuer"].startswith("user:") or action.get("decision") != "allow" or action.get("permission") != permission:
                    _fail("grant requires an applicable authenticated user action")
                if permission == "Spend":
                    amount, limit = operation.get("amount"), action.get("spend_limit", 0)
                    if type(amount) not in (int, float) or type(limit) not in (int, float) or not math.isfinite(amount) or not math.isfinite(limit) or not 0 < amount <= limit:
                        _fail("spend defaults to zero until the user supplies a sufficient limit")
        elif kind in ("precheck", "postcheck"):
            if receipt.get("method") != "exact_scoped" or receipt.get("outcome") != "accepted": _fail("R2 requires exact successful checks")
        elif kind == "backup":
            if not receipt.get("restore_receipt_id"): _fail("backup lacks tested restore receipt")
            restored = _authority(authority).receipt(receipt["restore_receipt_id"], kind="restore_check", subject=operation["operation_id"], scope=operation["scope"])
            if restored.get("method") != "exact_scoped" or restored.get("outcome") != "accepted": _fail("restore check did not pass")
        elif kind == "reconciliation" and receipt.get("outcome") != "resolved": _fail("ambiguous effect remains unresolved")
        accepted.append(ref)
    return {"risk": risk, "required": required, "missing": missing, "receipts": accepted, "ready": not missing}
