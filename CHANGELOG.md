# Changelog

All notable changes to Origo are listed here. The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Audio downloads include the cover, and the album and genre when the site gives them.
- Audio downloads include lyrics when Origo finds them on LRCLIB or in the description. The Music app shows them from
  M4A and MP3 files. They aren't time-synced. You can turn this off in Settings.
- A note appears when a format can't add quality or leaves some out, and offers a better choice.
- Origo checks the sound it saves. It says when part of a source is damaged, and offers 32-bit float WAV when the loudest
  peaks would be cut off.
- A line under Bit depth and Sample rate explains what each choice means.
- A number in front of a song's title, such as “2.”, is saved as its track number.

### Fixed

- Titles and artists in Korean, Chinese, Japanese, accented letters and emoji are readable in WAV files on a Mac.
- Titles that a site sends as separate letter parts are saved as whole characters.
- Your own files keep their covers when converted to WAV, AIFF and Opus.
- The Music app shows a download’s year, taken from its release or upload date.

## [1.3.0] - 2026-12-22

### Added

- Download Origo as an app and drag it to Applications. It includes everything it needs, so Homebrew is optional.
  Homebrew can also install this app, as `origo-app`. Existing Homebrew installs keep updating as before.
- The downloaded app keeps itself, yt-dlp and gallery-dl up to date with the same three choices in Settings.
- YouTube downloads in the downloaded app use the JavaScript engine that comes with macOS, without file or network access.

### Fixed

- “Move originals to the Trash” keeps the original when something was left out: extra pages or frames, extra audio
  tracks, subtitles, or pictures in RTF and web documents. A note says what was left out.
- MP3 and AAC files that don't state their length no longer fail as incomplete.
- RGB video, such as some screen recordings, converts with the right colours.
- CMYK images match how macOS shows them.
- 7.1 surround keeps all eight channels in M4A and MP4.
- Converting your own files keeps titles from Opus, cover art, and the date a video was made.
- Local files use the audio track marked as default.
- H.265 files that Apple's players can't open are fixed without re-encoding.
- Images with the same name in different albums are all saved.
- Pausing at the end of a playlist, and titles cut inside an emoji, no longer break a job.
- A second copy of Origo shows the first one. Sharing a profile could lose history and unfinished downloads.
- **Convert with Origo** in Finder keeps working when you switch between the Homebrew build and the downloaded app.
- Audio and video downloads prefer lossless streams and compare audio quality before matching the output codec.
  Origo can replace a video's embedded track with a higher-quality stream.
- MP4 keeps compatible Apple Lossless tracks and WebM keeps Vorbis tracks without re-encoding them.

## [1.2.1] - 2026-12-21

### Fixed

- **Save all** skips playlist tracks and gallery images already saved by the original job.
  A missing file can be downloaded again.
- Pausing a download frees a place for another job. Resuming takes the next available place.

### Changed

- Playlists share downloader launches and convert up to three audio tracks at a time.
  Gallery images convert in parallel and keep their original order.
- Origo prefers compatible WebM and HEVC streams at the requested size, frame rate and dynamic range.
  It can then copy the video without encoding it again.
- H.264 encoding uses Apple hardware when available and falls back to software. File sizes can change.
- Common 16-bit and 24-bit PCM WAV inputs open faster. Finished files still go through the same checks.
- Bursts of completed jobs share a history write, leaving the queue responsive.

## [1.2.0] - 2026-12-20

### Added

- Pause and resume individual downloads without leaving Origo.
- Save Apple Lossless (ALAC) in M4A files with a choice of bit depth and sample rate.
- Enable **Convert with Origo** in Settings to send selected files and folders from Finder’s Quick Actions menu.
- **Suggest updates** checks daily while Origo is open and lets you choose **Update now** or **Later**.
  Settings also shows the last check time. Previous automatic and manual preferences carry over.
- Read release notes in **What’s new** before accepting a suggested update.
- In-app updates now launch the replacement with a temporary profile before offering a restart.
  If that check fails, Origo restores the previous version when Homebrew can safely isolate the failed build.

### Changed

- Origo verifies the Homebrew replacement before offering a restart. It removes older copies after
  the new app opens and other copies have quit. Restart waits for active jobs to finish.
- Changing the update mode or quitting cancels an automatic installation that's still waiting for jobs.

## [1.1.0] - 2026-12-19

### Added

- Try again resumes supported audio and video downloads. Playlist retries skip items already saved, even after a reorder.

### Changed

- Videos that sites send in many small pieces download four pieces at a time, which is faster on fast connections.
- Origo uses macOS to read photo details and previews, and converts common photos with fewer temporary files.
- GIF encoding uses less memory. Matching ProRes 422 Standard videos can skip re-encoding.
- ZIP uses level 6 and samples smaller portions of files before deciding whether to compress them.
- PDF pages export directly to JPEG. Upright 8-bit RGB PNGs can go straight to WebP.
- GIFs skip extra frames before scaling. Compatible FLAC and PCM audio streams avoid re-encoding.
- Large queues load previews in batches and skip unchanged finished rows during progress updates.
- Origo checks for updates only for itself and its installed downloaders. Updates respect Homebrew pins.

### Fixed

- An interrupted download could resume with bytes from a different playlist item. Retry now waits for cancellation to finish.
- Incomplete conversions report an error and keep the original.
- “Move originals to the Trash” works after a fresh opt-in. A folder containing its own ZIP stays in place.
- “One per item” makes separate ZIPs. ZIPs also preserve links whose targets have moved.
- Surround audio takes priority when requested. GIFs no longer offer surround sound.
- Cancelling a direct image download stops it between network reads.

### Security

- Settings, history, previews and unfinished downloads use owner-only permissions on supported filesystems.
- Source links in the queue and new audio and video comments omit login details, fragments and private query parameters.

## [1.0.0] - 2026-12-14

The first public version.

### Added

- Save links as video, audio or images, and convert files you already have.
- Video: H.265, H.264, AV1, ProRes 422, WebM and GIF, with a separate choice of resolution.
- Audio: WAV, AIFF, FLAC, M4A, Opus and MP3, with separate choices of bit depth and sample rate.
- Images: PNG, JPG, WebP, HEIC, TIFF and PDF.
- Documents: PDF, DOCX, RTF and TXT, from files in any common text encoding.
- Zips that open correctly on any computer.
- A see-through native window, equally so in light and dark.
- Updates for Origo and its downloaders, through Homebrew.

[Unreleased]: https://github.com/owenlol12/origo/compare/v1.3.0...HEAD
[1.3.0]: https://github.com/owenlol12/origo/releases/tag/v1.3.0
[1.2.1]: https://github.com/owenlol12/origo/releases/tag/v1.2.1
[1.2.0]: https://github.com/owenlol12/origo/releases/tag/v1.2.0
[1.1.0]: https://github.com/owenlol12/origo/releases/tag/v1.1.0
[1.0.0]: https://github.com/owenlol12/origo/releases/tag/v1.0.0
