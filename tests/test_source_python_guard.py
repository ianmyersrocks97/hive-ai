"""Syntax-breaking proposals cannot contaminate valid staged Python files."""
import pytest

from hive import source_workflow as S


def staged(tmp_path, files):
    work = tmp_path / "work"
    work.mkdir()
    for name, body in files.items():
        (work / name).write_bytes(body.encode("utf-8"))
    return {"allowed_files": list(files), "limits": {"max_edits": 8}}, tmp_path


def edit(file, find, replace):
    return {"file": file, "find": find, "replace": replace}


def apply(c, jd, edits):
    return S._apply(None, "isolated-syntax-check", c, jd, 1, {"edits": edits})


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
@pytest.mark.parametrize("bom", ["", "\ufeff"])
def test_bad_indentation_rejected_before_any_plan_or_write(tmp_path, monkeypatch, newline, bom):
    original = bom + f"def run():{newline}    return 1{newline}"
    c, jd = staged(tmp_path, {"app.py": original})
    monkeypatch.setattr(S, "_plan_mark", lambda *a: pytest.fail("rejected edit wrote an apply plan"))
    monkeypatch.setattr(S, "_write_atomic", lambda *a: pytest.fail("rejected edit wrote source"))
    result = apply(c, jd, [edit("app.py", "    return 1", "return 2")])
    assert result["rejected"] is True
    diagnostic = result["diagnostic"]
    assert diagnostic["kind"] == "EDIT_REJECTED"
    assert "app.py:2:1:" in diagnostic["summary"] and "indentation" in diagnostic["summary"]
    assert (jd / "work/app.py").read_bytes() == original.encode("utf-8")


def test_one_invalid_file_rejects_the_entire_multifile_batch(tmp_path, monkeypatch):
    files = {"first.py": "value = 1\n", "second.py": "value = 2\n"}
    c, jd = staged(tmp_path, files)
    monkeypatch.setattr(S, "_plan_mark", lambda *a: pytest.fail("invalid batch persisted a plan"))
    result = apply(c, jd, [edit("first.py", "value = 1", "value = 3"), edit("second.py", "value = 2", "return 4")])
    assert result["rejected"] is True and "second.py:1:" in result["diagnostic"]["summary"]
    for name, original in files.items():
        assert (jd / "work" / name).read_text() == original


def test_final_combined_edits_validated_not_intermediate_text(tmp_path, monkeypatch):
    c, jd = staged(tmp_path, {"app.py": "def run():\n    return 1\n"})
    plans = []
    monkeypatch.setattr(S, "_plan_mark", lambda *a: plans.append(a[-1]))
    result = apply(c, jd, [edit("app.py", "    return 1", "return 2"), edit("app.py", "return 2", "    return 3")])
    assert result["rejected"] is False and len(plans) == 1
    assert (jd / "work/app.py").read_text() == "def run():\n    return 3\n"


def test_rejection_keeps_prior_valid_progress_for_the_next_repair(tmp_path, monkeypatch):
    c, jd = staged(tmp_path, {"app.py": "value = 1\n"})
    plans = []
    monkeypatch.setattr(S, "_plan_mark", lambda *a: plans.append(a[-1]))
    assert apply(c, jd, [edit("app.py", "value = 1", "value = 2")])["rejected"] is False
    assert apply(c, jd, [edit("app.py", "value = 2", "return 2")])["rejected"] is True
    assert (jd / "work/app.py").read_text() == "value = 2\n"
    assert apply(c, jd, [edit("app.py", "value = 2", "value = 3")])["rejected"] is False
    assert (jd / "work/app.py").read_text() == "value = 3\n" and len(plans) == 2


@pytest.mark.parametrize("replacement", ["def broken():", "def still_broken(:"])
def test_preexisting_invalid_python_remains_repairable(tmp_path, monkeypatch, replacement):
    c, jd = staged(tmp_path, {"app.py": "def broken(:\n    return 1\n"})
    monkeypatch.setattr(S, "_plan_mark", lambda *a: None)
    result = apply(c, jd, [edit("app.py", "def broken(:", replacement)])
    assert result["rejected"] is False
    assert (jd / "work/app.py").read_text().startswith(replacement)


def test_other_languages_unchanged_and_compilation_does_not_execute(tmp_path, monkeypatch):
    c, jd = staged(tmp_path, {"app.txt": "arbitrary text\n", "app.py": "value = 1\n"})
    monkeypatch.setattr(S, "_plan_mark", lambda *a: None)
    result = apply(c, jd, [edit("app.txt", "arbitrary text", "def invalid(:"), edit("app.py", "value = 1", "raise RuntimeError('must not execute')")])
    assert result["rejected"] is False
    assert (jd / "work/app.txt").read_text() == "def invalid(:\n"
