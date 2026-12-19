#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "olefile==0.47",
#     "openpyxl==3.1.5",
#     "pebble==5.2.3",
#     "pillow==13.0.0",
#     "pypdfium2==5.14.0",
# ]
# ///
"""The ultra-read skill's only entry point. It holds the parser, help text, dispatch and exit codes only."""
import argparse
import json
import os
import signal
import sys

if __name__ == "__mp_main__":
    # The parent stops the workers. When Ctrl-C reaches the whole process group, workers do not each print a traceback.
    signal.signal(signal.SIGINT, signal.SIG_IGN)

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_UNREADABLE = 3
EXIT_TOOL = 4
EXIT_INTERRUPTED = 130
_PAGE_NUMBER_LIMIT = 1_000_000
_CROP_MIN = 0.01  # any smaller and the renderer draws an empty image or the crop comes out empty


def _formatter(prog):
    # Help is read line by line. Wrapping to a width cuts it into fragments, so line breaks stay as written.
    return argparse.RawDescriptionHelpFormatter(prog, width=100000, max_help_position=32)


def _non_negative(text):
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return value


def _positive(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return value


def _page_range(text):
    """Turn `3`, `1-5`, `1,3,5-7` into a list of page numbers. Pages start at 1."""
    pages = set()
    for piece in text.split(","):
        first, dash, last = piece.partition("-")
        if not first.isdigit() or (dash and not last.isdigit()):
            raise argparse.ArgumentTypeError(f"page syntax is 3, 1-5, 1,3,5-7: {text}")
        start, stop = int(first), int(last) if dash else int(first)
        if start < 1 or stop < start:
            raise argparse.ArgumentTypeError(f"pages start at 1 and ranges go upward: {text}")
        if stop > _PAGE_NUMBER_LIMIT:
            raise argparse.ArgumentTypeError(f"page number is too large: {text}")
        pages.update(range(start, stop + 1))
    return sorted(pages)


def _crop(text):
    """Take left,top,right,bottom as fractions 0-1 of the page."""
    try:
        left, top, right, bottom = (float(piece) for piece in text.split(","))
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"--crop is four fractions left,top,right,bottom (e.g. 0,0.1,1,0.4): {text}") from error
    if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
        raise argparse.ArgumentTypeError(f"--crop values are between 0 and 1 with left<right and top<bottom: {text}")
    if right - left < _CROP_MIN - 1e-9 or bottom - top < _CROP_MIN - 1e-9:
        raise argparse.ArgumentTypeError(f"--crop region is too small. Width and height must each be at least 1% of the page: {text}")
    return left, top, right, bottom


# argparse names the type in its error ("invalid <name> value"), so the names say what is expected.
def _read_pages(text):
    return "all" if text == "all" else _page_range(text)


_non_negative.__name__ = "non-negative integer"
_read_pages.__name__ = "page range or all"
_positive.__name__ = "positive integer"
_page_range.__name__ = "page range"
_crop.__name__ = "region"

_TOP_HELP = """Find and read documents (hwp, hwpx, pdf, docx, pptx, xlsx) without converting them. The commands are the same whatever the format.

Each command's arguments, output and failures are in `<command> --help`.
"""

_SEARCH_HELP = """Find words in files or folders without splitting by format. There is no index: every search reads the originals, and the originals are never modified.

How matching works:
Text and query are folded with NFKC before matching (`①` becomes `1`, enclosed characters such as `㈜` are spelled out with parentheses, full-width becomes half-width). Compatibility jamo (bullets such as `ㅇ`) are kept as they are.
Matching is case-sensitive unless -i is given. -i compiles the query, --and words, file-name matching and hwp page finding with re.IGNORECASE; a --regex is left as written and only gets the flag. Python's rules apply, so `ß` does not match `ss`.
A plain query counts exact matches and spacing variants separately. Variants with punctuation in between are not caught; use `--regex` for those.
The match unit is the whole file for hwp, hwpx and docx, the page for pdf, the slide for pptx and the cell for xlsx. Words that cross a unit boundary are not found.
A line break is a paragraph boundary and is not crossed. Only pdf line breaks are typeset lines and are crossed.
Only text is seen. Text inside images is never found, nor the numbers plotted in Office charts or Word comments, which the text does not hold.

Which files are read:
Each PATH is a root; no PATH means the current folder. --glob is matched against a file's path relative to the root it was reached from (NFC, fnmatch, `*` also crosses `/`). A file reached from several roots or through symlinks is in scope if any of those paths is, is read once, and is reported under the smallest in-scope path whose name makes it a target (a `.txt` link to a PDF does not hide the PDF's own name), so the order of PATHs does not matter. Include and exclude globs are evaluated on each of those root-relative paths.
Hidden files and folders, and Office lock files (`~$name.docx` and the like), are skipped inside folders and not counted. A file given directly as a PATH is read even when hidden or a lock file; --glob still applies to it, matched against its name. Symlinks are followed, and a folder reached by several paths is walked under each of them.
The format is decided by content (an HWP named `.hwpx` is still read). Known non-targets (zip, doc, images, plain text, etc.) are not opened.

Output (one JSON document). --output picks how much comes back; whichever it is, the summary counts (files_scanned, documents_hit, exact_documents, spacing_only_documents, filename_only_documents, by_folder) and coverage are the same:
  documents (default): {summary, results, coverage} as below.
  files: {summary, files, coverage}. files[] is {path, kind, exact, spacing_variants} for every file with a body hit, most exact matches first, then most spacing variants, then path; a document group whose files match only by name, with no body hit, is counted in summary.filename_only_documents. --limit defaults to 500, --offset and next_offset step through this list, and --max-chars caps the JSON size of files (at least one entry is returned). No snippets and no hwp or hwpx pages are made, so --snippets and --context have no effect and it is cheaper.
  count: {summary, coverage}; returned is 0 and next_offset is null.
summary: globs ({include, exclude} as applied), query, files_scanned, documents_hit, exact_documents, spacing_only_documents, filename_only_documents, seconds, by_folder (documents per folder directly under the root), returned, next_offset, notes.
results[]: in rank order. document (name of the group of same-named files in one folder), filename_match (the name matched; listed even with 0 in the text), files, other_files (paths of files in the group that did not match), snippets.
files[]: path, kind, exact, spacing_variants, pages or cells (see below), page_basis.
  exact: number of exact matches, where a space in the query matches any run of spaces.
  spacing_variants: matches outside the exact ones, found by also allowing spaces between letters. False hits, where the letters run across two separate words, land here too.
  pages: each file's own pages. They say nothing about correspondence between files. [] means in the text but the page could not be fixed; null means the page is unknown. For hwp and hwpx, a file with exact matches lists only pages with an exact match, and a file with only spacing variants lists the variants' pages.
  cells (xlsx): up to 10 as `sheetNumber:sheetName!cell`; the rest are counted in cells_more.
  page_basis:
    physical: pdf physical page order. May differ from printed page numbers.
    estimated: hwp and hwpx pages as laid out by rhwp. Some pages differ from a same-named PDF (4-9% in samples).
    slide: pptx display order. sheet: xlsx sheet order. none: docx, or no tool to fix pages.
snippets[]: file (index into files, from 0), page (null for hwp and hwpx, the cell address for xlsx), exact, text. text is folded text, and exact snippets come first. The same text appears once per group.
coverage: what this run did not see. Lists hold up to 5 items, the rest is counted in more, and when --offset is not 0 only counts are given. To see everything use --coverage-only. Even when empty, text inside images was never seen.
  unreadable: files that could not be read. reason is one of encrypted, distribution (distribution-protected HWP), corrupt, not_a_document, unsupported, too_large, timeout, crashed, io.
  no_text: files read but with fewer than 50 non-space characters.
  image_only_pages: pdf pages with fewer than 20 non-space characters.
  embedded_images: number of images in formats other than pdf. Their pages are unknown.
  not_read: count by extension of non-target files that were not opened.
If the results exceed --max-chars they are cut and next_offset is given. Passing it to --offset continues, but the folder is read again. To filter many results, raise --limit and --max-chars and take them in one go into a file. A single result is returned even when it exceeds the limit.

Exit codes:
0: success. Also 0 with no hits and with unreadable files (reported in coverage).
2: usage error (missing path, regex error, empty query, --coverage-only with --output files or count).
130: interrupted.

For combinations `search` does not offer (another regex tool, two words on one line, etc.), pipe `text` into `rg` or `awk`.
"""

_TEXT_HELP = """Stream the extracted text. Use it to pipe into `rg` or `awk` for combinations `search` does not offer.

Which files are read:
Each PATH is a root; no PATH means the current folder. --glob is matched against a file's path relative to the root it was reached from (NFC, fnmatch, `*` also crosses `/`). A file reached from several roots or through symlinks is in scope if any of those paths is, is read once, and is reported under the smallest in-scope path whose name makes it a target (a `.txt` link to a PDF does not hide the PDF's own name), so the order of PATHs does not matter. Include and exclude globs are evaluated on each of those root-relative paths.
Hidden files and folders, and Office lock files (`~$name.docx` and the like), are skipped inside folders and not counted. A file given directly as a PATH is read even when hidden or a lock file; --glob still applies to it, matched against its name. Symlinks are followed, and a folder reached by several paths is walked under each of them.
The format is decided by content (an HWP named `.hwpx` is still read). Known non-targets (zip, doc, images, plain text, etc.) are not opened.

Output (stdout, one record per line):
path<TAB>unit<TAB>text
A record is a paragraph (hwp, hwpx, docx), a page (pdf, with its line breaks folded into spaces), a paragraph of a slide (pptx) or a cell (xlsx).
unit is a page number, a slide number, `2:Sheet1!B3`, or empty. It is empty for hwp, hwpx and docx: their text is read straight from the file, which stores no pages. hwp and hwpx pages come from laying the document out with rhwp, which `search` and `read --pages` do.
Backslash, tab, line feed and carriage return in text and path are written as `\\\\`, `\\t`, `\\n`, `\\r`.
text is folded with NFKC (`①` becomes `1`, enclosed characters such as `㈜` are spelled out with parentheses, full-width becomes half-width), with compatibility jamo (bullets such as `ㅇ`) kept as they are.
Only text is seen. Text inside images is not in the output.
Files appear in the order they finish. The coverage report comes at the end as one JSON line on stderr (`{"coverage": …}`), the same shape as `search`'s coverage: unreadable (path and reason), no_text (fewer than 50 non-space characters) and image_only_pages (pdf pages with fewer than 20 non-space characters) each give count, up to 5 items and the rest in more; embedded_images gives files and images counts outside pdf; not_read counts files not opened by extension. For every item use `search --coverage-only`.

Example: text folder | rg 'penalty.*cartel'
A command with a pipe or `$(...)` is outside the skill's pre-approval and may ask for permission. Work that --glob and `search --and` can do does not ask.

Exit codes:
0: success. Also 0 with unreadable files and when the reader closes first.
2: usage error (missing path).
130: interrupted.
"""


_READ_HELP = """Read one file. The path given is opened as is; it is never swapped for another file with the same name.

Output (first line is one JSON line, then the text):
{"path", "kind", "page_count", "page_basis", "pages_returned", "chars_total", "offset", "next_offset", "image_pages", "warnings"}
(text)
pdf: when a same-named PDF is in the same folder, this field gives its path. The text is this file's, not that PDF's (their contents may differ).
sheets (xlsx): [{n, name, dimension}].
pages_returned: pages in this chunk. image_pages: [{page, images, image_area}] for pages with images in this chunk. image_area is the fraction of the page area and is null outside pdf. For a whole-file hwp or hwpx read it covers every page of the document. null when unknown.
Pages are marked with a `[p.N]` heading. Images not in the text appear as `[image]`; a run of lines holding only images becomes one `[image ×N]` (image_pages keeps the counts). Unlike snippets, the text is not folded.

page_basis:
  physical: pdf physical page order. May differ from printed page numbers.
  estimated: hwp and hwpx pages as laid out by rhwp. Some pages differ from a same-named PDF.
  slide: pptx display order. sheet: xlsx sheet order. none: docx, or no tool to fix pages.

By format:
  hwp, hwpx: without --pages, the whole document (no page markers in the text; page_count and image_pages come from rhwp). With --pages, rhwp's text for those pages (with page headings and page warnings); --pages all gives every page that way.
  pdf: page headings `[p.N]`. pptx: slide headings `[p.N]`. docx: has no pages, so --pages is an error; read on with --offset.
  docx, pptx, xlsx: the numbers plotted in charts, Word comments and slide layout are not in the text.
  xlsx: per sheet, `## N: name (range)` and a table with column letters and row numbers. Empty rows and columns are dropped and the numbers stay as in the file. A cell shows its displayed value, `[value …]` when the stored value differs, and `[=…]` for a formula. A formula cell's value is the cache saved in the file and is not recalculated.
  HWP 3.x, .hml and .xls are attempted only (page_basis none).

warnings: [{code, pages, message}]. They are heuristics; no warning does not mean safe. They cover every page this call read, not only the pages in this chunk.
  empty_cells_with_images: the page has images and a table with empty cells. The values may be images. Look with `image`. For hwp and hwpx rhwp gives no image area, so any image counts and it often fires on pages whose only images are logos; a whole-file hwp or hwpx read has no pages to attach it to, so read with --pages (all for every page) to get it.
  images_not_in_text: pdf pages whose images cover at least 10% of the page, overlaps counted once (and that did not get empty_cells_with_images). What is inside the images (tables drawn as pictures, charts, screenshots) may be missing from the text; only the area is measured. Look with `image`.
  layout_suspect: columns or a two-page spread may have been taken for a table, or the reading order is mixed. Look with `--no-tables` or `image`.
  table_may_span_pages: a table spanning pages may appear whole on each page.
  stale_formula_cache: formula cell values may be out of date.
  page_count_unavailable: rhwp is unavailable, so pages are unknown.
  page_count_differs: hwp or hwpx whose rhwp page count differs from its one same-named PDF in the folder (the message gives both). Equal counts do not mean the pages correspond.
  pages_missing: pages asked for (all pages when --pages is absent; pdf, pptx, and hwp or hwpx with --pages) that the reader did not return, so their text is absent. A page returned with empty text is not listed, nor a pdf page with no text and no picture, nor (without --ocr) a pdf page that images_not_in_text or NEEDS_OCR already names. A pptx slide with no text is not listed either.
  Other kordoc codes (SKIPPED_IMAGE, NEEDS_OCR, OCR_LOW_CONF, etc.) are passed through as they are.

Tools: xlsx needs none. kordoc (about 461MB) reads the others, except that hwp and hwpx by page are read with rhwp (about 27MB), which also counts their pages. A missing or broken one is installed the first time it is needed, in up to 90 seconds; stderr says so.

Reading on: if the document exceeds --max-chars, next_offset is given. Passing it to --offset with the same arguments continues, and the chunks joined equal the whole text. This holds even when one page exceeds the limit.

Exit codes:
0: success.
2: usage error (missing path, --pages out of range (the message gives the page count), --pages on a format without pages, a non-target file, --no-tables or --ocr outside pdf, --ocr without --pages).
3: the target file cannot be read. stdout is {"error": {"code", "message"}} and code is one of encrypted, distribution, corrupt, not_a_document, unsupported, too_large, io.
4: a tool this read needs is missing and could not be installed, or it failed on this file. The message says which, what to do about a missing one, and what still reads this format. With --ocr, also when OCR could not run on a page (stdout stays empty and the message gives kordoc's cause); a page OCR ran on and found empty is an OCR_FAILED warning instead.
130: interrupted.
"""

_IMAGE_HELP = """Make page images or extract embedded images as PNG and the like, and give their paths. Open those paths with Read.

By format:
  pdf: draws the page, long side 1568px. --pages is required. source is render, page_basis is physical.
  hwp, hwpx: draws the page with rhwp, long side up to 1568px. --pages is required. source is render, page_basis is estimated. Drawn with system fonts, so it may differ slightly from the original. If rhwp is missing it is installed first (about 27MB, up to 90 seconds; stderr says so).
  When small text such as chart labels is not legible in the page image, redraw that region with --crop. There is no need to extract and enlarge the image file separately.
  pptx: extracts a slide's embedded images. --pages picks slides. source is embedded, page_basis is slide.
  docx, xlsx: extracts all embedded images (Office pages are not drawn). page is null and --pages is an error. source is embedded, page_basis is none.

Output (one JSON document): {"kind", "source", "page_basis", "images": [{"page", "path", "width", "height", "source_name"}], "skipped": [{"page", "source_name", "reason"}]}
path is absolute. BMP is converted to PNG. Formats that cannot be opened, such as EMF and WMF, go to skipped (reason: unsupported_format, too_large).

Where files go: --out-dir, otherwise `.ultra-read/pages/` in the working folder. Every call writes new files with a random suffix (`<12 hex>_p0007_<6 hex>.png`) and never overwrites an existing name, so calls running at once never share a file and nothing is reused. The folder is created only when writing, together with `.ultra-read/.gitignore` (`*`). Images older than a day are deleted only in the default folder. Nothing is deleted in --out-dir.
The default folder is inside the working folder, so Read opens it without asking. If --out-dir is outside the working folder, Read may ask for permission.

Exit codes:
0: success.
2: usage error (missing path, no --pages for pdf, hwp or hwpx, --pages out of range (the message gives the page count), --pages on a format without pages, --crop on another format, a non-target file).
3: the target file cannot be read or the destination cannot be written. stdout is {"error": {"code", "message"}}. If the working folder cannot be written, the message points to --out-dir.
4: rhwp is missing and could not be installed, or it failed on this file. The message says which, and what to do about a missing one.
130: interrupted.
"""

_DOCTOR_HELP = """Report the state of rhwp, Node, kordoc and the OCR models. read and image install what they need themselves, the first time they need it, so this is for checking, for installing ahead, and for an install that did not finish within their 90 seconds (--fix allows 900).

Where they are needed: rhwp 0.8.7 for hwp and hwpx pages, page reads and page images. Node and kordoc 4.24.43 for reading pdf, docx and pptx and for whole-file hwp and hwpx reads. search, text and xlsx reads work without them (only hwp and hwpx pages are empty, and notes says so).
Install locations, all under data_dir (data/ in the skill's folder): rhwp at bin/rhwp (hash-checked, about 27MB), kordoc at kordoc/ (npm, about 461MB). Anything there is safe to delete while nothing is being installed; the next read that needs it downloads it again. rhwp is looked for at its install location, then on PATH; kordoc only at its install location. Other versions are not used, and a kordoc that fails its check is replaced.
OCR models are not installed here. kordoc downloads them to ocr-models/ the first time `read --ocr` is used.

Output (one JSON document): {"data_dir", "rhwp": {"path", "version", "ok", "problem"}, "node": {...}, "kordoc": {...}, "ocr_models": {"ready"}, "fixed": [what this run installed]}
ok for kordoc means it has just read a small PDF, not only that its files are there; for rhwp, that the pinned version answers. problem says why ok is false and is null otherwise.

Exit codes:
0: success (also 0 when tools are missing, unless --fix; ok reports it).
4: an install by --fix failed or a tool still does not work after it, including when data_dir cannot be written (the message names the path).
"""


def _build_parser():
    parser = argparse.ArgumentParser(prog="ultra-read", description=_TOP_HELP, formatter_class=_formatter)
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    search = commands.add_parser("search", help="search files or folders regardless of format", description=_SEARCH_HELP, formatter_class=_formatter)
    search.add_argument("query", metavar="QUERY", help="words to find. A space matches any run of spaces")
    search.add_argument("paths", metavar="PATH", nargs="*", help="files or folders. Defaults to the current folder. A missing path exits with 2")
    search.add_argument("--and", dest="ands", metavar="Q", action="append", default=[], help="words that must also be in the same file's text. Repeatable. Matched the same way as the main query; counts and pages use the main query only. When given, file names are not matched")
    search.add_argument("--regex", action="store_true", help="treat QUERY and --and as Python regular expressions. Matched against the folded text with re.M; the query is not folded. Every match counts as exact")
    search.add_argument("--glob", metavar="G", action="append", default=[], help="match the path relative to the root with fnmatch (`*` also crosses `/`). Repeatable: a file is in scope if it matches any glob not starting with `!` (or there are none) and no glob starting with `!`. A leading `\\!` stands for a literal `!`")
    search.add_argument("--output", choices=("documents", "files", "count"), default="documents", help="how much to return (default documents): documents with snippets and pages, files (one line per file with a body hit, no snippets or pages), or count (summary and coverage only). The summary counts and coverage are the same in every mode")
    search.add_argument("-i", "--ignore-case", action="store_true", help="match regardless of case (re.IGNORECASE). A --regex is left as written")
    search.add_argument("--limit", type=_positive, default=None, help="entries per call (default 20 documents, or 500 files with --output files)")
    search.add_argument("--offset", type=_non_negative, default=0, help="entries to skip: documents, or files with --output files (default 0). Pass next_offset as is")
    search.add_argument("--max-chars", type=_positive, default=20000, help="character limit for the results part (default 20000)")
    search.add_argument("--snippets", type=_non_negative, default=3, help="snippets per document (default 3)")
    search.add_argument("--context", type=_non_negative, default=40, help="characters before and after a snippet (default 40)")
    search.add_argument("--coverage-only", action="store_true", help="give no results; print every coverage item as NDJSON, one per line, without limit. Each line has type (unreadable, no_text, image_only_pages, embedded_images, not_read) and path. QUERY does not affect coverage. Only with --output documents (the default)")

    read = commands.add_parser("read", help="read one file", description=_READ_HELP, formatter_class=_formatter)
    read.add_argument("file", metavar="FILE", help="file to read")
    read.add_argument("--pages", metavar="R", type=_read_pages, help="pages to read. Same syntax as Read's pages (3, 1-5, 1,3,5-7), or all. Pages start at 1. Slides for pptx, sheet numbers for xlsx. all reads every page with page headings and page warnings, which for hwp and hwpx is otherwise only a whole-file read without them; docx, HWP 3.x, .hml and .xls have no pages (exit 2)")
    read.add_argument("--values-only", action="store_true", help="xlsx only. Each cell shows only its displayed value: no `[value …]` and no `[=formula]`, and a formula without a saved value is empty. Much shorter for formula-heavy workbooks")
    read.add_argument("--no-tables", action="store_true", help="pdf only. Turn table detection off and output in reading order. For pages where columns or a spread were taken for a table. Real tables may break, so it is not the default")
    read.add_argument("--ocr", action="store_true", help="pdf only. OCR the given pages: pages without a text layer, and image regions kordoc finds on pages that have one. --pages is required. Takes 1-3 seconds per page and is hard to stop once started. Image values inside tables may not come out even with OCR. The first use downloads the models (about 18MB). For other formats look with `image`")
    read.add_argument("--offset", type=_non_negative, default=0, help="character position in the assembled text (default 0). Pass next_offset as is")
    read.add_argument("--max-chars", type=_positive, default=20000, help="characters to output this time (default 20000)")

    image = commands.add_parser("image", help="make page images or extract embedded images", description=_IMAGE_HELP, formatter_class=_formatter)
    image.add_argument("file", metavar="FILE", help="target file")
    image.add_argument("--pages", metavar="R", type=_page_range, help="pages or slides (3, 1-5, 1,3,5-7). Pages start at 1. The caller decides the range")
    image.add_argument("--crop", metavar="L,T,R,B", type=_crop, help="pdf, hwp and hwpx only. Draw only this region of the page, enlarged to a long side of up to 1568px (hwp and hwpx go up to 8 times the page's default size, so small regions come out smaller). Give left,top,right,bottom as fractions 0-1 of the page, width and height each at least 1%% (origin top left, e.g. 0,0.1,1,0.4)")
    image.add_argument("--out-dir", metavar="D", help="folder to write images to. Created if missing")

    text = commands.add_parser("text", help="stream the extracted text", description=_TEXT_HELP, formatter_class=_formatter)
    text.add_argument("paths", metavar="PATH", nargs="*", help="files or folders. Defaults to the current folder")
    text.add_argument("--glob", metavar="G", action="append", default=[], help="match the path relative to the root with fnmatch (`*` also crosses `/`). Repeatable: a file is in scope if it matches any glob not starting with `!` (or there are none) and no glob starting with `!`. A leading `\\!` stands for a literal `!`")

    doctor = commands.add_parser("doctor", help="report and install the required tools", description=_DOCTOR_HELP, formatter_class=_formatter)
    doctor.add_argument("--fix", action="store_true", help="install the pinned version of any tool that is missing, broken or of another version. Needs the network")
    return parser


def _print_json(document):
    print(json.dumps(document, ensure_ascii=False))


def _run_search(args):
    from ultra_read import search

    query = search.Query(args.query, tuple(args.ands), args.regex, args.snippets, args.context, args.ignore_case)
    if args.coverage_only and args.output != "documents":
        raise search.UsageError("--coverage-only gives coverage items only; it cannot be combined with --output files or count")
    if args.coverage_only:
        for record in search.coverage_records(args.paths, args.glob, query):
            _print_json(record)
    else:
        _print_json(search.run(args.paths, args.glob, query, limit=args.limit, offset=args.offset, max_chars=args.max_chars, output=args.output))
    return EXIT_OK


def _run_text(args):
    from ultra_read import scan

    scan.stream_text(args.paths, args.glob, sys.stdout, sys.stderr)
    return EXIT_OK


def _run_read(args):
    from ultra_read import reading

    result = reading.read(args.file, pages=args.pages, no_tables=args.no_tables, ocr=args.ocr, offset=args.offset, max_chars=args.max_chars, values_only=args.values_only)
    sys.stdout.write(json.dumps(result.header, ensure_ascii=False) + "\n" + result.text)
    sys.stdout.flush()
    return EXIT_OK


def _run_image(args):
    from ultra_read import images

    _print_json(images.make_images(args.file, pages=args.pages, out_dir=args.out_dir, crop=args.crop))
    return EXIT_OK


def _run_doctor(args):
    from ultra_read import health

    try:
        _print_json(health.run(fix=args.fix))
    except health.FixFailed as error:
        print(f"error: install failed: {error}", file=sys.stderr)
        return EXIT_TOOL
    return EXIT_OK


_COMMANDS = {"search": _run_search, "text": _run_text, "read": _run_read, "image": _run_image, "doctor": _run_doctor}


def _failure_classes():
    from ultra_read import reading, scan, search

    return {
        "usage": (scan.MissingPath, search.UsageError, reading.UsageProblem),
        "unreadable": (reading.Unreadable,),
        "tool": (reading.ToolUnavailable,),
    }


def main():
    # Paths on disk are written out as they are, even when they are not UTF-8.
    sys.stdout.reconfigure(encoding="utf-8", errors="surrogateescape")
    sys.stderr.reconfigure(encoding="utf-8", errors="surrogateescape")
    args = _build_parser().parse_args()
    failures = _failure_classes()
    try:
        return _COMMANDS[args.command](args)
    except KeyboardInterrupt:
        return EXIT_INTERRUPTED
    except BrokenPipeError:
        # The reader (`rg -m1`, `head`) closed first. Keep Python from failing again when it flushes at exit.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return EXIT_OK
    except failures["usage"] as error:
        message = f"no such path: {error}" if type(error).__name__ == "MissingPath" else str(error)
        print(f"error: {message}", file=sys.stderr)
        return EXIT_USAGE
    except failures["unreadable"] as error:
        _print_json({"error": {"code": error.code, "message": error.message}})
        return EXIT_UNREADABLE
    except failures["tool"] as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_TOOL


if __name__ == "__main__":
    sys.exit(main())
