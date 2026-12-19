"""Call the kordoc worker. Its CLI cannot turn OCR off, so `parse-worker --protocol 2` is used."""
import json
import os
import shutil
import signal
import subprocess
import tempfile
from pathlib import Path
from typing import NamedTuple

VERSION = "4.24.43"
PROTOCOL = 2
DEFAULT_TIMEOUT = 120.0
_STATUS_TIMEOUT = 30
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
    return Path.home() / ".cache/clerk/kordoc"


def _npm_cache() -> Path:
    # npm's own cache (~/.npm/_cacache) may be outside what the Bash sandbox lets a session write, so installs use one beside the tools.
    return Path.home() / ".cache/clerk/npm-cache"


def _package() -> Path:
    return installed_root() / "node_modules/kordoc"


def _cli() -> Path:
    return _package() / "dist/cli.js"


def _installed_version() -> str | None:
    try:
        return json.loads((_package() / "package.json").read_text(encoding="utf-8")).get("version")
    except (OSError, ValueError, AttributeError):
        return None


def _usable_node() -> str:
    node = shutil.which("node")
    if node is None:
        raise ToolError("node is not installed")
    if _installed_version() != VERSION or not _cli().exists():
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
    node = _usable_node()
    request = json.dumps({"id": 1, "cmd": "parse", "file": os.path.abspath(path), "options": options}, ensure_ascii=False)
    # Use an empty temporary folder as the working folder so kordoc's by-products do not land in the user's folder.
    with tempfile.TemporaryDirectory(prefix="ultra-read-kordoc-") as folder:
        try:
            completed = _communicate([node, str(_cli()), "parse-worker", "--protocol", str(PROTOCOL)], input_text=request + '\n{"cmd":"quit"}\n', timeout=timeout, cwd=folder)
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
        return {"path": None, "version": None, "ok": False}
    try:
        version = _communicate([node, "--version"], input_text=None, timeout=_STATUS_TIMEOUT).stdout.strip()
    except (OSError, ToolError):
        return {"path": node, "version": None, "ok": False}
    return {"path": node, "version": version.lstrip("v") or None, "ok": bool(version)}


def status() -> dict:
    version = _installed_version()
    return {"path": str(_cli()) if _cli().exists() else None, "version": version, "ok": version == VERSION and _cli().exists()}


def ocr_status() -> dict:
    """Check only the OCR model state. kordoc downloads the models the first time `--ocr` is used."""
    try:
        node = _usable_node()
        completed = _communicate([node, str(_cli()), "check-ocr-models", "--status-only"], input_text=None, timeout=_STATUS_TIMEOUT)
        return {"ready": bool(json.loads(completed.stdout).get("allReady"))}
    except (ToolError, OSError, ValueError, AttributeError):
        return {"ready": None}


def install() -> None:
    npm = shutil.which("npm")
    if npm is None:
        raise ToolError("npm is not installed. Install Node.js")
    root = installed_root()
    for folder in (root, _npm_cache()):
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise ToolError(f"cannot create {folder} to install kordoc: {error}") from error
    environment = {**os.environ, "npm_config_cache": str(_npm_cache())}
    try:
        completed = _communicate([npm, "install", "--prefix", str(root), f"kordoc@{VERSION}", "--no-audit", "--no-fund"], input_text=None, timeout=_INSTALL_TIMEOUT, env=environment)
    except OSError as error:
        raise ToolError(str(error)) from error
    if completed.returncode != 0:
        raise ToolError(f"kordoc install failed: {completed.stderr.strip()[-300:]}")
