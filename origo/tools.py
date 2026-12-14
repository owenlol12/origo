"""Running yt-dlp, gallery-dl and ffmpeg so that a job can be stopped at any moment."""
import contextlib
import os
import signal
import subprocess
import threading

_lock = threading.Lock()
_running = {}     # thread id -> its processes. A job has one thread, but making artwork overlaps a download.
_stopped = set()  # thread ids whose job was cancelled


class Stopped(Exception):
    """The user cancelled this job."""


def _kill(proc):
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)  # the whole group: yt-dlp starts ffmpeg itself


def run(cmd, on_line=lambda line: None):
    """Run a command, passing each output line to on_line. If that returns True, stop early.

    Returns (exit code, lines that on_line didn't use). Raises Stopped if the job was cancelled.
    """
    me, rest = threading.get_ident(), []
    with _lock:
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
                stopped = me in _stopped
    if stopped:
        raise Stopped
    return proc.returncode, rest


def check():
    """Raise Stopped if this thread's job was cancelled while no command was running."""
    if threading.get_ident() in _stopped:
        raise Stopped


def begin():
    with _lock:
        _stopped.discard(threading.get_ident())


def stop(thread_id):
    with _lock:
        _stopped.add(thread_id)
        for proc in _running.get(thread_id, []):
            _kill(proc)

