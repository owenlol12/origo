"""The standalone app's helpers and updater, with a pretend bundle, PyPI and Sparkle."""
import hashlib
import importlib.util
import io
import json
import os
import plistlib
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.client import HTTPException
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile

import app
from origo import downloaders, finder, jobs, mac, standalone, storage, tools, update


def wheel(files):
    data = io.BytesIO()
    with ZipFile(data, "w") as z:
        for name, text in files.items():
            z.writestr(name, text)
    return data.getvalue()


class Standalone(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.app = self.root / "Applications/Origo.app/Contents"
        for name in ("Helpers/ffmpeg", "Helpers/js", "MacOS/Origo", "MacOS/downloader"):
            path = self.app / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("")
        self.bundled = self.app / "Resources/downloaders"
        self.bundled.mkdir(parents=True)
        for name in ("yt-dlp-2026.12.12.zip", "gallery-dl-1.32.22.zip"):
            (self.bundled / name).write_bytes(b"")
        self.updated = self.root / "Support/Downloaders"
        self.updated.parent.mkdir()
        self.enterContext(patch.object(tools, "APP", self.app))
        self.enterContext(patch.object(tools, "UPDATED", self.updated))
        self.enterContext(patch.object(app, "SETTINGS_FILE", self.root / "Support/settings.json"))
        self.enterContext(patch.object(update, "_wake", threading.Event()))
        self.enterContext(patch.object(update, "_stopping", threading.Event()))
        self.enterContext(patch.dict(update.state, status="idle", checked=0, available=[], restart="", text="", blocked="",
                                     tools={}, notes={}))
        self.enterContext(patch.object(update, "brew", side_effect=AssertionError("The standalone app never uses Homebrew")))

    def newer(self, name, version, magic=None):
        folder = self.updated / (magic or importlib.util.MAGIC_NUMBER.hex())
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{name}-{version}.zip"
        path.write_bytes(b"")
        return path

    def test_helpers_come_from_the_app_and_never_from_path(self):
        self.assertEqual(tools.command(["ffmpeg", "-i", "x"]), [str(self.app / "Helpers/ffmpeg"), "-i", "x"])
        self.assertEqual(tools.command(["sips", "x"]), ["sips", "x"])  # part of macOS
        cmd = tools.command(["yt-dlp", "--", "link"])
        self.assertEqual(cmd[:3], [str(self.app / "MacOS/downloader"), str(self.bundled / "yt-dlp-2026.12.12.zip"), "yt_dlp"])
        self.assertEqual(cmd[cmd.index("--ffmpeg-location") + 1], str(self.app / "Helpers"))
        self.assertEqual(cmd[cmd.index("--js-runtimes") + 1], f"quickjs:{self.app / 'Helpers/js'}")
        self.assertEqual(cmd[-2:], ["--", "link"])
        paths = tools.command(["gallery-dl", "link"])[1].split("\n")
        self.assertEqual([Path(p).name for p in paths], ["gallery-dl-1.32.22.zip", "yt-dlp-2026.12.12.zip"])
        with patch.object(tools, "APP", None):
            self.assertEqual(tools.command(["yt-dlp", "x"]), ["yt-dlp", "x"])

    def test_the_newest_downloader_for_this_python_wins(self):
        self.newer("yt-dlp", "2027.1.2", magic="00000000")
        self.assertEqual(tools.archives("yt-dlp")[-1][1].parent, self.bundled)
        self.newer("yt-dlp", "2026.9.30")
        self.assertEqual(tools.archives("yt-dlp")[-1][0], (2026, 12, 12))  # an updated app can carry a newer one
        new = self.newer("yt-dlp", "2027.1.2")
        self.assertEqual(tools.command(["yt-dlp"])[1], str(new))
        self.assertEqual(downloaders.installed(), {"yt-dlp": "2027.1.2", "gallery-dl": "1.32.22"})

    def test_packed_wheels_run_without_their_source(self):
        source = self.root / "a.whl"
        source.write_bytes(wheel({"demo/__init__.py": "", "demo/__main__.py": "import sys; print('ran', sys.argv[1:])",
                                  "demo/data.txt": "kept", "demo-1.data/data/share/man/x.1": "dropped"}))
        packed = self.root / "demo-1.zip"
        downloaders.pack([source], packed)
        with ZipFile(packed) as z:
            self.assertEqual(sorted(z.namelist()), ["demo/__init__.pyc", "demo/__main__.pyc", "demo/data.txt"])
        again = self.root / "again.zip"
        downloaders.pack([source], again)
        self.assertEqual(packed.read_bytes(), again.read_bytes())
        script = Path(__file__).parents[1] / "packaging/standalone/downloader.py"
        code = f"import sys, runpy; sys.frozen = True; sys.argv[0] = 'x'; runpy.run_path({str(script)!r}, run_name='__main__')"
        out = subprocess.run([sys.executable, "-c", code, str(packed), "demo", "--", "a b"], capture_output=True, text=True)
        self.assertEqual(out.stdout, "ran ['--', 'a b']\n", out.stderr)

    def pypi(self, version="2027.1.2", solver="0.9.1", tamper=False, **extra):
        """Answers for PyPI. Returns what stands in for downloaders._get."""
        ytdlp, ejs = wheel({"yt_dlp/__init__.py": f"v = {version!r}"}), wheel({"yt_dlp_ejs/__init__.py": ""})
        host = downloaders.HOST

        def release(name, v, data, requires=()):
            return json.dumps({"info": {"version": v, "requires_dist": list(requires)}, "urls": [
                {"filename": f"{name}-{v}-py3-none-any.whl", "url": f"{host}{name}.whl", "yanked": False,
                 "digests": {"sha256": hashlib.sha256(data).hexdigest()}, **extra}]}).encode()
        pages = {"https://pypi.org/pypi/yt-dlp/json": release("yt_dlp", version, ytdlp),
                 "https://pypi.org/pypi/gallery-dl/json": release("gallery_dl", "1.32.22", b""),
                 f"https://pypi.org/pypi/yt-dlp/{version}/json": release(
                     "yt_dlp", version, ytdlp, [f"yt-dlp-ejs=={solver}; extra == 'default'", "yt-dlp-ejs==9; extra == 'pin'"]),
                 f"https://pypi.org/pypi/yt-dlp-ejs/{solver}/json": release("yt_dlp_ejs", solver, ejs),
                 f"{host}yt_dlp.whl": ytdlp + (b"x" if tamper else b""), f"{host}yt_dlp_ejs.whl": ejs}
        return patch.object(downloaders, "_get", side_effect=lambda url, *_: pages[url])

    def test_a_downloader_update_is_checked_and_tried_before_use(self):
        old = self.newer("yt-dlp", "2026.12.30")
        stale = self.newer("yt-dlp", "2026.11.1", magic="00000000")
        other = self.newer("gallery-dl", "1.33.0")
        with self.pypi(), patch.object(downloaders, "test") as test:
            self.assertEqual(downloaders.outdated(), [{"name": "yt-dlp", "version": "2027.1.2"}])
            downloaders.install("yt-dlp", "2027.1.2")
        test.assert_called_once()
        new = tools.archives("yt-dlp")[-1][1]
        self.assertEqual(new.name, "yt-dlp-2027.1.2.zip")
        with ZipFile(new) as z:
            self.assertEqual(z.namelist(), ["yt_dlp/__init__.pyc", "yt_dlp_ejs/__init__.pyc"])
        self.assertEqual([old.exists(), stale.exists(), other.exists()], [False, False, True])
        self.assertEqual(self.updated.stat().st_mode & 0o777, 0o700)

    def test_a_bad_download_or_broken_release_keeps_the_old_one(self):
        for case, pypi, test in (
                ("checksum", self.pypi(tamper=True), Mock()),
                ("host", self.pypi(url="https://example.org/yt_dlp.whl"), Mock()),
                ("yanked", self.pypi(yanked=True), Mock()),
                ("broken", self.pypi(), Mock(side_effect=downloaders.DownloaderError("It didn't start.")))):
            with self.subTest(case), pypi, patch.object(downloaders, "test", test), \
                    self.assertRaises(downloaders.DownloaderError):
                downloaders.install("yt-dlp", "2027.1.2")
            self.assertEqual(tools.archives("yt-dlp")[-1][1].parent, self.bundled)
            self.assertEqual([p for p in self.updated.rglob("*") if p.is_file()], [])

    def test_a_prerelease_is_never_offered(self):
        with self.pypi(version="2027.1.2.dev0"):
            self.assertEqual(downloaders.outdated(), [])

    def test_modes_share_the_same_consent_rules_as_homebrew(self):
        offer = [{"name": "origo", "version": "1.4.0"}, {"name": "yt-dlp", "version": "2027.1.2"}]
        save = Mock()
        with patch.object(standalone, "outdated", return_value=offer), patch.object(standalone, "install") as install:
            update.check(False, save, scheduled=True)  # suggest
            install.assert_not_called()
            self.assertEqual(update.state["available"], offer)
            self.assertIn("1.4.0", update.state["text"])
            save.assert_called_once()

            update.state["available"] = [{"name": "yt-dlp", "version": "2027.1.1"}]
            update.check(True, save)  # the offer changed since the user saw it
            install.assert_not_called()

            def installing(new):
                self.assertFalse(jobs.READY.is_set())  # no job may start with half-replaced helpers
                update.state["restart"] = "1.4.0"
            install.side_effect = installing
            update.check(True, save)
            install.assert_called_once_with(offer)
        self.assertTrue(jobs.READY.is_set())
        self.assertEqual(update.state["text"], "Origo 1.4.0 is ready to open.")

    def test_an_offline_check_reports_an_error_and_retries_later(self):
        save = Mock()
        with patch.object(standalone, "outdated", side_effect=OSError("offline")):
            update.check(True, save, scheduled=True)
        self.assertEqual(update.state["status"], "error")
        save.assert_not_called()
        self.assertTrue(jobs.READY.is_set())

    def test_an_update_waits_for_jobs_and_stops_when_the_mode_changes(self):
        offer = [{"name": "yt-dlp", "version": "2027.1.2"}]
        with patch.dict(jobs.THREADS, {"busy": 1}), patch.object(standalone, "outdated", return_value=offer), \
                patch.object(standalone, "install") as install:
            thread = threading.Thread(target=update.check, args=(True, Mock()), kwargs={"scheduled": True}, daemon=True)
            thread.start()
            deadline = time.time() + 3
            while update.state["status"] != "updating" and time.time() < deadline:
                time.sleep(.01)
            update.settings_changed()
            thread.join(3)
            self.assertFalse(thread.is_alive())
            install.assert_not_called()

    def test_a_broken_downloader_never_blocks_origo(self):
        offer = [{"name": "origo", "version": "1.4.0"}, {"name": "yt-dlp", "version": "2027.1.2"}]
        item = Mock(displayVersionString=lambda: "1.4.0", itemDescription=lambda: "New things")
        self.addCleanup(downloaders.REJECTED.clear)
        with patch.object(downloaders, "install", side_effect=SyntaxError("too new")), \
                patch.object(standalone, "_run", return_value=Mock(restart=Mock(), item=item)):
            standalone.install(offer)
            self.assertEqual(update.state["restart"], "1.4.0")
            with self.assertRaisesRegex(update.UpdateError, "too new"):
                standalone.install(offer[1:])
        with self.pypi():
            self.assertEqual(downloaders.outdated(), [])  # not again until Origo is reopened
        with patch.object(downloaders, "outdated", side_effect=OSError("offline")), \
                patch.object(standalone, "_run", return_value=Mock(item=item)) as run:
            self.assertEqual(standalone.outdated(), [{**offer[0], "notes": "New things"}])
            run.return_value.item = None
            with self.assertRaisesRegex(update.UpdateError, "offline"):
                standalone.outdated()
        with patch.object(downloaders, "outdated", return_value=offer[1:]), \
                patch.object(standalone, "_run", side_effect=update.UpdateError("no feed")):
            self.assertEqual(standalone.outdated(), offer[1:])

    def test_any_failure_leaves_the_updater_usable(self):
        for error in (SyntaxError("x"), ImportError("x"), HTTPException("x")):
            with patch.object(standalone, "outdated", side_effect=error):
                update.check(True, Mock(), scheduled=True)
            self.assertEqual(update.state["status"], "error")
            self.assertTrue(jobs.READY.is_set())

    def test_jobs_only_wait_for_the_downloaders(self):
        def sparkle(_):
            self.assertTrue(jobs.READY.is_set())
            return Mock(restart=Mock(), item=Mock(displayVersionString=lambda: "9.0.0", itemDescription=lambda: ""))
        jobs.READY.clear()
        with patch.object(standalone, "_run", side_effect=sparkle):
            standalone.install([{"name": "origo", "version": "9.0.0"}])

    def test_a_saved_offer_for_this_version_is_dropped(self):
        for version, kept in ((update.__version__, []), (update.__version__ + "_1", []), ("0.9.0", []), ("99.0.0", ["99.0.0"])):
            update.state["available"] = []
            update.restore({"updateChecked": 1, "updateMode": "suggest", "updateAvailable": [{"name": "origo", "version": version}]})
            self.assertEqual([n["version"] for n in update.state["available"]], kept)

    def test_only_one_copy_uses_a_profile(self):
        script = "import sys; from pathlib import Path; from origo import storage; print(storage.claim(Path(sys.argv[1]), .2))"
        other = lambda: subprocess.run([sys.executable, "-c", script, str(self.root / "profile")],  # noqa: E731
                                       capture_output=True, text=True, cwd=Path(app.__file__).parent).stdout.strip()
        self.assertTrue(storage.claim(self.root / "profile"))
        self.assertEqual(other(), "False")
        storage.claim.handle.close()
        self.assertEqual(other(), "True")

    def test_saved_offers_keep_their_release_notes(self):
        (self.app / "Resources/CHANGELOG.md").write_text("")
        update.restore({"updateChecked": 1, "updateMode": "suggest", "updateAvailable": [
            {"name": "origo", "version": "1.4.0", "notes": "New things"}]})
        self.assertEqual(update.release_notes(), "New things")

    def test_restart_goes_through_sparkle_only_when_idle(self):
        block = Mock()
        with patch.object(standalone, "_sparkle", Mock(restart=block)), patch.object(mac, "on_main", lambda f, *a: f(*a)), \
                patch.object(mac, "quit_app") as quit_app:
            with patch.object(jobs, "active", return_value=1), self.assertRaises(update.UpdateError):
                update.restart()
            block.assert_not_called()
            app.Api().restart()
            block.assert_called_once_with()
            quit_app.assert_not_called()  # Sparkle quits Origo itself
        with patch.object(standalone, "_sparkle", None), self.assertRaises(update.UpdateError):
            update.restart()

    def test_release_notes_come_from_the_feed_then_the_app(self):
        (self.app / "Resources/CHANGELOG.md").write_text("## [1.3.0] - 2026-12-22\n### Added\n- **Standalone**\n[1.3.0]: x")
        update.state["notes"] = {"1.4.0": "New things"}
        update.state["restart"] = "1.4.0"
        self.assertEqual(update.release_notes(), "New things")
        update.state["restart"] = "1.3.0"
        self.assertEqual(update.release_notes(), "Added\n- Standalone")

    def test_finder_action_moves_with_the_installation(self):
        action = self.root / "Services" / finder.ACTION.name
        brewed = self.root / "opt/origo/Origo.app"
        (brewed / "Contents/MacOS").mkdir(parents=True)
        (brewed / "Contents/MacOS/Origo").write_text("")
        target = lambda: plistlib.loads((action / "Contents/document.wflow").read_bytes())[  # noqa: E731
            "actions"][0]["action"]["ActionParameters"]["appPath"]
        with patch.object(finder, "ACTION", action):
            finder.configure(True, brewed)
            finder.repair(self.app.parent)
            self.assertEqual(target(), str(brewed))  # that copy is still there, so leave it alone
            self.assertTrue(app.Api().finder_action(True))
            self.assertEqual(target(), str(self.app.parent))
            finder.configure(True, brewed)
            (brewed / "Contents/MacOS/Origo").unlink()
            finder.repair(self.app.parent)
            self.assertEqual(target(), str(self.app.parent))
            self.assertFalse(app.Api().finder_action(False))
            self.assertFalse(action.exists())

    def test_disk_images_and_translocated_copies_are_not_installed(self):
        self.assertEqual(update.app_path(), self.app.parent)
        with patch.object(os, "statvfs", return_value=Mock(f_flag=os.ST_RDONLY)):
            self.assertIsNone(update.app_path())
            with self.assertRaisesRegex(ValueError, "Applications"):
                app.Api().finder_action(True)
        with patch.object(tools, "APP", Path("/private/var/folders/x/AppTranslocation/1/d/Origo.app/Contents")):
            self.assertIsNone(standalone.app_path())


if __name__ == "__main__":
    unittest.main()
