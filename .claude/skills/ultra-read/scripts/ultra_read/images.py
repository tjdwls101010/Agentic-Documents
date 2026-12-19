"""image: make page images and embedded images as PNG. Manages `.ultra-read`."""
import contextlib
import hashlib
import io
import os
import re
import secrets
import tempfile
import time
import warnings
from pathlib import Path

from . import extract, ooxml, pdf, rhwp, toolbox
from .extract import ToolUnavailable, Unreadable, UsageProblem

__all__ = ["make_images", "ToolUnavailable", "Unreadable", "UsageProblem"]

_OLD_AFTER_SECONDS = 86400
_MEMBER_LIMIT = 256 * 1024 * 1024
_NAME_BYTES_LIMIT = 180
_LONG_SIDE = 1568
# At scale 1.0 rhwp draws an A4 long side of 1123px, too small to read charts. --vlm-target does not enlarge, so draw at 2x and shrink.
_RHWP_SCALE = 2.0
_RHWP_SCALE_LIMIT = 8.0
_KEPT_FORMATS = {"PNG": ".png", "JPEG": ".jpg", "GIF": ".gif", "WEBP": ".webp"}
_BAD_NAME = re.compile(r'[/\\\x00-\x1f]')
# Names of the images this skill makes. Even in the default folder only these are deleted.
_OWN_PICTURE = re.compile(r"[0-9a-f]{12}_.+\.(?:png|jpg|gif|webp)")
# A call killed mid-write (SIGTERM, SIGKILL) leaves its hidden temporary file; no later call reuses the name.
_OWN_PARTIAL = re.compile(r"\.[0-9a-f]{12}_.+\.part")
_NAME_TRIES = 20


def _prepare_default_folder() -> Path:
    base = Path.cwd() / ".ultra-read"
    folder = base / "pages"
    if base.is_symlink() or folder.is_symlink():
        # Following the link would write outside the working folder and delete files there.
        raise Unreadable("io", ".ultra-read in the working folder is a symlink, so nothing is written there. Give a destination with `--out-dir`")
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise Unreadable("io", f"cannot write images in the working folder: {error}. Give a destination with `--out-dir`") from error
    ignore = base / ".gitignore"
    if not os.path.lexists(ignore):
        try:
            ignore.write_text("*\n", encoding="utf-8")
        except OSError:
            pass  # images are written even if the trace cannot be hidden
    return folder


def _drop_old_pictures(folder: Path) -> None:
    limit = time.time() - _OLD_AFTER_SECONDS
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return
    for entry in entries:
        try:
            if (_OWN_PICTURE.fullmatch(entry.name) or _OWN_PARTIAL.fullmatch(entry.name)) and entry.is_file(follow_symlinks=False) and entry.stat(follow_symlinks=False).st_mtime < limit:
                os.unlink(entry.path)
        except OSError:
            continue


def _prefix(path: str) -> str:
    status = os.stat(path)
    return hashlib.sha256(f"{os.path.abspath(path)}\0{status.st_mtime_ns}".encode("utf-8", "surrogateescape")).hexdigest()[:12]


def _unique() -> str:
    # Each call writes its own file: two sessions drawing the same page at once must not share a name. A render takes 0.1-0.7s, so nothing is reused.
    return secrets.token_hex(3)


def _claim(folder: Path, make_name) -> Path:
    """Create an empty file under a fresh name, never one that exists, so no other call's file is overwritten. It gets the usual mode (0666 less the umask)."""
    for _ in range(_NAME_TRIES):
        target = folder / make_name()
        try:
            os.close(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666))
        except FileExistsError:
            continue
        return target
    raise FileExistsError(f"no free name in {folder}")


@contextlib.contextmanager
def _new_file(folder: Path, make_name):
    """Yield (target, partial): write to partial, a hidden temporary file of this call's own, and it is swapped into target at the end. An interruption leaves neither a truncated image nor an empty placeholder."""
    target = _claim(folder, make_name)
    finished = False
    partial = None
    try:
        handle, name = tempfile.mkstemp(dir=folder, prefix=f".{target.stem}.", suffix=".part")
        os.close(handle)
        partial = Path(name)
        os.chmod(partial, target.stat().st_mode & 0o777)  # mkstemp makes 0600; keep the mode the result would have had
        yield target, partial
        os.replace(partial, target)
        finished = True
    finally:
        if partial is not None and os.path.lexists(partial):
            partial.unlink()
        if not finished and os.path.lexists(target):
            target.unlink()


def _size_of(path: Path) -> tuple:
    from PIL import Image

    with Image.open(path) as image:
        return image.size


def _check_pages(pages, count: int) -> None:
    beyond = [page for page in pages if page > count]
    if beyond:
        raise UsageProblem(f"--pages is out of range: {beyond[0]}. This document's page count is {count}")


def _page_name(prefix: str, page: int, crop) -> str:
    if crop is None:
        return f"{prefix}_p{page:04}_{_unique()}.png"
    mark = hashlib.sha256(repr(crop).encode()).hexdigest()[:8]
    return f"{prefix}_p{page:04}_c{mark}_{_unique()}.png"


def _shape_rendered(raw_path, target, crop) -> None:
    """Crop the page rhwp drew, fit the long side and write it to target."""
    from PIL import Image

    with Image.open(raw_path) as image:
        result = image
        if crop:
            width, height = image.size
            left, top, right, bottom = crop
            result = image.crop((round(left * width), round(top * height), round(right * width), round(bottom * height)))
        if max(result.size) > _LONG_SIDE:
            ratio = _LONG_SIDE / max(result.size)
            result = result.resize((max(1, round(result.width * ratio)), max(1, round(result.height * ratio))))
        result.save(target, "PNG")


def _render_pdf(path: str, pages, folder_of, prefix: str, crop) -> dict:
    if not pages:
        raise UsageProblem("pdf needs --pages")
    try:
        _check_pages(pages, pdf.page_count(path))
        folder = folder_of()
        images = []
        for page in pages:
            with _new_file(folder, lambda: _page_name(prefix, page, crop)) as (target, partial):
                width, height = pdf.render_page(path, page, partial, _LONG_SIDE, crop)
            images.append({"page": page, "path": str(target.resolve()), "width": width, "height": height, "source_name": None})
    except pdf.DocumentError as error:
        raise Unreadable(error.reason, f"cannot open the PDF: {error.reason}") from error
    except OSError as error:
        raise Unreadable("io", f"cannot write the image: {error}. Give a destination with `--out-dir`") from error
    return {"kind": "pdf", "source": "render", "page_basis": "physical", "images": images, "skipped": []}


def _render_hancom(path: str, kind: str, pages, folder_of, prefix: str, crop) -> dict:
    if not pages:
        raise UsageProblem(f"{kind} needs --pages. Page numbers come from page_count in the `read` header and pages in `search`")
    error_reason = extract.extract(path).error
    if error_reason:
        raise Unreadable(error_reason, f"cannot read: {error_reason}")
    try:
        binary = rhwp.ensure(time.monotonic() + toolbox.AUTOMATIC_SECONDS)
        _check_pages(pages, rhwp.page_count(path, binary))
        folder = folder_of()
        images = []
        for page in pages:
            scale = _RHWP_SCALE
            if crop:
                scale = min(_RHWP_SCALE_LIMIT, _RHWP_SCALE / max(crop[2] - crop[0], crop[3] - crop[1]))
            with tempfile.TemporaryDirectory(prefix="ultra-read-page-") as folder_raw, _new_file(folder, lambda: _page_name(prefix, page, crop)) as (target, partial):
                raw = os.path.join(folder_raw, "raw.png")
                rhwp.render_page(path, binary, page, raw, scale)
                _shape_rendered(raw, partial, crop)
            width, height = _size_of(target)
            images.append({"page": page, "path": str(target.resolve()), "width": width, "height": height, "source_name": None})
    except rhwp.InstallError as error:
        raise ToolUnavailable(f"page images need rhwp. {error}. {toolbox.way_out(busy=error.busy)} Without it, `text FILE` still gives the text, and so does `read FILE` without --pages, which uses kordoc.") from error
    except rhwp.ToolError as error:
        raise ToolUnavailable(f"rhwp failed on this file: {error}. `text FILE` still gives the text") from error
    except OSError as error:
        raise Unreadable("io", f"cannot write the image: {error}. Give a destination with `--out-dir`") from error
    return {"kind": kind, "source": "render", "page_basis": "estimated", "images": images, "skipped": []}


def _safe_stem(name: str) -> str:
    stem = _BAD_NAME.sub("_", os.path.basename(name).rsplit(".", 1)[0]) or "image"
    encoded = stem.encode("utf-8", "ignore")
    return encoded[:_NAME_BYTES_LIMIT].decode("utf-8", "ignore") or "image"


def _write_member(path: str, member: str, page, folder: Path, prefix: str) -> dict:
    """Write one image entry. If it cannot be written, give a skipped entry with the reason."""
    from PIL import Image

    source_name = os.path.basename(member)
    data = ooxml.read_member(path, member, _MEMBER_LIMIT)
    if data is None:
        return {"skipped": {"page": page, "source_name": source_name, "reason": "too_large"}}
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with Image.open(io.BytesIO(data)) as image:
                image_format = image.format
                image.load()
                size = image.size
                suffix = _KEPT_FORMATS.get(image_format, ".png")
                with _new_file(folder, lambda: f"{prefix}_{_safe_stem(member)}_{_unique()}{suffix}") as (target, partial):
                    if image_format in _KEPT_FORMATS:
                        partial.write_bytes(data)
                    else:
                        image.save(partial, "PNG")  # Read cannot open BMP and the like, so convert to PNG
    except OSError as error:
        if isinstance(error, PermissionError):
            raise Unreadable("io", f"cannot write the image: {error}. Give a destination with `--out-dir`") from error
        return {"skipped": {"page": page, "source_name": source_name, "reason": "unsupported_format"}}
    except (ValueError, SyntaxError, Image.DecompressionBombError):
        return {"skipped": {"page": page, "source_name": source_name, "reason": "unsupported_format"}}
    return {"image": {"page": page, "path": str(target.resolve()), "width": size[0], "height": size[1], "source_name": source_name}}


def _collect(path: str, members, folder_of, prefix: str) -> tuple:
    images, skipped = [], []
    if not members:
        return images, skipped
    folder = folder_of()
    for member, page in members:
        outcome = _write_member(path, member, page, folder, prefix)
        if "image" in outcome:
            images.append(outcome["image"])
        else:
            skipped.append(outcome["skipped"])
    return images, skipped


def _embedded(path: str, kind: str, pages, folder_of, prefix: str) -> dict:
    try:
        if kind == "pptx":
            slides = ooxml.slide_media(path)
            if pages:
                _check_pages(pages, len(slides))
            members = [(member, number) for number, names in enumerate(slides, 1) if not pages or number in pages for member in names]
            basis = "slide"
        else:
            if pages:
                raise UsageProblem(f"{kind} has no pages. All embedded images are extracted")
            members = [(member, None) for member in ooxml.media_names(path, kind)]
            basis = "none"
        images, skipped = _collect(path, members, folder_of, prefix)
    except ooxml.DocumentError as error:
        raise Unreadable(error.reason, f"cannot read: {error.reason}") from error
    return {"kind": kind, "source": "embedded", "page_basis": basis, "images": images, "skipped": skipped}


def make_images(path: str, *, pages=None, out_dir=None, crop=None) -> dict:
    if not os.path.exists(path):
        raise UsageProblem(f"no such path: {path}")
    if os.path.isdir(path):
        raise UsageProblem(f"folders are not accepted. Give a file: {path}")
    try:
        kind = extract.sniff(path)
    except OSError as error:
        raise Unreadable("io", f"cannot read the file: {error}") from error
    if kind is None or kind in ("hwp3", "hml", "xls"):
        if kind is None and extract.has_document_extension(path):
            reason = extract.extract(path).error or "not_a_document"
            raise Unreadable(reason, f"cannot read: {reason}")
        raise UsageProblem(f"not a target format (hwp, hwpx, pdf, docx, pptx, xlsx). Open image files with Read directly: {path}")

    def folder_of() -> Path:
        if out_dir is not None:
            folder = Path(out_dir)
            try:
                folder.mkdir(parents=True, exist_ok=True)
            except OSError as error:
                raise Unreadable("io", f"cannot write to --out-dir: {error}") from error
            return folder
        folder = _prepare_default_folder()
        _drop_old_pictures(folder)
        return folder

    prefix = _prefix(path)
    if crop and kind not in ("pdf", "hwp", "hwpx"):
        raise UsageProblem("--crop is only for pdf, hwp and hwpx, whose pages are drawn")
    if kind == "pdf":
        return _render_pdf(path, pages, folder_of, prefix, crop)
    if kind in ("hwp", "hwpx"):
        return _render_hancom(path, kind, pages, folder_of, prefix, crop)
    return _embedded(path, kind, pages, folder_of, prefix)
