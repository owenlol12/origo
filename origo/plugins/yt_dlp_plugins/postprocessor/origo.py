"""Rank audio in yt-dlp's existing extraction pass, before it chooses any streams."""
from yt_dlp.postprocessor import PostProcessor
from yt_dlp_plugins.audio import audio_rank


class OrigoAudioPP(PostProcessor):
    def __init__(self, downloader, *, target, surround, video):
        super().__init__(downloader)
        self.target = target.split(",")
        self.surround = surround == "yes"
        self.video = video == "yes"

    def run(self, info):
        formats = info.get("formats") or []
        audio = [f for f in formats if f.get("acodec") != "none"]
        if not audio or len(formats) < 2:
            return [], info

        # yt-dlp has already sorted the picture by resolution, frame rate, HDR and codec.
        picture = next((f for f in reversed(formats) if f.get("vcodec") != "none"), None) if self.video else None

        # Compare renditions of the same language together, even if only one is marked original.
        languages = {}
        for f in audio:
            language = f.get("language")
            if language and f.get("language_preference") is not None:
                languages[language] = max(languages.get(language, float("-inf")), f["language_preference"])

        def rank(f, quality=None):
            separate = f.get("vcodec") == "none"
            bitrate = f.get("abr")
            if separate and not bitrate and f.get("filesize") and info.get("duration"):
                bitrate = f["filesize"] * 8 / info["duration"] / 1000
            sound = audio_rank(
                f.get("acodec"), ext=f.get("ext"), target=self.target, surround=self.surround,
                channels=f.get("audio_channels"), rate=f.get("asr"), depth=f.get("audio_bit_depth") or f.get("bits_per_sample"),
                bitrate=bitrate, quality=quality)
            # Sites mark previews and damaged streams -10 or lower. Small differences only mean a slower server.
            usable = min(f.get("preference") or 0, -9)
            # Avoid fetching another file if the selected video already carries equivalent sound.
            return (usable, languages.get(f.get("language"), -1), sound, f is picture, separate)

        # Only compare extractor quality tiers between audio-only renditions. A combined
        # stream's quality and total bitrate describe the picture, not its soundtrack.
        separate = [f for f in audio if f.get("vcodec") == "none"]
        combined = [f for f in audio if f.get("vcodec") != "none"]
        if separate:
            if all(f.get("quality") is not None for f in separate):
                separate.sort(key=lambda f: rank(f, f["quality"]))
            else:
                separate.sort(key=rank)
            combined.append(separate.pop())
        combined.sort(key=rank)
        best = combined[-1]
        if picture in combined and best is not picture and not picture.get("abr"):
            # The video's own bitrate is unknown, not zero. Only a track that's better in another way replaces it.
            ours, theirs = rank(picture), rank(best)
            if (ours[:2], ours[2][:3]) == (theirs[:2], theirs[2][:3]) and not theirs[2][1]:
                best = picture
        if not self.video:
            info["formats"] = [*separate, *combined]
        elif picture is not None and best is not picture:
            # bv*+ba normally discards the second input if the first already has sound.
            # Tell the merger to stream-copy exactly one track from each input instead.
            others = [f for f in formats if f is not best and f is not picture]
            info["formats"] = [*others, {**picture, "acodec": "none"}, {**best, "vcodec": "none"}]
        return [], info
