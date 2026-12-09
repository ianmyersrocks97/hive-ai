"""P05 project views, provenance surfaces (facade/CLI/HTTP surface) over canonical task bindings. No model, process or canonical Store."""
import argparse
from pathlib import Path

from hive import source_workflow as SW
from hive import task_cli
from hive import task_context as TC
import test_source_workflow as T


def two_projects(tmp_path):
    out = []
    for name in ("a", "b"):
        store_dir = tmp_path / name
        store_dir.mkdir()
        store, contract, _ = T.make(store_dir)
        repo = Path(contract["repository"]["path"])
        (repo / "AGENTS.md").write_text(f"rule for project {name}\n", encoding="utf-8")
        out.append((contract, repo))
    store = tmp_path / "shared-store"
    jobs = []
    for contract, repo in out:
        jid = SW.submit(store, dict(contract, workdir_root=str(repo.parent / "jobs")))["job_id"]
        TC.configure(store, jid, expected_context_revision=0, intent_id="cfg-" + jid, project_root=str(repo), touched_paths=["app.txt"])
        jobs.append((jid, repo))
    return store, jobs


def test_two_roots_keep_separate_instructions_and_tasks_and_detach_preserves_source(tmp_path):
    store, ((ja, ra), (jb, rb)) = two_projects(tmp_path)
    views = TC.projects(store)
    assert len(views) == 2 and {v["tasks"][0]["task_id"] for v in views} == {ja, jb}
    ta, tb = TC.show(store, ja)["text"], TC.show(store, jb)["text"]
    assert "rule for project a" in ta and "rule for project b" not in ta and "rule for project b" in tb
    pid = TC.project_id(str(ra.resolve()))
    state_before = SW.get_job(store, ja)["state"]
    ref = TC.set_project_reference(store, pid, detached=True, label="A")
    assert ref["detached"] and (ra / "AGENTS.md").exists() and (ra / "app.txt").exists()
    assert SW.get_job(store, ja)["state"] == state_before and SW.get_job(store, ja)["context"]["project"]["project_id"] == pid
    assert next(v for v in TC.projects(store) if v["project_id"] == pid)["reference"]["detached"] is True


def test_cli_surface_reads_context_provenance_and_projects(tmp_path):
    store, ((ja, ra), _) = two_projects(tmp_path)
    ns = lambda **kw: argparse.Namespace(store=str(store), **kw)
    shown = task_cli.dispatch(ns(task_command="context", action="show", task=ja, value=None, file=None, expected_context_revision=None, expected_revision=None,
                                 intent_id=None, after=0, through=None, summary_file=None))
    assert shown["configured"] and shown["surface_model_calls"] == 0
    route = task_cli.dispatch(ns(task_command="context", action="events", task=ja, value=None, file=None, expected_context_revision=None, expected_revision=None,
                                 intent_id=None, after=0, through=None, summary_file=None))
    assert any(e["event_type"] == "context.configured" for e in route["events"])
    prov = task_cli.dispatch(ns(task_command="provenance", task=ja, artifact=None))
    assert prov["task_id"] == ja and prov["project"]["project_root"] == str(ra.resolve())
    pj = task_cli.dispatch(ns(task_command="projects"))
    assert len(pj["projects"]) == 2
    det = task_cli.dispatch(ns(task_command="project", project_id=TC.project_id(str(ra.resolve())), detach=True, attach=False, label=None))
    assert det["detached"] is True
