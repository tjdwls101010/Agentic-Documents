"""doctor: report the state of the required tools and install the pinned versions."""
import time

from . import kordoc, rhwp, toolbox


class FixFailed(Exception):
    """An install failed."""


def run(*, fix: bool = False) -> dict:
    fixed = []
    failures = []
    if fix:
        deadline = time.monotonic() + toolbox.FIX_SECONDS
        try:
            if rhwp.find() is None:
                rhwp.ensure(deadline)
                fixed.append("rhwp")
        except rhwp.ToolError as error:
            failures.append(str(error))
        try:
            if kordoc.ensure(deadline):
                fixed.append("kordoc")
        except kordoc.ToolError as error:
            failures.append(str(error))
    if failures:
        raise FixFailed("; ".join(failures))
    tools = {"rhwp": rhwp.status(), "node": kordoc.node_status(), "kordoc": kordoc.status()}
    if fix:
        broken = [f"{name}: {state['problem']}" for name, state in tools.items() if not state["ok"]]
        if broken:
            raise FixFailed("; ".join(broken))
    return {"data_dir": str(toolbox.data_dir()), **tools, "ocr_models": kordoc.ocr_status(), "fixed": fixed}
