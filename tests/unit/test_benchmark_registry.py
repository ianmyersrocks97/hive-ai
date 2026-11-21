import copy
import hashlib
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from hive.benchmark_registry import BenchmarkRegistry


def case(task="case-a", split="development", source="source-a", family="family-a",
         public=None, private=None, fixture="fixture-a"):
    public = public or {"prompt": "Solve this", "input": {"fixture": fixture}}
    return {
        "task_id": task, "family_id": family, "generator_or_source_id": source,
        "split": split, "creation_time": "2026-11-21T12:00:00Z",
        "fixture_hash": hashlib.sha256(__import__("json").dumps(
            public, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
            allow_nan=False).encode()).hexdigest(),
        "gold_verifier_version": "verify-v1", "exposure_status": "unexposed",
        "consumed_at": None, "public": public or {"prompt": "Solve this", "input": {"x": 1}},
        "private": private or {"gold": {"answer": 42}},
    }


def test_manifest_freezes_and_public_view_excludes_private(tmp_path):
    registry = BenchmarkRegistry(tmp_path / "registry.sqlite")
    item = case(public={"prompt": "Solve", "input": {"x": 3}})
    digest = registry.register_manifest("m1", [item])
    assert len(digest) == 64
    view = registry.get_public_cases("m1", "development")[0]
    assert view["public"] == item["public"]
    assert "private" not in view and "answer" not in str(view)
    edited = copy.deepcopy(item)
    edited["private"]["gold"]["answer"] = 99
    with pytest.raises(ValueError, match="frozen"):
        registry.register_manifest("m1", [edited])
    registry.close()


@pytest.mark.parametrize("mutate", [
    lambda c: c.update(fixture_hash="bad"),
    lambda c: c.update(exposure_status="exposed"),
    lambda c: c["public"].update(expected=42),
    lambda c: c["public"]["input"].update(nested={"gold": 42}),
])
def test_schema_and_public_answer_leakage_fail_closed(tmp_path, mutate):
    item = case()
    mutate(item)
    registry = BenchmarkRegistry(tmp_path / "registry.sqlite")
    with pytest.raises(ValueError):
        registry.register_manifest("m1", [item])
    registry.close()


def test_sources_and_task_aliases_cannot_cross_splits_or_manifests(tmp_path):
    registry = BenchmarkRegistry(tmp_path / "registry.sqlite")
    dev = case()
    with pytest.raises(ValueError, match="split"):
        registry.register_manifest("mixed", [dev, case("case-b", "holdout", "source-a", "family-b", fixture="b")])
    registry.register_manifest("m1", [dev])
    with pytest.raises(ValueError, match="another manifest"):
        registry.register_manifest("m2", [case("CASE-A", "development", "other", "other-family", fixture="other")])
    with pytest.raises(ValueError, match="another manifest"):
        registry.register_manifest("m3", [case("new", "development", "SOURCE-A", "new-family", fixture="x")])
    with pytest.raises(ValueError, match="fixture reused"):
        registry.register_manifest("m4", [case("newer", "development", "another-source",
                                                  "another-family", fixture="fixture-a")])
    registry.close()


def test_holdout_consumption_is_atomic_resumable_and_persisted(tmp_path):
    path = tmp_path / "registry.sqlite"
    registry = BenchmarkRegistry(path)
    registry.register_manifest("m1", [case("hold-a", "holdout", "hold-source", "hold-family")])
    first = registry.consume_once("m1", "holdout", "mission", "policy-v1", "eval-v1")
    assert first[0]["exposure"] == "fresh"
    registry.close()

    reopened = BenchmarkRegistry(path)
    resumed = reopened.consume_once("m1", "holdout", "mission", "policy-v1", "eval-v1")
    assert resumed[0]["exposure"] == "resumed"
    assert resumed[0]["consumed_at"] == first[0]["consumed_at"]
    with pytest.raises(PermissionError):
        reopened.consume_once("m1", "holdout", "mission-2", "policy-v1", "eval-v1")
    with pytest.raises(PermissionError):
        reopened.consume_once("m1", "holdout", "mission", "policy-v2", "eval-v1")
    reopened.close()


def test_same_payload_cannot_inflate_independent_source_count(tmp_path):
    registry = BenchmarkRegistry(tmp_path / "registry.sqlite")
    try:
        with pytest.raises(ValueError, match="duplicate fixture"):
            registry.register_manifest("m1", [
                case("a", "holdout", "source-a", "family-a"),
                case("b", "holdout", "source-b", "family-b"),
            ])
    finally:
        registry.close()


def test_concurrent_consumers_have_one_fresh_exposure(tmp_path):
    path = tmp_path / "registry.sqlite"
    setup = BenchmarkRegistry(path)
    setup.register_manifest("m1", [case("hold-a", "holdout", "hold-source", "hold-family")])
    setup.close()

    def consume(_):
        db = BenchmarkRegistry(path)
        try:
            return db.consume_once("m1", "holdout", "mission", "policy", "eval")[0]["exposure"]
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(consume, range(4)))
    assert results.count("fresh") == 1
    assert results.count("resumed") == 3


def test_manifest_corruption_refuses_access(tmp_path):
    path = tmp_path / "registry.sqlite"
    registry = BenchmarkRegistry(path)
    registry.register_manifest("m1", [case()])
    registry.close()
    with sqlite3.connect(path) as db:
        db.execute("UPDATE manifests SET body=replace(body, 'Solve this', 'Tampered') WHERE manifest_id='m1'")
    reopened = BenchmarkRegistry(path)
    with pytest.raises(ValueError, match="integrity"):
        reopened.get_public_cases("m1", "development")
    reopened.close()
