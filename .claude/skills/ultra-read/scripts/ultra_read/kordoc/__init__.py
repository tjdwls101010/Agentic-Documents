"""Call the kordoc worker. Its CLI cannot turn OCR off, so `parse-worker --protocol 2` is used."""
import json
import os
import shutil
import signal
import subprocess
import tempfile
from pathlib import Path
from typing import NamedTuple

from .. import toolbox

VERSION = "4.24.43"
PROTOCOL = 2
DEFAULT_TIMEOUT = 120.0
_STATUS_TIMEOUT = 30
_CHECK_TEXT = "ultra-read install check"
_INSTALL_TIMEOUT = 900


class ToolError(Exception):
    """kordoc is missing, speaks another protocol, or hung."""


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
        raise ToolError("node is not installed")
    if _version_in(root) != VERSION or not _cli(root).exists():
        raise ToolError(f"kordoc {VERSION} is not installed")
    return node


def _communicate(arguments, *, input_text: str | None, timeout: float, cwd: str | None = None, env: dict | None = None) -> subprocess.CompletedProcess:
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
    )
    try:
        stdout, stderr = process.communicate(input=input_text, timeout=timeout)
    except subprocess.TimeoutExpired as error:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        raise ToolError(f"kordoc did not finish within {timeout:g} seconds") from error
    return subprocess.CompletedProcess(arguments, process.returncode, stdout, stderr)


def parse(path, options: dict, *, timeout: float = DEFAULT_TIMEOUT) -> Parsed:
    return _parse_with(installed_root(), path, options, timeout)


def _parse_with(root: Path, path, options: dict, timeout: float) -> Parsed:
    node = _usable_node(root)
    request = json.dumps({"id": 1, "cmd": "parse", "file": os.path.abspath(path), "options": options}, ensure_ascii=False)
    # Use an empty temporary folder as the working folder so kordoc's by-products do not land in the user's folder.
    with tempfile.TemporaryDirectory(prefix="ultra-read-kordoc-") as folder:
        try:
            completed = _communicate([node, str(_cli(root)), "parse-worker", "--protocol", str(PROTOCOL)], input_text=request + '\n{"cmd":"quit"}\n', timeout=timeout, cwd=folder)
        except OSError as error:
            raise ToolError(str(error)) from error
    lines = completed.stdout.splitlines()
    try:
        ready = json.loads(lines[0])
        if not ready.get("ready") or ready.get("protocol") != PROTOCOL:
            raise ToolError(f"kordoc speaks another protocol: {lines[0][:100]}")
        answer = json.loads(lines[1])
    except (IndexError, ValueError, AttributeError) as error:
        raise ToolError(f"cannot read kordoc's answer (exit code {completed.returncode}): {completed.stderr.strip()[:200]}") from error
    if answer.get("error"):
        raise ToolError(f"kordoc request error: {answer['error'].get('code')}: {answer['error'].get('message')}")
    result = answer.get("result") or {}
    if not result.get("success"):
        raise ParseFailure(result.get("code"), result.get("error") or "kordoc could not read it")
    pages = [(page["pageNumber"], page.get("markdown", "")) for page in result.get("pages") or []]
    page_count = result.get("pageCount")
    return Parsed(result.get("markdown") or "", pages, page_count, result.get("warnings") or [])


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
        completed = _communicate([node, str(_cli(root)), "check-ocr-models", "--status-only"], input_text=None, timeout=_STATUS_TIMEOUT)
        return {"ready": bool(json.loads(completed.stdout).get("allReady"))}
    except (ToolError, OSError, ValueError, AttributeError):
        return {"ready": None}


def install() -> None:
    npm = shutil.which("npm")
    if npm is None:
        raise ToolError("npm is not installed. Install Node.js")
    root = installed_root()
    try:
        root.mkdir(parents=True, exist_ok=True)
        # npm's own cache (~/.npm/_cacache) may be outside what the Bash sandbox lets a session write, and 203MB of it is of no use afterwards.
        with tempfile.TemporaryDirectory(prefix=".npm-cache-", dir=root.parent) as cache:
            completed = _communicate([npm, "install", "--prefix", str(root), f"kordoc@{VERSION}", "--no-audit", "--no-fund"], input_text=None, timeout=_INSTALL_TIMEOUT, env={**os.environ, "npm_config_cache": cache})
    except OSError as error:
        raise ToolError(f"cannot install kordoc to {root}: {error}") from error
    if completed.returncode != 0:
        raise ToolError(f"kordoc install failed: {completed.stderr.strip()[-300:]}")
