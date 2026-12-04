"""Comparison controls through the ordinary composition path; no live inference."""
from contextlib import closing

import pytest

from hive import compositions as C, m2_model as M, work_orders as W
from hive.storage import Store


@pytest.fixture
def fixture_order(tmp_path, monkeypatch):
    monkeypatch.setenv("HIVE_RESOURCE_FIXTURE", "1")
    source = tmp_path / "input"
    source.mkdir()
    (source / "index.html").write_text("<title>Comparison fixture</title>", encoding="utf-8")
    return tmp_path / "store", {"goal": "Audit the supplied page", "input": str(source),
                               "steps": [{"capability": "site.audit"}]}


def test_selected_local_backend_reaches_existing_gateway(fixture_order, monkeypatch):
    root, order = fixture_order
    backend = "ornith-1.0-9b"
    order["composition"] = {"mode": "local", "backend": backend, "use_memory": False, "collect_stats": True}
    job = W.submit(root, order)
    dispatched = []
    def answer(*args, **kwargs):
        dispatched.append(kwargs["backend"])
        assert kwargs["collect_stats"] is True
        return {"status": "ok", "content": '{"verdict":"complete","reason":"offline fixture"}',
                "usage": {"prompt_tokens": 100, "completion_tokens": 10}, "active_s": .01, "lease": "fixture"}
    monkeypatch.setattr(M, "source_call", answer)
    with closing(Store(root)) as store:
        C._call(store, job["job_id"], "check", "checker", {})
        assert store.read_artifact(job["composition"]["recipe_ref"])["backend"] == backend
    assert dispatched == [backend]


def test_automatic_recipe_cannot_replace_requested_backend(fixture_order):
    root, order = fixture_order
    first = W.submit(root, dict(order, composition={"mode": "local", "backend": "ornith-1.0-9b"}))
    with closing(Store(root)) as store:
        family = first["composition"]["family"]
        store.set(C.PREFIX + "family/" + family,
                  {"episodes": [], "procedures": [], "outcomes": [], "active_recipe": first["composition"]["recipe_ref"]})
    second = W.submit(root, dict(order, composition={"mode": "local", "backend": "qwen35-9b-antidoom"}))
    with closing(Store(root)) as store:
        assert store.read_artifact(second["composition"]["recipe_ref"])["backend"] == "qwen35-9b-antidoom"
    with pytest.raises(ValueError, match="requested model backend"):
        W.submit(root, dict(order, composition={"mode": "local", "backend": "qwen35-9b-antidoom",
                                              "recipe_ref": first["composition"]["recipe_ref"]}))


@pytest.mark.parametrize("cfg", [
    {"backend": "missing-model"},
    {"backend": "moonshotai/kimi-k3.1-pro"},
    {"use_memory": "false"},
    {"collect_stats": "true"},
    {"use_memory": False, "recipe_ref": "retained-recipe"},
])
def test_invalid_comparison_configuration_is_rejected_before_submission(fixture_order, cfg):
    root, order = fixture_order
    with pytest.raises((ValueError, M.Refused)):
        W.submit(root, dict(order, composition={"mode": "local", **cfg}))
    assert W.list_jobs(root) == []
