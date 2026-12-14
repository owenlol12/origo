# Where to get WAVs that are lossless from the start

## Buy or download full tracks (true lossless)
| Source | What you get |
|---|---|
| **Bandcamp** | Buy once and download as WAV, FLAC or AIFF. Many artists offer free or name-your-price tracks. The best all-round option. |
| **Beatport / Beatport Streaming** | WAV/AIFF for electronic and DJ music. |
| **Traxsource** | WAV for house and underground dance music. |
| **Qobuz** | Hi-res purchases up to 24-bit/192 kHz (FLAC, which converts to WAV losslessly). |
| **HDtracks** | Hi-res purchases from major-label catalogs. |
| **7digital** | Some catalog in FLAC/WAV. |
| **Juno Download** | WAV/AIFF for dance music and DJ tracks. |

## Samples, loops and stems (royalty-free for production)
| Source | Notes |
|---|---|
| **Splice** | A huge subscription library of WAV samples and loops, cleared for use in your own tracks. |
| **Loopcloud** | Similar to Splice, with a browser and key/tempo matching. |
| **Tracklib** | Licensed samples from real records, with clearance included. |
| **Freesound.org** | Free WAV sounds. Check each file's CC license. |
| **Looperman** | Free loops and acapellas from the community. |
| **99Sounds / Samples From Mars freebies / Cymatics freebies** | Free WAV sample packs. |

## Free and legal full music
| Source | Notes |
|---|---|
| **Free Music Archive** | CC-licensed tracks. |
| **ccMixter** | CC remixes, acapellas and stems. |
| **Internet Archive (archive.org)** | Public-domain and CC audio, often in FLAC/WAV. |
| **Musopen** | Public-domain classical recordings. |
| **YouTube Audio Library** | Free tracks to use in videos. Download inside YouTube Studio. |
| **Pixabay Music / Uppbeat** | Royalty-free tracks for content. |

## Other tips
- **Ask the artist.** Many producers will send WAVs or stems if you email them, especially for DJ sets or remixes.
- **SoundCloud downloads.** Some tracks have a Download button that gives you the uploader's original file, often WAV.
- **Stem separation.** If you need an acapella or instrumental from audio you own, tools like Demucs (free and local), LALAL.AI or Logic's Stem Splitter can split it.
- **Converting FLAC to WAV is lossless.** `ffmpeg -i in.flac -c:a pcm_s24le out.wav`
- **Check whether a file is really lossless.** Open it in Spek (free). A sharp cutoff around 16 kHz means it was originally a lossy file in a WAV wrapper.
