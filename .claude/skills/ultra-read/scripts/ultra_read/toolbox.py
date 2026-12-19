"""Where the skill's own tools live, and the rules every install of them follows. Shared by the units that call or install them."""
import contextlib
import os
import sys
import time
from pathlib import Path

__all__ = ["AUTOMATIC_SECONDS", "FIX_SECONDS", "InstallBusy", "announce", "data_dir", "install_lock", "lasts", "way_out"]

# The Bash tool ends a call after 120 seconds by default and then nothing explains the failure, so an install a read starts gives up before that.
AUTOMATIC_SECONDS = 90
FIX_SECONDS = 900
_LOCK_POLL = 0.2
# Two sessions met a bare "not installed" message, worked around it and told no one, so it stayed broken for over two weeks.
_LASTS = "Until that is fixed {what} fails in every session, and the user cannot see it unless told."


class InstallBusy(Exception):
    """Another install held the lock until the deadline."""

    def __init__(self):
        super().__init__("another install was still running at the time limit")


def data_dir() -> Path:
    """The skill folder's data/. It was under ~/.cache, where a disk cleaner removed it unseen."""
    # ULTRA_READ_DATA_DIR keeps the tests away from the real tools; it is not part of the commands' contract, so --help does not name it.
    override = os.environ.get("ULTRA_READ_DATA_DIR")
    return Path(override) if override else Path(__file__).resolve().parents[2] / "data"


@contextlib.contextmanager
def install_lock(deadline: float):
    """Let one install run at a time. Yields the lock's file descriptor: hand it to a child that writes the install, so that the lock lasts as long as that child even if this process is killed."""
    import fcntl  # Seongjin: POSIX only, so no tool can be installed on Windows. Use msvcrt.locking when the skill is to run there.

    folder = data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / ".lock", "a") as handle:
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise InstallBusy from None
                time.sleep(_LOCK_POLL)
        yield handle.fileno()


def lasts(what: str = "this") -> str:
    return _LASTS.format(what=what)


def way_out(*, busy: bool, what: str = "this") -> str:
    """What to do about a tool that could not be installed. busy: only because another install was still running; what: what fails without it."""
    if busy:
        return "Run this again in a minute."
    # The path this call was made by: the skill's pre-approval matches the command's text, which a resolved symlink would change.
    return f'{lasts(what)} To fix it: `uv run "{os.path.abspath(sys.argv[0])}" doctor --fix`.'


def announce(tool: str, megabytes: int) -> None:
    print(f"installing {tool} into {data_dir()} (about {megabytes}MB, once)", file=sys.stderr, flush=True)
