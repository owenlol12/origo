"""Reading media files with ffprobe and converting them with ffmpeg."""
import base64
import json
import os
import re
import shutil
import struct
import subprocess
import unicodedata
import wave

import objc
import Quartz
from Foundation import NSURL

from . import tools
from .formats import FORMATS, audio_codecs, clean, short_name
from .plugins.yt_dlp_plugins.audio import audio_rank

CODEC_NAMES = {"hevc": "H.265", "h264": "H.264", "av1": "AV1", "vp9": "VP9", "prores": "ProRes 422",
               "aac": "AAC", "opus": "Opus", "mp3": "MP3", "alac": "ALAC", "flac": "FLAC", "vorbis": "Vorbis",
               "ac3": "AC-3", "eac3": "E-AC-3", "mjpeg": "JPG", "png": "PNG", "webp": "WebP", "gif": "GIF", "tiff": "TIFF"}
CHANNELS = {1: "mono", 2: "stereo", 6: "5.1 surround", 8: "7.1 surround"}
PRORES_BITS_PER_PIXEL = 2.4  # Apple's ProRes 422 target: 147 Mbps at 1920x1080, 29.97 fps


class MediaError(Exception):
    """A problem worth showing to the user as written."""


def probe_input(path):
    """Read simple local PCM WAVs in process. Always use ffprobe for output verification."""
    if path.suffix.lower() == ".wav":
        try:
            with path.open("rb") as source:
                info = _pcm_header(source)
            if info:
                return info
        except (OSError, EOFError, ValueError, OverflowError, wave.Error, struct.error):
            pass
    return probe(path)


def _pcm_header(source):
    # wave rounds non-byte depths up and ignores validBitsPerSample. Check those before trusting it.
    head = source.read(48)
    size = os.fstat(source.fileno()).st_size
    if head[:4] != b"RIFF" or head[8:16] != b"WAVEfmt " or int.from_bytes(head[4:8], "little") + 8 != size:
        return None
    length, code, channels, rate, byte_rate, align, depth = struct.unpack_from("<IHHIIHH", head, 16)
    if code == 0xfffe:
        if length != 40 or int.from_bytes(head[38:40], "little") != depth:
            return None
    elif code != 1 or length not in (16, 18):
        return None
    if (depth not in (16, 24) or channels not in (1, 2) or not rate
            or align != channels * (depth // 8) or byte_rate != rate * align):
        return None
    source.seek(0)
    with wave.open(source) as wav:
        frames = wav.getnframes()
        if not frames or source.tell() + frames * align != size:
            return None
    duration = str(frames / rate)
    audio = {"index": 0, "codec_name": f"pcm_s{depth}le", "sample_fmt": "s16" if depth == 16 else "s32",
             "bits_per_sample": depth, "channels": channels, "sample_rate": str(rate), "duration": duration}
    return {"video": None, "audio": audio, "format": {"format_name": "wav", "duration": duration}}


def probe(path, *, download=None, surround=False):
    r = subprocess.run(tools.command(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)]),
                       capture_output=True, text=True)
    data = json.loads(r.stdout or "{}")
    streams = data.get("streams", [])
    cover = lambda s: s.get("disposition", {}).get("attached_pic")  # noqa: E731
    tracks = [s for s in streams if s["codec_type"] == "audio"]
    audio = next((t for t in tracks if t.get("disposition", {}).get("default")), tracks[0]) if tracks else None
    if download and download != "gif" and len(tracks) > 1:
        audio = _soundtrack(tracks, audio_codecs(download), surround)
    return {
        "video": next((s for s in streams if s["codec_type"] == "video" and not cover(s)), None),
        "audio": audio,
        "format": data.get("format", {}),
        "cover": next((s for s in streams if s["codec_type"] == "video" and cover(s)), None),
        "tracks": len(tracks), "subtitles": sum(s["codec_type"] == "subtitle" for s in streams),
    }


LOSSLESS = ("flac", "alac", "wavpack", "ape", "tta", "truehd", "mlp", "wmalossless", "dts-hd ma")
SAME_CODEC = {"aac": "m4a", "opus": "opus", "mp3": "mp3"}  # the format that keeps a compressed source as it is
CLIPPED = 1.0  # dB over full scale. Less than that is rarely heard.


def _exact(codec):
    """Whether a codec holds whole-number samples exactly, so none of them can be above full scale."""
    return codec in LOSSLESS or bool(re.match(r"pcm_[su]\d", codec))


def _codec(a):
    return "dts-hd ma" if a.get("profile") == "DTS-HD MA" else a["codec_name"]


def quality(fmt_id, opts, a):
    """What to tell someone whose choice can't keep or add detail: a title, a few sentences and maybe a better choice.

    Returns None when there's nothing to say, which is usually."""
    f = FORMATS[fmt_id]
    if f["kind"] != "audio" or not a:
        return None
    codec, target = _codec(a), short_name(fmt_id)
    name = CODEC_NAMES.get(codec, codec)
    lossless_target = f["audio"] in ("pcm", "flac", "alac")

    def say(title, text, fmt=None, shown=None, **change):
        other = fmt or fmt_id  # it has choices of its own, so fill in any this one didn't have
        instead = {"format": other, "opts": {**opts, **clean(other, {**opts, **change})}, "name": shown or short_name(other)} \
            if fmt or change else None
        return {"title": title, "text": text, "instead": instead}

    if not (_exact(codec) or codec.startswith("pcm_f")):
        same = SAME_CODEC.get(codec) if a["channels"] <= 2 else None
        smaller = f" {short_name(same)} keeps the source as it is, in a much smaller file." if same else ""
        if lossless_target:
            edit = (f"{target} still suits a DAW: every one opens it, and saving your work doesn't compress the sound again."
                    if f["audio"] == "pcm" else "Saving your own edits in it doesn't compress the sound again.")
            return say(f"{target} can't add quality",
                       f"The source is {name}, so some detail is already gone. {edit}{smaller}",
                       same if same in ("m4a", "mp3") else None)  # Logic Pro can't open the third, Opus
        if codec == f["audio"]:
            return None
        keeps = f" {short_name(same)} keeps the source as it is." if same else ""
        return say("This loses a little detail",
                   f"The source is {name}. Saving it as {target} compresses it a second time.{keeps}", same)
    if not lossless_target:
        better, shown, change = ("wav", "32-bit float WAV", {"depth": "32f"}) if codec.startswith("pcm_f") else ("alac", None, {})
        return say(f"{target} leaves some detail out",
                   f"The source is lossless. {target} removes some detail to make a smaller file. "
                   f"{shown or short_name(better)} keeps it.", better, shown, **change)
    depth, wanted = 32 if codec.startswith("pcm_f") else bits(a), int(opts["depth"].rstrip("f"))
    if codec.startswith("pcm_f") and wanted < 32:
        return say("Peaks could be cut off",
                   f"The source is floating point. {wanted}-bit cuts off anything above 0 dB. A 32-bit float WAV keeps it.",
                   "wav", "32-bit float WAV", depth="32f")
    if wanted == 16 and depth > 16:
        return say("16-bit keeps less detail", f"The source is {depth}-bit. 24-bit keeps more of its quiet detail.",
                   shown=f"24-bit {target}", depth="24")
    if opts.get("rate") and opts["rate"] < int(a["sample_rate"]):
        source = f"{int(a['sample_rate']) / 1000:g} kHz"
        return say("A lower sample rate keeps less", f"The source is {source}. A lower rate leaves out its highest sounds.",
                   shown=f"{target} at {source}", rate=0)
    return None


def check_sound(src, a, pictures=()):
    """Decode a whole source. Returns whether part of it is damaged, and its highest peak in dB.
    Errors about the picture, named in `pictures` by codec, don't count.

    A copy never decodes the sound, and FFmpeg can drop a damaged piece of an Ogg file and still report success."""
    code, log = tools.run(["ffmpeg", "-hide_banner", "-nostdin", "-v", "level+info", "-err_detect", "crccheck", "-i", str(src),
                           "-map", f"0:{a['index']}", "-af",
                           "aformat=sample_fmts=flt,astats=measure_perchannel=none:measure_overall=Peak_level",
                           "-f", "null", "-"])
    peaks = [m[1] for x in log if (m := re.search(r"Peak level dB: (-?[\d.]+|-inf)", x))]
    if not peaks:  # nothing decoded, unless this FFmpeg can't run the check at all
        return bool(code) and not any("No such filter" in x for x in log), 0.0
    picture = tuple(f"[{name} @ " for name in pictures)
    damaged = bool(code) or any(
        re.match(r"(?:\[[^\]]*\] )*\[(?:error|fatal)\]", x) and not x.startswith(picture) for x in log)
    return damaged, float(peaks[-1])


def clips(fmt_id, opts, a, peak):
    """Whether saving in whole-number samples cuts the top off peaks. Decoded MP3, AAC and Opus often go above full scale."""
    f = FORMATS[fmt_id]
    whole = f["audio"] in ("flac", "alac") or f["audio"] == "pcm" and opts.get("depth") != "32f"
    downmix = a["channels"] > 2 and not opts.get("surround")  # mixing to stereo scales the level, so the peak doesn't apply
    return whole and not downmix and not _exact(_codec(a)) and peak > (0 if _codec(a).startswith("pcm_f") else CLIPPED)


def left_out(fmt_id, info):
    """A note about what one of the user's own files had that the new one doesn't, so its original is kept."""
    out = []
    if info.get("tracks", 0) > 1 and fmt_id != "gif":
        out.append(f"Only one of {info['tracks']} audio tracks was kept.")
    if info.get("subtitles") and FORMATS[fmt_id]["kind"] == "video" and fmt_id != "gif":
        out.append("The subtitles were left out.")
    return " ".join(out)


def _soundtrack(tracks, target, surround):
    """A single download can contain multiple encodings of the same soundtrack."""
    def role(track):
        flags, tags = track.get("disposition", {}), track.get("tags", {})
        return (tags.get("language"), tags.get("title"),
                *(flags.get(k, 0) for k in ("comment", "visual_impaired", "hearing_impaired", "descriptions")))

    def rank(track):
        codec = "dts-hd ma" if track.get("profile") == "DTS-HD MA" else track.get("codec_name")
        return audio_rank(codec, target=target, surround=surround, channels=track.get("channels"),
                          rate=int(track.get("sample_rate") or 0), depth=bits(track), bitrate=int(track.get("bit_rate") or 0))

    default = next((t for t in tracks if t.get("disposition", {}).get("default")), tracks[0])
    wanted = role(default)
    # A commentary is often an unmarked stereo track beside a surround film, so never go down in channels.
    return max((t for t in tracks if role(t) == wanted and t.get("channels", 0) >= default.get("channels", 0)), key=rank)


def _ratio(text):
    try:
        a, b = (text or "0/1").split("/")
        return float(a) / float(b)
    except (ValueError, ZeroDivisionError):
        return 0.0


def duration(info):
    for s in (info["format"], info["video"] or {}, info["audio"] or {}):
        try:
            return float(s["duration"])
        except (KeyError, ValueError):
            pass
    return 0.0


def bits(stream):
    """Bit depth of a PCM, FLAC or Apple Lossless stream."""
    return int(stream.get("bits_per_raw_sample") or 0) or int(stream.get("bits_per_sample") or 0)


def describe(info, image=False):
    """What a file really is, e.g. 'H.265 · 3840×2160 · 60 fps · 31.0 Mbps · AAC · 48 kHz · stereo'."""
    v, a, out = info["video"], info["audio"], []
    if v:
        out += [CODEC_NAMES.get(v["codec_name"], v["codec_name"]), f"{v['width']}×{v['height']}"]
        if not image:
            fps = _ratio(v.get("avg_frame_rate"))
            if fps:
                out.append(f"{fps:.2f}".rstrip("0").rstrip(".") + " fps")
            rate = int(v.get("bit_rate") or info["format"].get("bit_rate") or 0)
            if rate:
                out.append(f"{rate / 1e6:.1f} Mbps" if rate >= 1e6 else f"{round(rate / 1000)} kbps")
    if a and not image:
        name = a["codec_name"]
        if name.startswith("pcm_"):
            out.append("PCM 32-bit float" if name.startswith("pcm_f32") else f"PCM {bits(a)}-bit")
        else:
            lossless = name in ("flac", "alac")
            out.append(CODEC_NAMES.get(name, name) + (f" {bits(a)}-bit" if lossless else ""))
            rate = int(a.get("bit_rate") or (0 if v else info["format"].get("bit_rate")) or 0)
            if rate and not lossless:
                out.append(f"{round(rate / 1000)} kbps")
        out.append(f"{int(a['sample_rate']) / 1000:g} kHz")
        out.append(CHANNELS.get(a["channels"], f"{a['channels']} channels"))
    return " · ".join(out)


def constant_fps(v):
    """The frame rate if it's steady, so web timestamps rounded to 1 ms don't reach an editor as variable."""
    r, avg = _ratio(v.get("r_frame_rate")), _ratio(v.get("avg_frame_rate"))
    return v["r_frame_rate"] if 0 < r <= 240 and avg and abs(r - avg) / r < 0.01 else None


def _colour(v):
    args = []
    for key, flag in (("color_primaries", "-color_primaries"), ("color_transfer", "-color_trc"),
                      ("color_space", "-colorspace"), ("color_range", "-color_range")):
        if v.get(key) and v[key] not in ("unknown", "reserved"):
            args += [flag, v[key]]
    return args


def _needs_scaling(v, resolution):
    return bool(resolution) and min(v["width"], v["height"]) > resolution


def to_sdr(fmt_id, v):
    """H.264 is an SDR format here: few players show HDR H.264 correctly. Every other format keeps HDR."""
    return fmt_id in ("mp4-h264", "gif") and v.get("color_transfer") in ("smpte2084", "arib-std-b67")


def copies_video(fmt_id, v, resolution=0):
    """True if the source video already is what was asked for, so it can be kept bit for bit."""
    depth_ok = {"h264": ("yuv420p", "yuvj420p"), "hevc": ("yuv420p", "yuvj420p", "yuv420p10le"),
                "av1": ("yuv420p", "yuv420p10le"), "vp9": ("yuv420p", "yuv420p10le"),
                "prores": ("yuv422p10le",)}
    codec = FORMATS[fmt_id]["video"]
    return (v["codec_name"] == codec and v.get("pix_fmt") in depth_ok.get(codec, ())
            and (codec != "prores" or v.get("profile") == "Standard")
            and not _needs_scaling(v, resolution) and not to_sdr(fmt_id, v))


def _video_args(fmt_id, v, resolution, *, software=False):
    if copies_video(fmt_id, v, resolution):
        return ["-c:v", "copy"] + (["-tag:v", "hvc1"] if fmt_id == "mp4-h265" else [])
    deep = any(x in v.get("pix_fmt", "") for x in ("10", "12", "16"))
    args = {
        "mov-prores": ["-c:v", "prores_videotoolbox", "-allow_sw", "1", "-profile:v", "standard", "-pix_fmt", "p210le"],
        "mp4-h265": ["-c:v", "hevc_videotoolbox", "-allow_sw", "1", "-q:v", "85", "-profile:v", "main10" if deep else "main",
                     "-pix_fmt", "p010le" if deep else "nv12", "-tag:v", "hvc1"],
        "mp4-h264": (["-c:v", "libx264", "-crf", "16", "-preset", "fast", "-pix_fmt", "yuv420p"] if software
                     else ["-c:v", "h264_videotoolbox", "-allow_sw", "0", "-q:v", "75", "-pix_fmt", "nv12"]),
        "mp4-av1": ["-c:v", "libsvtav1", "-crf", "20", "-preset", "8", "-pix_fmt", "yuv420p10le" if deep else "yuv420p"],
        "webm": ["-c:v", "libvpx-vp9", "-crf", "24", "-b:v", "0", "-row-mt", "1", "-cpu-used", "3",
                 "-pix_fmt", "yuv420p10le" if deep else "yuv420p"],
    }[fmt_id]
    filters = _video_filters(fmt_id, v, resolution)
    if filters:
        args += ["-vf", ",".join(filters)]
    colour = _colour(dict.fromkeys(("color_primaries", "color_transfer", "color_space"), "bt709") if to_sdr(fmt_id, v) else v)
    fps = constant_fps(v)
    if _is_rgb(v) and not to_sdr(fmt_id, v):
        colour = _colour({"color_primaries": "bt709", "color_transfer": "bt709",
                          **{k: x for k, x in v.items() if k in ("color_primaries", "color_transfer") and x != "unknown"},
                          "color_space": "bt709", "color_range": "tv"})
    return args + (["-fps_mode", "cfr", "-r", fps] if fps else []) + colour


def _is_rgb(v):
    return v.get("pix_fmt", "").startswith(("rgb", "bgr", "gbr", "argb", "abgr", "0rgb", "0bgr", "pal8"))


def _video_filters(fmt_id, v, resolution):
    filters = []
    if fmt_id == "gif":
        # Discard surplus frames before scaling and tone mapping in both palette passes.
        rate = max(1, min(20, round(_ratio(v.get("avg_frame_rate")) or 20)))
        filters.append(f"fps={rate}")
    if _needs_scaling(v, resolution):  # by the short side, so a tall 1080p video is 1080 wide
        filters.append(f"scale='if(gt(iw,ih),-2,{resolution})':'if(gt(iw,ih),{resolution},-2)':flags=lanczos")
    elif v["width"] % 2 or v["height"] % 2:
        filters.append("crop=trunc(iw/2)*2:trunc(ih/2)*2")
    if to_sdr(fmt_id, v):  # tone-mapped by macOS, so it looks the same as Apple's own conversion
        filters.append("format=p010le,hwupload,scale_vt=color_matrix=bt709:color_primaries=bt709:"
                       "color_transfer=bt709,hwdownload,format=p010le,format=yuv420p")
    elif _is_rgb(v) and fmt_id != "gif":  # screen recordings and animations. The default matrix is for old TV.
        filters.append("scale=out_color_matrix=bt709:out_range=tv")
    return filters


def _audio_args(fmt_id, a, opts):
    f, depth, rate = FORMATS[fmt_id], opts.get("depth", "24"), opts.get("rate")
    codecs = audio_codecs(fmt_id)
    codec = codecs[0]
    downmix = a["channels"] > 2 and (not opts.get("surround") or codec == "mp3")
    if not downmix and a["codec_name"] in codecs and codec in ("aac", "opus", "mp3"):
        return ["-c:a", "copy"]
    unchanged = not downmix and (not rate or int(a["sample_rate"]) == rate)
    if unchanged and codec in ("flac", "alac") and codec == a["codec_name"] and str(bits(a)) == depth:
        return ["-c:a", "copy"]
    wide = a["channels"] > 2 and not downmix
    resample, chain = [], []
    if codec == "pcm":
        end = "be" if f["ext"] == "aiff" else "le"
        args = ["-c:a", {"16": "pcm_s16", "24": "pcm_s24", "32f": "pcm_f32"}[depth] + end]
        if unchanged and args[1] == a["codec_name"]:
            return ["-c:a", "copy"]
    elif codec == "alac":
        args = ["-c:a", "alac", "-sample_fmt", "s16p" if depth == "16" else "s32p", "-bits_per_raw_sample", depth]
        if wide and a.get("channel_layout") == "7.1":
            # Apple Lossless only has the 7.1 layout with extra front speakers. Rename two channels instead of mixing them.
            chain.append("channelmap=map=FL-FL|FR-FR|FC-FC|LFE-LFE|BL-BL|BR-BR|SL-FLC|SR-FRC:channel_layout=7.1(wide)")
    else:
        args = {"aac": ["-c:a", "aac_at", "-b:a", "640k" if wide else "320k"],
                "opus": ["-c:a", "libopus", "-b:a", "510k" if wide else "256k"],
                "mp3": ["-c:a", "libmp3lame", "-b:a", "320k"],
                "flac": ["-c:a", "flac", *(["-sample_fmt", "s16"] if depth == "16" else
                                           ["-sample_fmt", "s32", "-bits_per_raw_sample", "24"])]}[codec]
    if downmix:
        args += ["-ac", "2"]
    if codec == "aac" and wide and a["channels"] == 8:
        args[1] = "aac"  # Apple's encoder would drop the subwoofer
    if codec == "aac" and int(a["sample_rate"]) > 48000:  # the most Apple's AAC encoder takes
        rate = 44100 if int(a["sample_rate"]) % 44100 == 0 else 48000
    if rate and int(a["sample_rate"]) != rate:
        resample += [str(rate), "filter_size=128", "phase_shift=14", "cutoff=0.97"]
    if depth == "16" and codec in ("pcm", "flac", "alac") and (resample or a.get("sample_fmt") not in ("s16", "s16p")):
        resample += ["osf=s16", "dither_method=triangular"]
    if resample:
        chain.append("aresample=" + ":".join(resample))
    if codec == "opus" and wide:
        chain.append("aformat=channel_layouts=5.1|7.1|quad|5.0")
    return args + (["-af", ",".join(chain)] if chain else [])


def ffmpeg_args(fmt_id, src, dst, info, opts=None, tags=None, *, art=None, make_palette=False, software=False):
    """The ffmpeg command that turns a file into the chosen format. tags=None keeps the file's own tags. art is a JPG or PNG."""
    f, v, a, opts = FORMATS[fmt_id], info["video"], info["audio"], opts or {}
    cmd = ["ffmpeg", "-hide_banner", "-v", "error", "-nostdin", "-y", "-xerror", "-abort_on", "empty_output_stream"]
    if v and f["kind"] == "video" and to_sdr(fmt_id, v):
        cmd += ["-init_hw_device", "videotoolbox=vt"]
    cmd += ["-i", str(src)]

    if f["kind"] == "audio":
        if not a:
            raise MediaError("There's no sound in that. Choose a video format instead.")
        if art and f["ext"] in ("mp3", "m4a", "flac", "aiff"):
            cmd += ["-i", str(art), "-map", f"0:{a['index']}", "-map", "1:v", "-c:v", "copy", "-disposition:v", "attached_pic"]
        else:
            cmd += ["-map", f"0:{a['index']}", "-vn"]
    elif not v:
        raise MediaError("There's no video in that. Choose an audio format instead.")
    elif fmt_id == "gif":
        # A single split filter buffers the entire clip until the palette arrives at EOF.
        palette = dst.with_name("palette.png")
        filters = ",".join(_video_filters(fmt_id, v, opts.get("resolution")))
        if make_palette:
            return [*cmd, "-map", f"0:{v['index']}", "-vf", f"{filters},palettegen=stats_mode=diff",
                    "-frames:v", "1", "-update", "1", str(palette)]
        cmd += ["-i", str(palette), "-filter_complex",
                f"[0:{v['index']}]{filters}[clip];[clip][1:v]paletteuse=dither=sierra2_4a[gif]",
                "-map", "[gif]", "-c:v", "gif", "-loop", "0"]
    else:
        cmd += ["-map", f"0:{v['index']}", *(["-map", f"0:{a['index']}"] if a else []),
                *_video_args(fmt_id, v, opts.get("resolution"), software=software)]
    if a and fmt_id != "gif":
        cmd += _audio_args(fmt_id, a, opts)

    if tags is not None:
        cmd += ["-map_metadata", "-1"]
        for k, val in tags.items():
            if val:
                cmd += ["-metadata", f"{k}={val}"]
    elif a and info["format"].get("format_name") == "ogg" and fmt_id != "gif":
        cmd += ["-map_metadata", f"0:s:{a['index']}"]  # Ogg keeps the title and artist on the sound itself
    elif f["kind"] == "video" and (made := info["format"].get("tags", {}).get("creation_time")):
        cmd += ["-metadata", f"creation_time={made}"]
    if art and f["ext"] == "opus" and (picture := _ogg_picture(art)):
        cmd += ["-metadata", f"METADATA_BLOCK_PICTURE={picture}"]
    if f["ext"] in ("mp4", "mov", "m4a"):
        cmd += ["-movflags", "+faststart"]
    if f["ext"] == "wav":
        cmd += ["-rf64", "auto"]
    if f["ext"] == "aiff":
        cmd += ["-write_id3v2", "1"]
    return cmd + ["-progress", "pipe:1", "-nostats", str(dst)]


def check_space(fmt_id, info, folder, resolution=0):
    """Stop before a ProRes file fills the disk."""
    v = info["video"]
    if fmt_id != "mov-prores" or not v:
        return
    size = v["width"] * v["height"]
    if _needs_scaling(v, resolution):
        size *= (resolution / min(v["width"], v["height"])) ** 2
    need = size * _ratio(v.get("avg_frame_rate")) * PRORES_BITS_PER_PIXEL * duration(info) / 8
    free = shutil.disk_usage(folder).free
    if need * 1.1 > free:
        raise MediaError(f"This ProRes file needs about {need / 1e9:.0f} GB, and only {free / 1e9:.0f} GB is free.")


def _artwork(src, info, cover, folder):
    """A JPG or PNG to put inside an audio file: a download's own cover, or the one the user's file already has."""
    art = folder / "artwork.jpg"
    if cover:
        return art if image_cover(cover, art, 1000) else None
    found = info.get("cover")
    if not found or found["codec_name"] not in ("mjpeg", "png"):
        return None
    art = art.with_suffix(".png" if found["codec_name"] == "png" else ".jpg")
    code, _ = tools.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(src), "-map", f"0:{found['index']}",
                         "-c", "copy", "-frames:v", "1", "-update", "1", str(art)])
    return art if not code and art.exists() and art.stat().st_size else None


def _image_type(data):
    return "image/png" if data.startswith(b"\x89PNG") else "image/jpeg"


def _ogg_picture(art):
    """Ogg keeps a cover as text among its tags. macOS limits a command to 1 MB, so a very large one is left out."""
    data = art.read_bytes()
    if len(data) > 600_000:
        small = art.with_name("small.jpg")
        if not image_cover(art, small, 800) or len(data := small.read_bytes()) > 600_000:
            return None
    kind = _image_type(data).encode()
    head = struct.pack(">II", 3, len(kind)) + kind + struct.pack(">6I", 0, 0, 0, 0, 0, len(data))
    return base64.b64encode(head + data).decode()


def _tag_wav(path, tags, art, lyrics=""):
    """Add an ID3 tag to a WAV. macOS reads a WAV's usual text fields as Western European, which garbles everything else.

    ffmpeg can't write this one. The usual fields stay for programs that only know those."""
    def frame(name, body):
        return name + struct.pack(">IH", len(body), 0) + body

    def text(value):
        return unicodedata.normalize("NFC", value).encode("utf-16")  # with the byte order mark ID3 asks for

    tags, frames = {k.lower(): v for k, v in tags.items()}, b""
    for key, name in (("title", b"TIT2"), ("artist", b"TPE1"), ("album", b"TALB"), ("genre", b"TCON"), ("track", b"TRCK")):
        if tags.get(key):
            frames += frame(name, b"\1" + text(tags[key]))
    if re.match(r"\d{4}", tags.get("date", "")):
        frames += frame(b"TYER", b"\1" + text(tags["date"][:4]))
    if tags.get("comment"):
        frames += frame(b"COMM", b"\1eng" + text("") + b"\0\0" + text(tags["comment"]))
    if lyrics:
        frames += frame(b"USLT", b"\1eng" + text("") + b"\0\0" + text(lyrics))
    if art:
        data = art.read_bytes()
        frames += frame(b"APIC", b"\0" + _image_type(data).encode() + b"\0\3\0" + data)
    if not frames or len(frames) >= 1 << 28:
        return
    size = bytes(len(frames) >> shift & 127 for shift in (21, 14, 7, 0))
    body = b"ID3\3\0\0" + size + frames
    with path.open("r+b") as f:
        head, end = f.read(12), f.seek(0, os.SEEK_END)
        # A WAV over 4 GB keeps its size somewhere else, and has no room for more here.
        if head[:4] != b"RIFF" or head[8:] != b"WAVE" or end + len(body) + 10 >= 1 << 32:
            return
        f.write(b"\0" * (end % 2) + b"ID3 " + struct.pack("<I", len(body)) + body + b"\0" * (len(body) % 2))
        end = f.tell()
        f.seek(4)
        f.write(struct.pack("<I", end - 8))


def convert(fmt_id, src, dst, info, opts=None, tags=None, on_progress=lambda pct: None, cover=None):
    """Return the checked output probe. A successful process can still report a partial input."""
    total = duration(info)
    art = _artwork(src, info, cover, dst.parent) if FORMATS[fmt_id]["kind"] == "audio" else None

    def line(text):
        key, _, val = text.partition("=")
        if key == "out_time_us" and val.isdigit() and total:
            on_progress(min(99.0, int(val) / 1e4 / total))
        # Drop machine-readable progress from the error log, even on multi-hour conversions.
        if re.match(r"^\w+=", text):
            return False

    software = os.environ.get("ORIGO_H264_ENCODER") == "libx264"
    for first_pass in ([True, False] if fmt_id == "gif" else [False]):
        cmd = ffmpeg_args(fmt_id, src, dst, info, opts, tags, art=art, make_palette=first_pass, software=software)
        code, log = tools.run(cmd, line)
        if code and "h264_videotoolbox" in cmd and any("h264_videotoolbox" in x for x in log):
            # Unsupported dimensions or an unavailable hardware session. Only the temporary file is overwritten.
            tools.check()
            code, log = tools.run(ffmpeg_args(fmt_id, src, dst, info, opts, tags, software=True), line)
        if any("partial file" in x.lower() for x in log):
            raise MediaError("The source file is incomplete. Try again with a complete copy.")
        if code:
            raise MediaError("Couldn't convert that file. " + (log[-1][:200] if log else ""))
    tools.check()
    result = probe(dst)
    _check_result(fmt_id, info, result)
    if FORMATS[fmt_id]["kind"] == "audio":
        damaged, peak = check_sound(src, info["audio"], [s["codec_name"] for s in (info.get("video"), info.get("cover")) if s])
        result["damaged"], result["clipped"] = damaged, clips(fmt_id, opts or {}, info["audio"], peak)
    if FORMATS[fmt_id]["ext"] == "wav":
        # WAV's usual fields can't hold lyrics. Ogg keeps a file's own tags on the sound itself.
        given = tags if tags is not None else {**info["format"].get("tags", {}), **info["audio"].get("tags", {})}
        words = next((v for k, v in given.items() if k.lower().startswith("lyrics") and v), "")
        _tag_wav(dst, result["format"].get("tags", {}), art, words)
    return result


def _check_result(fmt_id, source, result):
    """Compare only mapped streams. Extracting a short soundtrack from a long film is valid."""
    expected = ["audio"] if FORMATS[fmt_id]["kind"] == "audio" else ["video"]
    if expected == ["video"] and source["audio"] and fmt_id != "gif":
        expected.append("audio")
    for kind in expected:
        if not result[kind]:
            raise MediaError(f"The conversion produced no readable {kind}.")
        before = float(source[kind].get("duration") or 0)
        after = float(result[kind].get("duration") or 0)
        if not before and (len(expected) == 2 or not (source["audio"] and source["video"])):
            # Container duration is only meaningful for the whole output.
            before, after = duration(source), duration(result)
        if not after:
            after = duration(result)
        # Allow encoder padding and frame rounding, especially for low frame-rate video.
        fps = _ratio(result[kind].get("avg_frame_rate"))
        tolerance = max(0.25, 2 / fps if fps else 0)
        if before and after and after + tolerance < before and not _estimated(source):
            raise MediaError(f"The converted {kind} ended early ({after:.2f} of {before:.2f} seconds).")


def _estimated(source):
    """Raw AAC, and MP3 without an index, don't say how long they are. ffprobe guesses, often by minutes."""
    path = source["format"].get("filename")
    if not path or source["format"].get("format_name") not in ("aac", "mp3"):
        return False
    r = subprocess.run(tools.command(["ffprobe", "-v", "warning", "-show_format", str(path)]), capture_output=True, text=True)
    return "Estimating duration" in r.stderr


def already(fmt_id, src, info, opts):
    """True if a file is exactly what was asked for, so converting it would only make a second copy."""
    f, v, a = FORMATS[fmt_id], info["video"], info["audio"]
    ext = {"jpeg": "jpg", "tif": "tiff", "aif": "aiff", "heif": "heic"}.get(src.suffix[1:].lower(), src.suffix[1:].lower())
    if ext != f["ext"]:
        return False
    if f["kind"] == "image":
        return fmt_id != "pdf-image" and v["codec_name"] == f["image"]
    if f["kind"] == "video" and (fmt_id == "gif" or not v or not copies_video(fmt_id, v, opts.get("resolution"))):
        return False
    if fmt_id == "mp4-h265" and v.get("codec_tag_string") == "hev1":
        return False  # Apple's players need the other tag. Changing it copies the video as it is.
    if not a:
        return f["kind"] == "video"
    if fmt_id == "mov-prores":
        return a["codec_name"] == "pcm_s24le" and (a["channels"] <= 2 or bool(opts.get("surround")))
    if f.get("audio") in ("pcm", "flac", "alac"):
        depth = "32f" if a["codec_name"].startswith("pcm_f32") else str(bits(a))
        same = a["codec_name"].startswith(f["audio"]) and depth == opts["depth"] and opts["rate"] in (0, int(a["sample_rate"]))
        return same and (a["channels"] <= 2 or bool(opts.get("surround")))
    return _audio_args(fmt_id, a, opts) == ["-c:a", "copy"]


IMAGE_CODECS = {"public.jpeg": "mjpeg", "public.png": "png", "public.tiff": "tiff", "org.webmproject.webp": "webp",
                "public.heic": "HEIC", "public.heif": "HEIC", "com.compuserve.gif": "gif", "com.microsoft.bmp": "bmp"}


def _image_property(path, read):
    with objc.autorelease_pool():
        src = Quartz.CGImageSourceCreateWithURL(NSURL.fileURLWithPath_(str(path)), None)
        return read(src) if src and Quartz.CGImageSourceGetCount(src) else None


def frames(path):
    """How many pages or frames an image has."""
    return _image_property(path, Quartz.CGImageSourceGetCount) or 1


def is_cmyk(path):
    """Print colours. ffmpeg ignores their profile, so macOS has to convert them."""
    if path.suffix.lower() not in (".jpg", ".jpeg", ".tif", ".tiff"):
        return False
    return _image_property(path, lambda src: (Quartz.CGImageSourceCopyPropertiesAtIndex(src, 0, None) or {}).get(
        "ColorModel")) == "CMYK"


def probe_image(path):
    """Read image headers in process. Keep ffprobe for types ImageIO doesn't recognise."""
    tools.check()
    with objc.autorelease_pool():
        src = Quartz.CGImageSourceCreateWithURL(NSURL.fileURLWithPath_(str(path)), None)
        codec = IMAGE_CODECS.get(Quartz.CGImageSourceGetType(src)) if src else None
        if codec and Quartz.CGImageSourceGetCount(src):
            props = Quartz.CGImageSourceCopyPropertiesAtIndex(src, 0, None)
            if props and props.get("PixelWidth") and props.get("PixelHeight"):
                v = {"codec_name": codec, "width": int(props["PixelWidth"]), "height": int(props["PixelHeight"]),
                     "orientation": int(props.get("Orientation", 1))}
                if codec == "png" and v["orientation"] == 1 and props.get("Depth") == 8 and props.get("ColorModel") == "RGB":
                    v["reusable_png"] = Quartz.CGImageSourceGetCount(src) == 1
                return {"video": v, "audio": None, "format": {}}
    return probe(path)


def image_cover(path, dst, size=320):
    """Read an embedded preview or downsample the first image without starting ffmpeg."""
    tools.check()
    with objc.autorelease_pool():
        src = Quartz.CGImageSourceCreateWithURL(NSURL.fileURLWithPath_(str(path)), None)
        if not src or not Quartz.CGImageSourceGetCount(src):
            return False
        options = {Quartz.kCGImageSourceCreateThumbnailFromImageIfAbsent: True,
                   Quartz.kCGImageSourceCreateThumbnailWithTransform: True, Quartz.kCGImageSourceThumbnailMaxPixelSize: size}
        image = Quartz.CGImageSourceCreateThumbnailAtIndex(src, 0, options)
        return bool(image) and write_jpeg(image, dst, 0.85)


def write_jpeg(image, dst, quality):
    out = Quartz.CGImageDestinationCreateWithURL(NSURL.fileURLWithPath_(str(dst)), "public.jpeg", 1, None)
    if not out:
        return False
    Quartz.CGImageDestinationAddImage(out, image, {Quartz.kCGImageDestinationLossyCompressionQuality: quality})
    return Quartz.CGImageDestinationFinalize(out)


def photo_jpeg(path, dst):
    """Encode upright, opaque RGB photos directly. False asks the caller to use the general converter."""
    if path.suffix.lower() not in (".png", ".heic", ".heif"):
        return False
    tools.check()
    with objc.autorelease_pool():
        src = Quartz.CGImageSourceCreateWithURL(NSURL.fileURLWithPath_(str(path)), None)
        if not src or not Quartz.CGImageSourceGetCount(src):
            return False
        kind = IMAGE_CODECS.get(Quartz.CGImageSourceGetType(src))
        props = Quartz.CGImageSourceCopyPropertiesAtIndex(src, 0, None)
        if (kind not in ("png", "HEIC") or not props or props.get("Orientation", 1) != 1
                or props.get("ColorModel") != "RGB" or props.get("Depth") != 8 or props.get("HasAlpha")):
            return False
        image = Quartz.CGImageSourceCreateImageAtIndex(src, 0, {Quartz.kCGImageSourceShouldCacheImmediately: True})
        if not image or Quartz.CGImageSourceGetStatusAtIndex(src, 0) != Quartz.kCGImageStatusComplete:
            raise MediaError("Couldn't read that image.")
        if Quartz.CGImageGetAlphaInfo(image) not in (
                Quartz.kCGImageAlphaNone, Quartz.kCGImageAlphaNoneSkipLast, Quartz.kCGImageAlphaNoneSkipFirst):
            return False
        if kind == "HEIC":
            # Force the same RGB conversion as a PNG intermediate, keeping the original colour space.
            w, h = Quartz.CGImageGetWidth(image), Quartz.CGImageGetHeight(image)
            space = Quartz.CGImageGetColorSpace(image)
            ctx = Quartz.CGBitmapContextCreate(None, w, h, 8, 0, space, Quartz.kCGImageAlphaNoneSkipLast)
            if not ctx:
                return False
            Quartz.CGContextDrawImage(ctx, ((0, 0), (w, h)), image)
            image = Quartz.CGBitmapContextCreateImage(ctx)
        tools.check()
        return bool(image) and write_jpeg(image, dst, 1.0)


def to_png(src, dst, flatten=False, temporary=False):
    """Save an image as PNG, with its colour profile kept and any rotation applied.

    A temporary PNG is left uncompressed: it's read once and deleted, and compressing it took most of the time.
    """
    white = ["-filter_complex", "[0:v]format=rgba,split[a][b];[a]drawbox=c=white:t=fill:replace=1[w];"
             "[w][b]overlay=format=rgb,format=rgb24"] if flatten else []
    code, log = tools.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(src), *white,
                           *(["-compression_level", "0"] if temporary else []), "-frames:v", "1", "-update", "1", str(dst)])
    if code:
        raise MediaError("Couldn't read that image. " + (log[-1][:200] if log else ""))


SRGB = "/System/Library/ColorSync/Profiles/sRGB Profile.icc"


def apple_image(src, dst, kind, rgb=False):
    """Convert an image with macOS's own tool, which keeps colour profiles that ffmpeg drops."""
    best = {"jpeg": ["-s", "formatOptions", "100"], "heic": ["-s", "formatOptions", "90"],
            "tiff": ["-s", "formatOptions", "lzw"]}.get(kind, [])
    match = ["--matchTo", SRGB] if rgb else []
    code, _ = tools.run(["sips", *match, "-s", "format", kind, *best, str(src), "--out", str(dst)])
    if code or not dst.is_file():
        raise MediaError("Couldn't read that image.")


def convert_image(fmt_id, src, dst, *, reuse_png=False):
    if fmt_id == "png":
        return to_png(src, dst)
    # cwebp reads upright 8-bit PNGs directly, including the alpha channel and ICC profile.
    flat = src if fmt_id == "webp" and reuse_png else dst.with_name(dst.stem + "-flat.png")
    if flat != src:
        to_png(src, flat, flatten=fmt_id in ("jpg", "pdf-image"), temporary=True)
    if fmt_id == "webp":
        code, _ = tools.run(["cwebp", "-quiet", "-mt", "-q", "90", "-metadata", "icc", str(flat), "-o", str(dst)])
        if code:
            raise MediaError("Couldn't save that as WebP. The largest a WebP can be is 16,383 pixels across.")
    else:
        apple_image(flat, dst, {"jpg": "jpeg", "pdf-image": "pdf"}.get(fmt_id, fmt_id))
    if flat != src:
        flat.unlink()


def make_cover(src, dst):
    """Save a JPG of at most 320 px from an image, or from the first frame of a video."""
    code, _ = tools.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(src), "-map", "0:v:0", "-frames:v", "1",
                         "-update", "1", "-vf", "scale='min(320,iw)':-2", "-q:v", "4", "-pix_fmt", "yuvj420p", str(dst)])
    return code == 0
