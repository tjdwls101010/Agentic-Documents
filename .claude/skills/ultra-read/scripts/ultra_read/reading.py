"""read: per-format paths, reading on, warnings."""
import os
import re
import time
import unicodedata
from typing import NamedTuple

from . import extract, kordoc, normalize, ooxml, pdf, rhwp, toolbox
from .extract import ToolUnavailable, Unreadable, UsageProblem

__all__ = ["Reading", "read", "ToolUnavailable", "Unreadable", "UsageProblem"]

DEFAULT_MAX_CHARS = 20000
_OCR_SECONDS_PER_PAGE = 5
_OCR_SECONDS_BASE = 120

_IMAGE_MARK = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_EMPHASIS = re.compile(r"\*\*|</?u>")
_BLANK_LINES = re.compile(r"\n{3,}")
_SEPARATOR_CELL = re.compile(r":?-+:?")

# Seongjin: a heuristic for tables whose values are images. It warns when the data rows (header row excluded) have this many empty cells and the page has images, and either the images cover a set share of the page or the table's cells are largely empty. It catches the body wash p.17, self-preferencing p.35 and National Growth Fund p.7.
# Measured 2026-11-30 on 400 PDFs (2,347 pages) and 400 hwp/hwpx (2,252 pages) from the press corpus: it fires on 6.0% of PDF pages and 11.5% of hwp/hwpx pages, and on hwp/hwpx only 1 of 10 sampled hits had information missing from the text, because rhwp gives no image area and footer logos count as images. A rule that also needs the images to be large would fix that; rhwp would have to report image placement first.
_EMPTY_CELLS_MIN = 2
_IMAGE_AREA_MIN = 0.02
_EMPTY_RATIO_MIN = 0.3
_TABLE_ROWS_MIN = 3
# Seongjin: a PDF page whose images cover this share of the page holds content the text lacks: 12 of 15 sampled pages had values, charts or text only in the images (the misses were photos with captions already in the text and a watermark). It fires on a further 11% of PDF pages. Raise it if those warnings start being ignored.
_IMAGE_COVER_MIN = 0.10
# Seongjin: a heuristic for pages where prose was taken for a two-column table. It warns when a table has at least this many rows and more than half its rows have both cells at least this long (6 pages in the same sample). It catches the case book p.27.
_SENTENCE_TABLE_ROWS_MIN = 4
_SENTENCE_CELL_CHARS = 20

_KORDOC_DROPPED_WARNINGS = {"HIDDEN_TEXT_FILTERED"}
_KORDOC_CODES_TO_REASON = {
    "ENCRYPTED": "encrypted",
    "DRM_PROTECTED": "encrypted",
    "EMPTY_INPUT": "not_a_document",
    "CORRUPTED": "corrupt",
    "NO_SECTIONS": "corrupt",
    "UNSUPPORTED_FORMAT": "unsupported",
    "DECOMPRESSION_BOMB": "too_large",
    "ZIP_BOMB": "too_large",
    "OUTPUT_TOO_LARGE": "too_large",
    "FILE_NOT_FOUND": "io",
}
# kordoc's messages name its own CLI options. Replace them with the paths that work in this tool.
_KORDOC_MESSAGES = {
    "NEEDS_OCR": "no text layer. Look with `image` or read with `--ocr --pages`",
    "SKIPPED_IMAGE": "the content of an image region did not come out as text. Look with `image`",
    "OCR_FAILED": "OCR ran on these pages but found no text. Look with `image`",
}
# kordoc gives one code, OCR_FAILED, both to a page whose OCR could not run (a model download without network, a timeout) and to a page where OCR ran and found nothing. Only its message tells them apart; this phrase marks the second.
_OCR_FOUND_NOTHING = "OCR \uacb0\uacfc \uc5c6\uc74c"  # kordoc's Korean for "OCR result: none", escaped as in kordoc's own bundle
_OCR_HINT = "OCR could not run (the first use downloads the models and needs the network). Look at the pages with `image` instead"
# What still reads a format while kordoc or rhwp is missing.
_WITHOUT_KORDOC = {
    "pdf": "Without it, `text FILE` gives the text and `image FILE --pages R` draws the pages.",
    "docx": "Without it, `text FILE` gives the text.",
    "pptx": "Without it, `text FILE` gives the text.",
    "hwp": "Without it, `text FILE` still works, and so does `read FILE --pages all`, which uses rhwp.",
    "hwpx": "Without it, `text FILE` still works, and so does `read FILE --pages all`, which uses rhwp.",
}
_NOTHING_ELSE_READS_IT = "No other command here reads this format."
_WITHOUT_RHWP = "Without it, `text FILE` still works, and so does `read FILE` without --pages, which uses kordoc."
_REASON_TEXT = {
    "encrypted": "it is password-protected",
    "distribution": "it is a distribution document and its body is encrypted",
    "corrupt": "the file is corrupt",
    "not_a_document": "despite its extension it is not a document",
    "unsupported": "the format is not supported",
    "too_large": "it is too large once decompressed, so it was not read",
    "io": "the file cannot be read",
}


class Reading(NamedTuple):
    header: dict
    text: str


def _warning(code: str, pages, message: str) -> dict:
    return {"code": code, "pages": pages, "message": message}


def _unreadable(code: str) -> Unreadable:
    return Unreadable(code, _REASON_TEXT.get(code, code))


def clean_markdown(markdown: str) -> str:
    """Turn image marks into `[image]`, fold a run of image-only lines into one `[image ×N]`, and remove emphasis marks."""
    text = _fold_image_lines(markdown)
    text = _EMPHASIS.sub("", text)
    return _BLANK_LINES.sub("\n\n", text).strip("\n")


def _fold_image_lines(text: str) -> str:
    """Turn image marks into `[image]`. Image-only pages can carry dozens of them on their own lines; a run of such lines (blank lines between allowed) becomes one line with the count. Text that merely reads `[image]` is left alone."""
    out, run, gap = [], 0, []
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped and not _IMAGE_MARK.sub("", stripped).strip():
            run += len(_IMAGE_MARK.findall(stripped))
            gap = []
            continue
        line = _IMAGE_MARK.sub("[image]", line)
        if run and not stripped:
            gap.append(line)
            continue
        if run:
            out.append("[image]" if run == 1 else f"[image ×{run}]")
            out.extend(gap)
            run, gap = 0, []
        out.append(line)
    if run:
        out.append("[image]" if run == 1 else f"[image ×{run}]")
        out.extend(gap)
    return "\n".join(out)


def _tables(markdown: str) -> list:
    tables, current = [], []
    for line in markdown.split("\n"):
        stripped = line.strip()
        if stripped.startswith("|") and stripped.endswith("|") and len(stripped) > 1:
            current.append([cell.strip() for cell in stripped[1:-1].split("|")])
        elif current:
            tables.append(current)
            current = []
    if current:
        tables.append(current)
    return [[row for row in table if not all(_SEPARATOR_CELL.fullmatch(cell) for cell in row)] for table in tables]


def _empty_cell_stats(markdown: str) -> tuple:
    """Give the number of empty cells in data rows and the highest empty-cell ratio among the tables."""
    total = 0
    highest = 0.0
    for rows in _tables(markdown):
        if len(rows) < _TABLE_ROWS_MIN or len(rows[0]) < 2:
            continue
        cells = [cell for row in rows[1:] for cell in row]
        empty = sum(1 for cell in cells if not cell)
        total += empty
        if cells:
            highest = max(highest, empty / len(cells))
    return total, highest


def _values_may_be_pictures(markdown: str, image_entry: dict | None) -> bool:
    if not image_entry:
        return False
    empty, ratio = _empty_cell_stats(markdown)
    if empty < _EMPTY_CELLS_MIN:
        return False
    area = image_entry.get("image_area")
    return area is None or area >= _IMAGE_AREA_MIN or ratio >= _EMPTY_RATIO_MIN


def _has_sentence_table(markdown: str) -> bool:
    for rows in _tables(markdown):
        if not rows or len(rows[0]) != 2 or len(rows) < _SENTENCE_TABLE_ROWS_MIN:
            continue
        long_rows = sum(1 for row in rows if len(row) == 2 and len(row[0]) >= _SENTENCE_CELL_CHARS and len(row[1]) >= _SENTENCE_CELL_CHARS)
        if long_rows * 2 >= len(rows):
            return True
    return False


def _heuristic_warnings(markdown_by_page: dict, images_by_page: dict, multi_column_pages=(), covered_pages=()) -> list:
    """covered_pages: pdf pages whose images cover at least _IMAGE_COVER_MIN of the page (measured unrounded by the pdf unit)."""
    empty_pages = sorted(page for page, text in markdown_by_page.items() if _values_may_be_pictures(text, images_by_page.get(page)))
    layout_pages = sorted({*multi_column_pages, *(page for page, text in markdown_by_page.items() if _has_sentence_table(text))})
    warnings = []
    if empty_pages:
        warnings.append(_warning("empty_cells_with_images", empty_pages, "the page has images and a table with empty cells. The values may be images; look with `image`"))
    covered = sorted(page for page in covered_pages if page not in empty_pages)  # includes pages the reader dropped: their pictures are still there
    if covered:
        warnings.append(_warning("images_not_in_text", covered, "images cover at least 10% of these pages; tables, charts or text inside them may be missing from the text. Look with `image`"))
    if layout_pages:
        warnings.append(_warning("layout_suspect", layout_pages, "columns or a two-page spread may have been taken for a table, or the reading order is mixed. Look with `--no-tables` or `image`"))
    return warnings


def _kordoc_warnings(raw: list, pages_read=()) -> list:
    merged = {}
    for item in raw:
        code = item.get("code") or "KORDOC"
        if code in _KORDOC_DROPPED_WARNINGS:
            continue
        entry = merged.setdefault(code, _warning(code, [], _KORDOC_MESSAGES.get(code, item.get("message", ""))))
        page = item.get("page")
        if isinstance(page, int) and page not in entry["pages"]:
            entry["pages"].append(page)
    for entry in merged.values():
        entry["pages"].sort()
    # An OCR warning about the whole document carries no page. It speaks of all the pages read.
    if "NEEDS_OCR" in merged and not merged["NEEDS_OCR"]["pages"]:
        merged["NEEDS_OCR"]["pages"] = sorted(pages_read)
    return list(merged.values())


def _missing_pages(requested, returned, blank=lambda pages: set()) -> list:
    """Pages asked for that the reader did not return at all. A page returned with empty text is not missing, and neither is one the file itself shows blank (blank(pages) names those; kordoc leaves them out of an explicit request)."""
    missing = set(requested) - set(returned)
    if missing:
        missing -= blank(missing)
    missing = sorted(missing)
    if not missing:
        return []
    return [_warning("pages_missing", missing, "the reader returned nothing for these pages, so their text is absent. Look with `image` or read them again with `--pages`")]


def _same_name_pdfs(path: str) -> list:
    folder, name = os.path.split(path)
    stem = normalize.document_stem(name)
    try:
        names = os.listdir(folder or os.curdir)
    except OSError:
        return []
    return [os.path.join(folder, other) for other in sorted(names) if other != name and other.lower().endswith(".pdf") and normalize.document_stem(other) == stem]


def _page_count_warning(path: str, count: int) -> list:
    """Compare rhwp's page count with the one same-named PDF, when there is exactly one and it opens."""
    twins = _same_name_pdfs(path)
    if len(twins) != 1:
        return []
    try:
        twin_count = pdf.page_count(twins[0])
    except (pdf.DocumentError, OSError):  # a dangling link, a folder, a file gone since the listing: no comparison
        return []
    if twin_count == count:
        return []
    message = f"rhwp lays this file out in {count} pages but the same-named PDF has {twin_count}, so page numbers here and in the PDF drift apart. Cite pages from the PDF, or check with `image`"
    return [_warning("page_count_differs", [], message)]


def _check_pages(pages, count: int) -> None:
    beyond = [page for page in pages if page > count]
    if beyond:
        raise UsageProblem(f"--pages is out of range: {beyond[0]}. This document's page count is {count}")


def _blank_pdf_pages(path: str, named=frozenset()):
    """Pages whose absence needs no pages_missing: no text character and no picture, or (named) a page another warning already names."""

    def blank(pages) -> set:
        try:
            return pdf.blank_pages(path, sorted(pages)) | (set(pages) & set(named))
        except (pdf.DocumentError, OSError):  # cannot reopen it: only what another warning names is left out
            return set(pages) & set(named)

    return blank


def _blank_slides(path: str):
    def blank(pages) -> set:
        try:
            texts = ooxml.pptx_slides(path).texts
        except ooxml.DocumentError:
            return set()
        return {page for page in pages if page <= len(texts) and not texts[page - 1].strip()}

    return blank


def _tool_unavailable(error: kordoc.ToolError, kind: str) -> ToolUnavailable:
    """Tell a tool that is missing for every session from a failure on this one file, where a repair would change nothing."""
    ways = _WITHOUT_KORDOC.get(kind, _NOTHING_ELSE_READS_IT)
    if error.reason == "no_node":
        return ToolUnavailable(f"{error}, and kordoc, which reads this format, needs it. Install Node.js, which brings npm. {toolbox.lasts()} {ways}")
    if error.reason in ("install_failed", "not_installed", "busy"):
        return ToolUnavailable(f"{error}. {toolbox.way_out(busy=error.reason == 'busy')} {ways}")
    if error.reason == "missing_part":
        return ToolUnavailable(f"{error}. Its install passes a check on a small PDF; if this repeats, delete {kordoc.installed_root()} and the next read installs it again. {ways}")
    return ToolUnavailable(f"kordoc failed on this file: {error}. {ways}")


def _kordoc_parse(path: str, kind: str, options: dict, deadline: float, *, timeout: float = kordoc.DEFAULT_TIMEOUT) -> kordoc.Parsed:
    """Parse, putting a missing or broken kordoc right first when that is what failed. The one retry follows either a repair or a check that found the install sound."""
    request = {"ocr": False, "images": False, "tableFormat": "gfm", **options}
    try:
        try:
            return kordoc.parse(path, request, timeout=timeout)
        except kordoc.ToolError as error:
            if error.reason not in kordoc.REPAIRABLE:
                raise
        kordoc.ensure(deadline)
        return kordoc.parse(path, request, timeout=timeout)
    except kordoc.ToolError as error:
        raise _tool_unavailable(error, kind) from error


def _failure_reason(failure: kordoc.ParseFailure) -> Unreadable:
    return Unreadable(_KORDOC_CODES_TO_REASON.get(failure.code, "corrupt"), failure.message)


def _join_pages(markdown_by_page: dict) -> tuple:
    """Assemble the pages with page headings. Also give each page's (start, end) position in the assembled text."""
    pieces = []
    spans = {}
    position = 0
    for page in sorted(markdown_by_page):
        piece = f"[p.{page}]\n{markdown_by_page[page]}"
        if pieces:
            position += 2
        spans[page] = (position, position + len(piece))
        pieces.append(piece)
        position += len(piece)
    return "\n\n".join(pieces), spans


class _Assembled(NamedTuple):
    kind: str
    page_count: int | None
    page_basis: str
    text: str
    spans: dict  # page -> position in the assembled text. Empty for documents without pages
    images: dict  # page -> {"images", "image_area"}, None when unknown
    warnings: list
    extra: dict


def _read_pdf(path: str, pages, no_tables: bool, ocr: bool, deadline: float) -> _Assembled:
    try:
        count = pdf.page_count(path)
    except pdf.DocumentError as error:
        raise _unreadable(error.reason) from error
    if pages == "all":
        pages = list(range(1, count + 1))
    if pages:
        _check_pages(pages, count)
    options = {}
    if pages:
        options["pages"] = list(pages)
    if no_tables:
        options["tables"] = False
    if ocr:
        options["ocr"] = True
    timeout = _OCR_SECONDS_PER_PAGE * len(pages) + _OCR_SECONDS_BASE if ocr else kordoc.DEFAULT_TIMEOUT
    try:
        parsed = _kordoc_parse(path, "pdf", options, deadline, timeout=timeout)
    except kordoc.ParseFailure as failure:
        if ocr and failure.code not in _KORDOC_CODES_TO_REASON:
            raise ToolUnavailable(f"{_OCR_HINT}: {failure.code}: {failure.message}") from failure
        if failure.code != "IMAGE_BASED_PDF":
            raise _failure_reason(failure) from failure
        # A PDF without a text layer is not unreadable; it is a document to look at as images.
        selected = list(pages) if pages else list(range(1, count + 1))
        warning = _warning("NEEDS_OCR", selected, "no text layer. Look with `image` or read with `--ocr --pages`")
        return _Assembled("pdf", count, "physical", "", {}, {}, [warning], {})
    if ocr:
        _raise_if_ocr_did_not_run(parsed.warnings)
    markdown = {number: clean_markdown(text) for number, text in parsed.pages}
    raw_markdown = dict(parsed.pages)
    text, spans = _join_pages(markdown)
    try:
        layouts = pdf.page_layouts(path, sorted(set(raw_markdown) | set(pages or range(1, count + 1))), columns=set(raw_markdown))  # pages the reader dropped too, images only
    except pdf.DocumentError as error:
        raise _unreadable(error.reason) from error
    images = {page: {"images": layout.images, "image_area": layout.image_area} for page, layout in layouts.items() if layout.images and page in raw_markdown}
    covered = {page for page, layout in layouts.items() if layout.image_cover >= _IMAGE_COVER_MIN}
    multi_column = [page for page, layout in layouts.items() if layout.multi_column and page in raw_markdown]
    warnings = _heuristic_warnings(raw_markdown, images, multi_column, covered)
    requested = list(pages) if pages else list(range(1, count + 1))
    warnings += _kordoc_warnings(parsed.warnings, requested)
    # Without --ocr, a dropped page that images_not_in_text or NEEDS_OCR already names is not listed again; with --ocr its text was the point.
    named = set() if ocr else {page for warning in warnings if warning["code"] in ("images_not_in_text", "NEEDS_OCR") for page in warning["pages"]}
    warnings += _missing_pages(requested, raw_markdown, _blank_pdf_pages(path, named))
    return _Assembled("pdf", count, "physical", text, spans, images, warnings, {})


def _raise_if_ocr_did_not_run(warnings) -> None:
    """Exit 4 rather than return text missing pages that were never recognised. A page OCR ran on and found empty stays a warning."""
    failed = [item for item in warnings if item.get("code") == "OCR_FAILED" and _OCR_FOUND_NOTHING not in (item.get("message") or "")]
    if failed:
        causes = "; ".join(item.get("message") or "no message" for item in failed)
        raise ToolUnavailable(f"{_OCR_HINT}. kordoc said: {causes}")


def _validate_by_extract(path: str) -> None:
    extracted = extract.extract(path)
    if extracted.error:
        raise _unreadable(extracted.error)


def _image_counts(markdown_by_page: dict) -> dict:
    counts = {}
    for page, text in markdown_by_page.items():
        count = len(_IMAGE_MARK.findall(text))
        if count:
            counts[page] = {"images": count, "image_area": None}
    return counts


def _read_hancom(path: str, kind: str, pages, deadline: float) -> _Assembled:
    _validate_by_extract(path)
    if pages:
        try:
            binary = rhwp.ensure(deadline)
            if pages == "all":  # one Markdown export gives every page and the count
                found = rhwp.markdown_pages(path, binary)
                count = found.page_count
                pages = list(range(1, count + 1))
            else:
                count = rhwp.page_count(path, binary)
                _check_pages(pages, count)
                found = rhwp.markdown_pages(path, binary, pages)
        except rhwp.InstallError as error:
            raise ToolUnavailable(f"reading by page needs rhwp. {error}. {toolbox.way_out(busy=error.busy)} {_WITHOUT_RHWP}") from error
        except rhwp.ToolError as error:
            raise ToolUnavailable(f"rhwp failed on this file: {error}. {_WITHOUT_RHWP}") from error
        raw = {page: found.pages[page] for page in pages if page in found.pages}
        text, spans = _join_pages({page: clean_markdown(value) for page, value in raw.items()})
        images = _image_counts(raw)
        warnings = [_warning("table_may_span_pages", list(pages), "a table spanning pages may appear whole on each page")]
        warnings += _heuristic_warnings(raw, images)
        warnings += _missing_pages(pages, found.pages)
        warnings += _page_count_warning(path, count)
        return _Assembled(kind, count, "estimated", text, spans, images, warnings, {})
    try:
        parsed = _kordoc_parse(path, kind, {}, deadline)
    except kordoc.ParseFailure as failure:
        raise _failure_reason(failure) from failure
    text = clean_markdown(parsed.markdown)
    warnings = _kordoc_warnings(parsed.warnings)
    try:
        found = rhwp.markdown_pages(path, rhwp.ensure(deadline))
    except rhwp.ToolError as error:
        fix = f". {toolbox.way_out(busy=error.busy, what='counting its pages')}" if isinstance(error, rhwp.InstallError) else ""
        warnings.append(_warning("page_count_unavailable", [], f"the page count and pages with images are unknown: {error}{fix}"))
        return _Assembled(kind, None, "none", text, {}, None, warnings, {})
    warnings += _page_count_warning(path, found.page_count)
    return _Assembled(kind, found.page_count, "estimated", text, {}, _image_counts(found.pages), warnings, {})


def _read_docx(path: str, pages, deadline: float) -> _Assembled:
    if pages:
        raise UsageProblem("docx has no pages. Read on with `--offset`")
    _validate_by_extract(path)
    try:
        parsed = _kordoc_parse(path, "docx", {}, deadline)
    except kordoc.ParseFailure as failure:
        raise _failure_reason(failure) from failure
    return _Assembled("docx", None, "none", clean_markdown(parsed.markdown), {}, None, _kordoc_warnings(parsed.warnings), {})


def _read_pptx(path: str, pages, deadline: float) -> _Assembled:
    try:
        count = len(ooxml.slide_media(path))
    except ooxml.DocumentError as error:
        raise _unreadable(error.reason) from error
    if pages == "all":
        pages = list(range(1, count + 1))
    if pages:
        _check_pages(pages, count)
    try:
        parsed = _kordoc_parse(path, "pptx", {"pages": list(pages)} if pages else {}, deadline)
    except kordoc.ParseFailure as failure:
        raise _failure_reason(failure) from failure
    raw = dict(parsed.pages)
    text, spans = _join_pages({page: clean_markdown(value) for page, value in raw.items()})
    images = _image_counts(raw)
    requested = list(pages) if pages else list(range(1, count + 1))
    warnings = _heuristic_warnings(raw, images) + _kordoc_warnings(parsed.warnings, requested)
    warnings += _missing_pages(requested, raw, _blank_slides(path))
    return _Assembled("pptx", count, "slide", text, spans, images, warnings, {})


def _escape_cell(text: str) -> str:
    return text.replace("|", "\\|")


def _sheet_markdown(sheet, values_only: bool = False) -> str:
    title = f"## {sheet.number}: {sheet.name}" + (f" ({sheet.dimension})" if sheet.dimension else " (empty sheet)")
    cells = [cell for cell in sheet.cells if cell.display] if values_only else sheet.cells
    if not cells:
        return title
    rows = {}
    for cell in cells:
        letters = re.match(r"[A-Z]+", cell.address).group()
        rows.setdefault(int(cell.address[len(letters) :]), {})[letters] = _escape_cell((cell.display or "") if values_only else cell.line)
    columns = sorted({letters for row in rows.values() for letters in row}, key=lambda letters: (len(letters), letters))
    lines = [title, "| row | " + " | ".join(columns) + " |", "| --- | " + " | ".join("---" for _ in columns) + " |"]
    for number in sorted(rows):
        lines.append(f"| {number} | " + " | ".join(rows[number].get(letters, "") for letters in columns) + " |")
    return "\n".join(lines)


def _read_xlsx(path: str, pages, values_only: bool = False) -> _Assembled:
    try:
        workbook = ooxml.xlsx_workbook(path)
    except ooxml.DocumentError as error:
        raise _unreadable(error.reason) from error
    count = len(workbook.sheets)
    if pages == "all":
        pages = list(range(1, count + 1))
    if pages:
        _check_pages(pages, count)
    chosen = [sheet for sheet in workbook.sheets if not pages or sheet.number in pages]
    pieces = []
    spans = {}
    position = 0
    for sheet in chosen:
        piece = _sheet_markdown(sheet, values_only)
        if pieces:
            position += 2
        spans[sheet.number] = (position, position + len(piece))
        pieces.append(piece)
        position += len(piece)
    warnings = []
    if workbook.stale_formula_cache:
        warnings.append(_warning("stale_formula_cache", [], "the workbook is marked to recalculate when opened. Formula cell values are the saved cache and cannot be taken as calculated results"))
    extra = {"sheets": [{"n": sheet.number, "name": sheet.name, "dimension": sheet.dimension} for sheet in workbook.sheets]}
    return _Assembled("xlsx", count, "sheet", "\n\n".join(pieces), spans, {}, warnings, extra)


def _read_by_kordoc_only(path: str, kind: str, pages, deadline: float) -> _Assembled:
    if pages:
        raise UsageProblem(f"{kind} has no tool to fix pages. Read on with `--offset`")
    try:
        parsed = _kordoc_parse(path, kind, {}, deadline)
    except kordoc.ParseFailure as failure:
        raise _failure_reason(failure) from failure
    return _Assembled(kind, None, "none", clean_markdown(parsed.markdown), {}, None, _kordoc_warnings(parsed.warnings), {})


def _kind_of(path: str) -> str:
    if not os.path.exists(path):
        raise UsageProblem(f"no such path: {path}")
    if os.path.isdir(path):
        raise UsageProblem(f"folders are not read. Give a file: {path}")
    try:
        kind = extract.sniff(path)
    except OSError as error:
        raise _unreadable("io") from error
    if kind is not None:
        return kind
    if extract.has_document_extension(path):
        # The extension says document but the content is not. Ask the extractor why it cannot be read.
        raise _unreadable(extract.extract(path).error or "not_a_document")
    raise UsageProblem(f"not a target format (hwp, hwpx, pdf, docx, pptx, xlsx). Open plain text and images with Read: {path}")


def read(path: str, *, pages=None, no_tables: bool = False, ocr: bool = False, offset: int = 0, max_chars: int = DEFAULT_MAX_CHARS, values_only: bool = False) -> Reading:
    """pages: a list of page numbers, "all", or None."""
    kind = _kind_of(path)
    if values_only and kind != "xlsx":
        raise UsageProblem("--values-only is for xlsx only")
    if no_tables and kind != "pdf":
        raise UsageProblem("--no-tables is for pdf only")
    if ocr and kind != "pdf":
        raise UsageProblem("--ocr is for pdf only. For text inside images in other formats, look with `image`")
    if ocr and not pages:
        raise UsageProblem("--ocr needs --pages (it takes 1-3 seconds per page)")
    if pages == "all" and kind not in ("pdf", "hwp", "hwpx", "pptx", "xlsx"):
        raise UsageProblem(f"--pages all needs a format with pages (pdf, hwp, hwpx, pptx, xlsx); {kind} has none. Read on with `--offset`")
    deadline = time.monotonic() + toolbox.AUTOMATIC_SECONDS  # for any install this read needs, kordoc's and rhwp's together
    if kind == "pdf":
        assembled = _read_pdf(path, pages, no_tables, ocr, deadline)
    elif kind in ("hwp", "hwpx"):
        assembled = _read_hancom(path, kind, pages, deadline)
    elif kind == "docx":
        assembled = _read_docx(path, pages, deadline)
    elif kind == "pptx":
        assembled = _read_pptx(path, pages, deadline)
    elif kind == "xlsx":
        assembled = _read_xlsx(path, pages, values_only)
    else:
        assembled = _read_by_kordoc_only(path, kind, pages, deadline)
    return _finish(path, assembled, offset, max_chars)


def _finish(path: str, assembled: _Assembled, offset: int, max_chars: int) -> Reading:
    total = len(assembled.text)
    end = offset + max_chars
    chunk = assembled.text[offset:end]
    returned = [page for page, (start, stop) in sorted(assembled.spans.items()) if start < end and stop > offset]
    if assembled.images is None:
        image_pages = None
    else:
        # Formats with pages report only this chunk's pages, so the header line does not grow with the page count.
        visible = returned if assembled.spans else sorted(assembled.images)
        image_pages = [{"page": page, **assembled.images[page]} for page in visible if page in assembled.images]
    header = {
        "path": path,
        "kind": assembled.kind,
        "page_count": assembled.page_count,
        "page_basis": assembled.page_basis,
        "pages_returned": returned,
        "chars_total": total,
        "offset": offset,
        "next_offset": end if end < total else None,
        "image_pages": image_pages,
        "warnings": assembled.warnings,
        **assembled.extra,
    }
    if assembled.kind != "pdf":
        twins = _same_name_pdfs(path)
        if twins:
            header["pdf"] = twins[0]
    return Reading(header, chunk)
