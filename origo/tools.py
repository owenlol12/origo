"""Running yt-dlp, gallery-dl and ffmpeg so that a job can be stopped at any moment."""
import contextlib
import os
import signal
import subprocess
import threading

_lock = threading.Lock()
_resume = threading.Condition(_lock)
_running = {}     # Each job owns all its processes, including those launched by conversion workers.
_worker = threading.local()
_stopped = set()  # thread ids whose job was cancelled
_paused = set()


class Stopped(Exception):
    """The user cancelled this job."""


def submit(pool, task, *args):
    """Group a helper's processes with the caller. The caller must join helpers before releasing its job."""
    owner = threading.get_ident()

    def child():
        _worker.owner = owner
        try:
            check()
            return task(*args)
        finally:
            del _worker.owner

    return pool.submit(child)


def _kill(proc):
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)  # the whole group: yt-dlp starts ffmpeg itself


def run(cmd, on_line=lambda line: None):
    """Run a command, passing each output line to on_line. If that returns True, stop early.

    Returns (exit code, lines that on_line didn't use). Raises Stopped if the job was cancelled.
    """
    me, rest = getattr(_worker, "owner", threading.get_ident()), []
    with _resume:
        _resume.wait_for(lambda: me not in _paused)
        if me in _stopped:
            raise Stopped
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, errors="replace", start_new_session=True)
        _running.setdefault(me, []).append(proc)
    with proc:
        try:
            for line in proc.stdout:
                used = on_line(line.strip())
                if used is True:
                    _kill(proc)
                    break
                if used is None and line.strip():
                    rest.append(line.strip())
            proc.wait()
        finally:
            _kill(proc)
            with _lock:
                _running[me].remove(proc)
                if not _running[me]:
                    del _running[me]
                stopped = me in _stopped
    if stopped:
        raise Stopped
    return proc.returncode, rest


def check():
    """Also pause direct downloads between reads, when there is no child to suspend."""
    me = getattr(_worker, "owner", threading.get_ident())
    if me in _paused:
        with _resume:
            _resume.wait_for(lambda: me not in _paused)
    if me in _stopped:
        raise Stopped


def pause(thread_id, paused):
    """Each downloader runs in its own process group, including any fragment workers."""
    with _resume:
        if paused:
            _paused.add(thread_id)
        else:
            _paused.discard(thread_id)
            _resume.notify_all()
        for proc in _running.get(thread_id, []):
            with contextlib.suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGSTOP if paused else signal.SIGCONT)


def begin():
    with _lock:
        _stopped.discard(threading.get_ident())
        _paused.discard(threading.get_ident())


def stop(thread_id):
    with _resume:
        _stopped.add(thread_id)
        _paused.discard(thread_id)
        _resume.notify_all()
        for proc in _running.get(thread_id, []):
            _kill(proc)

