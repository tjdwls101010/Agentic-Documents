"""doctor: report the state of the required tools and install the pinned versions."""
from . import kordoc, rhwp, toolbox


class FixFailed(Exception):
    """An install failed."""


def run(*, fix: bool = False) -> dict:
    fixed = []
    failures = []
    if fix:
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
        "data_dir": str(toolbox.data_dir()),
        "rhwp": rhwp.status(),
        "node": kordoc.node_status(),
        "kordoc": kordoc.status(),
        "ocr_models": kordoc.ocr_status(),
        "fixed": fixed,
    }
