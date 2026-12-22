"""Keeping Origo and its downloaders current.

The standalone app updates through standalone.py. Every other copy uses Homebrew, which fetches each new version over
HTTPS, checks it against the checksum in its formula, and installs it.
Sites change often, so a current yt-dlp matters more than anything else here.
"""
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from AppKit import NSRunningApplication

from . import __version__, jobs, tools
from .downloaders import DownloaderError

BUNDLE_ID = "io.github.owenlol12.origo"
TAP = "owenlol12/origo"
ORIGO = f"{TAP}/origo"
TOOLS = ("yt-dlp", "gallery-dl")
EVERY = 24 * 3600
MODES = ("auto", "suggest", "manual")
ENV = {"HOMEBREW_NO_AUTO_UPDATE": "1", "HOMEBREW_NO_ENV_HINTS": "1", "HOMEBREW_NO_INSTALL_CLEANUP": "1",
       "HOMEBREW_NO_AUTOREMOVE": "1",
       "HOMEBREW_NO_INSTALLED_DEPENDENTS_CHECK": "1", "HOMEBREW_NO_COLOR": "1", "HOMEBREW_NO_EMOJI": "1"}

_busy = threading.Lock()
_wake = threading.Event()
_stopping = threading.Event()
state = {"status": "idle", "text": "", "available": [], "restart": "", "version": __version__, "tools": {},
         "published": True, "checked": 0, "blocked": ""}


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


def _standalone():
    """The other updater, if this copy carries its own helpers."""
    if not tools.APP:
        return None
    from . import standalone
    return standalone


def installed():
    """{name: version} for the parts that Homebrew installed on this Mac."""
    found = {}
    for line in brew("list", "--formula", "--versions").splitlines():
        name, *versions = line.split()
        if name in (*TOOLS, "origo") and versions:
            found[name] = versions[-1]
    return found


def _published(keg):
    """A stable Origo from the public tap. A local build can have the very same name and version."""
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:_\d+)?", keg.name):
        return False
    try:
        receipt = json.loads((keg / "INSTALL_RECEIPT.json").read_bytes())
        return receipt["source"]["tap"] == TAP
    except (OSError, ValueError, KeyError, TypeError):
        return False


def running_keg():
    """Find the running executable independently of Homebrew's changing opt link."""
    exe = Path(sys.executable).resolve()
    if exe.parts[-4:] != ("Origo.app", "Contents", "MacOS", "Origo"):
        return None
    keg = exe.parents[3]
    if keg.parts[-3:-1] == ("Cellar", "origo") and _published(keg):
        return keg
    return None


def app_path():
    """The path that stays the same across updates, for the Finder action. None if this copy isn't installed."""
    if source := _standalone():
        return source.app_path()
    keg = running_keg()
    return keg and keg.parents[2] / "opt/origo/Origo.app"


def _linked(keg):
    return (keg.parents[2] / "opt" / "origo").resolve()


def _verify(keg, expected):
    """Check the linked replacement before offering a restart or cleaning up an older copy."""
    target = _linked(keg)
    app = target / "Origo.app"
    if target.parent != keg.parent or target.name != expected or not _published(target):
        raise UpdateError("Homebrew hasn't linked the expected version of Origo.")
    _verify_app(app, expected)
    return app


def _verify_app(app, expected):
    info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    if (not isinstance(info, dict) or info.get("CFBundleIdentifier") != BUNDLE_ID
            or info.get("CFBundleShortVersionString") != expected.split("_")[0]
            or not os.access(app / "Contents" / "MacOS" / "Origo", os.X_OK)):
        raise UpdateError("The installed app doesn't match the update.")
    if subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(app)],
                      capture_output=True, timeout=60).returncode:
        raise UpdateError("The new copy of Origo failed its signature check.")


def test_launch(app):
    """Launch the installed executable with a clean profile, no visible window and no updater."""
    with tempfile.TemporaryDirectory(prefix="origo-launch-") as profile:
        env = {**os.environ, "TMPDIR": profile, "ORIGO_SETTINGS": str(Path(profile) / "settings.json"),
               "PYINSTALLER_RESET_ENVIRONMENT": "1"}
        result = subprocess.run([str(app / "Contents/MacOS/Origo"), "--test-launch"], env=env,
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=45)
        if result.returncode or b"ORIGO-READY" not in result.stdout.splitlines():
            raise UpdateError("The replacement didn't open successfully.")


def _rollback(keg, version):
    """Remove only the failed, newly linked version. Homebrew owns all the links and receipts."""
    failed = keg.parent / version
    if (failed == keg or _linked(keg) != failed or not _published(failed) or not _published(keg)
            or {p for p in keg.parent.iterdir() if p.is_dir()} != {keg, failed}):
        raise UpdateError("The installation changed. Kept both versions for inspection.")
    _verify_app(keg / "Origo.app", keg.name)
    preview = brew("uninstall", "--formula", "--dry-run", ORIGO)
    targets = [line for line in preview.splitlines() if line.startswith("Would uninstall ")]
    copies = NSRunningApplication.runningApplicationsWithBundleIdentifier_(BUNDLE_ID)
    if (targets != [f"Would uninstall origo {version}"] or _linked(keg) != failed
            or any(app.processIdentifier() != os.getpid() for app in copies)):
        raise UpdateError("Couldn't isolate the failed update. Kept both versions.")
    brew("uninstall", "--formula", ORIGO)
    brew("link", ORIGO)
    _verify(keg, keg.name)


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


def check(install, save=None, *, scheduled=False):
    """Look for new versions and, if asked, install them once nothing is running."""
    if state["restart"] or _stopping.is_set() or not _busy.acquire(blocking=False):
        return
    try:
        state.update(status="checking", text="Checking for updates…")
        if tools.APP:
            try:
                return _check_standalone(_standalone(), install, save, scheduled)
            except (UpdateError, DownloaderError):
                raise
            except Exception as e:  # noqa: BLE001 - PyObjC, Sparkle and PyPI can fail in many ways, and none may end the schedule
                raise UpdateError(str(e)) from e
        # An explicit install still rechecks the formulae and pins, but needn't fetch the same tap twice.
        if not (install and state["available"] and 0 <= time.time() - state["checked"] < 300):
            brew("update", "--quiet")
        if _stopping.is_set():
            return
        have = installed()
        keg = running_keg()
        state["published"] = keg is not None
        if not keg:
            have.pop("origo", None)
        elif (linked := _linked(keg)) != keg:
            # Homebrew may already have upgraded the app outside this process.
            _verify(keg, linked.name)
            state.update(restart=linked.name, available=[])
            state.update(status="idle", text=_summary())
            return
        offered = state["available"]
        new = outdated(have)
        state.update(available=new, tools={k: v for k, v in have.items() if k != "origo"})
        # If the set of offered packages changed, let the user review the new list first.
        if new and install and (scheduled or not offered or offered == new):
            allowed = [n for n in new if not (scheduled and n["name"] == "origo" and n["version"] == state["blocked"])]
            if allowed and _install(allowed, keg, scheduled, save):
                state["available"] = [n for n in new if n not in allowed]
        state.update(status="idle", text=_summary())
        if not (_stopping.is_set() or scheduled and _wake.is_set()):
            state["checked"] = time.time()
            if save:
                save({"updateChecked": state["checked"], "updateAvailable": state["available"]})
    except (UpdateError, DownloaderError, OSError, ValueError, KeyError, TypeError, plistlib.InvalidFileException,
            subprocess.TimeoutExpired) as e:
        state.update(status="error", text=f"Couldn't update. {e}"[:300])
    finally:
        jobs.READY.set()
        _busy.release()


def _check_standalone(source, install, save, scheduled):
    """The same offer and consent rules as below, without Homebrew."""
    offered, new = state["available"], source.outdated()
    state["published"] = bool(source.app_path())  # a copy on the disk image can only update its downloaders
    state.update(available=new, tools=source.downloaders.installed())
    if new and install and (scheduled or not offered or offered == new):
        state.update(status="updating", text="Waiting for the current jobs to finish…")
        jobs.pause_when_idle(_wake if scheduled else _stopping)
        if not (_stopping.is_set() or scheduled and _wake.is_set()):
            state.update(text=f"Installing {_list(new)}…")
            source.install(new)
            state["available"] = []
    state.update(status="idle", text=_summary())
    if not (_stopping.is_set() or scheduled and _wake.is_set()):
        state["checked"] = time.time()
        if save:
            save({"updateChecked": state["checked"], "updateAvailable": state["available"]})


def _install(new, keg, scheduled, save):
    names = [n["name"] for n in new]
    state.update(status="updating", text="Waiting for the current jobs to finish…")
    jobs.pause_when_idle(_wake if scheduled else _stopping)
    if _stopping.is_set() or scheduled and _wake.is_set():
        return False
    state.update(text=f"Installing {_list(new)}…")
    brew("upgrade", "--formula", *(ORIGO if n == "origo" else n for n in names))
    if "origo" in names:
        version = next(n["version"] for n in new if n["name"] == "origo")
        state.update(text=f"Checking that Origo {version} opens…")
        try:
            test_launch(_verify(keg, version))
        except (UpdateError, OSError, ValueError, plistlib.InvalidFileException, subprocess.TimeoutExpired) as exc:
            state.update(text="Restoring the previous version…", blocked=version)
            _rollback(keg, version)
            if save:
                save({"updateBlocked": version})
            raise UpdateError(f"Origo {version} failed its launch check. Restored {keg.name}.") from exc
        state.update(restart=version, available=[], blocked="")
        if save:
            save({"updateBlocked": ""})
    tools = [n for n in names if n != "origo"]
    if tools:
        brew("cleanup", *tools)
    state.update(available=[], tools={k: v for k, v in installed().items() if k != "origo"})
    return True


def tidy():
    """Only the successfully opened, linked app may retire its predecessor."""
    if tools.APP:  # Sparkle replaces the app in place
        return
    keg = running_keg()
    if not keg or _linked(keg) != keg or keg.name.split("_")[0] != __version__:
        return
    others = [p for p in keg.parent.iterdir() if p != keg and p.is_dir()]
    if not others or not all(_published(p) for p in others):
        return
    _verify(keg, keg.name)
    copies = NSRunningApplication.runningApplicationsWithBundleIdentifier_(BUNDLE_ID)
    if not _stopping.is_set() and all(app.processIdentifier() == os.getpid() for app in copies):
        brew("cleanup", ORIGO)


def restart_target():
    if not state["restart"] or not (keg := running_keg()):
        raise UpdateError("There's no update ready to open.")
    if jobs.active():
        raise UpdateError("Wait for the current jobs to finish before restarting.")
    return _verify(keg, state["restart"])


def restart():
    """Quit into the new version. Homebrew's is a separate folder, so return the app to open once Origo has quit."""
    if source := _standalone():
        return source.restart()
    return restart_target()


def _list(new):
    return " and ".join(f"{'Origo' if n['name'] == 'origo' else n['name']} {n['version']}" for n in new)


def release_notes():
    """Show the same notes as the tagged release, straight from the tap updated by Homebrew."""
    version = state["restart"] or next((n["version"] for n in state["available"] if n["name"] == "origo"), __version__)
    version = version.split("_")[0]
    if source := _standalone():
        return source.release_notes(version)
    try:
        tap = Path(brew("--repository", TAP, timeout=10).strip())
        if tap.is_absolute():
            return notes_for(version, (tap / "CHANGELOG.md").read_text(encoding="utf-8"))
    except (UpdateError, OSError, UnicodeError, subprocess.TimeoutExpired):
        pass
    return "Release notes are unavailable in this Homebrew tap."


def notes_for(version, changelog):
    for section in re.split(r"^## ", changelog, flags=re.M):
        title, _, body = section.partition("\n")
        if title.startswith(f"[{version}] - "):
            notes = re.split(r"^\[.+?\]: ", body, maxsplit=1, flags=re.M)[0]
            return notes.replace("### ", "").replace("**", "").strip()
    return f"There are no release notes for {version}."


def _summary():
    if state["restart"]:
        return f"Origo {state['restart']} is ready to open."
    if state["available"]:
        return f"{_list(state['available'])} available."
    return "Everything is up to date." if state["published"] else "The downloaders are up to date."


def _newer(version):
    number = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:_\d+)?", str(version))
    return bool(number) and tuple(map(int, number.groups())) > tuple(map(int, __version__.split(".")))


def restore(settings):
    """Keep an offer visible across launches. Install always asks Homebrew for fresh candidates."""
    state["checked"] = settings["updateChecked"]
    state["blocked"] = settings.get("updateBlocked", "")
    offer = settings.get("updateAvailable")
    if isinstance(offer, list):  # another copy of Origo may have saved it, or this may be the version it offered
        offer = [n for n in offer if not (isinstance(n, dict) and n.get("name") == "origo" and not _newer(n.get("version")))]
    if (settings["updateMode"] == "suggest" and isinstance(offer, list) and offer
            and all(isinstance(n, dict) and n.get("name") in ("origo", *TOOLS)
                    and isinstance(n.get("version"), str) for n in offer)):
        state.update(available=offer, text=f"{_list(offer)} available.")


def settings_changed():
    """Interrupt both the daily timer and any scheduled install waiting for the queue."""
    with jobs.FINISHED:
        _wake.set()
        jobs.FINISHED.notify_all()


def stop():
    _stopping.set()
    settings_changed()


def keep_current(settings, save):
    """Run only while Origo is open. A failed check retries in half an hour."""
    with _busy:
        try:
            tidy()
        except (UpdateError, OSError, ValueError, plistlib.InvalidFileException, subprocess.TimeoutExpired) as e:
            state.update(status="error", text=f"Couldn't clean up the previous version. {e}"[:300])
    while not _stopping.is_set() and not state["restart"]:
        _wake.clear()
        s = settings()
        if s["updateMode"] == "manual":
            _wake.wait()
            continue
        age = time.time() - s["updateChecked"]
        if not 0 <= age < EVERY:
            check(s["updateMode"] == "auto", save, scheduled=True)
            age = 0
        _wake.wait(min(1800, EVERY - age))
