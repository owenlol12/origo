"""Exercise the updater against a temporary Homebrew layout. Never upgrade the test machine."""
import json
import plistlib
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

import app
from origo import jobs, update


class Updates(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.link = self.root / "opt" / "origo"
        self.link.parent.mkdir()
        self.enterContext(patch.object(app, "SETTINGS_FILE", self.root / "settings.json"))
        self.enterContext(patch.object(update, "_wake", threading.Event()))
        self.enterContext(patch.object(update, "_stopping", threading.Event()))
        self.enterContext(patch.dict(update.state, status="idle", checked=0, available=[], restart="", text=""))
        self.brew = self.enterContext(patch.object(update, "brew", side_effect=self.homebrew))
        self.signature = self.enterContext(patch.object(update.subprocess, "run"))
        self.signature.return_value.returncode = 0
        apps = self.enterContext(patch.object(update, "NSRunningApplication"))
        self.copies = apps.runningApplicationsWithBundleIdentifier_
        self.copies.return_value = []
        self.old = self.bundle("1.1.0")
        self.link.symlink_to(self.old)
        self.exe = Path("Origo.app/Contents/MacOS/Origo")
        self.enterContext(patch.object(sys, "executable", str(self.old / self.exe)))
        self.pinned = False
        self.offer = [{"name": "origo", "version": "1.2.0"}]

    def bundle(self, version, tap=update.TAP):
        keg = self.root / "Cellar" / "origo" / version
        contents = keg / "Origo.app" / "Contents"
        (contents / "MacOS").mkdir(parents=True)
        exe = contents / "MacOS" / "Origo"
        exe.write_bytes(b"")
        exe.chmod(0o700)
        (contents / "Info.plist").write_bytes(plistlib.dumps({
            "CFBundleIdentifier": "io.github.owenlol12.origo", "CFBundleShortVersionString": version.split("_")[0]}))
        (keg / "INSTALL_RECEIPT.json").write_text(json.dumps({"source": {"tap": tap}}))
        return keg

    def homebrew(self, command, *args):
        if command == "list":
            return f"origo {self.link.resolve().name}\n"
        if command == "info":
            return json.dumps({"formulae": [dict(name="origo", full_name=update.ORIGO, pinned=self.pinned,
                                                  outdated=True, versions={"stable": "1.2.0"}, revision=0)]})
        if command == "upgrade":
            self.assertEqual(args, ("--formula", update.ORIGO))
            self.assertFalse(jobs.READY.is_set())
            self.link.unlink()
            self.link.symlink_to(self.bundle("1.2.0"))
        return ""

    def test_legacy_preferences_and_mode_changes(self):
        self.assertEqual(app.load_settings()["updateMode"], "auto")
        app.SETTINGS_FILE.write_text('{"autoUpdate": false, "updateChecked": 123}')
        self.assertEqual(app.load_settings()["updateMode"], "manual")
        api = app.Api()
        for mode in ("suggest", "auto", "manual"):
            update._wake.clear()
            api.save({"updateMode": mode})
            settings = app.load_settings()
            self.assertEqual(settings["updateMode"], mode)
            self.assertEqual(settings["autoUpdate"], mode == "auto")
            self.assertEqual(settings["updateChecked"], 0)
            self.assertTrue(update._wake.is_set())
        self.assertEqual(api.save({"updateMode": "invalid"})["updateMode"], "manual")

    def test_only_scheduled_automatic_checks_install(self):
        for mode, age, installs in (("manual", 90000, None), ("auto", 3600, None), ("suggest", 90000, False),
                                    ("auto", 90000, True), ("suggest", -3600, False)):
            settings = {"updateMode": mode, "updateChecked": time.time() - age}
            update._stopping.clear()
            with self.subTest(mode=mode, age=age), patch.object(update, "check") as check, \
                    patch.object(update._wake, "wait", side_effect=lambda *_: update.stop()):
                update.keep_current(Mock(return_value=settings), app.save_settings)
                if installs is None:
                    check.assert_not_called()
                else:
                    check.assert_called_once_with(installs, app.save_settings, scheduled=True)
        self.brew.assert_not_called()

    def test_suggestion_survives_restart_but_respects_new_pin(self):
        app.save_settings({"updateMode": "suggest"})
        update.check(False, app.save_settings, scheduled=True)
        self.assertEqual(self.link.resolve(), self.old)
        self.assertEqual(update.state["available"], self.offer)
        update.state.update(available=[], checked=0, text="")
        update.restore(app.load_settings())
        self.assertEqual(update.state["available"], self.offer)
        self.assertIn("1.2.0", update.state["text"])
        self.assertGreater(update.state["checked"], 0)
        self.pinned = True
        update.check(True, app.save_settings)
        self.assertEqual(update.state["available"], [])
        self.assertEqual(self.link.resolve(), self.old)
        self.assertEqual(self.brew.call_args_list.count(call("update", "--quiet")), 1)

    def test_auto_update_verifies_then_cleans_only_from_new_app(self):
        update.check(True, app.save_settings, scheduled=True)
        new = self.link.resolve()
        self.assertEqual(new.name, "1.2.0")
        self.assertEqual(update.state["restart"], new.name)
        self.assertTrue(jobs.READY.is_set())
        self.assertEqual(update.restart_target(), new / "Origo.app")
        with patch.object(jobs, "active", return_value=1), self.assertRaises(update.UpdateError):
            update.restart_target()
        update.tidy()
        self.assertNotIn(call("cleanup", update.ORIGO), self.brew.call_args_list)
        with patch.object(sys, "executable", str(new / self.exe)), patch.object(update, "__version__", new.name):
            self.copies.return_value = [Mock(processIdentifier=lambda: 0)]
            update.tidy()
            self.assertNotIn(call("cleanup", update.ORIGO), self.brew.call_args_list)
            self.copies.return_value = []
            update.tidy()
        self.brew.assert_called_with("cleanup", update.ORIGO)
        self.signature.assert_called_with(["/usr/bin/codesign", "--verify", "--deep", "--strict", str(new / "Origo.app")],
                                          capture_output=True, timeout=60)

    def test_broken_replacement_never_prompts_for_restart_or_cleanup(self):
        self.signature.return_value.returncode = 1
        update.check(True, app.save_settings)
        self.assertEqual(update.state["status"], "error")
        self.assertFalse(update.state["restart"])
        self.assertEqual(app.load_settings()["updateChecked"], 0)
        self.assertTrue(jobs.READY.is_set())
        new = self.link.resolve()
        with patch.object(sys, "executable", str(new / self.exe)), patch.object(update, "__version__", new.name), \
                self.assertRaises(update.UpdateError):
            update.tidy()
        self.assertNotIn(call("cleanup", update.ORIGO), self.brew.call_args_list)
        self.assertTrue((self.old / self.exe).exists())

    def test_an_explicit_install_needs_a_fresh_choice_if_the_offer_changes(self):
        update.state.update(available=[{"name": "yt-dlp", "version": "2"}], checked=time.time())
        update.check(True)
        self.assertEqual(update.state["available"], self.offer)
        self.assertFalse(update.state["restart"])
        self.assertEqual(self.link.resolve(), self.old)

    def test_upgrade_failure_resumes_the_queue_and_leaves_old_version_in_place(self):
        def fail_upgrade(command, *args):
            if command == "upgrade":
                raise update.UpdateError("Download failed.")
            return self.homebrew(command, *args)

        self.brew.side_effect = fail_upgrade
        update.check(True, app.save_settings, scheduled=True)
        self.assertEqual(update.state["status"], "error")
        self.assertEqual(self.link.resolve(), self.old)
        self.assertEqual(app.load_settings()["updateChecked"], 0)
        self.assertTrue(jobs.READY.is_set())
        self.assertFalse(update.state["restart"])
        self.assertNotIn(call("cleanup", update.ORIGO), self.brew.call_args_list)

    def test_unlinked_or_local_build_is_never_accepted(self):
        with self.assertRaises(update.UpdateError):
            update._verify(self.old, "1.2.0")
        local = self.bundle("1.2.0", "local/origo")
        self.link.unlink()
        self.link.symlink_to(local)
        with self.assertRaises(update.UpdateError):
            update._verify(self.old, "1.2.0")
        with patch.object(sys, "executable", str(local / self.exe)):
            update.check(True)
            update.tidy()
        self.assertEqual(self.brew.call_args_list, [call("update", "--quiet"), call("list", "--formula", "--versions")])

    def test_cancel_waiting_install_on_mode_change_or_quit(self):
        reached = threading.Event()
        pause = jobs.pause_when_idle

        def waiting(event):
            reached.set()
            pause(event)

        for stop in (False, True):
            with self.subTest(stop=stop), patch.dict(jobs.THREADS, {"busy": 1}), patch.object(jobs, "pause_when_idle", waiting):
                reached.clear()
                update._wake.clear()
                save = Mock()
                thread = threading.Thread(target=update.check, args=(True, save), kwargs={"scheduled": True}, daemon=True)
                thread.start()
                self.assertTrue(reached.wait(3))
                if stop:
                    update.stop()
                else:
                    app.Api().save({"updateMode": "suggest"})
                thread.join(3)
                self.assertFalse(thread.is_alive())
                self.assertTrue(jobs.READY.is_set())
                self.assertEqual(self.link.resolve(), self.old)
                save.assert_not_called()
