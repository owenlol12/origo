"""The queue: one job per link or file."""
import contextlib
import itertools
import os
import re
import shutil
import tempfile
import threading
import time
import unicodedata
import uuid
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path

from Foundation import NSURL, NSFileManager

from . import archive, docs, fetch, lyrics, media, storage, tools
from .formats import FORMATS, has_surround, label

JOBS = {}
THREADS = {}  # job id -> the thread running it
LOCK = threading.Lock()
FINISHED = threading.Condition(LOCK)
COVERS = tempfile.TemporaryDirectory(prefix=f"origo-covers-{os.getpid()}-")  # small artwork for the page
ENDED = ("done", "error", "cancelled")
HISTORY_LIMIT = 200
PARTS_KEPT_FOR = 7 * 24 * 3600  # a stopped download can be continued for a week
READY = threading.Event()  # cleared while the downloaders are being updated, so no job starts halfway through
READY.set()
_history = None  # where finished jobs are kept between launches. Unset in tests.
_history_timer = None
_history_writer = threading.Lock()
_covers = Path(COVERS.name)
_cleared = set()  # folders already checked for leftovers
changed = lambda: None  # noqa: E731 - the app sets this to hear when a job starts or ends
# Paused downloads retain their open connection and thread, but give up their place in the active three.
SLOTS = 3
_waiting = OrderedDict()  # job id -> arguments, or None for a suspended thread waiting to resume
_workers = {}
PHOTO_SLOTS = max(3, (os.cpu_count() or 6) // 2)
PHOTOS = ThreadPoolExecutor(max_workers=PHOTO_SLOTS)
ENCODER = threading.Lock()  # video encodes run one at a time; they share one hardware encoder


# ---------- files and folders ----------

def clean_text(text):
    """Some sites cut a title in the middle of an emoji. Half of one can't be saved anywhere."""
    text = str(text or "").encode("utf-8", "ignore").decode().replace("\0", "")
    return unicodedata.normalize("NFC", text)  # some sites send Korean and accents in pieces, which older programs show apart


def safe_name(text, limit=150):
    """A title as a filename: readable, no path separators, not hidden, at most `limit` bytes."""
    text = clean_text(text)
    text = re.sub(r"[/\\:]", "-", text)
    text = re.sub(r"[\x00-\x1f\x7f]", "", text)
    text = re.sub(r"\s+", " ", text).strip().lstrip(".")
    return text.encode()[:limit].decode(errors="ignore").strip() or "Untitled"


def save_as(src, folder, name, ext):
    """Move a finished file into the folder without ever replacing an existing one."""
    with LOCK:
        n = 1
        while True:
            dst = Path(folder) / (f"{name}.{ext}" if n == 1 else f"{name} ({n}).{ext}")
            if not os.path.lexists(dst):
                os.rename(src, dst)
                return dst
            n += 1


@contextlib.contextmanager
def workspace(out_dir, keep=None):
    """A hidden working folder beside the output, so the final move is instant and nothing half-done shows.

    keep names a download that can continue. If it stops or fails, its folder stays, so Try again carries on from
    there. It goes once the file is saved, when the job is cleared from the list, or after a week.
    """
    if keep:
        path = Path(out_dir) / f".origo-part-{keep}"
        storage.private_folder(path)
    else:
        path = Path(tempfile.mkdtemp(prefix=f".origo-{os.getpid()}-", dir=out_dir))
    saved = False
    try:
        yield path
        saved = True
    finally:
        if saved or not keep or not any(path.iterdir()):  # nothing to continue from
            shutil.rmtree(path, ignore_errors=True)


def _remove_parts(out_dir, work):
    for folder in Path(out_dir).glob(f".origo-part-{work}-*"):
        shutil.rmtree(folder, ignore_errors=True)


def size(n):
    """Bytes as Finder shows them."""
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("bytes", "KB") or n >= 100 else f"{n:.1f} {unit}"
        n /= 1000


def clear_leftovers(out_dir):
    """Delete working folders from an Origo that crashed or was force quit. Each name holds its process id.

    This runs with the first job in a folder, not when Origo opens, so macOS only asks about Downloads once it's needed.
    """
    with LOCK:
        if out_dir in _cleared:
            return
        _cleared.add(out_dir)
        works = {j["request"].get("work") for j in JOBS.values()}
    for folder in [*Path(out_dir).glob(".origo-*"), *Path(tempfile.gettempdir()).glob("origo-covers-*")]:
        if not folder.is_dir() or folder.is_symlink():
            continue
        pid = re.match(r"\.?origo-(?:covers-)?(\d+)-", folder.name)
        part = re.match(r"\.origo-part-(\w+)-(?:\d+|[0-9a-f]{32})$", folder.name)
        if pid and not _alive(int(pid[1])) or part and (
                part[1] not in works or time.time() - folder.stat().st_mtime > PARTS_KEPT_FOR):
            shutil.rmtree(folder, ignore_errors=True)


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def kind_of(path):
    """What a local file is: folder, pdf, document, image or media."""
    ext = path.suffix[1:].lower()
    if path.is_dir() and ext != "rtfd":
        return "folder"
    if ext == "pdf":
        return "pdf"
    if ext in docs.DOC_EXTS or ext in docs.OTHER_APPS:
        return "document"
    return "image" if ext in fetch.IMAGE_EXTS or ext in fetch.APPLE_EXTS else "media"


WRONG_KIND = {"folder": "That's a folder. Choose Zip, or add the files inside it.",
              "document": "That's a document. Choose Document or Zip.",
              "pdf": "That's a PDF. Choose Document, Image or Zip.",
              "image": "That's an image. Choose Image or Zip.",
              "media": "That isn't {}. Choose Video, Audio or Zip."}


# ---------- the queue ----------

def submit(source, fmt_id, out_dir, opts, everything=False, browser=None, work=None, saved=None):
    """Queue a link, a local file given as a Path, or a list of Paths to put together in one file.

    work names the download's kept parts. Try again passes the old one, so the download continues.
    """
    job_id = uuid.uuid4().hex[:8]
    local = not isinstance(source, str)
    title = "" if not local else source.name if isinstance(source, Path) else f"{len(source)} items"
    with LOCK:
        JOBS[job_id] = {
            "url": "" if local else fetch.public_link(source), "title": title,
            "kind": FORMATS[fmt_id]["kind"], "label": label(fmt_id, opts),
            "status": "queued", "progress": 0, "speed": "", "left": 0, "cover": 0,
            "files": saved or [], "error": "", "note": "", "offers": [],
            "request": {"source": [str(p) for p in source] if isinstance(source, list) else str(source), "local": local,
                        "format": fmt_id, "dir": out_dir, "opts": opts, "everything": everything, "work": work or job_id}}
    changed()
    photo = isinstance(source, Path) and FORMATS[fmt_id]["kind"] == "image"
    args = (job_id, source, fmt_id, out_dir, opts, everything, browser)
    if photo:
        PHOTOS.submit(run, *args)
    else:
        with LOCK:
            _waiting[job_id] = args
            _dispatch()
    return job_id


def _dispatch():
    """Start queued work in order. Caller holds LOCK. Create threads only when there's an active slot."""
    active = sum(not JOBS.get(i, {}).get("paused") for i in _workers)
    while _waiting and active < SLOTS:
        jid, args = _waiting.popitem(last=False)
        if jid not in JOBS or JOBS[jid]["status"] in ENDED:
            continue
        if args is None:
            JOBS[jid].pop("paused", None)
            tools.pause(THREADS[jid], False)
        else:
            worker = _workers[jid] = threading.Thread(target=run, args=args)
            worker.start()
        active += 1


def retry(job_id, browser=None):
    """Run a failed or cancelled job again, in place of the old one."""
    with FINISHED:
        job = JOBS.get(job_id)
        if not job or job["status"] not in ("error", "cancelled"):
            return None
        # Cancellation changes the UI immediately. Wait until the worker has released its files,
        # then claim the job under the same lock so two clicks cannot start two retries.
        FINISHED.wait_for(lambda: job_id not in THREADS)
        if JOBS.pop(job_id, None) is None:
            return None
        r = job["request"]
    (_covers / f"{job_id}.jpg").unlink(missing_ok=True)
    saved = _saved(job)
    return submit(_source(r), r["format"], r["dir"], r["opts"], r["everything"], browser, r.get("work"), saved)


def _saved(job):
    return [f for f in job["files"] if f.get("item") and Path(f["path"]).is_file()]


def _source(request):
    s = request["source"]
    return s if not request["local"] else [Path(p) for p in s] if isinstance(s, list) else Path(s)


def suggest(job_id, fmt_id, opts, audio):
    """Note what's worth telling about a link's sound, now that it has been read. The page shows it once."""
    if advice := media.quality(fmt_id, opts, audio):
        with LOCK:
            JOBS[job_id].setdefault("advice", advice)


def instead(job_id, browser=None):
    """Save a link again with the choice its advice suggested. What's already saved stays."""
    with LOCK:
        job = JOBS.get(job_id)
        if not job or not (choice := (job.get("advice") or {}).get("instead")):
            return None
        r = job["request"]
    return submit(_source(r), choice["format"], r["dir"], choice["opts"], r["everything"], browser)


def accept(job_id, offer, browser=None):
    """Run a finished job again with something it offered: "surround", "float" or "everything" in the link."""
    with LOCK:
        job = JOBS.get(job_id)
        if not job or offer not in [o["id"] for o in job["offers"]]:
            return None
        job["offers"] = [o for o in job["offers"] if o["id"] != offer]
        r = job["request"]
    fmt_id, opts = r["format"], r["opts"]
    if offer == "surround":
        opts = {**opts, "surround": True}
    elif offer == "float":
        fmt_id, opts = "wav", {**opts, "depth": "32f"}
    saved = _saved(job) if offer == "everything" else None
    return submit(_source(r), fmt_id, r["dir"], opts, r["everything"] or offer == "everything", browser, saved=saved)


def add_offer(job_id, offer, text, button):
    with LOCK:
        offers = JOBS[job_id]["offers"]
        if offer not in [o["id"] for o in offers]:
            offers.append({"id": offer, "text": text, "button": button})


def clear(ids):
    """Forget finished jobs and their unfinished parts. Saved files stay where they are."""
    gone = []
    with FINISHED:
        for i in ids:
            if i not in JOBS or JOBS[i]["status"] not in ENDED:
                continue
            FINISHED.wait_for(lambda i=i: i not in THREADS)
            gone.append(JOBS.pop(i, None))
            (_covers / f"{i}.jpg").unlink(missing_ok=True)
    for job in filter(None, gone):
        r = job["request"]
        if not r["local"] and r.get("work"):
            _remove_parts(r["dir"], r["work"])
    save_history()


# ---------- history ----------

def open_history(folder):
    """Bring back the finished jobs of earlier launches, and keep new ones in this folder."""
    global _history, _covers
    _history, _covers = Path(folder) / "history.json", Path(folder) / "covers"
    _history.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    storage.private_folder(_covers)
    try:
        old = storage.read_json(_history)
        JOBS.update({i: j for i, j in old.items() if j["status"] in ENDED and j["request"]})
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass  # none yet, or unreadable: start fresh
    for i, job in JOBS.items():
        if job.get("url"):
            job["url"] = fetch.public_link(job["url"])
        if not (_covers / f"{i}.jpg").is_file():
            job["cover"] = 0
    for cover in _covers.glob("*.jpg"):
        if re.fullmatch(r"[0-9a-f]{8}(?:\.part)?", cover.stem) and cover.stem not in JOBS:
            cover.unlink()


def _schedule_history():
    """Combine bursts of completions into one write. Caller holds LOCK."""
    global _history_timer
    if _history and _history_timer is None:
        _history_timer = threading.Timer(0.1, save_history)
        _history_timer.start()


def save_history():
    """Serialize writes, including the synchronous flush on clear or quit, outside the queue lock."""
    global _history_timer
    with _history_writer:
        with LOCK:
            if _history_timer:
                _history_timer.cancel()
                _history_timer = None
            if not (path := _history):
                return
            ended = [(i, j) for i, j in JOBS.items() if j["status"] in ENDED][-HISTORY_LIMIT:]
            # Completed file entries and requests are immutable, but a cancelled worker can still append.
            snapshot = {i: {**j, "files": list(j["files"]), "offers": list(j["offers"])} for i, j in ended}
        storage.write_json(path, snapshot)


# ---------- stopping ----------

def pause(job_id, paused):
    """Pause the download phase only. The job and its partial files stay in place."""
    with LOCK:
        job = JOBS.get(job_id)
        if not job or job_id not in THREADS or job["status"] != "downloading" and not job.get("paused"):
            return
        if paused and not job.get("paused"):
            tools.pause(THREADS[job_id], True)
            job["paused"] = True
            job.update(speed="", left=0)
        elif not paused and job.get("paused"):
            _waiting[job_id] = None
            _waiting.move_to_end(job_id, last=False)
        _dispatch()


def cancel(job_id):
    """Stop a job. Files it already finished stay in the folder."""
    with LOCK:
        job = JOBS.get(job_id)
        if not job or job["status"] in ENDED:
            return
        if job["status"] == "downloading" and job["kind"] != "image":
            job["note"] = "Try again to continue where it stopped."
        job["status"] = "cancelled"
        _waiting.pop(job_id, None)
        job.pop("paused", None)
        if job_id in THREADS:  # still under the lock, so the thread can't have moved on to another job
            tools.stop(THREADS[job_id])
        _schedule_history()
    changed()


def active():
    with LOCK:
        return sum(j["status"] not in ENDED for j in JOBS.values())


def shut_down():
    """Stop everything and clear working folders, so quitting is instant and leaves nothing behind."""
    for job_id in list(JOBS):
        cancel(job_id)
    READY.set()
    with LOCK:
        workers = list(_workers.values())
    for worker in workers:
        worker.join()
    PHOTOS.shutdown(wait=True, cancel_futures=True)
    save_history()
    COVERS.cleanup()


# ---------- what a job shows ----------

def update(job_id, **kw):
    with LOCK:
        if JOBS[job_id]["status"] != "cancelled":
            JOBS[job_id].update(kw)
        paused = JOBS[job_id].get("paused")
    if paused:
        tools.check()  # a buffered progress line or the transition to conversion raced Pause


def add_file(job_id, path, specs, source, item=None, warning=""):
    entry = {"path": str(path), "name": path.name, "specs": specs, "source": source}
    if warning:  # something is wrong with the sound, so an original has to stay
        entry["warning"] = warning
    if item:
        entry["item"] = item
    with LOCK:
        JOBS[job_id]["files"].append(entry)


def set_cover(job_id, src):
    """Keep a small copy of the artwork, or of a frame, for the page. Decoration only, so it may fail quietly."""
    dst = _covers / f"{job_id}.jpg"
    part = dst.with_suffix(".part.jpg")
    image = src.suffix[1:].lower() in fetch.IMAGE_EXTS
    if (image and media.image_cover(src, part)) or media.make_cover(src, part):
        os.replace(part, dst)
        with LOCK:
            JOBS[job_id]["cover"] += 1  # the number changes so the page knows to load it again


def cover_path(job_id):
    with LOCK:
        known = job_id in JOBS
    path = _covers / f"{job_id}.jpg"
    return path if known and path.is_file() else None


def public_jobs(known=()):
    """Keep the queue order but send only an ID for finished rows the page already has."""
    known = set(known)
    with LOCK:
        result = {}
        for jid, job in JOBS.items():
            if jid in known and job["status"] in ("done", "error") and not job["offers"]:
                result[jid] = None
                continue
            public = {k: v for k, v in job.items() if k != "request"}
            if job.get("paused"):
                public.update(status="queued" if jid in _waiting else "paused", speed="", left=0)
            public["files"] = [{k: v for k, v in f.items() if k not in ("path", "item")} for f in job["files"]]
            result[jid] = public
        return result


def file_path(job_id, index):
    """A finished file. Only files Origo saved are reachable."""
    with LOCK:
        files = JOBS.get(job_id, {}).get("files", [])
        path = Path(files[index]["path"]) if 0 <= index < len(files) else None
    return path if path and path.is_file() else None


# ---------- running a job ----------

def run(job_id, source, fmt_id, out_dir, opts, everything, browser):
    tools.begin()
    try:
        if not _take_turn(job_id):
            return
        clear_leftovers(out_dir)
        if not isinstance(source, str):
            with workspace(out_dir) as tmp:
                if fmt_id == "zip":
                    run_zip(job_id, source if isinstance(source, list) else [source], out_dir, tmp)
                elif isinstance(source, list):
                    run_join(job_id, source, out_dir, tmp)
                else:
                    run_file(job_id, source, fmt_id, out_dir, tmp, opts)
            if opts.get("trash"):
                trash(job_id, source if isinstance(source, list) else [source])
        elif FORMATS[fmt_id]["kind"] == "image":
            with workspace(out_dir) as tmp:
                run_images(job_id, source, fmt_id, out_dir, tmp, everything, browser)
        else:
            run_streams(job_id, source, fmt_id, out_dir, opts, everything, browser)
        update(job_id, status="done", progress=100)
    except tools.Stopped:
        pass
    except media.MediaError as e:
        update(job_id, status="error", error=str(e))
    except Exception as e:  # noqa: BLE001 - a job must never vanish without saying why
        update(job_id, status="error", error=f"Something went wrong: {e}")
    finally:
        with FINISHED:
            if job_id in JOBS and JOBS[job_id].pop("paused", False):
                tools.pause(threading.get_ident(), False)
            THREADS.pop(job_id, None)
            _waiting.pop(job_id, None)
            if _workers.pop(job_id, None):
                _dispatch()
            _schedule_history()
            FINISHED.notify_all()
        changed()


def _take_turn(job_id):
    """Wait for any update to finish, then mark the job as running. False if it was cancelled meanwhile."""
    while True:
        READY.wait()
        with LOCK:
            if job_id not in JOBS or JOBS[job_id]["status"] == "cancelled":
                return False
            if READY.is_set():  # still, now that nothing else can change it
                THREADS[job_id] = threading.get_ident()
                return True


def pause_when_idle(cancel):
    """Let the updater take over as soon as the last worker releases its files."""
    with FINISHED:
        FINISHED.wait_for(lambda: not THREADS or cancel.is_set())
        if not cancel.is_set():
            READY.clear()


# ---------- links ----------

def run_streams(job_id, url, fmt_id, out_dir, opts, everything, browser):
    update(job_id, status="downloading")
    items = fetch.list_items(url, everything, browser)
    with LOCK:
        work = JOBS[job_id]["request"]["work"]
        saved = {f["item"] for f in JOBS[job_id]["files"]}
    failed = []
    extra = ""
    remaining = ((i, key, item) for i, (key, item) in enumerate(items.items()) if key not in saved)
    for batch in itertools.batched(remaining, 6 if FORMATS[fmt_id]["kind"] == "audio" else 2):
        tools.check()
        destinations = {link: Path(out_dir) / f".origo-part-{work}-{key}" for _, key, link in batch}
        # Retry individually, including when a redirect obscured the original link in a batch.
        if (work == job_id and len(batch) > 1 and len(destinations) == len(batch)
                and sum(len(u.encode()) for u in destinations) < 65536 and not any(p.exists() for p in destinations.values())):
            failed.extend(_run_batch(job_id, batch, destinations, fmt_id, out_dir, opts, browser, len(items)))
            continue
        for i, key, item in batch:
            tools.check()
            if len(items) > 1:
                update(job_id, note=f"{i + 1} of {len(items)}")
            try:
                with workspace(out_dir, keep=f"{work}-{key}") as tmp:
                    extra = run_stream(job_id, item, fmt_id, out_dir, tmp, opts, browser, key if everything else None)
            except media.MediaError as e:
                if len(items) == 1:
                    raise
                failed.append(str(e))
    if failed:
        update(job_id, title="", note=f"{len(items) - len(failed)} of {len(items)} saved. Try again to finish.")
        raise media.MediaError(failed[0])
    if everything:
        _remove_parts(out_dir, work)  # items removed from the playlist since the last attempt
    if len(items) == 1:
        update(job_id, note=extra)
    else:
        update(job_id, title="", note=f"{len(items)} of {len(items)} saved.")


def _download_progress(job_id):
    def progress(done, speed, left):
        update(job_id, progress=done, speed=f"{size(speed)}/s" if speed else "", left=round(left))
    return progress


def _metadata(info, url, fmt_id):
    # A number typed before a song's title ("2. Name") is its place on the release, so it goes in that field instead.
    if FORMATS[fmt_id]["kind"] == "audio" and (m := re.match(r"(\d{1,2})\.\s+(?=\S)", info.get("title") or "")):
        info["title"] = info["title"][m.end():]
        info["track_number"] = info.get("track_number") or int(m[1])
    tags = {"title": info.get("title"), "artist": info.get("artist") or info.get("uploader"),
            "album": info.get("album"), "genre": info.get("genre"), "date": info.get("release_date") or info.get("upload_date"),
            "track": info.get("track_number"),
            "comment": fetch.public_link(info.get("webpage_url") or url)}
    tags = {k: clean_text(v) for k, v in tags.items()}
    # Sites give 20150123, which the Music app and Spotlight read as one enormous year.
    tags["date"] = re.sub(r"^(\d{4})(\d\d)(\d\d)$", r"\1-\2-\3", tags["date"])
    channels = max((f.get("audio_channels") or 0 for f in info.get("formats") or []), default=0)
    return tags, channels


def _add_lyrics(tags, info, fmt_id, opts):
    """Put the song's words with an audio download's tags. Returns where they came from."""
    if FORMATS[fmt_id]["kind"] != "audio" or not opts.get("lyrics"):
        return ""
    words, found = lyrics.find(info)
    tags["lyrics"] = clean_text(words)
    return found


def _run_batch(job_id, batch, destinations, fmt_id, out_dir, opts, browser, total):
    """Overlap a bounded number of conversions with one downloader. Publish in source order."""
    keys = {url: key for _, key, url in batch}
    audio = FORMATS[fmt_id]["kind"] == "audio"
    pending, failed = deque(), []
    update(job_id, status="downloading", progress=0, note=f"{batch[0][0] + 1}–{batch[-1][0] + 1} of {total}")

    def start(folder, title):
        update(job_id, title=title, status="downloading", progress=0, speed="", left=0)
        if not cover_path(job_id) and (art := fetch.cover(folder)):
            set_cover(job_id, art)

    def convert_audio(src, tags, info):
        found = _add_lyrics(tags, info, fmt_id, opts)
        probed = media.probe(src, download=fmt_id, surround=opts.get("surround", False))
        out = src.parent / f"out.{FORMATS[fmt_id]['ext']}"
        result = media.convert(fmt_id, src, out, probed, opts, tags, cover=fetch.cover(src.parent))
        return out, probed, result, found

    def publish():
        future, item, title, channels = pending.popleft()
        try:
            out, probed, result, found = future.result()
            suggest(job_id, fmt_id, opts, probed["audio"])
            _publish_media(job_id, out, probed, result, title, fmt_id, out_dir, opts, channels, item, found)
            shutil.rmtree(out.parent, ignore_errors=True)
        except media.MediaError as e:
            failed.append(str(e))

    def ready(url, src, info):
        tools.check()
        tags, channels = _metadata(info, url, fmt_id)
        item, title = keys[url], info.get("title")
        if audio:
            pending.append((tools.submit(pool, convert_audio, src, tags, info), item, title, channels))
            if len(pending) >= SLOTS:
                publish()
        else:
            try:
                probed = media.probe(src, download=fmt_id, surround=opts.get("surround", False))
                finish(job_id, src, probed, title, fmt_id, out_dir, src.parent, opts, tags, channels, item)
                shutil.rmtree(src.parent, ignore_errors=True)
            except media.MediaError as e:
                failed.append(str(e))

    # The pool belongs to this batch. Pausing its process group cannot strand another job's workers.
    with workspace(out_dir) as tmp, ThreadPoolExecutor(max_workers=SLOTS) as pool:
        failed.extend(fetch.stream_batch(destinations, fmt_id, tmp, opts, browser, start, _download_progress(job_id), ready))
        if pending:
            update(job_id, status="converting", progress=0, speed="", left=0)
        while pending:
            publish()
    return failed


def run_stream(job_id, url, fmt_id, out_dir, tmp, opts, browser, item=None):
    update(job_id, status="downloading", progress=0)
    src, info = fetch.stream(url, fmt_id, tmp, opts, browser, on_progress=_download_progress(job_id),
                             on_title=lambda t: update(job_id, title=t), on_cover=lambda p: set_cover(job_id, p))
    tags, channels = _metadata(info, url, fmt_id)
    count = info.get("playlist_count") or 0
    offer_all = count > 1 and item is None
    if offer_all:
        item = fetch._item_key(info, info.get("webpage_url") or url)
    probed = media.probe(src, download=fmt_id, surround=opts.get("surround", False))
    suggest(job_id, fmt_id, opts, probed["audio"])
    found = _add_lyrics(tags, info, fmt_id, opts)
    note = finish(job_id, src, probed, info.get("title"), fmt_id, out_dir, tmp, opts, tags, channels, item, found)
    if offer_all:
        add_offer(job_id, "everything", f"This is the first of {count} in that link.", f"Save all {count}")
    return note


def finish(job_id, src, probed, name, fmt_id, out_dir, tmp, opts, tags, channels=0, item=None, found=""):
    """Turn a source file into the chosen format and put it in the folder. Returns a note, if there's one to give."""
    f, want = FORMATS[fmt_id], opts.get("resolution")
    media.check_space(fmt_id, probed, out_dir, want)
    out = tmp / f"out.{f['ext']}"
    update(job_id, status="converting", progress=0, speed="", left=0)

    def go():
        return media.convert(fmt_id, src, out, probed, opts, tags, on_progress=lambda p: update(job_id, progress=p),
                             cover=fetch.cover(src.parent) if tags is not None else None)

    if f["kind"] == "video" and probed["video"] and not media.copies_video(fmt_id, probed["video"], want):
        while not ENCODER.acquire(timeout=0.1):
            tools.check()
        try:
            result = go()
        finally:
            ENCODER.release()
    else:
        result = go()
    return _publish_media(job_id, out, probed, result, name, fmt_id, out_dir, opts, channels, item, found)


def _publish_media(job_id, out, probed, result, name, fmt_id, out_dir, opts, channels, item, found=""):
    f, want = FORMATS[fmt_id], opts.get("resolution")
    tools.check()
    specs = media.describe(result) + (f" · lyrics from {found}" if found else "")
    if f["kind"] == "audio":
        source = media.describe({**probed, "video": None})
    else:
        source = media.describe(probed)
        if not cover_path(job_id):
            set_cover(job_id, out)
    tools.check()
    warning = "Part of the source is damaged, so you may hear a click or a gap." if result.get("damaged") else ""
    add_file(job_id, save_as(out, out_dir, safe_name(name), f["ext"]), specs, source, item, warning)
    if result.get("clipped"):
        add_offer(job_id, "float", f"The loudest peaks were cut off at {opts['depth']}-bit. A 32-bit float WAV keeps them.",
                  "Save as 32-bit float WAV")
    channels = max(channels, (probed["audio"] or {}).get("channels", 0))
    if channels > 2 and not opts.get("surround") and has_surround(fmt_id):
        add_offer(job_id, "surround", f"Saved in stereo. The source also has {media.CHANNELS.get(channels, 'surround')}.",
                  "Save in surround")
    v = probed["video"]
    if f["kind"] == "video" and want and min(v["width"], v["height"]) < want:
        return f"The closest size without enlarging is {min(v['width'], v['height'])}p."
    return ""


def run_images(job_id, url, fmt_id, out_dir, tmp, everything, browser):
    update(job_id, status="downloading")
    with LOCK:
        saved = {f["item"] for f in JOBS[job_id]["files"]}
    found, note = fetch.images(url, tmp, everything, browser, saved=saved,
                               on_count=lambda n, slow: update(job_id, note=f"{n} image{'s' * (n != 1)} so far" + (
                                   ". The site is limiting downloads, so this will take a while." if slow else "")))
    failed = []
    update(job_id, status="converting", progress=0)
    for batch in itertools.batched(enumerate(found), PHOTO_SLOTS):
        tools.check()
        # Only prepare conversions in parallel. Publish in gallery order so duplicate names stay deterministic.
        parallel = fmt_id != "original" and len(batch) > 1
        pending = []
        try:
            if parallel:
                for i, (src, _, _) in batch:
                    pending.append(tools.submit(PHOTOS, _prepare_image, job_id, src, fmt_id, tmp, i))
            for index, (i, (src, name, item)) in enumerate(batch):
                tools.check()
                try:
                    result = pending[index].result() if parallel else _prepare_image(job_id, src, fmt_id, tmp, i)
                    _publish_image(job_id, name, out_dir, result, item)
                except media.MediaError as e:
                    failed.append(str(e))
                update(job_id, progress=100 * (i + 1) / len(found))
        finally:
            for future in pending:
                future.cancel()
            wait(pending)  # All helpers must release their files before workspace cleanup.
    if failed and len(failed) == len(found):
        raise media.MediaError(failed[0])
    if note and note.startswith("Stopped at"):
        add_offer(job_id, "everything", note, "Save all")
        note = ""
    update(job_id, note=" ".join(x for x in (note, f"{len(failed)} couldn't be converted." if failed else "") if x))


# ---------- files on this Mac ----------

def run_file(job_id, src, fmt_id, out_dir, tmp, opts):
    """Convert a file that's already on this Mac."""
    if not src.exists():
        raise media.MediaError("That file has been moved or deleted.")
    ext, want, kind = src.suffix[1:].lower(), FORMATS[fmt_id]["kind"], kind_of(src)
    fits = {"document": ("document", "pdf"), "image": ("image", "pdf")}.get(want, ("media",))
    if kind not in fits and not (ext == "gif" and want == "video"):  # a GIF can be either
        raise media.MediaError(WRONG_KIND[kind].format("a document" if want == "document" else "an image"))
    if want == "document":
        return run_document(job_id, src, fmt_id, out_dir, tmp)
    if kind == "pdf":
        return run_pages(job_id, src, fmt_id, out_dir, tmp)
    if ext in fetch.APPLE_EXTS:
        if ext in ("heic", "heif") and fmt_id == "heic":
            return update(job_id, note="It's already in that format, so there was nothing to convert.")
        return save_image(job_id, src, src.stem, fmt_id, out_dir, tmp, 0)
    probed = media.probe_image(src) if want == "image" else media.probe_input(src)
    if not probed["video"] and (want == "image" or not probed["audio"]):
        raise media.MediaError("Origo can't read that file.")
    if media.already(fmt_id, src, probed, opts):
        update(job_id, note="It's already in that format, so there was nothing to convert.")
    elif kind == "image" and want == "image":
        save_image(job_id, src, src.stem, fmt_id, out_dir, tmp, 0, probed)
        count = media.frames(src)
        if count > 1:
            update(job_id, note=f"Only the first of {count} {'pages' if ext in ('tif', 'tiff') else 'frames'} was saved.")
    else:
        note = finish(job_id, src, probed, src.stem, fmt_id, out_dir, tmp, opts, None)
        update(job_id, note=" ".join(x for x in (note, media.left_out(fmt_id, probed)) if x))


def pdf_specs(path):
    n = docs.pages(path)
    return f"{n} page{'s' * (n != 1)} · {size(path.stat().st_size)}"


def run_document(job_id, src, fmt_id, out_dir, tmp):
    ext = src.suffix[1:].lower()
    if ext in docs.OTHER_APPS:
        raise media.MediaError(f"Only {docs.OTHER_APPS[ext]} can open that. Export it from there.")
    if ext == fmt_id and fmt_id != "txt":
        return update(job_id, note="It's already in that format, so there was nothing to convert.")
    update(job_id, status="converting")
    out = tmp / f"out.{fmt_id}"
    note = docs.convert(src, out, fmt_id, tmp, lambda p: update(job_id, progress=p))
    tools.check()
    if note is None:
        return update(job_id, note="It's already plain UTF-8 text, so there was nothing to fix.")
    specs = pdf_specs(out) if fmt_id == "pdf" else size(out.stat().st_size)
    add_file(job_id, save_as(out, out_dir, safe_name(src.stem), fmt_id), specs, "")
    update(job_id, note=note)


def run_pages(job_id, src, fmt_id, out_dir, tmp):
    """Save each page of a PDF as an image."""
    if fmt_id == "pdf-image":
        return update(job_id, note="It's already in that format, so there was nothing to convert.")
    pdf = docs.open_pdf(src)
    count = pdf.pageCount()
    for i in range(count):
        tools.check()
        update(job_id, status="converting", progress=100 * i / count, note=f"{i + 1} of {count}" if count > 1 else "")
        page = tmp / f"page-{i}.{'jpg' if fmt_id == 'jpg' else 'png'}"
        docs.page_image(pdf, i, page)
        name = src.stem + (f" - page {i + 1:0{len(str(count))}}" if count > 1 else "")
        save_image(job_id, page, name, fmt_id, out_dir, tmp, i)
    update(job_id, note="")


def run_join(job_id, sources, out_dir, tmp):
    """Put images, and any PDFs among them, into one PDF in the order they were added."""
    parts, cut = [], []
    for i, src in enumerate(sources):
        tools.check()
        update(job_id, status="converting", progress=100 * i / len(sources))
        if not src.exists():
            raise media.MediaError(f"{src.name} has been moved or deleted.")
        if kind_of(src) == "pdf":
            parts.append(src)
        elif kind_of(src) == "image":
            part = tmp / f"part-{i}.pdf"
            if media.frames(src) > 1:
                cut.append(src.name)
            image = readable(src, tmp, i)
            if image == src and media.is_cmyk(src):
                image = tmp / f"apple-{i}.png"
                media.apple_image(src, image, "png", rgb=True)
            media.convert_image("pdf-image", image, part)
            if i == 0:
                set_cover(job_id, image)
            if image != src:
                image.unlink()
            parts.append(part)
        else:
            raise media.MediaError(f"{src.name} isn't an image or a PDF.")
    out = tmp / "out.pdf"
    docs.join(parts, out)
    if kind_of(sources[0]) == "pdf":
        set_cover(job_id, sources[0])
    specs = pdf_specs(out)
    add_file(job_id, save_as(out, out_dir, safe_name(sources[0].stem), "pdf"), specs, "")
    if cut:
        update(job_id, note=f"Only the first page or frame was used from {', '.join(cut[:3])}{' and others' if cut[3:] else ''}.")


def run_zip(job_id, sources, out_dir, tmp):
    update(job_id, status="converting")
    out = tmp / "out.zip"
    count, before = archive.make(sources, out, on_progress=lambda p: update(job_id, progress=p))
    after = out.stat().st_size
    saved = round(100 * (1 - after / before)) if before else 0
    name = sources[0].name if sources[0].is_dir() else sources[0].stem
    specs = f"{count} file{'s' * (count != 1)} · {size(after)}" + (f" · {saved}% smaller" if saved > 0 else "")
    add_file(job_id, save_as(out, out_dir, safe_name(name if len(sources) == 1 else "Archive"), "zip"), specs, size(before))


def trash(job_id, sources):
    """Put originals in the Trash once their replacement is saved, unless something was left out of it."""
    with LOCK:
        job = JOBS[job_id]
        if job["status"] == "cancelled" or not job["files"] or job["offers"]:
            return
        busy = {p for i, j in JOBS.items() if i != job_id and j["status"] not in ENDED and j["request"]["local"]
                for p in ([j["request"]["source"]] if isinstance(j["request"]["source"], str) else j["request"]["source"])}
        note = job["note"]
        flawed = any(f.get("warning") for f in job["files"])
        outputs = [Path(f["path"]) for f in job["files"]]
    if note:  # pictures left out of a document, a smaller source, and so on
        return update(job_id, note=f"{note} The original was kept.")
    if flawed:
        return update(job_id, note="The original was kept.")
    # Saving a zip inside its input folder is supported. Moving that folder would take the zip too.
    if not all(p.is_file() for p in outputs):
        return update(job_id, note="A saved file has moved. The originals were kept.")
    for src in sources:
        if str(src) in busy:
            return update(job_id, note="The originals were kept because another job is using them.")
        if src.is_dir():
            # Comparing directory identities also covers aliases and case-insensitive volumes.
            protected = [*outputs, *map(Path, busy)]
            if any(parent.exists() and src.samefile(parent) for path in protected for parent in path.resolve().parents):
                return update(job_id, note="The originals were kept because they contain a saved file or are still in use.")
    tools.check()
    if any(not move_to_trash(p) for p in sources):
        update(job_id, note="Some originals couldn't be moved to the Trash.")


def move_to_trash(path):
    url = NSURL.fileURLWithPath_(str(path))
    return NSFileManager.defaultManager().trashItemAtURL_resultingItemURL_error_(url, None, None)[0]


def readable(src, tmp, i):
    """An image ffmpeg can read. Some kinds only macOS opens correctly, so those become a PNG first."""
    if src.suffix[1:].lower() not in fetch.APPLE_EXTS:
        return src
    png = tmp / f"apple-{i}.png"
    media.apple_image(src, png, "png")
    return png


def save_image(job_id, src, name, fmt_id, out_dir, tmp, i, probed=None):
    _publish_image(job_id, name, out_dir, _prepare_image(job_id, src, fmt_id, tmp, i, probed))


def _publish_image(job_id, name, out_dir, result, item=None):
    out, ext, specs, source = result
    tools.check()
    add_file(job_id, save_as(out, out_dir, safe_name(name), ext), specs, source, item)


def _prepare_image(job_id, src, fmt_id, tmp, i, probed=None):
    original, as_served = src, fmt_id == "original"
    ext = FORMATS[fmt_id]["ext"] or original.suffix[1:].lower()
    out = tmp / f"out-{i}.{ext}"
    encoded = fmt_id == "jpg" and media.photo_jpeg(src, out)
    if not encoded and not as_served:
        src = readable(src, tmp, i)
        same = lambda: media.probe_image(src)["video"]["codec_name"] == FORMATS[fmt_id].get("image")  # noqa: E731
        if src == original and media.is_cmyk(src) and not same():
            src, probed = tmp / f"apple-{i}.png", None
            media.apple_image(original, src, "png", rgb=True)
    probed = probed or media.probe_image(src)
    v = probed["video"] or {}
    source_video = v
    if src != original:
        original_type = original.suffix[1:].upper()
        source_video = {**v, "codec_name": "HEIC" if original_type == "HEIF" else original_type}
    if i == 0:
        set_cover(job_id, src)
    source = media.describe({**probed, "video": source_video}, image=True) or ext.upper()
    if as_served or (source_video.get("codec_name") and source_video["codec_name"] == FORMATS[fmt_id].get("image")):
        # Exact matches stay byte-for-byte identical, including original downloads.
        if original.is_relative_to(tmp):
            out = original
        else:
            shutil.copyfile(original, out)
        specs = source
    elif src != original and fmt_id == "png" and v.get("orientation") == 1:
        # sips has already made the requested PNG. Rotated images still need their pixels turned.
        out, specs = src, media.describe(probed, image=True)
    else:
        if not encoded:
            media.convert_image(fmt_id, src, out, reuse_png=v.get("reusable_png", False))
        if fmt_id == "pdf-image":
            specs = pdf_specs(out)
        else:
            result = media.probe_image(out)
            if not result["video"]:
                raise media.MediaError("Couldn't read the converted image.")
            specs = media.describe(result, image=True)
    tools.check()
    for used in (src, original):  # a big gallery shouldn't be on the disk twice
        if used != out and used.is_relative_to(tmp):
            used.unlink(missing_ok=True)
    return out, ext, specs, source
