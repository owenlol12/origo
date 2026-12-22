"""Finish the standalone app: add its helpers, updater and licences, sign it, check it and make the disk image.

Run by build.sh. Without ORIGO_TEAM the result is signed for testing on this Mac only.
"""
import argparse
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from datetime import datetime
from importlib import metadata
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT)]

import native  # noqa: E402

from origo import __version__, downloaders, tools, update  # noqa: E402

TEAM = os.environ.get("ORIGO_TEAM")  # a developer team that Xcode is signed in to
MACHO = (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe")
REPO = "https://github.com/owenlol12/origo"
LSREGISTER = ("/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/"
              "lsregister")


def run(*cmd, **options):
    return subprocess.run([str(c) for c in cmd], check=True, text=True, capture_output=True, **options).stdout


def is_macho(path):
    if path.is_symlink() or not path.is_file():
        return False
    with path.open("rb") as file:
        return file.read(4) in MACHO


# ---------- contents ----------

def assemble(app, work, files):
    contents = app / "Contents"
    shutil.copytree(work / "helpers", contents / "Helpers")

    folder = contents / "Resources/downloaders"
    folder.mkdir()
    version = lambda name: native.SOURCES[name]["version"]  # noqa: E731
    downloaders.pack([files["yt-dlp"], files["yt-dlp-ejs"]], folder / f"yt-dlp-{version('yt-dlp')}.zip")
    downloaders.pack([files["gallery-dl"]], folder / f"gallery-dl-{version('gallery-dl')}.zip")

    with tempfile.TemporaryDirectory(dir=work) as temp:
        with tarfile.open(files["sparkle"]) as tar:
            tar.extractall(temp, filter="data")
        sparkle = contents / "Frameworks/Sparkle.framework"
        run("ditto", "--arch", "arm64", Path(temp) / "Sparkle.framework", sparkle)
        # The XPC services are for sandboxed apps, and headers are for building.
        for name in ("XPCServices", "Headers", "PrivateHeaders", "Modules"):
            (sparkle / name).unlink()
            shutil.rmtree(sparkle / "Versions/B" / name)
        # Origo is in English and shows updates in its own window.
        for language in (sparkle / "Versions/B").rglob("*.lproj"):
            if language.name not in ("Base.lproj", "en.lproj"):
                shutil.rmtree(language)
        shutil.copy(Path(temp) / "LICENSE", work / "sparkle-license.txt")
    thin(app)
    notices(contents / "Resources/licenses", work, files)


def thin(app):
    """Universal wheels carry Intel code this app never runs. Symbols only help debuggers."""
    for path in filter(is_macho, app.rglob("*")):
        if "arm64" not in (found := run("lipo", "-archs", path).split()):
            raise SystemExit(f"{path.name} has no arm64 code.")
        if len(found) > 1:
            run("lipo", path, "-thin", "arm64", "-output", path)
        # The two programs carry their Python code after the Mach-O data, where strip would cut it off.
        if path.parent.name != "MacOS" and "Sparkle.framework" not in path.parts:
            subprocess.run(["strip", "-x", str(path)], capture_output=True)


def notices(folder, work, files):
    """One licence file for each part, and an index of what's included and where its source is."""
    folder.mkdir()
    rows = []

    def add(name, version, licence, link, texts):
        file = re.sub(r"[^A-Za-z0-9.-]+", "-", name) + ".txt"
        if not texts:
            raise SystemExit(f"{name} has no licence text.")
        (folder / file).write_text("\n\n".join(t.strip() for t in texts) + "\n")
        rows.append(f"{name} {version}\n    {licence}\n    {link}\n    {file}\n")

    for source in native.SOURCES.values():
        if source["part"] == "native":
            with tarfile.open(files[source["name"].split()[0].lower()]) as tar:
                top = tar.next().name.split("/")[0]
                texts = [tar.extractfile(f"{top}/{n}").read().decode("utf-8", "replace") for n in source["notices"]]
            add(source["name"], source["version"], source["license"], source["url"], texts)
    part = lambda name: native.SOURCES[name]  # noqa: E731
    add("Sparkle", part("sparkle")["version"], "MIT and others", "https://github.com/sparkle-project/Sparkle",
        [(work / "sparkle-license.txt").read_text()])
    texts = [f"{p.stem.removeprefix('python-')}\n\n{p.read_text()}" for p in sorted((HERE / "licenses").glob("python-*.txt"))]
    add("Python", part("python")["version"], "PSF-2.0, with the libraries listed in the file",
        "https://github.com/astral-sh/python-build-standalone", texts)
    from zipfile import ZipFile
    for name in ("yt-dlp", "yt-dlp-ejs", "gallery-dl"):
        with ZipFile(files[name]) as wheel:
            texts = [wheel.read(n).decode() for n in wheel.namelist()
                     if re.search(r"dist-info/(licenses/)?(LICEN[CS]E|COPYING)[^/]*$", n)]
        add(name, part(name)["version"], part(name)["license"], f"https://pypi.org/project/{name}/", texts)
    # The rest of the first group in requirements.txt goes into the app with PyInstaller's launcher.
    shipped = (HERE / "requirements.txt").read_text().split("\n\n")[0]
    for name in [*re.findall(r"^([\w-]+)==", shipped, re.M), "pyinstaller"]:
        package = metadata.distribution(name)
        texts = [Path(package.locate_file(f)).read_text(errors="replace") for f in package.files or ()
                 if re.search(r"(LICEN[CS]E|COPYING|NOTICE)[^/]*$", str(f), re.I) and not str(f).endswith((".py", ".pyc"))]
        extra = HERE / "licenses" / ("pyobjc.txt" if name.startswith("pyobjc") else f"{name}.txt")
        if not texts and extra.exists():
            texts = [extra.read_text()]
        if name == "curl_cffi":  # its one library has all of these inside
            texts += [f"{n}\n\n{(HERE / 'licenses' / f'{n}.txt').read_text()}"
                      for n in ("curl-impersonate", "curl", "boringssl", "nghttp2", "nghttp3", "ngtcp2", "brotli",
                                "python-zstd", "python-zlib")]
        m = package.metadata
        licence = m.get("License-Expression") or next(
            (c.rsplit(" :: ", 1)[1] for c in m.get_all("Classifier", []) if c.startswith("License ::")), m.get("License", ""))
        add(name, package.version, licence.splitlines()[0], f"https://pypi.org/project/{name}/", texts)
    (folder / "README.txt").write_text(
        f"Origo {__version__} is under the MIT licence, in LICENSE one folder up.\n\n"
        "It comes with the separate works below, each under its own licence. Origo runs FFmpeg, cwebp, yt-dlp and\n"
        "gallery-dl as separate programs. FFmpeg is built with x264, which makes that build GPL-2.0-or-later.\n\n"
        f"The exact source of the GPL and LGPL parts is in Origo-{__version__}-sources.tar, next to the app's download at\n"
        f"{REPO}/releases/tag/v{__version__}. The scripts that build them are in packaging/standalone in Origo's own source.\n\n"
        + "\n".join(sorted(rows, key=str.lower)))


# ---------- signing ----------

def sign(app):
    """Inside out, as Apple and Sparkle ask. --deep would give every part the same entitlements."""
    contents = app / "Contents"
    sparkle = contents / "Frameworks/Sparkle.framework"
    nested = [sparkle / "Versions/B/Autoupdate", sparkle / "Versions/B/Updater.app", sparkle]
    loose = [p for p in contents.rglob("*") if is_macho(p) and "Sparkle.framework" not in p.parts
             and p != contents / "MacOS/Origo"]
    frameworks = [p for p in (contents / "Frameworks").glob("*.framework") if p != sparkle]
    js = contents / "Helpers/js"
    loose.remove(js)
    for paths in (loose, [js], *([p] for p in (*frameworks, *nested, app))):
        # JavaScriptCore needs this to compile. Nothing else in the app does.
        wanted = {"com.apple.security.cs.allow-jit": True} if paths == [js] else {}
        if not TEAM:  # without a team, macOS can't tell that the libraries belong to the app
            wanted["com.apple.security.cs.disable-library-validation"] = True
        with tempfile.NamedTemporaryFile(suffix=".plist") as entitlements:
            entitlements.write(plistlib.dumps(wanted))
            entitlements.flush()
            run("codesign", "--force", "--sign", "-", "--options", "runtime",
                *(["--entitlements", entitlements.name] if wanted else []), *paths)
    run("codesign", "--verify", "--deep", "--strict", app)


def notarize(app, work):
    """Xcode replaces every signature with a Developer ID one, sends the app to Apple and fetches it with its ticket.

    The certificate's key stays with Apple, and Xcode's own sign-in is used, so no key or password is needed here.
    """
    folder = work / "notarize"
    shutil.rmtree(folder, ignore_errors=True)
    archive, options = folder / "Origo.xcarchive", folder / "options.plist"
    (archive / "Products/Applications").mkdir(parents=True)
    run("ditto", app, archive / "Products/Applications/Origo.app")
    (archive / "Info.plist").write_bytes(plistlib.dumps({
        "ApplicationProperties": {"ApplicationPath": "Applications/Origo.app", "Architectures": ["arm64"], "Team": TEAM,
                                  "CFBundleIdentifier": update.BUNDLE_ID, "CFBundleShortVersionString": __version__,
                                  "CFBundleVersion": __version__, "SigningIdentity": ""},
        "ArchiveVersion": 2, "CreationDate": datetime.now(), "Name": "Origo", "SchemeName": "Origo"}))
    options.write_bytes(plistlib.dumps({"method": "developer-id", "signingStyle": "automatic", "destination": "upload",
                                        "teamID": TEAM}))
    env = {"DEVELOPER_DIR": "/Applications/Xcode.app/Contents/Developer", **os.environ}

    def xcode(*args):
        return subprocess.run(["xcrun", "xcodebuild", *map(str, args), "-archivePath", str(archive),
                               "-exportPath", str(folder / "out")], env=env, capture_output=True, text=True)
    sent = xcode("-exportArchive", "-exportOptionsPlist", options, "-allowProvisioningUpdates")
    if sent.returncode:
        raise SystemExit("Xcode couldn't sign and send the app:\n" + sent.stderr[-2000:])
    print("Sent to Apple. Waiting for the result.", flush=True)
    deadline = time.monotonic() + 24 * 3600  # minutes as a rule, but a new developer account can wait for hours
    while (ready := xcode("-exportNotarizedApp")).returncode:
        if time.monotonic() > deadline or not re.search(r"in.progress|not.*(ready|finished|complete)|processing|pending",
                                                         ready.stdout + ready.stderr, re.I):
            raise SystemExit("Apple didn't notarize the app:\n" + (ready.stdout + ready.stderr)[-2000:])
        time.sleep(20)
    shutil.rmtree(app)
    run("ditto", folder / "out/Origo.app", app)
    run("xcrun", "stapler", "validate", app)
    run("spctl", "--assess", "--type", "execute", app)
    for path in filter(is_macho, app.rglob("*")):
        about = subprocess.run(["codesign", "-dvv", str(path)], capture_output=True, text=True).stderr
        wanted = ("Authority=Developer ID Application", f"TeamIdentifier={TEAM}", "Timestamp=", "(runtime)")
        if not all(x in about for x in wanted):
            raise SystemExit(f"{path.relative_to(app)} isn't signed for release.")


# ---------- checks ----------

def check(app):
    """Nothing may depend on this Mac: not its Homebrew, not its folders and not its macOS version."""
    problems = []
    for path in filter(is_macho, app.rglob("*")):
        name, archs = path.relative_to(app), run("lipo", "-archs", path).split()
        if archs != ["arm64"]:
            problems.append(f"{name} is built for {' '.join(archs)}")
        # "minos" on current binaries. Older ones have a load command of their own for it.
        minimum = re.search(r"minos (\d+)|LC_VERSION_MIN_MACOSX\n.*\n\s+version (\d+)", run("vtool", "-show-build", path))
        if not minimum or int(minimum[1] or minimum[2]) > 14:
            problems.append(f"{name} needs macOS {minimum and (minimum[1] or minimum[2])}")
        loads = re.findall(r"^\s+(\S+) \(compat", run("otool", "-L", path), re.M)
        loads += re.findall(r"cmd LC_RPATH\n.*\n\s+path (\S+)", run("otool", "-l", path))
        problems += [f"{name} loads {x}" for x in loads if not x.startswith(("/usr/lib/", "/System/", "@"))]
        if re.search(rb"/opt/homebrew/(Cellar|opt|lib)|" + re.escape(str(Path.home())).encode(), path.read_bytes()):
            problems.append(f"{name} contains a path from this Mac")
    if problems:
        raise SystemExit("The app isn't portable:\n" + "\n".join(problems))

    # Move it somewhere new, hide Homebrew from it and run every part.
    with tempfile.TemporaryDirectory(prefix="origo: app ") as temp:
        moved = Path(temp).resolve() / "Origo.app"
        run("ditto", app, moved)
        tools.APP = moved / "Contents"
        for name in tools.DOWNLOADERS:
            downloaders.test(name, tools.archives(name)[-1][1])
        update.test_launch(moved)
        # Opening it made macOS list this temporary copy under Open With.
        subprocess.run([LSREGISTER, "-u", str(moved)], capture_output=True)
        deny = '(version 1)(allow default)(deny file-read* (subpath "/opt/homebrew") (subpath "/usr/local"))'
        script = Path(temp) / "check.js"
        script.write_text("console.log(typeof require, 6 * 7)")
        helpers, wav, clip = moved / "Contents/Helpers", Path(temp) / "a.wav", Path(temp) / "a.mp4"
        import wave
        with wave.open(str(wav), "wb") as out:
            out.setparams((2, 2, 48000, 0, "NONE", ""))
            out.writeframes(bytes(48000 * 4))
        for cmd, expected in (
                ([helpers / "js", "--script", script], "undefined 42"),
                ([helpers / "ffmpeg", "-v", "error", "-i", wav, "-c:a", "aac_at", clip], ""),
                ([helpers / "ffprobe", "-v", "error", "-show_entries", "stream=codec_name", "-of", "csv=p=0", clip], "aac"),
                ([helpers / "cwebp", "-quiet", ROOT / "docs/light.png", "-o", Path(temp) / "a.webp"], ""),
                ([moved / "Contents/MacOS/downloader", tools.archives("yt-dlp")[-1][1], "yt_dlp", "-v", "--simulate",
                  "--js-runtimes", f"quickjs:{helpers / 'js'}", "--ffmpeg-location", helpers], None)):
            result = subprocess.run(["sandbox-exec", "-p", deny, *map(str, cmd)], capture_output=True, text=True,
                                    env={"PATH": "/usr/bin:/bin", "HOME": temp, "TMPDIR": temp})
            if expected is None:
                log = result.stdout + result.stderr
                missing = [w for w in ("quickjs-ng", "yt_dlp_ejs", "curl_cffi", "Cryptodome", "websockets", "ffmpeg 9")
                           if w not in log]
                if missing:
                    raise SystemExit(f"yt-dlp can't use {', '.join(missing)}:\n{log}")
            elif result.returncode or expected not in result.stdout:
                raise SystemExit(f"{Path(cmd[0]).name} failed on its own:\n{result.stdout}{result.stderr}")


# ---------- the download ----------

def disk_image(app, out):
    import dmgbuild
    out.unlink(missing_ok=True)
    dmgbuild.build_dmg(str(out), "Origo", settings={
        "format": "ULMO", "filesystem": "HFS+", "files": [str(app)], "symlinks": {"Applications": "/Applications"},
        "icon": str(ROOT / "packaging/Origo.icns"), "icon_size": 128, "text_size": 13, "window_rect": ((200, 200), (560, 340)),
        "icon_locations": {"Origo.app": (150, 160), "Applications": (410, 160)}, "default_view": "icon-view",
        "show_toolbar": False, "show_status_bar": False, "show_sidebar": False, "show_pathbar": False})


def sources(files, out):
    """The matching source for every GPL and LGPL part, and for the libraries linked into them."""
    with tarfile.open(out, "w") as tar:
        for name, source in native.SOURCES.items():
            if source["part"] in ("native", "source"):
                tar.add(files[name], f"{out.stem}/{files[name].name}")
        for path in sorted(HERE.glob("*")):
            if path.suffix in (".py", ".sh", ".c", ".json", ".txt"):
                tar.add(path, f"{out.stem}/build/{path.name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("--work", "--cache", "--out"):
        parser.add_argument(name, type=Path, required=True)
    args = parser.parse_args()
    files = native.download(args.cache, "native", "app", "source")
    shutil.rmtree(args.out, ignore_errors=True)
    args.out.mkdir(parents=True)
    app = args.out / "Origo.app"
    run("ditto", args.work / "dist/Origo.app", app)
    assemble(app, args.work, files)
    sign(app)
    if TEAM:
        notarize(app, args.work)
    check(app)
    image = args.out / f"Origo-{__version__}.dmg"
    disk_image(app, image)
    sources(files, args.out / f"Origo-{__version__}-sources.tar")
    size = sum(p.stat().st_size for p in app.rglob("*") if p.is_file() and not p.is_symlink())
    print(f"{image} is {image.stat().st_size / 1e6:.1f} MB. Installed, Origo takes {size / 1e6:.1f} MB.")


if __name__ == "__main__":
    main()
