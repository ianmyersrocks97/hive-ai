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
