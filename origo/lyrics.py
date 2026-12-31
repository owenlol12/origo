"""Finding the words to a song, to put inside the audio file, where the Music app can show them.

Only plain lyrics. Music shows time-synced ones from its own catalog, not from a file.
"""
import json
import re
import threading
import time
import urllib.request
from urllib.parse import urlencode

from . import __version__, tools

DATABASE = "https://lrclib.net/api/get"  # free and open, with no key
# What video and music sites add to a title, which a lyrics database doesn't have.
EXTRA = re.compile(r"\s*[(\[](?:official|lyrics?|audio|video|visuali[sz]er|mv|m/v)\b[^)\]]*[)\]]", re.I)
LINK = re.compile(r"https?://|www\.|\w\.(?:com|net|kr)\b|(?<!\w)[@#]\w", re.I)
# A line of a tracklist, of credits or of a list: a time, a number or bullet at the start, "Role: name" or "Role - name".
LISTED = re.compile(r"\d{1,2}:\d\d|^(?:\d{1,3}(?:[.)]|\s)|[-*•]\s)|^[^:]{2,25}:\s|^[^-–—]{2,25}\s[-–—]\s")
LONGEST = 15 * 60  # seconds. Anything longer is a mix or a talk, so it isn't looked up


def find(info):
    """The lyrics of a download and where they came from, from what the site says about it. Both are empty if unsure."""
    if words := from_database(info):
        return words, "LRCLIB"
    if words := from_description(info.get("description")):
        return words, "the description"
    return "", ""


def from_database(info):
    """Look the song up by title, artist and length. The length has to agree, so another version isn't mistaken for it."""
    title = re.sub(r"^\d{1,2}\.\s+", "", EXTRA.sub("", info.get("track") or info.get("title") or "")).strip()
    artist = info.get("artist") or ""
    if not artist and " - " in title:
        artist, title = title.split(" - ", 1)
    artist = (artist or info.get("uploader") or "").strip()
    if not (title and artist and 0 < (info.get("duration") or 0) <= LONGEST):
        return ""
    answer = []

    def ask():
        try:
            query = urlencode({"track_name": title, "artist_name": artist, "duration": round(info["duration"])}, errors="ignore")
            request = urllib.request.Request(f"{DATABASE}?{query}", headers={"User-Agent": f"Origo/{__version__}"})
            with urllib.request.urlopen(request, timeout=8) as response:
                answer.append(str(json.load(response).get("plainLyrics") or "").strip())
        except Exception:  # not there, offline, cut short or unreadable: the song is saved without
            pass

    asking = threading.Thread(target=ask, daemon=True)
    asking.start()
    deadline = time.monotonic() + 8
    while asking.is_alive() and time.monotonic() < deadline:  # Cancel and Quit don't wait for a slow reply
        tools.check()
        asking.join(0.1)
    return answer[0] if answer else ""


def from_description(text):
    """An artist often posts the lyrics with the song. Take them only if the whole text reads like verses."""
    lines = [line.strip() for line in (text or "")[:20000].replace("\r", "").strip().split("\n")]
    full = [line for line in lines if line]
    if len(full) < 12 or any(LINK.search(line) for line in full):
        return ""
    if sum(map(len, full)) / len(full) > 60 or sum(bool(LISTED.search(line)) for line in full) > len(full) / 5:
        return ""  # paragraphs, a tracklist or credits
    return "\n".join(lines)
