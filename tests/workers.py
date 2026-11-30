"""Work functions for the scan tests only. Kept in a module so spawn children can import them by name."""
import os
import time

INHERITED_FROM_PARENT = False


def echo(item):
    if item == "crash":
        os._exit(1)
    if item == "hang":
        time.sleep(600)
    if item == "raise":
        raise ValueError("work function exception")
    return item.upper()


def inherited(_item):
    return INHERITED_FROM_PARENT


def objc_runtime(_item):
    # Touching macOS system frameworks after fork is the path where the child dies with SIGABRT.
    import _scproxy

    _scproxy._get_proxies()
    return "ok"
