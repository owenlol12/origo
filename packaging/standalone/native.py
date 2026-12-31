"""Build the native tools inside the standalone app from pinned sources: ffmpeg, ffprobe, cwebp and js.

Everything targets macOS 14 on Apple silicon and lands in one folder that can be moved anywhere. Run it with the Python
from packaging/standalone/build.sh, which also provides cmake, meson, ninja and pkgconf.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCES = {s["name"].split()[0].lower(): s for s in json.loads((HERE / "sources.json").read_text())}
TARGET = "14.0"
JOBS = str(os.cpu_count() or 4)
FLAGS = f"-arch arm64 -mmacosx-version-min={TARGET} -Werror=unguarded-availability-new"

# Origo's encoders and filters, plus the ones ffmpeg inserts by itself. Every native decoder, demuxer, muxer, parser
# and protocol stays, so the standalone app opens the same files as Homebrew's build. libx265, libvmaf, OpenSSL, ffplay
# and capture devices are left out. Origo encodes H.265 with VideoToolbox and TLS uses macOS.
ENCODERS = ("prores_videotoolbox,hevc_videotoolbox,h264_videotoolbox,libx264,libsvtav1,libvpx_vp9,gif,png,mjpeg,"
            "aac,aac_at,alac,flac,libopus,libmp3lame,pcm_s16le,pcm_s24le,pcm_f32le,pcm_s16be,pcm_s24be,"
            "rawvideo,wrapped_avframe,srt,ass,ssa,movtext,webvtt")
FILTERS = ("scale,scale_vt,crop,fps,format,hwupload,hwdownload,split,drawbox,overlay,palettegen,paletteuse,aresample,"
           "aformat,anull,null,copy,trim,atrim,setpts,asetpts,transpose,transpose_vt,hflip,vflip,rotate,setsar,"
           "sidedata,asidedata,concat,channelmap,astats")


def download(cache, *parts):
    """Fetch the sources for these parts of the build, and check each one."""
    cache.mkdir(parents=True, exist_ok=True)

    def fetch(item):
        path = cache / item["url"].rsplit("/", 1)[1]
        if not path.exists() or digest(path) != item["sha256"]:
            part = path.with_name(path.name + ".part")
            # The portable Python has no trusted certificates of its own. curl uses the ones in macOS.
            subprocess.run(["/usr/bin/curl", "-fsSL", "--retry", "3", "-o", str(part), item["url"]], check=True)
            if digest(part) != item["sha256"]:
                part.unlink()
                raise SystemExit(f"{item['name']} doesn't match its checksum.")
            part.replace(path)
        return path
    items = [s for s in SOURCES.values() if s["part"] in parts]
    with ThreadPoolExecutor(6) as pool:
        return dict(zip([s["name"].split()[0].lower() for s in items], pool.map(fetch, items), strict=True))


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def unpack(archive, folder):
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    with tarfile.open(archive) as tar:
        tar.extractall(folder, filter="data")
    return next(folder.iterdir())


class Build:
    def __init__(self, work, cache):
        self.work, self.prefix, self.archives = work, work / "prefix", download(cache, "native")
        # Paths go through the environment, never the command line. FFmpeg stores its configure line in the binary.
        self.env = {
            "PATH": f"{self.prefix / 'bin'}:{Path(sys.executable).parent}:/usr/bin:/bin:/usr/sbin:/sbin",
            "HOME": str(work), "LC_ALL": "C",
            "TMPDIR": os.environ.get("TMPDIR", "/tmp"), "MACOSX_DEPLOYMENT_TARGET": TARGET, "CC": "clang", "CXX": "clang++",
            "PKG_CONFIG_LIBDIR": str(self.prefix / "lib/pkgconfig"), "CPATH": str(self.prefix / "include"),
            "LIBRARY_PATH": str(self.prefix / "lib"), "ZERO_AR_DATE": "1"}
        # Codec libraries put file names in their assertions. FFmpeg already builds with relative ones.
        self.flags = f"{FLAGS} -ffile-prefix-map={work}=."
        if "DEVELOPER_DIR" in os.environ:
            self.env["DEVELOPER_DIR"] = os.environ["DEVELOPER_DIR"]

    def source(self, name):
        return unpack(self.archives[name], self.work / "src" / name)

    def run(self, folder, *cmd, **env):
        log = self.work / f"{folder.relative_to(self.work / 'src').parts[0]}.log"
        with log.open("ab") as out:
            if subprocess.run([str(c) for c in cmd], cwd=folder, env={**self.env, **env}, stdout=out,
                              stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL).returncode:
                tail = "\n".join(log.read_text(errors="replace").splitlines()[-40:])
                raise SystemExit(f"{folder.name} failed: {' '.join(map(str, cmd))}\n{tail}")

    def configure(self, name, *args, **env):
        src = self.source(name)
        self.run(src, "./configure", f"--prefix={self.prefix}", *args, CFLAGS=f"-O3 {self.flags}", **env)
        self.run(src, "make", f"-j{JOBS}")
        self.run(src, "make", "install")
        return src

    def x264(self):
        src = self.source("x264")
        self.run(src, "./configure", f"--prefix={self.prefix}", "--enable-static", "--enable-pic", "--disable-cli",
                 "--bit-depth=8", "--chroma-format=420", f"--extra-cflags={self.flags}")
        self.run(src, "make", f"-j{JOBS}", "install-lib-static")

    def vpx(self):
        src = self.source("libvpx")
        self.run(src, "./configure", f"--prefix={self.prefix}", "--target=arm64-darwin23-gcc", "--enable-pic",
                 "--disable-vp8", "--disable-vp9-decoder", "--enable-vp9-highbitdepth", "--enable-runtime-cpu-detect",
                 "--disable-examples", "--disable-tools", "--disable-docs", "--disable-unit-tests",
                 f"--extra-cflags={self.flags}")
        config = src / "vpx_config.c"  # it repeats the command above, with this Mac's paths, inside the library
        config.write_text(re.sub(r'cfg = ".*";', 'cfg = "";', config.read_text()))
        self.run(src, "make", f"-j{JOBS}")
        self.run(src, "make", "install")

    def dav1d(self):
        src = self.source("dav1d")
        args = [f"-Dc_args={self.flags}", "-Ddefault_library=static", "-Dbuildtype=release", "-Denable_tools=false",
                "-Denable_tests=false", f"--prefix={self.prefix}", "--libdir=lib"]
        self.run(src, "meson", "setup", "build", *args)
        self.run(src, "ninja", "-C", "build", "install")

    def svt(self):
        src = self.source("svt-av1")
        self.run(src, "cmake", "-G", "Ninja", "-B", "out", "-DCMAKE_BUILD_TYPE=Release", "-DBUILD_SHARED_LIBS=OFF",
                 "-DBUILD_APPS=OFF", "-DBUILD_TESTING=OFF", f"-DCMAKE_INSTALL_PREFIX={self.prefix}",
                 "-DCMAKE_INSTALL_LIBDIR=lib", "-DCMAKE_OSX_ARCHITECTURES=arm64",
                 f"-DCMAKE_OSX_DEPLOYMENT_TARGET={TARGET}",
                 f"-DCMAKE_C_FLAGS={self.flags}", f"-DCMAKE_CXX_FLAGS={self.flags}")
        self.run(src, "ninja", "-C", "out", "install")

    def cwebp(self):
        self.configure("libpng", "--disable-shared", "--disable-tests", "--disable-tools")
        self.configure("libwebp", "--disable-shared", "--disable-gl", "--disable-sdl", "--disable-jpeg", "--disable-tiff",
                       "--disable-gif", "--disable-wic", "--disable-libwebpmux",
                       LIBS="-lz")  # which a static libpng needs

    def js(self):
        folder = self.work / "src/js"
        folder.mkdir(parents=True, exist_ok=True)
        self.run(folder, "clang", *f"-O2 -Wall {self.flags} -framework JavaScriptCore".split(), HERE / "js.c",
                 "-o", self.prefix / "bin/js")

    def ffmpeg(self):
        src = self.source("ffmpeg")
        self.run(src, "./configure", "--prefix=/origo", "--install-name-dir=@loader_path", "--cc=clang", "--arch=arm64",
                 f"--extra-cflags={FLAGS}", "--pkg-config=pkgconf", "--pkg-config-flags=--static", "--enable-gpl",
                 "--enable-shared", "--disable-static", "--disable-autodetect", "--disable-doc", "--disable-debug",
                 "--disable-ffplay", "--disable-avdevice", "--enable-pthreads", "--enable-audiotoolbox",
                 "--enable-videotoolbox", "--enable-securetransport", "--enable-zlib", "--enable-bzlib", "--enable-iconv",
                 "--extra-libs=-liconv", "--enable-lzma", "--enable-libx264", "--enable-libsvtav1", "--enable-libvpx",
                 "--enable-libdav1d", "--enable-libopus", "--enable-libmp3lame",
                 "--disable-encoders", f"--enable-encoder={ENCODERS}",
                 "--disable-filters", f"--enable-filter={FILTERS}")
        self.run(src, "make", f"-j{JOBS}")
        self.run(src, "make", "install", f"DESTDIR={self.work / 'ffmpeg'}")

    def all(self, out):
        (self.prefix / "bin").mkdir(parents=True, exist_ok=True)
        steps = [self.x264, self.vpx, self.dav1d, self.svt, self.cwebp, self.js,
                 lambda: self.configure("lame", "--disable-shared", "--disable-frontend", "--disable-decoder"),
                 lambda: self.configure("opus", "--disable-shared", "--disable-doc", "--disable-extra-programs"),
                 lambda: self.configure("xz", "--disable-shared", "--disable-xz", "--disable-xzdec", "--disable-lzmadec",
                                        "--disable-lzmainfo", "--disable-lzma-links", "--disable-scripts", "--disable-doc")]
        with ThreadPoolExecutor(3) as pool:  # each one already uses every core
            for step in [pool.submit(s) for s in steps]:
                step.result()
        self.ffmpeg()
        self.collect(out)

    def collect(self, out):
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)
        built = self.work / "ffmpeg/origo"
        files = [built / "bin/ffmpeg", built / "bin/ffprobe", self.prefix / "bin/cwebp", self.prefix / "bin/js"]
        # Keep only the names other binaries load, such as libavcodec.63.dylib.
        files += [p for p in (built / "lib").glob("*.dylib") if p.name.count(".") == 2]
        for file in files:
            shutil.copy(file, out / file.name)
            subprocess.run(["strip", "-x" if file.suffix == ".dylib" else "-Sx", out / file.name], check=True,
                           stderr=subprocess.DEVNULL)
            subprocess.run(["codesign", "--force", "--sign", "-", out / file.name], check=True, stderr=subprocess.DEVNULL)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    Build(args.work.resolve(), args.cache.resolve()).all(args.out.resolve())


if __name__ == "__main__":
    main()
