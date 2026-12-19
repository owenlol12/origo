"""Release checks must run without publishing anything or changing the checkout."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packaging"))
import check_release as release  # noqa: E402


class Release(unittest.TestCase):
    def test_homebrew_uses_the_same_direct_dependencies(self):
        formula = (release.ROOT / "Formula/origo.rb").read_text().lower()
        for line in (release.ROOT / "requirements.txt").read_text().splitlines():
            pin = line.partition("#")[0].strip()
            if pin:
                name, version = pin.lower().split("==")
                self.assertIn(f'/{name.replace("-", "_")}-{version}-', formula, pin)

    def test_squash_titles(self):
        for title in ("fix(zip): keep empty folders", "feat!: change the file format", "ci(deps): update actions"):
            self.assertIsNotNone(release.TITLE.fullmatch(title))
        for title in ("Update Origo", "Fix: typo", "fix:", "docs:  ", "fix: example\nother command"):
            self.assertIsNone(release.TITLE.fullmatch(title))

    def test_stable_versions(self):
        self.assertEqual(release.version("1.20.0"), (1, 20, 0))
        for bad in ("v1.2.3", "01.2.3", "1.02.3", "1.2.03", "1.2", "1.2.3-rc.1", "1x2x3"):
            with self.assertRaises(ValueError):
                release.version(bad)

    def test_largest_change_wins(self):
        changes = ["docs: update notes"]
        self.assertIsNone(release.next_version("1.4.9", changes))
        changes.append("perf(images): reuse previews")
        self.assertEqual(release.next_version("1.4.9", changes), "1.4.10")
        changes.extend(["feat: resume downloads", "fix(zip): preserve links"])
        self.assertEqual(release.next_version("1.4.9", changes), "1.5.0")
        for breaking in ("feat(ui)!: replace an option", "refactor: replace settings\n\nBREAKING CHANGE: remove a key",
                         "fix: change format\n\nBREAKING-CHANGE: remove a codec"):
            self.assertEqual(release.next_version("1.4.9", [*changes, breaking]), "2.0.0")

    def test_preflight_uses_tag_history_and_dated_release_links(self):
        repo = "https://github.com/owenlol12/origo"
        notes = (f"## [1.1.0] - 2026-12-20\n\n- Resume downloads.\n\n[Unreleased]: {repo}/compare/v1.1.0...HEAD\n"
                 f"[1.1.0]: {repo}/releases/tag/v1.1.0\n")
        with tempfile.TemporaryDirectory() as tmp, patch.object(release, "ROOT", Path(tmp)), patch.object(release, "git") as git:
            root = Path(tmp)
            (root / "origo").mkdir()
            (root / "origo/__init__.py").write_text('__version__ = "1.0.0"\n')
            (root / "Formula").mkdir()
            (root / "Formula/origo.rb").write_text(f'  url "{repo}/archive/refs/tags/v1.0.0.tar.gz"\n')
            (root / "CHANGELOG.md").write_text(notes)

            def preflight(candidate, existing=""):
                git.side_effect = ["false", "v1.0.0", "fix: handle errors\n\0feat: resume downloads\n\0", existing]
                release.check_release(candidate)

            preflight("1.1.0")
            with self.assertRaisesRegex(ValueError, "at least 1.1.0"):
                preflight("1.0.1")
            for invalid in ("0.9.9", "1.0.0", "1.1.1"):
                with self.assertRaisesRegex(ValueError, "unused"):
                    preflight(invalid)
            with self.assertRaisesRegex(ValueError, "unused"):
                preflight("1.1.0", existing="v1.1.0")
            for old, bad in (("1.1.0", "1x1x0"), ("2026-12-20", "2026-02-30"), ("v1.1.0...HEAD", "v1.0.0...HEAD")):
                with self.assertRaises(ValueError):
                    release.check_changelog(notes.replace(old, bad), "1.1.0")
