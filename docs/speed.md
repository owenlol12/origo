# Speed

Measured on an M2 Max Mac on Wi-Fi, in December 2026.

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
- **Up to three links at the same time.** Together they still share one connection.
- **Stopped and failed downloads continue** from where they stopped when you press Try again.

Not measured: a connection faster than 10 Mbps. aria2c timed faster at first, but only because it reserves the
file's full size on disk before the data arrives. Timed on whole downloads, as above, it wasn't.

Origo doesn't upload anything.

## Converting and zipping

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
