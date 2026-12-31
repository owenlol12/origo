#!/usr/bin/env python3
"""Origo: save links, or convert files you already have, in the exact format you need.

This is the Mac app's window. The page in ui/ is built into it and calls the methods of Api directly,
so there is no server and no open port.
"""
import base64
import contextlib
import json
import logging
import os
import re
import shutil
import signal
import socket
import sys
import threading
from pathlib import Path

import webview
from webview.dom import DOMEventHandler

from origo import finder, jobs, mac, media, storage, tools, update
from origo.fetch import BROWSERS
from origo.formats import FORMATS, clean, public

UI = Path(__file__).resolve().parent / "ui"
SETTINGS_FILE = Path(os.environ.get(
    "ORIGO_SETTINGS", Path.home() / "Library" / "Application Support" / "Origo" / "settings.json"))
DEFAULT_OUT = Path.home() / "Downloads"
SWITCHES = ("askEachTime", "notify", "explainQuality", "findLyrics")
TOOLS = ("yt-dlp", "gallery-dl", "ffmpeg", "cwebp")
MAX_LINKS = 200
SAVING = threading.Lock()
TEST_LAUNCH = "--test-launch" in sys.argv[1:]


# ---------- settings ----------

def load_settings():
    s = {"outDir": str(DEFAULT_OUT), "askEachTime": False, "browser": "", "choices": {}, "appearance": "system",
         "notify": True, "explainQuality": True, "findLyrics": True, "autoUpdate": True, "updateChecked": 0}
    with contextlib.suppress(OSError, ValueError):  # none yet, or unreadable
        s.update(storage.read_json(SETTINGS_FILE))
    # Keep the choice made in 1.1, including an explicit opt-out.
    s.setdefault("updateMode", "auto" if s["autoUpdate"] else "manual")
    if s["updateMode"] not in update.MODES:
        s["updateMode"] = "manual"
    if not isinstance(s["updateChecked"], (int, float)):
        s["updateChecked"] = 0
    return s


def save_settings(change):
    with SAVING:  # the page and the updater can both save at once
        return _save_settings(change)


def _save_settings(change):
    s = load_settings()
    if "outDir" in change:
        s["outDir"] = check_folder(change["outDir"])
    for key in SWITCHES:
        if key in change:
            s[key] = bool(change[key])
    if change.get("appearance") in ("system", "light", "dark"):
        s["appearance"] = change["appearance"]
    if change.get("updateMode") in update.MODES and s["updateMode"] != change["updateMode"]:
        s.update(updateMode=change["updateMode"], autoUpdate=change["updateMode"] == "auto",
                 updateChecked=0, updateAvailable=[])
    if "updateChecked" in change:
        s.update(updateChecked=change["updateChecked"], updateAvailable=change.get("updateAvailable", []))
    if "updateBlocked" in change:
        s["updateBlocked"] = change["updateBlocked"]
    if "browser" in change:
        s["browser"] = change["browser"] if change["browser"] in BROWSERS else ""
    if isinstance(change.get("choices"), dict):
        s["choices"] = change["choices"]
    storage.write_json(SETTINGS_FILE, s, indent=2)
    return s


def check_folder(path):
    """Return a usable absolute folder path, or raise ValueError with a friendly message."""
    if not path:
        raise ValueError("Choose a folder first.")
    p = Path(os.path.expanduser(path)).resolve()
    try:
        p.mkdir(parents=True, exist_ok=True)
    except OSError:
        raise ValueError("Can't create that folder.") from None
    if not os.access(p, os.W_OK):
        raise ValueError("Origo can't write to that folder.")
    return str(p)


# ---------- starting jobs ----------

def parse_links(text):
    """Split pasted text into links, in order, without repeats. Returns (links, rejected)."""
    words = list(dict.fromkeys((text or "").split()))
    good, bad = [], []
    for word in words:
        (good if re.match(r"https?://[^/\s]+", word) else bad).append(word)
    return good, bad


def start_downloads(data):
    links, bad = parse_links(data.get("links"))
    if bad:
        raise ValueError(f"This doesn't look like a link: {bad[0][:80]}")
    if not links:
        raise ValueError("Paste at least one link that starts with http.")
    if len(links) > MAX_LINKS:
        raise ValueError(f"That's {len(links)} links. Paste up to {MAX_LINKS} at a time.")
    fmt_id, out_dir, opts = what_to_make(data)
    browser = login()
    opts["lyrics"] = load_settings()["findLyrics"]
    return [jobs.submit(u, fmt_id, out_dir, opts, bool(data.get("everything")), browser) for u in links]


def login():
    browser = load_settings()["browser"]
    return browser if browser in BROWSERS else None


def start_conversions(data):
    paths = data.get("files")
    if not paths:
        raise ValueError("Choose at least one file.")
    fmt_id, out_dir, opts = what_to_make(data)
    if FORMATS[fmt_id].get("links_only"):
        raise ValueError("Choose a format.")
    opts["trash"] = bool(data.get("trash"))
    sources = [Path(p) for p in dict.fromkeys(paths)]
    if opts.get("group") == "one" and len(sources) > 1:
        return [jobs.submit(sources, fmt_id, out_dir, opts)]
    return [jobs.submit(p, fmt_id, out_dir, opts) for p in sources]


def advice(data):
    """What to say before converting: about the first chosen file whose sound the choice can't keep or add to."""
    fmt_id, paths = data.get("format"), data.get("files") or []
    if fmt_id not in FORMATS or FORMATS[fmt_id]["kind"] != "audio":
        return None
    for path in map(Path, paths[:20]):  # enough to notice, without reading a whole library first
        if not path.is_file() or jobs.kind_of(path) != "media":
            continue
        try:
            said = media.quality(fmt_id, clean(fmt_id, data), media.probe_input(path)["audio"])
        except (OSError, ValueError, KeyError):  # converting it will say what's wrong
            continue
        if said:
            # The other files may be better than this one, so a one-click alternative is only offered for a single file.
            return {**said, "text": f"{path.name}: {said['text']}", "instead": None} if len(paths) > 1 else said
    return None


def what_to_make(data):
    missing = [t for t in TOOLS if not tools.APP and not shutil.which(t)]
    if missing:
        raise ValueError(f"Origo needs {' and '.join(missing)}. In Terminal, run: brew reinstall origo")
    fmt_id = data.get("format")
    if fmt_id not in FORMATS:
        raise ValueError("Choose a format.")
    if FORMATS[fmt_id].get("files_only") and "links" in data:
        raise ValueError("Choose a format.")
    return fmt_id, check_folder(data.get("outDir") or load_settings()["outDir"]), clean(fmt_id, data)


def as_files(paths):
    """What the page shows for chosen or dropped files and folders."""
    return [{"path": p, "name": Path(p).name, "kind": jobs.kind_of(Path(p))} for p in map(os.path.normpath, paths or ())
            if os.path.exists(p)]


# ---------- the window ----------

class Api:
    """Everything the page can ask for. A ValueError reaches the page as a message to show."""
    def __init__(self):
        self._window = None
        self._waiting = []  # files opened with Origo before the page was ready
        self._restart = None
        self._page_ready = threading.Event()

    def begin(self):
        files, self._waiting = as_files(self._waiting), None
        with contextlib.suppress(ValueError, OSError):
            if not TEST_LAUNCH and (installed := update.app_path()):
                finder.repair(installed)
        return {"formats": public(), "settings": load_settings(), "files": files, "home": str(Path.home()),
                "finder": finder.enabled()}

    def page_ready(self):
        self._page_ready.set()

    def finder_action(self, enable):
        app = update.app_path()
        if not app:
            raise ValueError("Move Origo to your Applications folder and open it from there first." if tools.APP else
                             "Open an installed copy of Origo to manage the Finder Quick Action.")
        return finder.configure(bool(enable), app)

    def jobs(self, known=()):
        return list(jobs.public_jobs(known).items())  # a list, because the page doesn't get a dict's order

    def covers(self, ids):
        images = {}
        for job_id in ids:
            path = jobs.cover_path(job_id)
            if path:
                with contextlib.suppress(FileNotFoundError):  # a simultaneous Clear Finished
                    images[job_id] = "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode()
        return images

    def download(self, data):
        return start_downloads(data)

    def advice(self, data):
        return advice(data)

    def convert(self, data):
        return start_conversions(data)

    def instead(self, job_id):
        jobs.instead(job_id, login())

    def cancel(self, job_id):
        jobs.cancel(job_id)

    def pause(self, job_id, paused):
        jobs.pause(job_id, bool(paused))

    def retry(self, job_id):
        jobs.retry(job_id, login())

    def accept(self, job_id, offer):
        jobs.accept(job_id, offer, login())

    def clear(self, ids):
        jobs.clear(ids)

    def save(self, change):
        s = save_settings(change)
        if "updateMode" in change:
            update.settings_changed()
        if "appearance" in change:
            mac.set_appearance(s["appearance"])
        return s

    def update_state(self):
        return dict(update.state)

    def release_notes(self):
        return update.release_notes()

    def check_updates(self, install):
        threading.Thread(target=update.check, args=(bool(install), save_settings), daemon=True).start()

    def restart(self):
        self._restart = update.restart()
        if self._restart:  # otherwise Sparkle quits and reopens Origo
            mac.quit_app()

    def pick_folder(self):
        start = load_settings()["outDir"]
        chosen = self._window.create_file_dialog(
            webview.FileDialog.FOLDER, directory=start if Path(start).is_dir() else str(Path.home()))
        return chosen[0] if chosen else None

    def pick_files(self):
        return as_files(mac.choose_files())

    def reveal(self, job_id, index):
        path = jobs.file_path(job_id, index)
        if not path:
            raise ValueError("That file has been moved or deleted.")
        mac.show_in_finder(path)


def page():
    """The whole interface as one document, so nothing has to be served."""
    html = (UI / "index.html").read_text()
    html = html.replace('<link rel="stylesheet" href="style.css">', f"<style>{(UI / 'style.css').read_text()}</style>")
    return html.replace('<script src="app.js"></script>', f"<script>{(UI / 'app.js').read_text()}</script>")


class App:
    """Ties the window, the queue and the updater together."""
    def __init__(self):
        self.api = Api()
        self.window = self.api._window = webview.create_window(
            "Origo", html=page(), js_api=self.api, width=1080, height=800, min_size=(860, 600), transparent=True,
            hidden=True)  # mac.dress shows it once it looks right
        self.window.events.closing += self.closing
        self.window.events.loaded += self.loaded
        self.counted = set()  # finished jobs the user has already been told about
        self.updater = threading.Thread(target=self.start_when_ready, daemon=True)

    def loaded(self):
        mac.on_main(self.show)
        self.window.dom.document.events.drop += DOMEventHandler(self.dropped, prevent_default=True)

    def show(self):
        mac.dress(self.window, self.command, visible=not TEST_LAUNCH)
        if self.updater.ident is None:
            self.updater.start()

    def start_when_ready(self):
        if not self.api._page_ready.wait(30):
            if TEST_LAUNCH:
                os._exit(1)
            return
        if TEST_LAUNCH:
            if tools.APP:
                try:
                    from origo import standalone
                    standalone.ready()
                except Exception as error:  # noqa: BLE001 - whatever it is, this copy can't update itself
                    print(f"Sparkle didn't start. {error}", file=sys.stderr, flush=True)
                    os._exit(1)
            os.write(1, b"ORIGO-READY\n")
            os._exit(0)
        update.keep_current(load_settings, save_settings)

    def command(self, name):
        """A toolbar button or menu item. Most belong to the page, which knows what's on screen."""
        if name == "open_folder":
            mac.open_folder(load_settings()["outDir"])
        elif name == "licences":
            mac.open_folder(tools.APP / "Resources/licenses")
        else:
            # Called on the main thread, and evaluate_js waits for an answer from it.
            threading.Thread(target=self.window.evaluate_js, args=(f"command({json.dumps(name)})",), daemon=True).start()

    def dropped(self, event):
        paths = [f.get("pywebviewFullPath") for f in event["dataTransfer"].get("files", [])]
        self.add(p for p in paths if p)

    def opened(self, paths):
        if self.api._waiting is not None:
            self.api._waiting += paths
        else:
            threading.Thread(target=self.add, args=(paths,), daemon=True).start()

    def add(self, paths):
        self.window.evaluate_js(f"addFiles({json.dumps(as_files(paths))})")

    def jobs_changed(self):
        left = jobs.active()
        mac.badge(left)
        if left:
            return
        new = {i: j for i, j in jobs.public_jobs().items() if i not in self.counted and j["status"] != "cancelled"}
        self.counted |= set(new)
        if new and load_settings()["notify"]:
            saved, failed = (sum(j["status"] == s for j in new.values()) for s in ("done", "error"))
            if len(new) == 1:
                job = next(iter(new.values()))
                name = job["files"][0]["name"] if job["files"] else job["title"] or job["url"]
                mac.notify("Saved" if saved else "Couldn't save", name)
            else:
                mac.notify("Origo is finished", f"{saved} saved" + (f", {failed} failed" if failed else ""))

    def closing(self):
        """Runs before the window closes or the app quits. Returning False keeps Origo open."""
        n = jobs.active()
        if n and not mac.ask_to_stop(n):
            self.api._restart = None
            return False
        update.stop()
        jobs.shut_down()
        if self.api._restart:
            mac.reopen_after_quit(os.getpid(), self.api._restart)
            self.api._restart = None

    def run(self):
        if not TEST_LAUNCH and not storage.claim(SETTINGS_FILE.parent):
            return mac.show_other_copy()
        settings = load_settings()
        jobs.open_history(SETTINGS_FILE.parent)
        self.counted = set(jobs.JOBS)
        jobs.changed = self.jobs_changed
        if not TEST_LAUNCH:
            mac.accept_files(self.opened)
        mac.set_appearance(settings["appearance"])
        update.restore(settings)
        webview.start()


def stop_when_told():
    """Quit cleanly on SIGTERM. While the window runs, Python never gets to its own signal handlers, so a thread waits."""
    told, tell = socket.socketpair()
    tell.setblocking(False)
    signal.signal(signal.SIGTERM, lambda *_: None)
    signal.set_wakeup_fd(tell.fileno(), warn_on_full_buffer=False)

    def wait():
        while told.recv(1) != bytes([signal.SIGTERM]):
            pass
        update.stop()
        jobs.shut_down()
        os._exit(0)
    stop_when_told.sockets = told, tell  # kept open
    threading.Thread(target=wait, daemon=True).start()


def main():
    if tools.APP:
        # The standalone app uses its own helpers and what macOS provides, whatever else is installed.
        os.environ["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
        os.environ["SSL_CERT_FILE"] = "/etc/ssl/cert.pem"  # its Python has no certificates of its own
        tools.UPDATED = SETTINGS_FILE.parent / "Downloaders"
    else:
        # Apps opened from Finder don't get the Terminal's PATH, so add Homebrew's folders.
        os.environ["PATH"] = os.pathsep.join(["/opt/homebrew/bin", "/usr/local/bin", os.environ.get("PATH", "/usr/bin:/bin")])
    logging.getLogger("pywebview").setLevel(logging.CRITICAL)  # errors meant for the page would also be logged
    stop_when_told()
    try:
        App().run()
    finally:
        jobs.shut_down()


if __name__ == "__main__":
    main()
