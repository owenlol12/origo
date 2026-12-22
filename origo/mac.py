"""The native parts of the window: see-through background, Liquid Glass toolbar, menus, Dock and notifications.

The whole window is see-through: a light blur of what's behind it, under one thin neutral tint. Apple's frosted materials
aren't used, because they blur shapes away and make colours stronger. Liquid Glass is kept for the toolbar's buttons.
"""
import ctypes
import os
import subprocess
import threading

import AppKit
import objc
from Foundation import NSURL
from PyObjCTools import AppHelper
from webview.platforms.cocoa import BrowserView

from . import tools

try:
    import UserNotifications as UN
except ImportError:
    UN = None

BLUR, TINT = 30, .74  # shapes behind the window show, but not text. The tint is as strong in light as in dark.
on_main = AppHelper.callAfter
_keep = []  # AppKit doesn't hold on to delegates and targets, so Python must


# ---------- the window ----------

def dress(window, command, *, visible=True):
    """Make the window see-through, add its toolbar and menus, then show it.

    Call this once the page has loaded, because pywebview only puts the page in the window then.
    command(name) runs a toolbar or menu item.
    """
    w = window.native
    page = w.contentView()
    w.setStyleMask_(w.styleMask() | AppKit.NSWindowStyleMaskFullSizeContentView)
    w.setTitleVisibility_(AppKit.NSWindowTitleHidden)
    w.setTitlebarAppearsTransparent_(True)
    w.setHasShadow_(True)  # pywebview turns it off for see-through windows
    title_bar = page.superview().subviews().lastObject()
    if title_bar.respondsToSelector_("setBackgroundColor:"):
        title_bar.setBackgroundColor_(AppKit.NSColor.clearColor())

    _backdrop(w)
    AppKit.NSWorkspace.sharedWorkspace().notificationCenter().addObserverForName_object_queue_usingBlock_(
        AppKit.NSWorkspaceAccessibilityDisplayOptionsDidChangeNotification, None, None, lambda _: on_main(_backdrop, w))

    target = Commands.alloc().init()
    target.run = command
    bar = AppKit.NSToolbar.alloc().initWithIdentifier_("origo")
    bar.setDelegate_(target)
    bar.setDisplayMode_(AppKit.NSToolbarDisplayModeIconOnly)
    bar.setAllowsUserCustomization_(False)
    w.setToolbar_(bar)
    w.setToolbarStyle_(AppKit.NSWindowToolbarStyleUnified)
    _keep.extend((target, bar))
    _menus(target)
    w.makeFirstResponder_(page)
    if visible:
        w.makeKeyAndOrderFront_(None)


def _backdrop(w):
    """Blur and tint what's behind the window, or make it solid when the Mac is set to reduce transparency."""
    solid = AppKit.NSWorkspace.sharedWorkspace().accessibilityDisplayShouldReduceTransparency()
    try:
        # The call Terminal-like apps use. It isn't documented, so if a future macOS drops it, the window turns solid.
        cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cg.CGSMainConnectionID.restype = ctypes.c_int
        cg.CGSSetWindowBackgroundBlurRadius.argtypes = ctypes.c_int, ctypes.c_uint32, ctypes.c_int
        failed = cg.CGSSetWindowBackgroundBlurRadius(cg.CGSMainConnectionID(), w.windowNumber(), 0 if solid else BLUR)
    except (OSError, AttributeError):
        failed = True
    solid = solid or bool(failed)

    def tint(appearance):
        name = appearance.bestMatchFromAppearancesWithNames_([AppKit.NSAppearanceNameAqua, AppKit.NSAppearanceNameDarkAqua])
        return AppKit.NSColor.colorWithWhite_alpha_(.09 if name == AppKit.NSAppearanceNameDarkAqua else 1, 1 if solid else TINT)
    w.setOpaque_(False)
    w.setBackgroundColor_(AppKit.NSColor.colorWithName_dynamicProvider_(None, tint))


def set_appearance(name):
    """'light', 'dark', or anything else to follow the Mac."""
    style = {"light": AppKit.NSAppearanceNameAqua, "dark": AppKit.NSAppearanceNameDarkAqua}.get(name)
    on_main(lambda: AppKit.NSApp.setAppearance_(AppKit.NSAppearance.appearanceNamed_(style) if style else None))


# ---------- toolbar and menus ----------

ITEMS = {  # identifier: (label, SF Symbol)
    "open_folder": ("Open Folder", "folder"),
    "clear": ("Clear Finished", "checkmark.circle"),
    "settings": ("Settings", "gearshape"),
}


class Commands(AppKit.NSObject):
    """Receives clicks from the toolbar and the menus."""
    def toolbarAllowedItemIdentifiers_(self, bar):
        return [AppKit.NSToolbarFlexibleSpaceItemIdentifier, *ITEMS]

    def toolbarDefaultItemIdentifiers_(self, bar):
        return self.toolbarAllowedItemIdentifiers_(bar)

    def toolbar_itemForItemIdentifier_willBeInsertedIntoToolbar_(self, bar, name, inserted):
        label, symbol = ITEMS[name]
        item = AppKit.NSToolbarItem.alloc().initWithItemIdentifier_(name)
        item.setLabel_(label)
        item.setToolTip_(label)
        item.setImage_(AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(symbol, label))
        item.setBordered_(True)
        item.setTarget_(self)
        item.setAction_("toolbarItem:")
        return item

    def toolbarItem_(self, sender):
        self.run(str(sender.itemIdentifier()))

    def menuItem_(self, sender):
        self.run(str(sender.representedObject()))


def _menus(target):
    bar = AppKit.NSApp.mainMenu()

    def item(title, command, key="", shift=False):
        i = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, "menuItem:", key)
        i.setTarget_(target)
        i.setRepresentedObject_(command)
        if shift:
            i.setKeyEquivalentModifierMask_(AppKit.NSEventModifierFlagCommand | AppKit.NSEventModifierFlagShift)
        return i

    app = bar.itemAtIndex_(0).submenu()
    for n, i in enumerate((item("Check for Updates…", "check_updates"), AppKit.NSMenuItem.separatorItem(),
                           item("Settings…", "settings", ","))):
        app.insertItem_atIndex_(i, n + 1)
    if tools.APP:  # the parts that come with it have licences of their own
        app.insertItem_atIndex_(item("Third-Party Licences", "licences"), 1)
    file = AppKit.NSMenu.alloc().initWithTitle_("File")
    for i in (item("New Links", "links", "n"), item("Choose Files…", "files", "o"), AppKit.NSMenuItem.separatorItem(),
              item("Open Folder", "open_folder", "o", shift=True), item("Clear Finished", "clear", "k")):
        file.addItem_(i)
    holder = AppKit.NSMenuItem.alloc().init()
    holder.setSubmenu_(file)
    bar.insertItem_atIndex_(holder, 1)


# ---------- files from Finder ----------

def accept_files(handler):
    """Files dropped on the Dock icon, or opened with Origo from Finder. Call this before the app starts."""
    def application_openURLs_(self, app, urls):
        handler([str(u.path()) for u in urls if u.isFileURL()])
    objc.classAddMethods(BrowserView.AppDelegate, [objc.selector(
        application_openURLs_, selector=b"application:openURLs:", signature=b"v@:@@")])


# ---------- Dock and notifications ----------

def badge(count):
    on_main(lambda: AppKit.NSApp.dockTile().setBadgeLabel_(str(count) if count else None))


def notify(title, body):
    """Tell the user something finished, but only if they're doing something else."""
    def go():
        if AppKit.NSApp.isActive():
            return
        AppKit.NSApp.requestUserAttention_(AppKit.NSInformationalRequest)
        if not UN:
            return
        centre = UN.UNUserNotificationCenter.currentNotificationCenter()

        def allowed(ok, error):
            if ok:
                note = UN.UNMutableNotificationContent.alloc().init()
                note.setTitle_(title)
                note.setBody_(body)
                centre.addNotificationRequest_withCompletionHandler_(
                    UN.UNNotificationRequest.requestWithIdentifier_content_trigger_("finished", note, None), None)
        # macOS asks the user the first time only.
        centre.requestAuthorizationWithOptions_completionHandler_(UN.UNAuthorizationOptionAlert, allowed)
    on_main(go)


def ask_to_stop(count):
    """True if it's fine to quit while jobs are running."""
    alert = AppKit.NSAlert.alloc().init()
    alert.setMessageText_(f"Stop {count} unfinished {'job' if count == 1 else 'jobs'} and quit?")
    alert.setInformativeText_("Files that are already saved stay where they are.")
    alert.addButtonWithTitle_("Keep Going")  # first, so Return never throws work away
    alert.addButtonWithTitle_("Stop and Quit").setHasDestructiveAction_(True)
    return alert.runModal() == AppKit.NSAlertSecondButtonReturn


def quit_app():
    on_main(lambda: AppKit.NSApp.terminate_(None))


def show_other_copy():
    """Bring the copy of Origo that's already open to the front."""
    name = AppKit.NSBundle.mainBundle().bundleIdentifier()
    for app in AppKit.NSRunningApplication.runningApplicationsWithBundleIdentifier_(name) if name else ():
        if app.processIdentifier() != os.getpid():
            app.activateWithOptions_(AppKit.NSApplicationActivateIgnoringOtherApps)


def reopen_after_quit(pid, app):
    """Only after the window agrees to close, reopen the verified replacement."""
    subprocess.Popen(["/bin/sh", "-c", 'while kill -0 "$1" 2>/dev/null; do sleep .2; done; /usr/bin/open "$2"',
                      "sh", str(pid), str(app)], start_new_session=True)


def choose_files():
    """The Mac's own picker, for files and folders together. Waits for the answer, so not for the main thread."""
    chosen, done = [], threading.Event()

    def go():
        try:
            panel = AppKit.NSOpenPanel.openPanel()
            panel.setCanChooseDirectories_(True)
            panel.setAllowsMultipleSelection_(True)
            if panel.runModal() == AppKit.NSModalResponseOK:
                chosen.extend(str(u.path()) for u in panel.URLs())
        finally:
            done.set()
    on_main(go)
    done.wait()
    return chosen


def show_in_finder(path):
    AppKit.NSWorkspace.sharedWorkspace().activateFileViewerSelectingURLs_([NSURL.fileURLWithPath_(str(path))])


def open_folder(path):
    AppKit.NSWorkspace.sharedWorkspace().openURL_(NSURL.fileURLWithPath_isDirectory_(str(path), True))
