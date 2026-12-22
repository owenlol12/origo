"""Running yt-dlp, gallery-dl and ffmpeg so that a job can be stopped at any moment."""
import contextlib
import importlib.util
import os
import re
import signal
import subprocess
import sys
import threading
from pathlib import Path

# The standalone app carries its own helpers. Homebrew's copy, and a run from source, find them on PATH.
APP = Path(sys.executable).resolve().parents[1] if getattr(sys, "frozen", False) else None
if APP and not (APP / "Helpers/ffmpeg").is_file():
    APP = None
DOWNLOADERS = {"yt-dlp": "yt_dlp", "gallery-dl": "gallery_dl"}  # name -> Python module
UPDATED = None  # where the standalone app keeps newer downloaders. The app sets it.

_lock = threading.Lock()
_resume = threading.Condition(_lock)
_running = {}     # Each job owns all its processes, including those launched by conversion workers.
_worker = threading.local()
_stopped = set()  # thread ids whose job was cancelled
_paused = set()


def archives(name):
    """The standalone app's copies of a downloader, oldest first: [((2026, 12, 12), path), ...]."""
    found = []
    for folder in (UPDATED and UPDATED / f"{importlib.util.MAGIC_NUMBER.hex()}", APP / "Resources/downloaders"):
        for path in folder.glob(f"{name}-*.zip") if folder else ():
            if match := re.fullmatch(re.escape(name) + r"-(\d+(?:\.\d+)*)\.zip", path.name):
                found.append((tuple(map(int, match[1].split("."))), path))
    return sorted(found)


def command(cmd):
    """Swap a helper's name for the standalone app's own copy. It never falls back to one on PATH."""
    if not APP:
        return cmd
    name, *args = cmd
    if name in DOWNLOADERS:
        # gallery-dl can use yt-dlp for some sites, so it gets both. Each run is a separate process.
        paths = [archives(n)[-1][1] for n in dict.fromkeys((name, "yt-dlp"))]
        if name == "yt-dlp":
            args = ["--ffmpeg-location", str(APP / "Helpers"), "--no-js-runtimes",
                    "--js-runtimes", f"quickjs:{APP / 'Helpers/js'}", *args]
        return [str(APP / "MacOS/downloader"), "\n".join(map(str, paths)), DOWNLOADERS[name], *args]
    helper = APP / "Helpers" / name
    return [str(helper), *args] if helper.is_file() else cmd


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
        proc = subprocess.Popen(command(cmd), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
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
            with contextlib.suppress(ProcessLookupError, PermissionError):  # macOS gives the second for one that just ended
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

