# Builds Origo.app. Run from the repo: pyinstaller packaging/Origo.spec
# Homebrew uses it as it is. packaging/standalone/build.sh sets ORIGO_STANDALONE to add the downloaders' own program and
# the updater's settings, then puts in the rest.
import os
import re
import sys
from pathlib import Path
from zipfile import ZipFile

root = Path(SPECPATH).parent
version = re.search(r'__version__ = "(.+)"', (root / "origo" / "__init__.py").read_text())[1]
# Only the files the webview loads belong in the bundle. Local exports may sit alongside them.
assets = [(str(root / "ui" / name), "ui") for name in ("index.html", "app.js", "style.css")]
# yt-dlp runs separately. A read-only plugin archive keeps Python caches out of the signed app.
plugin = Path(workpath) / "audio.zip"
with ZipFile(plugin, "w") as archive:
    for name in ("yt_dlp_plugins/audio.py", "yt_dlp_plugins/postprocessor/origo.py"):
        archive.write(root / "origo" / "plugins" / name, name)
assets.append((str(plugin), "origo"))
standalone = os.environ.get("ORIGO_STANDALONE") == "1"
if standalone:
    assets.append((str(root / "CHANGELOG.md"), "."))
a = Analysis([str(root / "app.py")], datas=[*assets, (str(root / "LICENSE"), ".")],
             excludes=["tkinter", "unittest", "pydoc", "setuptools"])
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="Origo", console=False)
parts, updates = [exe, a.binaries, a.datas], {}
if standalone:
    # A newer yt-dlp may import something today's doesn't, so this Python has the whole standard library.
    from PyInstaller.utils.hooks import collect_submodules
    skip = {"antigravity", "ensurepip", "idlelib", "test", "this", "tkinter", "turtle", "turtledemo", "venv", "_pyrepl",
            "pydoc_data", "msilib", "winreg", "winsound", "profiling", "setuptools"}
    names = [n for n in sys.stdlib_module_names if n not in skip and not n.startswith("_")]
    names += ["requests", "urllib3", "idna", "charset_normalizer", "socks", "sockshandler", "certifi", "websockets",
              "mutagen", "Cryptodome", "brotli", "curl_cffi", "cffi"]
    modules = [m for n in names for m in (collect_submodules(n, filter=lambda m: ".test" not in m and "SelfTest" not in m) or [n])]
    d = Analysis([str(root / "packaging/standalone/downloader.py")], hiddenimports=modules, excludes=sorted(skip))
    # PyInstaller's startup hooks load multiprocessing and more on every run. Neither downloader uses what they set up.
    scripts = [x for x in d.scripts if not x[0].startswith("pyi_rth_")]
    parts += [EXE(PYZ(d.pure), scripts, exclude_binaries=True, name="downloader", console=True), d.binaries, d.datas]
    updates = {
        # GitHub redirects this to the newest stable release. Installed copies depend on it, so it must keep working.
        "SUFeedURL": "https://github.com/owenlol12/origo/releases/latest/download/appcast.xml",
        "SUPublicEDKey": "EuerdTfC1SrjPmyTaau93QMh8c/oT0l4tiDiuoii6oY=",
        "SURequireSignedFeed": True, "SUVerifyUpdateBeforeExtraction": True,
        # origo/update.py decides when to check. Sparkle then downloads and prepares without windows of its own.
        "SUEnableAutomaticChecks": False, "SUAllowsAutomaticUpdates": True, "SUAutomaticallyUpdate": True,
    }
app = BUNDLE(
    COLLECT(*parts, name="Origo"),
    name="Origo.app",
    icon=str(root / "packaging" / "Origo.icns"),
    bundle_identifier="io.github.owenlol12.origo",
    version=version,
    info_plist={
        **updates,
        "CFBundleVersion": version,
        "LSApplicationCategoryType": "public.app-category.utilities",
        "LSMinimumSystemVersion": "14.0",
        "NSHighResolutionCapable": True,
        # Lets files be dropped on the Dock icon or opened with Origo. "Alternate" never makes it the default app.
        "CFBundleDocumentTypes": [{"CFBundleTypeName": "Files to convert", "CFBundleTypeRole": "Viewer", "LSHandlerRank": "Alternate",
                                   "LSItemContentTypes": ["public.movie", "public.audio", "public.image", "public.folder", "com.adobe.pdf",
                                                          "public.text", "public.rtf", "org.openxmlformats.wordprocessingml.document",
                                                          "com.microsoft.word.doc", "org.oasis-open.opendocument.text"]}],
        "NSDownloadsFolderUsageDescription": "Origo saves your files here.",
        "NSDesktopFolderUsageDescription": "Origo reads the files you choose and saves the results where you ask.",
        "NSDocumentsFolderUsageDescription": "Origo reads the files you choose and saves the results where you ask.",
        "NSRemovableVolumesUsageDescription": "Origo reads the files you choose and saves the results where you ask.",
    },
)
