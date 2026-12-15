# Download speed

A download can't be faster than the slowest link between the site and your Mac. Usually that's your internet connection.
Origo gets close to it. Measured on a 10 Mbps connection (macOS `networkQuality`) in December 2026:

| Source | Origo | Share of the connection |
|---|---|---|
| A file on archive.org | 9.2 Mbps | 92% |
| A 1080p YouTube video, once the data starts | about 9.3 Mbps | 93% |

The rest is the cost of the internet itself: every packet carries TCP, IP and TLS headers, which use about 3-5% of it,
and each new connection starts slowly before it reaches full speed.

## What Origo does

- **One connection per file**, sent in 10 MB pieces for YouTube, which is how yt-dlp avoids YouTube's slow lane.
  More connections to the same file measured slower (6.5 Mbps), because they compete for the same connection.
- **Four pieces at once for split streams** (HLS and DASH), which many sites use. With one at a time, every piece waits
  for a request to cross the internet and back. On a fast connection that waiting is most of the time: a 6-second piece
  of 1080p video takes about 50 ms at 1 Gbps, about as long as the request itself. On a 10 Mbps connection it makes no
  measurable difference, because the connection is already full.
- **Up to three links at the same time.** Together they still share one connection.
- **Stopped and failed downloads continue** from where they stopped, when you press Try again.

## What it can't change

- **The lookup.** For YouTube, yt-dlp takes 4-6 seconds to read the page and solve YouTube's checks before any data
  arrives. Those are YouTube's own requests, in order.
- **Limits set by the site.** Some sites send each download at a fixed speed, whatever your connection.
- **Uploads.** Origo doesn't upload anything.

## Not used

- **aria2c**, a downloader that opens many connections to one file. It helps only when a server limits each connection,
  and it would be another program to install and keep up to date. None of the sites above needed it.
