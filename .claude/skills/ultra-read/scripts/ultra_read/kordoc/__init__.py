"""Call the kordoc worker. Its CLI cannot turn OCR off, so `parse-worker --protocol 2` is used."""
import contextlib
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path
from typing import NamedTuple

from .. import toolbox

VERSION = "4.24.43"
PROTOCOL = 2
DEFAULT_TIMEOUT = 120.0
_STATUS_TIMEOUT = 30
_NETWORK = re.compile(r"ECONNREFUSED|ECONNRESET|ENETUNREACH|ENOTFOUND|ETIMEDOUT|EAI_AGAIN|network", re.IGNORECASE)
_CHECK_TEXT = "ultra-read install check"
# Names an install leaves beside kordoc/ when it is killed; the next one clears them.
_STAGING = ".staging-"
_REPLACED = ".old-kordoc-"


class ToolError(Exception):
    """kordoc could not do its work for a reason that is not the document's.

    reason is one of no_node, not_installed, bad_answer (it died or speaks another protocol), missing_part (it says a package it needs is absent), timeout, install_failed, busy (another install was still running).
    """

    def __init__(self, message: str, reason: str):
        super().__init__(message)
        self.reason = reason


# What ensure() may put right.
REPAIRABLE = frozenset({"not_installed", "bad_answer", "missing_part"})


class ParseFailure(Exception):
    """kordoc could not read this file."""

    def __init__(self, code: str | None, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class Parsed(NamedTuple):
    markdown: str
    pages: list  # (page number, Markdown)
    page_count: int | None
    warnings: list  # as received {code, message, page?}


def installed_root() -> Path:
    return toolbox.data_dir() / "kordoc"


def _environment() -> dict:
    # kordoc keeps its OCR models in ~/.cache unless told otherwise, and that is where a disk cleaner reaches.
    return {**os.environ, "KORDOC_MODEL_CACHE": str(toolbox.data_dir() / "ocr-models")}


def _cli(root: Path) -> Path:
    return root / "node_modules/kordoc/dist/cli.js"


def _version_in(root: Path) -> str | None:
    try:
        return json.loads((root / "node_modules/kordoc/package.json").read_text(encoding="utf-8")).get("version")
    except (OSError, ValueError, AttributeError):
        return None


def _usable_node(root: Path) -> str:
    node = shutil.which("node")
    if node is None:
        raise ToolError("node is not installed", "no_node")
    if _version_in(root) != VERSION or not _cli(root).exists():
        raise ToolError(f"kordoc {VERSION} is not installed", "not_installed")
    return node


def _communicate(arguments, *, input_text: str | None, timeout: float, cwd: str | None = None, env: dict | None = None, pass_fds=()) -> subprocess.CompletedProcess:
    """Run in a new session and kill the whole process group when time runs out."""
    process = subprocess.Popen(
        arguments,
        cwd=cwd,
        env=env,
        stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        start_new_session=True,
        pass_fds=pass_fds,
    )
    try:
        stdout, stderr = process.communicate(input=input_text, timeout=timeout)
    except subprocess.TimeoutExpired as error:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        raise ToolError(f"kordoc did not finish within {timeout:g} seconds", "timeout") from error
    except BaseException:  # Ctrl-C: the child has a session of its own, so it would go on writing into a folder this process is about to remove
        with contextlib.suppress(ProcessLookupError):  # it may just have ended
            os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        raise
    return subprocess.CompletedProcess(arguments, process.returncode, stdout, stderr)


def parse(path, options: dict, *, timeout: float = DEFAULT_TIMEOUT) -> Parsed:
    return _parse_with(installed_root(), path, options, timeout)


def _parse_with(root: Path, path, options: dict, timeout: float) -> Parsed:
    node = _usable_node(root)
    request = json.dumps({"id": 1, "cmd": "parse", "file": os.path.abspath(path), "options": options}, ensure_ascii=False)
    # Use an empty temporary folder as the working folder so kordoc's by-products do not land in the user's folder.
    with tempfile.TemporaryDirectory(prefix="ultra-read-kordoc-") as folder:
        try:
            completed = _communicate([node, str(_cli(root)), "parse-worker", "--protocol", str(PROTOCOL)], input_text=request + '\n{"cmd":"quit"}\n', timeout=timeout, cwd=folder, env=_environment())
        except OSError as error:
            raise ToolError(str(error), "bad_answer") from error
    lines = completed.stdout.splitlines()
    try:
        ready = json.loads(lines[0])
        if not ready.get("ready") or ready.get("protocol") != PROTOCOL:
            raise ToolError(f"kordoc speaks another protocol: {lines[0][:100]}", "bad_answer")
        answer = json.loads(lines[1])
    except (IndexError, ValueError, AttributeError) as error:
        raise ToolError(f"cannot read kordoc's answer (exit code {completed.returncode}): {completed.stderr.strip()[:200]}", "bad_answer") from error
    try:
        if answer.get("error"):
            raise ToolError(f"kordoc request error: {answer['error'].get('code')}: {answer['error'].get('message')}", "bad_answer")
        result = answer.get("result") or {}
        if not result.get("success"):
            message = result.get("error") or "kordoc could not read it"
            if result.get("code") == "MISSING_DEPENDENCY":
                raise ToolError(f"kordoc is missing a part it needs: {message}", "missing_part")
            raise ParseFailure(result.get("code"), message)
        pages = [(int(page["pageNumber"]), _text(page.get("markdown"))) for page in result.get("pages") or []]
        warnings = [dict(item) for item in result.get("warnings") or []]
        return Parsed(_text(result.get("markdown")), pages, result.get("pageCount"), warnings)
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise ToolError(f"kordoc's answer has another shape: {error!r}", "bad_answer") from error


def _text(value) -> str:
    if value is not None and not isinstance(value, str):
        raise TypeError(f"text expected, not {type(value).__name__}")
    return value or ""


def node_status() -> dict:
    node = shutil.which("node")
    if node is None:
        return {"path": None, "version": None, "ok": False, "problem": "node is not installed"}
    try:
        version = _communicate([node, "--version"], input_text=None, timeout=_STATUS_TIMEOUT).stdout.strip()
    except (OSError, ToolError) as error:
        return {"path": node, "version": None, "ok": False, "problem": str(error)}
    return {"path": node, "version": version.lstrip("v") or None, "ok": bool(version), "problem": None if version else "node gave no version"}


def _check_pdf() -> bytes:
    """A one-line PDF, built here so that the check depends on no file that could go missing too."""
    drawing = f"BT /F1 12 Tf 10 50 Td ({_CHECK_TEXT}) Tj ET".encode()
    bodies = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 100]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
        b"<</Length %d>>stream\n%s\nendstream" % (len(drawing), drawing),
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    content, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(bodies, 1):
        offsets.append(len(content))
        content += b"%d 0 obj%s\nendobj\n" % (number, body)
    table = b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    return content + b"xref\n0 6\n0000000000 65535 f \n%strailer<</Size 6/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (table, len(content))


def _problem_in(root: Path, timeout: float = _STATUS_TIMEOUT) -> str | None:
    """Say why the install at root cannot be used, or None. It reads a real PDF: a missing pdfjs-dist still lets the worker start and answer ready."""
    with tempfile.TemporaryDirectory(prefix="ultra-read-check-") as folder:
        sample = Path(folder) / "check.pdf"
        sample.write_bytes(_check_pdf())
        try:
            parsed = _parse_with(root, sample, {"ocr": False, "images": False}, timeout)
        except ToolError as error:
            return str(error)
        except ParseFailure as failure:
            return f"kordoc could not read the check PDF ({failure.code}): {failure.message}"
    return None if _CHECK_TEXT in parsed.markdown else "kordoc read the check PDF without its text"


def status() -> dict:
    root = installed_root()
    problem = _problem_in(root)
    return {"path": str(_cli(root)) if _cli(root).exists() else None, "version": _version_in(root), "ok": problem is None, "problem": problem}


def ocr_status() -> dict:
    """Check only the OCR model state. kordoc downloads the models the first time `--ocr` is used."""
    try:
        root = installed_root()
        node = _usable_node(root)
        completed = _communicate([node, str(_cli(root)), "check-ocr-models", "--status-only"], input_text=None, timeout=_STATUS_TIMEOUT, env=_environment())
        return {"ready": bool(json.loads(completed.stdout).get("allReady"))}
    except (ToolError, OSError, ValueError, AttributeError):
        return {"ready": None}


def ensure(deadline: float) -> bool:
    """Make the installed kordoc usable and say whether that took an install. Raises ToolError (no_node, install_failed) when it cannot; nothing runs past the deadline (time.monotonic)."""
    if shutil.which("node") is None:
        raise ToolError("node is not installed", "no_node")
    root = installed_root()
    # Before the lock: a sandboxed caller may use a sound install but not write the lock beside it.
    if _problem_in(root, _check_seconds(deadline)) is None:
        return False
    try:
        with toolbox.install_lock(deadline) as lock:
            # Another process may have repaired it while this one waited.
            if _problem_in(root, _check_seconds(deadline)) is None:
                return False
            if not root.exists() and _take_back(root, deadline):
                return False
            _clear(root.parent, _STAGING)
            _install(root, lock, deadline)
            _clear(root.parent, _REPLACED)  # only now: until a new install works, a replaced one may be the only one that does
            return True
    except toolbox.InstallBusy as error:
        raise ToolError(f"cannot install kordoc: {error}", "busy") from error
    except OSError as error:
        raise ToolError(f"cannot install kordoc: cannot write to {toolbox.data_dir()}: {error}", "install_failed") from error


def _seconds_left(deadline: float) -> float:
    return max(0.1, deadline - time.monotonic())


def _check_seconds(deadline: float) -> float:
    """A worker that hangs on the check must not use up the time meant for replacing it."""
    return min(_STATUS_TIMEOUT, _seconds_left(deadline))


def _clear(folder: Path, prefix: str) -> None:
    for name in folder.glob(f"{prefix}*"):
        shutil.rmtree(name, ignore_errors=True)


def _take_back(root: Path, deadline: float) -> bool:
    """An install killed between the two renames of _swap leaves the old one beside an empty place. Put it back if it works."""
    for replaced in root.parent.glob(f"{_REPLACED}*"):
        if _problem_in(replaced, _check_seconds(deadline)) is None:
            os.rename(replaced, root)
            return True
    return False


def _install(root: Path, lock: int, deadline: float) -> None:
    npm = shutil.which("npm")
    if npm is None:
        raise ToolError("npm is not installed", "no_node")
    if time.monotonic() >= deadline:
        raise ToolError("cannot install kordoc: the time limit was reached before it could start", "install_failed")
    toolbox.announce(f"kordoc {VERSION}", 461)
    with tempfile.TemporaryDirectory(prefix=_STAGING, dir=root.parent, ignore_cleanup_errors=True) as folder:
        staged = Path(folder) / "kordoc"
        staged.mkdir()
        # npm's own cache (~/.npm/_cacache) may be outside what the Bash sandbox lets a session write, and 203MB of it is of no use afterwards.
        environment = {**os.environ, "npm_config_cache": str(Path(folder) / "npm-cache")}
        arguments = [npm, "install", "--prefix", str(staged), f"kordoc@{VERSION}", "--no-audit", "--no-fund"]
        try:
            completed = _communicate(arguments, input_text=None, timeout=_seconds_left(deadline), env=environment, pass_fds=(lock,))
        except ToolError as error:
            raise ToolError("cannot install kordoc: npm did not finish within the time limit", "install_failed") from error
        if completed.returncode != 0:
            cause = "the network could not be reached" if _NETWORK.search(completed.stderr) else "npm failed"
            raise ToolError(f"cannot install kordoc: {cause}: {_shorten(completed.stderr)}", "install_failed")
        problem = _problem_in(staged, _check_seconds(deadline))
        if problem is not None:
            raise ToolError(f"kordoc was installed but does not work: {problem}", "install_failed")
        _swap(staged, root)


def _swap(staged: Path, root: Path) -> None:
    """Put the staged install in place. A worker already running in the old one goes on: it loads what it still needs from the new one, whereas a deleted folder would fail it."""
    replaced = root.with_name(_REPLACED + secrets.token_hex(4))
    had_one = root.exists()
    if had_one:
        os.rename(root, replaced)
    try:
        os.rename(staged, root)
    except OSError:
        if had_one:
            os.rename(replaced, root)
        raise


def _shorten(text: str, limit: int = 300) -> str:
    """npm puts the cause first and the path of its log last."""
    text = text.strip()
    return text if len(text) <= 2 * limit else f"{text[:limit]} … {text[-limit:]}"
