"""Updates for the standalone app. Sparkle replaces Origo itself, and PyPI supplies newer downloaders.

update.py keeps the shared state, the schedule and the three modes. It uses this instead of Homebrew when the app
carries its own helpers, so each copy of Origo has exactly one updater.
"""
import os
import threading
from http.client import HTTPException
from pathlib import Path

import objc
from AppKit import NSObject

from . import downloaders, jobs, mac, tools, update

_sparkle = None


class Sparkle(NSObject):
    """Sparkle's delegate. Origo shows the offers itself, so this only passes on what Sparkle finds.

    Sparkle checks the feed's and the disk image's EdDSA signatures, and the new app's code signature.
    """
    def start(self):
        # Scanning for its classes would take half a second on the main thread, and only one is needed.
        objc.loadBundle("Sparkle", {}, bundle_path=str(tools.APP / "Frameworks/Sparkle.framework"), scan_classes=False)
        # PyObjC knows Apple's frameworks but not Sparkle, so say that this argument returns an error.
        objc.registerMetaDataForSelector(b"SPUUpdater", b"startUpdater:",
                                         {"arguments": {2: {"type": b"^@", "type_modifier": objc._C_OUT}}})
        self.done = threading.Event()
        self.item = self.error = self.restart = None
        controller = objc.lookUpClass("SPUStandardUpdaterController").alloc()
        self.controller = controller.initWithStartingUpdater_updaterDelegate_userDriverDelegate_(False, self, None)
        ok, error = self.controller.updater().startUpdater_(None)
        if not ok:
            raise update.UpdateError(error.localizedDescription())
        return self

    def updater_didFindValidUpdate_(self, updater, item):
        self.item = item

    def updater_didAbortWithError_(self, updater, error):
        self.error = error

    # Sparkle calls this once the replacement is verified and waiting. It's put in place when Origo quits.
    @objc.typedSelector(b"Z@:@@@?")
    def updater_willInstallUpdateOnQuit_immediateInstallationBlock_(self, updater, item, install):
        self.restart = install
        self.done.set()
        return True

    @objc.typedSelector(b"v@:@q@")
    def updater_didFinishUpdateCycleForUpdateCheck_error_(self, updater, check, error):
        self.done.set()


def _on_main(work):
    """Sparkle only works on the main thread. Wait for the answer here."""
    done, out = threading.Event(), {}

    def go():
        try:
            out["value"] = work()
        except Exception as error:  # noqa: BLE001 - raised again below, on the thread that asked
            out["error"] = error
        finally:
            done.set()
    mac.on_main(go)
    while not done.wait(1):
        if update._stopping.is_set():
            raise update.UpdateError("Origo is quitting.")
    if "error" in out:
        raise out["error"]
    return out["value"]


def ready():
    """Load Sparkle on first use. The launch test calls this too, so a build that can't update never ships."""
    global _sparkle
    if _sparkle is None:
        _sparkle = _on_main(lambda: Sparkle.alloc().init().start())
    return _sparkle


def _run(start):
    """Run one Sparkle check to its end. It can include a download, so it has no time limit of its own."""
    s = ready()

    def go():
        if s.controller.updater().sessionInProgress():
            raise update.UpdateError("Another update check is still running.")
        s.item = s.error = None
        s.done.clear()
        start(s.controller.updater())
    _on_main(go)
    while not s.done.wait(1):
        if update._stopping.is_set():
            raise update.UpdateError("Origo is quitting.")
    # Finding nothing new also ends in an "error", with this code.
    if s.error and s.error.code() != 1001:
        raise update.UpdateError(s.error.localizedDescription())
    return s


def app_path():
    """Where this copy is installed, or None if it's running from the disk image or a temporary, translocated folder."""
    app = tools.APP.parent
    if "/AppTranslocation/" in str(app) or os.statvfs(app).f_flag & os.ST_RDONLY:
        return None
    return app


def outdated():
    """PyPI and Origo's releases are separate, so trouble with one never hides an update from the other."""
    new, error = [], None
    try:
        new = downloaders.outdated()
    except (downloaders.DownloaderError, OSError, HTTPException, ValueError, LookupError) as e:
        error = e
    if app_path():
        s = None
        try:
            s = _run(lambda updater: updater.checkForUpdateInformation())
        except update.UpdateError as e:
            error = e
        if s and s.item:
            version = str(s.item.displayVersionString())
            new.insert(0, {"name": "origo", "version": version, "notes": str(s.item.itemDescription() or "")})
    if error and not new:
        raise update.UpdateError(str(error))
    return new


def install(new):
    """Called while no job is running. Downloaders first, because they don't need a restart."""
    failed = []
    for n in new:
        if n["name"] != "origo":
            try:
                downloaders.install(n["name"], n["version"])
            except (OSError, HTTPException) as e:  # the network, so the next check can try again
                failed.append(str(e))
            except Exception as e:  # noqa: BLE001 - a release that doesn't work here, in whatever way
                downloaders.REJECTED.add((n["name"], n["version"]))
                failed.append(str(e))
    update.state["tools"] = downloaders.installed()
    jobs.READY.set()  # Sparkle's download can be slow, and it only replaces Origo after it quits
    if any(n["name"] == "origo" for n in new):
        s = _run(lambda updater: updater.checkForUpdatesInBackground())
        if not s.restart:
            raise update.UpdateError("Origo couldn't prepare the new version. Download it from the releases page.")
        update.state["restart"] = str(s.item.displayVersionString())
        update.state["notes"] = {update.state["restart"]: str(s.item.itemDescription() or "")}
    elif failed:  # a new Origo may be the fix, so offer that first
        raise update.UpdateError(" ".join(failed))


def restart():
    """Sparkle quits Origo, swaps in the new version and opens it."""
    if not _sparkle or not _sparkle.restart:
        raise update.UpdateError("There's no update ready to open.")
    if jobs.active():
        raise update.UpdateError("Wait for the current jobs to finish before restarting.")
    mac.on_main(_sparkle.restart)


def release_notes(version):
    offered = {n["version"]: n.get("notes") for n in update.state["available"] if n["name"] == "origo"}
    return offered.get(version) or update.state.get("notes", {}).get(version) or update.notes_for(
        version, (Path(tools.APP) / "Resources/CHANGELOG.md").read_text(encoding="utf-8"))
