"""Public synthetic engineering checks. No private checker, model or learning claim."""
import ast
import copy
import hashlib

import pytest

from hive import learning_fixtures as F

CHECKER = hashlib.sha256(b"public-synthetic-checker-v1").hexdigest()
SOURCE = """def clamp_positive(value):
    if value < 0:
        return 0
    return value + 1

def enabled():
    return True
"""


def snapshot(module="utility", source=SOURCE):
    return F.SourceSnapshot(module, source, hashlib.sha256(source.encode()).hexdigest(), "a" * 40, "MIT", True)


def checker(*, module, source, checker_sha256, timeout_s):
    # Executes ONLY the explicit public fixture strings in this test, never input files.
    assert module in {"utility", "transfer_utility"}
    assert timeout_s > 0
    namespace = {}
    try:
        exec(compile(ast.parse(source), "<public-synthetic-fixture>", "exec"), namespace)
        cases = [("negative", lambda: namespace["clamp_positive"](-2) == 0),
                 ("positive", lambda: namespace["clamp_positive"](2) == 3),
                 ("zero", lambda: namespace["clamp_positive"](0) == 1),
                 ("enabled", lambda: namespace["enabled"]() is True)]
        failed = tuple(name for name, predicate in cases if not predicate())
    except Exception:
        failed = ("fixture_execution",)
    return F.CheckResult("failed" if failed else "passed", checker_sha256, failed, 4)


def build(**kw):
    return F.generate_f1([snapshot(), snapshot("transfer_utility")], seed=7, checker=checker,
                         checker_sha256=CHECKER, transfer_modules=["transfer_utility"], **kw)


def test_byte_determinism_and_snapshot_not_mutated():
    first, second = build(), build()
    assert F.canonical_bytes(first) == F.canonical_bytes(second)
    assert first["task_set_sha256"] == F.digest(first["public"])
    assert first["public"]["tasks"]
    assert first["difficulty_band"]["status"] == "pending"
    assert len(first["trusted_manifest"]["baselines"]) == 2
    assert all(len(b["runs"]) == 3 for b in first["trusted_manifest"]["baselines"])
    assert first["trusted_manifest"]["counts"]["attempted_mutants"] == len(first["public"]["tasks"]) + len(first["exclusions"])
    assert snapshot().source == SOURCE
    assert all(t["origin"] == "simulated" and not t["train_eligible"] for t in first["public"]["tasks"])


def test_fail_before_pass_after_and_three_agree():
    bundle = build()
    quals = {q["task_id"]: q for q in bundle["trusted_manifest"]["qualifications"]}
    for task in bundle["public"]["tasks"]:
        q = quals[task["task_id"]]
        assert len(q["mutant_runs"]) == len(q["reference_runs"]) == 3
        assert all(r["status"] == "failed" and r["failed_tests"] for r in q["mutant_runs"])
        assert all(r["status"] == "passed" for r in q["reference_runs"])
        assert q["reference_source_sha256"] == snapshot().source_sha256
        assert "not_learned_fix" in q["reference_kind"]
        assert checker(module=task["module"], source=task["buggy_source"], checker_sha256=CHECKER, timeout_s=1).status == "failed"


def test_site_partition_and_whole_module_transfer():
    tasks = build()["public"]["tasks"]
    assert F.validate_partition_integrity(tasks)
    assert all(t["partition"] == "transfer" for t in tasks if t["module"] == "transfer_utility")
    bad = copy.deepcopy(tasks)
    repeated = dict(bad[0], partition="validation" if bad[0]["partition"] != "validation" else "old")
    with pytest.raises(ValueError, match="site reused"):
        F.validate_partition_integrity(bad + [repeated])
    bad = [dict(tasks[0], module="leak", partition="transfer"),
           dict(tasks[1], module="leak", site_sha256="f" * 64, partition="development")]
    with pytest.raises(ValueError, match="transfer module"):
        F.validate_partition_integrity(bad)


def test_public_packet_has_no_checker_or_reference_details():
    bundle = build()
    public = F.canonical_bytes(bundle["public"])
    assert CHECKER.encode() not in public
    for secret_key in (b"failed_tests", b"reference_source", b"reference_runs", b"checker_sha256"):
        assert secret_key not in public
    assert b"not_learned_fix" not in public
    assert all("fix" not in t["issue"].lower() for t in bundle["public"]["tasks"])


def test_timeout_flaky_error_and_nonbreaking_are_excluded():
    def timeout(**kw):
        raise TimeoutError()
    result = F.generate_f1([snapshot()], seed=1, checker=timeout, checker_sha256=CHECKER)
    assert not result["public"]["tasks"]
    assert result["exclusions"][0]["reason"] == "checker_timeout"
    assert len(result["exclusions"][0]["runs"]) == 3
    count = 0
    def flaky(**kw):
        nonlocal count
        count += 1
        return F.CheckResult("passed" if count % 2 else "failed", CHECKER, () if count % 2 else ("case",), 4)
    result = F.generate_f1([snapshot()], seed=1, checker=flaky, checker_sha256=CHECKER)
    assert result["exclusions"][0]["reason"] == "flaky_checker"
    def wrong_digest(**kw):
        return F.CheckResult("passed", "0" * 64, (), 4)
    result = F.generate_f1([snapshot()], seed=1, checker=wrong_digest, checker_sha256=CHECKER)
    assert result["exclusions"][0]["reason"] == "checker_error"
    def never_breaks(**kw):
        return F.CheckResult("passed", CHECKER, (), 4)
    result = F.generate_f1([snapshot()], seed=1, checker=never_breaks, checker_sha256=CHECKER)
    assert result["exclusions"] and not result["public"]["tasks"]
    assert {e["reason"] for e in result["exclusions"]} == {"mutant_not_breaking"}


def test_broken_baseline_and_untrusted_source_refused():
    def failed(**kw):
        return F.CheckResult("failed", CHECKER, ("case",), 4)
    result = F.generate_f1([snapshot()], seed=1, checker=failed, checker_sha256=CHECKER)
    assert result["exclusions"][0]["reason"] == "baseline_not_passing"
    untrusted = F.SourceSnapshot("utility", SOURCE, snapshot().source_sha256, "a" * 40, "MIT")
    with pytest.raises(ValueError, match="non-sensitive"):
        F.generate_f1([untrusted], seed=1, checker=checker, checker_sha256=CHECKER)
    bad_hash = F.SourceSnapshot("utility", SOURCE, "0" * 64, "a" * 40, "MIT", True)
    with pytest.raises(ValueError, match="digest mismatch"):
        F.generate_f1([bad_hash], seed=1, checker=checker, checker_sha256=CHECKER)


def test_mutant_timeout_and_reference_failure_stay_in_exclusion_denominator():
    def timeout_mutant(**kw):
        if kw["source"] != SOURCE:
            raise TimeoutError()
        return checker(**kw)
    result = F.generate_f1([snapshot()], seed=1, checker=timeout_mutant, checker_sha256=CHECKER)
    assert not result["public"]["tasks"]
    assert all(e["stage"] == "mutant" and e["reason"] == "checker_timeout" for e in result["exclusions"])
    original_runs = 0
    def reference_fails(**kw):
        nonlocal original_runs
        if kw["source"] == SOURCE:
            original_runs += 1
            if original_runs > 3:
                return F.CheckResult("failed", CHECKER, ("state_leaked",), 4)
        return checker(**kw)
    result = F.generate_f1([snapshot()], seed=1, checker=reference_fails, checker_sha256=CHECKER)
    assert not result["public"]["tasks"]
    references = [e for e in result["exclusions"] if e["stage"] == "reference_reversion"]
    assert references and all(e["reason"] == "reference_not_passing" for e in references)


def test_protected_is_derived_from_three_distinct_seeds_and_not_training():
    rows = [{"task_id": "eval-task", "partition": "validation", "seed": s, "passed": True} for s in [1, 2, 3]]
    view = F.derive_protected_view(rows, evaluation_revision="public-engineering-only")
    assert view["task_ids"] == ["eval-task"] and not view["training_partition"]
    assert not F.derive_protected_view(rows[:2], evaluation_revision="r")["task_ids"]
    assert not F.derive_protected_view(rows, evaluation_revision="r", flaky_exclusions={"eval-task": "public repeat differed"})["task_ids"]
    with pytest.raises(ValueError, match="rationale"):
        F.derive_protected_view(rows, evaluation_revision="r", flaky_exclusions={"eval-task": ""})
    with pytest.raises(ValueError, match="never training"):
        F.derive_protected_view([dict(rows[0], partition="development")], evaluation_revision="r")
    with pytest.raises(ValueError, match="contradictory"):
        F.derive_protected_view(rows + [dict(rows[0], passed=False)], evaluation_revision="r")
    with pytest.raises(ValueError, match="custodian"):
        F.validate_partition_integrity([{"partition": "protected"}])


def test_f2_distinct_single_faults_and_deterministic_validation():
    first, second = F.generate_f2(seed=19), F.generate_f2(seed=19)
    assert F.canonical_bytes(first) == F.canonical_bytes(second)
    assert first["task_set_sha256"] == F.digest(first["public"])
    quals = {q["task_id"]: q for q in first["trusted_manifest"]["qualifications"]}
    codes = set()
    for task in first["public"]["tasks"]:
        q = quals[task["task_id"]]
        assert len(F.validate_f2(task["config"])) == 1
        assert not F.validate_f2(q["reference_config"])
        changed = [k for k in q["reference_config"] if task["config"][k] != q["reference_config"][k]]
        assert changed == q["changed_keys"]
        codes.update(F.validate_f2(task["config"]))
    assert len(codes) == len(F.F2_FAMILIES) == 4
    assert F.validate_partition_integrity(first["public"]["tasks"])
    assert F.canonical_bytes(first["public"]) != F.canonical_bytes(F.generate_f2(seed=20)["public"])


@pytest.mark.parametrize("timeout", [0, -1, float("nan"), float("inf"), True])
def test_invalid_timeout_refused(timeout):
    with pytest.raises(ValueError, match="timeout"):
        build(timeout_s=timeout)
