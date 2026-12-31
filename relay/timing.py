"""Per-attempt step timings and counters, carried without changing call signatures."""
from contextlib import contextmanager
from contextvars import ContextVar
import time

_current = ContextVar("relay_timings", default=None)


@contextmanager
def collect():
    """Gather every span and counter recorded inside this block into one dict."""
    data = {}
    token = _current.set(data)
    try:
        yield data
    finally:
        _current.reset(token)


@contextmanager
def span(name):
    """Add the seconds spent in this block to `name`, including when it raises."""
    started = time.monotonic()
    try:
        yield
    finally:
        data = _current.get()
        if data is not None:
            data[name] = round(data.get(name, 0) + time.monotonic() - started, 2)


def add(name, amount=1):
    data = _current.get()
    if data is not None:
        data[name] = data.get(name, 0) + amount
