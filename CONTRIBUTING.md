# Contributing

Bug reports and small, focused pull requests are welcome. For anything big, open an issue first.

## Set up

```bash
brew install python@3.15 ffmpeg yt-dlp gallery-dl webp
python3.15 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python app.py
```

To keep your own settings out of it, set `ORIGO_SETTINGS` to another file, such as `/tmp/origo/settings.json`.

Run the tests and the linter. The tests are offline, make their own media, and take about two minutes:

```bash
.venv/bin/python -m unittest discover tests
.venv/bin/pip install ruff==0.17.7 && .venv/bin/ruff check .
```

Build and install the real app:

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

## Commits and pull requests

Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/), in lower case and the imperative:

```
feat(audio): add Apple Lossless
fix(zip): keep empty folders
```

| Type | For | Version |
|---|---|---|
| `feat` | Something new for the user | Minor |
| `fix` | A bug fix | Patch |
| `docs`, `refactor`, `test`, `ci`, `build`, `chore` | Everything else | None by itself |

Add `!` before the colon, as in `feat!:`, if it breaks something people rely on, such as a saved setting. That makes it a major version.

Keep a pull request to one change. It's squashed into one commit, so its title must follow the same format.
If a user would notice the change, add a line under **Unreleased** in `CHANGELOG.md`.

## Release

Versions follow [Semantic Versioning](https://semver.org). A released version never changes: fixes go in the next one.

1. In `CHANGELOG.md`, move what's under **Unreleased** to a new `## [1.2.0] - 2027-01-31` section, and update the links at the bottom.
2. Commit it on `main` as `docs(changelog): describe 1.2.0`.
3. Run `packaging/release.sh 1.2.0`. It tests, tags, pushes, updates the formula and publishes the release.
