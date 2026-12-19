"""Where the skill's own tools live. Shared by the units that call or install them."""
import os
from pathlib import Path

__all__ = ["data_dir"]


def data_dir() -> Path:
    """The skill folder's data/. It was under ~/.cache, where a disk cleaner removed it unseen."""
    # ULTRA_READ_DATA_DIR keeps the tests away from the real tools; it is not part of the commands' contract, so --help does not name it.
    override = os.environ.get("ULTRA_READ_DATA_DIR")
    return Path(override) if override else Path(__file__).resolve().parents[2] / "data"
