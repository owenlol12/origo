"""Getting source files from links, with yt-dlp, gallery-dl or a plain download."""
import hashlib
import json
import re
import sqlite3
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse, urlsplit, urlunsplit

from . import __version__, tools
from .formats import FORMATS, selection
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
MEDIA_TEMPLATE = "media-%(id).80S.%(format_id).50S.%(ext)s"
LOGIN_RE = re.compile(r"log ?in|sign in|cookies|authenticat|authoriz|private|AuthRequired", re.I)
OFFLINE_RE = re.compile(r"Failed to resolve|nodename nor servname|NameResolutionError|Network is unreachable", re.I)


def _cookies(browser):
    return ["--cookies-from-browser", browser] if browser in BROWSERS else []


def public_link(url):
    """Strip credentials, fragments and signed queries from display URLs and exported tags."""
    try:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            return ""
        query = ""
        # A YouTube watch link needs its public video ID to identify the clip.
        if parts.hostname in {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"} and parts.path == "/watch":
            video = parse_qs(parts.query).get("v", [""])[0]
            if re.fullmatch(r"[A-Za-z0-9_-]{11}", video):
                query = f"v={video}"
        return urlunsplit((parts.scheme, parts.netloc.rsplit("@", 1)[-1], parts.path, query, ""))
    except ValueError:
        return ""


def _is_image(path):
    return path.suffix[1:].lower() in IMAGE_EXTS


def cover(folder):
    """The artwork saved beside a download, if the site had any."""
    return next((p for p in folder.glob("cover.*") if _is_image(p)), None)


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
        return "This site wants a login. In Settings, choose a browser under “Use my login from” and try again."
    text = re.sub(r"https?://\S+", lambda m: public_link(m[0]), text, flags=re.I)
    return text[:300] or "Couldn't download that link."


def list_items(url, everything, browser=None):
    """Map stable item keys to links, in playlist order. A single link has its own job."""
    if not everything:
        return {"0": url}
    _, lines = tools.run(_ytdlp("--flat-playlist", "-J", "--yes-playlist", "--", url, browser=browser))
    data = next((x for x in reversed(lines) if x.startswith("{")), None)
    if not data:
        raise MediaError(friendly(lines, browser=browser))

    def links(entries):
        for e in entries or []:
            if e and e.get("entries") is not None:  # a channel holds its videos, live streams and shorts as separate lists
                yield from links(e["entries"])
            elif e:
                link = e.get("webpage_url") or e.get("url") or ""
                if re.match(r"https?://", link):
                    yield _item_key(e, link), link
    data = json.loads(data)
    if "entries" not in data:
        return {_item_key(data, url): url}
    items = dict(links(data["entries"]))
    if not items:
        raise MediaError("Couldn't find any downloadable items in that playlist.")
    return items


def _item_key(entry, url):
    # The same video may move in a playlist or acquire a fresh, signed URL.
    site = entry.get("ie_key") or entry.get("extractor_key") or entry.get("extractor")
    # The generic extractor often uses a basename shared by otherwise unrelated URLs.
    identity = [site.lower(), entry["id"]] if site and site.lower() != "generic" and entry.get("id") else [url]
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()[:32]


def stream(url, fmt_id, tmp, opts, browser=None, on_title=lambda t: None, on_progress=lambda p, speed, left: None,
           on_cover=lambda p: None):
    """Download the source streams for a video or audio format. Returns (file, info)."""
    # A link can resolve to a changing first playlist item, even with "save all" off.
    # Bind the bytes to the actual selection, independently of the enclosing playlist.
    template = MEDIA_TEMPLATE
    if any(tmp.glob("media.*.part")):  # single-link partials from earlier builds
        previous = tmp / "media.info.json"
        try:
            metadata = json.loads(previous.read_text()) if previous.exists() else {}
        except (OSError, ValueError):
            metadata = None
        if isinstance(metadata, dict) and not metadata.get("playlist_id"):
            template = "media.%(ext)s"
    saved = []

    def start(folder, title):
        on_title(title)
        if art := cover(folder):
            on_cover(art)

    code, log = _download([url], fmt_id, tmp, opts, browser, template, start, on_progress, saved.append)
    if code or not saved or not saved[-1].is_file():
        if any("is_live" in x for x in log):
            raise MediaError("That's a live stream. Try again when it has finished.")
        raise MediaError(friendly(log, fmt_id, browser))
    return saved[-1], _info(tmp)


def _info(folder):
    path = folder / "media.info.json"
    return json.loads(path.read_text()) if path.exists() else {}


def _download(urls, fmt_id, tmp, opts, browser, template, start, progress, finished, identify=None):
    folder = Path(str(tmp).replace("%", "%%"))
    if identify:
        folder /= "%(autonumber)05d"
    cmd = _ytdlp(
        *selection(fmt_id, opts), "--merge-output-format", "mp4/mkv",
        "--concurrent-fragments", str(PIECES), "--abort-on-unavailable-fragments",
        "--no-playlist", "--playlist-items", "1", "--no-write-playlist-metafiles", "--match-filters", "!is_live",
        "--write-info-json", "-o", str(folder / template), "-o", "infojson:" + str(folder / "media"),
        "--write-thumbnail", "-o", "thumbnail:" + str(folder / "cover.%(ext)s"),
        "--newline", "--progress", "--progress-delta", "0.25", "--progress-template",
        "download:ORIGO-P %(progress.downloaded_bytes)s %(progress.total_bytes)s %(progress.total_bytes_estimate)s "
        "%(progress.speed)s %(progress.eta)s",
        *(["--print", "before_dl:ORIGO-B %(autonumber)d %(original_url)j"] if identify else []),
        "--print", "before_dl:ORIGO-T %(title)j", "--print", "after_move:ORIGO-F %(filepath)j", "--", *urls, browser=browser)

    current = tmp

    def line(text):
        nonlocal current
        if identify and text.startswith("ORIGO-B "):
            number, raw = text[8:].split(" ", 1)
            current = tmp / f"{int(number):05d}"
            identify(current, json.loads(raw))
        elif text.startswith("ORIGO-T "):
            start(current, json.loads(text[8:]))
        elif text.startswith("ORIGO-F "):
            finished(Path(json.loads(text[8:])))
        elif text.startswith("ORIGO-P "):
            done, total, guess, speed, left = (float(x) if re.match(r"[\d.]+$", x) else 0 for x in text.split()[1:6])
            if total or guess:
                progress(min(100.0, 100 * done / (total or guess)), speed, left)
        else:
            return None
        return False
    return tools.run(cmd, line)


def stream_batch(destinations, fmt_id, tmp, opts, browser, start, progress, ready):
    """Download fresh entries together. Bind each numbered folder to its actual input, never its list position."""
    folders = {}
    missing = set(destinations)

    def identify(folder, url):
        if url in missing:
            folders[folder] = url

    def retain(folder):
        url = folders.pop(folder)
        target = destinations[url]
        if folder.is_dir() and not target.exists():
            folder.chmod(0o700)
            folder.rename(target)
            return url, target
        return url, None

    def finished(path):
        if path.parent not in folders or not path.is_file():
            return
        url, target = retain(path.parent)
        if target:
            missing.discard(url)
            ready(url, target / path.name, _info(target))

    try:
        _, log = _download(destinations, fmt_id, tmp, opts, browser, MEDIA_TEMPLATE, start, progress, finished, identify)
    finally:
        for folder in list(folders):
            retain(folder)  # interrupted entries resume individually in their stable workspaces
    return [friendly(log, fmt_id, browser)] * len(missing)


def direct_image(url, tmp):
    """Download a link that points straight at an image. Returns None if it isn't one."""
    tools.check()
    try:
        request = urllib.request.Request(url, headers={"User-Agent": f"Origo/{__version__}"})
        with urllib.request.urlopen(request, timeout=30) as r:
            ext = IMAGE_TYPES.get(r.headers.get_content_type())
            if not ext:
                return None
            stem = Path(unquote(urlparse(url).path)).stem or "image"
            path = tmp / f"direct.{ext}"
            with open(path, "wb") as out:
                # read1 returns after one network read, even on a slow connection.
                while chunk := r.read1(128 * 1024):
                    tools.check()
                    out.write(chunk)
                tools.check()
            want = r.headers.get("Content-Length")
            if want and path.stat().st_size != int(want):
                raise MediaError("The download was cut off. Try again.")
            return path, stem
    except (urllib.error.URLError, OSError, ValueError):
        return None


def _gallery_archive(tmp, saved):
    """Seed gallery-dl's temporary archive only with items whose final output still exists."""
    archive = tmp / "gallery.sqlite"
    if saved:
        db = sqlite3.connect(archive)
        try:
            with db:
                db.execute("CREATE TABLE archive (entry TEXT PRIMARY KEY) WITHOUT ROWID")
                db.executemany("INSERT OR IGNORE INTO archive VALUES (?)",
                               ((key[2:],) for key in saved if key.startswith("g:")))
        finally:
            db.close()
    return archive


def images(url, tmp, everything=False, browser=None, on_count=lambda n, slow: None, *, saved=()):
    """Return ([(file, name, archive identity)], note). Only successful saves go into job history."""
    hit = direct_image(url, tmp)
    if hit:
        return [(*hit, None)], None

    # A Wikimedia file page also lists every old revision, newest first. Only the current one is wanted.
    single = re.search(r"//[^/]*wiki[^/]*/wiki/File:", url)
    limit = 1 if single else None if everything else GALLERY_LIMIT
    wanted = ", ".join(repr(e) for e in IMAGE_EXTS)
    gallery = tmp / "gallery"  # with a folder per album, because two albums can use the same filenames
    cmd = ["gallery-dl", "--config-ignore", "--no-colors", *_cookies(browser), "-d", str(gallery),
           "--download-archive", str(_gallery_archive(tmp, saved)), "--Print", "file:ORIGO-K {_archive_key!j}",
           "--retries", "3", "--http-timeout", "30", "--filter", f"extension.lower() in ({wanted})"]
    paths = {}
    key = None

    def line(text):
        nonlocal key
        if text.startswith("ORIGO-K "):
            value = json.loads(text[8:])
            key = "g:" + value if isinstance(value, str) and value else None
            return False
        if "429" in text and "equest" in text:  # gallery-dl waits a minute or more, then carries on
            on_count(len(paths), True)
        path = Path(text.removeprefix("# "))
        if not path.is_relative_to(gallery) or ".." in path.parts or not path.is_file():
            return None
        if not key:  # Older extractors without an archive ID. Never skip by ordinal or filename alone.
            with path.open("rb") as file:
                key = "file:" + path.name + ":" + hashlib.file_digest(file, "sha256").hexdigest()
        if path not in paths and key not in saved:
            paths[path] = key
            on_count(len(paths), False)
        key = None
        # gallery-dl's own --range restarts for every album behind a link, so count here instead.
        return bool(limit) and len(paths) >= limit
    code, log = tools.run([*cmd, "--", url], line)
    if paths:
        note = None
        if limit and not single and len(paths) >= limit:
            note = f"Stopped at {limit} images."
        elif code and not single:
            note = "Some images couldn't be downloaded."
        return [(p, p.stem, key) for p, key in paths.items()], note
    if saved and not code:
        return [], "All available images are already saved."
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
        return [(cover, title, None)], "This is a video page, so Origo saved its cover image."
    why = friendly(log, browser=browser)
    raise MediaError(why if why.startswith(("Can't reach", "This site wants")) else "Couldn't find an image at that link.")
