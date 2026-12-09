import json
import subprocess

import pytest

from hive import task_workspace as TW


def _git(repo, *a):
    return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, check=True).stdout


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    (r / "a.txt").write_text("hi\n")
    _git(r, "add", "a.txt")
    _git(r, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init")
    return r


@pytest.fixture
def roots(tmp_path):
    prod, frozen = tmp_path / "prod", tmp_path / "frozen"
    prod.mkdir()
    frozen.mkdir()
    return prod, frozen, [str(prod), str(frozen)]


def test_create_destroy_round_trip(repo, tmp_path):
    ws_root = tmp_path / "ws"
    ws = TW.create("t1", repo, "main", ws_root, roots=[])
    assert (ws / "a.txt").read_text().strip() == "hi"
    assert "task/t1" in _git(repo, "branch", "--list")
    TW.destroy("t1", repo, ws_root)
    TW.destroy("t1", repo, ws_root)  # idempotent
    assert not ws.exists()
    assert "task/t1" not in _git(repo, "branch", "--list")
    assert _git(repo, "worktree", "list").count("\n") == 1  # only the main checkout


def test_bad_task_id_refused(repo, tmp_path):
    with pytest.raises(ValueError):
        TW.create("../evil", repo, "main", tmp_path / "ws", roots=[])


def test_write_into_production_or_frozen_root_fails(repo, tmp_path, roots):
    prod, frozen, rl = roots
    for d in (prod, frozen):
        with pytest.raises(PermissionError):
            TW.assert_writable(d / "x.txt", roots=rl)
    ws = TW.create("t2", repo, "main", tmp_path / "ws", roots=rl)
    # relative escape through the workspace API
    with pytest.raises(PermissionError):
        TW.write_text(ws, "../../prod/x.txt", "no", roots=rl)
    assert not (prod / "x.txt").exists()
    # a workspace placed inside a protected root is refused
    with pytest.raises(PermissionError):
        TW.create("t3", repo, "main", prod / "ws", roots=rl)
    TW.write_text(ws, "sub/ok.txt", "yes", roots=rl)  # normal write still works
    assert (ws / "sub" / "ok.txt").read_text() == "yes"
    TW.destroy("t2", repo, tmp_path / "ws")


def test_junction_and_dotdot_escape_fail(repo, tmp_path, roots):
    prod, frozen, rl = roots
    outside = tmp_path / "outside"
    outside.mkdir()
    ws = TW.create("t4", repo, "main", tmp_path / "ws", roots=rl)
    with pytest.raises(PermissionError):
        TW.write_text(ws, "../outside/x.txt", "no", roots=rl)
    for target in (outside, prod):  # junction to an unprotected dir, and to a protected one
        link = ws / f"link_{target.name}"
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, check=True)
        try:
            with pytest.raises(PermissionError):
                TW.write_text(ws, f"{link.name}/x.txt", "no", roots=rl)
            assert not (target / "x.txt").exists()
        finally:
            link.rmdir()  # removes the junction only, never the target
    TW.destroy("t4", repo, tmp_path / "ws")


def test_real_config_lists_both_groups():
    data = json.loads(TW.ROOTS_FILE.read_text(encoding="utf-8"))
    assert "D:/MOM Rig/script-corpus" in data["frozen"] and "C:/dogs-work" in data["frozen"]
    assert "D:/Repos/hive-ai" in data["production"] and "C:/AR-Party-Horror" in data["production"]
    with pytest.raises(PermissionError):
        TW.assert_writable("D:/Repos/coach-app/x.txt")  # path is only resolved, never read


def test_os_deny_write_blocks_plain_open(tmp_path):
    prod = tmp_path / "prod_acl"
    prod.mkdir()
    TW.deny_write(prod)
    try:
        with pytest.raises(PermissionError):
            open(prod / "x.txt", "w").close()
    finally:
        TW.allow_write(prod)
    open(prod / "x.txt", "w").close()  # ACE removed: write works again
    assert (prod / "x.txt").exists()


def test_destroy_never_follows_a_junction_out_of_the_workspace(repo, tmp_path):
    precious = tmp_path / "precious"
    precious.mkdir()
    (precious / "keep.txt").write_text("original\n")
    ws = TW.create("t-junction", repo, "main", tmp_path / "ws", roots=[])
    subprocess.run(["cmd", "/c", "mklink", "/J", str(ws / "link"), str(precious)], capture_output=True, check=True)
    TW.destroy("t-junction", repo, tmp_path / "ws")
    assert not ws.exists()
    assert (precious / "keep.txt").read_text() == "original\n"
