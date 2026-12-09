"""Deterministic public engineering task supply; no execution or persistence authority.

F1 invokes a caller-owned, bounded checker. That checker must isolate each run,
enforce the supplied timeout, and keep its tests outside candidate custody.
The callbacks here are not an OS sandbox. No protected/final cohorts are made.
"""
from __future__ import annotations

import ast
import copy
from dataclasses import dataclass
import hashlib
import json
import math
import random
import re
from typing import Callable, Iterable

SCHEMA = "hive-learning-fixtures-v1"
PUBLIC_ROLES = frozenset({"development", "validation", "old", "smoke", "transfer"})
HEX = re.compile(r"[0-9a-f]{64}\Z")


def canonical_bytes(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def digest(value) -> str:
    return hashlib.sha256(value if isinstance(value, bytes) else canonical_bytes(value)).hexdigest()


@dataclass(frozen=True)
class SourceSnapshot:
    module: str
    source: str
    source_sha256: str
    pinned_commit: str
    license_id: str
    non_sensitive: bool = False

    def validate(self):
        if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9.]*", self.module):
            raise ValueError("module must be a stable dotted identifier")
        if not isinstance(self.source, str) or len(self.source.encode("utf-8")) > 262144:
            raise ValueError("source must be text of at most 256 KiB")
        if not HEX.fullmatch(self.source_sha256) or digest(self.source.encode("utf-8")) != self.source_sha256:
            raise ValueError("snapshot source digest mismatch")
        if not re.fullmatch(r"[0-9a-f]{40,64}", self.pinned_commit):
            raise ValueError("snapshot needs an exact pinned commit")
        if not self.license_id or self.non_sensitive is not True:
            raise ValueError("source rights and explicit non-sensitive declaration required")
        ast.parse(self.source)


@dataclass(frozen=True)
class CheckResult:
    """Trusted runner's stable summary, never included in a public task packet."""
    status: str
    checker_sha256: str
    failed_tests: tuple[str, ...] = ()
    total_tests: int = 0

    def validate(self, checker_sha256):
        if self.status not in {"passed", "failed", "timeout", "error"}:
            raise ValueError("unknown checker status")
        if self.checker_sha256 != checker_sha256:
            raise ValueError("checker digest mismatch")
        if type(self.total_tests) is not int or self.total_tests < 0:
            raise ValueError("checker test count must be a nonnegative integer")
        if not isinstance(self.failed_tests, tuple) or any(not isinstance(t, str) or not t for t in self.failed_tests):
            raise ValueError("failed_tests must be a tuple of stable test IDs")
        if len(set(self.failed_tests)) != len(self.failed_tests):
            raise ValueError("duplicate failed test ID")
        if self.status == "passed" and (self.failed_tests or not self.total_tests):
            raise ValueError("passing checker needs executed tests and no failures")
        if self.status == "failed" and (not self.failed_tests or self.total_tests < len(self.failed_tests)):
            raise ValueError("failing checker needs executed failing tests")
        return {"status": self.status, "failed_tests": sorted(self.failed_tests), "total_tests": self.total_tests,
                "checker_sha256": self.checker_sha256}


Checker = Callable[..., CheckResult]


def _checks(checker, snapshot, source, checker_sha256, timeout_s):
    runs = []
    for _ in range(3):
        try:
            result = checker(module=snapshot.module, source=source,
                             checker_sha256=checker_sha256, timeout_s=timeout_s)
            if not isinstance(result, CheckResult):
                raise ValueError("checker must return CheckResult")
            runs.append(result.validate(checker_sha256))
        except TimeoutError:
            runs.append({"status": "timeout", "checker_sha256": checker_sha256})
        except Exception:
            # Exception details can contain private test text. Keep them in runner custody.
            runs.append({"status": "error", "checker_sha256": checker_sha256})
    if any(r["status"] == "timeout" for r in runs):
        reason = "checker_timeout"
    elif any(r["status"] == "error" for r in runs):
        reason = "checker_error"
    elif len({canonical_bytes(r) for r in runs}) != 1:
        reason = "flaky_checker"
    else:
        reason = None
    return runs, reason


def _site(snapshot, node):
    return digest([snapshot.module, snapshot.source_sha256, type(node).__name__,
                   node.lineno, node.col_offset, node.end_lineno, node.end_col_offset])


def _mutations(snapshot):
    """One AST node and one operator per mutant, never edits the original tree."""
    tree = ast.parse(snapshot.source)
    nodes = list(ast.walk(tree))
    flips = {ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.Lt: ast.GtE,
             ast.LtE: ast.Gt, ast.Gt: ast.LtE, ast.GtE: ast.Lt,
             ast.Is: ast.IsNot, ast.IsNot: ast.Is, ast.In: ast.NotIn, ast.NotIn: ast.In}
    for index, node in enumerate(nodes):
        replacements = []
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in flips:
            replacement = copy.deepcopy(node)
            replacement.ops = [flips[type(node.ops[0])]()]
            replacements.append(("flip_comparison", replacement))
        if isinstance(node, ast.Constant) and type(node.value) is int:
            replacements.append(("shift_constant", ast.Constant(node.value + 1)))
        if isinstance(node, ast.Constant) and type(node.value) is bool:
            replacements.append(("invert_boolean", ast.Constant(not node.value)))
        if isinstance(node, ast.Return) and node.value is not None:
            replacements.append(("drop_return", ast.Pass()))
        if isinstance(node, ast.If) and len(node.body) == 1 and isinstance(node.body[0], (ast.Return, ast.Raise)) and not node.orelse:
            replacements.append(("remove_guard", ast.Pass()))
        for operator, replacement in replacements:
            cloned = copy.deepcopy(tree)
            target = list(ast.walk(cloned))[index]
            class Replace(ast.NodeTransformer):
                def visit(self, current):
                    if current is target:
                        return ast.copy_location(copy.deepcopy(replacement), current)
                    return super().visit(current)
            mutant = ast.unparse(ast.fix_missing_locations(Replace().visit(cloned))) + "\n"
            yield {"site_sha256": _site(snapshot, node), "operator": operator,
                   "source": mutant, "source_sha256": digest(mutant.encode("utf-8"))}


def partition_for_site(site_sha256, module, transfer_modules=()):
    if not HEX.fullmatch(site_sha256):
        raise ValueError("site digest required")
    if module in transfer_modules:
        return "transfer"
    bucket = int(site_sha256[:8], 16) % 100
    return "development" if bucket < 60 else "validation" if bucket < 80 else "old" if bucket < 95 else "smoke"


def generate_f1(snapshots: Iterable[SourceSnapshot], *, seed: int, checker: Checker,
                checker_sha256: str, timeout_s: float = 5.0,
                transfer_modules=(), max_tasks: int = 120):
    """Build F1 public tasks plus separate trusted qualification commitments.

The original pinned snapshot is the reference *reversion*, not a learned fix.
All checker work belongs to an admitted runner supplied by the custodian.
Returns bytes deterministically when checker outcomes are deterministic.
"""
    if type(seed) is not int or type(max_tasks) is not int or max_tasks < 1:
        raise ValueError("integer seed and positive max_tasks required")
    if not HEX.fullmatch(checker_sha256):
        raise ValueError("checker SHA256 required")
    if isinstance(timeout_s, bool) or not isinstance(timeout_s, (int, float)) or not math.isfinite(timeout_s) or timeout_s <= 0:
        raise ValueError("finite positive checker timeout required")
    snapshots = sorted(snapshots, key=lambda s: s.module)
    if len({s.module for s in snapshots}) != len(snapshots):
        raise ValueError("duplicate module snapshot")
    transfers = frozenset(transfer_modules)
    if not transfers <= {s.module for s in snapshots}:
        raise ValueError("unknown transfer module")
    tasks, trusted, exclusions, candidates, baselines = [], [], [], [], []
    for snapshot in snapshots:
        snapshot.validate()
        base_runs, reason = _checks(checker, snapshot, snapshot.source, checker_sha256, timeout_s)
        baselines.append({"module": snapshot.module, "source_sha256": snapshot.source_sha256, "runs": base_runs})
        if reason or base_runs[0]["status"] != "passed":
            exclusions.append({"module": snapshot.module, "stage": "baseline",
                               "reason": reason or "baseline_not_passing", "runs": base_runs})
            continue
        mutations = list(_mutations(snapshot))
        if not mutations:
            exclusions.append({"module": snapshot.module, "stage": "generation", "reason": "no_supported_mutation_sites", "runs": []})
        for mutation in mutations:
            candidates.append((digest([seed, snapshot.module, mutation["site_sha256"], mutation["operator"]]), snapshot, mutation))
    attempted = 0
    for _, snapshot, mutation in sorted(candidates, key=lambda c: c[0]):
        if len(tasks) >= max_tasks:
            break
        attempted += 1
        meta = {"module": snapshot.module, "site_sha256": mutation["site_sha256"], "operator": mutation["operator"]}
        runs, reason = _checks(checker, snapshot, mutation["source"], checker_sha256, timeout_s)
        if reason or runs[0]["status"] != "failed":
            exclusions.append({**meta, "stage": "mutant", "reason": reason or "mutant_not_breaking", "runs": runs})
            continue
        reference, reason = _checks(checker, snapshot, snapshot.source, checker_sha256, timeout_s)
        if reason or reference[0]["status"] != "passed":
            exclusions.append({**meta, "stage": "reference_reversion", "reason": reason or "reference_not_passing",
                               "mutant_runs": runs, "runs": reference})
            continue
        partition = partition_for_site(mutation["site_sha256"], snapshot.module, transfers)
        identity = {**meta, "seed": seed, "source_sha256": snapshot.source_sha256}
        task_id = "f1-" + digest(identity)[:24]
        task = {"task_id": task_id, "task_family": "F1:" + snapshot.module + ":" + mutation["operator"],
                "task_variant": digest([mutation["site_sha256"], seed]), "module": snapshot.module,
                "site_sha256": mutation["site_sha256"], "partition": partition, "seed": seed,
                "tier": "one_site", "origin": "simulated", "evidence_class": "public_engineering_synthetic",
                "train_eligible": False, "source_revision": snapshot.pinned_commit,
                "input_sha256": mutation["source_sha256"], "buggy_source": mutation["source"],
                "issue": "A deterministic behavior check fails for this utility snapshot. Restore its documented behavior while preserving its public interface."}
        tasks.append(task)
        trusted.append({"task_id": task_id, **meta, "reference_source_sha256": snapshot.source_sha256,
                        "reference_kind": "pinned_snapshot_reversion_not_learned_fix", "license_id": snapshot.license_id,
                        "checker_sha256": checker_sha256, "mutant_runs": runs, "reference_runs": reference})
    tasks.sort(key=lambda t: t["task_id"])
    trusted.sort(key=lambda t: t["task_id"])
    public = {"schema": SCHEMA, "family": "F1", "seed": seed, "tasks": tasks}
    return {"public": public, "task_set_sha256": digest(public),
            "trusted_manifest": {"schema": SCHEMA, "checker_sha256": checker_sha256,
                                 "transfer_modules": sorted(transfers), "baselines": baselines,
                                 "qualifications": trusted, "counts": {"generated_mutants": len(candidates),
                                     "attempted_mutants": attempted, "qualified": len(tasks),
                                     "unattempted_at_task_cap": len(candidates) - attempted}},
            "exclusions": exclusions, "difficulty_band": {"status": "pending", "reason": "no measured incumbent runs"}}


def validate_partition_integrity(tasks):
    sites, modules = {}, {}
    for task in tasks:
        partition = task.get("partition")
        if partition not in PUBLIC_ROLES:
            raise ValueError("protected/final/public-anchor tasks require separate custodian authority")
        site = task.get("site_sha256")
        if not isinstance(site, str) or not HEX.fullmatch(site):
            raise ValueError("task needs stable site identity")
        if site in sites and sites[site] != partition:
            raise ValueError("mutation site reused across partitions")
        sites[site] = partition
        modules.setdefault(task["module"], set()).add(partition)
    if any("transfer" in roles and roles & {"development", "validation"} for roles in modules.values()):
        raise ValueError("transfer module leaked into development/validation")
    return True


def derive_protected_view(evaluation_results, *, evaluation_revision, flaky_exclusions=None):
    """Trusted-only derived view. Never returns training examples or checker data.

    Each row must explicitly name a seed and boolean incumbent outcome. Three
    distinct passing seeds are required; contradictory duplicates are refused.
    """
    if not evaluation_revision:
        raise ValueError("evaluation revision required")
    by_task = {}
    for row in evaluation_results:
        if not isinstance(row.get("task_id"), str) or not row["task_id"]:
            raise ValueError("stable task identity required")
        if row.get("partition") not in {"validation", "old", "transfer", "final", "smoke"}:
            raise ValueError("protected membership must derive from evaluation, never training")
        if type(row.get("passed")) is not bool or type(row.get("seed")) is not int:
            raise ValueError("explicit seeded boolean outcome required")
        seeds = by_task.setdefault(row["task_id"], {})
        if row["seed"] in seeds and seeds[row["seed"]] != row["passed"]:
            raise ValueError("contradictory evaluation outcome")
        seeds[row["seed"]] = row["passed"]
    flaky = dict(flaky_exclusions or {})
    if any(t not in by_task or not isinstance(reason, str) or not reason.strip() for t, reason in flaky.items()):
        raise ValueError("flaky exclusion needs an evaluated task and recorded rationale")
    eligible = sorted(t for t, seeds in by_task.items() if len(seeds) == 3 and all(seeds.values()) and t not in flaky)
    body = {"schema": SCHEMA, "role": "protected", "derived_view": True, "training_partition": False,
            "evaluation_revision": evaluation_revision, "task_ids": eligible, "flaky_exclusions": dict(sorted(flaky.items()))}
    return dict(body, view_sha256=digest(body))


F2_FAMILIES = ("listen_port", "retry_delay_ms", "batch_size", "auth_transport")


def validate_f2(config):
    """Deterministic public engineering validator; returns stable reason codes."""
    if not isinstance(config, dict):
        return ["CONFIG_OBJECT_REQUIRED"]
    errors = []
    for key, low, high, code in (("listen_port", 1, 65535, "PORT_RANGE"),
                                  ("retry_delay_ms", 0, 60000, "RETRY_DELAY_RANGE"),
                                  ("batch_size", 1, 128, "BATCH_RANGE")):
        if type(config.get(key)) is not int or not low <= config[key] <= high:
            errors.append(code)
    if type(config.get("auth_enabled")) is not bool or type(config.get("tls_enabled")) is not bool:
        errors.append("TRANSPORT_BOOLEAN_REQUIRED")
    elif config["auth_enabled"] and not config["tls_enabled"]:
        errors.append("AUTH_REQUIRES_TLS")
    return errors


def generate_f2(*, seed: int, count_per_family: int = 8):
    if type(seed) is not int or type(count_per_family) is not int or count_per_family < 1:
        raise ValueError("integer seed and positive count_per_family required")
    tasks, references = [], []
    for family in F2_FAMILIES:
        for index in range(count_per_family):
            rng = random.Random(int(digest(["F2", seed, family, index]), 16))
            reference = {"listen_port": rng.randrange(2000, 60000), "retry_delay_ms": rng.randrange(1, 1000),
                         "batch_size": rng.randrange(1, 64), "auth_enabled": True, "tls_enabled": True}
            buggy = dict(reference)
            key, value = {"listen_port": ("listen_port", 0), "retry_delay_ms": ("retry_delay_ms", -1),
                          "batch_size": ("batch_size", 0), "auth_transport": ("tls_enabled", False)}[family]
            buggy[key] = value
            errors = validate_f2(buggy)
            assert len(errors) == 1 and not validate_f2(reference)
            site = digest(["F2", family, index])
            task_id = "f2-" + digest([seed, family, index, buggy])[:24]
            tasks.append({"task_id": task_id, "task_family": "F2:" + family, "task_variant": digest([site, seed]),
                          "module": "config_" + family, "site_sha256": site, "partition": partition_for_site(site, "config_" + family),
                          "seed": seed, "origin": "simulated", "evidence_class": "public_engineering_synthetic", "train_eligible": False,
                          "config": buggy, "logs": [{"level": "error", "event": "startup_validation_failed", "code": errors[0]}],
                          "issue": "Startup validation failed. Diagnose the configuration and restore a valid startup configuration."})
            references.append({"task_id": task_id, "reference_config": reference,
                               "expected_failure_codes": errors, "changed_keys": [key],
                               "reference_kind": "generated_valid_config_not_learned_fix"})
    tasks.sort(key=lambda t: t["task_id"])
    references.sort(key=lambda t: t["task_id"])
    public = {"schema": SCHEMA, "family": "F2", "seed": seed, "tasks": tasks}
    return {"public": public, "task_set_sha256": digest(public), "trusted_manifest": {"qualifications": references},
            "exclusions": [], "difficulty_band": {"status": "pending", "reason": "no measured incumbent runs"}}
