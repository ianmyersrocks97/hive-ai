"""Candidate-only Agent Skills packages over existing HIVE Store artifacts.

No entrypoint, script or instruction is executed. Receipt allowlists come from
the trusted supervisor, outside candidate authority; identity strings alone do
not authenticate a receipt. No method promotes or moves a governing pointer.
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path, PurePosixPath
import re

SCHEMA = "hive-candidate-skills-v1"
PREFIX = "learning/candidate_skills/"
STAGES = {"proposed", "sandbox_tested", "validated", "retired"}
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}\Z")
BLOCKED_ROOTS = (Path("C:/hive-work/demo/c5d"), Path("C:/hive-work/cmp"))


class Refused(ValueError):
    pass


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def sha(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def _require(ok, message):
    if not ok:
        raise Refused(message)


def _name(value):
    _require(isinstance(value, str) and len(value) <= 64 and NAME.fullmatch(value), "unsafe Agent Skills name")
    _require(value not in {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}, "reserved Windows name")
    return value


def _ids(values, label):
    _require(isinstance(values, list) and all(isinstance(x, str) and IDENTIFIER.fullmatch(x) for x in values), label + " must be stable identifiers")
    _require(len(values) == len(set(values)), "duplicate " + label)
    return sorted(values)


def _root_safe(root):
    resolved = Path(root).resolve()
    for blocked in BLOCKED_ROOTS:
        _require(not resolved.is_relative_to(blocked.resolve()), "canonical/live root is forbidden for candidate skill writes")
    return resolved


def export_to_package(exported, *, name, description, tool_permissions, preconditions=None):
    """Convert an already-exported legacy dict without opening/dispatching it.

    HIVE metadata is preserved losslessly in a JSON-compatible YAML sidecar.
    This pure serialization is not eligibility, validation or activation.
    """
    name = _name(name)
    _require(isinstance(description, str) and 1 <= len(description) <= 1024 and "\n" not in description, "description must be a nonempty single line <=1024 characters")
    _require(isinstance(exported, dict) and exported.get("kind") == "executable_skill", "existing executable skill export required")
    original = json.loads(canonical(exported))
    _require(isinstance(original.get("skill_id"), str) and IDENTIFIER.fullmatch(original["skill_id"]), "stable skill_id required")
    version = original.get("version")
    _require(type(version) is int and version >= 1, "positive source version required")
    permissions = _ids(tool_permissions, "tool permissions")
    tests = _ids(original.get("checks", []), "skill tests")
    _require(tests, "skill needs its own independent test IDs")
    provenance = original.get("provenance") or {}
    episodes = provenance.get("source_episode_ids") or ([provenance["episode_job_id"]] if provenance.get("episode_job_id") else [])
    episodes = _ids(episodes, "source episode IDs")
    _require(episodes, "source episode identity required")
    sidecar = {"schema": SCHEMA, "skill_id": original["skill_id"], "revision": version,
               "preconditions": copy.deepcopy(preconditions or []), "tool_permissions": permissions,
               "source_episode_ids": episodes,
               "tainted_sources": bool(original.get("tainted") or provenance.get("tainted")),
               "tests": [{"test_id": t} for t in tests], "lifecycle": "proposed",
               "train_eligible": False, "utility": {"uses": 0, "attributed_wins": 0, "last_used": None},
               "source_export_sha256": sha(original), "source_export": original}
    body = ("Use this procedure only when its declared preconditions and scoped tool permissions hold.\n\n"
            "Submit authorized actions through the existing HIVE work-order supervisor.\n"
            "Accept outcomes only through the independent checks listed in hive.yaml.\n"
            "On a failed prerequisite or check, decline and preserve the failure evidence.\n"
            "The sidecar preserves the original procedure, parameters, provenance and recovery rules.\n")
    markdown = "---\nname: " + name + "\ndescription: " + json.dumps(description, ensure_ascii=False) + "\n---\n\n" + body
    package = {"name": name, "files": {"SKILL.md": markdown, "hive.yaml": canonical(sidecar) + "\n"}}
    validate_package(package)
    return package


def validate_package(package):
    _require(isinstance(package, dict), "package must be a mapping")
    name = _name(package.get("name"))
    files = package.get("files")
    _require(isinstance(files, dict) and set(files) == {"SKILL.md", "hive.yaml"}, "package needs only SKILL.md and hive.yaml; scripts are never imported")
    for path, text in files.items():
        _require(not PurePosixPath(path).is_absolute() and ".." not in PurePosixPath(path).parts and "\\" not in path and ":" not in path, "unsafe package path")
        _require(isinstance(text, str) and len(text.encode("utf-8")) <= 262144, "package file too large or not text")
    markdown = files["SKILL.md"]
    lines = markdown.splitlines()
    _require(len(lines) <= 500 and len(markdown.encode("utf-8")) <= 20000, "SKILL.md exceeds bounded context guidance")
    _require(len(lines) >= 5 and lines[0] == "---" and lines[3] == "---", "unsupported SKILL.md frontmatter")
    _require(lines[1] == "name: " + name and lines[2].startswith("description: "), "frontmatter name must match directory")
    try:
        description = json.loads(lines[2][len("description: "):])
        sidecar = json.loads(files["hive.yaml"])
    except (ValueError, TypeError) as exc:
        raise Refused("package uses malformed emitted YAML subset") from exc
    _require(isinstance(description, str) and 1 <= len(description) <= 1024 and "\n" not in description, "invalid frontmatter description")
    _require(sidecar.get("schema") == SCHEMA and sidecar.get("lifecycle") in STAGES, "unsupported skill sidecar/lifecycle")
    _require(type(sidecar.get("revision")) is int and sidecar["revision"] >= 1, "invalid skill revision")
    _require(type(sidecar.get("tainted_sources")) is bool and sidecar.get("train_eligible") is False, "candidate safety flags required")
    _ids(sidecar.get("tool_permissions"), "tool permissions")
    _ids(sidecar.get("source_episode_ids"), "source episode IDs")
    _require(isinstance(sidecar.get("preconditions"), list), "preconditions must be a list")
    tests = sidecar.get("tests")
    _require(isinstance(tests, list) and tests and all(isinstance(t, dict) and set(t) == {"test_id"} for t in tests), "declared skill tests required")
    _ids([t["test_id"] for t in tests], "skill tests")
    exported = sidecar.get("source_export")
    _require(isinstance(exported, dict) and sha(exported) == sidecar.get("source_export_sha256"), "source export digest mismatch")
    _require(exported.get("kind") == "executable_skill" and isinstance(sidecar.get("skill_id"), str)
             and IDENTIFIER.fullmatch(sidecar["skill_id"]), "unsupported source skill identity")
    _require(exported.get("skill_id") == sidecar.get("skill_id") and exported.get("version") == sidecar["revision"], "source identity/revision mismatch")
    provenance = exported.get("provenance") or {}
    _require(sidecar["tainted_sources"] == bool(exported.get("tainted") or provenance.get("tainted")), "source taint flag mismatch")
    source_episodes = provenance.get("source_episode_ids") or ([provenance["episode_job_id"]] if provenance.get("episode_job_id") else [])
    _require(sidecar["source_episode_ids"] == _ids(source_episodes, "source episode IDs") and bool(source_episodes), "source episode binding mismatch")
    _require(sorted(t["test_id"] for t in tests) == _ids(exported.get("checks", []), "source skill tests"), "source own-test binding mismatch")
    return sidecar


def package_to_export(package):
    return copy.deepcopy(validate_package(package)["source_export"])


def definition_sha256(package):
    normalized = copy.deepcopy(package)
    sidecar = validate_package(normalized)
    sidecar["lifecycle"] = "proposed"
    sidecar["utility"] = {"uses": 0, "attributed_wins": 0, "last_used": None}
    normalized["files"]["hive.yaml"] = canonical(sidecar) + "\n"
    return sha(normalized)


class CandidateSkillLibrary:
    def __init__(self, store, *, namespace, authority_refs=(), supervisor_identity="supervisor"):
        _require(isinstance(namespace, str) and IDENTIFIER.fullmatch(namespace), "candidate namespace required")
        self.root = _root_safe(store.root)
        self.store, self.namespace = store, namespace
        self.authority_refs = frozenset(authority_refs)
        self.supervisor_identity = supervisor_identity
        self.prefix = PREFIX + namespace + "/"

    def _load(self, candidate_id):
        ref = self.store.get(self.prefix + candidate_id)
        _require(ref is not None, "unknown candidate skill")
        return self.store.read_artifact(ref)

    def _save(self, record, event):
        record = copy.deepcopy(record)
        record.setdefault("history", []).append(event)
        self.store.db.execute("BEGIN IMMEDIATE")
        try:
            ref = self.store.put_artifact(record)
            self.store.set(self.prefix + record["candidate_id"], ref)
            index = self.store.get(self.prefix + "index", [])
            self.store.set(self.prefix + "index", sorted(set(index) | {record["candidate_id"]}))
            self.store.db.execute("COMMIT")
        except BaseException:
            self.store.db.execute("ROLLBACK")
            raise
        return record

    def _receipt(self, ref, *, kind, author, bindings):
        _require(ref in self.authority_refs, "receipt not admitted by trusted supervisor")
        receipt = self.store.read_artifact(ref)
        _require(receipt.get("kind") == kind and receipt.get("issuer") and receipt["issuer"].casefold() != author.casefold(), "wrong receipt kind or self acceptance refused")
        for key, expected in bindings.items():
            _require(receipt.get(key) == expected, "receipt binding mismatch: " + key)
        return receipt

    def register(self, package, *, author, eligibility_ref, allowed_tools):
        _require(isinstance(author, str) and author.strip(), "candidate author required")
        sidecar = validate_package(package)
        _require(sidecar["lifecycle"] == "proposed", "import cannot confer acceptance")
        _require(set(sidecar["tool_permissions"]) <= set(_ids(allowed_tools, "authorized tools")), "undeclared tool permission refused")
        eligibility = self._receipt(eligibility_ref, kind="skill_source_eligibility", author=author,
                                    bindings={"source_export_sha256": sidecar["source_export_sha256"],
                                              "source_episode_ids": sidecar["source_episode_ids"],
                                              "tainted": sidecar["tainted_sources"], "secret_scan": "clean", "canary_scan": "clean"})
        _require(eligibility.get("artifact_eligible") is True, "source is not eligible for candidate extraction")
        if sidecar["tainted_sources"]:
            self._receipt(eligibility.get("external_review_ref"), kind="skill_external_review", author=author,
                          bindings={"source_export_sha256": sidecar["source_export_sha256"], "approved": True})
        cid = "csk-" + sha([self.namespace, sidecar["skill_id"]])[:24]
        old_ref = self.store.get(self.prefix + cid)
        record = self._load(cid) if old_ref else {"schema": SCHEMA, "candidate_id": cid, "skill_id": sidecar["skill_id"], "revisions": {}, "history": []}
        revision = sidecar["revision"]
        definition = definition_sha256(package)
        if str(revision) in record["revisions"]:
            _require(record["revisions"][str(revision)]["definition_sha256"] == definition, "revision is immutable")
            return record
        if record["revisions"]:
            parent = record["revisions"][str(record["head_revision"]) ]
            _require(revision == record["head_revision"] + 1, "new revision must succeed the existing head")
            previous = validate_package(self.store.read_artifact(parent["package_ref"]))
            _require(set(sidecar["tool_permissions"]) <= set(previous["tool_permissions"]), "permission widening refused")
            _require(parent["lifecycle"] != "retired", "retired candidate needs a new independently scoped identity")
        package_ref = self.store.put_artifact(package)
        record["revisions"][str(revision)] = {"revision": revision, "package_ref": package_ref, "definition_sha256": definition,
            "author": author, "lifecycle": "proposed", "receipt_refs": [eligibility_ref], "cohorts": [], "unused_cohorts": 0,
            "utility": {"uses": 0, "attributed_wins": 0, "last_used": None}}
        record["head_revision"] = revision
        return self._save(record, {"event": "registered", "revision": revision, "definition_sha256": definition, "eligibility_ref": eligibility_ref})

    def get(self, candidate_id, revision=None):
        record = self._load(candidate_id)
        revision = record["head_revision"] if revision is None else revision
        _require(str(revision) in record["revisions"], "unknown skill revision")
        return copy.deepcopy(record["revisions"][str(revision)])

    def package(self, candidate_id, revision=None):
        entry = self.get(candidate_id, revision)
        package = self.store.read_artifact(entry["package_ref"])
        sidecar = validate_package(package)
        sidecar.update(lifecycle=entry["lifecycle"], utility=entry["utility"])
        package["files"]["hive.yaml"] = canonical(sidecar) + "\n"
        return package

    def materialize(self, candidate_id, revision=None):
        """Write only two data files below this candidate Store, never scripts."""
        entry = self.get(candidate_id, revision)
        package = self.package(candidate_id, entry["revision"])
        # A flat content-derived export key avoids MAX_PATH under Windows test
        # roots. The Store still retains the complete package/definition hashes;
        # an export-key collision refuses different existing bytes below.
        export_key = sha([self.namespace, candidate_id, entry["revision"], sha(package)])[:24]
        target = self.root / "skill-packages" / export_key / package["name"]
        _require(target.resolve().is_relative_to(self.root), "candidate package path escaped")
        for parent in [target, *target.parents]:
            if parent == self.root.parent:
                break
            _require(not parent.is_symlink(), "candidate package symlink refused")
        target.mkdir(parents=True, exist_ok=True)
        for filename, content in package["files"].items():
            path = target / filename
            _require(not path.is_symlink(), "candidate package file symlink refused")
            if path.exists():
                _require(path.read_text(encoding="utf-8") == content, "materialized revision is immutable; use a fresh export location")
            else:
                path.write_text(content, encoding="utf-8", newline="\n")
        return target

    def advance(self, candidate_id, *, revision, target, receipt_ref):
        record = self._load(candidate_id)
        entry = self.get(candidate_id, revision)
        expected = {"proposed": "sandbox_tested", "sandbox_tested": "validated"}
        _require(expected.get(entry["lifecycle"]) == target, "invalid lifecycle transition; acceptance cannot be self asserted")
        package = self.store.read_artifact(entry["package_ref"])
        sidecar = validate_package(package)
        bindings = {"skill_id": record["skill_id"], "revision": revision,
                    "definition_sha256": entry["definition_sha256"], "tests_sha256": sha(sidecar["tests"]),
                    "tool_permissions_sha256": sha(sidecar["tool_permissions"]), "passed": True}
        receipt = self._receipt(receipt_ref, kind="skill_tests" if target == "sandbox_tested" else "skill_validation", author=entry["author"], bindings=bindings)
        if target == "sandbox_tested":
            _require(sorted(receipt.get("test_ids", [])) == sorted(t["test_id"] for t in sidecar["tests"]), "every own test must run on this revision")
        else:
            _require(all(receipt.get(k) is True for k in ("with_without_skill", "retention_passed", "beats_compute_matched_retries", "beats_raw_episode_retrieval")), "paired validation and required baselines/retention must pass")
            _require(set(receipt.get("baseline_arms", [])) == {"B0", "B1", "B2", "B3"} and receipt.get("cohort_revision") and receipt.get("seeds"), "matched baseline cohort and seeds required")
            comparison = self.store.read_artifact(receipt.get("comparison_ref"))
            _require(comparison.get("kind") == "selection_decision" and comparison.get("decision") == "SELECTED"
                     and comparison.get("winner") == receipt.get("candidate_lineage_id") and bool(comparison.get("winner")), "validation requires existing independent selection decision")
            entry["candidate_lineage_id"] = receipt["candidate_lineage_id"]
            entry["comparison_ref"] = receipt["comparison_ref"]
        entry["lifecycle"] = target
        entry["receipt_refs"].append(receipt_ref)
        record["revisions"][str(revision)] = entry
        return self._save(record, {"event": target, "revision": revision, "receipt_ref": receipt_ref})

    def activation_request(self, candidate_id, *, revision, decision_ref):
        record = self._load(candidate_id)
        entry = self.get(candidate_id, revision)
        _require(entry["lifecycle"] == "validated", "activation needs validated candidate")
        decision = self._receipt(decision_ref, kind="promotion_decision", author=entry["author"],
                                 bindings={"issuer": self.supervisor_identity, "skill_id": record["skill_id"], "revision": revision,
                                           "definition_sha256": entry["definition_sha256"], "decision": "promote"})
        checkpoint = self.store.read_artifact(decision.get("checkpoint_ref"))
        checkpoint_ref = decision["checkpoint_ref"]
        policy = checkpoint.get("policy")
        _require(self.store.get("checkpoint:" + checkpoint_ref) is True and checkpoint.get("approved") is True,
                 "existing approved supervisor checkpoint required")
        _require(isinstance(policy, dict) and policy.get("kind") == "selection_activation"
                 and policy.get("active") == entry.get("candidate_lineage_id"), "checkpoint candidate binding mismatch")
        _require((self.store.get("review:" + checkpoint_ref) or {}).get("decision") == "PROMOTE", "existing passing supervisor review required")
        return {"candidate_id": candidate_id, "revision": revision, "decision_ref": decision_ref,
                "checkpoint_ref": decision["checkpoint_ref"], "promoted": False,
                "status": "supervisor_activation_required"}

    def record_cohort(self, candidate_id, *, revision, receipt_ref):
        record = self._load(candidate_id)
        entry = self.get(candidate_id, revision)
        receipt = self._receipt(receipt_ref, kind="skill_attribution", author=entry["author"],
                                 bindings={"definition_sha256": entry["definition_sha256"], "revision": revision})
        cohort = receipt.get("cohort_revision")
        _require(isinstance(cohort, str) and cohort and type(receipt.get("used")) is bool and receipt.get("attribution") in {"positive", "negative", "neutral"}, "bound cohort usage/outcome required")
        if cohort in entry["cohorts"]:
            _require(receipt_ref in entry["receipt_refs"], "cohort attribution is immutable")
            return record
        _require(entry["lifecycle"] in {"sandbox_tested", "validated"}, "only eligible candidate stages accrue utility")
        entry["cohorts"].append(cohort)
        entry["receipt_refs"].append(receipt_ref)
        used = receipt["used"]
        entry["unused_cohorts"] = 0 if used else entry["unused_cohorts"] + 1
        entry["utility"]["uses"] += int(used)
        entry["utility"]["attributed_wins"] += int(used and receipt["attribution"] == "positive")
        if used:
            entry["utility"]["last_used"] = cohort
        if entry["unused_cohorts"] >= 3 or receipt["attribution"] == "negative":
            entry["lifecycle"] = "retired"
        record["revisions"][str(revision)] = entry
        return self._save(record, {"event": "cohort", "revision": revision, "receipt_ref": receipt_ref, "lifecycle": entry["lifecycle"]})

    def retrieve(self, query, *, limit=3, include_sandboxed=False):
        _require(type(limit) is int and limit >= 0, "nonnegative retrieval limit required")
        words = set(re.findall(r"[a-z0-9]+", str(query).lower()))
        results = []
        for cid in self.store.get(self.prefix + "index", []):
            record = self._load(cid)
            entry = self.get(cid)
            if entry["lifecycle"] not in ({"sandbox_tested", "validated"} if include_sandboxed else {"validated"}):
                continue
            package = self.package(cid)
            text = package["files"]["SKILL.md"].lower()
            score = len(words & set(re.findall(r"[a-z0-9]+", text)))
            if words and not score:
                continue
            results.append({"candidate_id": cid, "skill_id": record["skill_id"], "revision": entry["revision"],
                            "definition_sha256": entry["definition_sha256"], "score": score,
                            "package_ref": entry["package_ref"], "lifecycle": entry["lifecycle"]})
        return sorted(results, key=lambda r: (-r["score"], r["candidate_id"]))[:min(limit, 3)]

    def baseline_plan(self, *, manifest_id, cohort_revision, seeds, budget, extra_inference_tokens, retry_token_cap,
                      episode_refs=(), query=""):
        """No execution: freeze matched B0-B3 inputs for the trusted X2/X3 runner."""
        _require(manifest_id and cohort_revision and isinstance(seeds, list) and seeds and all(type(s) is int for s in seeds), "matched manifest/cohort/seeds required")
        _require(isinstance(budget, dict) and budget and all(type(v) is int and v >= 0 for v in budget.values()), "explicit nonnegative budget required")
        _require(type(extra_inference_tokens) is int and extra_inference_tokens >= 0 and type(retry_token_cap) is int and retry_token_cap > 0, "retry allocation required")
        _require(extra_inference_tokens <= budget.get("inference_tokens", 0), "extra inference exceeds matched arm budget")
        retries = [retry_token_cap] * (extra_inference_tokens // retry_token_cap)
        if extra_inference_tokens % retry_token_cap:
            retries.append(extra_inference_tokens % retry_token_cap)
        raw = []
        words = set(re.findall(r"[a-z0-9]+", query.lower()))
        for ref in sorted(set(episode_refs)):
            _require(ref in self.authority_refs, "raw episode lacks independent verified receipt authority")
            episode = self.store.read_artifact(ref)
            _require(episode.get("kind") == "verified_episode" and episode.get("verdict") == "passed" and episode.get("independent_check_ref") in self.authority_refs, "only raw verified successes are retrievable")
            check = self.store.read_artifact(episode["independent_check_ref"])
            _require(check.get("kind") == "episode_check" and check.get("passed") is True and check.get("episode_sha256") == sha(episode["episode"]), "raw episode checker binding mismatch")
            score = len(words & set(re.findall(r"[a-z0-9]+", canonical(episode["episode"]).lower())))
            raw.append((score, ref))
        raw_refs = [ref for _, ref in sorted(raw, key=lambda item: (-item[0], item[1]))[:3]]
        shared = {"manifest_id": manifest_id, "cohort_revision": cohort_revision, "seeds": sorted(set(seeds)), "budget": copy.deepcopy(budget)}
        arms = [{"arm": "B0", "method": "fixed_incumbent", **shared},
                {"arm": "B1", "method": "compute_matched_retries", "retry_token_budgets": retries, **shared},
                {"arm": "B2", "method": "raw_verified_episode_retrieval", "episode_refs": raw_refs, **shared},
                {"arm": "B3", "method": "compiled_skill_retrieval", "skills": self.retrieve(query, include_sandboxed=True), **shared}]
        plan = {"schema": SCHEMA, "kind": "baseline_ladder_plan", "arms": arms, "results": None,
                "status": "planned_not_measured", "learning_gain": None}
        return dict(plan, plan_sha256=sha(plan))
