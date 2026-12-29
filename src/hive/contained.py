"""Start a process so that end(), and the death of this process, end it AND everything it started. Stdlib only.

Windows: a kill-on-close Job Object without breakaway (source_workflow._CheckJob); the child is assigned before its first instruction,
and the handle dies with this process. Members started through a broker (service, WMI, scheduled task) are not in the job.

Linux: this file runs as a small guard between us and the command. The guard is a child subreaper, so orphans and setsid escapees come back
to it, and the kernel signals it when we die (PR_SET_PDEATHSIG). Limits: a guard that is itself SIGKILLed (OOM) takes only its direct child
along; work handed to a broker (systemd-run, D-Bus activation, cron) is not a descendant; PDEATHSIG follows the thread that started the
guard, so call start() from a thread that outlives the job. A cgroup would close the first two and needs delegation we do not assume."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time

PDEATHSIG, SUBREAPER, END_S = 1, 36, 15   # prctl options; seconds the guard gets to clean up


def start(argv, **popen):
    """-> (Popen, end). end() may be called any number of times, also after the process has finished by itself."""
    if os.name == "nt":
        from .source_workflow import _CheckJob
        job = _CheckJob()
        try:
            popen["creationflags"] = popen.get("creationflags", 0) | job.flags
            p = subprocess.Popen(argv, **popen)
            try:
                job.adopt(p)
            except BaseException:
                p.kill()
                p.wait()
                raise
        except BaseException:
            job.close()
            raise

        def end():
            job.stop()
            p.wait()
        return p, end
    p = subprocess.Popen([sys.executable, "-I", __file__, str(os.getpid()), *argv], start_new_session=True, **popen)

    def end():
        if p.poll() is None:
            p.terminate()
        try:
            p.wait(END_S)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
    return p, end


def _children(me):
    for name in os.listdir("/proc"):
        if name.isdigit():
            try:
                with open(f"/proc/{name}/stat", "rb") as f:
                    if int(f.read().rsplit(b")", 1)[1].split()[1]) == me:
                        yield int(name)
            except OSError:
                pass   # it ended meanwhile


def _guard(parent, argv):
    """Linux only. Run argv; when it ends, when we are told to stop or when `parent` dies, kill every descendant."""
    import ctypes
    prctl = ctypes.CDLL(None, use_errno=True).prctl
    stop = {signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGCHLD}
    signal.pthread_sigmask(signal.SIG_BLOCK, stop)   # collected with sigwait below, so none can slip in between two steps
    if prctl(SUBREAPER, 1, 0, 0, 0) or prctl(PDEATHSIG, signal.SIGTERM, 0, 0, 0):
        raise OSError(ctypes.get_errno(), "cannot contain the job")
    if os.getppid() != parent:
        return 1   # it died before we asked to be told

    def child():
        signal.pthread_sigmask(signal.SIG_UNBLOCK, stop)
        prctl(PDEATHSIG, signal.SIGKILL, 0, 0, 0)
    p = subprocess.Popen(argv, preexec_fn=child)
    try:
        while signal.sigwait(stop) == signal.SIGCHLD and p.poll() is None:
            pass
    finally:
        code, deadline = p.poll(), time.monotonic() + END_S - 5
        while time.monotonic() < deadline:   # killing a parent hands us its children, so look again until there are none
            for pid in _children(os.getpid()):
                os.kill(pid, signal.SIGKILL)   # our own unreaped child: the pid cannot have been reused
            try:
                if not os.waitpid(-1, os.WNOHANG)[0]:
                    time.sleep(.01)
            except ChildProcessError:
                break
    return 1 if code is None else code if code >= 0 else 128 - code


if __name__ == "__main__":
    sys.exit(_guard(int(sys.argv[1]), sys.argv[2:]))
