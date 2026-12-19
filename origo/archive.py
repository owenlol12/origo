"""Zip files that open correctly on any computer.

macOS's own zips add hidden __MACOSX files, and don't mark names as Unicode, so accents and Chinese or Japanese
names can turn into gibberish on Windows. These leave the junk out, mark every name, and are read back and checked.
"""
import os
import re
import stat
import time
import unicodedata
import zipfile
import zlib
from pathlib import Path

from . import tools
from .media import MediaError

JUNK = re.compile(r"\.DS_Store|\._.*|__MACOSX|\.Spotlight-V100|\.Trashes|\.fseventsd|\.TemporaryItems|\.origo-.+")
CHUNK = 1 << 20


def list_files(sources):
    """Every file and folder to pack, as [(path, name in the zip)]."""
    found, used = [], set()
    for src in sources:
        if not os.path.lexists(src):
            raise MediaError(f"{src.name} has been moved or deleted.")
        top, n = _name(src.name), 1
        while top.lower() in used:  # two files with one name, from different folders
            n += 1
            top = _name(f"{src.stem} ({n}){src.suffix}")
        used.add(top.lower())
        found.append((src, top))
        if src.is_dir() and not src.is_symlink():
            def fail(e):
                raise MediaError(f"Origo can't open {Path(e.filename).name}, so nothing was zipped.")
            for folder, dirs, files in os.walk(src, onerror=fail):
                tools.check()
                dirs[:] = sorted(d for d in dirs if not JUNK.fullmatch(d))
                for name in [*dirs, *sorted(f for f in files if not JUNK.fullmatch(f))]:
                    path = Path(folder) / name
                    found.append((path, f"{top}/{_name(str(path.relative_to(src)))}"))
    return found


def _name(text):
    """macOS may store é as two characters. Windows expects one."""
    return unicodedata.normalize("NFC", text)


def _shrinks(path, size):
    """Try a few pieces, so video and MP3s aren't slowly compressed for nothing."""
    if size < 4096:
        return True
    # Trial compression should cost at most an eighth of a full pass, even for small files.
    sample = min(CHUNK // 4, size // 24)
    raw = packed = 0
    with open(path, "rb") as f:
        for start in (0, (size - sample) // 2, size - sample):
            f.seek(start)
            piece = f.read(sample)
            raw, packed = raw + len(piece), packed + len(zlib.compress(piece, 6))
    return packed < raw * 0.99


def make(sources, dst, on_progress=lambda p: None):
    """Write and check the zip. Returns (number of files, their total size)."""
    found = list_files(sources)
    sizes = {}
    for path, _ in found:
        tools.check()
        attrs = path.lstat()
        if stat.S_ISREG(attrs.st_mode):
            sizes[path] = attrs.st_size
    total, done = sum(sizes.values()), 0

    def moved(n):
        nonlocal done
        tools.check()
        done += n
        on_progress(min(99.0, 50 * done / total) if total else 0)  # half for writing, half for checking

    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for path, name in found:
            tools.check()
            try:
                attrs = path.lstat()
                if stat.S_ISLNK(attrs.st_mode):  # from_file follows the link, whose target might not exist
                    stamp = time.localtime(attrs.st_mtime)[:6]
                    info = zipfile.ZipInfo(name, stamp if 1980 <= stamp[0] <= 2107 else (1980, 1, 1, 0, 0, 0))
                    info.create_system, info.external_attr = 3, (stat.S_IFLNK | 0o755) << 16
                    z.writestr(info, _name(os.readlink(path)))
                    continue
                if stat.S_ISDIR(attrs.st_mode):
                    info = zipfile.ZipInfo.from_file(path, name, strict_timestamps=False)
                    z.writestr(info, b"")
                elif path in sizes and stat.S_ISREG(attrs.st_mode):  # not a socket or a device
                    stamp = time.localtime(attrs.st_mtime)[:6]
                    stamp = min(max(stamp, (1980, 1, 1, 0, 0, 0)), (2107, 12, 31, 23, 59, 59))
                    info = zipfile.ZipInfo(name, stamp)
                    info.external_attr = (attrs.st_mode & 0xffff) << 16
                    info.file_size = attrs.st_size
                    info.compress_type = zipfile.ZIP_DEFLATED if _shrinks(path, sizes[path]) else zipfile.ZIP_STORED
                    info.compress_level = 6  # the zip standard: level 9 took a third longer for 0.2% smaller
                    with open(path, "rb") as src, z.open(info, "w") as out:
                        while piece := src.read(CHUNK):
                            out.write(piece)
                            moved(len(piece))
            except PermissionError:
                raise MediaError(f"Origo can't open {path.name}, so nothing was zipped.") from None
    try:
        with zipfile.ZipFile(dst) as z:
            for info in z.infolist():
                with z.open(info) as f:  # reading to the end also checks the file's checksum
                    while piece := f.read(CHUNK):
                        moved(len(piece))
    except (zipfile.BadZipFile, zlib.error):
        raise MediaError("The zip didn't read back correctly, so it was deleted. Try again.") from None
    return len(sizes), total
