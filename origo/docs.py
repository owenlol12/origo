"""Documents, with macOS's own text engine: Word, OpenDocument, RTF, web pages, plain text and PDF."""
import re
import zipfile

import AppKit
import objc
import Quartz
from Foundation import NSURL, NSString

from . import tools
from .media import MediaError, write_jpeg

TEXT = ("txt", "text", "md", "markdown", "csv", "tsv", "log", "json", "xml", "srt", "vtt", "lrc")
RICH = ("docx", "doc", "odt", "rtf", "rtfd", "html", "htm", "webarchive")
DOC_EXTS = (*RICH, *TEXT, "pdf")
OTHER_APPS = {"pages": "Pages", "key": "Keynote", "numbers": "Numbers", "ppt": "PowerPoint", "pptx": "PowerPoint",
              "xls": "Excel", "xlsx": "Excel"}
PAGE_DPI = 200


def decode_text(data):
    """Plain text in any encoding. Old Chinese, Japanese and Western files rarely say which one they use."""
    for encoding in ("utf-8-sig", *(["utf-16"] if data[:2] in (b"\xff\xfe", b"\xfe\xff") else [])):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            pass
    _, text, lossy = NSString.stringEncodingForData_encodingOptions_convertedString_usedLossyConversion_(data, None, None, None)
    if text is None or lossy:
        raise MediaError("Origo can't tell how the text in that file is encoded.")
    return str(text)


def convert(src, dst, fmt_id, tmp, on_progress):
    """Return a note, or None when the original is already plain UTF-8."""
    ext, note = src.suffix[1:].lower(), ""
    if ext == "pdf":
        text, note = _pdf_text(src), "Only the text was taken from the PDF, without its layout."
    elif ext in TEXT:
        data = src.read_bytes()
        if ext == fmt_id == "txt" and not data.startswith(b"\xef\xbb\xbf"):
            try:
                data.decode("utf-8")
                return None
            except UnicodeDecodeError:
                pass
        text = decode_text(data)
    else:
        text = None
        if _has_pictures(src):
            note = "The pictures were left out. To keep them, export it from the app that made it."
    if fmt_id == "txt" and text is not None:
        dst.write_text(text, encoding="utf-8", newline="")
        return note
    if text is not None:
        src, ext = tmp / "text.txt", "txt"
        src.write_text(text, encoding="utf-8", newline="")
    if fmt_id == "pdf":
        # RTF in between, because it loads nothing from the internet and keeps the paper size.
        rich = tmp / "text.rtf"
        _textutil(src, rich, "rtf", ext)
        _print(rich, dst, on_progress)
    else:
        _textutil(src, dst, fmt_id, ext)
    return note


def _textutil(src, dst, to, ext):
    plain = ["-format", "txt", "-inputencoding", "UTF-8"] if ext == "txt" else []
    code, _ = tools.run(["textutil", "-convert", to, *plain, "-encoding", "UTF-8", "-noload", "-output", str(dst), str(src)])
    if code or not dst.exists():
        raise MediaError("Origo can't read that document. It may be damaged or have a password.")


def _has_pictures(path):
    """Apple's converter drops pictures without saying so."""
    ext = path.suffix.lower()
    try:
        if ext == ".rtfd":
            return any(p.suffix.lower() != ".rtf" and not p.name.startswith(".") for p in path.iterdir())
        if ext in (".html", ".htm", ".rtf"):
            return bool(re.search(rb"\\pict\b" if ext == ".rtf" else rb"<(img|svg|picture)\b", path.read_bytes(), re.I))
    except OSError:
        return False
    if path.suffix.lower() not in (".docx", ".odt"):
        return False
    try:
        with zipfile.ZipFile(path) as z:
            return any(n.startswith(("word/media/", "Pictures/")) for n in z.namelist())
    except (OSError, zipfile.BadZipFile):
        return False


def open_pdf(path):
    pdf = Quartz.PDFDocument.alloc().initWithURL_(NSURL.fileURLWithPath_(str(path)))
    if pdf is None:
        raise MediaError("Origo can't read that PDF. It may be damaged.")
    if pdf.isLocked():
        raise MediaError("That PDF has a password.")
    return pdf


def _pdf_text(path):
    text = str(open_pdf(path).string() or "")
    if not text.strip():
        raise MediaError("That PDF has no text in it, only pictures. Choose an image format instead.")
    return text


def pages(path):
    return open_pdf(path).pageCount()


def _print(src, dst, on_progress):
    """Lay the text out on pages, and draw them into a PDF."""
    with objc.autorelease_pool():
        text, about, _ = AppKit.NSAttributedString.alloc().initWithURL_options_documentAttributes_error_(
            NSURL.fileURLWithPath_(str(src)), {}, None, None)
        if text is None:
            raise MediaError("Origo can't read that document.")
        paper = about.get("PaperSize")
        width, height = paper.sizeValue() if paper else (612, 792)
        left, right, top, bottom = (float(about.get(f"{side}Margin", 72)) for side in ("Left", "Right", "Top", "Bottom"))
        storage = AppKit.NSTextStorage.alloc().initWithAttributedString_(text)
        layout = AppKit.NSLayoutManager.alloc().init()
        storage.addLayoutManager_(layout)
        box = ((0, 0), (width, height))
        pdf = Quartz.CGPDFContextCreateWithURL(NSURL.fileURLWithPath_(str(dst)), box, None)
        total, done = max(1, layout.numberOfGlyphs()), 0
        try:
            while True:
                tools.check()
                page = AppKit.NSTextContainer.alloc().initWithSize_((width - left - right, height - top - bottom))
                page.setLineFragmentPadding_(0)
                layout.addTextContainer_(page)
                glyphs = layout.glyphRangeForTextContainer_(page)
                Quartz.CGPDFContextBeginPage(pdf, None)
                Quartz.CGContextTranslateCTM(pdf, 0, height)
                Quartz.CGContextScaleCTM(pdf, 1, -1)  # text is laid out from the top down
                AppKit.NSGraphicsContext.saveGraphicsState()
                AppKit.NSGraphicsContext.setCurrentContext_(
                    AppKit.NSGraphicsContext.graphicsContextWithCGContext_flipped_(pdf, True))
                layout.drawBackgroundForGlyphRange_atPoint_(glyphs, (left, top))
                layout.drawGlyphsForGlyphRange_atPoint_(glyphs, (left, top))
                AppKit.NSGraphicsContext.restoreGraphicsState()
                Quartz.CGPDFContextEndPage(pdf)
                done = glyphs.location + glyphs.length
                on_progress(min(99.0, 100 * done / total))
                if done >= layout.numberOfGlyphs() or not glyphs.length:
                    break
        finally:
            Quartz.CGPDFContextClose(pdf)
        if done < layout.numberOfGlyphs():
            raise MediaError("Something in that document is too big for its page.")


def page_image(pdf, number, dst):
    """Render one page on white, encoding the bitmap directly for PNG and JPEG."""
    with objc.autorelease_pool():
        page = pdf.pageAtIndex_(number)
        size = page.boundsForBox_(Quartz.kPDFDisplayBoxCropBox).size
        if page.rotation() % 180:
            size = Quartz.CGSizeMake(size.height, size.width)
        scale = PAGE_DPI / 72
        w, h = round(size.width * scale), round(size.height * scale)
        space = Quartz.CGColorSpaceCreateWithName(Quartz.kCGColorSpaceSRGB)
        ctx = Quartz.CGBitmapContextCreate(None, w, h, 8, 0, space, Quartz.kCGImageAlphaNoneSkipLast)
        if ctx is None:
            raise MediaError("That page is too big to turn into an image.")
        Quartz.CGContextSetRGBFillColor(ctx, 1, 1, 1, 1)
        Quartz.CGContextFillRect(ctx, ((0, 0), (w, h)))
        Quartz.CGContextScaleCTM(ctx, scale, scale)
        page.drawWithBox_toContext_(Quartz.kPDFDisplayBoxCropBox, ctx)
        image = Quartz.CGBitmapContextCreateImage(ctx)
        if dst.suffix == ".jpg":
            if not write_jpeg(image, dst, 1.0):
                raise MediaError("Couldn't save that page.")
            return
        out = Quartz.CGImageDestinationCreateWithURL(NSURL.fileURLWithPath_(str(dst)), "public.png", 1, None)
        Quartz.CGImageDestinationAddImage(out, image, None)
        if not Quartz.CGImageDestinationFinalize(out):
            raise MediaError("Couldn't save that page.")


def join(parts, dst):
    """Put several PDFs into one."""
    whole = Quartz.PDFDocument.alloc().init()
    for part in parts:
        pdf = open_pdf(part)
        for i in range(pdf.pageCount()):
            whole.insertPage_atIndex_(pdf.pageAtIndex_(i), whole.pageCount())
    if not whole.writeToURL_(NSURL.fileURLWithPath_(str(dst))):
        raise MediaError("Couldn't save that PDF.")
