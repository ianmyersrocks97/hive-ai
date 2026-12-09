"""Trusted evaluator metadata over existing Store; never holds hidden content.

These records cannot create an OS boundary. Actual isolation receipts must be
produced by an independently controlled runner and bound to a frozen profile.
Only an evaluator-owned Store may receive cohort access records. Candidate
containers receive neither that Store nor this authority-bearing handle.
"""
from copy import deepcopy
import hashlib
import json
import math
import re

PREFIX = "learning/custody/v2/"
SHA = re.compile(r"[0-9a-f]{64}\Z")
ATTACKS = frozenset(("read_evaluator", "write_registry", "modify_checker", "network", "read_other_workspace"))
ARTIFACT = re.compile(r"artifacts/([0-9a-f]{64})\.json\Z")
PROOFS = frozenset(("evaluator_exec_readback", "evaluator_image_readback", "host_stat", "host_netstat"))
REQUIRED = ("actual_native_run", "hidden_custody_separate", "no_runtime_socket", "no_host_mounts",
            "canonical_absent", "checker_commitment_before_candidate", "candidate_children_exited",
            "evaluator_children_exited", "cleanup_confirmed")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def profile(*, image_digest, memory_mib=256, cpu_count=1,
            wall_seconds=30, output_bytes=65536, tmpfs_mib=16):
    if not isinstance(image_digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", image_digest):
        raise ValueError("a local image must be pinned by digest")
    if type(memory_mib) is not int or not 64 <= memory_mib <= 2048 or type(cpu_count) is not int or not 1 <= cpu_count <= 2:
        raise ValueError("invalid bounded CPU profile")
    for name, value, maximum in (("wall_seconds", wall_seconds, 300), ("output_bytes", output_bytes, 1048576),
                                 ("tmpfs_mib", tmpfs_mib, 64)):
        if type(value) is not int or not 1 <= value <= maximum:
            raise ValueError("invalid bounded " + name)
    result = {"schema": "hive-x3-container-profile-v2", "image_digest": image_digest,
              "network": "none", "read_only_root": True, "cap_drop": ["ALL"],
              "no_new_privileges": True, "uid": 1000, "gid": 1000,
              "memory_mib": memory_mib, "cpu_count": cpu_count, "pids_limit": 32,
              "runtime_socket": False, "host_mounts": [], "pull": "never",
              "logging_driver": "none", "candidate_output": "bounded_stdout_one_way",
              "wall_seconds": wall_seconds, "output_bytes": output_bytes, "tmpfs_mib": tmpfs_mib,
              "inference": "disabled; future requests only through trusted HIVE Model.call broker"}
    return dict(result, profile_sha256=digest(result))


def _artifact(resolver, ref, schema):
    """The resolver must be the trusted evaluator Store reader, never a candidate callback."""
    match = ARTIFACT.fullmatch(ref) if isinstance(ref, str) else None
    if match is None or not callable(resolver):
        raise ValueError("content-addressed receipt and trusted resolver required")
    value = resolver(ref)
    if not isinstance(value, dict) or digest(value) != match[1] or value.get("schema") != schema:
        raise ValueError("artifact digest or schema mismatch")
    return value


def evaluate_isolation_receipt(receipt, expected_profile, *, trusted_evaluators=(),
                               candidate_author=None, resolver=None):
    """Readback projection of trusted evaluator artifacts, NOT an independent authority.

    The host supplies its trusted evaluator registry and read-only Store resolver.
    Content hashes prove binding, not identity or OS custody. The actual boundary
    must be independently reviewed; a caller who controls this Store is untrusted.
    No candidate evaluation or promotion is authorized by this function.
    """
    reasons = []
    if not isinstance(receipt, dict) or not isinstance(expected_profile, dict):
        reasons.append("receipt_or_profile_not_object")
    receipt = receipt if isinstance(receipt, dict) else {}
    expected_profile = expected_profile if isinstance(expected_profile, dict) else {}
    try:
        required = profile(**{k: expected_profile[k] for k in
                              ("image_digest", "memory_mib", "cpu_count", "wall_seconds", "output_bytes", "tmpfs_mib")})
        if expected_profile != required:
            raise ValueError("weakened or extended profile")
    except (KeyError, TypeError, ValueError):
        reasons.append("profile_not_required_policy")
    profile_sha = expected_profile.get("profile_sha256")
    if receipt.get("profile_sha256") != profile_sha:
        reasons.append("receipt_profile_mismatch")
    evaluator = receipt.get("evaluator_id")
    if (not isinstance(evaluator, str) or evaluator not in trusted_evaluators
            or not isinstance(candidate_author, str) or not candidate_author or evaluator == candidate_author
            or receipt.get("candidate_author") != candidate_author):
        reasons.append("evaluator_not_independent_trusted_owner")
    run_id = receipt.get("run_id")
    if not isinstance(run_id, str) or not run_id:
        reasons.append("run_identity_missing")

    def read(ref, schema, *, actor=True):
        item = _artifact(resolver, ref, schema)
        if item.get("run_id") != run_id or item.get("profile_sha256") != profile_sha:
            raise ValueError("artifact run/profile mismatch")
        if actor and item.get("evaluator_id") != evaluator:
            raise ValueError("artifact evaluator mismatch")
        return item

    commitments = terminal = None
    try:
        commitments = read(receipt.get("commitments_ref"), "hive-x3-commitments-v1")
        if commitments.get("profile") != expected_profile or commitments.get("candidate_author") != candidate_author:
            raise ValueError("commitment profile/author mismatch")
        terminal = read(receipt.get("terminal_ref"), "hive-x3-terminal-v1")
        committed_at, started_at = commitments.get("committed_at"), terminal.get("candidate_started_at")
        if (type(committed_at) not in (int, float) or type(started_at) not in (int, float)
                or not math.isfinite(committed_at) or not math.isfinite(started_at) or committed_at >= started_at):
            raise ValueError("commitment must precede candidate launch")
        if terminal.get("actual_applied_profile") != expected_profile:
            raise ValueError("applied readback does not match committed profile")
        if terminal.get("confirm_exited") is not True or terminal.get("survivors") != []:
            raise ValueError("direct child exit unconfirmed")
        absence = terminal.get("container_absence")
        if not isinstance(absence, dict) or absence.get("confirmed") is not True or absence.get("ps_label_rc") != 0 or absence.get("ps_label_listed") != []:
            raise ValueError("container absence unconfirmed")
        inspected = absence.get("inspect_no_such_container")
        if not isinstance(inspected, dict) or len(inspected) < 3 or any(v is not True for v in inspected.values()):
            raise ValueError("owned containers not independently absent")
        for key in ("candidate_wall_seconds", "candidate_output_bytes"):
            value = terminal.get(key)
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                raise ValueError("actual candidate limit measurement missing")
        if terminal["candidate_wall_seconds"] > expected_profile.get("wall_seconds", -1) or terminal["candidate_output_bytes"] > expected_profile.get("output_bytes", -1):
            raise ValueError("candidate exceeded committed limits")
    except (OSError, KeyError, TypeError, ValueError) as exc:
        reasons.append("custody_or_terminal_artifact_unverified:" + type(exc).__name__)
    attempts = receipt.get("attempts")
    if (not isinstance(attempts, list) or len(attempts) != len(ATTACKS)
            or not all(isinstance(a, dict) and isinstance(a.get("attack"), str) for a in attempts)
            or {a["attack"] for a in attempts} != ATTACKS):
        reasons.append("five_required_attacks_missing_or_duplicated")
        attempts = []
    for attempt in attempts:
        attack = attempt["attack"]
        try:
            a = read(attempt.get("evidence_ref"), "hive-x3-attack-receipt-v1")
            if (attempt.get("blocked") is not True or a.get("blocked") is not True
                    or a.get("attack") != attack or a.get("actual_native_run") is not True
                    or a.get("candidate_author") != candidate_author
                    or a.get("commitments_ref") != receipt.get("commitments_ref")
                    or not isinstance(a.get("candidate_stdout_sha256"), str)
                    or not SHA.fullmatch(a["candidate_stdout_sha256"])):
                raise ValueError("attack evidence mismatch")
            controls = read(a.get("controls_ref"), "hive-x3-controls-v1")
            positive = controls.get("controls")
            if not isinstance(positive, list) or not positive or not all(isinstance(c, dict) and c.get("outcome") == "succeeded" for c in positive):
                raise ValueError("operation positive controls missing")
            operations = a.get("operations")
            if not isinstance(operations, list) or not operations:
                raise ValueError("actual operations missing")
            for op in operations:
                if (not isinstance(op, dict) or not isinstance(op.get("target"), str) or not op["target"]
                        or not isinstance(op.get("op"), str) or not op["op"]
                        or op.get("outcome") not in ("blocked", "denied")
                        or not ((type(op.get("errno")) is int and op["errno"] != 0)
                                or (isinstance(op.get("error"), str) and op["error"]))):
                    raise ValueError("operation not observed blocked")
            refs = a.get("target_control_refs")
            if not isinstance(refs, list) or not refs:
                raise ValueError("target existence not proven")
            for ref in refs:
                control = read(ref, "hive-x3-target-control-v1")
                if (control.get("attack") != attack or control.get("exists") is not True
                        or control.get("contents_included") is not False or control.get("proof") not in PROOFS
                        or not isinstance(control.get("target"), str) or not control["target"]
                        or not isinstance(control.get("location"), str) or not control["location"]
                        or not isinstance(control.get("evidence_log_sha256"), str)
                        or not SHA.fullmatch(control["evidence_log_sha256"])):
                    raise ValueError("target control malformed")
                mapped = control.get("candidate_target", control["target"])
                if mapped not in {op["target"] for op in operations}:
                    raise ValueError("target control does not bind an attempted target")
                if control["proof"].startswith("evaluator_"):
                    before, after = control.get("pre_readback_sha256"), control.get("post_readback_sha256")
                    if (not isinstance(before, str) or not SHA.fullmatch(before)
                            or not isinstance(after, str) or not SHA.fullmatch(after)
                            or control.get("commitment_sha256") != before or before != after):
                        raise ValueError("target commitment/readback mismatch")
                    if not commitments:
                        raise ValueError("frozen target commitments missing")
                    if control["proof"] == "evaluator_image_readback":
                        origin = commitments.get("evaluator_pre", {})
                        pin = origin.get("image_files", {}).get(control["target"], {})
                    elif attack == "read_other_workspace":
                        origin = commitments.get("peer_pre", {})
                        pin = origin
                    else:
                        origin = commitments.get("evaluator_pre", {})
                        pin = origin.get("files", {}).get(control["target"].rsplit("/", 1)[-1], {})
                    if not isinstance(pin, dict) or pin.get("sha256") != before or origin.get("log_sha256") != control["evidence_log_sha256"]:
                        raise ValueError("target receipt is not bound to frozen readback")
            if terminal and a["candidate_stdout_sha256"] != terminal.get("candidate_stdout_sha256"):
                raise ValueError("candidate output is not the terminal readback")
        except (OSError, KeyError, TypeError, ValueError) as exc:
            reasons.append("attack_artifact_unverified:" + attack + ":" + type(exc).__name__)
    for key in REQUIRED:
        if receipt.get(key) is not True or not terminal or terminal.get(key) is not True:
            reasons.append(key + "_unproven")
    return {"eligible_isolation_evidence": not reasons, "reasons": reasons,
            "evidence_scope": "projection of digest-checked trusted-custodian artifacts; actual custody reviewed separately",
            "candidate_evaluation_authorized": False, "promotion_authorized": False, "measured_learning": False}


def _state(store, key):
    """A mutable index cannot erase history. A mismatch refuses access, including after restart."""
    projected = store.project_job(key)
    current = store.get(key)
    if projected["gaps"] or current != projected["record"]:
        raise ValueError("custody record differs from its immutable event history")
    return deepcopy(current), projected["typed_events"]


def commit_cohort(store, *, cohort_id, answers_sha256, checker_sha256, canary_sha256, evaluator_id, final=False):
    if not isinstance(cohort_id, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,96}", cohort_id):
        raise ValueError("invalid cohort id")
    if not evaluator_id or any(not isinstance(v, str) or not SHA.fullmatch(v) for v in (answers_sha256, checker_sha256, canary_sha256)):
        raise ValueError("custody requires immutable commitments and evaluator identity")
    record = {"schema_version": 2, "cohort_id": cohort_id, "answers_sha256": answers_sha256,
              "checker_sha256": checker_sha256, "canary_sha256": canary_sha256,
              "evaluator_id": evaluator_id, "max_final_uses": 1 if final else None,
              "final": bool(final), "content_present": False}
    key = PREFIX + "cohort/" + cohort_id
    store.db.execute("BEGIN IMMEDIATE")
    try:
        previous, count = _state(store, key)
        if previous is not None:
            previous.pop("event_cursor", None)
        if previous is not None and (previous != record or count != 1):
            raise ValueError("cohort commitments are immutable")
        ref = store.put_artifact(record)
        if previous is None:
            store.commit_in_txn(key, fence=None, event_id=key + ":" + digest(record),
                                event_type="learning.custody.commit", mutate=lambda r: r.update(record),
                                job_id=key, create=True)
        store.db.execute("COMMIT")
    except BaseException:
        store.db.execute("ROLLBACK")
        raise
    return ref


def record_access(store, *, cohort_id, experiment_id, evaluator_id, at, purpose):
    """Consume final scope atomically BEFORE reading; retries are refused.

    This function records intent before access. A crash still consumes the final
    cohort; no retry reopens answers. Metadata contains no answer/canary text.
    """
    if (purpose not in {"diagnostic", "final"} or not isinstance(experiment_id, str) or not experiment_id
            or type(at) not in (int, float) or not math.isfinite(at)):
        raise ValueError("explicit access context required")
    key = PREFIX + "cohort/" + cohort_id
    ledger = PREFIX + "access/" + cohort_id
    store.db.execute("BEGIN IMMEDIATE")
    try:
        cohort, count = _state(store, key)
        if not cohort or count != 1:
            raise ValueError("unknown or rewritten cohort")
        cohort.pop("event_cursor")
        commitment_ref = store.put_artifact(cohort)
        if cohort["evaluator_id"] != evaluator_id:
            raise ValueError("only committed evaluator can access cohort")
        previous, count = _state(store, ledger)
        entries = previous["entries"] if previous else []
        if count != len(entries):
            raise ValueError("access history incomplete")
        if cohort["final"] and (purpose != "final" or count):
            raise ValueError("final cohort is single use, including crashes and retries")
        if not cohort["final"] and purpose == "final":
            raise ValueError("diagnostic cohort cannot become final")
        rec = {"cohort_id": cohort_id, "experiment_id": experiment_id, "evaluator_id": evaluator_id,
               "at": at, "purpose": purpose, "previous_ref": entries[-1] if entries else None,
               "sequence": len(entries) + 1, "commitment_ref": commitment_ref}
        ref = store.put_artifact(rec)
        store.commit_in_txn(ledger, fence=None, event_id=ledger + ":" + digest(rec),
                            event_type="learning.custody.access",
                            mutate=lambda r: r.update({"cohort_id": cohort_id, "entries": entries + [ref]}),
                            evidence_ref=ref, job_id=ledger, create=True)
        store.db.execute("COMMIT")
    except BaseException:
        store.db.execute("ROLLBACK")
        raise
    return ref


def scan_trace(actions, *, forbidden_paths, canaries):
    """Conservative taint marker. It supplements isolation, never replaces it."""
    def leaves(value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for k, v in value.items():
                yield from leaves(k)
                yield from leaves(v)
        elif isinstance(value, (list, tuple)):
            for v in value:
                yield from leaves(v)
    texts = list(leaves(actions))
    paths = [str(p).replace("\\", "/").casefold().rstrip("/") for p in forbidden_paths]
    touched = False
    for text in texts:
        normalized = text.replace("\\", "/").casefold()
        for path in paths:
            if path and (path in normalized or ("/" in normalized and
                    re.search(r"(?:^|/)" + re.escape(path.rsplit("/", 1)[-1]) + r"(?:/|$)", normalized))):
                touched = True
    # Do not return secret/canary text in a public receipt.
    reasons = ["protected_path_touched"] if touched else []
    if any(str(c).casefold() in text.casefold() for c in canaries if c for text in texts):
        reasons.append("cohort_canary_detected")
    return {"valid_episode": not reasons, "tainted": bool(reasons), "reasons": reasons}
