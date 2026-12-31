# Origo

[![Tests](https://github.com/owenlol12/origo/actions/workflows/ci.yml/badge.svg)](https://github.com/owenlol12/origo/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/owenlol12/origo)](https://github.com/owenlol12/origo/releases)
[![MIT licence](https://img.shields.io/github/license/owenlol12/origo)](LICENSE)

A Mac app that saves links, or converts files you already have, in the exact format you need.
Every file says what it really is: codec, resolution, frame rate, bit depth, and the source it came from.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/dark.png">
  <img src="docs/light.png" alt="Origo's window: links and format choices on the left, saved files on the right" width="810">
</picture>

## Install

You need an Apple silicon Mac. Origo is built and tested on macOS 27. It should run on macOS 14 and later, without Liquid Glass buttons before macOS 26.

**Download the app.** Get the DMG from the [latest release](https://github.com/owenlol12/origo/releases/latest), open it and
drag Origo to Applications. Everything it needs is inside, and it keeps itself up to date.

**Or let Homebrew install that same app.**

```bash
brew tap owenlol12/origo https://github.com/owenlol12/origo
brew install --cask owenlol12/origo/origo-app
```

**Or build it with Homebrew.** This copy shares FFmpeg and the downloaders with the rest of your Mac, and updates through
Homebrew. If you installed Origo before 1.3.0, you have this one. It keeps updating as before.

```bash
brew tap owenlol12/origo https://github.com/owenlol12/origo
brew install owenlol12/origo/origo
origo
```

Install only one of them, or Finder lists Origo twice. To move from the Homebrew build to the app, run
`brew uninstall --formula origo` and delete the `/Applications/Origo.app` link before installing it.
Your settings and history stay. To keep the Homebrew build in your Applications folder:

```bash
ln -sfn "$(brew --prefix)/opt/origo/Origo.app" /Applications/Origo.app
```

Homebrew builds that copy on your Mac, which takes about a minute. The full name tells Homebrew to trust this one formula or cask.

## What it does

**Links.** Paste one or more, anywhere in the window. Origo works with the sites that
[yt-dlp](https://github.com/yt-dlp/yt-dlp) and [gallery-dl](https://github.com/mikf/gallery-dl) support.

**Files.** Drop files on the window or the Dock icon, or choose them. To start from Finder, turn on
**Settings → Finder Quick Action**. Right-click files or folders, then choose **Quick Actions → Convert with Origo**.
Review the selection and output format in Origo before converting.

| Type | Formats | Good to know |
|---|---|---|
| Video | MP4 (H.265, H.264, AV1), MOV (ProRes 422), WebM, GIF | Choose a resolution. Smaller videos are never enlarged. HDR is kept, except in H.264 and GIF. |
| Audio | WAV, AIFF, FLAC, M4A (ALAC or AAC), Opus, MP3 | Choose 16-bit or 24-bit for Apple Lossless. AAC and ALAC share the M4A extension. |
| Image | PNG, JPG, WebP, HEIC, TIFF, PDF, or the original from a link | Opens iPhone photos, most camera raws, Photoshop files, SVG and PDF pages. Several images can go in one PDF. |
| Document | PDF, DOCX, RTF, TXT | From Word, OpenDocument, RTF, web pages and plain text. Files only. |
| Zip | ZIP | Files and folders. |

- For audio and video links, Origo prefers lossless audio, even when you choose MP3 or AAC.
  If only lossy streams are available, it compares the site's audio quality ratings, bitrate and sample rate.
  A matching codec breaks ties. Origo copies compatible audio without re-encoding it, including
  AAC and Apple Lossless in MP4 and Opus and Vorbis in WebM.
- Audio files carry the title, artist and cover. Audio downloads carry lyrics too, when Origo finds them on
  [LRCLIB](https://lrclib.net) or in the description. It sends LRCLIB the title, artist (or uploader) and length, and you can turn this
  off in Settings. The Music app shows these lyrics from M4A and MP3 files, without time-syncing.
- If a format can't add quality or loses some, Origo says so in a note and offers a better choice. It also checks the
  sound for damaged parts and for peaks that get cut off.
- Origo keeps the original or default language when the site identifies it. Selecting surround prioritises
  a surround track. The default output is stereo for multichannel sources.
- If a file already is what you asked for, it's kept as it is and not copied.
- Text files in old Chinese, Japanese and Western encodings are recognised, and saved as UTF-8.
- Zips leave out the hidden files that Mac zips add, keep every name readable on Windows, and are read back and checked.
- Origo never overwrites a file. It adds (2), (3) and so on.
- Pause and resume individual downloads while Origo is open. A paused job frees its place.
  If three other jobs are running, the resumed download gets the next available place.
  If the site closes a connection during a long pause, choose **Try again**.
- Try again resumes audio and video downloads when the site supports it. Playlist retries skip files already saved.
  **Save all** continues the original playlist or gallery, skipping identified items still in the save folder.
  Unfinished parts are hidden in the save folder. Origo removes them on success or when cleared.
  It also checks for parts older than a week the first time it uses that folder each session.
- **Move originals to the Trash** starts off. If you turn it on, Origo keeps the original when a conversion fails
  or when moving a folder would also move the new ZIP.
- Downloads run as fast as your connection allows. [Speed](docs/speed.md) shows the measurements.
- When a video has surround sound, or a link holds a whole playlist, Origo tells you and offers it.

### What it can't do

- Origo can only compare the streams and details a site makes available to you. Saving a YouTube Opus stream
  as WAV preserves the decoded sound. It can't restore detail lost in the original compression.
- Video, MP3 and JPG files are already compressed, so a zip barely makes them smaller.
- Documents keep their text and styles, but not their pictures. Origo says so when that happens.
- It can't open Pages, Keynote, Numbers, PowerPoint or Excel files, except to zip them.

## Updates

Choose **Settings → Updates**. Origo checks only while the app is open.
The same choice covers Origo, yt-dlp and gallery-dl.

| Mode | What happens |
|---|---|
| **Auto-update** (default) | Checks daily and installs updates once running jobs finish. |
| **Suggest updates** | Checks daily and shows the available versions. Choose **Update now** or **Later**. |
| **Manual** | Waits for **Check now** or **Origo → Check for Updates…**. Choose **Update now** to install. |

In **Suggest updates**, choose **What’s new** to read the release notes before installing.
Settings also shows the notes for the current or offered version.
When an app update is ready, choose **Restart now** or reopen Origo when you're ready.
Your files, settings and saved history stay in place. Downloader updates take effect without a restart.

**The downloaded app** updates with [Sparkle](https://sparkle-project.org) from this repository's releases. The list of
updates and each download must carry Origo's signature. New versions of yt-dlp and gallery-dl come from
[PyPI](https://pypi.org), where their authors publish them. Origo checks each one's checksum and tries it before using it,
and otherwise keeps the one it has.

**The Homebrew build** updates through Homebrew, and respects its pins. Homebrew switches the Applications link to the
new version. Origo checks the new app’s version and signature and opens it in a hidden window with a temporary profile.
If that launch check fails, Origo restores the previous version through Homebrew and skips automatic
retries of the failed version. If another copy is running or Homebrew cannot safely isolate the failed
version, both copies are kept. The check covers in-app updates and runs before restart.
Once the new window opens normally, Origo asks Homebrew to remove the previous version.

## Privacy

Origo has no accounts, tracking or server. Downloads contact sites and their media hosts.
Update checks contact GitHub and PyPI, or Homebrew's servers for the Homebrew build. They send no information about you.
If you choose **Use my login from**, the downloaders read that browser's cookies to sign in to the site in your link. It's off by default.

Origo saves settings, previews and up to 200 finished jobs in `~/Library/Application Support/Origo`.
The history includes full file paths, original links and item identifiers so you can continue jobs. These files are private to your
Mac account and stored in plain text. Unfinished downloads can also contain links and metadata in the save folder.
Use **Clear Finished** and let the undo period expire to remove those entries and their unfinished parts. Saved files stay in place.

Downloaded audio and video can include a source link in their metadata. Origo removes login details, fragments and
query parameters from that link, except the video ID on YouTube watch pages. The host and path remain visible.
Check metadata before sharing files, especially originals and conversions that keep existing tags.

## Use it fairly

Only download what you own, have permission to use, or is public domain or Creative Commons.
Anything else may break a site's terms or copyright law.
[Where to get lossless music and samples](docs/lossless-sources.md) lists legal places to look.

## Uninstall

If enabled, turn off **Finder Quick Action** first. This removes the unmodified
`~/Library/Services/Convert with Origo.workflow`. Origo leaves edited actions alone.

Drag Origo from Applications to the Trash. If Homebrew installed it, use the matching command instead.

```bash
brew uninstall --cask --zap origo-app                             # the app. This also removes its settings and history
brew uninstall --formula origo && rm -f /Applications/Origo.app   # the Homebrew build and its link
```

Settings and history are in `~/Library/Application Support/Origo`.

## Contributing

Bug reports, suggestions and small pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) to get started.
Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## Credits

Origo is a small layer over [yt-dlp](https://github.com/yt-dlp/yt-dlp), [gallery-dl](https://github.com/mikf/gallery-dl),
[FFmpeg](https://ffmpeg.org), [libwebp](https://developers.google.com/speed/webp), [pywebview](https://pywebview.flowrl.com)
and [PyObjC](https://pyobjc.readthedocs.io). It runs the first four as separate programs, under their own licences.

Origo's own code is under the [MIT licence](LICENSE). The downloaded app also contains other people's work, listed under
**Origo → Third-Party Licences**. Its FFmpeg includes x264 and is GPL-2.0-or-later, and gallery-dl is GPL-2.0-only.
Each release includes their exact source, and [packaging/standalone](packaging/standalone) has the scripts that build them.
