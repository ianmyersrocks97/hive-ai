"""S05 deterministic, narrowly scoped verdicts over immutable Store artifacts.

No scheduler, permissions, model verifier or qualification engine. Issuance runs
an allowlisted checker; reads authenticate the owner's typed event, all content
pins, current verifier policy and the result of the checker again. Store event
ownership is the existing trusted-host boundary, not a defence against arbitrary
Python/OS access. Model-provided receipt dictionaries are never resolvers.
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import yaml

from . import pantheon_contracts as PC
from .storage import Store
from .resources import config_path

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = config_path("pantheon-verifiers.yaml")
PREFIX = "pantheon/verdict/"
SCHEMA = "hive-pantheon-verdict-v1"
EVENT = "pantheon.verification.issued"
ISSUER = "slot:position:S05"
MAX_BYTES = 2 * 1024 * 1024
SUPPORTED = ("verifier:json-required-fields@v1", "verifier:exact-json-reference@v1", "verifier:operator-envelope-reference@v1")
ENVELOPE_SCHEMA = "hive-pantheon-operator-result-v1"
# Literal copy of the six operator ids: the checker never imports the operator module (independence from the producer).
ENVELOPE_TOOLS = ("pantheon.arith", "pantheon.pyast", "pantheon.lexrank", "pantheon.fields", "pantheon.contradict", "pantheon.docparse")


class VerificationError(ValueError):
    """Missing, unsupported, stale, inapplicable or counterfeit evidence."""


def _need(value, message):
    if not value:
        raise VerificationError(message)


def _sha(value):
    return hashlib.sha256(value if isinstance(value, bytes) else PC.canonical_json(value).encode("utf-8")).hexdigest()


def _source(path):
    path = Path(path)
    _need(path.is_file() and not path.is_symlink(), "source pin unavailable")
    path = path.resolve()
    return {"path": str(path), "sha256": _sha(path.read_bytes())}


def _code_pins():
    from . import storage, work_orders, tool_descriptors
    return [_source(p) for p in (__file__, PC.__file__, storage.__file__, work_orders.__file__, tool_descriptors.__file__)]


def _registry():
    try:
        data = REGISTRY.read_bytes()
        reg = yaml.safe_load(data)
        _need(isinstance(reg, dict) and reg.get("schema_version") == 1, "unsupported verifier registry")
        _need(reg.get("implementation_sha256") == _source(__file__)["sha256"], "verifier implementation drift")
        rows = reg["verifiers"]
        _need(isinstance(rows, list) and len(rows) == len(SUPPORTED), "incomplete verifier registry")
        _need({r["id"] for r in rows} == set(SUPPORTED), "unknown or duplicate verifier registration")
        for row in rows:
            _need(row["method"] == "exact_scoped" and row["status"] in ("active", "revoked"), "unsupported verifier state/method")
            _need(row["implementation"] == "hive.pantheon_verification", "unregistered checker implementation")
        return reg, _sha(data)
    except (OSError, KeyError, TypeError, AttributeError, yaml.YAMLError) as exc:
        raise VerificationError("unreadable or malformed verifier registry") from exc


def list_verifiers():
    """Read-only inventory; no execution or Store creation."""
    reg, digest = _registry()
    return {"schema_version": 1, "registry_sha256": digest, "verifiers": copy.deepcopy(reg["verifiers"]),
            "unsupported": copy.deepcopy(reg["unsupported"])}


def describe_verifier(verifier_id):
    for row in list_verifiers()["verifiers"]:
        if row["id"] == verifier_id:
            return dict(row, implementation_sha256=_source(__file__)["sha256"])
    raise VerificationError("unknown verifier; NONE is not an executable verifier")


def _active(verifier_id):
    row = describe_verifier(verifier_id)
    _need(row["status"] == "active", "verifier revoked")
    return row


def _artifact(store, ref):
    try:
        value = store.read_artifact(ref)
        _need(len(PC.canonical_json(value).encode("utf-8")) <= MAX_BYTES, "artifact exceeds bounded checker input")
        return value
    except (OSError, ValueError, TypeError) as exc:
        raise VerificationError("missing or changed artifact pin") from exc


def _pin(store, ref):
    _artifact(store, ref)
    return {"ref": ref, "sha256": ref[10:74]}


def _owned(store, key, event_type):
    """Read-only authenticity floor: KV must equal exactly one owner event."""
    row = store.get(key)
    _need(isinstance(row, dict), "owner record unavailable")
    cursor = row.pop("event_cursor", None)
    evs = [ev for ev in store.events_after(key, 0, 1 << 30)
           if (ev.get("envelope") or {}).get("key") == key and not ev["envelope"].get("evidence_only")]
    _need(len(evs) == 1 and evs[0]["seq"] == cursor, "counterfeit or changed owner history")
    env = evs[0]["envelope"]
    _need(evs[0]["event_type"] == event_type and env.get("event_type") == event_type
          and env.get("before_ref") is None, "wrong owner event")
    _need(_artifact(store, env.get("after_ref")) == row, "owner record differs from immutable evidence")
    return row


def _producer_step(store, ref, *, job_id, step, output_name):
    """Authenticate an actual executor observation, never caller provenance."""
    from . import work_orders as W
    historical = _artifact(store, ref)
    _need(isinstance(historical, dict) and historical.get("job_id") == job_id, "wrong producer job")
    job = store.get(W.JOB + job_id)
    _need(isinstance(job, dict), "producer job missing")
    projection = store.project_job(job_id)
    _need(projection["record"] == job and not projection["gaps"], "counterfeit producer job/history")
    matches = [ev for ev in store.events_after(job_id, 0, 1 << 30)
               if ev["event_type"] == "workorder.attempt_observed" and (ev.get("envelope") or {}).get("after_ref") == ref]
    _need(len(matches) == 1, "missing executor-owned observed attempt")
    _need(type(step) is int and 1 <= step <= len(job.get("steps", [])), "unknown producer step")
    st, prior = job["steps"][step - 1], historical["steps"][step - 1]
    _need(st == prior and st.get("accepted"), "producer step changed or not accepted")
    _need(job.get("requirement_revision", 1) == historical.get("requirement_revision", 1), "producer revision changed")
    definition = _artifact(store, job["definition_ref"])
    _need(historical["definition_ref"] == job["definition_ref"], "producer definition changed")
    _need(W.manifest(definition["order"]["input"]) == definition["input_manifest"], "producer input/source drift")
    name = st["capability"]
    _need(definition["order"]["steps"][step - 1]["capability"] == name, "producer capability mismatch")
    _, descriptor = W._selected(store, job, name)
    W._tools_now(store, job, definition["registry"], name)
    pins = descriptor.get("source_pins")
    _need(isinstance(pins, dict) and pins, "producer implementation pins missing")
    checker = _source(__file__)
    _need(all(digest != checker["sha256"] for digest in pins.values()), "same verifier is not independent production")
    _need(all(Path(path).name != Path(__file__).name for path in pins), "same verifier is not independent production")
    winner = next((a for a in st["attempts"] if a.get("state") == "ACCEPTED" and a.get("artifact") == st["accepted"]), None)
    _need(winner and winner.get("invocation_id") and winner.get("observation_ref"), "missing executed invocation/observation")
    observation = _artifact(store, winner["observation_ref"])
    _need(observation == winner.get("observation") and observation.get("ok") is True
          and observation.get("artifact") == st["accepted"], "counterfeit observer receipt")
    folder = Path(st["accepted"]).parent
    _need(folder.resolve().is_relative_to(store.root.resolve()), "producer output outside Store")
    _need(W.manifest(folder) == st["output_manifest"], "producer output drift")
    _need(output_name in st["output_manifest"] and Path(output_name).name == output_name, "unknown or unsupported nested output")
    raw = (folder / output_name).read_bytes()
    _need(len(raw) <= MAX_BYTES, "producer output exceeds checker limit")
    try:
        value = json.loads(raw)
        PC.canonical_json(value)
    except (ValueError, UnicodeError) as exc:
        raise VerificationError("non-JSON output unsupported by these verifiers") from exc
    return {"value": value, "job_id": job_id, "step": step, "output_name": output_name,
            "artifact_id": f"hive:artifact:{job_id}/step-{step}/{output_name}/canonical-json",
            "artifact_revision": job.get("requirement_revision", 1),
            "producer_lineage": "hive:producer:" + descriptor["descriptor_sha256"],
            "observation_ref": winner["observation_ref"], "invocation_id": winner["invocation_id"],
            "definition_ref": job["definition_ref"], "descriptor": descriptor,
            "output_sha256": _sha(raw), "producer_receipt_ref": ref}


def _production(store, ref, *, artifact_ref, artifact_id, artifact_revision, input_refs):
    historical = _artifact(store, ref)
    candidates = []
    for i, st in enumerate(historical.get("steps", []), 1):
        for name in st.get("output_manifest", {}):
            if artifact_id == f"hive:artifact:{historical.get('job_id')}/step-{i}/{name}/canonical-json":
                candidates.append((i, name))
    _need(len(candidates) == 1, "producer artifact identity mismatch")
    step, name = candidates[0]
    result = _producer_step(store, ref, job_id=historical["job_id"], step=step, output_name=name)
    _need(result["artifact_revision"] == artifact_revision, "producer revision mismatch")
    _need(PC.canonical_json(_artifact(store, artifact_ref)) == PC.canonical_json(result["value"]), "producer output/canonical snapshot mismatch")
    return {k: v for k, v in result.items() if k != "value"}


def _check(verifier_id, output, inputs, acceptance):
    """Independent exact properties only. No producer function is imported."""
    _need(isinstance(acceptance, dict), "acceptance must be structured")
    if verifier_id == SUPPORTED[0]:
        _need(set(acceptance) == {"kind", "required_fields"} and acceptance["kind"] == "json-required-fields",
              "unsupported required-fields acceptance contract")
        fields = acceptance["required_fields"]
        _need(isinstance(fields, list) and fields and all(isinstance(v, str) and v for v in fields)
              and len(set(fields)) == len(fields) and len(fields) <= 256, "invalid required fields")
        _need(not inputs, "required-fields checker accepts no reference inputs")
        missing = sorted(set(fields) - set(output)) if isinstance(output, dict) else sorted(fields)
        accepted = isinstance(output, dict) and not missing
        return {"outcome": "accepted" if accepted else "refuted", "details": {"root_is_object": isinstance(output, dict), "missing": missing}}
    if verifier_id == SUPPORTED[1]:
        _need(set(acceptance) == {"kind", "reference_ref", "reference_kind"} and acceptance["kind"] == "exact-json-reference",
              "unsupported exact-reference acceptance contract")
        _need(acceptance["reference_kind"] in ("synthetic_fixture", "owner_supplied_reference"), "unsupported reference provenance")
        _need(len(inputs) == 1 and inputs[0]["ref"] == acceptance["reference_ref"], "exactly one pinned reference required")
        # Canonical JSON equality distinguishes boolean/number and rejects NaN.
        equal = PC.canonical_json(output) == PC.canonical_json(inputs[0]["value"])
        return {"outcome": "accepted" if equal else "refuted", "details": {"equal_to_reference": equal, "reference_kind": acceptance["reference_kind"]}}
    if verifier_id == SUPPORTED[2]:
        _need(set(acceptance) == {"kind", "tool_id", "reference_ref", "reference_kind", "compare"} and acceptance["kind"] == "operator-envelope-reference",
              "unsupported operator-envelope acceptance contract")
        _need(acceptance["tool_id"] in ENVELOPE_TOOLS and acceptance["compare"] in ("exact", "subset"), "unsupported operator tool or comparison")
        _need(acceptance["reference_kind"] in ("synthetic_fixture", "owner_supplied_reference"), "unsupported reference provenance")
        _need(len(inputs) == 1 and inputs[0]["ref"] == acceptance["reference_ref"], "exactly one pinned reference required")
        consistent, projection = _envelope_projection(output, acceptance["tool_id"])
        if not consistent:
            return {"outcome": "refuted", "details": {"envelope_consistent": False, "projection_matches": False, "compare": acceptance["compare"],
                                                      "reference_kind": acceptance["reference_kind"]}}
        ref = inputs[0]["value"]
        match = (PC.canonical_json(projection) == PC.canonical_json(ref)) if acceptance["compare"] == "exact" else _subset(ref, projection)
        return {"outcome": "accepted" if match else "refuted",
                "details": {"envelope_consistent": True, "projection_matches": match, "compare": acceptance["compare"], "reference_kind": acceptance["reference_kind"]}}
    raise VerificationError("unsupported verifier")


def _subset(expected, actual):
    """Every expected key present and recursively contained; lists compared element-wise at equal length; scalars by type and value."""
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(k in actual and _subset(v, actual[k]) for k, v in expected.items())
    if isinstance(expected, list):
        return isinstance(actual, list) and len(expected) == len(actual) and all(_subset(e, a) for e, a in zip(expected, actual))
    return type(expected) is type(actual) and expected == actual


def _envelope_projection(env, tool_id):
    """-> (internally consistent known operator envelope?, comparable projection). Re-derives result_sha256 independently."""
    if not isinstance(env, dict) or env.get("schema") != ENVELOPE_SCHEMA or env.get("tool_id") != tool_id or env.get("status") not in ("ok", "refused"):
        return False, None
    man = env.get("manifest")
    if not isinstance(man, dict) or man.get("operator") != f"hive:tool:{tool_id}@1":
        return False, None
    ok = env["status"] == "ok"
    body = env.get("result") if ok else env.get("refusal")
    other = env.get("refusal") if ok else env.get("result")
    if not isinstance(body, dict) or other is not None or man.get("result_sha256") != _sha(body):
        return False, None
    if ok:
        return True, {"status": "ok", "result": body}
    return isinstance(body.get("code"), str), {"status": "refused", "refusal_code": body.get("code")}


def scope_for(store, *, verifier_id, artifact_id, artifact_revision, artifact_ref, input_refs=(), acceptance_ref):
    """Derived scope only; does not execute, issue or persist a verdict."""
    _active(verifier_id)
    PC.qualified_reference(artifact_id)
    _need(type(artifact_revision) is int and artifact_revision > 0, "invalid artifact revision")
    _need(isinstance(input_refs, (list, tuple)) and len(input_refs) == len(set(input_refs)), "invalid/duplicate input refs")
    acceptance = _artifact(store, acceptance_ref)
    output = _artifact(store, artifact_ref)
    pins = [_pin(store, r) for r in input_refs]
    _check(verifier_id, output, [dict(p, value=_artifact(store, p["ref"])) for p in pins], acceptance)
    return {"property": verifier_id, "artifact_id": artifact_id, "artifact_revision": artifact_revision,
            "artifact_sha256": artifact_ref[10:74], "acceptance": _pin(store, acceptance_ref), "inputs": pins}


def _derive(store, *, verifier_id, claim, artifact_ref, input_refs, acceptance_ref, producer_receipt_ref):
    _active(verifier_id)
    _need(isinstance(claim, dict) and not any(k in claim for k in ("verification", "markers")), "caller cannot supply verification or markers")
    # Validate origin/derivation before issuing authority. Existing VER, forged
    # OBS, propagated provenance and dream promotion need their own integrations.
    _need(claim.get("origin", {}).get("kind") in ("generated", "user", "unknown")
          and claim.get("derivation", {}).get("kind") in ("direct", "hypothesis"), "unsupported claim provenance")
    base = PC.validate_claim(claim)
    _need(base["evidence_ids"] == [], "caller evidence annotations are unsupported; owner derives evidence")
    scope = scope_for(store, verifier_id=verifier_id, artifact_id=base["artifact_id"],
                      artifact_revision=base["artifact_revision"], artifact_ref=artifact_ref,
                      input_refs=input_refs, acceptance_ref=acceptance_ref)
    _need(base["scope"] == scope and base["artifact_digest"] == scope["artifact_sha256"], "claim scope/digest mismatch")
    production = _production(store, producer_receipt_ref, artifact_ref=artifact_ref, artifact_id=base["artifact_id"],
                             artifact_revision=base["artifact_revision"], input_refs=input_refs)
    acceptance = _artifact(store, acceptance_ref)
    checked = _check(verifier_id, _artifact(store, artifact_ref), [{"ref": r, "value": _artifact(store, r)} for r in input_refs], acceptance)
    request = {"verifier_id": verifier_id, "claim": claim, "artifact_ref": artifact_ref,
               "input_refs": list(input_refs), "acceptance_ref": acceptance_ref, "producer_receipt_ref": producer_receipt_ref}
    _, registry_sha = _registry()
    evidence = {"request": request, "source_pins": _code_pins(), "registry_sha256": registry_sha,
                "production": production, "check": checked}
    identity = _sha(evidence)
    receipt_id = "hive:verdict:" + identity
    evidence_ids = ["hive:evidence:" + _sha(evidence)]
    receipt = {"id": receipt_id, "kind": "verdict", "issuer": ISSUER, "status": "active", "subject": base["claim_id"],
               "scope": scope, "artifact_id": base["artifact_id"], "artifact_revision": base["artifact_revision"],
               "artifact_digest": base["artifact_digest"], "evidence_ids": evidence_ids,
               "producer_lineage": production["producer_lineage"], "evaluator_lineage": "hive:evaluator:s05@v1",
               "method": "exact_scoped", "outcome": checked["outcome"], "verifier_id": verifier_id}
    final = dict(claim, evidence_ids=list(dict.fromkeys(base["evidence_ids"] + evidence_ids)),
                 verification={"verdict_id": receipt_id, "scope": scope, "method": "exact_scoped"})
    # This temporary resolver contains ONLY the result just derived here, never
    # caller mappings. Public authority() exclusively resolves persisted records.
    final = PC.validate_claim(final, authority=PC.AuthorityContext(lambda rid: receipt if rid == receipt_id else None))
    return {"schema": SCHEMA, "id": receipt_id, "receipt": receipt, "claim": final, "evidence": evidence}


def verify(store, *, verifier_id, claim, artifact_ref, input_refs=(), acceptance_ref, producer_receipt_ref):
    """Execute check, validate claim, journal immutable verdict. No outcome input.

    A failed property is a durable REF verdict. Unsupported/missing/counterfeit
    inputs raise and never create acceptance. Call with an existing host Store.
    Repeated/restarted identical issuance is idempotent (no event/artifact writes).
    """
    _need(isinstance(store, Store), "existing host Store required")
    body = _derive(store, verifier_id=verifier_id, claim=copy.deepcopy(claim), artifact_ref=artifact_ref,
                   input_refs=list(input_refs), acceptance_ref=acceptance_ref, producer_receipt_ref=producer_receipt_ref)
    key = PREFIX + body["id"]
    store.db.execute("BEGIN IMMEDIATE")
    try:
        if store.get(key) is not None:
            _need(_owned(store, key, EVENT) == body, "existing verdict identity conflict")
        else:
            store.commit_in_txn(key, fence=None, event_id="s05:" + body["id"], event_type=EVENT,
                                mutate=lambda row: row.update(body), job_id=key, create=True)
        store.db.execute("COMMIT")
    except BaseException:
        store.db.execute("ROLLBACK")
        raise
    return copy.deepcopy(body)


def verify_bound_step(store, job_id, step, output_name, *, verifier_id, acceptance_ref, input_refs=()):
    """Verify one JSON output of an already accepted canonical work-order step.

    Does not run tools or change job state. The output is snapshotted as canonical
    JSON in the existing Store. The claim explicitly addresses that snapshot;
    evidence also pins the original file's distinct byte digest and invocation.
    """
    from . import work_orders as W
    _need(isinstance(store, Store), "existing host Store required")
    job = store.get(W.JOB + job_id)
    _need(isinstance(job, dict), "producer job missing")
    current = job.get("steps", [])
    _need(type(step) is int and 1 <= step <= len(current), "unknown producer step")
    refs = [(ev.get("envelope") or {}).get("after_ref") for ev in store.events_after(job_id, 0, 1 << 30)
            if ev["event_type"] == "workorder.attempt_observed"]
    chosen = None
    # Pin the earliest owner observation of this exact accepted step/revision.
    # Later steps also snapshot it, but their job progress must not mint new verdicts.
    for ref in refs:
        historical = _artifact(store, ref)
        steps = historical.get("steps", [])
        if (step <= len(steps) and steps[step - 1] == current[step - 1] and steps[step - 1].get("accepted")
                and historical.get("definition_ref") == job.get("definition_ref")
                and historical.get("requirement_revision", 1) == job.get("requirement_revision", 1)):
            chosen = _producer_step(store, ref, job_id=job_id, step=step, output_name=output_name)
            break
    _need(chosen is not None, "no accepted executor-owned step")
    artifact_ref = store.put_artifact(chosen["value"])
    scope = scope_for(store, verifier_id=verifier_id, artifact_id=chosen["artifact_id"], artifact_revision=chosen["artifact_revision"],
                      artifact_ref=artifact_ref, input_refs=input_refs, acceptance_ref=acceptance_ref)
    claim = {"claim_id": "hive:claim:s05-" + _sha({"scope": scope, "producer": chosen["producer_receipt_ref"]}),
             "artifact_id": chosen["artifact_id"], "artifact_revision": chosen["artifact_revision"],
             "artifact_digest": artifact_ref[10:74], "origin": {"kind": "generated"},
             "derivation": {"kind": "direct"}, "scope": scope, "evidence_ids": []}
    return verify(store, verifier_id=verifier_id, claim=claim, artifact_ref=artifact_ref, input_refs=input_refs,
                  acceptance_ref=acceptance_ref, producer_receipt_ref=chosen["producer_receipt_ref"])


def read_verdict(store, receipt_id):
    """Read only, fail closed, and re-execute exact check against pinned inputs."""
    PC.qualified_reference(receipt_id, prefix="hive:verdict:")
    body = _owned(store, PREFIX + receipt_id, EVENT)
    _need(body.get("schema") == SCHEMA and body.get("id") == receipt_id, "wrong verdict schema/identity")
    try:
        evidence = body["evidence"]
        _need(evidence["source_pins"] == _code_pins(), "verifier source/dependency drift")
        _need(evidence["registry_sha256"] == _registry()[1], "verifier registry drift or revocation")
        expected = _derive(store, **evidence["request"])
        _need(expected == body, "counterfeit verdict or changed scoped evidence")
        return copy.deepcopy(body)
    except (KeyError, TypeError, PC.ContractError) as exc:
        raise VerificationError("malformed or inapplicable verdict evidence") from exc


def authority(store_or_root):
    """AuthorityContext from authenticated Store reads, no supplied mappings.

    A path resolver opens SQLite mode=ro for each resolution (no directory/WAL
    creation). An existing Store is read without mutating it. Missing/stale data
    returns None, making pantheon_contracts fail closed.
    """
    _need(isinstance(store_or_root, (Store, str, Path)), "Store or existing Store path required")

    def resolve(receipt_id):
        owned = not isinstance(store_or_root, Store)
        store = None
        try:
            if owned:
                from .selection_pipeline import open_readonly
                store = open_readonly(store_or_root)
            else:
                store = store_or_root
            return read_verdict(store, receipt_id)["receipt"]
        except (OSError, ValueError, KeyError):
            return None
        finally:
            if owned and store is not None:
                store.close()
    return PC.AuthorityContext(resolve)


def validate_stored_claim(store, claim):
    """Authenticate claim contents as well as its verdict applicability."""
    rid = claim.get("verification", {}).get("verdict_id")
    body = read_verdict(store, rid)
    _need(body["claim"] == claim, "claim differs from owner-validated assertion")
    return PC.validate_claim(claim, authority=authority(store))


def status(root, receipt_id=None):
    """Read-only projection; stale/refuted rows remain listed, never rewritten."""
    from .selection_pipeline import open_readonly
    own = not isinstance(root, Store)
    store = open_readonly(root) if own else root
    try:
        ids = [receipt_id] if receipt_id else [r[0][len(PREFIX):] for r in store.db.execute("SELECT key FROM kv WHERE key LIKE ? ORDER BY key", (PREFIX + "%",))]
        rows = []
        for rid in ids:
            try:
                body = read_verdict(store, rid)
                rows.append({"id": rid, "status": "active", "outcome": body["receipt"]["outcome"], "markers": body["claim"]["markers"]})
            except (ValueError, OSError, KeyError) as exc:
                rows.append({"id": rid, "status": "invalid", "outcome": "UNKNOWN", "reason": str(exc)})
        return {"verdicts": rows, "qualification": "UNKNOWN", "empirical_calibration": "UNSUPPORTED"}
    finally:
        if own:
            store.close()
