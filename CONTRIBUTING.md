# Contributing

Bug reports and small, focused pull requests are welcome. For anything big, open an issue first.

Two things are out of scope: a hosted version of Origo, and anything that gets around copy protection.

## Set up

```bash
brew install python@3.15 ffmpeg yt-dlp gallery-dl webp
python3.15 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python app.py
```

To test with a fresh history, run `ORIGO_SETTINGS="$(mktemp -d)/settings.json" .venv/bin/python app.py`.

The offline tests generate their own media and take about two minutes. Install Node for the form tests
and Gitleaks to check the checkout before sharing changes.

```bash
brew install node gitleaks
.venv/bin/python -m unittest discover tests
node --test tests/test_ui.cjs
.venv/bin/pip install ruff==0.17.7 && .venv/bin/ruff check .
gitleaks git --pre-commit --staged --redact=100 .
```

Node and Gitleaks are development tools. When updating a Python dependency, change the pin in
`requirements.txt` and the matching resource and checksum in `Formula/origo.rb` together.

To install a local build through Homebrew, run the installer from the project root.

```bash
packaging/install.sh
```

## The standalone app

```bash
packaging/standalone/build.sh
```

This needs Apple's command line tools and nothing from Homebrew. It builds the helpers from the sources pinned in
`sources.json` and `requirements.txt`, and writes the app and DMG to `dist/standalone`. The first build takes a few minutes.
It then moves the app, hides Homebrew from it and tries every part. The result is signed for your Mac only.
Don't open it from there, or Finder will list it beside your installed copy.

To run the tests with the finished app's helpers instead of Homebrew's:

```bash
ORIGO_TEST_APP=dist/standalone/Origo.app .venv/bin/python -m unittest tests.test_origo
```

When you change a pin, take the checksum from the project's own release and compare it with another source, such as Homebrew's
formula. A part added to the app also needs its licence. The build stops if it can't find one.

## How it fits together

| File | What it does |
|---|---|
| `app.py` | The app: settings, the window, and the methods the page can call |
| `ui/` | The page, which is built into one document. There's no server and no open port. |
| `origo/mac.py` | The native parts: see-through window, toolbar, menus, Dock and notifications |
| `origo/finder.py` | The optional Finder Quick Action and its Automator workflow |
| `origo/jobs.py` | The queue, the history and every kind of job |
| `origo/storage.py` | Private, atomic settings and history files |
| `origo/formats.py` | Every format and its choices |
| `origo/fetch.py` | Downloading |
| `origo/plugins/yt_dlp_plugins/` | Audio selection shared by the yt-dlp plugin and the downloaded file probe |
| `origo/media.py` | Video, audio and images |
| `origo/lyrics.py` | Finding the words to put inside a downloaded song |
| `origo/docs.py` | Documents and PDFs |
| `origo/archive.py` | Zips |
| `origo/update.py` | The update choices and schedule, and updates through Homebrew |
| `origo/standalone.py` | Updates for the standalone app, through Sparkle |
| `origo/downloaders.py` | Newer yt-dlp and gallery-dl for the standalone app |
| `origo/tools.py` | Finding, running and stopping command-line programs |
| `packaging/standalone/` | Building, signing and checking the standalone app |

A new video, audio or image format usually only needs an entry in `formats.py` and its arguments in `media.py`.

## House rules

- Say exactly what a file is. No "best quality".
- Never lose or replace someone's file, and clean up every temporary one, even after a crash.
- The window is see-through, by the same amount in light and dark. It has no colours of its own, and the page never imitates glass.
- Small text must stay at 4.5:1 or better over pure black and pure white desktops.
- Keep it clean and minimal.
- Write plainly, in sentence case.
- Use generated test data. Remove personal paths, cookies, private links and identifying metadata from examples and screenshots.
- Review `git diff --cached` before committing. CI runs [Gitleaks](https://github.com/gitleaks/gitleaks) on Git history.
  Use [private reporting](SECURITY.md) for security problems.

## Commits and pull requests

Use [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/) with a lowercase type,
an optional lowercase scope and an imperative summary.

```
feat(audio): add Apple Lossless
fix(zip): keep empty folders
perf(images): reuse previews
```

| Type | For | Version |
|---|---|---|
| `feat` | Something new for the user | Minor |
| `fix`, `perf`, `revert` | A fix, performance improvement or compatible revert | Patch |
| `docs`, `refactor`, `test`, `ci`, `build`, `style`, `chore` | Internal changes | None by itself |

Use `!` before the colon for a breaking change, as in `feat!: replace the settings format`.
Explain the migration in the body. A `BREAKING CHANGE:` footer also signals a major release.

Keep a pull request to one change. CI checks its title because it becomes the squash commit subject.
Editing the title or description doesn't start CI again. If the title check failed, fix the title, then push or reopen.
If a user would notice the change, add a line under **Unreleased** in `CHANGELOG.md`.

## Release

Origo uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html) for its supported workflows, settings,
and output formats. The largest change since the last release determines the minimum bump. Never move a published tag.
Only stable `major.minor.patch` versions ship through the formula.

1. Fetch the tags and run `.venv/bin/python packaging/check_release.py` in a full checkout. Review the suggested version against the changes.
2. Move the entries under **Unreleased** to a dated section such as `## [1.2.0] - 2027-01-31`. Update the comparison and release links.
3. Run `.venv/bin/python packaging/check_release.py --release 1.2.0` with your chosen number. Both checks are read-only.
4. On a release branch, run `packaging/release.sh prepare 1.2.0`. This runs both test suites and sets the app version.
   Commit the notes and version as `chore(release): prepare 1.2.0`. Merge the pull request after the required checks pass.
5. On the clean, updated `main`, verify the merge and CI results. Build the signed app with
   `ORIGO_TEAM=TEAMID packaging/standalone/build.sh`, and try it. This needs Xcode, signed in to that developer team.
   Xcode signs the app, sends it to Apple and fetches the notarized copy. Don't tag until that has worked.
6. Tag that exact commit with `git tag -a v1.2.0 -m "Origo 1.2.0"` and push only the tag with
   `git push origin refs/tags/v1.2.0`. Run `packaging/release.sh draft 1.2.0` to sign the update feed and upload everything
   to a draft release. Check it, then run `packaging/release.sh publish 1.2.0`. Standalone copies now see the update.
7. Create a formula branch from that commit. Run `packaging/release.sh formula 1.2.0` to verify the public downloads and
   update the formula and the cask. Commit as `build(formula): point to 1.2.0` and merge through a second checked pull request.
8. Update the tap, upgrade `owenlol12/origo/origo` and run `brew test owenlol12/origo/origo`. Install the cask too.

The update feed is signed with a key in the maintainer's keychain, under the account `io.github.owenlol12.origo`.
Without it, installed standalone copies refuse every future update, so keep an offline copy and never put it in the repository.
