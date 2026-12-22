"""Audio ranking shared by the downloader and Origo's probe of downloaded files."""
import re

LOSSLESS = {"flac", "alac", "pcm", "wavpack", "ape", "tta", "truehd", "mlp", "als", "tak", "shorten", "dts-hd ma"}
EXTENSIONS = {"flac": "flac", "alac": "alac", "wav": "pcm", "aif": "pcm", "aiff": "pcm", "wv": "wavpack",
              "ape": "ape", "tta": "tta", "opus": "opus", "mp3": "mp3", "aac": "aac"}


def audio_rank(codec, *, target, surround, channels, rate, depth, bitrate, quality=None, ext=None):
    """Compare like channel layouts. Only use output compatibility to break quality ties."""
    codec = (codec or EXTENSIONS.get(ext, "")).lower()
    if codec.startswith(("mp4a.40.", "aac")):
        codec = "aac"
    elif pcm := re.fullmatch(r"pcm_[suf](\d+)(?:le|be)?(?:_planar)?", codec):
        codec, depth = "pcm", int(pcm[1])
    elif codec in ("lpcm", "sowt", "twos", "ipcm", "fpcm", "wav", "aiff"):
        codec = "pcm"
    lossless = codec in LOSSLESS
    wide = (channels or 0) > 2
    # A compressed lossless stream may be smaller than PCM with identical samples.
    bits = int(depth) if str(depth).isdecimal() else 0
    fidelity = (bits, rate or 0) if lossless else (quality or 0, bitrate or 0, rate or 0)
    # Honor an explicit surround request. Otherwise downmix a lossless track if only lossy stereo exists.
    return (surround and wide, lossless, wide == surround, fidelity, channels or 0, codec in target)
