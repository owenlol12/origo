"""Keeping Origo and its downloaders current, through Homebrew.

Homebrew fetches each new version over HTTPS, checks it against the checksum in its formula, and installs it.
Sites change often, so a current yt-dlp matters more than anything else here.
"""
import contextlib
import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

from . import __version__, jobs

TAP = "owenlol12/origo"
ORIGO = f"{TAP}/origo"
TOOLS = ("yt-dlp", "gallery-dl")
EVERY = 24 * 3600
ENV = {"HOMEBREW_NO_AUTO_UPDATE": "1", "HOMEBREW_NO_ENV_HINTS": "1", "HOMEBREW_NO_INSTALL_CLEANUP": "1",
       "HOMEBREW_NO_INSTALLED_DEPENDENTS_CHECK": "1", "HOMEBREW_NO_COLOR": "1", "HOMEBREW_NO_EMOJI": "1"}

_busy = threading.Lock()
state = {"status": "idle", "text": "", "available": [], "restart": False, "version": __version__, "tools": {},
         "published": True}


class UpdateError(Exception):
    pass


def brew(*args, timeout=1800):
    path = shutil.which("brew")
    if not path:
        raise UpdateError("Updates need Homebrew, and it isn't installed.")
    # Its own session, so quitting Origo never stops Homebrew halfway through an install.
    r = subprocess.run([path, *args], capture_output=True, text=True, env={**os.environ, **ENV},
                       stdin=subprocess.DEVNULL, start_new_session=True, timeout=timeout)
    if r.returncode:
        lines = [x for x in (r.stderr or r.stdout).splitlines() if x.strip()]
        error = next((x.removeprefix("Error: ") for x in lines if x.startswith("Error")), None)
        raise UpdateError(error or (lines[-1] if lines else "Homebrew couldn't finish."))
    return r.stdout


def installed():
    """{name: version} for the parts that Homebrew installed on this Mac."""
    found = {}
    for line in brew("list", "--formula", "--versions").splitlines():
        name, *versions = line.split()
        if name in (*TOOLS, "origo") and versions:
            found[name] = versions[-1]
    return found


def outdated(names):
    """Ask only about our installed formulae. Named 'brew outdated' returns a failure when updates exist."""
    wanted = [ORIGO if name == "origo" else name for name in names]
    if not wanted:
        return []
    data = json.loads(brew("info", "--formula", "--json=v2", *wanted))
    updates = []
    for f in data["formulae"]:
        if f["full_name"] in wanted and f["outdated"] and not f["pinned"]:
            revision = f"_{f['revision']}" if f["revision"] else ""
            updates.append({"name": f["name"], "version": f["versions"]["stable"] + revision})
    return updates


def check(install):
    """Look for new versions and, if asked, install them once nothing is running."""
    if not _busy.acquire(blocking=False):
        return
    try:
        state.update(status="checking", text="Checking for updates…")
        brew("update", "--quiet")
        have = installed()
        # A copy built with packaging/install.sh has nowhere to get a new Origo from, only new downloaders.
        state["published"] = (Path(brew("--repository", TAP).strip()) / ".git").exists()
        if not state["published"]:
            have.pop("origo", None)
        new = outdated(have)
        state.update(available=new, tools={k: v for k, v in have.items() if k != "origo"})
        if new and install:
            _install(new)
        state.update(status="idle", text=_summary(), checked=time.time())
    except (UpdateError, OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as e:
        state.update(status="error", text=f"Couldn't update. {e}"[:300])
    finally:
        jobs.READY.set()
        _busy.release()


def _install(new):
    names = [n["name"] for n in new]
    state.update(status="updating", text="Waiting for the current jobs to finish…")
    jobs.pause_when_idle()
    state.update(text=f"Installing {_list(new)}…")
    brew("upgrade", "--formula", *(ORIGO if n == "origo" else n for n in names))
    tools = [n for n in names if n != "origo"]
    if tools:
        brew("cleanup", *tools)  # the old Origo stays until the next launch, because it's the one running
    state.update(available=[], tools={k: v for k, v in installed().items() if k != "origo"},
                 restart=state["restart"] or "origo" in names)


def tidy():
    """Remove older versions of Origo that an update left behind."""
    with contextlib.suppress(UpdateError, OSError, subprocess.TimeoutExpired):
        brew("cleanup", "origo")


def _list(new):
    return " and ".join(f"{'Origo' if n['name'] == 'origo' else n['name']} {n['version']}" for n in new)


def _summary():
    if state["available"]:
        return f"{_list(state['available'])} available."
    if state["restart"]:
        return "Restart Origo to finish updating."
    return "Everything is up to date." if state["published"] else "The downloaders are up to date."


def keep_current(settings, save_checked):
    """Check once a day while Origo is open. settings() is read each time, so a change applies at once."""
    tidy()
    while True:
        s = settings()
        if s["autoUpdate"] and time.time() - s.get("updateChecked", 0) > EVERY:
            check(install=True)
            if state["status"] == "idle":
                save_checked(time.time())
        time.sleep(1800)
