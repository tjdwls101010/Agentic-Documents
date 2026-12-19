"""Matching, ranking, snippets, pages, coverage report."""
import json
import os
import re
import time
from contextlib import closing
from dataclasses import dataclass, replace
from functools import lru_cache

from . import normalize, rhwp, scan

RESULTS_CHAR_LIMIT = 20000
CELL_LIMIT = 10
FOLDER_LIMIT = 20
_PAGE_TIMEOUT_MARGIN = 5.0
_SPACES = re.compile(r"\s+")
_DOCTOR_NOTE = "pages could not be fixed for some hwp or hwpx files (pages is null). Install rhwp or check its state with `doctor --fix`"
_NOTHING_IN_SCOPE = "no target file was in scope, so 0 hits says nothing about the words. Hidden files and folders inside a PATH are skipped; give one as a PATH to search it"
_ARGUMENT_ORDER = "search takes one QUERY first, then PATHs. Quote a phrase; use --and for words that must all appear, or --regex 'a|b' for any of them"


class UsageError(Exception):
    """A usage error that ends with exit code 2."""


@dataclass(frozen=True)
class Query:
    text: str
    ands: tuple = ()
    regex: bool = False
    snippets: int = 3
    context: int = 40
    ignore_case: bool = False


OUTPUTS = ("documents", "files", "count")
FILES_LIMIT = 500


@lru_cache(maxsize=8)
def _patterns(text: str, is_regex: bool, line_wrapped: bool, ignore_case: bool = False):
    """Give (exact, loose). For a regex both are the same."""
    if is_regex:
        compiled = normalize.regex(text, ignore_case)
        return compiled, compiled
    return normalize.patterns(text, line_wrapped=line_wrapped, ignore_case=ignore_case)


def validate(query: Query) -> None:
    for text in (query.text, *query.ands):
        try:
            _patterns(text, query.regex, False, query.ignore_case)
        except re.error as error:
            raise UsageError(f"regex error: {text}: {error}") from error
        except ValueError as error:
            raise UsageError(str(error)) from error


def _spans(pattern, text) -> list:
    return [match.span() for match in pattern.finditer(text) if match.end() > match.start()]


def _snippet(text: str, span: tuple, context: int) -> str:
    start, end = span
    return _SPACES.sub(" ", text[max(0, start - context) : end + context]).strip()


def _has_match(pattern, text: str) -> bool:
    """A zero-length match (`z*`) does not count as a match."""
    return any(match.end() > match.start() for match in pattern.finditer(text))


def _variant_spans(pattern, text: str, exact_spans: list) -> list:
    """Find variants outside the exact matches. Counted separately, one exact match would also count as a variant where they overlap."""
    spans = []
    position = 0
    for start, end in [*exact_spans, (len(text), len(text))]:
        spans.extend(match.span() for match in pattern.finditer(text, position, start) if match.end() > match.start())
        position = end
    return spans


def _search_file(path: str, extracted, query: Query) -> dict:
    """Runs inside a worker. Returns only counts and snippet candidates, not the text."""
    exact_pattern, loose_pattern = _patterns(query.text, query.regex, extracted.line_wrapped, query.ignore_case)
    and_patterns = [_patterns(text, query.regex, extracted.line_wrapped, query.ignore_case)[1] for text in query.ands]
    unmet = list(and_patterns)
    exact_total = variant_total = 0
    units = []
    exact_snippets = []
    variant_snippets = []
    for unit, raw in extracted.parts:
        folded = normalize.fold(raw)
        if unmet:
            unmet = [pattern for pattern in unmet if not _has_match(pattern, folded)]
        exact_spans = _spans(exact_pattern, folded)
        variant_spans = [] if query.regex else _variant_spans(loose_pattern, folded, exact_spans)
        if not exact_spans and not variant_spans:
            continue
        exact_total += len(exact_spans)
        variant_total += len(variant_spans)
        units.append(unit)
        for span in exact_spans[: query.snippets - len(exact_snippets)]:
            exact_snippets.append({"page": unit, "exact": True, "text": _snippet(folded, span, query.context)})
        for span in variant_spans[: query.snippets - len(variant_snippets)]:
            variant_snippets.append({"page": unit, "exact": False, "text": _snippet(folded, span, query.context)})
    hit = bool(units) and not unmet
    return {
        "kind": extracted.kind,
        "hit": hit,
        "exact": exact_total if hit else 0,
        "spacing_variants": variant_total if hit else 0,
        "units": units if hit else [],
        "snippets": (exact_snippets + variant_snippets) if hit else [],
    }


def _matching_pages(path: str, query: Query, binary: str, exact: bool) -> list:
    """Runs inside a worker: match the main query against rhwp's page text, whose line breaks are typeset lines. --and words are not used for pages.

    A file with exact matches is paged by the exact match only, so a page holding just a spacing variant is not listed; a file with variants only is paged by the variant.
    """
    texts = [normalize.fold(text) for text in rhwp.page_texts(path, binary)]
    if query.regex:
        patterns = [_patterns(query.text, True, True, query.ignore_case)[0]]
    elif exact:
        # A bare line break between words is ambiguous; use it only when no page has the words with a real space.
        patterns = [normalize.typeset_exact(query.text, query.ignore_case), normalize.typeset_exact(query.text, query.ignore_case, strict=False)]
    else:
        patterns = [_patterns(query.text, False, True, query.ignore_case)[1]]
    for pattern in patterns:
        found = [number for number, text in enumerate(texts, 1) if _has_match(pattern, text)]
        if found:
            return found
    return []


def _page_job(item: tuple, query: Query, binary: str):
    path, exact = item
    try:
        return _matching_pages(path, query, binary, exact)
    except rhwp.ToolError:
        return None


_PAGE_BASIS = {"pdf": "physical", "pptx": "slide", "xlsx": "sheet", "docx": "none", "hwp": "estimated", "hwpx": "estimated"}


def _file_entry(path: str, found: dict) -> dict:
    entry = {"path": path, "kind": found["kind"], "exact": found["exact"], "spacing_variants": found["spacing_variants"]}
    kind = found["kind"]
    if kind == "xlsx":
        entry["cells"] = found["units"][:CELL_LIMIT]
        entry["cells_more"] = max(0, len(found["units"]) - CELL_LIMIT)
    elif kind in ("pdf", "pptx"):
        entry["pages"] = found["units"]
    else:
        entry["pages"] = None
    entry["page_basis"] = _PAGE_BASIS[kind]
    return entry


def _merge_snippets(files, found_by_path, limit: int) -> list:
    """Exact snippets first; the same text appears once per group."""
    # The paths are in files. Repeating them in every snippet would make half the output paths and cost context.
    candidates = [{"file": index, **snippet} for index, entry in enumerate(files) for snippet in found_by_path[entry["path"]]["snippets"]]
    candidates.sort(key=lambda snippet: not snippet["exact"])
    picked = []
    seen = set()
    for snippet in candidates:
        key = _SPACES.sub("", snippet["text"])
        if key in seen:
            continue
        seen.add(key)
        picked.append(snippet)
        if len(picked) == limit:
            break
    return picked


def _rank(document: dict) -> tuple:
    files = document["files"]
    return (
        -max((entry["exact"] for entry in files), default=0),
        -max((entry["spacing_variants"] for entry in files), default=0),
        not document["filename_match"],
        document["_path"],
    )


def _filename_pattern(query: Query):
    if query.ands:
        return None
    return _patterns(query.text, query.regex, True, query.ignore_case)[1]


def _build_documents(targets, found_by_path, query: Query) -> list:
    groups = {}
    for target in targets:
        groups.setdefault(scan.document_key(target.path), []).append(target)
    name_pattern = _filename_pattern(query)
    documents = []
    for (_, stem), members in groups.items():
        files = [_file_entry(t.path, found_by_path[t.path]) for t in members if found_by_path.get(t.path, {}).get("hit")]
        name_hit = bool(name_pattern and _has_match(name_pattern, normalize.fold(stem)))
        if not files and not name_hit:
            continue
        hit_paths = {entry["path"] for entry in files}
        documents.append(
            {
                "document": stem,
                "filename_match": name_hit,
                "files": files,
                "other_files": [t.path for t in members if t.path not in hit_paths],
                "snippets": _merge_snippets(files, found_by_path, query.snippets),
                "_folder": members[0].relative.split(os.sep)[0] if os.sep in members[0].relative else ".",
                "_path": os.path.join(os.path.dirname(members[0].path), stem),
            }
        )
    documents.sort(key=_rank)
    return documents


def _resolve_hancom_pages(documents, query: Query, notes: list) -> None:
    """Fix pages with rhwp only for the hwp and hwpx files in the returned results. Each file states its own pages."""
    entries = {entry["path"]: entry for document in documents for entry in document["files"] if entry["kind"] in ("hwp", "hwpx")}
    if not entries:
        return
    binary = rhwp.find()
    failed = False
    if binary is None:
        failed = True
    else:
        with closing(
            scan.run_isolated(_page_job, [(path, entry["exact"] > 0) for path, entry in entries.items()], timeout=rhwp.PAGE_TEXT_TIMEOUT + _PAGE_TIMEOUT_MARGIN, args=(query, binary))
        ) as outcomes:
            for outcome in outcomes:
                if outcome.failure is None and outcome.value is not None:
                    entries[outcome.item[0]]["pages"] = outcome.value
                else:
                    failed = True
    for entry in entries.values():
        if entry["pages"] is None:
            entry["page_basis"] = "none"
    if failed:
        notes.append(_DOCTOR_NOTE)


def _size(document: dict) -> int:
    return len(json.dumps(document, ensure_ascii=False))


def _fit(documents: list, max_chars: int) -> list:
    """Cut the results when they exceed the limit. At least one is always returned so continuing always makes progress."""
    picked = []
    used = 2  # the list's brackets
    for document in documents:
        used += _size(document) + (2 if picked else 0)  # ", " between entries
        if picked and used > max_chars:
            break
        picked.append(document)
    return picked


def _by_folder(documents: list) -> dict:
    counts = {}
    for document in documents:
        counts[document["_folder"]] = counts.get(document["_folder"], 0) + 1
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    summary = dict(ordered[:FOLDER_LIMIT])
    rest = ordered[FOLDER_LIMIT:]
    if rest:
        summary[f"({len(rest)} other folders)"] = sum(count for _, count in rest)
    return summary


def _scan_all(paths, globs, query: Query):
    try:
        discovery = scan.discover(paths, globs)
    except scan.MissingPath as error:
        raise UsageError(f"no such path: {error}. {_ARGUMENT_ORDER}") from error
    coverage = scan.Coverage()
    coverage.add_discovery(discovery)
    found_by_path = {}
    with closing(scan.map_documents(_search_file, [t.path for t in discovery.targets], args=(query,))) as results:
        for result in results:
            if coverage.add_result(result):
                found_by_path[result.path] = result.value
    return discovery, coverage, found_by_path


def coverage_records(paths, globs, query: Query):
    """`--coverage-only`: yield coverage items without results and without limit."""
    validate(query)
    _, coverage, _ = _scan_all(paths, globs, query)
    return coverage.records()


def _hit_files(documents) -> list:
    """Every file with a body hit, most exact matches first, then most variants, then path."""
    files = [{key: entry[key] for key in ("path", "kind", "exact", "spacing_variants")} for document in documents for entry in document["files"]]
    return sorted(files, key=lambda entry: (-entry["exact"], -entry["spacing_variants"], entry["path"]))


def run(paths, globs, query: Query, *, limit: int | None = None, offset: int = 0, max_chars: int = RESULTS_CHAR_LIMIT, output: str = "documents") -> dict:
    """output: documents (groups with snippets and pages), files (one entry per file with a body hit, no snippets, no rhwp calls) or count (summary and coverage only)."""
    validate(query)
    globs = list(globs or ())  # read twice: for discovery and for the summary
    if output != "documents":
        query = replace(query, snippets=0)
    started = time.monotonic()
    discovery, coverage, found_by_path = _scan_all(paths, globs, query)
    documents = _build_documents(discovery.targets, found_by_path, query)
    notes = [] if discovery.targets else [_NOTHING_IN_SCOPE]
    if output == "documents":
        window = documents[offset : offset + (limit or 20)]
        picked = _fit(window, max_chars)
        _resolve_hancom_pages(picked, query, notes)
        picked = _fit(picked, max_chars)
        listed = [{key: value for key, value in document.items() if not key.startswith("_")} for document in picked]
        total = len(documents)
    elif output == "files":
        hits = _hit_files(documents)
        listed = _fit(hits[offset : offset + (limit or FILES_LIMIT)], max_chars)
        total = len(hits)
    else:
        listed, total = [], 0
    next_position = offset + len(listed)
    result = {
        "summary": {
            "globs": scan.parse_globs(globs)._asdict(),
            "query": query.text,
            "files_scanned": len(discovery.targets),
            "documents_hit": len(documents),
            "exact_documents": sum(1 for d in documents if any(e["exact"] for e in d["files"])),
            "spacing_only_documents": sum(1 for d in documents if d["files"] and not any(e["exact"] for e in d["files"])),
            "filename_only_documents": sum(1 for d in documents if not d["files"]),
            "seconds": round(time.monotonic() - started, 1),
            "by_folder": _by_folder(documents),
            "returned": len(listed),
            "next_offset": next_position if next_position < total else None,
            "notes": notes,
        },
    }
    if output == "documents":
        result["results"] = listed
    elif output == "files":
        result["files"] = listed
    result["coverage"] = coverage.summary(list_items=offset == 0)
    return result
