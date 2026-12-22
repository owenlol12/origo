"""yt-dlp and gallery-dl inside the standalone app: packing them, and fetching newer ones from PyPI.

Sites change more often than Origo does. Their authors publish plain Python wheels, so the app can run a newer one with
the Python it already has. Each is checked against PyPI's SHA-256 over HTTPS and tried out before it's used.
"""
import hashlib
import importlib.util
import json
import marshal
import re
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from . import __version__, formats, storage, tools

LIMIT = 32 * 1024 * 1024  # the largest wheel is about 3 MB
HOST = "https://files.pythonhosted.org/"
REJECTED = set()  # (name, version) that didn't work here. Trying again waits until Origo is reopened.


class DownloaderError(Exception):
    """A downloader that can't be fetched, checked or run."""


def pack(wheels, dst):
    """Combine wheels into one archive of compiled modules. Compiling them on every launch would take seconds."""
    header = importlib.util.MAGIC_NUMBER + (1).to_bytes(4, "little") + bytes(8)  # unchecked: there's no source beside it
    with ZipFile(dst, "w", ZIP_DEFLATED, compresslevel=9) as out:
        for wheel in wheels:
            with ZipFile(wheel) as source:
                for name in sorted(source.namelist()):
                    if name.endswith("/") or ".data/" in name:  # manuals and shell completions
                        continue
                    data = source.read(name)
                    if name.endswith(".py"):
                        data = header + marshal.dumps(compile(data, name, "exec", dont_inherit=True, optimize=0))
                        name += "c"
                    # ZipInfo has a fixed date, so the same wheels always make the same archive.
                    out.writestr(ZipInfo(name), data, ZIP_DEFLATED)


def _get(url, limit=LIMIT):
    request = urllib.request.Request(url, headers={"User-Agent": f"Origo/{__version__}"})
    with urllib.request.urlopen(request, timeout=30) as reply:
        data = reply.read(limit + 1)
    if len(data) > limit:
        raise DownloaderError("The download is larger than expected.")
    return data


def _release(name, version=None):
    return json.loads(_get(f"https://pypi.org/pypi/{name}/{version + '/' if version else ''}json"))


def _wheel(release):
    """The one pure Python wheel in a release, as (link, SHA-256)."""
    found = [f for f in release["urls"] if f["filename"].endswith("-py3-none-any.whl") and not f["yanked"]]
    if len(found) != 1 or not found[0]["url"].startswith(HOST):
        raise DownloaderError("That release has no usable wheel.")
    return found[0]["url"], found[0]["digests"]["sha256"]


def installed():
    return {name: ".".join(map(str, tools.archives(name)[-1][0])) for name in tools.DOWNLOADERS}


def outdated():
    """[{name, version}] for each stable release on PyPI that's newer than the copy in use."""
    new = []
    for name in tools.DOWNLOADERS:
        version = _release(name)["info"]["version"]
        if (name, version) in REJECTED or not re.fullmatch(r"\d+(\.\d+)*", version):
            continue
        if _numbers(version) > tools.archives(name)[-1][0]:
            new.append({"name": name, "version": version})
    return new


def _numbers(version):
    # PyPI drops leading zeroes, so 2026.01.05 there is the same as 2026.1.5.
    return tuple(map(int, version.split(".")))


def install(name, version):
    """Fetch, check and try out a release. The copy in use stays until the new one has worked."""
    release = _release(name, version)
    wheels = [_wheel(release)]
    if name == "yt-dlp":  # its YouTube solver is a separate package, at an exact version
        pin = next((m[1] for r in release["info"]["requires_dist"] or ()
                    if (m := re.match(r"yt-dlp-ejs==([\d.]+)\s*;.*extra == ['\"]default['\"]", r))), None)
        if not pin:
            raise DownloaderError("That release doesn't name its YouTube solver.")
        wheels.append(_wheel(_release("yt-dlp-ejs", pin)))
    storage.private_folder(tools.UPDATED)
    folder = tools.UPDATED / importlib.util.MAGIC_NUMBER.hex()
    storage.private_folder(folder)
    for unfinished in folder.glob(".new-*"):  # Origo quit during an earlier update
        shutil.rmtree(unfinished, ignore_errors=True)
    with tempfile.TemporaryDirectory(dir=folder, prefix=".new-") as temp:
        files = []
        for number, (link, sha) in enumerate(wheels):
            data = _get(link)
            if hashlib.sha256(data).hexdigest() != sha:
                raise DownloaderError(f"{name} {version} doesn't match its checksum.")
            files.append(Path(temp) / f"{number}.whl")
            files[-1].write_bytes(data)
        packed = Path(temp) / f"{name}-{version}.zip"
        pack(files, packed)
        test(name, packed)
        packed.replace(folder / packed.name)
    # Nothing is running now. Keep only the new copy here, and drop any made for an older Python.
    for old in folder.parent.glob("*/*.zip"):
        if old.name.startswith(name + "-") and old != folder / packed.name:
            old.unlink()


def test(name, archive):
    """Run a downloader once without the network. For yt-dlp, include Origo's own audio selection."""
    runner = [str(tools.APP / "MacOS/downloader"), str(archive), tools.DOWNLOADERS[name]]
    with tempfile.TemporaryDirectory(prefix="origo-check-") as temp:
        if name == "yt-dlp":
            info = Path(temp) / "check.info.json"
            audio = {"vcodec": "none", "url": "https://example.invalid/a", "protocol": "https", "audio_channels": 2}
            info.write_text(json.dumps({
                "id": "check", "title": "check", "extractor": "generic", "extractor_key": "Generic",
                "webpage_url": "https://example.invalid/", "formats": [
                    {**audio, "format_id": "lossless", "ext": "flac", "acodec": "flac", "asr": 44100},
                    {**audio, "format_id": "lossy", "ext": "m4a", "acodec": "mp4a.40.2", "abr": 320, "asr": 48000}]}))
            args = ["--ignore-config", "--simulate", "--load-info-json", str(info),
                    *formats.selection("wav", formats.clean("wav", {})), "--print", "%(format_id)s"]
            expected = "lossless"
        else:
            args, expected = ["--config-ignore", "--version"], archive.stem.removeprefix("gallery-dl-")
        try:
            result = subprocess.run([*runner, *args], capture_output=True, text=True, timeout=90, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise DownloaderError(f"{archive.stem} took too long to start.") from None
    if result.returncode or expected not in result.stdout.split():
        raise DownloaderError(f"{archive.stem} didn't pass its check.")
