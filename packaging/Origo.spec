# Builds Origo.app. Run from the repo: pyinstaller packaging/Origo.spec
import re
from pathlib import Path

root = Path(SPECPATH).parent
version = re.search(r'__version__ = "(.+)"', (root / "origo" / "__init__.py").read_text())[1]
# Only the files the webview loads belong in the bundle. Local exports may sit alongside them.
assets = [(str(root / "ui" / name), "ui") for name in ("index.html", "app.js", "style.css")]
a = Analysis([str(root / "app.py")], datas=[*assets, (str(root / "LICENSE"), ".")], excludes=["tkinter", "unittest", "pydoc"])
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="Origo", console=False)
app = BUNDLE(
    COLLECT(exe, a.binaries, a.datas, name="Origo"),
    name="Origo.app",
    icon=str(root / "packaging" / "Origo.icns"),
    bundle_identifier="io.github.owenlol12.origo",
    version=version,
    info_plist={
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
