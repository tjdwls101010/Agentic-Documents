"""Find and call the rhwp CLI. Pages are 1-based once they leave this unit."""
import hashlib
import json
import os
import platform
import shutil
import signal
import subprocess
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import NamedTuple

from .. import toolbox

VERSION = "0.8.7"
PAGE_TEXT_TIMEOUT = 30.0
_MARKDOWN_TIMEOUT = 60.0
_PNG_TIMEOUT = 60.0
_DOWNLOAD_STALL = 30.0
_VERSION_TIMEOUT = 10.0

_RELEASE = "https://github.com/edwardkim/rhwp/releases/download/v{version}/{name}"
_ARCHIVES = {
    ("Darwin", "arm64"): ("rhwp-v0.8.7-macos-aarch64.tar.gz", "6ed46aa63f6d10c447842999f73abc59cf9586c5645fefc5e763bd6a6d43662d"),
    ("Darwin", "x86_64"): ("rhwp-v0.8.7-macos-x86_64.tar.gz", "07b1a5ea570e410d1b52b4d848a94f00c64674e84004883c62efad7daab61da4"),
    ("Linux", "x86_64"): ("rhwp-v0.8.7-linux-x86_64.tar.gz", "f1e541a25cfe76b6bc1daf18bf9c1f9a5ac5e03e2c01b188daaf54107214f631"),
    ("Linux", "aarch64"): ("rhwp-v0.8.7-linux-aarch64.tar.gz", "c4a70f5ed11b99586ee89d1ac9069145d58a0831d00e87858bb01626e2ebf313"),
    ("Windows", "AMD64"): ("rhwp-v0.8.7-windows-x86_64.zip", "f7ac326e98f595ae8fecd8da7a614ee9a37db77bdf938782a8e07c9da473ec6f"),
}


class ToolError(Exception):
    """rhwp failed on a file, or its result cannot be trusted."""


class InstallError(ToolError):
    """rhwp is missing and could not be installed, whatever the file. busy: only because another install was still running."""

    def __init__(self, message: str, *, busy: bool = False):
        super().__init__(message)
        self.busy = busy


def installed_path() -> Path:
    return toolbox.data_dir() / "bin/rhwp"


def _run(arguments, *, timeout: float) -> subprocess.CompletedProcess:
    """Run in a new session and kill the descendants too when time runs out. LAYOUT_OVERFLOW noise on stderr is dropped."""
    process = subprocess.Popen(arguments, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, start_new_session=True)
    try:
        stdout, _ = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as error:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        raise ToolError(f"rhwp did not finish within {timeout:g} seconds") from error
    return subprocess.CompletedProcess(arguments, process.returncode, stdout, None)


def _version_of(binary: str) -> str | None:
    try:
        output = _run([binary, "--version"], timeout=_VERSION_TIMEOUT).stdout.decode("utf-8", "replace")
    except (OSError, ToolError):
        return None
    return output.strip().rpartition("v")[2] or None


def find() -> str | None:
    """Find the pinned version's executable. Other versions can lay out pages differently, so they are not used."""
    candidates = [str(installed_path())]
    on_path = shutil.which("rhwp")
    if on_path:
        candidates.append(on_path)
    for candidate in candidates:
        if os.access(candidate, os.X_OK) and _version_of(candidate) == VERSION:
            return candidate
    return None


def page_texts(path, binary: str, *, timeout: float = PAGE_TEXT_TIMEOUT) -> list:
    """Give each page's text in page order (batch has no per-page text, so this is one call per file)."""
    try:
        completed = _run([binary, "export-text", os.fspath(path), "--json"], timeout=timeout)
    except OSError as error:
        raise ToolError(str(error)) from error
    if completed.returncode != 0:
        raise ToolError(f"rhwp exit code {completed.returncode}")
    try:
        document = json.loads(completed.stdout)
        if document.get("truncated"):
            raise ToolError("rhwp output was truncated")
        return [page["text"] for page in sorted(document["pages"], key=lambda page: page["page"])]
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise ToolError("cannot read rhwp output") from error


class MarkdownPages(NamedTuple):
    page_count: int
    pages: dict  # page number (from 1) -> Markdown


def _short_link(path, folder: str) -> str:
    """On some file systems, when the original name is close to 240 bytes, rhwp's output name exceeds the limit. Call it through a short-named symlink."""
    with open(path, "rb") as stream:
        suffix = ".hwpx" if stream.read(2) == b"PK" else ".hwp"
    link = os.path.join(folder, "d" + suffix)
    os.symlink(os.path.abspath(path), link)
    return link


def markdown_pages(path, binary: str, pages=None) -> MarkdownPages:
    """Give Markdown per page. Without pages (1-based) it is every page. Images come out as `![image N](…)` and the temporary assets are discarded."""
    with tempfile.TemporaryDirectory(prefix="ultra-read-rhwp-") as folder:
        link = _short_link(path, folder)
        output = os.path.join(folder, "out")
        collected = {}
        page_count = None
        selections = [None] if pages is None else list(pages)
        for page in selections:
            arguments = [binary, "export-markdown", link, "-o", output, "--json"]
            if page is not None:
                arguments += ["-p", str(page - 1)]
            try:
                completed = _run(arguments, timeout=_MARKDOWN_TIMEOUT)
            except OSError as error:
                raise ToolError(str(error)) from error
            if completed.returncode != 0:
                raise ToolError(f"rhwp exit code {completed.returncode}")
            try:
                manifest = json.loads(completed.stdout)
                page_count = manifest["pageCount"]
                for entry in manifest["pages"]:
                    with open(entry["path"], encoding="utf-8") as stream:
                        collected[entry["page"] + 1] = stream.read()
            except (ValueError, KeyError, TypeError, OSError) as error:
                raise ToolError("cannot read rhwp output") from error
        return MarkdownPages(page_count, collected)


def page_count(path, binary: str) -> int:
    return len(page_texts(path, binary))


def render_page(path, binary: str, page: int, target, scale: float = 1.0) -> None:
    """Draw the page (1-based) at scale and move it to target. A single page is named `<original name>.png`, so it is picked from an empty temporary folder."""
    with tempfile.TemporaryDirectory(prefix="ultra-read-rhwp-") as folder:
        link = _short_link(path, folder)
        output = os.path.join(folder, "out")
        try:
            completed = _run([binary, "export-png", link, "-o", output, "-p", str(page - 1), "--scale", f"{scale:g}"], timeout=_PNG_TIMEOUT)
        except OSError as error:
            raise ToolError(str(error)) from error
        if completed.returncode != 0:
            raise ToolError(f"rhwp exit code {completed.returncode}")
        made = [name for name in os.listdir(output) if name.endswith(".png")] if os.path.isdir(output) else []
        if len(made) != 1:
            raise ToolError("rhwp made no image")
        shutil.copyfile(os.path.join(output, made[0]), target)


def status() -> dict:
    candidates = [str(installed_path())]
    on_path = shutil.which("rhwp")
    if on_path:
        candidates.append(on_path)
    seen = None
    for candidate in candidates:
        if not os.access(candidate, os.X_OK):
            continue
        version = _version_of(candidate)
        if version == VERSION:
            return {"path": candidate, "version": version, "ok": True, "problem": None}
        seen = seen or {"path": candidate, "version": version, "ok": False, "problem": f"this is version {version}; rhwp {VERSION} is needed"}
    return seen or {"path": None, "version": None, "ok": False, "problem": f"rhwp {VERSION} is not installed"}


def ensure(deadline: float) -> str:
    """Give the pinned version's executable, downloading it when there is none. Raises ToolError when it cannot; nothing runs past the deadline (time.monotonic)."""
    found = find()
    if found is not None:
        return found
    try:
        with toolbox.install_lock(deadline):
            found = find()  # another process may have installed it while this one waited
            if found is None:
                _install(deadline)
                found = find()
    except toolbox.InstallBusy as error:
        raise InstallError(f"cannot install rhwp: {error}", busy=True) from error
    except OSError as error:
        raise InstallError(f"cannot install rhwp: cannot write to {toolbox.data_dir()}: {error}") from error
    if found is None:
        raise InstallError("rhwp was installed but does not run")
    return found


def _install(deadline: float) -> None:
    """Download the pinned version, check its hash and put it at installed_path()."""
    archive = _ARCHIVES.get((platform.system(), platform.machine()))
    if archive is None:
        raise InstallError(f"no rhwp release for this platform: {platform.system()} {platform.machine()}")
    name, expected = archive
    target = installed_path()
    if time.monotonic() >= deadline:
        raise InstallError("cannot install rhwp: the time limit was reached before it could start")
    toolbox.announce(f"rhwp {VERSION}", 27)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="ultra-read-rhwp-") as folder:
            downloaded = os.path.join(folder, name)
            _download(_RELEASE.format(version=VERSION, name=name), downloaded, deadline)
            digest = hashlib.sha256()
            with open(downloaded, "rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
            if digest.hexdigest() != expected:
                raise InstallError("cannot install rhwp: the download has a different hash")
            temporary = target.with_name(target.name + ".part")
            with open(temporary, "wb") as output:
                _copy_binary(downloaded, output)
            temporary.chmod(0o755)
            os.replace(temporary, target)
    except OSError as error:  # the folder, the temporary folder or the file cannot be written
        raise InstallError(f"cannot install rhwp to {target}: {error}") from error


def _download(url: str, destination: str, deadline: float) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "ultra-read-skill"})
    try:
        # The socket timeout only bounds one silence, so the whole download is held to the deadline chunk by chunk.
        with urllib.request.urlopen(request, timeout=max(0.1, min(_DOWNLOAD_STALL, deadline - time.monotonic()))) as response, open(destination, "wb") as stream:
            while chunk := response.read1(256 * 1024):  # read() would wait for the full size however slowly it trickles in
                if time.monotonic() >= deadline:
                    raise InstallError("cannot install rhwp: the download did not finish within the time limit")
                stream.write(chunk)
    except OSError as error:
        raise InstallError(f"cannot install rhwp: the download failed: {error}") from error


def _copy_binary(archive_path: str, output) -> None:
    try:
        if archive_path.endswith(".zip"):
            with zipfile.ZipFile(archive_path) as archive:
                member = next(item for item in archive.namelist() if item.rsplit("/", 1)[-1] in ("rhwp", "rhwp.exe"))
                with archive.open(member) as stream:
                    shutil.copyfileobj(stream, output)
        else:
            with tarfile.open(archive_path) as archive:
                stream = archive.extractfile("rhwp/rhwp")
                shutil.copyfileobj(stream, output)
    except (KeyError, StopIteration, tarfile.TarError, zipfile.BadZipFile, TypeError, AttributeError) as error:
        raise InstallError("cannot install rhwp: no executable inside its archive") from error
