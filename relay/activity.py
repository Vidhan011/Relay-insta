"""Serialize interactive browser requests across dashboard tabs and processes."""
from contextlib import contextmanager
import fcntl

from . import db as store
from .db import db, dump, load, set_setting, setting, stamp
from .workflow import Rejected


def current():
    # The OS releases the lock even if a server process dies mid-request.
    with (store.DATA / "dashboard-browser.lock").open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            with db() as c:
                return load(setting(c, "dashboard_browser", "null"))
    return None


@contextmanager
def interactive(kind, label):
    with (store.DATA / "dashboard-browser.lock").open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Rejected("Another browser task is running. Wait for it to finish.", 409) from None
        with db(True) as c:
            set_setting(c, "dashboard_browser", dump(dict(kind=kind, label=label, started=stamp())))
        try:
            yield
        finally:
            with db(True) as c:
                set_setting(c, "dashboard_browser", "null")
