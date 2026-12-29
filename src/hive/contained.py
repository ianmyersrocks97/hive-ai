"""Start a process so that end(), and the death of this process, end it AND everything it started. Stdlib only.
end() returns only when that is confirmed; otherwise it raises Leftover, which names what is left when it can.

Windows: a kill-on-close Job Object without breakaway (source_workflow._CheckJob). The child is created inside the job, and the handle dies
with this process. Work started through a broker (service, WMI, scheduled task) is not in the job.

Linux: this file runs as a small guard between us and the command. The guard is a child subreaper, so orphans and setsid escapees come back
to it, and the kernel signals it when we die (PR_SET_PDEATHSIG).

What this code CANNOT do on Linux:
- A guard that is SIGKILLed on its own (OOM killer, an operator) takes only its direct child with it, and only if that command did not change
  its credentials (which clears the parent-death signal). Deeper descendants survive. end() then raises; it cannot kill them.
- Work handed to systemd-run, D-Bus activation, cron or at is not a descendant. Nothing here tracks or ends it: jobs must not use them.
- PDEATHSIG follows the thread that started the guard, so call start() from a thread that outlives the job.

Therefore the systemd unit that runs HIVE must give the service its own cgroup and stop the whole of it: Slice=troll-ai.slice,
KillMode=control-group (the default; never process, mixed or none), SendSIGKILL=yes, and no Delegate= that would let a job move itself out.
That covers every descendant when the unit stops or the supervisor dies. It does not cover a guard killed while the supervisor keeps running,
nor work handed to a broker."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time

PDEATHSIG, SUBREAPER, END_S = 1, 36, 15   # prctl options; seconds the guard gets to clean up
CLEAN = "clean"   # what the guard reports when it has no child left; anything else, silence included, is a failure


class Leftover(RuntimeError):
    """The end of the job's processes could not be confirmed."""


def start(argv, **popen):
    """-> (Popen, end). end() may be called any number of times, also after the process has finished by itself."""
    if os.name == "nt":
        from .source_workflow import _CheckJob
        job = _CheckJob()
        try:
            p = job.popen(argv, **popen)
        except BaseException:
            job.close()
            raise

        def end():
            if not job.stop():
                raise Leftover("the end of the job's processes is not confirmed: the job object did not read back empty")
            p.wait()
        return p, end
    read, write = os.pipe()
    # SIGTERM stays blocked across exec, so a stop that arrives while the guard is still starting waits for it instead of killing it mute
    mask = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
    try:
        p = subprocess.Popen([sys.executable, "-I", __file__, str(os.getpid()), str(write), *argv], start_new_session=True, pass_fds=(write,), **popen)
    except BaseException:
        os.close(read)
        raise
    finally:
        os.close(write)
        signal.pthread_sigmask(signal.SIG_SETMASK, mask)
    said = []

    def end():
        if not said:
            if p.poll() is None:
                p.terminate()
            try:
                p.wait(END_S)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()
            with os.fdopen(read, "rb") as f:   # only the guard held the other end, so this cannot block now
                said.append(f.read().decode("utf-8", "replace"))
        if said[0] != CLEAN:
            raise Leftover("the end of the job's processes is not confirmed: " + (said[0] or f"its guard ended ({p.returncode}) without saying"))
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


def _named(me):
    for pid in _children(me):
        try:
            with open(f"/proc/{pid}/stat", "rb") as f:   # "pid (name) state ...": D = stuck in the kernel, Z = dead but not collected
                name, rest = f.read().rsplit(b")", 1)
                yield f"pid {pid} ({name.split(b'(', 1)[1].decode('utf-8', 'replace')}, state {rest.split()[0].decode()})"
        except OSError:
            yield f"pid {pid}"
        yield from _named(pid)


def _sweep(me):
    """Kill until this process has no child left. -> CLEAN, or what is still there after the time limit."""
    deadline = time.monotonic() + END_S - 5
    while True:
        for pid in _children(me):   # killing a parent hands us its children, so look again until there are none
            try:
                os.kill(pid, signal.SIGKILL)   # our own unreaped child: the pid cannot have been reused
            except OSError:
                pass   # it stays in the report
        try:
            reaped = os.waitpid(-1, os.WNOHANG)[0]
        except ChildProcessError:
            return CLEAN   # the kernel's word, not the process list's: as subreaper, no child means no descendant
        if time.monotonic() > deadline:
            if reaped:   # that may have been the last one: ask the kernel once more
                try:
                    os.waitpid(-1, os.WNOHANG)
                except ChildProcessError:
                    return CLEAN
            return "still alive: " + (", ".join(_named(me))[:1000] or "a child the process list does not show")
        if not reaped:
            time.sleep(.01)


def _guard(parent, status, argv):
    """Linux only. Run argv; when it ends, when we are told to stop or when `parent` dies, kill every descendant and report on fd `status`."""
    import ctypes
    prctl = ctypes.CDLL(None, use_errno=True).prctl
    stop = {signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGCHLD}
    signal.pthread_sigmask(signal.SIG_BLOCK, stop)   # collected with sigwait below, so none can slip in between two steps
    if prctl(SUBREAPER, 1, 0, 0, 0) or prctl(PDEATHSIG, signal.SIGTERM, 0, 0, 0):
        raise OSError(ctypes.get_errno(), "cannot contain the job")
    if os.getppid() != parent:
        return 1   # it died before we asked to be told

    guard = os.getpid()

    def child():
        signal.pthread_sigmask(signal.SIG_UNBLOCK, stop)
        # armed too late if the guard is already gone: then the kernel will never send it, so do not run at all
        if prctl(PDEATHSIG, signal.SIGKILL, 0, 0, 0) or os.getppid() != guard:
            os._exit(126)
    try:
        p = subprocess.Popen(argv, preexec_fn=child)
    except BaseException:
        os.write(status, CLEAN.encode())   # nothing was started
        raise
    try:
        while signal.sigwait(stop) == signal.SIGCHLD and p.poll() is None:
            pass
    finally:
        code = p.poll()
        report = _sweep(guard)
        try:
            os.write(status, report.encode())
        except OSError:
            pass   # nobody is left to tell
        if report != CLEAN:
            print(report, file=sys.stderr)
    return 1 if code is None else code if code >= 0 else 128 - code


if __name__ == "__main__":
    sys.exit(_guard(int(sys.argv[1]), int(sys.argv[2]), sys.argv[3:]))
