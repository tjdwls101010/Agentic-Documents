"""doctor: report the state of the required tools and install the pinned versions."""
from pathlib import Path

from . import kordoc, rhwp

_README = "Tools for the ultra-read skill: rhwp (bin/), kordoc (kordoc/) and npm's cache for installing it (npm-cache/).\nSafe to delete. `doctor --fix` downloads them again (about 690MB: kordoc 461MB, its npm cache 203MB, rhwp 27MB).\n"


class FixFailed(Exception):
    """An install failed."""


def cache_dir() -> Path:
    # ~/.cache rather than the skill's data/: Claude Code's Bash sandbox allows writes under ~/.cache but not under .claude/skills or ~/.local/share.
    return Path.home() / ".cache/clerk"


def _write_readme() -> None:
    folder = cache_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "README.txt").write_text(_README, encoding="utf-8")
    except OSError as error:
        raise FixFailed(f"cannot write {folder}: {error}") from error


def run(*, fix: bool = False) -> dict:
    fixed = []
    failures = []
    if fix:
        try:
            _write_readme()
        except FixFailed as error:
            failures.append(str(error))
        if not rhwp.status()["ok"]:
            try:
                rhwp.install()
                fixed.append("rhwp")
            except rhwp.ToolError as error:
                failures.append(str(error))
        if not kordoc.status()["ok"]:
            try:
                kordoc.install()
                fixed.append("kordoc")
            except kordoc.ToolError as error:
                failures.append(str(error))
    if failures:
        raise FixFailed("; ".join(failures))
    return {
        "cache_dir": str(cache_dir()),
        "rhwp": rhwp.status(),
        "node": kordoc.node_status(),
        "kordoc": kordoc.status(),
        "ocr_models": kordoc.ocr_status(),
        "fixed": fixed,
    }
