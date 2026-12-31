"""Every format Origo can save, and the separate choices that go with each one.

A format says only what kind of file it is. Resolution, bit depth and sample rate are choices of their own.
If the source already matches what was asked for, it's copied. Otherwise it's converted. Nothing is refused.
"""
from pathlib import Path

RESOLUTION = [(0, "Source"), (2160, "2160p"), (1440, "1440p"), (1080, "1080p"), (720, "720p"), (480, "480p")]
RATE = [(0, "Source"), (48000, "48 kHz"), (44100, "44.1 kHz")]
DEPTH = {"16": "16-bit", "24": "24-bit", "32f": "32-bit float"}
# What each choice means, in a line under the buttons.
HINTS = {
    "depth": {"16": "Enough for listening, in a smaller file.",
              "24": "Holds quieter detail than 16-bit. Good for recording and mixing.",
              "32f": "Also keeps peaks above 0 dB. Good for editing in a DAW."},
    "rate": {"0": "Keeps the source's own rate.",
             "48000": "The usual rate for video. It doesn't sound better than 44.1 kHz.",
             "44100": "The usual rate for music and CDs."},
}

GIF_SIZE = [(480, "480p"), (720, "720p"), (360, "360p"), (240, "240p")]
GROUP = {"zip": [("one", "One zip"), ("each", "One per item")], "pdf-image": [("each", "One per image"), ("one", "All in one")]}

FORMATS = {
    "mp4-h265": dict(kind="video", name="MP4", codec="H.265", ext="mp4", video="hevc", prefer="h265",
                     detail="Smaller files than H.264 at the same quality. Opens in QuickTime and Premiere."),
    "mp4-h264": dict(kind="video", name="MP4", codec="H.264", ext="mp4", video="h264", prefer="h264",
                     detail="The most compatible video format."),
    "mp4-av1": dict(kind="video", name="MP4", codec="AV1", ext="mp4", video="av1",
                    detail="The smallest files. QuickTime can't play it on M1 and M2 Macs."),
    "mov-prores": dict(kind="video", name="MOV", codec="ProRes 422", ext="mov", video="prores", audio="pcm",
                       detail="For editing. Very large files."),
    "webm": dict(kind="video", name="WebM", codec="VP9", ext="webm", video="vp9", audio="opus", prefer="vp9.2",
                 detail="For websites. Slow to make. QuickTime can't play it."),
    "gif": dict(kind="video", name="GIF", codec="No sound", ext="gif", video="gif",
                detail="For short clips. Much larger than the same clip as an MP4."),
    "wav": dict(kind="audio", name="WAV", codec="PCM", ext="wav", audio="pcm", depths=("16", "24", "32f"),
                detail="Uncompressed audio, also called PCM. Opens in any DAW. Music may not show its lyrics."),
    "aiff": dict(kind="audio", name="AIFF", codec="PCM", ext="aiff", audio="pcm", depths=("16", "24"),
                 detail="Uncompressed, like WAV. Common in Apple's music apps."),
    "flac": dict(kind="audio", name="FLAC", codec="Lossless", ext="flac", audio="flac", depths=("16", "24"),
                 detail="Lossless, in a smaller file than WAV. Opens in Logic Pro, but not in Music."),
    "alac": dict(kind="audio", name="M4A", codec="ALAC", ext="m4a", audio="alac", depths=("16", "24"),
                 detail="Apple Lossless, in a smaller file than WAV. Opens in Music and Logic Pro."),
    "m4a": dict(kind="audio", name="M4A", codec="AAC", ext="m4a", audio="aac",
                detail="Compressed. Made for Apple Music, with cover and lyrics. An AAC source is kept as it is."),
    "opus": dict(kind="audio", name="Opus", codec="Ogg", ext="opus", audio="opus",
                 detail="Compressed. What YouTube usually sends. Logic Pro and Music can't open it."),
    "mp3": dict(kind="audio", name="MP3", codec="320 kbps", ext="mp3", audio="mp3",
                detail="Compressed. Plays anywhere."),
    "original": dict(kind="image", name="Original", codec="As served", ext=None, links_only=True,
                     detail="The exact file the site serves."),
    "png": dict(kind="image", name="PNG", codec="Lossless", ext="png", image="png",
                detail="Keeps transparency. Doesn't add quality to a JPG."),
    "jpg": dict(kind="image", name="JPG", codec="High quality", ext="jpg", image="mjpeg",
                detail="Opens anywhere. Transparency becomes white."),
    "webp": dict(kind="image", name="WebP", codec="High quality", ext="webp", image="webp",
                 detail="For websites. Smaller than a JPG, and keeps transparency."),
    "heic": dict(kind="image", name="HEIC", codec="High quality", ext="heic", image="HEIC",
                 detail="What iPhones save. Small files, but not every Windows PC opens them."),
    "tiff": dict(kind="image", name="TIFF", codec="Lossless", ext="tiff", image="tiff",
                 detail="For print and editing. Large files."),
    "pdf-image": dict(kind="image", name="PDF", codec="One page each", ext="pdf", files_only=True,
                      detail="For handing in or printing. Put several images in one PDF if you like."),
    "pdf": dict(kind="document", name="PDF", codec="For sharing", ext="pdf", files_only=True,
                detail="Looks the same everywhere. From Word, OpenDocument, RTF, web pages or text."),
    "docx": dict(kind="document", name="DOCX", codec="Word", ext="docx", files_only=True,
                 detail="For editing in Word, Pages or Google Docs."),
    "rtf": dict(kind="document", name="RTF", codec="Styled text", ext="rtf", files_only=True,
                detail="Keeps bold, italics and fonts. Opens in almost any writing app."),
    "txt": dict(kind="document", name="TXT", codec="UTF-8", ext="txt", files_only=True,
                detail="Only the words. Also fixes text files that open as gibberish."),
    "zip": dict(kind="zip", name="ZIP", codec="Deflate", ext="zip", files_only=True,
                detail="Opens on any computer, without the hidden files Mac zips add. "
                       "Video, MP3 and JPG files are already compressed, so they barely shrink."),
}


def short_name(fmt_id):
    """A format in a few words. Two kinds of audio share M4A, so those say which."""
    f = FORMATS[fmt_id]
    return f"{f['name']} ({f['codec']})" if f["name"] == "M4A" else f["name"]


def choices(fmt_id):
    """The separate choices a format offers: {name: [(value, label), ...]}."""
    f = FORMATS[fmt_id]
    if fmt_id in GROUP:
        return {"group": GROUP[fmt_id]}
    if fmt_id == "gif":
        return {"resolution": GIF_SIZE}
    if f["kind"] == "video":
        return {"resolution": RESOLUTION}
    if f.get("depths"):
        return {"depth": [(d, DEPTH[d]) for d in f["depths"]], "rate": RATE}
    return {}


def clean(fmt_id, data):
    """Keep only valid choices for this format, filling in defaults."""
    out, offered = {}, choices(fmt_id)
    for key, options in offered.items():
        out[key] = data.get(key) if data.get(key) in [v for v, _ in options] else default(key, options)
    out["surround"] = bool(data.get("surround")) and has_surround(fmt_id)
    return out


def default(key, options):
    return "24" if key == "depth" else options[0][0]


def has_surround(fmt_id):
    return FORMATS[fmt_id]["kind"] in ("video", "audio") and fmt_id not in ("mp3", "gif")


def label(fmt_id, opts):
    """A job in words, e.g. ['MP4', 'H.264', '1080p']."""
    f, words = FORMATS[fmt_id], []
    for key, options in choices(fmt_id).items():
        if opts.get(key) and key != "group":
            words.append(dict(options)[opts[key]])
    return [f["name"], *([f["codec"]] if f["codec"] != f["name"] else []), *words]


def audio_codecs(fmt_id):
    """The encoder to use, followed by other codecs we can keep unchanged."""
    f = FORMATS[fmt_id]
    if f["ext"] == "mp4":
        return ("aac", "alac")
    if fmt_id == "webm":
        return ("opus", "vorbis")
    return (f["audio"],)


def selection(fmt_id, opts):
    """Select streams in a single yt-dlp pass, with Origo's plugin beside any the user has."""
    video = FORMATS[fmt_id]["kind"] == "video"
    sort = order(fmt_id, opts.get("resolution"))
    if fmt_id == "gif":
        return ["-f", "bv*", *sort]
    surround = "yes" if opts.get("surround") and has_surround(fmt_id) else "no"
    target = ",".join(audio_codecs(fmt_id))
    plugin = f"OrigoAudio:when=after_filter;target={target};surround={surround};video={'yes' if video else 'no'}"
    return ["--plugin-dirs", str(Path(__file__).resolve().parent), "--use-postprocessor", plugin,
            "-f", "bv*+ba/bv*" if video else "ba*", *sort]


def order(fmt_id, resolution=0):
    """Prefer a copyable codec only after size, frame rate and dynamic range. AV1 already ranks first."""
    f = FORMATS[fmt_id]
    if f["kind"] != "video":
        return []
    rank = [f"res:{resolution}" if resolution else "res", "fps"]
    rank += ["hdr:SDR"] if fmt_id in ("mp4-h264", "gif") else ["hdr:12"]  # H.264 files can't carry HDR properly
    if f.get("prefer"):
        rank.append(f"vcodec:{f['prefer']}")
    return ["-S", ",".join(rank)]


def public():
    """The format list the page shows."""
    return [{"id": k, "kind": f["kind"], "name": f["name"], "codec": f["codec"], "detail": f["detail"],
             "linksOnly": f.get("links_only", False), "filesOnly": f.get("files_only", False),
             "surround": has_surround(k),
             "choices": [{"id": c, "options": o, "default": default(c, o), "hints": HINTS.get(c, {})}
                         for c, o in choices(k).items()]}
            for k, f in FORMATS.items()]
