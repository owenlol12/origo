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

Run the tests. They're offline, make their own media, and take about a minute:

```bash
.venv/bin/python -m unittest discover tests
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

## Release

Add a section to `CHANGELOG.md`, then run `packaging/release.sh 1.2.0` on `main`.
