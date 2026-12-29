"""The Windows launcher (source_workflow._CheckJob.popen) replaces subprocess.Popen's CreateProcess, so it must refuse what Popen refuses."""
import os
import subprocess
import sys

import pytest

from hive import source_workflow as SW

pytestmark = pytest.mark.skipif(os.name != "nt", reason="the Windows launcher")
BASE = {k: os.environ[k] for k in ("SYSTEMROOT", "PATH") if k in os.environ}


def launch(argv, **kw):
    job = SW._CheckJob()
    try:
        p = job.popen(argv, **kw)
        out, _ = p.communicate(timeout=60)
        return p.returncode, out
    finally:
        job.close()


def marker(tmp_path): return [sys.executable, "-c", f"open({str(tmp_path / 'ran')!r}, 'w').close()"]


@pytest.mark.parametrize("bad,error", [
    (dict(argv=["abc\0def", "--fail"]), ValueError),
    (dict(executable=sys.executable + "\0x"), ValueError),
    (dict(cwd=".\0x"), ValueError),
    (dict(env={"A": "1\0EXTRA_TEST_KEY=bad"}), ValueError),
    (dict(env={"A\0B": "1"}), ValueError),
    (dict(env={"X=Y": "1"}), ValueError),
    (dict(env={"": "1"}), ValueError),
    (dict(env={"A": 1}), TypeError),
    (dict(env={1: "a"}), TypeError),
    (dict(startupinfo=subprocess.STARTUPINFO() if os.name == "nt" else None), ValueError),
    (dict(shell=True), ValueError),
    (dict(close_fds=False), ValueError),
])
def test_what_popen_would_not_run_is_never_started(tmp_path, bad, error):
    bad = dict(bad)
    argv = marker(tmp_path) + bad.pop("argv", [])
    if "env" in bad:
        bad["env"] = {**BASE, **bad["env"]}
    with pytest.raises(error):
        launch(argv, **bad)
    assert not (tmp_path / "ran").exists()


def test_names_that_differ_only_in_case_are_refused(tmp_path):
    # stricter than Popen, which silently keeps one of the two
    with pytest.raises(ValueError):
        launch(marker(tmp_path), env={**BASE, "Hive_X": "1", "HIVE_X": "2"})
    assert not (tmp_path / "ran").exists()


def test_values_arrive_as_popen_would_deliver_them():
    env = {**BASE, "HIVE_X": "é 漢 \U0001F600 a=b", "=C:": "C:\\", "HIVE_EMPTY": ""}
    argv = [sys.executable, "-X", "utf8", "-c", "import os, sys; print(ascii((sys.argv[1:], os.environ['HIVE_X'], os.environ.get('HIVE_EMPTY'))))",
            'a "b" \\', "", "\U0001F600"]
    kw = dict(env=env, stdout=subprocess.PIPE, text=True)
    assert launch(argv, **kw) == (0, subprocess.run(argv, **kw).stdout)


def check(tmp_path, spec):
    jd = tmp_path / "job"
    (jd / "work").mkdir(parents=True)
    return SW._run_check(jd, {}, {"name": "t", "timeout_s": 60, **spec}, 1, 60)


@pytest.mark.parametrize("spec", [
    {"argv": [sys.executable, "-c", "import sys; sys.exit('--fail' in sys.argv)", "abc\0def", "--fail"]},
    {"argv": [sys.executable, "-c", "pass"], "env": {"A": "1\0EXTRA_TEST_KEY=bad"}},
])
def test_a_malformed_check_never_passes(tmp_path, spec):
    with pytest.raises(ValueError):
        check(tmp_path, spec)


def test_a_check_may_override_an_inherited_name_in_another_case(tmp_path):
    res = check(tmp_path, {"argv": [sys.executable, "-c", "import os, sys; sys.exit(os.environ['PATHEXT'] != '.HIVE')"], "env": {"PathExt": ".HIVE"}})
    assert res["status"] == "PASS"


# ---- the other two places that start a process and must own it from the first instant
SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")
DIES_WHILE_STARTING = """import ctypes, os, pathlib, subprocess, sys
sys.path.insert(0, sys.argv[1])
from hive import adapter_runtime, bounded
real = subprocess.Handle
def die_on_the_process_handle(h):
    pid = ctypes.WinDLL('kernel32').GetProcessId(ctypes.c_void_p(int(h)))   # 0 for the pipe and file handles
    if pid:
        pathlib.Path(sys.argv[2]).write_text(str(pid))
        os._exit(3)
    return real(h)
argv = [sys.executable, '-c', 'import time; time.sleep(60)']
if sys.argv[3] == 'bounded':
    subprocess.Handle = die_on_the_process_handle
    bounded.run_bounded(argv, timeout=60)
else:
    job = adapter_runtime.ChildJob()
    subprocess.Handle = die_on_the_process_handle
    job.start(argv, dict(os.environ), None, 'harmless')
"""


@pytest.mark.parametrize("who", ["bounded", "adapter"])
def test_an_owner_that_dies_while_starting_leaves_no_process(tmp_path, who):
    import ctypes
    assert subprocess.run([sys.executable, "-c", DIES_WHILE_STARTING, SRC, str(tmp_path / "pid"), who], timeout=60).returncode == 3
    k = ctypes.WinDLL("kernel32")
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(0x00100000 | 1, False, int((tmp_path / "pid").read_text()))   # SYNCHRONIZE | TERMINATE
    if not h:
        return
    h = ctypes.c_void_p(h)
    try:
        ended = k.WaitForSingleObject(h, 5000) == 0
        if not ended:
            k.TerminateProcess(h, 1)   # our own stranded child
        assert ended, "a child outlived the owner that was starting it"
    finally:
        k.CloseHandle(h)


def test_a_bounded_run_whose_end_is_not_confirmed_is_not_a_success(monkeypatch):
    from hive import bounded
    real = SW._CheckJob.stop
    monkeypatch.setattr(SW._CheckJob, "stop", lambda self, *a: real(self, *a) and False)
    with pytest.raises(OSError, match="not confirmed"):
        bounded.run_bounded([sys.executable, "-c", "print(42)"], timeout=60)


def test_an_unconfirmed_timeout_leaves_no_input_on_disk(monkeypatch, tmp_path):
    from hive import bounded
    real = SW._CheckJob.stop
    monkeypatch.setattr(SW._CheckJob, "stop", lambda self, *a: real(self, *a) and False)
    for _ in range(5):
        with pytest.raises(OSError, match="not confirmed"):
            bounded.run_bounded([sys.executable, "-c", "import time; time.sleep(30)"], timeout=.08, input="private", temp_dir=tmp_path)
    assert not list(tmp_path.iterdir())
