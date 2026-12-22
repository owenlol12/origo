"""Local app data may contain personal file paths and links needed for retries."""
import fcntl
import json
import os
import tempfile
import time
from pathlib import Path


def read_json(path):
    """Restrict files written by older versions on first use."""
    with path.open(encoding="utf-8") as source:
        data = json.load(source)
        mode = os.fstat(source.fileno()).st_mode
        if mode & 0o077 and not path.is_symlink():
            os.fchmod(source.fileno(), mode & 0o600)
        return data


def write_json(path, data, *, indent=None):
    """Replace a settings or history file atomically, with owner-only permissions."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # NamedTemporaryFile creates the file with private permissions before writing any data.
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, prefix=".origo-",
                                     suffix=".part", delete_on_close=False) as part:
        part.write(json.dumps(data, indent=indent))
        part.close()
        Path(part.name).replace(path)


def claim(folder, wait=5):
    """True if no other copy of Origo uses this folder. Two would overwrite each other's history and unfinished downloads.

    macOS releases the claim when Origo quits, however it quits. Wait a little, because an update opens the new copy
    while the old one may still be closing.
    """
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle, deadline = (folder / ".lock").open("w"), time.monotonic() + wait  # noqa: SIM115 - stays open
    while True:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            claim.handle = handle  # kept open
            return True
        except BlockingIOError:
            if time.monotonic() >= deadline:
                handle.close()
                return False
            time.sleep(.1)


def private_folder(folder):
    """Restrict Origo's own preview and resume directories, including those from older builds."""
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink():
        raise OSError("Origo's working folder must not be a symbolic link.")
    if folder.stat().st_mode & 0o077:
        folder.chmod(0o700)
