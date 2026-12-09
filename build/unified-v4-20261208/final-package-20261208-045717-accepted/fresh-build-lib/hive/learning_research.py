"""Research intake and conservative Pantheon projections over existing artifacts.

Fetched text is data. This module has no execution, fetch, promotion, or control
API. Trusted evaluator/supervisor identities must come from the existing frozen
comparison and authority registry, never from the candidate or fetched content.
"""
from copy import deepcopy
from datetime import datetime
import hashlib
import json
import re
from urllib.parse import urlsplit, urlunsplit, unquote

LEVELS = {"title", "abstract", "readme", "code_inspected", "ran_locally"}
SHA = re.compile(r"[0-9a-f]{64}\Z")
REF = re.compile(r"artifacts/([0-9a-f]{64})\.json\Z")
AGENDA = re.compile(r"[ABCDE][0-9]{2}\Z")
PREFIX = "learning/research/v2/"


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def identifier(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("research identifier is required")
    value = value.strip()
    arxiv = re.fullmatch(r"(?:arxiv:|https?://arxiv\.org/(?:abs|pdf)/)(\d{4}\.\d{4,5})(?:v\d+)?(?:\.pdf)?", value, re.I)
    if arxiv:
        return "arxiv:" + arxiv[1]
    github = re.fullmatch(r"(?:github:|https?://github\.com/)([\w.-]+)/([\w.-]+?)(?:\.git)?/?", value, re.I)
    if github:
        return "github:" + github[1].lower() + "/" + github[2].lower()
    url = urlsplit(value)
    doi = None
    if value.lower().startswith("doi:"):
        doi = value[4:].strip().split("#", 1)[0]
    elif url.scheme.lower() in {"https", "http"} and (url.hostname or "").lower() in {"doi.org", "dx.doi.org"} and not url.username and not url.password:
        doi = unquote(url.path.lstrip("/"))
    if doi is not None:
        if not re.fullmatch(r"10\.\d{4,9}/\S+", doi, re.I):
            raise ValueError("invalid DOI identifier")
        return "doi:" + doi.casefold()
    if value.startswith("agenda:") and AGENDA.fullmatch(value[7:]):
        return value
    url = urlsplit(value)
    if url.scheme in {"https", "http"} and url.hostname and not url.username and not url.password:
        # Queries may distinguish documents; preserve them. Fragment is a locator.
        return urlunsplit((url.scheme.lower(), url.netloc.lower(), url.path.rstrip("/"), url.query, ""))
    raise ValueError("unsupported research identifier")


def validate_record(record):
    if not isinstance(record, dict):
        raise ValueError("research record must be an object")
    item = deepcopy(record)
    item.setdefault("original_identifier", item.get("identifier"))
    item["identifier"] = identifier(item.get("identifier"))
    ids = item.get("agenda_ids")
    if not isinstance(ids, list) or not ids or any(not isinstance(i, str) or not AGENDA.fullmatch(i) for i in ids):
        raise ValueError("original agenda IDs are required")
    item["agenda_ids"] = sorted(set(ids))
    if item.get("verification_level") not in LEVELS:
        raise ValueError("verification level must describe actual evidence")
    if item.get("verification_origin") not in {"inherited", "observed"}:
        raise ValueError("separate inherited claims from fresh observation")
    item.setdefault("verified_on", None)
    if item["verified_on"] is not None:
        if not isinstance(item["verified_on"], str):
            raise ValueError("verified_on must be a timestamp or null")
        try:
            parsed = datetime.fromisoformat(item["verified_on"].replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("verified_on must be an ISO timestamp") from exc
        if parsed.tzinfo is None:
            raise ValueError("verified_on must include a timezone")
    if item["verification_origin"] == "observed" and item["verified_on"] is None:
        raise ValueError("fresh verification requires verified_on")
    if not isinstance(item.get("work_order_id"), str) or not item["work_order_id"]:
        raise ValueError("intake must link an existing work order")
    for key in ("disposition", "rights_status"):
        if not isinstance(item.get(key), str) or not item[key]:
            raise ValueError(f"missing {key}")
    refs = item.get("evidence_refs", [])
    if not isinstance(refs, list) or any(not isinstance(r, str) or not REF.fullmatch(r) for r in refs):
        raise ValueError("evidence refs must be immutable artifact hashes")
    if item["verification_origin"] == "observed" and not refs:
        raise ValueError("fresh verification requires evidence refs")
    runtime = item.get("runtime_receipt_ref")
    if runtime is not None and (not isinstance(runtime, str) or not REF.fullmatch(runtime)):
        raise ValueError("runtime receipt must be an immutable Store artifact reference")
    if item["verification_level"] == "ran_locally" and item["verification_origin"] == "observed":
        if not runtime or not isinstance(item.get("source_revision"), str) or not item["source_revision"].strip():
            raise ValueError("observed local execution requires a runtime receipt and pinned revision")
    item["schema_version"] = 2
    item["content_authority"] = "data_only"
    canonical(item)
    return item


def _verify_reproduction(store, item):
    if item["verification_level"] != "ran_locally" or item["verification_origin"] != "observed":
        return
    receipt = _receipt(store.read_artifact, item["runtime_receipt_ref"])
    if receipt.get("type") != "research_runtime" or identifier(receipt.get("source_identifier")) != item["identifier"]:
        raise ValueError("runtime receipt is not bound to this research source")
    if receipt.get("source_revision") != item["source_revision"]:
        raise ValueError("runtime receipt revision differs from observed source")
    if receipt.get("execution_state") not in {"completed", "failed"} or type(receipt.get("returncode")) is not int:
        raise ValueError("runtime receipt does not confirm an executed process")


def register(store, record):
    """Trusted intake only; append immutable versions using the existing Store."""
    item = validate_record(record)
    for ref in item.get("evidence_refs", []):
        store.read_artifact(ref)
    _verify_reproduction(store, item)
    key = PREFIX + hashlib.sha256(item["identifier"].encode()).hexdigest()
    store.db.execute("BEGIN IMMEDIATE")
    try:
        previous = store.get(key, {"identifier": item["identifier"], "agenda_ids": [], "versions": []})
        ref = store.put_artifact(item)
        versions = list(previous["versions"])
        if ref not in versions:
            versions.append(ref)
        index = {"identifier": item["identifier"], "agenda_ids": sorted(set(previous["agenda_ids"] + item["agenda_ids"])),
                 "versions": versions, "latest_ref": ref}
        store.set(key, index)
        keys = store.get(PREFIX + "index", [])
        if key not in keys:
            store.set(PREFIX + "index", sorted(keys + [key]))
        store.db.execute("COMMIT")
    except BaseException:
        store.db.execute("ROLLBACK")
        raise
    return {**index, "duplicate": ref in previous["versions"]}


def registry(store):
    """Works with ReadOnlyStore; this projection never initializes or writes."""
    result = []
    for key in store.get(PREFIX + "index", []):
        index = store.get(key)
        if not index:
            continue
        versions = []
        for ref in index["versions"]:
            try:
                value = store.read_artifact(ref)
                item = validate_record(value)
                _verify_reproduction(store, item)
                for evidence in item.get("evidence_refs", []):
                    store.read_artifact(evidence)
                versions.append({"ref": ref, "record": item,
                                 "status": "inherited_claim" if item["verification_origin"] == "inherited" else "observed_evidence"})
            except (OSError, ValueError, KeyError, TypeError):
                versions.append({"ref": ref, "record": None, "status": "unverified"})
        result.append({**index, "versions": versions})
    return result


def _receipt(read_artifact, ref):
    if not isinstance(ref, str) or not REF.fullmatch(ref):
        raise ValueError("missing receipt ref")
    raw = read_artifact(ref)
    # The trusted existing Store/ReadOnlyStore validates the raw on-disk hash
    # before returning parsed JSON. A raw-byte adapter is also supported.
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    if not isinstance(raw, bytes) or hashlib.sha256(raw).hexdigest() != REF.fullmatch(ref)[1]:
        raise ValueError("receipt hash does not match stored bytes")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("receipt is not an object")
    return value


def status(candidate, read_artifact, *, trusted_evaluators=(), trusted_supervisors=()):
    """Project a status solely from source-bound trusted receipts.

    This is a display decision, never authorization to activate a candidate.
    Identity allowlists are mandatory for positive labels and default empty.
    """
    result = {"candidate_id": candidate.get("candidate_id"), "status": "unverified",
              "source_digest": candidate.get("source_digest"), "evidence_refs": [], "reasons": []}
    requested = candidate.get("status", "proposed")
    if requested in {"proposed", "planned", "running", "working"}:
        result["status"] = "working" if requested in {"running", "working"} else "planned"
        return result
    try:
        if not isinstance(result["candidate_id"], str) or not result["candidate_id"]:
            raise ValueError("candidate identity missing")
        if not isinstance(result["source_digest"], str) or not SHA.fullmatch(result["source_digest"]):
            raise ValueError("candidate source digest missing")
        checked = _receipt(read_artifact, candidate.get("checker_ref"))
        if checked.get("type") != "independent_checker" or checked.get("evaluator_id") not in trusted_evaluators:
            raise ValueError("checker identity not in frozen trusted registry")
        if checked.get("evaluator_id") == candidate.get("proposed_by"):
            raise ValueError("checker is candidate author")
        for key in ("candidate_id", "source_digest"):
            if checked.get(key) != result[key]:
                raise ValueError("checker identity or source mismatch")
        result["evidence_refs"].append(candidate["checker_ref"])
        verdict = checked.get("verdict")
        if verdict == "failed":
            result["status"] = "rejected"
            return result
        if verdict == "inconclusive":
            result["status"] = "inconclusive"
            return result
        if verdict != "passed":
            raise ValueError("checker has no completed verdict")
        if requested not in {"accepted", "accepted_scoped", "active"}:
            result["status"] = "verified"
            return result
        promotion = _receipt(read_artifact, candidate.get("promotion_ref"))
        if promotion.get("type") != "promotion_decision" or promotion.get("decided_by") not in trusted_supervisors:
            raise ValueError("promotion is not from trusted supervisor")
        if promotion.get("decision") != "accepted_scoped" or not promotion.get("acceptance_scope"):
            raise ValueError("promotion has no explicit scoped acceptance")
        for key in ("candidate_id", "source_digest"):
            if promotion.get(key) != result[key]:
                raise ValueError("promotion identity or source mismatch")
        if candidate["checker_ref"] not in promotion.get("result_refs", []):
            raise ValueError("promotion does not cite checked result")
        # Resolve prerequisites as well: a deleted prereg/manifest downgrades UI.
        prereg = _receipt(read_artifact, promotion.get("prereg_ref"))
        manifest = _receipt(read_artifact, promotion.get("manifest_ref"))
        if prereg.get("type") != "preregistration" or manifest.get("type") != "manifest":
            raise ValueError("invalid prerequisite receipt types")
        if manifest.get("source_digest") != result["source_digest"]:
            raise ValueError("manifest source mismatch")
        result.update(status="accepted_scoped", acceptance_scope=deepcopy(promotion["acceptance_scope"]))
        result["evidence_refs"].extend([candidate["promotion_ref"], promotion["prereg_ref"], promotion["manifest_ref"]])
    except (OSError, KeyError, ValueError, TypeError) as exc:
        result["status"] = "unverified"
        result["reasons"].append(str(exc))
    return result
