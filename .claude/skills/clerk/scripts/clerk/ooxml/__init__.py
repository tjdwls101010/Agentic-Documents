"""Read text, slide order, cell display values and embedded images from docx, pptx and xlsx originals."""
import datetime as dt
import decimal
import itertools
import posixpath
import re
import warnings
import zipfile
import zlib
from dataclasses import dataclass
from typing import NamedTuple
from xml.parsers import expat

TOTAL_LIMIT = 512 * 1024 * 1024

_WORD = (
    "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "http://purl.oclc.org/ooxml/wordprocessingml/main",
)
_DRAWING = (
    "http://schemas.openxmlformats.org/drawingml/2006/main",
    "http://purl.oclc.org/ooxml/drawingml/main",
)
_MATH = (
    "http://schemas.openxmlformats.org/officeDocument/2006/math",
    "http://purl.oclc.org/ooxml/officeDocument/math",
)
_COMPATIBILITY = "http://schemas.openxmlformats.org/markup-compatibility/2006"
_RELATIONSHIP_ID = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships id",
    "http://purl.oclc.org/ooxml/officeDocument/relationships id",
)

_TEXT = frozenset(f"{uri} t" for uri in (*_WORD, *_DRAWING, *_MATH))
_PARAGRAPH = frozenset(f"{uri} p" for uri in (*_WORD, *_DRAWING))
_BREAK = frozenset({*(f"{uri} tab" for uri in _WORD), *(f"{uri} br" for uri in _WORD), *(f"{uri} br" for uri in _DRAWING)})
_TAB_STOPS = frozenset(f"{uri} tabs" for uri in _WORD)
_FALLBACK = f"{_COMPATIBILITY} Fallback"

_NUMBERED_PART = re.compile(r"(\d+)\.xml$")


class DocumentError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class Text(NamedTuple):
    paragraphs: list
    images: int


class Slides(NamedTuple):
    texts: list  # display order. Per slide, its paragraphs joined by line breaks
    images: int


@dataclass
class Cell:
    address: str
    display: str | None
    raw: str | None
    formula: str | None

    @property
    def line(self) -> str:
        """One line of the displayed value, `[value …]` when the stored value differs, and `[=…]` for a formula."""
        pieces = []
        if self.display is not None:
            pieces.append(self.display)
            if self.raw is not None and self.raw != self.display:
                pieces.append(f"[value {self.raw}]")
        if self.formula is not None:
            pieces.append(f"[{self.formula}]")
        return " ".join(pieces)


@dataclass
class Sheet:
    number: int
    name: str
    cells: list
    dimension: str | None


class Workbook(NamedTuple):
    sheets: list
    images: int
    stale_formula_cache: bool


class _Paragraphs:
    """Take w:p and a:p as paragraphs. A text box's nested paragraph is not merged with the outer text."""

    def __init__(self):
        self.paragraphs = []
        self._stack = []
        self._text_depth = 0
        self._fallback_depth = 0
        self._tab_stops_depth = 0

    def _flush(self, buffer):
        text = "".join(buffer)
        buffer.clear()
        if text.strip():
            self.paragraphs.append(text)

    def start(self, name, _attrs):
        if name == _FALLBACK:
            self._fallback_depth += 1
        if self._fallback_depth:
            return
        if name in _PARAGRAPH:
            if self._stack:
                self._flush(self._stack[-1])
            self._stack.append([])
        elif name in _TEXT:
            self._text_depth += 1
        elif name in _TAB_STOPS:
            self._tab_stops_depth += 1
        elif name in _BREAK and self._stack and not self._tab_stops_depth:
            self._stack[-1].append(" ")

    def end(self, name):
        if name == _FALLBACK:
            self._fallback_depth -= 1
            return
        if self._fallback_depth:
            return
        if name in _PARAGRAPH:
            if self._stack:
                self._flush(self._stack.pop())
        elif name in _TEXT:
            self._text_depth -= 1
        elif name in _TAB_STOPS:
            self._tab_stops_depth -= 1

    def data(self, text):
        if self._text_depth and self._stack and not self._fallback_depth:
            self._stack[-1].append(text.replace("\r", " ").replace("\n", " "))


def _refuse_doctype(*_args):
    raise DocumentError("corrupt")


def _parser(start=None, end=None, data=None):
    parser = expat.ParserCreate(namespace_separator=" ")
    parser.buffer_text = True
    parser.StartDoctypeDeclHandler = _refuse_doctype
    if start:
        parser.StartElementHandler = start
    if end:
        parser.EndElementHandler = end
    if data:
        parser.CharacterDataHandler = data
    return parser


def _part_paragraphs(archive, name) -> list:
    handler = _Paragraphs()
    with archive.open(name) as stream:
        _parser(handler.start, handler.end, handler.data).ParseFile(stream)
    return handler.paragraphs


def _open_archive(path) -> zipfile.ZipFile:
    archive = zipfile.ZipFile(path)
    infos = archive.infolist()
    if sum(info.file_size for info in infos) > TOTAL_LIMIT:
        archive.close()
        raise DocumentError("too_large")
    if any(info.flag_bits & 1 for info in infos):
        archive.close()
        raise DocumentError("encrypted")
    return archive


def _numbered(names, pattern: str) -> list:
    compiled = re.compile(pattern)

    def key(name):
        match = _NUMBERED_PART.search(name)
        return (int(match.group(1)) if match else 0, name)

    return sorted((name for name in names if compiled.fullmatch(name)), key=key)


def _count_media(names, prefix: str) -> int:
    return sum(1 for name in names if name.startswith(prefix) and not name.endswith("/"))


_FORMAT_ERRORS = (zipfile.BadZipFile, expat.ExpatError, KeyError, RuntimeError, zlib.error, EOFError)


def docx_text(path) -> Text:
    try:
        with _open_archive(path) as archive:
            names = archive.namelist()
            parts = ["word/document.xml"]
            for pattern in (
                r"word/footnotes\d*\.xml",
                r"word/endnotes\d*\.xml",
                r"word/header\d*\.xml",
                r"word/footer\d*\.xml",
                # A diagram's text is also in its drawing part, so only data is read.
                r"word/diagrams/data\d*\.xml",
                r"word/charts/chart\d*\.xml",
            ):
                parts.extend(_numbered(names, pattern))
            paragraphs = []
            for part in parts:
                paragraphs.extend(_part_paragraphs(archive, part))
            return Text(paragraphs, _count_media(names, "word/media/"))
    except _FORMAT_ERRORS as error:
        raise DocumentError("corrupt") from error


def _relationships(archive, part: str) -> dict:
    """Read a part's relationships as {Id: (type suffix, target part path)}. External targets are left out."""
    folder, _, name = part.rpartition("/")
    rels = f"{folder}/_rels/{name}.rels"
    found = {}
    if rels not in archive.NameToInfo:
        return found

    def start(element, attrs):
        if element.rpartition(" ")[2] != "Relationship" or attrs.get("TargetMode") == "External":
            return
        target = attrs.get("Target", "")
        resolved = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(folder, target))
        found[attrs.get("Id")] = (attrs.get("Type", "").rpartition("/")[2], resolved)

    with archive.open(rels) as stream:
        _parser(start).ParseFile(stream)
    return found


def _slide_order(archive) -> list:
    relationships = _relationships(archive, "ppt/presentation.xml")
    ids = []

    def start(element, attrs):
        if element.rpartition(" ")[2] == "sldId":
            ids.append(next((attrs[key] for key in _RELATIONSHIP_ID if key in attrs), None))

    with archive.open("ppt/presentation.xml") as stream:
        _parser(start).ParseFile(stream)
    # If a slide ID points to a part that cannot be found, report corruption rather than silently dropping the slide.
    if any(rid not in relationships for rid in ids):
        raise DocumentError("corrupt")
    return [relationships[rid][1] for rid in ids]


_SLIDE_TEXT_RELATIONS = {"notesSlide", "diagramData", "chart"}


def pptx_slides(path) -> Slides:
    try:
        with _open_archive(path) as archive:
            texts = []
            for slide in _slide_order(archive):
                paragraphs = _part_paragraphs(archive, slide)
                for kind, target in _relationships(archive, slide).values():
                    if kind in _SLIDE_TEXT_RELATIONS and target in archive.NameToInfo:
                        paragraphs.extend(_part_paragraphs(archive, target))
                texts.append("\n".join(paragraphs))
            return Slides(texts, _count_media(archive.namelist(), "ppt/media/"))
    except _FORMAT_ERRORS as error:
        raise DocumentError("corrupt") from error


_MEDIA_PREFIX = {"docx": "word/media/", "xlsx": "xl/media/", "pptx": "ppt/media/"}


def media_names(path, kind: str) -> list:
    """Give the names of the embedded image entries in docx and xlsx."""
    try:
        with _open_archive(path) as archive:
            prefix = _MEDIA_PREFIX[kind]
            return sorted(name for name in archive.namelist() if name.startswith(prefix) and not name.endswith("/"))
    except _FORMAT_ERRORS as error:
        raise DocumentError("corrupt") from error


def slide_media(path) -> list:
    """In display order, give for each slide the image entries its relationships point to."""
    try:
        with _open_archive(path) as archive:
            slides = []
            for slide in _slide_order(archive):
                targets = [target for kind, target in _relationships(archive, slide).values() if kind == "image" and target in archive.NameToInfo]
                slides.append(list(dict.fromkeys(targets)))
            return slides
    except _FORMAT_ERRORS as error:
        raise DocumentError("corrupt") from error


def read_member(path, name: str, limit: int) -> bytes | None:
    """Read a zip entry. None when its declared size exceeds limit."""
    try:
        with zipfile.ZipFile(path) as archive:
            if archive.getinfo(name).file_size > limit:
                return None
            return archive.read(name)
    except _FORMAT_ERRORS as error:
        raise DocumentError("corrupt") from error


_PERCENT = re.compile(r"%\s*(?:_.)?\s*$")
_DECIMALS = re.compile(r"\.(0+)")
_ZERO_PADDED = re.compile(r"(0{2,})(?:\.0+)?")
_MASK = re.compile(r"([(\-]?)(0+)(\.0+)?(\)?)")
_QUOTED = re.compile(r'"([^"]*)"')
_BRACKETED = re.compile(r"\[[^\]]*\]")


def _plain_number(value) -> str:
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e16:
        return str(int(value))
    return str(value)


def _raw_text(value) -> str:
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, dt.datetime):
        return value.date().isoformat() if value.time() == dt.time() else value.isoformat()
    if isinstance(value, (dt.date, dt.time, dt.timedelta)):
        return value.isoformat() if hasattr(value, "isoformat") else str(value)
    if isinstance(value, (int, float)):
        return _plain_number(value)
    return str(value).replace("\r", " ").replace("\n", " ")


def _display_text(value, number_format: str) -> str:
    """Restore the value the file shows. Saving turns format IDs into custom numbers, so the format string decides."""
    # Seongjin: only dates, percentages, thousands separators and zero-padded codes (`0000`) are restored; currency symbols and conditional formats stay raw. Extend it when a real case appears where searching the displayed value misses.
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return _raw_text(value)
    padded = _zero_padded(value, number_format or "")
    if padded is not None:
        return padded
    section = (number_format or "").split(";")[0]
    decimals = _DECIMALS.search(section)
    places = len(decimals.group(1)) if decimals else 0
    if _PERCENT.search(section):
        return f"{value * 100:.{places}f}%"
    if "#,##0" in section:
        return f"{value:,.{places}f}"
    return _plain_number(value)


def _zero_padded(value, number_format: str) -> str | None:
    """A code column such as `0000` shows 7 as 0007; searching the shown code must find it. None when the format is not such a mask.

    Excel picks the section by sign (positive;negative;zero), rounds half away from zero, and puts a minus sign before a negative value only when the chosen section has none of its own.
    """
    sections = number_format.split(";")
    if not _ZERO_PADDED.fullmatch(_BRACKETED.sub("", sections[0]).strip()):
        return None
    section, negative_section = sections[0].strip(), False
    if value < 0 and len(sections) >= 2 and sections[1].strip() != "@":
        section, negative_section = sections[1], True
    elif value == 0 and len(sections) >= 3 and sections[2].strip() != "@":
        section = sections[2]
    section = _BRACKETED.sub("", section).strip()  # colours and conditions such as [Red] do not change the digits
    if not section:
        return ""  # an empty section shows nothing
    literal = _QUOTED.fullmatch(section)
    if literal:
        return literal.group(1)
    shape = _MASK.fullmatch(section)
    if not shape:
        return None  # a section this does not understand: the stored value is shown instead
    before, zeros, fraction, after = shape.groups()
    places = len(fraction) - 1 if fraction else 0
    with decimal.localcontext(decimal.Context(prec=400)):  # a float has at most 309 integer digits; the default 28 cannot hold 1e30.00
        rounded = abs(decimal.Decimal(repr(value))).quantize(decimal.Decimal(1).scaleb(-places), rounding=decimal.ROUND_HALF_UP)
    whole, dot, digits = f"{rounded:f}".partition(".")
    sign = "-" if value < 0 and not negative_section else ""
    return f"{sign}{before}{whole.zfill(len(zeros))}{dot}{digits}{after}"


def _sheet_cells(values, formulas) -> list:
    cells = []
    for value_row, formula_row in itertools.zip_longest(values.iter_rows(), formulas.iter_rows(), fillvalue=()):
        by_column = {cell.column: cell for cell in value_row if cell.value is not None}
        for cell in formula_row:
            if cell.value is None:
                continue
            formula = None
            if cell.data_type == "f":
                formula = getattr(cell.value, "text", cell.value)
                formula = str(formula)
                if not formula.startswith("="):
                    formula = "=" + formula
            cached = by_column.get(cell.column)
            if cached is None:
                cells.append(Cell(cell.coordinate, None, None, formula))
                continue
            cells.append(Cell(cell.coordinate, _display_text(cached.value, cached.number_format), _raw_text(cached.value), formula))
    return cells


def _dimension(cells) -> str | None:
    from openpyxl.utils.cell import column_index_from_string, coordinate_from_string, get_column_letter

    if not cells:
        return None
    columns, rows = [], []
    for cell in cells:
        column, row = coordinate_from_string(cell.address)
        columns.append(column_index_from_string(column))
        rows.append(row)
    return f"{get_column_letter(min(columns))}{min(rows)}:{get_column_letter(max(columns))}{max(rows)}"


def xlsx_workbook(path) -> Workbook:
    """Read display values and formulas together. A formula cell's value is the cache saved in the file and is not recalculated."""
    import openpyxl

    with _open_archive(path) as archive:
        images = _count_media(archive.namelist(), "xl/media/")
    # The format was decided by content, not extension, so pass file objects (openpyxl checks the extension of a name).
    with open(path, "rb") as value_file, open(path, "rb") as formula_file:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                values = openpyxl.load_workbook(value_file, read_only=True, data_only=True)
                formulas = openpyxl.load_workbook(formula_file, read_only=True, data_only=False)
                try:
                    sheets = []
                    for number, (value_sheet, formula_sheet) in enumerate(zip(values.worksheets, formulas.worksheets), 1):
                        # If the file's recorded range is wrong, cells get cut. Do not trust the range; read the actual cells.
                        value_sheet.reset_dimensions()
                        formula_sheet.reset_dimensions()
                        cells = _sheet_cells(value_sheet, formula_sheet)
                        sheets.append(Sheet(number, value_sheet.title, cells, _dimension(cells)))
                    stale = bool(getattr(getattr(formulas, "calculation", None), "fullCalcOnLoad", False))
                finally:
                    values.close()
                    formulas.close()
        except Exception as error:  # openpyxl raises different exceptions per format on broken files (OSError included)
            raise DocumentError("corrupt") from error
    return Workbook(sheets, images, stale)
