# Speed

Measured on an M2 Max Mac on Wi-Fi, in December 2026.

## Origo 1.3.0

The downloaded app's own FFmpeg and cwebp compared with 1.2.1 using Homebrew's, on the same files. Versions took turns, and
the fastest run of each counts. Another app was using much of the Mac, so small differences mean little.

| Workload | Time compared with 1.2.1 |
|---|---:|
| Starting FFmpeg | 9 ms instead of 33 ms |
| Reading a file's details | 41% less |
| M4A | 48% less |
| FLAC, MP3 | 29% less |
| Apple Lossless | 24% less |
| ProRes | 19% less |
| Opus | 17% less |
| PNG, WebP | 10% and 8% less |
| H.265 | 7% less |
| AV1, VP9 (processor time) | 20% and 10% less |
| H.264 with x264, GIF (processor time) | the same |
| Starting yt-dlp, gallery-dl (processor time) | 40 ms and 10 ms more |

FLAC and Apple Lossless files decode to the same samples, and the GIFs match byte for byte. The download is 40.2 MB, and the
app takes 85.2 MB once installed.

## Origo 1.2.1

Medians of three runs after warming up, alternating versions on the same Mac with FFmpeg 9.1.
These tests used generated media. They measure local processing and downloader startup.

| Workload | 1.2.0 | 1.2.1 |
|---|---:|---:|
| Six two-second MP4s from a local HTTP server to Apple Lossless | 4.095 s | 0.764 s |
| Twelve 1920 × 1080 PNG gallery images on disk to WebP | 1.077 s | 0.249 s |
| Twelve two-second stereo 24-bit WAV files to FLAC | 0.421 s | 0.285 s |
| Eight seconds of 1080p30 FFV1 to H.264 | 1.414 s | 0.905 s |
| Six seconds of 720p30 video to VP9 WebM with two source codecs available | 2.501 s | 0.109 s |

The playlist test started with the list of links. The decoded audio samples matched.
The gallery and FLAC files matched byte for byte. Real sites add page extraction time, bandwidth
limits and throttling. Origo batches up to six audio or two video entries in one yt-dlp process
and retries unfinished items individually.

H.264 used VideoToolbox at quality 75. The test pattern produced a 12.46 MB file compared with
11.60 MB using x264. Structural similarity to the source was 0.9819 and 0.9817 respectively.
The tradeoff varies by content. If the hardware encoder is unavailable, Origo can use x264.
For a software comparison, launch the executable with `ORIGO_H264_ENCODER=libx264`.

The WebM test simulated a site offering AV1 and VP9 at the same resolution, frame rate and dynamic
range. It timed local processing from each selected source, excluding the download. Choosing VP9
let Origo copy its video packets unchanged. When only AV1 is available, WebM still needs an encode.

## Downloads

A download can't be faster than the connection. On the connection these were measured on, it was 8-10 Mbps:
macOS's `networkQuality` gave 9.6-10 Mbps, and the Wi-Fi link to the router ran at 573 Mbps, so the limit was past
the router.

| Whole download, timed from start to finish | Result |
|---|---|
| YouTube 480p (32 MB), Origo | 7.8-8.1 Mbps |
| The same with aria2c, 8 connections | 7.1-8.1 Mbps |
| The same with aria2c, 16 connections | 6.8-7.5 Mbps |
| Cloudflare's speed test, 1, 4 and 8 connections at once | 6.4, 9.2 and 9.6 Mbps |

More connections didn't make it faster, so Origo uses yt-dlp's own downloader. For a YouTube video, about 4-6 seconds
of each download is yt-dlp reading the page and solving YouTube's checks before any data arrives.

How Origo downloads:

- **One connection per file**, sent in 10 MB pieces for YouTube, which is how yt-dlp avoids YouTube's slow lane.
- **Four pieces at once for split streams** (HLS and DASH), which many sites use. With one at a time, each piece waits for
  a request to cross the internet and back. That matters on fast connections, not on this one.
- **Up to three active links at the same time.** They share the available bandwidth. Paused jobs give up their place.
- **Try again** resumes supported streams and skips playlist entries already saved.

Not measured: a connection faster than 10 Mbps. aria2c timed faster at first, but only because it reserves the
file's full size on disk before the data arrives. Timed on whole downloads, as above, it wasn't.

Origo doesn't upload anything.

## Additional measurements for 1.1.0

These compare the first optimization pass below with the final changes on December 19, 2026.
Each time is the median of three runs per version on the same M2 Max, alternating versions.

| Workload | First pass | Updated |
|---|---:|---:|
| Six text PDF pages to JPEG at 200 dpi | 0.924 s | 0.183 s |
| 1920 × 1080 RGB PNG to WebP | 0.220 s | 0.114 s |
| Extract two minutes of 16-bit stereo FLAC from Matroska | 0.286 s | 0.181 s |
| 3 seconds of 1280 × 720 video at 60 fps to a 360p GIF | 0.940 s | 0.833 s |
| Write and verify a ZIP of 2,000 small text files | 0.140 s | 0.130 s |
| Recognise an existing 10 MiB UTF-8 text file | 10.5 ms | 2.1 ms |

The PDF pages, WebP, GIF and ZIP matched byte for byte. The decoded audio samples matched.
The text check avoided writing a duplicate. The media fixtures used FFmpeg's test pattern and sine generator.

With 200 finished image jobs and one active job, the combined JSON request and response for a queue refresh
fell from 61,890 to 6,708 bytes, excluding thumbnails. The first refresh still sends the full list.

## Local benchmarks on December 17, 2026

Each number is the median of three runs on the same 12-core M2 Max with FFmpeg 9.1.
The baseline is commit `6a28d87`. Both versions used the same generated inputs, alternating which ran first.
Photo timings include the queue, preview and output checks. Gallery timings start with files on disk.

| Workload | Baseline | Updated |
|---|---:|---:|
| 4032 × 3024 Display P3 HEIC to JPG | 1.216 s | 0.191 s |
| Same HEIC to PNG | 1.206 s | 0.677 s |
| 4032 × 3024 opaque PNG to JPG | 0.764 s | 0.304 s |
| Save 100 original 640 × 360 JPGs, local processing only | 3.078 s | 0.044 s |
| Write and verify a 64 MiB ZIP | 1.113 s | 0.263 s |
| Encode a 12-second 640 × 360 GIF at 20 fps | 2.077 s | 2.094 s |
| Peak FFmpeg memory for that GIF | 291.9 MiB | 63.1 MiB |

The photo tests used FFmpeg's `testsrc2` pattern and compared decoded RGB pixels and colour profiles.
Both matched on these inputs. ImageIO reads common headers and makes previews in process. Upright, opaque
8-bit RGB PNG and HEIC photos can go straight to JPEG. Other images still use the general converter for
rotation, transparency or colour handling.

The gallery used 100 copies of a single test image. Actual downloads also take time on the network.
The ZIP contained 512 files of 128 KiB each, half repeated text and half seeded random bytes. Trial compression
reads at most one eighth of each file, capped at 768 KiB. Every ZIP is still read back. The GIF benchmark
timed FFmpeg and measured peak resident memory for the larger of two passes. The ZIP, gallery files and GIF
matched the baseline byte for byte. These measurements describe these fixtures, and will vary with file contents.

## Earlier conversion benchmarks

These use the Mac's processor and disk, not the network.

| | Before | Now |
|---|---|---|
| One 24-megapixel PNG to JPG | 5.1 s | 2.7 s |
| Twelve of them | 21.3 s | 6.1 s |
| A 132 MB folder of code and audio into a zip, checked | 6.1 s | 4.0-4.6 s, 0.15% bigger |

- **Photos:** most of the time went into compressing a temporary PNG that was deleted straight after. It's no longer
  compressed. The finished files are pixel for pixel the same, with the same colour profile.
- **Several photos** convert at once, one per two processor cores (six on an M2 Max), instead of three. Videos and zips
  still go three at a time, because each already uses every core.
- **Zips** use level 6, the standard for zip. Level 9 took a third longer to save 0.15%. Every zip is still read back
  and checked. For comparison, macOS's own `ditto` took 14 s for a 303 MB folder that Origo zipped in 6.2 s.
