# Contributing

Bug reports and small, focused pull requests are welcome. For anything big, open an issue first.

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

## How it fits together

| File | What it does |
|---|---|
| `app.py` | The app: settings, the window, and the methods the page can call |
| `ui/` | The page, which is built into one document. There's no server and no open port. |
| `origo/mac.py` | The native parts: see-through window, toolbar, menus, Dock and notifications |
| `origo/jobs.py` | The queue, the history and every kind of job |
| `origo/storage.py` | Private, atomic settings and history files |
| `origo/formats.py` | Every format and its choices |
| `origo/fetch.py` | Downloading |
| `origo/media.py` | Video, audio and images |
| `origo/docs.py` | Documents and PDFs |
| `origo/archive.py` | Zips |
| `origo/update.py` | Updates through Homebrew |
| `origo/tools.py` | Running and stopping command-line programs |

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
If a user would notice the change, add a line under **Unreleased** in `CHANGELOG.md`.

## Release

Origo uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html) for its supported workflows, settings,
and output formats. The largest change since the last release determines the minimum bump. Never move a published tag.
Only stable `major.minor.patch` versions ship through the formula.

1. Fetch the tags and run `.venv/bin/python packaging/check_release.py` in a full checkout. Review the suggested version against the changes.
2. Move the entries under **Unreleased** to a dated section such as `## [1.2.0] - 2027-01-31`. Update the comparison and release links.
3. Run `.venv/bin/python packaging/check_release.py --release 1.2.0` with your chosen number. Both checks are read-only.
4. Commit the notes as `docs(changelog): describe 1.2.0`. Wait for CI to pass on `main` and sign in with the GitHub CLI.
5. From a clean, current `main`, run `packaging/release.sh 1.2.0` only when ready to publish. It tests, commits the app version,
   pushes the commit and tag together, verifies the downloaded archive, updates the formula and publishes the GitHub release.
