"""An optional Finder Quick Action that hands the selection to Origo's existing open-files handler."""
import os
import plistlib
import tempfile
from pathlib import Path

TITLE = "Convert with Origo"
ACTION = Path.home() / "Library" / "Services" / f"{TITLE}.workflow"
IDENTIFIER = "io.github.owenlol12.origo.convert"


def _files(app):
    info = {"CFBundleIdentifier": IDENTIFIER, "CFBundleName": TITLE, "CFBundleShortVersionString": "1.0",
            "NSServices": [{"NSMenuItem": {"default": TITLE}, "NSMessage": "runWorkflowAsService",
                            "NSRequiredContext": {"NSApplicationIdentifier": "com.apple.finder"},
                            "NSSendFileTypes": ["public.item"]}]}
    paths = {"Container": "List", "Types": ["com.apple.cocoa.path"]}
    action = {"ActionBundlePath": "/System/Library/Automator/Open Finder Items.action",
              "ActionName": "Open Finder Items", "BundleIdentifier": "com.apple.Automator.OpenFinderItems",
              "Class Name": "AMOpenFinderItemsAction", "ActionParameters": {"appPath": str(app)},
              "AMAccepts": {**paths, "Optional": False}, "AMProvides": paths, "ShowWhenRun": False,
              "UUID": "C94251C9-95B2-46DE-B178-B2249D6767CC", "AMActionVersion": "1.1.1"}
    metadata = {"serviceApplicationBundleID": "com.apple.finder",
                "serviceApplicationPath": "/System/Library/CoreServices/Finder.app",
                "serviceInputTypeIdentifier": "com.apple.Automator.fileSystemObject",
                "serviceOutputTypeIdentifier": "com.apple.Automator.nothing",
                "workflowTypeIdentifier": "com.apple.Automator.servicesMenu"}
    workflow = {"AMDocumentVersion": "2", "actions": [{"action": action}], "connectors": {}, "workflowMetaData": metadata}
    return {"Info.plist": plistlib.dumps(info), "document.wflow": plistlib.dumps(workflow)}


def enabled():
    try:
        info = plistlib.loads((ACTION / "Contents/Info.plist").read_bytes())
        return isinstance(info, dict) and info.get("CFBundleIdentifier") == IDENTIFIER
    except (OSError, ValueError, plistlib.InvalidFileException):
        return False


def _target():
    """The app an unedited action opens. Another copy of Origo may have installed it. None if it isn't ours to change."""
    contents = ACTION / "Contents"
    try:
        if ACTION.is_symlink() or contents.is_symlink() or set(ACTION.iterdir()) != {contents}:
            return None
        found = {p.name: p.read_bytes() for p in contents.iterdir() if not p.is_symlink()}
        app = plistlib.loads(found["document.wflow"])["actions"][0]["action"]["ActionParameters"]["appPath"]
        return Path(app) if found == _files(app) and Path(app).name == "Origo.app" else None
    except (OSError, ValueError, LookupError, TypeError, plistlib.InvalidFileException):
        return None


def configure(enable, app):
    """Install atomically. Never replace another service or delete edits made in Automator."""
    files = _files(app)
    contents = ACTION / "Contents"
    exists = os.path.lexists(ACTION)
    if exists:
        target = _target()
        if not target:
            raise ValueError(f"An edited or unrelated {TITLE} action already exists. Check ~/Library/Services.")
        if not enable or target != app:  # turning it on again points it at the copy that's open
            for name in files:
                (contents / name).unlink()
            contents.rmdir()
            ACTION.rmdir()
            exists = False
    if enable and not exists:
        if not (app / "Contents/MacOS/Origo").is_file():
            raise ValueError("Install Origo before turning on its Finder Quick Action.")
        ACTION.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ACTION.parent) as temp:
            staged = Path(temp) / ACTION.name
            (staged / "Contents").mkdir(parents=True)
            for name, data in files.items():
                (staged / "Contents" / name).write_bytes(data)
            staged.rename(ACTION)
    return enabled()


def repair(app):
    """Point an unedited action at this copy if the one it opens is gone, for example after leaving Homebrew."""
    target = _target()
    if target and target != app and not (target / "Contents/MacOS/Origo").exists():
        configure(True, app)
