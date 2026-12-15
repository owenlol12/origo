# Changelog

All notable changes to Origo are listed here. The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Stopped and failed downloads continue where they stopped when you press Try again.

### Changed

- Videos that sites send in many small pieces download four pieces at a time, which is faster on fast connections.
- Converting photos is about twice as fast, and up to six convert at once instead of three.
- Zips are made at the standard level 6, a third faster than level 9 and 0.15% bigger.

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

[Unreleased]: https://github.com/owenlol12/origo/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/owenlol12/origo/releases/tag/v1.0.0
