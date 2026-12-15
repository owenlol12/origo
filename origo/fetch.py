"""Getting source files from links, with yt-dlp, gallery-dl or a plain download."""
import json
import re
import shutil
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import unquote, urlparse

from . import tools
from .formats import FORMATS, order, selector
from .media import MediaError

BROWSERS = ("safari", "chrome", "firefox", "edge", "brave")
IMAGE_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif",
               "image/avif": "avif", "image/heic": "heic", "image/tiff": "tiff", "image/bmp": "bmp",
               "image/svg+xml": "svg"}
IMAGE_EXTS = ("jpg", "jpeg", "png", "webp", "gif", "avif", "heic", "heif", "tif", "tiff", "bmp", "svg")
# Files only macOS reads well: tiled iPhone photos, camera raws, Photoshop and a few others.
APPLE_EXTS = ("heic", "heif", "svg", "psd", "jp2", "jxl", "ico", "icns", "tga", "exr",
              "dng", "cr2", "cr3", "nef", "arw", "raf", "orf", "rw2", "pef", "srw")
GALLERY_LIMIT = 50
PIECES = 4  # pieces of a split stream to download at once. See docs/speed.md.
LOGIN_RE = re.compile(r"log ?in|sign in|cookies|authenticat|authoriz|private|AuthRequired", re.I)
OFFLINE_RE = re.compile(r"Failed to resolve|nodename nor servname|NameResolutionError|Network is unreachable", re.I)


def _cookies(browser):
    return ["--cookies-from-browser", browser] if browser in BROWSERS else []


def _is_image(path):
    return path.suffix[1:].lower() in IMAGE_EXTS


def _ytdlp(*args, browser=None):
    return ["yt-dlp", "--ignore-config", "--no-colors", *_cookies(browser), *args]


def friendly(lines, fmt_id=None, browser=None):
    """Turn a tool's last error into something worth reading."""
    text = next((x for x in reversed(lines) if "error" in x.lower()), "")
    if fmt_id and "Requested format is not available" in text:
        return f"That link has no {FORMATS[fmt_id]['kind']} to download."
    text = re.sub(r"^.*?ERROR:\s*|^\[[^\]]+\]\[error\]\s*", "", text)
    text = re.sub(r"^\[[^\]]+\]\s*(\S+:\s)?", "", text).split("; please report")[0].strip()
    if OFFLINE_RE.search(text):
        return "Can't reach that site. Check the link and your connection."
    if LOGIN_RE.search(text) and not browser:
        return "This site wants a login. Turn on “Use my login from” and try again."
    return text[:300] or "Couldn't download that link."


def list_items(url, everything, browser=None):
    """The links inside a playlist or channel, or just the link itself."""
    if not everything:
        return [url]
    _, lines = tools.run(_ytdlp("--flat-playlist", "-J", "--yes-playlist", "--", url, browser=browser))
    data = next((x for x in reversed(lines) if x.startswith("{")), None)
    if not data:
        raise MediaError(friendly(lines, browser=browser))

    def links(entries):
        for e in entries or []:
            if e and e.get("entries") is not None:  # a channel holds its videos, live streams and shorts as separate lists
                yield from links(e["entries"])
            elif e and re.match(r"https?://", e.get("url") or e.get("webpage_url") or ""):
                yield e.get("url") or e["webpage_url"]
    return list(dict.fromkeys(links(json.loads(data).get("entries")))) or [url]


def stream(url, fmt_id, tmp, opts, browser=None, on_title=lambda t: None, on_progress=lambda p, speed, left: None,
           on_cover=lambda p: None):
    """Download the source streams for a video or audio format. Returns (file, info)."""
    cmd = _ytdlp(
        "-f", selector(fmt_id, opts.get("surround")), *order(fmt_id, opts.get("resolution")), "--merge-output-format", "mp4/mkv",
        "--concurrent-fragments", str(PIECES),
        "--no-playlist", "--playlist-items", "1", "--no-write-playlist-metafiles", "--match-filters", "!is_live",
        "--write-info-json", "-o", str(tmp / "media.%(ext)s"), "-o", "infojson:" + str(tmp / "media"),
        "--write-thumbnail", "-o", "thumbnail:" + str(tmp / "cover.%(ext)s"),
        "--newline", "--progress", "--progress-template",
        "download:ORIGO-P %(progress.downloaded_bytes)s %(progress.total_bytes)s %(progress.total_bytes_estimate)s "
        "%(progress.speed)s %(progress.eta)s",
        "--print", "before_dl:ORIGO-T %(title)s", "--", url, browser=browser)

    def line(text):
        if text.startswith("ORIGO-T "):
            on_title(text[8:])
            # The artwork is already saved, but yt-dlp only gives it its final name at the end.
            cover = next((p for p in tmp.iterdir() if _is_image(p)), None)
            if cover:
                on_cover(cover)
        elif text.startswith("ORIGO-P "):
            done, total, guess, speed, left = (float(x) if re.match(r"[\d.]+$", x) else 0 for x in text.split()[1:6])
            if total or guess:
                on_progress(min(100.0, 100 * done / (total or guess)), speed, left)
        else:
            return None
        return False
    code, log = tools.run(cmd, line)
    files = [p for p in tmp.glob("media.*") if not p.name.endswith((".info.json", ".part", ".ytdl")) and not _is_image(p)]
    if code or not files:
        if any("is_live" in x for x in log):
            raise MediaError("That's a live stream. Try again when it has finished.")
        raise MediaError(friendly(log, fmt_id, browser))
    info_file = tmp / "media.info.json"
    info = json.loads(info_file.read_text()) if info_file.exists() else {}
    return max(files, key=lambda p: p.stat().st_size), info


def direct_image(url, tmp):
    """Download a link that points straight at an image. Returns None if it isn't one."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Origo/1.0"}), timeout=30) as r:
            ext = IMAGE_TYPES.get(r.headers.get_content_type())
            if not ext:
                return None
            stem = Path(unquote(urlparse(url).path)).stem or "image"
            path = tmp / f"direct.{ext}"
            with open(path, "wb") as out:
                shutil.copyfileobj(r, out)
            want = r.headers.get("Content-Length")
            if want and path.stat().st_size != int(want):
                raise MediaError("The download was cut off. Try again.")
            return path, stem
    except (urllib.error.URLError, OSError, ValueError):
        return None


def images(url, tmp, everything=False, browser=None, on_count=lambda n, slow: None):
    """Download the images behind a link. Returns ([(file, name)], note)."""
    hit = direct_image(url, tmp)
    if hit:
        return [hit], None

    # A Wikimedia file page also lists every old revision, newest first. Only the current one is wanted.
    single = re.search(r"//[^/]*wiki[^/]*/wiki/File:", url)
    limit = 1 if single else None if everything else GALLERY_LIMIT
    wanted = ", ".join(repr(e) for e in IMAGE_EXTS)
    cmd = ["gallery-dl", "--config-ignore", "--no-colors", *_cookies(browser), "-D", str(tmp / "gallery"),
           "--retries", "3", "--http-timeout", "30", "--filter", f"extension.lower() in ({wanted})"]
    paths = []

    def line(text):
        if "429" in text and "equest" in text:  # gallery-dl waits a minute or more, then carries on
            on_count(len(paths), True)
        path = Path(text.removeprefix("# "))
        if not text.removeprefix("# ").startswith(str(tmp)) or not path.is_file():
            return None
        if path not in paths:
            paths.append(path)
            on_count(len(paths), False)
        # gallery-dl's own --range restarts for every album behind a link, so count here instead.
        return bool(limit) and len(paths) >= limit
    code, log = tools.run([*cmd, "--", url], line)
    if paths:
        note = None
        if limit and not single and len(paths) >= limit:
            note = f"Stopped at {limit} images."
        elif code and not single:
            note = "Some images couldn't be downloaded."
        return [(p, p.stem) for p in paths], note
    if code and not code & 64:  # 64 means gallery-dl doesn't know the site
        raise MediaError(friendly(log, browser=browser))

    # Not an image site. If it's a video page, its cover image is the best image it has.
    _, log = tools.run(
        _ytdlp("--skip-download", "--write-thumbnail", "--no-playlist", "--playlist-items", "1",
               "--no-write-playlist-metafiles", "-o", "thumbnail:" + str(tmp / "cover.%(ext)s"),
               "--no-simulate", "--print", "ORIGO-T %(title)s", "--", url, browser=browser))
    cover = next((p for p in tmp.glob("cover.*") if _is_image(p)), None)
    if cover:
        title = next((x[8:] for x in log if x.startswith("ORIGO-T ")), "cover")
        return [(cover, title)], "This is a video page, so Origo saved its cover image."
    why = friendly(log, browser=browser)
    raise MediaError(why if why.startswith(("Can't reach", "This site wants")) else "Couldn't find an image at that link.")
