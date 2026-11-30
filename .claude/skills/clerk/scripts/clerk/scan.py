"""Discovery, grouping key, isolated execution, the text stream."""
import fnmatch
import json
import multiprocessing
import os
import stat
import unicodedata
from collections import Counter
from concurrent.futures import as_completed
from contextlib import closing
from dataclasses import dataclass, field
from typing import NamedTuple

from . import extract as extract_unit
from . import normalize

# Reported as not_read without opening. Legacy Office (doc, ppt, xls) has no tool here, and rg and Read handle the rest.
NOT_TARGET_EXTENSIONS = frozenset(
    "zip 7z rar tar gz bz2 xz egg alz doc dot ppt pps pot xls xlt rtf odt ods odp "
    "jpg jpeg png gif bmp tif tiff webp svg heic ico emf wmf "
    "md markdown txt csv tsv json jsonl xml html htm yaml yml toml ini log hml "
    "mp3 mp4 mov avi wmv mkv wav m4a "
    "py js ts sh c h cpp java go rs rb exe dmg".split()
)
NO_EXTENSION = "(none)"
# Office writes `~$name` next to a file someone has open. It holds the owner's name, not the document.
OFFICE_LOCK_EXTENSIONS = frozenset({"docx", "docm", "xlsx", "xlsm", "pptx", "pptm"})

FILE_TIMEOUT = 60.0
MAX_WORKERS = 8
# A file read with fewer non-space characters than this is reported as having no text.
NO_TEXT_BELOW = 50


class MissingPath(Exception):
    """A path given as an argument does not exist."""


class Target(NamedTuple):
    path: str
    root: str
    relative: str


class Outcome(NamedTuple):
    item: object
    value: object
    failure: str | None  # None, timeout, crashed


class FileFacts(NamedTuple):
    path: str
    no_text: bool
    image_only_pages: list
    embedded_images: int


class DocumentResult(NamedTuple):
    path: str
    value: object
    error: str | None
    facts: FileFacts | None


@dataclass
class Discovery:
    targets: list = field(default_factory=list)
    not_read: Counter = field(default_factory=Counter)
    not_read_paths: list = field(default_factory=list)  # (path, extension)
    broken: list = field(default_factory=list)  # broken links and entries that cannot be opened


def _extension(name: str) -> str:
    return os.path.splitext(name)[1][1:].lower()


class Globs(NamedTuple):
    include: list
    exclude: list


def parse_globs(globs) -> Globs:
    """Split `--glob` values: a leading `!` excludes, a leading `\\!` stands for a literal `!`, anything else includes."""
    include, exclude = [], []
    for glob in globs or ():
        if glob.startswith("!"):
            exclude.append(glob[1:])
        elif glob.startswith("\\!"):
            include.append(glob[1:])
        else:
            include.append(glob)
    return Globs(include, exclude)


def _nfc(text: str) -> str:
    # Paths on disk may be NFD, so both sides are made NFC.
    return unicodedata.normalize("NFC", text)


def _in_scope(relative: str, globs: Globs) -> bool:
    name = _nfc(relative)
    if globs.include and not any(fnmatch.fnmatchcase(name, _nfc(glob)) for glob in globs.include):
        return False
    return not any(fnmatch.fnmatchcase(name, _nfc(glob)) for glob in globs.exclude)


def _is_office_lock(name: str) -> bool:
    return name.startswith("~$") and _extension(name) in OFFICE_LOCK_EXTENSIONS


def _looks_like_document(path: str) -> bool:
    with open(path, "rb") as stream:
        return extract_unit.looks_like_document(stream.read(1024))


class _Walker:
    """Collects every in-scope alias of each real file, then picks one path per file.

    A folder is walked under every path it is reached by (other roots, symlinks), so no path can hide another path's aliases; only a folder already on the current path is refused, which stops cycles.
    """

    # Seongjin: a folder reached by N paths is walked N times, and symlinks that fan out at several levels multiply that. Real document folders rarely link folders; cache the per-file work, not the walk, if a tree with many folder links turns slow.

    def __init__(self, globs: Globs):
        self.globs = globs
        self.aliases = {}  # (st_dev, st_ino) -> [Target]
        self.dangling = {}  # lstat identity -> [path], for entries that cannot be stat-ed
        self.failed_folders = {}  # folder identity -> [path], for folders that cannot be listed
        self._listings = {}
        self._ancestry = set()

    def file(self, path, root, relative, status):
        if not stat.S_ISREG(status.st_mode) or not _in_scope(relative, self.globs):
            return
        self.aliases.setdefault((status.st_dev, status.st_ino), []).append(Target(path, root, relative))

    def _names(self, path, identity):
        if identity not in self._listings:
            try:
                self._listings[identity] = sorted(os.listdir(path))
            except OSError:
                self._listings[identity] = None
        return self._listings[identity]

    def folder(self, path, root, relative, status):
        identity = (status.st_dev, status.st_ino)
        if identity in self._ancestry:
            return
        names = self._names(path, identity)
        if names is None:
            self.failed_folders.setdefault(identity, []).append(path)
            return
        self._ancestry.add(identity)
        try:
            for name in names:
                self._entry(path, root, relative, name)
        finally:
            self._ancestry.discard(identity)

    def _entry(self, path, root, relative, name):
        if name.startswith("."):
            return
        child = name if path == os.curdir else os.path.join(path, name)
        child_relative = os.path.join(relative, name) if relative else name
        try:
            child_status = os.stat(child)  # follows symlinks; broken links fail here
        except OSError:
            if not _is_office_lock(name) and _in_scope(child_relative, self.globs):
                self._dangling(child)
            return
        if stat.S_ISDIR(child_status.st_mode):
            self.folder(child, root, child_relative, child_status)
        elif not _is_office_lock(name):
            self.file(child, root, child_relative, child_status)

    def _dangling(self, path):
        try:
            link = os.lstat(path)
            key = (link.st_dev, link.st_ino)
        except OSError:
            key = path
        self.dangling.setdefault(key, []).append(path)

    def discovery(self) -> Discovery:
        found = Discovery(broken=sorted(min(paths) for paths in self.failed_folders.values()))
        # An entry that failed to stat once but was reached under another path is not broken.
        found.broken.extend(sorted(min(paths) for key, paths in self.dangling.items() if key not in self.aliases))
        picked = []
        for aliases in self.aliases.values():
            kind, path_or_target = self._pick(sorted(aliases))  # by path, then root and relative, so ties do not depend on argument order
            if kind == "broken":
                found.broken.append(path_or_target)
            else:
                picked.append((kind, path_or_target))
        for kind, target in sorted(picked, key=lambda item: item[1]):
            if kind == "target":
                found.targets.append(target)
            else:
                key = _extension(os.path.basename(target.path)) or NO_EXTENSION
                found.not_read[key] += 1
                found.not_read_paths.append((target.path, key))
        return found

    @staticmethod
    def _pick(aliases) -> tuple:
        """("target", alias), ("not_read", alias) or ("broken", path). A file is a target if any alias names it as one; it is reported under the smallest such alias.

        The extension decides first; an unknown extension is decided by content, read once per file. A read that fails moves on to the next alias.
        """
        sniffed = None
        failed = None
        for alias in aliases:
            extension = _extension(os.path.basename(alias.path))
            if extension in extract_unit.DOCUMENT_EXTENSIONS:
                return "target", alias
            if extension in NOT_TARGET_EXTENSIONS:
                continue
            if sniffed is None:
                try:
                    sniffed = _looks_like_document(alias.path)
                except OSError:
                    failed = failed or alias.path
                    continue
            if sniffed:
                return "target", alias
        if failed and sniffed is None:
            return "broken", failed
        return "not_read", aliases[0]


def discover(paths, globs=()) -> Discovery:
    """Walk files and folders in sorted order. Arguments are opened even when hidden. A missing argument raises MissingPath.

    globs are `--glob` values (see parse_globs), matched against each file's path relative to the root it was reached from.
    """
    walker = _Walker(parse_globs(globs))
    roots = [os.path.normpath(path) for path in paths] or ["."]
    statuses = []
    for root in roots:
        try:
            statuses.append(os.stat(root))
        except OSError as error:
            raise MissingPath(root) from error
    for root, status in zip(roots, statuses):
        if stat.S_ISDIR(status.st_mode):
            walker.folder(root, root, "", status)
        else:
            walker.file(root, root, os.path.basename(root), status)
    return walker.discovery()


def document_key(path: str) -> tuple:
    """Key that groups files with the same stem in one folder as one document. It groups the display only; the search scope does not change."""
    folder, name = os.path.split(path)
    return unicodedata.normalize("NFC", folder), normalize.document_stem(name)


def run_isolated(fn, items, *, timeout: float = FILE_TIMEOUT, args=()):
    """Hand each file to a worker and yield results in the order they finish. No single file can stop the whole run.

    fn must be a module-level function a spawn child can import by name. timeout is the run time for one file.
    """
    # Seongjin: with fork, children on macOS die with SIGABRT in the objc runtime and multiprocessing.Pool waits forever (a real 5-minute hang). So only spawn is used.
    # Seongjin: concurrency saturates at 8 (4: 5.4s, 6: 3.9s, 8: 3.8s, 10: 3.6s). Measure again on a machine with many more cores.
    # Seongjin: every search reads the originals without an index (9,572 files in about 15s). At 10 times the folder size that is about 2-3 minutes; reconsider a stored index then.
    items = list(items)
    if not items:
        return
    from pebble import ProcessExpired, ProcessPool

    workers = min(MAX_WORKERS, os.cpu_count() or 1, len(items))
    pool = ProcessPool(max_workers=workers, context=multiprocessing.get_context("spawn"))
    finished = False
    try:
        futures = {pool.schedule(fn, args=(item, *args), timeout=timeout): item for item in items}
        for future in as_completed(futures):
            item = futures[future]
            try:
                outcome = Outcome(item, future.result(), None)
            except TimeoutError:
                outcome = Outcome(item, None, "timeout")
            except ProcessExpired:
                outcome = Outcome(item, None, "crashed")
            except Exception:
                outcome = Outcome(item, None, "crashed")
            yield outcome
        finished = True
    finally:
        # On interruption (Ctrl-C, the reader closed) do not wait for the remaining work.
        if finished:
            pool.close()
        else:
            pool.stop()
        pool.join()


def _document_worker(path: str, per_document, args):
    extracted = extract_unit.extract(path)
    if extracted.error:
        return None, extracted.error, None
    return per_document(path, extracted, *args), None, facts_of(path, extracted)


def map_documents(per_document, paths, *, args=()):
    """Extract each file inside a worker, then call per_document(path, extracted, *args).

    A file that cannot be read comes back with a closed reason in error, and the rest continue.
    """
    for outcome in run_isolated(_document_worker, paths, args=(per_document, args)):
        if outcome.failure:
            yield DocumentResult(outcome.item, None, outcome.failure, None)
        else:
            value, error, facts = outcome.value
            yield DocumentResult(outcome.item, value, error, facts)


def facts_of(path: str, extracted) -> FileFacts:
    letters = sum(1 for _, text in extracted.parts for char in text if not char.isspace())
    return FileFacts(path, letters < NO_TEXT_BELOW, list(extracted.image_only_pages), extracted.embedded_images)


class Coverage:
    """Collect what this run did not see."""

    def __init__(self, item_limit: int = 5):
        self.item_limit = item_limit
        self.unreadable = []
        self.no_text = []
        self.image_only = []
        self.embedded_files = []
        self.not_read = Counter()
        self.not_read_paths = []

    def add_discovery(self, discovery: Discovery) -> None:
        self.not_read.update(discovery.not_read)
        self.not_read_paths.extend(discovery.not_read_paths)
        for path in discovery.broken:
            self.add_failure(path, "io")

    def add_result(self, result: DocumentResult) -> bool:
        """True when the file was read."""
        if result.error:
            self.add_failure(result.path, result.error)
            return False
        self.add_facts(result.facts)
        return True

    def add_failure(self, path: str, reason: str) -> None:
        self.unreadable.append({"path": path, "reason": reason})

    def add_facts(self, facts: FileFacts) -> None:
        if facts.no_text:
            self.no_text.append(facts.path)
        if facts.image_only_pages:
            self.image_only.append({"path": facts.path, "pages": facts.image_only_pages})
        if facts.embedded_images:
            self.embedded_files.append((facts.path, facts.embedded_images))

    def summary(self, *, list_items: bool = True) -> dict:
        """With list_items false, give counts only, so continuing over the same folder does not repeat the same lists."""
        limit = self.item_limit if list_items else 0

        def capped(items) -> tuple:
            return items[:limit], max(0, len(items) - limit)

        unreadable, unreadable_more = capped(sorted(self.unreadable, key=lambda item: item["path"]))
        no_text, no_text_more = capped(sorted(self.no_text))
        pages, pages_more = capped(sorted(self.image_only, key=lambda item: item["path"]))
        return {
            "unreadable": {"count": len(self.unreadable), "items": unreadable, "more": unreadable_more},
            "no_text": {"count": len(self.no_text), "items": no_text, "more": no_text_more},
            "image_only_pages": {
                "files": len(self.image_only),
                "pages": sum(len(item["pages"]) for item in self.image_only),
                "items": pages,
                "more": pages_more,
            },
            "embedded_images": {"files": len(self.embedded_files), "images": sum(count for _, count in self.embedded_files)},
            "not_read": dict(self.not_read.most_common()),
        }

    def records(self):
        """Yield every coverage item, without limit (`--coverage-only`)."""
        for item in sorted(self.unreadable, key=lambda item: item["path"]):
            yield {"type": "unreadable", **item}
        for path in sorted(self.no_text):
            yield {"type": "no_text", "path": path}
        for item in sorted(self.image_only, key=lambda item: item["path"]):
            yield {"type": "image_only_pages", **item}
        for path, count in sorted(self.embedded_files):
            yield {"type": "embedded_images", "path": path, "images": count}
        for path, extension in sorted(self.not_read_paths):
            yield {"type": "not_read", "path": path, "extension": extension}


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n").replace("\r", "\\r")


def _text_of(path: str, extracted) -> str:
    escaped_path = _escape(path)
    lines = []
    for unit, text in extracted.parts:
        unit_text = "" if unit is None else _escape(str(unit))
        folded = normalize.fold(text)
        records = [folded.replace("\n", " ")] if extracted.line_wrapped else folded.split("\n")
        for record in records:
            if record.strip():
                lines.append(f"{escaped_path}\t{unit_text}\t{_escape(record)}\n")
    return "".join(lines)


def stream_text(paths, globs, out, err) -> None:
    """Stream each file's extracted text in the order files finish, then write the coverage report as one line to err."""
    discovery = discover(paths, globs)
    coverage = Coverage()
    coverage.add_discovery(discovery)
    with closing(map_documents(_text_of, [target.path for target in discovery.targets])) as results:
        for result in results:
            if not coverage.add_result(result):
                continue
            out.write(result.value)
            out.flush()
    err.write(json.dumps({"coverage": coverage.summary()}, ensure_ascii=False) + "\n")
    err.flush()
