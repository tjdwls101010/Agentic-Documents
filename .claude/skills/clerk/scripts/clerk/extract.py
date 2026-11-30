"""Tell the format from file content and give the text by part. No exception escapes."""
import os
import zipfile
from dataclasses import dataclass, field

from . import hancom, ooxml, pdf

DOCUMENT_EXTENSIONS = frozenset({"hwp", "hwpx", "hwtx", "hwpt", "pdf", "docx", "docm", "pptx", "pptm", "xlsx", "xlsm"})

_DOCUMENT_ERRORS = (hancom.DocumentError, pdf.DocumentError, ooxml.DocumentError)
_CFB_MAGIC = bytes.fromhex("D0CF11E0A1B11AE1")


class UsageProblem(Exception):
    """Exit code 2: the arguments are wrong."""


class Unreadable(Exception):
    """Exit code 3: the target file cannot be read. code is a closed reason."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class ToolUnavailable(Exception):
    """Exit code 4: a required tool is missing or failed."""


@dataclass
class Extracted:
    """parts is a list of (unit, text). The match unit is the whole file for hwp, hwpx and docx (unit None), the page number for PDF, the slide number for pptx and the cell for xlsx (`sheetNumber:sheetName!cell`).

    A line break is a paragraph boundary; only in PDF, where line_wrapped is true, is it a typeset line.
    """

    kind: str | None = None
    parts: list = field(default_factory=list)
    line_wrapped: bool = False
    image_only_pages: list = field(default_factory=list)
    embedded_images: int = 0
    error: str | None = None


def looks_like_document(head: bytes) -> bool:
    """From the leading bytes, decide whether a file with an unknown extension is worth opening."""
    return head.startswith((b"PK\x03\x04", _CFB_MAGIC)) or b"%PDF-" in head[:1024]


def has_document_extension(path) -> bool:
    return os.path.splitext(os.fspath(path))[1][1:].lower() in DOCUMENT_EXTENSIONS


def sniff(path) -> str | None:
    """Give the format name from content: hwp, hwpx, pdf, docx, pptx, xlsx, or hwp3, hml, xls, which are left to kordoc alone. None when it is none of them."""
    path = os.fspath(path)
    with open(path, "rb") as stream:
        head = stream.read(1024)
    if head.startswith(b"PK"):
        try:
            with zipfile.ZipFile(path) as archive:
                names = set(archive.namelist())
        except zipfile.BadZipFile:
            return None
        if hancom.is_hwpx(names):
            return "hwpx"
        for marker, kind in (("word/document.xml", "docx"), ("ppt/presentation.xml", "pptx"), ("xl/workbook.xml", "xlsx")):
            if marker in names:
                return kind
        return None
    if head.startswith(_CFB_MAGIC):
        return hancom.cfb_kind(path)
    if b"%PDF-" in head:
        return "pdf"
    if hancom.is_hwp3(head):
        return "hwp3"
    if os.path.splitext(path)[1].lower() == ".hml":
        return "hml"
    return None


def _whole_file(kind: str, text) -> Extracted:
    return Extracted(kind=kind, parts=[(None, "\n".join(text.paragraphs))], embedded_images=text.images)


def _from_zip(path) -> Extracted:
    try:
        with zipfile.ZipFile(path) as archive:
            names = set(archive.namelist())
    except zipfile.BadZipFile:
        return Extracted(error="corrupt")
    if hancom.is_hwpx(names):
        return _whole_file("hwpx", hancom.hwpx_text(path))
    if "word/document.xml" in names:
        return _whole_file("docx", ooxml.docx_text(path))
    if "ppt/presentation.xml" in names:
        slides = ooxml.pptx_slides(path)
        return Extracted(kind="pptx", parts=list(enumerate(slides.texts, 1)), embedded_images=slides.images)
    if "xl/workbook.xml" in names:
        workbook = ooxml.xlsx_workbook(path)
        parts = [(f"{sheet.number}:{sheet.name}!{cell.address}", cell.line) for sheet in workbook.sheets for cell in sheet.cells]
        return Extracted(kind="xlsx", parts=parts, embedded_images=workbook.images)
    return Extracted(error="unsupported")


def _from_pdf(path) -> Extracted:
    pages = pdf.read_pages(path)
    return Extracted(kind="pdf", parts=list(enumerate(pages.texts, 1)), line_wrapped=True, image_only_pages=pages.image_only)


def _route(path) -> Extracted:
    with open(path, "rb") as stream:
        head = stream.read(1024)
    if head.startswith(b"PK"):
        return _from_zip(path)
    if head.startswith(_CFB_MAGIC):
        return _whole_file("hwp", hancom.hwp_text(path))
    if b"%PDF-" in head:
        return _from_pdf(path)
    if hancom.is_hwp3(head):
        return Extracted(error="unsupported")
    return Extracted(error="not_a_document")


def extract(path) -> Extracted:
    path = os.fspath(path)
    try:
        return _route(path)
    except _DOCUMENT_ERRORS as error:
        return Extracted(error=error.reason)
    except OSError:
        return Extracted(error="io")
    except Exception:  # one unfamiliar file must not stop the whole search
        return Extracted(error="corrupt")
