"""Offline tests. They make their own media and serve it locally, so no site is contacted.

Run:  python3 -m unittest discover tests
"""
import contextlib
import functools
import http.client
import http.server
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import zipfile
from concurrent.futures import ThreadPoolExecutor
from email.message import Message
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import Quartz
from Foundation import NSURL

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app  # noqa: E402
from origo import archive, docs, fetch, jobs, lyrics, media, tools, update  # noqa: E402
from origo.formats import FORMATS, clean, selection  # noqa: E402

if built := os.environ.get("ORIGO_TEST_APP"):  # try a finished standalone app's helpers instead of the ones on PATH
    tools.APP = Path(built).resolve() / "Contents"

lyrics.DATABASE = "http://127.0.0.1:9/"  # nothing listens there, so no test can reach the real database
# Made up for these tests. Three verses of short lines.
VERSES = "\n\n".join("\n".join(f"{word} lantern number {n}" for n in range(5)) for word in ("Paper", "Copper", "Marble"))


def ff(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)


def audio_packets(path, track="0:a:0"):
    return subprocess.check_output(["ffmpeg", "-v", "error", "-i", path, "-map", track, "-c", "copy", "-f", "data", "-"])


class Quiet(http.server.SimpleHTTPRequestHandler):
    """A local web server that, like real ones, can send the rest of a file from a given byte."""
    ranges = []

    def log_message(self, *a):
        pass

    def copyfile(self, source, outputfile):
        # Cancellation deliberately closes the connection mid-transfer.
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            super().copyfile(source, outputfile)

    def send_head(self):
        start = re.fullmatch(r"bytes=(\d+)-", self.headers.get("Range", ""))
        path = Path(self.translate_path(self.path))
        if not start or not path.is_file():
            return super().send_head()
        start, size = int(start[1]), path.stat().st_size
        Quiet.ranges.append((path.name, start))
        f = open(path, "rb")  # noqa: SIM115 - the server closes it
        f.seek(start)
        self.send_response(206)
        self.send_header("Content-Type", self.guess_type(str(path)))
        self.send_header("Content-Range", f"bytes {start}-{size - 1}/{size}")
        self.send_header("Content-Length", str(size - start))
        self.end_headers()
        return f


def scramble(path, length=600):
    """Overwrite a stretch in the middle of a file, as a bad copy or a bad download would."""
    data = bytearray(path.read_bytes())
    at = len(data) // 2
    data[at:at + length] = bytes(i * 37 % 251 for i in range(length))
    path.write_bytes(data)


@contextlib.contextmanager
def sound_checks():
    """Collect the exit code and complaints from each decode that looks for damage."""
    run, seen = tools.run, []

    def spy(cmd, *args):
        code, log = run(cmd, *args)
        if any("astats" in str(x) for x in cmd):
            seen.append((code, [x for x in log if re.search(r"\[(warning|error|fatal)\]", x)]))
        return code, log

    with unittest.mock.patch.object(tools, "run", spy):
        yield seen


def tearDownModule():
    jobs.shut_down()


class Offline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        cls.web = Path(cls.dir.name) / "web"
        cls.web.mkdir()
        w = cls.web
        video = ["-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=2"]
        ff(*video, "-f", "lavfi", "-i", "sine=440:r=48000:d=2", "-ac", "2", "-c:v", "libx264", "-c:a", "aac", str(w / "clip.mp4"))
        ff(*video, "-f", "lavfi", "-i", "anullsrc=cl=5.1:r=48000:d=2", "-t", "2", "-c:v", "libx264", "-c:a", "aac", str(w / "surround.mp4"))
        ff(*video, "-c:v", "libx264", str(w / "silent.mp4"))
        ff("-f", "lavfi", "-i", "color=red@0.5:s=64x48,format=rgba", "-frames:v", "1", str(w / "clear.png"))
        ff("-f", "lavfi", "-i", "testsrc2=s=64x48", "-frames:v", "1", str(w / "photo.jpg"))
        (w / "page.html").write_text("<p>nothing here</p>")
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(w)))
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}/"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.dir.cleanup()

    def setUp(self):
        self.out = Path(tempfile.mkdtemp(dir=self.dir.name))

    def grab(self, name, fmt, everything=False, local=False, **opts):
        source = self.web / name if local else self.base + name
        jid = jobs.submit(source, fmt, str(self.out), clean(fmt, opts), everything)
        for _ in range(600):
            job = jobs.public_jobs()[jid]
            if job["status"] in ("done", "error"):
                left = [p.name for p in self.out.iterdir() if p.name.startswith(".origo-")]
                self.assertEqual([n for n in left if job["status"] == "done" or not n.startswith(".origo-part-")], [])
                return job
            time.sleep(0.1)
        self.fail("timed out")

    def saved(self, name, fmt, **opts):
        job = self.grab(name, fmt, **opts)
        self.assertEqual(job["status"], "done", job["error"])
        return self.out / job["files"][0]["name"]

    def test_every_format_from_links_and_files(self):
        for local in (False, True):
            for fmt, f in FORMATS.items():
                if f["kind"] not in ("video", "audio") or fmt == "gif" or (local and fmt == "mp4-h264"):
                    continue  # these have tests of their own
                with self.subTest(fmt, local=local):
                    info = media.probe(self.saved("clip.mp4", fmt, local=local))
                    codec = info["video"]["codec_name"] if f["kind"] == "video" else info["audio"]["codec_name"]
                    self.assertEqual(codec, {"wav": "pcm_s24le", "aiff": "pcm_s24be"}.get(fmt) or f.get("video") or f["audio"])
                    self.assertEqual((info["audio"]["channels"], info["audio"]["sample_rate"]), (2, "48000"))
                    self.assertAlmostEqual(media.duration(info), 2, delta=0.15)
                    if f["kind"] == "audio":
                        self.assertIsNone(info["video"])
                    if fmt == "mov-prores":
                        self.assertEqual((info["video"]["profile"], info["audio"]["codec_name"]), ("Standard", "pcm_s24le"))

    def test_bit_depth(self):
        for fmt, depth, codec in (("wav", "16", "pcm_s16le"), ("wav", "32f", "pcm_f32le"), ("aiff", "16", "pcm_s16be")):
            self.assertEqual(media.probe(self.saved("clip.mp4", fmt, depth=depth))["audio"]["codec_name"], codec)
        for depth in (16, 24):
            self.assertEqual(media.bits(media.probe(self.saved("clip.mp4", "flac", depth=str(depth)))["audio"]), depth)

    def test_pcm_input_probe_checks_size_and_valid_bits(self):
        for depth in (16, 24):
            src = self.out / f"short-{depth}.wav"
            ff("-f", "lavfi", "-i", "sine=r=48000:d=1", "-ac", "2", "-c:a", f"pcm_s{depth}le", str(src))
            reference = media.probe(src)
            with unittest.mock.patch.object(media, "probe", wraps=media.probe) as slow:
                info = media.probe_input(src)
                slow.assert_not_called()
                self.assertEqual(media.describe(info), media.describe(reference))
                self.assertEqual(media.duration(info), 1)
                data = bytearray(src.read_bytes())
                if depth == 24:
                    data[38] = 20  # 20 valid bits in a 24-bit container
                else:
                    del data[-20:]
                src.write_bytes(data)
                media.probe_input(src)
                slow.assert_called_once_with(src)

    def test_h264_hardware_failure_retries_with_x264(self):
        src, dst = self.web / "clip.mp4", self.out / "fallback.mp4"
        info = media.probe(src)
        info["video"]["codec_name"] = "vp9"  # force an encode
        run = tools.run

        def encode(cmd, line):
            if "h264_videotoolbox" in cmd:
                return 1, ["[h264_videotoolbox] cannot create compression session"]
            return run(cmd, line)

        with unittest.mock.patch.dict("os.environ", ORIGO_H264_ENCODER=""), unittest.mock.patch.object(tools, "run", side_effect=encode) as calls:
            output = media.convert("mp4-h264", src, dst, info)
        self.assertEqual(output["video"]["codec_name"], "h264")
        self.assertEqual([c.args[0][c.args[0].index("-c:v") + 1] for c in calls.call_args_list], ["h264_videotoolbox", "libx264"])

    def test_resolution(self):
        ff("-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=30:d=1", "-c:v", "libx264", str(self.web / "wide.mp4"))
        ff("-f", "lavfi", "-i", "testsrc2=s=1080x1920:r=30:d=1", "-c:v", "libx264", str(self.web / "tall.mp4"))
        for fmt in ("mp4-h265", "mp4-h264", "mp4-av1", "mov-prores"):
            for name, size in (("wide.mp4", (1280, 720)), ("tall.mp4", (720, 1280))):
                with self.subTest(fmt, name=name):
                    v = media.probe(self.saved(name, fmt, local=True, resolution=720))["video"]
                    self.assertEqual((v["width"], v["height"]), size)
        job = self.grab("clip.mp4", "mp4-h264", resolution=1080)
        self.assertIn("closest size without enlarging is 180p", job["note"])
        self.assertIn("320×180", job["files"][0]["specs"])

    def test_choices_are_checked(self):
        self.assertEqual(clean("wav", {"depth": "99", "rate": "x", "resolution": 720}), {"depth": "24", "rate": 0, "surround": False})
        self.assertEqual(clean("aiff", {"depth": "32f"})["depth"], "24")
        self.assertEqual(clean("mp4-h264", {"resolution": 1080, "depth": "16"}), {"resolution": 1080, "surround": False})

    def test_files_keep_their_tags_and_stay_put(self):
        src = self.web / "song.wav"
        ff("-f", "lavfi", "-i", "sine=440:r=96000:d=1", "-ac", "2", "-c:a", "pcm_s24le", "-metadata", "artist=Someone", str(src))
        before = src.read_bytes()
        for fmt in ("flac", "alac", "mp3", "m4a", "opus", "aiff"):
            with self.subTest(fmt):
                info = media.probe(self.saved("song.wav", fmt, local=True))
                tags = {k.lower(): v for s in (info["format"], info["audio"]) for k, v in s.get("tags", {}).items()}
                self.assertEqual(tags.get("artist"), "Someone")
                if fmt in ("flac", "alac", "aiff"):
                    self.assertEqual(info["audio"]["sample_rate"], "96000")
        self.assertEqual(src.read_bytes(), before)

    def test_wrong_kind_of_file_explains_itself(self):
        self.assertIn("Choose Image", self.grab("photo.jpg", "wav", local=True)["error"])
        self.assertIn("isn't an image", self.grab("clip.mp4", "png", local=True)["error"])
        (self.web / "broken.mp4").write_text("not a video")
        self.assertIn("can't read", self.grab("broken.mp4", "wav", local=True)["error"])
        self.assertIn("moved or deleted", self.grab("gone.mp4", "wav", local=True)["error"])

    def test_photos(self):
        sips = lambda *a: subprocess.run(["sips", *map(str, a)], capture_output=True, text=True, check=True).stdout  # noqa: E731
        p3 = "/System/Library/ColorSync/Profiles/Display P3.icc"
        ff("-f", "lavfi", "-i", "testsrc2=s=2016x1512", "-frames:v", "1", str(self.web / "big.png"))
        sips("--matchTo", p3, "-s", "format", "heic", self.web / "big.png", "--out", self.web / "phone.heic")
        for fmt in ("png", "jpg"):
            with self.subTest(fmt):
                job = self.grab("phone.heic", fmt, local=True)
                self.assertEqual(job["status"], "done", job["error"])
                self.assertIn("2016×1512", job["files"][0]["specs"])  # not one 512 px tile
                self.assertIn("Display P3", sips("-g", "profile", self.out / job["files"][0]["name"]))
        jpg = (self.web / "photo.jpg").read_bytes()  # 64x48, then marked as turned on its side
        exif = b"Exif\0\0II*\0\x08\0\0\0\x01\0\x12\x01\x03\0\x01\0\0\0\x06\0\0\0\0\0\0\0"
        (self.web / "turned.jpg").write_bytes(jpg[:2] + b"\xff\xe1" + (len(exif) + 2).to_bytes(2, "big") + exif + jpg[2:])
        v = media.probe(self.saved("turned.jpg", "png", local=True))["video"]
        self.assertEqual((v["width"], v["height"]), (48, 64))

    def test_heic_reuses_only_upright_png(self):
        source = Quartz.CGImageSourceCreateWithURL(NSURL.fileURLWithPath_(str(self.web / "photo.jpg")), None)
        for orientation, size in ((1, (64, 48)), (6, (48, 64))):
            src = self.out / f"turned-{orientation}.heic"
            dst = Quartz.CGImageDestinationCreateWithURL(NSURL.fileURLWithPath_(str(src)), "public.heic", 1, None)
            Quartz.CGImageDestinationAddImageFromSource(dst, source, 0, {Quartz.kCGImagePropertyOrientation: orientation})
            self.assertTrue(Quartz.CGImageDestinationFinalize(dst))
            with unittest.mock.patch.object(media, "to_png", wraps=media.to_png) as encode:
                job, (out,) = self.make(src, "png")
            self.assertEqual(encode.call_count, int(orientation != 1))
            self.assertIn("HEIC", job["files"][0]["source"])
            v = media.probe(out)["video"]
            self.assertEqual((v["width"], v["height"]), size)

    def test_native_jpeg_matches_rgb_conversion_and_skips_alpha(self):
        png, heic = self.out / "plain.png", self.out / "plain.heic"
        ff("-f", "lavfi", "-i", "testsrc2=s=640x320", "-frames:v", "1", str(png))
        media.apple_image(png, heic, "heic")
        self.assertFalse(media.photo_jpeg(self.web / "clear.png", self.out / "alpha.jpg"))

        def pixels(path):
            return subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(path), "-pix_fmt", "rgb24", "-f", "md5", "-"])

        for src in (png, heic):
            with self.subTest(src=src):
                expected = self.out / "reference.jpg"
                media.convert_image("jpg", jobs.readable(src, self.out, 0), expected)
                with unittest.mock.patch.object(media, "convert_image", side_effect=AssertionError("unexpected fallback")):
                    job, files = self.make(src, "jpg")
                self.assertEqual(job["status"], "done", job["error"])
                self.assertEqual(pixels(files[0]), pixels(expected))

    def test_gif_becomes_video(self):
        ff("-f", "lavfi", "-i", "testsrc2=s=101x75:r=10:d=1", str(self.web / "loop.gif"))
        v = media.probe(self.saved("loop.gif", "mp4-h264", local=True))["video"]
        self.assertEqual((v["width"], v["height"], v["pix_fmt"]), (100, 74, "yuv420p"))

    def test_copied_video_is_bit_identical(self):
        md5 = lambda p: subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-map", "0:v", "-c", "copy",  # noqa: E731
                                        "-bsf:v", "h264_mp4toannexb", "-f", "md5", "-"], capture_output=True, text=True).stdout
        out = md5(self.saved("clip.mp4", "mp4-h264"))
        self.assertTrue(out.startswith("MD5="))
        self.assertEqual(out, md5(self.web / "clip.mp4"))

    def test_matching_lossless_streams_are_copied_only_when_compatible(self):
        for fmt, codec in (("flac", "flac"), ("alac", "alac"), ("wav", "pcm_s16le"), ("aiff", "pcm_s16be")):
            with self.subTest(fmt):
                track = {"codec_name": codec, "bits_per_sample": 16, "sample_fmt": "s16",
                         "sample_rate": "48000", "channels": 2}
                opts = {"depth": "16", "rate": 0}
                self.assertEqual(media._audio_args(fmt, track, opts), ["-c:a", "copy"])
                for change in ({"rate": 44100}, {"depth": "24"}):
                    self.assertNotIn("copy", media._audio_args(fmt, track, {**opts, **change}))
                self.assertNotIn("copy", media._audio_args(fmt, {**track, "channels": 6}, opts))
        src = self.web / "audio.mka"
        ff("-f", "lavfi", "-i", "sine=r=48000:d=2", "-c:a", "flac", src)
        dst = self.saved("audio.mka", "flac", local=True, depth="16")
        def samples(path):
            return subprocess.check_output(["ffmpeg", "-v", "error", "-i", path, "-f", "s16le", "-"])
        self.assertEqual(samples(src), samples(dst))

    def test_stereo_by_default_and_surround_on_request(self):
        self.assertEqual(media.probe(self.saved("surround.mp4", "wav"))["audio"]["channels"], 2)
        self.assertEqual(media.probe(self.saved("surround.mp4", "wav", surround=True))["audio"]["channels"], 6)
        self.assertEqual(media.probe(self.saved("surround.mp4", "mp3", surround=True))["audio"]["channels"], 2)

    def test_download_uses_lossless_track_in_same_language(self):
        src = self.web / "tracks.mkv"
        ff("-i", self.web / "clip.mp4", "-f", "lavfi", "-i", "sine=750:r=48000:d=2",
           "-map", "0", "-map", "1:a", "-c", "copy", "-c:a:1", "flac", "-ac:a:1", "2", "-metadata:s:a:0", "language=eng",
           "-metadata:s:a:1", "language=eng", "-disposition:a:0", "default", src)
        self.assertEqual(media.probe(src)["audio"]["codec_name"], "aac")  # local files keep their existing behavior
        self.assertEqual(media.probe(src, download="m4a")["audio"]["codec_name"], "flac")
        out = self.saved(src.name, "flac", depth="16")

        self.assertEqual(audio_packets(src, "0:a:1"), audio_packets(out))
        for option in (("-metadata:s:a:1", "language=fra"), ("-disposition:a:1", "comment"),
                       ("-metadata:s:a:1", "title=Commentary")):
            changed = self.out / "different.mkv"
            ff("-i", src, "-map", "0", "-c", "copy", *option, changed)
            self.assertEqual(media.probe(changed, download="flac")["audio"]["codec_name"], "aac")

    def test_an_unmarked_stereo_track_never_replaces_surround(self):
        film = {"index": 1, "codec_name": "ac3", "channels": 6, "disposition": {"default": 1}, "tags": {"language": "eng"}}
        other = {"index": 2, "codec_name": "flac", "channels": 2, "disposition": {}, "tags": {"language": "eng"}}
        self.assertIs(media._soundtrack([film, other], ("aac",), False), film)
        self.assertEqual(media._soundtrack([film, {**other, "channels": 6}], ("aac",), False)["index"], 2)

    def test_anything_left_out_keeps_the_original(self):
        import Quartz
        from Foundation import NSURL
        source = Quartz.CGImageSourceCreateWithURL(NSURL.fileURLWithPath_(str(self.web / "photo.jpg")), None)
        image, tiff = Quartz.CGImageSourceCreateImageAtIndex(source, 0, None), self.web / "scan.tiff"
        out = Quartz.CGImageDestinationCreateWithURL(NSURL.fileURLWithPath_(str(tiff)), "public.tiff", 3, None)
        for _ in range(3):
            Quartz.CGImageDestinationAddImage(out, image, None)
        self.assertTrue(Quartz.CGImageDestinationFinalize(out))
        two = self.web / "two.mkv"
        ff("-i", self.web / "clip.mp4", "-f", "lavfi", "-i", "sine=750:r=48000:d=2", "-map", "0", "-map", "1:a", "-c", "copy",
           "-c:a:1", "flac", "-disposition:a:0", "0", "-disposition:a:1", "default", two)
        self.assertEqual(media.probe(two)["audio"]["codec_name"], "flac")
        page = self.web / "page-with-picture.html"
        page.write_text("<p>Hi</p><img src=x.png>")
        with unittest.mock.patch.object(jobs, "move_to_trash") as gone:
            for src, fmt, note in ((tiff, "png", "first of 3 pages"), (tiff, "pdf-image", "first of 3 pages"),
                                   (two, "mp4-h264", "one of 2 audio tracks"), (page, "txt", "pictures were left out")):
                with self.subTest(fmt):
                    job = self.make(src, fmt, trash=True)[0]
                    self.assertIn(note, job["note"], job["error"])
                    self.assertIn("The original was kept.", job["note"])
        gone.assert_not_called()

    def test_files_that_only_estimate_their_length_convert(self):
        for name, codec in (("quiet.mp3", ("libmp3lame", "-q:a", "2", "-write_xing", "0")), ("quiet.aac", ("aac", "-b:a", "192k"))):
            src = self.web / name
            ff("-f", "lavfi", "-i", "anullsrc=r=44100:d=15", "-f", "lavfi", "-i", "anoisesrc=r=44100:d=5",
               "-filter_complex", "[0][1]concat=v=0:a=1", "-c:a", *codec, src)
            with self.subTest(name):
                job, files = self.make(src, "wav")
                self.assertEqual(job["status"], "done", job["error"])
                self.assertAlmostEqual(media.duration(media.probe(files[0])), 20, delta=.3)

    def test_rgb_video_keeps_its_colours(self):
        src = self.web / "screen.mov"
        ff("-f", "lavfi", "-i", "color=0x20C040:s=1280x720:r=10:d=1,format=rgb24", "-c:v", "png", src)
        for fmt in ("mp4-h264", "mp4-h265", "mov-prores", "mp4-av1", "webm"):
            with self.subTest(fmt):
                job, files = self.make(src, fmt)
                self.assertEqual(job["status"], "done", job["error"])
                out = files[0]
                self.assertEqual(media.probe(out)["video"]["color_space"], "bt709")
                pixel = subprocess.check_output(["ffmpeg", "-v", "error", "-i", out, "-frames:v", "1", "-vf",
                                                 "scale=2:2:in_color_matrix=bt709", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])[:3]
                self.assertTrue(all(abs(a - b) <= 6 for a, b in zip(pixel, (32, 192, 64), strict=True)), tuple(pixel))

    def test_hdr_rgb_video_is_labelled_as_what_it_becomes(self):
        v = {"width": 1280, "height": 720, "pix_fmt": "gbrp10le", "codec_name": "ffv1", "color_transfer": "smpte2084",
             "color_primaries": "bt2020", "color_space": "gbr"}
        value = lambda args, flag: args[args.index(flag) + 1]  # noqa: E731
        for fmt, curve, primaries in (("mp4-h264", "bt709", "bt709"), ("mp4-h265", "smpte2084", "bt2020")):
            args = media._video_args(fmt, v, 0)
            self.assertEqual((value(args, "-color_trc"), value(args, "-color_primaries"), value(args, "-colorspace")),
                             (curve, primaries, "bt709"))

    def test_seven_point_one_keeps_every_channel(self):
        src = self.web / "wide.wav"
        tones = "|".join(f"0.2*sin({200 + 100 * n if n != 3 else 60}*2*PI*t)" for n in range(8))
        ff("-f", "lavfi", "-i", f"aevalsrc='{tones}':c=7.1:s=48000:d=1", "-c:a", "pcm_s24le", src)
        for fmt in ("alac", "m4a", "flac", "opus"):
            with self.subTest(fmt):
                job, files = self.make(src, fmt, surround=True)
                self.assertEqual(job["status"], "done", job["error"])
                raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", files[0], "-f", "f32le", "-"])
                self.assertEqual(media.probe(files[0])["audio"]["channels"], 8)
                import array
                samples = array.array("f", raw)
                levels = [max(map(abs, samples[c::8])) for c in range(8)]
                self.assertTrue(all(.12 < x < .3 for x in levels), levels)

    def test_local_files_keep_tags_dates_and_covers(self):
        opus, song, film = self.web / "tagged.opus", self.web / "tagged.flac", self.web / "dated.mov"
        ff("-f", "lavfi", "-i", "sine=d=1", "-c:a", "libopus", "-metadata", "title=Tune", "-metadata", "artist=Someone", opus)
        ff("-f", "lavfi", "-i", "sine=d=1", "-i", self.web / "photo.jpg", "-map", "0", "-map", "1", "-c:a", "flac", "-c:v", "copy",
           "-disposition:v", "attached_pic", "-metadata", "title=Tune", song)
        ff("-i", self.web / "clip.mp4", "-c", "copy", "-metadata", "creation_time=2020-05-06T07:08:09Z", film)
        tags = lambda made: media.probe(made[1][0])  # noqa: E731
        for fmt in ("mp3", "m4a", "flac"):
            with self.subTest(fmt):
                found = {k.lower(): v for k, v in tags(self.make(opus, fmt))["format"]["tags"].items()}
                self.assertEqual((found["title"], found["artist"]), ("Tune", "Someone"))
                if fmt != "flac":
                    self.assertTrue(tags(self.make(song, fmt))["cover"])
        self.assertIn("2020-05-06", tags(self.make(film, "mp4-h264"))["format"]["tags"]["creation_time"])

    def test_wav_text_and_cover_survive_on_macos(self):
        # Korean in pieces, as some sites send it, and a flag made of two emoji.
        title, artist = "\u1112\u1161\u11ab\u1100\u1173\u11af", "Test \U0001f1f0\U0001f1f7"
        src, cover, out = self.web / "plain.flac", self.web / "photo.jpg", self.out / "out.wav"
        ff("-f", "lavfi", "-i", "sine=d=1", src)
        tags, _ = jobs._metadata({"title": title, "uploader": artist, "upload_date": "20200102"}, "https://example.com/a", "wav")
        self.assertEqual(tags["title"], "\ud55c\uae00")
        tools.begin()
        media.convert("wav", src, out, media.probe(src), clean("wav", {}), tags, cover=cover)
        data = out.read_bytes()
        self.assertEqual(int.from_bytes(data[4:8], "little"), len(data) - 8)
        chunks, at = {}, 12
        while at < len(data):
            size = int.from_bytes(data[at + 4:at + 8], "little")
            chunks[data[at:at + 4]] = data[at + 8:at + 8 + size]
            at += 8 + size + size % 2
        self.assertEqual(at, len(data))
        self.assertIn(b"TIT2", chunks[b"ID3 "])
        self.assertIn("\ud55c\uae00".encode("utf-16"), chunks[b"ID3 "])
        self.assertIn(artist.encode("utf-16"), chunks[b"ID3 "])
        again = media.probe(out)
        self.assertEqual(again["cover"]["codec_name"], "mjpeg")
        self.assertAlmostEqual(media.duration(again), 1, places=2)
        # A file of your own is fixed the same way, and its samples stay the same.
        kept = self.make(out, "wav", depth="16")[1][0]
        self.assertIn("\ud55c\uae00".encode("utf-16"), kept.read_bytes())
        self.assertTrue(media.probe(kept)["cover"])

    def test_downloaded_audio_has_its_artist_and_cover(self):
        src = self.web / "plain2.flac"
        ff("-f", "lavfi", "-i", "sine=d=1", src)
        tools.begin()
        for fmt in (k for k, f in FORMATS.items() if f["kind"] == "audio"):
            with self.subTest(fmt):
                out = self.out / f"{fmt}.{FORMATS[fmt]['ext']}"
                media.convert(fmt, src, out, media.probe(src), clean(fmt, {}), {"title": "Tune", "artist": "Someone"},
                              cover=self.web / "photo.jpg")
                info = media.probe(out)
                found = {k.lower(): v for k, v in {**info["audio"].get("tags", {}), **info["format"].get("tags", {})}.items()}
                self.assertEqual((found["title"], found["artist"]), ("Tune", "Someone"))
                self.assertTrue(info["cover"])
                self.assertAlmostEqual(media.duration(info), 1, delta=0.1)

    def test_quality_advice_only_when_another_choice_is_better(self):
        aac = {"codec_name": "aac", "channels": 2, "sample_rate": "44100"}
        pcm = {"codec_name": "pcm_s24le", "bits_per_sample": 24, "channels": 2, "sample_rate": "96000"}
        said = lambda fmt, a, **o: media.quality(fmt, clean(fmt, o), a)  # noqa: E731
        for note, title, words, instead in (
                (said("wav", aac), "WAV can't add quality", "M4A (AAC) keeps the source", ("m4a", {})),
                (said("wav", {**aac, "codec_name": "opus"}), "WAV can't add quality", "Opus keeps the source", None),
                (said("mp3", aac), "This loses a little detail", "a second time", ("m4a", {})),
                (said("mp3", pcm), "MP3 leaves some detail out", "M4A (ALAC) keeps it", ("alac", {})),
                (said("wav", pcm, depth="16"), "16-bit keeps less detail", "24-bit", ("wav", {"depth": "24"})),
                (said("flac", pcm, rate=48000), "A lower sample rate keeps less", "96 kHz", ("flac", {"rate": 0})),
                (said("aiff", {**pcm, "codec_name": "pcm_f32le"}), "Peaks could be cut off", "above 0 dB",
                 ("wav", {"depth": "32f"}))):
            with self.subTest(title, words=words):
                self.assertEqual(note["title"], title)
                self.assertIn(words, note["text"])
                if not instead:
                    self.assertIsNone(note["instead"])
                    continue
                self.assertEqual(note["instead"]["format"], instead[0])
                self.assertLessEqual(instead[1].items(), note["instead"]["opts"].items())
        for fine in (said("m4a", aac), said("wav", pcm), said("flac", pcm), said("mp4-h264", aac), said("wav", None)):
            self.assertIsNone(fine)

    def test_quality_advice_never_keeps_an_original_from_the_trash(self):
        src = self.web / "lossy.mp3"
        ff("-f", "lavfi", "-i", "sine=d=1", src)
        with unittest.mock.patch.object(jobs, "move_to_trash", return_value=True) as gone:
            job, _ = self.make(src, "wav", trash=True)
        gone.assert_called_once_with(src)
        self.assertEqual((job["note"], job["offers"], job["files"][0].get("warning")), ("", [], None))
        one = app.advice({"files": [str(src)], "format": "wav"})
        self.assertTrue(one["text"].startswith("The source is MP3"), one)
        several = app.advice({"files": [str(self.web / "page.html"), str(src)], "format": "wav"})
        self.assertTrue(several["text"].startswith("lossy.mp3: The source is MP3"), several)
        for quiet in ({"files": [str(self.web / "page.html")], "format": "wav"}, {"files": [str(src)], "format": "mp4-h265"},
                      {"files": [], "format": "wav"}):
            self.assertIsNone(app.advice(quiet))

    def test_loud_lossy_sound_offers_32_bit_float(self):
        src = self.web / "loud.mp3"
        ff("-f", "lavfi", "-i", "aevalsrc='1.5*sin(2*PI*440*t)':s=48000:d=2", "-af", "aformat=sample_fmts=fltp",
           "-c:a", "libmp3lame", "-b:a", "320k", src)
        tools.begin()
        self.assertGreater(media.check_sound(src, media.probe(src)["audio"])[1], media.CLIPPED)
        for fmt, opts in (("wav", {"depth": "24"}), ("wav", {"depth": "16"}), ("flac", {}), ("alac", {}), ("aiff", {})):
            with self.subTest(fmt, **opts):
                job = self.grab(src.name, fmt, **opts)
                self.assertEqual([o["id"] for o in job["offers"]], ["float"])
                self.assertNotIn("warning", job["files"][0])
        for fmt, opts in (("wav", {"depth": "32f"}), ("m4a", {}), ("mp3", {}), ("opus", {})):
            with self.subTest(fmt, **opts):
                self.assertEqual(self.grab(src.name, fmt, **opts)["offers"], [])
        job = self.grab(src.name, "flac")
        first = next(i for i, j in jobs.public_jobs().items() if j == job)
        again = jobs.accept(first, "float")
        self.wait_until(lambda: jobs.public_jobs()[again]["status"] in jobs.ENDED and again not in jobs.THREADS)
        self.assertEqual(media.probe(jobs.file_path(again, 0))["audio"]["codec_name"], "pcm_f32le")
        self.assertEqual(jobs.public_jobs()[again]["offers"], [])
        with unittest.mock.patch.object(jobs, "move_to_trash") as gone:
            self.make(src, "wav", trash=True)  # the peaks are only in the original
        gone.assert_not_called()

    def test_damaged_sound_is_pointed_out_and_keeps_the_original(self):
        noise = ["-f", "lavfi", "-i", "anoisesrc=r=48000:a=0.2:d=10:seed=7", "-ac", "2"]
        # A stream copy never decodes, so only the separate check can notice.
        for name, codec, fmt in (("torn.mp3", "libmp3lame", "mp3"), ("torn.m4a", "aac", "m4a"),
                                 ("torn.opus", "libopus", "opus")):
            with self.subTest(name), sound_checks() as seen:
                ff(*noise, "-c:a", codec, self.web / name)
                scramble(self.web / name)
                job = self.grab(name, fmt)
                self.assertEqual(job["status"], "done", job["error"])
                self.assertEqual(len(seen), 1)
                self.assertIn("damaged", job["files"][0].get("warning", ""), seen)
        src = self.web / "torn.ogg"  # not the target's own extension, or there'd be nothing to convert
        ff(*noise, "-c:a", "libopus", src)
        scramble(src)
        with unittest.mock.patch.object(jobs, "move_to_trash") as gone:
            job, _ = self.make(src, "opus", trash=True)
        gone.assert_not_called()
        self.assertEqual(job["note"], "The original was kept.", job)

    def test_healthy_sound_raises_no_warning(self):
        noise = ["-f", "lavfi", "-i", "anoisesrc=r=44100:a=0.2:d=9:seed=3", "-ac", "2"]
        for kind in ("mpegts", "fmp4"):  # joined from pieces, as most streaming sites send it
            folder = self.web / f"hls-{kind}"
            folder.mkdir()
            ff(*noise, "-c:a", "aac", "-f", "hls", "-hls_time", "2", "-hls_playlist_type", "vod",
               "-hls_segment_type", kind, folder / "index.m3u8")
        ff(*noise, "-i", self.web / "photo.jpg", "-map", "0", "-map", "1", "-c:a", "libmp3lame", "-c:v", "copy",
           "-disposition:v", "attached_pic", "-id3v2_version", "3", "-write_id3v1", "1", "-metadata", "title=Tune",
           self.web / "tagged-both.mp3")
        data = (self.web / "tagged-both.mp3").read_bytes()
        self.assertEqual((data[:3], data[-128:-125]), (b"ID3", b"TAG"))
        ff(*noise, "-c:a", "aac", self.web / "fine.m4a")
        ff(*noise, "-c:a", "libopus", self.web / "fine.opus")
        ff(*noise, "-c:a", "vorbis", "-strict", "-2", self.web / "fine.ogg")
        for name in ("hls-mpegts/index.m3u8", "hls-fmp4/index.m3u8", "tagged-both.mp3", "fine.m4a", "fine.opus", "fine.ogg"):
            for fmt in ("m4a", "mp3", "wav"):
                with self.subTest(name, fmt=fmt), sound_checks() as seen:
                    job = self.grab(name, fmt)
                    self.assertEqual(job["status"], "done", job["error"])
                    self.assertEqual(len(seen), 1)
                    self.assertEqual((job["files"][0].get("warning"), job["offers"]), (None, []), seen)

    def test_saving_again_with_the_advised_choice(self):
        for name, codec in (("again.m4a", "aac"), ("again.flac", "flac"), ("again.opus", "libopus")):
            ff("-f", "lavfi", "-i", "sine=r=48000:d=1", "-ac", "2", "-c:a", codec, self.web / name)
        for name, fmt, wanted in (("again.m4a", "wav", "aac"), ("again.flac", "mp3", "alac"), ("again.flac", "m4a", "alac")):
            with self.subTest(name, fmt=fmt):
                self.out = Path(tempfile.mkdtemp(dir=self.dir.name))
                job = self.grab(name, fmt)
                first = next(i for i, j in jobs.public_jobs().items() if j == job)
                again = jobs.instead(first)
                self.wait_until(lambda i=again: jobs.public_jobs()[i]["status"] in jobs.ENDED and i not in jobs.THREADS)
                second = jobs.public_jobs()[again]
                self.assertEqual(second["status"], "done", second["error"])
                self.assertEqual(media.probe(jobs.file_path(again, 0))["audio"]["codec_name"], wanted)
                self.assertTrue(jobs.file_path(first, 0).is_file())  # what was saved stays
        for name, fmt in (("again.m4a", "m4a"), ("again.opus", "wav")):  # nothing to say, or nothing better
            self.out = Path(tempfile.mkdtemp(dir=self.dir.name))
            job = self.grab(name, fmt)
            self.assertIsNone(jobs.instead(next(i for i, j in jobs.public_jobs().items() if j == job)))

    def test_lyrics_never_fail_a_download(self):
        class Cut:
            def __enter__(self):
                raise http.client.IncompleteRead(b"")

            def __exit__(self, *args):
                pass

        verses = "\n".join(["a line of the song \ud83d\0"] * 12)
        info = {"title": "Fun \ud83d", "artist": "Someone", "duration": 100, "description": verses}
        with unittest.mock.patch("urllib.request.urlopen", return_value=Cut()):
            tags = {}
            self.assertEqual(jobs._add_lyrics(tags, info, "mp3", {"lyrics": True}), "the description")
        self.assertEqual(tags["lyrics"], "\n".join(["a line of the song "] * 12))
        with unittest.mock.patch("urllib.request.urlopen") as asked:
            self.assertEqual(lyrics.from_database({**info, "duration": 3600}), "")  # a mix or a talk isn't looked up
        asked.assert_not_called()

    def test_lists_are_not_taken_for_lyrics(self):
        for line in ("00:01:00 A song", "[01:00] A song", "A song 3:45", "Bass - A person", "2 cups of flour", "- an item"):
            with self.subTest(line):
                self.assertEqual(lyrics.from_description("\n".join([line] * 15)), "")

    def test_one_click_never_chooses_for_several_files(self):
        ff("-f", "lavfi", "-i", "sine=d=1", self.web / "a.mp3")
        ff("-f", "lavfi", "-i", "sine=d=1", self.web / "b.wav")
        one, both = [str(self.web / "a.mp3")], [str(self.web / "a.mp3"), str(self.web / "b.wav")]
        self.assertIsNotNone(app.advice({"format": "wav", "files": one})["instead"])
        self.assertIsNone(app.advice({"format": "wav", "files": both})["instead"])

    def test_a_sound_check_that_cannot_run_reports_nothing(self):
        with unittest.mock.patch.object(media.tools, "run", return_value=(1, ["[AVFilterGraph @ 0x1] [error] No such filter"])):
            self.assertEqual(media.check_sound("x", {"index": 0}), (False, 0.0))
        with unittest.mock.patch.object(media.tools, "run", return_value=(1, ["[aac @ 0x1] [error] Invalid data"])):
            self.assertEqual(media.check_sound("x", {"index": 0}), (True, 0.0))  # nothing at all decoded
        log = ["[h264 @ 0x1] [error] non-existing PPS 0 referenced", "[info] Peak level dB: -3.0"]
        with unittest.mock.patch.object(media.tools, "run", return_value=(0, log)):
            self.assertEqual(media.check_sound("x", {"index": 1}, ["h264"]), (False, -3.0))
        with unittest.mock.patch.object(media.tools, "run", return_value=(0, log)):
            self.assertEqual(media.check_sound("x", {"index": 1}), (True, -3.0))

    def test_opus_keeps_a_very_large_cover(self):
        src, cover = self.out / "big.flac", self.out / "big.jpg"
        # A grid of coloured noise: large as it is, and much smaller once scaled down.
        ff("-f", "lavfi", "-i", "nullsrc=s=2400x2400,geq=random(1)*255:128:128", "-frames:v", "1", "-q:v", "1", cover)
        ff("-f", "lavfi", "-i", "sine=d=1", "-i", cover, "-map", "0", "-map", "1", "-c:a", "flac", "-c:v", "copy",
           "-disposition:v", "attached_pic", src)
        self.assertGreater(cover.stat().st_size, 600_000)  # a file's own cover is taken as it is
        job, (out,) = self.make(src, "opus")
        self.assertEqual(job["status"], "done", job["error"])
        self.assertTrue(media.probe(out)["cover"])

    def test_new_switches_start_on(self):
        with unittest.mock.patch.object(app, "SETTINGS_FILE", self.out / "none.json"):
            settings = app.load_settings()
        self.assertEqual((settings["explainQuality"], settings["findLyrics"]), (True, True))

    def get(self, source, fmt, everything=False, **opts):
        """Download a link with lyrics on or off, and return (job, its files)."""
        jid = jobs.submit(source, fmt, str(self.out), {**clean(fmt, {}), "lyrics": True, **opts}, everything)
        self.wait_until(lambda: jobs.public_jobs()[jid]["status"] in jobs.ENDED and jid not in jobs.THREADS)
        job = jobs.public_jobs()[jid]
        self.assertEqual(job["status"], "done", job["error"])
        return job, [jobs.file_path(jid, i) for i in range(len(job["files"]))]

    def words(self, path):
        """The lyrics inside a file, under whatever name its kind of tags uses."""
        info = media.probe(path)
        tags = {**info["audio"].get("tags", {}), **info["format"].get("tags", {})}
        return next((v.replace("\r", "") for k, v in tags.items() if k.lower().startswith("lyrics")), None)

    def test_downloads_carry_lyrics_in_the_file(self):
        ff("-f", "lavfi", "-i", "sine=d=1", self.web / "sung.flac")
        link = self.base + "sung.flac"
        with unittest.mock.patch.object(lyrics, "from_database", return_value=VERSES) as find:
            for fmt, marker in (("m4a", b"\xa9lyr"), ("alac", b"\xa9lyr"), ("mp3", b"USLT"), ("aiff", b"USLT"),
                                ("wav", b"USLT"), ("flac", None), ("opus", None)):
                with self.subTest(fmt):
                    job, (out,) = self.get(link, fmt)
                    self.assertTrue(job["files"][0]["specs"].endswith("lyrics from LRCLIB"), job["files"][0]["specs"])
                    if marker:  # the frame Apple's apps read, not just any text field
                        self.assertIn(marker, out.read_bytes())
                    if fmt == "wav":
                        self.assertIn(VERSES.encode("utf-16"), out.read_bytes())
                    else:
                        self.assertEqual(self.words(out), VERSES)
            find.reset_mock()
            job, (out,) = self.get(link, "m4a", lyrics=False)
            self.assertNotIn("lyrics", job["files"][0]["specs"])
            self.assertIsNone(self.words(out))
            self.get(self.base + "clip.mp4", "mp4-h265")
            find.assert_not_called()
        with unittest.mock.patch.object(lyrics, "from_database", return_value=""):
            job, (out,) = self.get(link, "m4a")
            self.assertNotIn("lyrics", job["files"][0]["specs"])
            self.assertIsNone(self.words(out))
        urls = [self.base + n for n in ("sung.flac", "clip.mp4")]  # a playlist is converted in a batch
        items = {fetch._item_key({}, url): url for url in urls}
        with unittest.mock.patch.object(fetch, "list_items", return_value=items), \
                unittest.mock.patch.object(lyrics, "from_database", return_value=VERSES):
            job, files = self.get(self.base, "m4a", True)
        self.assertEqual([self.words(f) for f in files], [VERSES, VERSES])
        self.assertTrue(all(f["specs"].endswith("lyrics from LRCLIB") for f in job["files"]))

    def test_converting_your_own_file_keeps_its_lyrics(self):
        for name, codec, fmt in (("sung.m4a", "aac", "wav"), ("sung.flac", "flac", "wav"), ("sung.mp3", "libmp3lame", "wav"),
                                 ("sung.opus", "libopus", "wav"), ("sung.opus", "libopus", "m4a"),
                                 ("sung.m4a", "aac", "mp3"), ("sung.flac", "flac", "m4a"),
                                 ("sung.mp3", "libmp3lame", "m4a")):
            with self.subTest(name, to=fmt):
                src = self.out / name
                ff("-f", "lavfi", "-i", "sine=d=1", "-c:a", codec, "-metadata", f"lyrics={VERSES}", src)
                job, files = self.make(src, fmt)
                self.assertEqual(job["status"], "done", job["error"])
                if fmt == "wav":
                    self.assertIn(VERSES.encode("utf-16"), files[0].read_bytes().replace("\r".encode("utf-16-le"), b""))
                else:
                    self.assertEqual(self.words(files[0]), VERSES)

    def test_a_numbered_title_becomes_the_track_of_an_audio_download(self):
        ff("-f", "lavfi", "-i", "sine=d=1", self.web / "2. Lantern.flac")
        ff("-i", self.web / "clip.mp4", "-c", "copy", self.web / "3. Film.mp4")
        for fmt, name, track in (("m4a", "Lantern.m4a", "2"), ("mp3", "Lantern.mp3", "2"), ("flac", "Lantern.flac", "2")):
            with self.subTest(fmt):
                out = self.saved("2.%20Lantern.flac", fmt)
                info = media.probe(out)
                tags = {k.lower(): v for k, v in {**info["audio"].get("tags", {}), **info["format"]["tags"]}.items()}
                self.assertEqual((out.name, tags["title"], tags["track"]), (name, "Lantern", track))
        self.assertEqual(self.saved("3.%20Film.mp4", "mp4-h265").name, "3. Film.mp4")
        for info, fmt, title, track in (({"title": "12. Name", "track_number": 4}, "wav", "Name", "4"),
                                        ({"title": "1.5 Miles"}, "wav", "1.5 Miles", ""),
                                        ({"title": "7. Film"}, "mp4-h264", "7. Film", "")):
            tags, _ = jobs._metadata({**info, "upload_date": "20150123"}, "https://example.com/a", fmt)
            self.assertEqual((tags["title"], str(tags["track"] or ""), tags["date"]), (title, track, "2015-01-23"))

    def test_lyrics_come_from_the_database_first(self):
        def asked(info, reply):
            body = io.BytesIO(reply if isinstance(reply, bytes) else json.dumps(reply).encode())
            with unittest.mock.patch.object(lyrics.urllib.request, "urlopen", return_value=body) as opened:
                found = lyrics.from_database(info)
            query = parse_qs(urlparse(opened.call_args.args[0].full_url).query) if opened.called else None
            return found, {k: v[0] for k, v in query.items()} if query else None

        info = {"title": "01. Some Band - Paper Lantern (Official Video)", "uploader": "A Channel", "duration": 61.6}
        self.assertEqual(asked(info, {"plainLyrics": f" {VERSES}\n"}),
                         (VERSES, {"track_name": "Paper Lantern", "artist_name": "Some Band", "duration": "62"}))
        tagged = {**info, "track": "Lantern", "artist": "Someone"}
        self.assertEqual(asked(tagged, {})[1], {"track_name": "Lantern", "artist_name": "Someone", "duration": "62"})
        self.assertEqual(asked({"title": "Lantern", "uploader": "A Channel", "duration": 5}, {})[1]["artist_name"], "A Channel")
        for missing in ({**info, "duration": None}, {"title": "Lantern", "duration": 5}, {"uploader": "A", "duration": 5}):
            self.assertEqual(asked(missing, {}), ("", None))
        for reply in ({"plainLyrics": None}, {}, [], b"<html>"):
            self.assertEqual(asked(info, reply)[0], "")
        with unittest.mock.patch.object(lyrics.urllib.request, "urlopen", side_effect=OSError("offline")):
            self.assertEqual(lyrics.from_database(info), "")
            self.assertEqual(lyrics.find({**info, "description": VERSES}), (VERSES, "the description"))
            self.assertEqual(lyrics.find(info), ("", ""))
        with unittest.mock.patch.object(lyrics, "from_database", return_value="Words"):
            self.assertEqual(lyrics.find({"description": VERSES}), ("Words", "LRCLIB"))

    def test_a_description_counts_only_when_it_reads_like_verses(self):
        self.assertEqual(lyrics.from_description(VERSES), VERSES)
        self.assertEqual(lyrics.from_description("\r\n" + VERSES.replace("\n", "\r\n") + "\r\n"), VERSES)
        lines = lambda make: "\n".join(make(n) for n in range(1, 16))  # noqa: E731
        for why, text in (("nothing", None), ("short", "\n".join(VERSES.split("\n")[:8])),
                          ("a link", VERSES + "\n\nMore at https://example.com/shop"),
                          ("a bare site", VERSES + "\nexample.com"), ("a handle", VERSES + "\nFollow @someone"),
                          ("a hashtag", VERSES + "\n#newmusic"),
                          ("a tracklist", lines(lambda n: f"{n}:00 Made Up Song")),
                          ("a numbered list", lines(lambda n: f"{n}. Made Up Song")),
                          ("credits", lines(lambda n: f"Mixed by: Person {n}")),
                          ("paragraphs", lines(lambda n: "This made up sentence goes on about the recording. " * 3))):
            with self.subTest(why):
                self.assertEqual(lyrics.from_description(text), "")

    def test_only_link_downloads_ask_for_lyrics(self):
        settings = self.out / "settings.json"
        with unittest.mock.patch.object(app, "SETTINGS_FILE", settings), \
                unittest.mock.patch.object(jobs, "submit", return_value="1") as submit:
            for on in (True, False):
                settings.write_text(json.dumps({"findLyrics": on, "outDir": str(self.out)}))
                app.start_downloads({"links": self.base + "clip.mp4", "format": "m4a"})
                self.assertEqual(submit.call_args.args[3]["lyrics"], on)
            app.start_conversions({"files": [str(self.web / "clip.mp4")], "format": "m4a"})
            self.assertNotIn("lyrics", submit.call_args.args[3])

    def test_print_colours_match_macos(self):
        src, right = self.web / "print.jpg", self.web / "print.png"
        subprocess.run(["sips", "--matchTo", "/System/Library/ColorSync/Profiles/Generic CMYK Profile.icc", "-s", "format", "jpeg",
                        self.web / "photo.jpg", "--out", src], check=True, capture_output=True)
        self.assertTrue(media.is_cmyk(src))
        subprocess.run(["sips", "--matchTo", media.SRGB, "-s", "format", "png", src, "--out", right], check=True, capture_output=True)
        pixels = lambda p: subprocess.check_output(["ffmpeg", "-v", "error", "-i", p, "-vf", "scale=4:4", "-pix_fmt",  # noqa: E731
                                                    "rgb24", "-f", "rawvideo", "-"])
        job, files = self.make(src, "png")
        self.assertEqual(job["status"], "done", job["error"])
        self.assertTrue(all(abs(a - b) < 4 for a, b in zip(pixels(right), pixels(files[0]), strict=True)))

    def test_hev1_files_are_retagged_without_encoding(self):
        src = self.web / "other.mp4"
        ff("-f", "lavfi", "-i", "color=s=640x360:r=25:d=1", "-c:v", "hevc_videotoolbox", "-allow_sw", "1", "-tag:v", "hev1", src)
        out = self.make(src, "mp4-h265")[1][0]
        self.assertEqual(media.probe(out)["video"]["codec_tag_string"], "hvc1")

    def test_titles_cut_inside_an_emoji_still_save(self):
        self.assertEqual(jobs.safe_name("Fun \ud83d"), "Fun")
        tags, _ = jobs._metadata({"title": "Fun \ud83d", "webpage_url": "https://example.com/"}, "https://example.com/", "mp4-h264")
        self.assertEqual(tags["title"], "Fun ")

    def test_pausing_a_program_that_just_ended_is_fine(self):
        with unittest.mock.patch.dict(tools._running, {1: [unittest.mock.Mock(pid=1)]}), \
                unittest.mock.patch.object(tools.os, "killpg", side_effect=PermissionError):
            tools.pause(1, True)
            tools.pause(1, False)

    def test_compatible_video_soundtracks_keep_their_encoded_packets(self):
        for fmt, video, audio in (("mp4-h264", "libx264", "alac"), ("webm", "libvpx-vp9", "vorbis")):
            with self.subTest(fmt):
                src = self.web / f"copy-{audio}.mkv"
                ff("-f", "lavfi", "-i", "color=s=160x96:r=25:d=1", "-f", "lavfi", "-i", "sine=r=48000:d=1",
                   "-ac", "2", "-c:a", audio, "-strict", "-2", "-c:v", video, src)
                out = self.saved(src.name, fmt)
                self.assertEqual(media.probe(out)["audio"]["codec_name"], audio)
                self.assertEqual(audio_packets(src), audio_packets(out))

    def test_merging_replaces_embedded_audio_without_encoding(self):
        lossless = self.web / "lossless.flac"
        ff("-f", "lavfi", "-i", "sine=880:r=48000:d=2", "-c:a", "flac", lossless)
        info = self.out / "info.json"
        info.write_text(json.dumps(source_info([
            stream_info("video", url=self.base + "clip.mp4", vcodec="h264", acodec="aac", abr=192, height=180),
            stream_info("music", url=self.base + lossless.name, ext="flac", acodec="flac", abr=80)])))
        path = self.out / "merged.mkv"
        run = subprocess.run(["yt-dlp", "--ignore-config", "--load-info-json", str(info), *selection("mp4-h264", {}),
                              "--merge-output-format", "mp4/mkv", "-o", str(path)], text=True, capture_output=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        merged = media.probe(path)
        self.assertEqual((merged["video"]["codec_name"], merged["audio"]["codec_name"]), ("h264", "flac"))

        def samples(file):
            return subprocess.check_output(["ffmpeg", "-v", "error", "-i", file, "-map", "0:a:0", "-f", "s16le", "-"])

        self.assertEqual(samples(lossless), samples(path))

    def test_apple_lossless_round_trip_and_m4a_codec_choice(self):
        for depth in ("16", "24"):
            source = self.web / f"source-{depth}.wav"
            ff("-f", "lavfi", "-i", "anoisesrc=r=48000:d=0.2:seed=5", "-c:a", f"pcm_s{depth}le", source)
            dest = self.saved(source.name, "alac", local=True, depth=depth)
            info = media.probe(dest)
            self.assertEqual((dest.suffix, info["audio"]["codec_name"], media.bits(info["audio"])), (".m4a", "alac", int(depth)))
            self.assertIn(f"ALAC {depth}-bit", media.describe(info))
            samples = [subprocess.check_output(["ffmpeg", "-v", "error", "-i", f, "-f", f"s{depth}le", "-"]) for f in (source, dest)]
            self.assertEqual(samples[0], samples[1])
            self.assertTrue(media.already("alac", dest, info, clean("alac", {"depth": depth})))
            self.assertFalse(media.already("m4a", dest, info, {}))
        aac = self.saved("clip.mp4", "m4a", local=True)
        self.assertFalse(media.already("alac", aac, media.probe(aac), clean("alac", {})))

    def test_resample(self):
        for fmt in ("wav", "aiff", "flac", "alac"):
            self.assertEqual(media.probe(self.saved("clip.mp4", fmt, rate=44100))["audio"]["sample_rate"], "44100")

    def test_silent_video(self):
        self.assertIsNone(media.probe(self.saved("silent.mp4", "mp4-h265"))["audio"])
        self.assertIn("no sound", self.grab("silent.mp4", "wav")["error"])

    def test_images(self):
        self.assertEqual(self.saved("photo.jpg", "original").read_bytes(), (self.web / "photo.jpg").read_bytes())
        self.assertEqual(self.saved("photo.jpg", "jpg").read_bytes(), (self.web / "photo.jpg").read_bytes())
        self.assertEqual(media.probe(self.saved("photo.jpg", "png"))["video"]["codec_name"], "png")
        flat = self.saved("clear.png", "jpg")
        rgb = subprocess.run(["ffmpeg", "-v", "error", "-i", str(flat), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                             capture_output=True).stdout[:3]
        for got, want in zip(rgb, (255, 128, 128)):  # half-transparent red over white
            self.assertAlmostEqual(got, want, delta=4)

    def test_page_without_media_explains_itself(self):
        self.assertIn("Couldn't find an image", self.grab("page.html", "png")["error"])
        self.assertEqual(self.grab("page.html", "mp4-h265")["status"], "error")

    def test_never_overwrites(self):
        a, b = self.saved("clip.mp4", "wav"), self.saved("clip.mp4", "wav")
        self.assertEqual((a.name, b.name), ("clip.wav", "clip (2).wav"))

    def test_partial_media_is_not_saved_or_trashed(self):
        broken = self.out / "cut.mp4"
        ff("-i", str(self.web / "clip.mp4"), "-c", "copy", "-movflags", "+faststart", str(broken))
        with broken.open("r+b") as stream:
            stream.truncate(broken.stat().st_size // 2)
        with unittest.mock.patch.object(jobs, "move_to_trash") as trash:
            job, files = self.make(broken, "wav", trash=True)
        self.assertEqual((job["status"], files), ("error", []))
        trash.assert_not_called()

    def test_output_checks_only_mapped_streams(self):
        source = {"format": {"duration": 10}, "audio": {"duration": 4}, "video": {"duration": 10}}
        result = {"format": {"duration": 4}, "audio": {"duration": 4}, "video": None}
        media._check_result("wav", source, result)
        result["audio"]["duration"] = 2
        with self.assertRaisesRegex(media.MediaError, "ended early"):
            media._check_result("wav", source, result)
        with self.assertRaisesRegex(media.MediaError, "no readable video"):
            media._check_result("mp4-h264", source, result)

    def test_direct_image_stops_between_reads(self):
        started, release = threading.Event(), threading.Event()

        class Response(io.BytesIO):
            headers = Message()
            headers["Content-Type"] = "image/jpeg"
            reads = 0

            def read1(self, n):
                self.reads += 1
                started.set()
                release.wait(3)
                return super().read1(n)

        response = Response(b"x" * 1_000_000)
        with unittest.mock.patch.object(fetch.urllib.request, "urlopen", return_value=response):
            jid = jobs.submit(self.base + "photo.jpg", "original", str(self.out), {})
            self.assertTrue(started.wait(3))
            jobs.cancel(jid)
            release.set()
            self.wait_until(lambda: jid not in jobs.THREADS)
        self.assertEqual(response.reads, 1)
        self.assertEqual(list(self.out.iterdir()), [])
        self.assertEqual(jobs.public_jobs()[jid]["note"], "")

    def test_pausing_direct_download_blocks_reads_until_resume(self):
        first, release, second = threading.Event(), threading.Event(), threading.Event()

        class Response(io.BytesIO):
            headers = Message()
            headers["Content-Type"] = "image/jpeg"

            def read1(self, n):
                if self.tell():
                    second.set()
                else:
                    first.set()
                    release.wait(3)
                return super().read1(128)

        source = (self.web / "photo.jpg").read_bytes()
        with unittest.mock.patch.object(fetch.urllib.request, "urlopen", return_value=Response(source)):
            jid = jobs.submit(self.base + "photo.jpg", "original", str(self.out), {})
            try:
                self.assertTrue(first.wait(3))
                jobs.pause(jid, True)
                release.set()
                self.assertFalse(second.wait(0.15))
                self.assertEqual(jobs.public_jobs()[jid]["status"], "paused")
                jobs.pause(jid, False)
                self.wait_until(lambda: jid not in jobs.THREADS)
                self.assertEqual(jobs.file_path(jid, 0).read_bytes(), source)
            finally:
                jobs.cancel(jid)

    def test_pause_releases_a_slot_and_resume_waits_for_capacity(self):
        release = threading.Event()

        def hold(jid, *args):
            jobs.update(jid, status="downloading")
            while not release.wait(0.02):
                tools.check()

        with unittest.mock.patch.object(jobs, "run_streams", side_effect=hold):
            ids = [jobs.submit(self.base, "wav", str(self.out), {}) for _ in range(6)]
            try:
                self.wait_until(lambda: all(jobs.JOBS[i]["status"] == "downloading" for i in ids[:3]))
                for jid in ids[:3]:
                    jobs.pause(jid, True)
                self.wait_until(lambda: all(jobs.JOBS[i]["status"] == "downloading" for i in ids[3:]))
                jobs.pause(ids[0], False)
                self.assertEqual(jobs.public_jobs()[ids[0]]["status"], "queued")
                jobs.cancel(ids[-1])
                self.wait_until(lambda: jobs.public_jobs()[ids[0]]["status"] == "downloading")
                jobs.pause(ids[1], False)
                jobs.cancel(ids[1])
                self.wait_until(lambda: ids[1] not in jobs.THREADS)
            finally:
                for jid in ids:
                    jobs.cancel(jid)
                release.set()
                self.wait_until(lambda: not jobs.THREADS)

    def test_paused_process_can_resume_or_cancel(self):
        def download(jid, *args):
            jobs.update(jid, status="downloading")
            tools.run([sys.executable, "-c", "import time; print('ready',flush=True); time.sleep(.3)"],
                      lambda line: ready.set())

        with unittest.mock.patch.object(jobs, "run_streams", side_effect=download):
            for cancel in (False, True):
                ready = threading.Event()
                jid = jobs.submit(self.base, "wav", str(self.out), {})
                try:
                    self.assertTrue(ready.wait(4))
                    jobs.pause(jid, True)
                    time.sleep(0.45)
                    self.assertEqual(jobs.public_jobs()[jid]["status"], "paused")
                    if cancel:
                        jobs.cancel(jid)
                    else:
                        jobs.pause(jid, False)
                    self.wait_until(lambda jid=jid: jid not in jobs.THREADS)
                    self.assertEqual(jobs.public_jobs()[jid]["status"], "cancelled" if cancel else "done")
                finally:
                    jobs.cancel(jid)

    def test_cancel_stops_at_once_and_keeps_only_what_can_continue(self):
        ff("-f", "lavfi", "-i", "testsrc2=s=3840x2160:r=60:d=12", "-c:v", "libx264", "-preset", "ultrafast", str(self.web / "long.mp4"))
        jid = jobs.submit(self.base + "long.mp4", "mp4-h265", str(self.out), {})
        self.wait_until(lambda: jobs.public_jobs()[jid]["status"] == "converting" and jobs.public_jobs()[jid]["progress"],
                        timeout=60)
        waiting = [jobs.submit(self.base + "long.mp4", "mp4-h265", str(self.out), {}) for _ in range(4)]
        for j in [jid, *waiting]:
            jobs.cancel(j)
        self.wait_until(lambda: not jobs.THREADS)
        self.assertEqual({jobs.public_jobs()[j]["status"] for j in [jid, *waiting]}, {"cancelled"})
        left = [p.name for p in self.out.iterdir()]
        self.assertTrue(all(n.startswith(".origo-part-") for n in left), left)  # hidden, for Try again
        self.assertIn(f".origo-part-{jid}-0", left)
        jobs.clear([jid, *waiting])
        self.assertEqual(list(self.out.iterdir()), [])
        self.saved("clip.mp4", "wav")  # the queue still works afterwards

    def test_stop_reaches_a_command_that_started_another(self):
        seen = []

        def job():
            tools.begin()
            seen.append(threading.get_ident())
            try:
                tools.run(["sh", "-c", "echo go; sleep 30"], lambda line: seen.append(tools.run(["true"])[0]) or False)
            except tools.Stopped:
                seen.append("stopped")
        t = threading.Thread(target=job)
        t.start()
        while len(seen) < 2:
            time.sleep(0.02)
        tools.stop(seen[0])
        t.join(3)
        self.assertEqual(seen[1:], [0, "stopped"])

    def test_surround_is_pointed_out_and_offered(self):
        stereo = self.grab("surround.mp4", "wav")
        self.assertIn("5.1 surround", stereo["offers"][0]["text"])
        self.assertEqual([self.grab(n, f, **o)["offers"] for n, f, o in (
            ("clip.mp4", "wav", {}), ("surround.mp4", "mp3", {}), ("surround.mp4", "wav", {"surround": True}))], [[], [], []])
        first = next(i for i, j in jobs.public_jobs().items() if j == stereo)
        self.assertIsNone(jobs.accept(first, "everything"))
        again = jobs.accept(first, "surround")
        self.wait_until(lambda: jobs.public_jobs()[again]["status"] == "done")
        self.assertIn("5.1 surround", jobs.public_jobs()[again]["files"][0]["specs"])
        self.assertIsNone(jobs.accept(first, "surround"))

    def make(self, sources, fmt, **opts):
        """Convert local files, and return (job, its files)."""
        opts = {**clean(fmt, opts), "trash": opts.get("trash", False)}
        jid = jobs.submit(sources, fmt, str(self.out), opts)
        self.wait_until(lambda: jobs.public_jobs()[jid]["status"] in jobs.ENDED and jid not in jobs.THREADS)
        self.assertEqual([p.name for p in self.out.iterdir() if p.name.startswith(".origo-")], [])
        job = jobs.public_jobs()[jid]
        return job, [jobs.file_path(jid, i) for i in range(len(job["files"]))]

    def test_zip_is_clean_small_and_safe_on_windows(self):
        src = self.out / "Stems"
        (src / "空文件夹").mkdir(parents=True)
        (src / "春天 cafe\u0301.txt").write_text("repeat " * 9000)  # é as two characters, as macOS may store it
        (src / "run.sh").write_text("#!/bin/sh\n")
        (src / "run.sh").chmod(0o755)
        (src / "link").symlink_to("run.sh")
        (src / ".DS_Store").write_text("junk")
        (src / "._run.sh").write_text("junk")
        (src / "noise.bin").write_bytes(jobs.os.urandom(300_000))
        job, (path,) = self.make(src, "zip")
        self.assertEqual(path.name, "Stems.zip")
        self.assertIn("smaller", job["files"][0]["specs"])
        with zipfile.ZipFile(path) as z:
            names = {i.filename: i for i in z.infolist()}
            self.assertEqual(set(names), {"Stems/", "Stems/空文件夹/", "Stems/春天 caf\u00e9.txt", "Stems/run.sh", "Stems/link", "Stems/noise.bin"})
            self.assertTrue(all(i.flag_bits & 0x800 for n, i in names.items() if not n.isascii()))  # marked as UTF-8
            self.assertEqual(names["Stems/noise.bin"].compress_type, zipfile.ZIP_STORED)
            self.assertLess(names["Stems/春天 caf\u00e9.txt"].compress_size, 1000)
        back = self.out / "back"
        subprocess.run(["ditto", "-xk", str(path), str(back)], check=True)  # what Finder uses
        self.assertEqual((back / "Stems/run.sh").stat().st_mode & 0o777, 0o755)
        self.assertEqual(jobs.os.readlink(back / "Stems/link"), "run.sh")
        self.assertEqual((back / "Stems/noise.bin").read_bytes(), (src / "noise.bin").read_bytes())

    def test_zip_of_several_things(self):
        a, b = self.out / "a" / "Mix.txt", self.out / "b" / "Mix.txt"
        for p in (a, b):
            p.parent.mkdir()
            p.write_text(p.parent.name)
        _, (path,) = self.make([a, b], "zip")
        with zipfile.ZipFile(path) as z:
            self.assertEqual({n: z.read(n) for n in z.namelist()}, {"Mix.txt": b"a", "Mix (2).txt": b"b"})
        self.assertEqual(path.name, "Archive.zip")

    def test_zip_trial_compression_is_bounded(self):
        path = self.out / "sample.txt"
        for size in (4096, 128 * 1024, 8 * 1024 * 1024):
            path.write_bytes(b"x" * size)
            with unittest.mock.patch.object(archive.zlib, "compress", wraps=archive.zlib.compress) as compress:
                self.assertTrue(archive._shrinks(path, size))
            self.assertLessEqual(sum(len(c.args[0]) for c in compress.call_args_list), size // 8)

    def test_zipping_a_folder_into_itself(self):
        (self.out / "x.txt").write_text("x")
        _, (path,) = self.make(self.out, "zip")
        with zipfile.ZipFile(path) as z:
            self.assertEqual([n for n in z.namelist() if "origo" in n or n.endswith(".zip")], [])

    def test_zip_inside_source_protects_output_and_keeps_broken_link(self):
        folder = self.out / "project"
        folder.mkdir()
        (folder / "missing").symlink_to("moved.txt")
        (folder / "data.txt").write_text("keep me")
        self.out = folder / "exports"
        self.out.mkdir()
        with unittest.mock.patch.object(jobs, "move_to_trash") as trash:
            job, (path,) = self.make(folder, "zip", trash=True)
        trash.assert_not_called()
        self.assertIn("kept", job["note"])
        with zipfile.ZipFile(path) as z:
            self.assertEqual(z.read("project/missing"), b"moved.txt")
            self.assertEqual(z.read("project/data.txt"), b"keep me")

    def test_text_encodings(self):
        chinese = "这是一个测试文件，用来检查编码。春天来了，花都开了。\r\n第二行。"
        for name, text in (("gb18030", chinese), ("big5", "這是一個測試檔案，用來檢查編碼。春天來了，花都開了。"), ("utf-16", chinese),
                           ("shift_jis", "これはテストです。文字コードを確認します。カタカナ。"), ("cp1252", "Café déjà vu – “quotes” naïve résumé")):
            with self.subTest(name):
                src = self.out / f"{name}.txt"
                src.write_bytes(text.encode(name))
                _, (path,) = self.make(src, "txt")
                self.assertEqual(path.read_bytes().decode(), text)
        src.write_text("already fine", encoding="utf-8")
        with unittest.mock.patch.object(Path, "write_text", side_effect=AssertionError("redundant copy")):
            job, files = self.make(src, "txt")
        self.assertEqual((job["status"], files), ("done", []))
        self.assertIn("already", job["note"])
        src.write_bytes("remove the BOM".encode("utf-8-sig"))
        _, (cleaned,) = self.make(src, "txt")
        self.assertEqual(cleaned.read_bytes(), b"remove the BOM")

    def test_documents(self):
        src = self.out / "Essay 论文.md"
        src.write_text("春天 café\n" + "A line long enough to wrap when the page is narrow, as it is here. " * 400)
        made = {f: self.make(src, f)[1][0] for f in ("pdf", "docx", "rtf")}
        self.assertEqual(docs.pages(made["pdf"]) > 3, True)
        for f, path in made.items():
            with self.subTest(f):
                _, (text,) = self.make(path, "txt")
                self.assertIn("春天 café", text.read_text())
                self.assertEqual(text.read_text().count("wrap"), 400)
        with unittest.mock.patch.object(docs, "open_pdf", wraps=docs.open_pdf) as open_pdf:
            job, files = self.make(made["pdf"], "png")
        open_pdf.assert_called_once_with(made["pdf"])
        self.assertEqual(len(files), docs.pages(made["pdf"]))
        self.assertEqual(media.probe(files[0])["video"]["width"], 1700)  # 8.5 inches at 200 dpi
        page = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(files[0]), "-pix_fmt", "gray", "-f", "rawvideo", "-"])
        self.assertLess(min(page), 128)  # the rendered page includes text, not just a white background
        with unittest.mock.patch.object(media, "photo_jpeg", wraps=media.photo_jpeg) as jpeg:
            _, pages = self.make(made["pdf"], "jpg")
        self.assertEqual(len(pages), len(files))
        self.assertTrue(all(call.args[0].suffix == ".jpg" for call in jpeg.call_args_list))
        self.assertEqual(media.probe_image(pages[0])["video"]["width"], 1700)
        with zipfile.ZipFile(made["docx"], "a") as z:
            z.writestr("word/media/image1.png", "x")
        self.assertIn("pictures were left out", self.make(made["docx"], "pdf")[0]["note"])
        (self.out / "deck.pptx").write_text("x")
        self.assertIn("PowerPoint", self.make(self.out / "deck.pptx", "pdf")[0]["error"])

    def test_every_image_format(self):
        for fmt in ("png", "jpg", "webp", "heic", "tiff"):
            for start in ("clear.png", "photo.jpg"):
                with self.subTest(f"{start} to {fmt}"):
                    job, files = self.make(self.web / start, fmt)
                    self.assertEqual(job["status"], "done", job["error"])
                    if start.endswith(fmt):
                        self.assertIn("already", job["note"])
                        continue
                    _, (back,) = self.make(files[0], "png") if fmt != "png" else (0, files)
                    v = media.probe(back)["video"]
                    self.assertEqual((v["width"], v["height"]), (64, 48))
                    self.assertEqual("a" in v["pix_fmt"], start == "clear.png" and fmt != "jpg")
        _, (path,) = self.make([self.web / "photo.jpg", self.web / "clear.png"], "pdf-image")
        self.assertEqual(docs.pages(path), 2)

    def test_webp_reads_png_without_rewriting_source(self):
        original = (self.web / "clear.png").read_bytes()
        with unittest.mock.patch.object(media, "to_png", side_effect=AssertionError("re-encoded PNG")):
            result = self.saved("clear.png", "webp", local=True)
        self.assertEqual((self.web / "clear.png").read_bytes(), original)
        self.assertEqual(media.probe_image(result)["video"]["codec_name"], "webp")

    def test_webm_and_gif(self):
        for fmt, codec in (("webm", "vp9"), ("gif", "gif")):
            info = media.probe(self.saved("clip.mp4", fmt, local=True))
            self.assertEqual((info["video"]["codec_name"], bool(info["audio"])), (codec, fmt == "webm"))

    def test_surround_video_to_gif_offers_no_sound(self):
        job, (out,) = self.make(self.web / "surround.mp4", "gif")
        self.assertEqual(job["offers"], [])
        self.assertIsNone(media.probe(out)["audio"])

    def test_matching_prores_and_pcm_are_kept(self):
        path = self.saved("clip.mp4", "mov-prores", local=True)
        job, files = self.make(path, "mov-prores")
        self.assertIn("already", job["note"])
        self.assertEqual(files, [])
        info = media.probe(path)
        self.assertFalse(media.copies_video("mov-prores", {**info["video"], "profile": "HQ"}))
        self.assertFalse(media.copies_video("mov-prores", info["video"], 100))
        info["audio"]["codec_name"] = "aac"
        self.assertFalse(media.already("mov-prores", path, info, {}))

    def test_converting_to_the_same_format_makes_no_copy(self):
        for name, fmt in (("clip.mp4", "mp4-h264"), ("photo.jpg", "jpg"), ("clear.png", "png")):
            job, files = self.make(self.web / name, fmt)
            self.assertEqual((job["status"], files), ("done", []), name)
        self.assertTrue(self.make(self.web / "clip.mp4", "mp4-h265")[1])

    def test_originals_go_to_the_trash_only_when_replaced(self):
        gone = []
        with unittest.mock.patch.object(jobs, "move_to_trash", lambda p: gone.append(p.name) or True):
            self.make(self.web / "photo.jpg", "png")
            self.make(self.web / "photo.jpg", "jpg", trash=True)      # nothing made
            self.make(self.web / "silent.mp4", "wav", trash=True)     # failed
            self.make(self.web / "surround.mp4", "wav", trash=True)   # its surround sound would be lost
            self.assertEqual(gone, [])
            self.make(self.web / "photo.jpg", "png", trash=True)
            self.make([self.web / "photo.jpg", self.web / "clip.mp4"], "zip", trash=True)
            self.assertEqual(gone, ["photo.jpg", "photo.jpg", "clip.mp4"])

    def test_wrong_kinds_say_what_to_pick(self):
        for name, fmt, word in (("photo.jpg", "wav", "Image"), ("clip.mp4", "png", "Video"), ("clip.mp4", "pdf", "Video"), (".", "png", "folder")):
            self.assertIn(word, self.make(self.web / name, fmt)[0]["error"])

    def test_image_limit_counts_across_albums(self):
        fake = self.web / "gallery-dl"
        fake.write_text("#!/bin/sh\nwhile [ $# -gt 0 ]; do [ \"$1\" = -d ] && d=$2; shift; done\nmkdir -p \"$d\"\n"
                        f"for i in $(seq 200); do cp '{self.web}/photo.jpg' \"$d/$i.jpg\"; echo \"$d/$i.jpg\"; done\n")
        fake.chmod(0o755)
        with unittest.mock.patch.dict("os.environ", PATH=f"{self.web}:{app.os.environ['PATH']}"), \
                unittest.mock.patch.object(tools, "APP", None):
            capped = self.grab("page.html", "original")
            full = self.grab("page.html", "original", everything=True)
        self.assertEqual((len(capped["files"]), len(full["files"])), (fetch.GALLERY_LIMIT, 200))
        self.assertIn("Stopped at 50", capped["offers"][0]["text"])

    def test_albums_can_share_filenames(self):
        fake = self.web / "gallery-dl"  # like the real one, -d keeps a folder per album and -D doesn't
        fake.write_text("#!/bin/sh\nwhile [ $# -gt 0 ]; do case \"$1\" in -d) d=$2; sub=1;; -D) d=$2;; esac; shift; done\n"
                        "for a in one two; do t=\"$d${sub:+/$a}\"; mkdir -p \"$t\"\n"
                        f"cp '{self.web}/photo.jpg' \"$t/1.jpg\"; echo \"ORIGO-K \\\"$a\\\"\"; echo \"$t/1.jpg\"; done\n")
        fake.chmod(0o755)
        with unittest.mock.patch.dict("os.environ", PATH=f"{self.web}:{app.os.environ['PATH']}"), \
                unittest.mock.patch.object(tools, "APP", None):
            job = self.grab("page.html", "original")
        self.assertEqual([f["name"] for f in job["files"]], ["1.jpg", "1 (2).jpg"], job["error"])

    def test_gallery_expansion_skips_saved_images_and_recovers_deleted_ones(self):
        requested = []
        run = tools.run

        def album(cmd, line):
            if cmd[0] != "gallery-dl":
                return run(cmd, line)
            folder = Path(cmd[cmd.index("-d") + 1])
            folder.mkdir()
            keys = set()
            db = Path(cmd[cmd.index("--download-archive") + 1])
            if db.exists():
                with contextlib.closing(fetch.sqlite3.connect(db)) as con:
                    keys = {row[0] for row in con.execute("SELECT entry FROM archive")}
            for number in (range(51) if not keys else reversed(range(51))):
                key = f"private-gallery-{number}"
                if key in keys:
                    continue
                requested.append(number)
                path = folder / f"{number}.jpg"
                path.write_bytes((self.web / "photo.jpg").read_bytes())
                line("ORIGO-K " + json.dumps(key))
                if line(str(path)):
                    break
            return 0, []

        with unittest.mock.patch.object(tools, "run", side_effect=album):
            first = self.grab("page.html", "original")
            jid = next(i for i, job in jobs.public_jobs().items() if job == first)
            self.assertNotIn("private-gallery", json.dumps(first))
            jobs.file_path(jid, 7).unlink()
            more = jobs.accept(jid, "everything")
            self.wait_until(lambda: jobs.JOBS[more]["status"] in jobs.ENDED and more not in jobs.THREADS)
        self.assertEqual(requested, [*range(50), 50, 7])
        self.assertEqual(len(jobs.JOBS[more]["files"]), 51)
        self.assertEqual({p.name for p in self.out.iterdir()}, {f"{i}.jpg" for i in range(51)})

    def test_real_gallery_archive_recognises_successful_items(self):
        with unittest.mock.patch.object(fetch, "direct_image", return_value=None), jobs.workspace(self.out) as tmp:
            found, _ = fetch.images(self.base + "photo.jpg", tmp)
            key = found[0][2]
            self.assertTrue(key.startswith("g:"))
            with jobs.workspace(self.out) as second:
                skipped, _ = fetch.images(self.base + "photo.jpg", second, saved={key})
                self.assertEqual(skipped, [])
                self.assertFalse(list((second / "gallery").glob("*.jpg")))

    def test_gallery_parallel_conversion_keeps_order_and_distinct_names(self):
        def gallery(*args, **kwargs):
            return [(self.web / "photo.jpg", "same", f"g:{i}") for i in range(8)], None

        with unittest.mock.patch.object(fetch, "images", side_effect=gallery):
            result = self.grab("page.html", "webp")
        names = ["same.webp", *[f"same ({i}).webp" for i in range(2, 9)]]
        self.assertEqual([f["name"] for f in result["files"]], names, result["error"])
        self.assertEqual(len({(self.out / p).read_bytes() for p in names}), 1)

    def test_playlist_expansion_skips_the_saved_track_after_a_reorder(self):
        first, second = self.base + "clip.mp4", self.base + "surround.mp4"
        source = self.web / "clip.mp4"
        items = {fetch._item_key({}, url): url for url in (second, first)}

        def download(url, *args, **kwargs):
            return source, {"webpage_url": url, "playlist_count": 2, "title": Path(url).stem}

        with unittest.mock.patch.object(fetch, "stream", side_effect=download) as stream:
            job = self.grab("clip.mp4", "flac")
            jid = next(i for i, j in jobs.public_jobs().items() if j == job)
            with unittest.mock.patch.object(fetch, "list_items", return_value=items):
                more = jobs.accept(jid, "everything")
                self.wait_until(lambda: jobs.JOBS[more]["status"] in jobs.ENDED and more not in jobs.THREADS)
            self.assertEqual([call.args[0] for call in stream.call_args_list], [first, second])
        self.assertEqual({p.name for p in self.out.iterdir()}, {"clip.flac", "surround.flac"})
        self.assertNotIn("everything", [o["id"] for o in jobs.JOBS[more]["offers"]])

    def test_covers(self):
        for name, fmt, has in (("clip.mp4", "mp4-h264", True), ("photo.jpg", "original", True), ("clip.mp4", "wav", False)):
            job = self.grab(name, fmt)
            self.assertEqual(bool(job["cover"]), has, name)

    def test_channel_opens_into_its_videos(self):
        video = lambda n: {"url": f"https://www.youtube.com/watch?v={n}"}  # noqa: E731
        page = {"entries": [{"webpage_url": "https://www.youtube.com/@x/videos", "entries": [video(1), video(2)]},
                            {"webpage_url": "https://www.youtube.com/@x/shorts", "entries": [video(2), video(3), None]}]}
        with unittest.mock.patch.object(tools, "run", return_value=(0, [json.dumps(page)])):
            self.assertEqual(list(fetch.list_items("https://www.youtube.com/@x", True).values()), [video(n)["url"] for n in (1, 2, 3)])
            self.assertEqual(list(fetch.list_items("https://www.youtube.com/@x", False).values()), ["https://www.youtube.com/@x"])

    def test_leftovers_of_a_crash_are_cleared(self):
        gone = subprocess.Popen(["true"])
        gone.wait()
        dead, alive, other = (self.out / n for n in (f".origo-{gone.pid}-abc", f".origo-{jobs.os.getpid()}-abc", ".origo-notes"))
        mine, orphan, old = (self.out / f".origo-part-{n}-0" for n in ("mine", "nobody", "old"))
        for d in (dead, alive, other, mine, orphan, old):
            d.mkdir()
        week = time.time() - jobs.PARTS_KEPT_FOR - 60
        jobs.os.utime(old, (week, week))
        known = {"request": {"work": "mine"}}, {"request": {"work": "old"}}
        with unittest.mock.patch.object(jobs, "JOBS", dict(enumerate(known))):
            jobs.clear_leftovers(self.out)
        self.assertEqual([d.exists() for d in (dead, alive, other, mine, orphan, old)], [False, True, True, True, False, False])

    def test_a_stopped_download_continues_where_it_stopped(self):
        whole = (self.web / "clip.mp4").read_bytes()
        part = self.out / ".origo-part-again-0"
        with self.assertRaises(tools.Stopped), jobs.workspace(self.out, keep="again-0") as tmp:
            (tmp / "media.mp4.part").write_bytes(whole[:len(whole) // 2])
            raise tools.Stopped
        self.assertTrue(part.is_dir())  # kept, so Try again can carry on
        Quiet.ranges.clear()
        jid = jobs.submit(self.base + "clip.mp4", "mp4-h264", str(self.out), clean("mp4-h264", {}), work="again")
        self.wait_until(lambda: jobs.public_jobs()[jid]["status"] in ("done", "error"))
        job = jobs.public_jobs()[jid]
        self.assertEqual(job["status"], "done", job["error"])
        self.assertIn(("clip.mp4", len(whole) // 2), Quiet.ranges)  # asked only for the second half
        self.assertFalse(part.exists())
        self.assertAlmostEqual(media.duration(media.probe(self.out / job["files"][0]["name"])), 2, delta=0.1)

    def test_batch_isolates_same_names_and_survives_a_failed_middle_url(self):
        urls = [self.base + n for n in ("a/song.wav", "missing.wav", "b/song.wav")]
        for i, name in enumerate(("a", "b")):
            folder = self.web / name
            folder.mkdir()
            ff("-f", "lavfi", "-i", f"sine=frequency={440 + i * 110}:r=48000:d=1", "-c:a", "pcm_s16le", str(folder / "song.wav"))
        items = {fetch._item_key({}, url): url for url in urls}
        with unittest.mock.patch.object(fetch, "list_items", return_value=items), \
                unittest.mock.patch.object(tools, "run", wraps=tools.run) as run:
            jid = jobs.submit(self.base, "flac", str(self.out), clean("flac", {"depth": "16"}), True)
            self.wait_until(lambda: jobs.JOBS[jid]["status"] in jobs.ENDED and jid not in jobs.THREADS)
        job = jobs.JOBS[jid]
        self.assertEqual(job["status"], "error")
        self.assertIn("2 of 3 saved", job["note"])
        self.assertEqual([f["item"] for f in job["files"]], list(items)[::2])
        self.assertEqual([f["name"] for f in job["files"]], ["song.flac", "song (2).flac"])
        self.assertEqual(sum(c.args[0][0] == "yt-dlp" for c in run.call_args_list), 1)
        for i, name in enumerate(("a", "b")):
            def samples(path):
                return subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(path), "-f", "s16le", "-"])
            self.assertEqual(samples(jobs.file_path(jid, i)), samples(self.web / name / "song.wav"))

    def test_cancel_batch_joins_helpers_and_keeps_only_matched_parts(self):
        urls = [self.base + n for n in ("clip.mp4", "surround.mp4")]
        items = {fetch._item_key({}, url): url for url in urls}
        started = threading.Event()

        def convert(*args, **kwargs):
            tools.run([sys.executable, "-c", "import time; print('ready',flush=True); time.sleep(30)"],
                      lambda line: started.set())

        with unittest.mock.patch.object(fetch, "list_items", return_value=items), \
                unittest.mock.patch.object(media, "convert", side_effect=convert):
            jid = jobs.submit(self.base, "flac", str(self.out), clean("flac", {}), True)
            try:
                self.assertTrue(started.wait(10))
            finally:
                jobs.cancel(jid)
            self.wait_until(lambda: jid not in jobs.THREADS, timeout=4)
        self.assertEqual(jobs.JOBS[jid]["status"], "cancelled")
        self.assertEqual(jobs.JOBS[jid]["files"], [])
        self.assertTrue(any(self.out.iterdir()))
        self.assertTrue(all(p.name in {f".origo-part-{jid}-{k}" for k in items} for p in self.out.iterdir()))
        jobs.clear([jid])
        self.assertFalse(any(self.out.iterdir()))

    def test_playlist_retry_skips_saved_and_never_reuses_a_different_clip(self):
        first, second, replacement = (self.base + n for n in ("clip.mp4", "silent.mp4", "surround.mp4"))
        a, b, c = (fetch._item_key({}, url) for url in (first, second, replacement))
        finish = jobs.finish

        def stop_second(jid, *args):
            if jobs.JOBS[jid]["files"]:
                jobs.cancel(jid)
                tools.check()
            return finish(jid, *args)

        with unittest.mock.patch.object(fetch, "list_items", return_value={a: first, b: second}), \
                unittest.mock.patch.object(jobs, "finish", side_effect=stop_second):
            jid = jobs.submit(self.base, "mp4-h264", str(self.out), {}, everything=True)
            self.wait_until(lambda: jobs.JOBS[jid]["status"] in jobs.ENDED and jid not in jobs.THREADS)
        self.assertEqual(jobs.JOBS[jid]["status"], "cancelled")
        self.assertTrue(any((self.out / f".origo-part-{jid}-{b}").glob("media-*.mp4")))
        with unittest.mock.patch.object(fetch, "list_items", return_value={a: first, c: replacement}), \
                unittest.mock.patch.object(fetch, "stream", wraps=fetch.stream) as stream:
            retry = jobs.retry(jid)
            self.wait_until(lambda: jobs.JOBS[retry]["status"] in jobs.ENDED and retry not in jobs.THREADS)
        self.assertEqual(jobs.JOBS[retry]["status"], "done", jobs.JOBS[retry]["error"])
        self.assertEqual([call.args[0] for call in stream.call_args_list], [replacement])
        self.assertEqual({p.name for p in self.out.iterdir()}, {"clip.mp4", "surround.mp4"})
        self.assertIsNotNone(media.probe(jobs.file_path(retry, 1))["audio"])
        self.assertEqual(len(jobs.public_jobs()[retry]["files"]), 2)

    def test_playlist_key_follows_media_across_url_changes(self):
        entry = {"ie_key": "Youtube", "id": "abc"}
        self.assertEqual(fetch._item_key(entry, "old"), fetch._item_key(entry, "new"))
        self.assertNotEqual(fetch._item_key(entry, "old"), fetch._item_key({**entry, "id": "xyz"}, "old"))
        generic = {"ie_key": "Generic", "id": "clip"}
        self.assertNotEqual(fetch._item_key(generic, "a/clip"), fetch._item_key(generic, "b/clip"))

    def test_same_workspace_tracks_the_actual_stream(self):
        with jobs.workspace(self.out) as tmp:
            old, _ = fetch.stream(self.base + "silent.mp4", "mp4-h264", tmp, {})
            new, _ = fetch.stream(self.base + "clip.mp4", "mp4-h264", tmp, {})
            self.assertNotEqual(old, new)
            self.assertIsNone(media.probe(old)["audio"])
            self.assertIsNotNone(media.probe(new)["audio"])
            data = new.read_bytes()
            half = len(data) // 2
            new.rename(new.with_suffix(".mp4.part")).write_bytes(data[:half])
            Quiet.ranges.clear()
            resumed, _ = fetch.stream(self.base + "clip.mp4", "mp4-h264", tmp, {})
            self.assertIn(("clip.mp4", half), Quiet.ranges)
            self.assertEqual(resumed.read_bytes(), data)

    def test_only_one_retry_after_worker_releases_files(self):
        running, release = threading.Event(), threading.Event()
        calls = []

        def stall(jid, *args):
            calls.append(jid)
            if len(calls) == 1:
                running.set()
                release.wait(5)
                tools.check()

        with unittest.mock.patch.object(jobs, "run_streams", side_effect=stall), ThreadPoolExecutor(max_workers=2) as pool:
            jid = jobs.submit(self.base, "wav", str(self.out), {})
            self.assertTrue(running.wait(3))
            jobs.cancel(jid)
            retries = [pool.submit(jobs.retry, jid) for _ in range(2)]
            try:
                with self.assertRaises(TimeoutError):
                    retries[0].result(0.1)
                self.assertEqual(calls, [jid])
            finally:
                release.set()
            ids = [r.result(3) for r in retries]
            self.assertEqual(ids.count(None), 1)
            again = next(i for i in ids if i)
            self.wait_until(lambda: jobs.JOBS[again]["status"] == "done")
        self.assertEqual(calls, [jid, again])
        self.assertNotIn(jid, jobs.JOBS)

    def test_clearing_a_stopped_download_deletes_its_parts(self):
        part = self.out / ".origo-part-gone-0"
        part.mkdir()
        request = {"local": False, "dir": str(self.out), "work": "gone"}
        with unittest.mock.patch.object(jobs, "JOBS", {"x": {"status": "cancelled", "request": request}}):
            jobs.clear(["x"])
        self.assertFalse(part.exists())

    def test_the_page_is_self_contained(self):
        html = app.page()
        self.assertNotRegex(html, r'(src|href)="(?!\$|data:)|fetch\(|localhost')
        self.assertIn("pywebviewready", html)

    def test_private_link_stays_out_of_the_page_and_exported_comment(self):
        name = "clip.mp4?signature=sample#position"
        with unittest.mock.patch.object(jobs, "JOBS", {}):
            job = self.grab(name, "mp4-h264")
            self.assertEqual(job["status"], "done", job["error"])
            self.assertEqual(job["url"], self.base + "clip.mp4")
            self.assertNotIn("signature", json.dumps(job))
            self.assertEqual(next(iter(jobs.JOBS.values()))["request"]["source"], self.base + name)
            output = self.out / job["files"][0]["name"]
            self.assertEqual(media.probe(output)["format"]["tags"]["comment"], job["url"])

    def test_display_links_and_errors_omit_private_parameters(self):
        link = "https://user@example.org:8443/file?a=sample#secret"
        self.assertEqual(fetch.public_link(link), "https://example.org:8443/file")
        self.assertEqual(fetch.friendly(["ERROR: failed " + link]), "failed https://example.org:8443/file")
        watch = "https://www.youtube.com/watch?v=abcdefghijk"
        self.assertEqual(fetch.public_link(watch + "&list=sample"), watch)
        self.assertEqual(fetch.public_link("https://[invalid"), "")

    def test_state_files_are_private_and_failed_writes_leave_no_parts(self):
        settings = self.out / "support" / "settings.json"
        with unittest.mock.patch.object(app, "SETTINGS_FILE", settings):
            app.save_settings({"notify": False})
            self.assertEqual(settings.stat().st_mode & 0o777, 0o600)
            settings.chmod(0o644)
            self.assertFalse(app.load_settings()["notify"])
            self.assertEqual(settings.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(TypeError):
                app.save_settings({"choices": {"bad": object()}})
            self.assertEqual(list(settings.parent.iterdir()), [settings])
            self.assertFalse(app.load_settings()["notify"])
        with jobs.workspace(self.out, keep="abc-0") as folder:
            self.assertEqual(folder.stat().st_mode & 0o777, 0o700)

    def test_history_writes_coalesce_and_do_not_block_the_queue(self):
        writing, release = threading.Event(), threading.Event()

        def write(path, data):
            writing.set()
            release.wait(3)

        with unittest.mock.patch.multiple(jobs, JOBS={}, _history=self.out / "history.json"), \
                unittest.mock.patch.object(jobs.storage, "write_json", side_effect=write) as writes:
            with jobs.LOCK:
                for i in range(205):
                    jobs.JOBS[str(i)] = dict(status="done", files=[], offers=[])
                    jobs._schedule_history()
            self.assertTrue(writing.wait(3))
            try:
                self.assertTrue(jobs.LOCK.acquire(timeout=0.3))
                jobs.LOCK.release()
                self.assertEqual(writes.call_count, 1)
                self.assertEqual(list(writes.call_args.args[1]), [str(i) for i in range(5, 205)])
            finally:
                release.set()
                with jobs._history_writer:
                    pass

    def test_history_comes_back_and_can_be_retried_and_cleared(self):
        here = self.out / "support"
        with unittest.mock.patch.multiple(jobs, JOBS={}, _history=None, _covers=jobs._covers):
            here.mkdir()
            jobs.open_history(here)
            self.assertTrue(self.grab("clip.mp4", "mp4-h265")["cover"])
            self.assertEqual(self.grab("silent.mp4", "wav", local=True)["status"], "error")
            history = here / "history.json"
            # Both jobs can finish before the first coalesced write creates the file.
            self.wait_until(lambda: history.is_file() and len(json.loads(history.read_text())) == 2)
            self.assertEqual(history.stat().st_mode & 0o777, 0o600)
            self.assertEqual((here / "covers").stat().st_mode & 0o777, 0o700)
            saved = list(jobs.public_jobs().items())
            legacy = json.loads(history.read_text())
            legacy[saved[0][0]]["url"] += "?private=example"
            history.write_text(json.dumps(legacy))
            (here / "covers" / "unrelated.jpg").touch()
            jobs.JOBS.clear()
            jobs.open_history(here)  # as the next launch does
            self.assertEqual(list(jobs.public_jobs().items()), saved)
            done, failed = (i for i, _ in saved)
            self.assertTrue(jobs.file_path(done, 0) and jobs.cover_path(done))
            self.assertIsNone(jobs.retry(done))
            again = jobs.retry(failed)
            self.wait_until(lambda: jobs.public_jobs()[again]["status"] == "error" and not jobs.THREADS)
            self.assertNotIn(failed, jobs.JOBS)
            kept = jobs.file_path(done, 0)
            jobs.clear([done, again])
            self.assertEqual((jobs.JOBS, [p.name for p in (here / "covers").iterdir()], kept.is_file()), ({}, ["unrelated.jpg"], True))

    def wait_until(self, ready, timeout=15):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if ready():
                return
            time.sleep(0.05)
        self.fail("Took too long")

    def test_updates_wait_for_jobs_and_hold_new_ones(self):
        calls, state = [], dict(update.state)

        def brew(*args, timeout=0):
            if args[0] == "info":
                self.assertEqual(args[1:], ("--formula", "--json=v2", "yt-dlp"))
            calls.append(args[0])
            if args[0] == "upgrade":
                self.assertFalse(jobs.THREADS or jobs.READY.is_set())
            return {"list": "yt-dlp 1\norigo 1.0.0\n", "--repository": "/nowhere",
                    "info": json.dumps({"formulae": [{"name": "yt-dlp", "full_name": "yt-dlp", "outdated": True,
                                                      "pinned": False, "versions": {"stable": "2"}, "revision": 0}]})}.get(args[0], "")
        with unittest.mock.patch.object(update, "brew", brew), unittest.mock.patch.dict(jobs.THREADS, {"busy": 0}):
            self.enterContext(unittest.mock.patch.object(tools, "APP", None))
            t = threading.Thread(target=update.check, args=(True,))
            t.start()
            self.wait_until(lambda: update.state["status"] == "updating")
            self.assertNotIn("upgrade", calls)
            with jobs.FINISHED:
                jobs.THREADS.clear()
                jobs.FINISHED.notify_all()
            t.join(5)
        self.assertEqual((update.state["status"], update.state["text"], jobs.READY.is_set()),
                         ("idle", "The downloaders are up to date.", True))
        self.assertIn("upgrade", calls)
        update.state.update(state)

    def test_updater_checks_the_published_tap_and_respects_pins(self):
        app_info = dict(name="origo", full_name=update.ORIGO, outdated=True, pinned=False, versions={"stable": "1.1.0"}, revision=0)
        data = {"formulae": [app_info, {**app_info, "full_name": "local/origo/origo"},
                             {**app_info, "name": "yt-dlp", "full_name": "yt-dlp", "pinned": True}]}
        with unittest.mock.patch.object(update, "brew", return_value=json.dumps(data)) as brew:
            self.assertEqual(update.outdated([]), [])
            self.assertEqual(update.outdated(["origo", "yt-dlp"]), [{"name": "origo", "version": "1.1.0"}])
            brew.assert_called_once_with("info", "--formula", "--json=v2", update.ORIGO, "yt-dlp")

    def test_only_finished_unchanged_queue_rows_are_cached(self):
        row = {"status": "done", "offers": [], "files": [{"name": "song", "path": "/private", "item": "hidden"}],
               "request": {"source": "private"}}
        rows = {"a": row, "b": {**row, "status": "converting"}, "c": {**row, "offers": [{"id": "all"}]}}
        with unittest.mock.patch.object(jobs, "JOBS", rows):
            api = app.Api()
            self.assertEqual(api.jobs()[0][1]["files"], [{"name": "song"}])
            known = dict(api.jobs(["a", "b", "c", "gone"]))
            self.assertEqual(list(known), list(rows))
            self.assertIsNone(known["a"])
            self.assertEqual(known["b"]["status"], "converting")
            self.assertTrue(known["c"]["offers"])

    def test_names(self):
        self.assertEqual(jobs.safe_name("AC/DC: Live\n"), "AC-DC- Live")
        self.assertEqual(jobs.safe_name("../../etc"), "-..-etc")
        self.assertEqual(jobs.safe_name("..."), "Untitled")
        self.assertLessEqual(len(jobs.safe_name("日本語" * 99).encode()), 150)

    def test_links(self):
        self.assertEqual(app.parse_links("https://a.co/1\n\n https://b.co/2 https://a.co/1"),
                         (["https://a.co/1", "https://b.co/2"], []))
        self.assertEqual(app.parse_links("--exec=x file:///etc/passwd")[0], [])

    def test_logins_are_off_unless_chosen(self):
        self.assertEqual(fetch._cookies(None), [])
        self.assertEqual(fetch._cookies("--exec"), [])
        self.assertEqual(fetch._cookies("safari"), ["--cookies-from-browser", "safari"])

    def test_colour_and_depth_survive_h265(self):
        src = self.web / "hdr.mp4"
        ff("-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=1", "-vf", "setparams=color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc",
           "-c:v", "libsvtav1", "-pix_fmt", "yuv420p10le", str(src))
        v = media.probe(self.saved("hdr.mp4", "mp4-h265"))["video"]
        self.assertEqual((v["profile"], v["color_transfer"], v["color_primaries"], v["color_space"]),
                         ("Main 10", "smpte2084", "bt2020", "bt2020nc"))
        v = media.probe(self.saved("hdr.mp4", "mp4-h264"))["video"]  # H.264 becomes SDR
        self.assertEqual((v["pix_fmt"], v["color_transfer"], v["color_primaries"], v["color_space"]),
                         ("yuv420p", "bt709", "bt709", "bt709"))



def stream_info(name, **extra):
    return {"format_id": name, "url": "http://127.0.0.1/x", "ext": "mp4", "vcodec": "none", **extra}


def source_info(formats, item="x"):
    return {"id": item, "title": item, "extractor": "test", "extractor_key": "Generic", "duration": 2,
            "webpage_url": "http://127.0.0.1/", "formats": formats}


class FormatSelection(unittest.TestCase):
    def selected(self, fmt, *cases, **opts):
        # One offline extraction per case, in the same process like Origo's playlist batches.
        with tempfile.TemporaryDirectory() as tmp:
            meta = Path(tmp) / "info.json"
            meta.write_text(json.dumps([source_info(formats, str(i)) for i, formats in enumerate(cases)]))
            run = subprocess.run(["yt-dlp", "--ignore-config", "--simulate", "--load-info-json", str(meta),
                                  *selection(fmt, clean(fmt, opts)), "--print", "format_id"], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        return run.stdout.splitlines()

    def test_quality_precedes_output_codec_for_all_downloads(self):
        streams = [stream_info("opus-low", acodec="opus", audio_channels=2, abr=129),
                   stream_info("aac-low", acodec="mp4a.40.2", audio_channels=2, abr=128),
                   stream_info("surround", acodec="aac", audio_channels=6, abr=388),
                   stream_info("hd", vcodec="avc1.64002A", acodec="none", width=1920, height=1080, tbr=3000),
                   stream_info("vp9", vcodec="vp9", acodec="none", width=3840, height=2160, tbr=18000),
                   stream_info("av1", vcodec="av01.0.13M.08", acodec="none", width=3840, height=2160, tbr=8000)]
        better = [*streams, stream_info("aac-high", acodec="mp4a.40.2", abr=256, audio_channels=2)]
        lossless = [*better, stream_info("master", acodec="fLaC", abr=110, audio_channels=2)]
        video = {"mp4-h264": "vp9+", "mp4-h265": "vp9+", "mp4-av1": "av1+", "webm": "vp9+", "mov-prores": "av1+"}
        for fmt, spec in FORMATS.items():
            if spec["kind"] not in ("video", "audio") or fmt == "gif":
                continue
            with self.subTest(fmt):
                self.assertEqual(self.selected(fmt, streams, better, lossless),
                                 [video.get(fmt, "") + name for name in ("opus-low", "aac-high", "master")])
        self.assertEqual(self.selected("gif", lossless, resolution=1080), ["hd"])
        hevc = stream_info("hevc", vcodec="hev1", acodec="none", width=3840, height=2160, tbr=12000)
        self.assertEqual(self.selected("mp4-h265", [*lossless, hevc]), ["hevc+master"])
        self.assertEqual(self.selected("mp4-h264", lossless, resolution=1080, surround=True), ["hd+surround"])
        self.assertEqual(self.selected("m4a", lossless, surround=True), ["surround"])

    def test_lossless_sources_and_quality_ties(self):
        aac = stream_info("audio-a", acodec="mp4a.40.2", abr=160)
        opus = stream_info("audio-b", acodec="opus", abr=160)
        variants = [stream_info("master", acodec=codec) for codec in ("flac", "alac", "pcm_s16le", "pcm_f32be", "wavpack", "truehd")]
        variants.extend(stream_info("master", ext=ext) for ext in ("wav", "aiff", "flac"))
        self.assertEqual(self.selected("m4a", *([aac, v] for v in variants)), ["master"] * len(variants))
        self.assertEqual(self.selected("m4a", [opus, aac]), ["audio-a"])
        self.assertEqual(self.selected("opus", [opus, aac]), ["audio-b"])
        cd = stream_info("cd", acodec="flac", asr=44100, audio_bit_depth=16)
        high = stream_info("high", acodec="alac", asr=96000, audio_bit_depth=24)
        self.assertEqual(self.selected("flac", [cd, high], [cd, {**high, "asr": 44100, "audio_bit_depth": 16}]), ["high", "cd"])

    def test_muxed_tracks_language_and_missing_bitrates(self):
        video = stream_info("main", vcodec="h264", acodec="aac", width=1920, height=1080, abr=128, tbr=10000)
        master = stream_info("alternate", vcodec="h264", acodec="alac", width=320, height=180, tbr=800)
        opus = stream_info("separate", acodec="opus", abr=256)
        self.assertEqual(self.selected("wav", [video, opus], [video, opus, master]), ["separate", "alternate"])
        self.assertEqual(self.selected("mp4-h264", [video, opus], [video, opus, master], [video, {**opus, "abr": 96}]),
                         ["main+separate", "main+alternate", "main"])
        original = {**opus, "language": "en", "language_preference": 10}
        dub = {**master, "format_id": "dub", "language": "fr", "language_preference": -1}
        self.assertEqual(self.selected("wav", [original, dub], [original, dub, {**master, "language": "en"}]),
                         ["separate", "alternate"])
        low = stream_info("low", quality=1, acodec="aac")
        high = stream_info("high", quality=3, acodec="opus")
        self.assertEqual(self.selected("m4a", [low, high], [{**low, "abr": 130}, {**high, "abr": 129}, {**video, "quality": 9}],
                                       [video, stream_info("estimate", acodec="opus", filesize=64000)]),
                         ["high", "high", "estimate"])

    def test_previews_and_unknown_bitrates_never_win(self):
        full = stream_info("full", acodec="mp3", abr=128, quality=-1)
        preview = stream_info("preview", acodec="aac", abr=256, quality=5, preference=-10)
        slower = stream_info("slower", acodec="flac", preference=-1)
        self.assertEqual(self.selected("mp3", [full, preview], [full, {**preview, "acodec": "flac"}], [full, slower]),
                         ["full", "full", "slower"])
        video = stream_info("main", vcodec="h264", acodec="aac", width=1920, height=1080, tbr=5000)
        poor = stream_info("poor", acodec="aac", abr=48)
        self.assertEqual(self.selected("mp4-h264", [video, poor], [video, {**poor, "acodec": "flac"}]), ["main", "main+poor"])

    def test_the_users_own_plugins_still_load(self):
        self.assertNotIn("--no-plugin-dirs", selection("wav", {}))

    def test_copy_compatible_audio_and_only_downmix_when_needed(self):
        for fmt, codec in (("m4a", "aac"), ("opus", "opus"), ("mp3", "mp3"), ("webm", "opus"),
                           ("webm", "vorbis"), ("mp4-h264", "aac"), ("mp4-h265", "alac")):
            with self.subTest(fmt):
                track = {"codec_name": codec, "sample_rate": "48000", "channels": 2}
                self.assertEqual(media._audio_args(fmt, track, {}), ["-c:a", "copy"])
                wide = {**track, "channels": 6}
                self.assertIn("-ac", media._audio_args(fmt, wide, {}))
                if fmt != "mp3":
                    self.assertEqual(media._audio_args(fmt, wide, {"surround": True}), ["-c:a", "copy"])


if __name__ == "__main__":
    unittest.main()
