"""Connect Playwright to an explicitly selected Browserless profile."""
import json
import os
import re
from contextlib import contextmanager, suppress
from urllib.parse import quote, urlsplit

from .meta import BrowserCapacity, ProviderError

BROWSERLESS_DEFAULT_ENDPOINT = "wss://production-sfo.browserless.io"
DEFAULT_VIEWPORT = {"width": 1280, "height": 800}


def _rejection(exc, profile_name):
    """Browserless's own reason when it refused the request, with secrets removed; None for outages."""
    text = str(exc).split("Call log")[0]
    status = re.search(r"\b(400|401|403|404) [A-Z][^\n]*", text)
    if not status:
        return None
    detail = next((line.strip() for line in text[status.end():].split("\n") if line.strip()), "")
    for secret in (os.getenv("BROWSERLESS_TOKEN", "").strip(), profile_name):
        if secret:
            detail = detail.replace(secret, "***").replace(quote(secret, safe=""), "***")
    return f"Browserless rejected the request (HTTP {status[1]}). {detail[:200]}".strip()


def endpoint():
    host = os.getenv("BROWSERLESS_ENDPOINT", BROWSERLESS_DEFAULT_ENDPOINT).strip().rstrip("/")
    parsed = urlsplit(host)
    if parsed.scheme != "wss" or not (parsed.hostname or "").endswith(".browserless.io") or parsed.path or parsed.query or parsed.fragment or parsed.username:
        raise ProviderError("Use a Browserless Cloud wss:// endpoint without a path or token.")
    return host


def _browserless_url(profile_name=None, viewport=None):
    token = os.getenv("BROWSERLESS_TOKEN", "").strip()
    if not token:
        raise ProviderError("Set BROWSERLESS_TOKEN to use the browserless backend.")
    if not profile_name:
        raise ProviderError("Choose a saved Browserless profile.")
    params = [f"token={quote(token, safe='')}"]
    if profile_name:
        params.append(f"profile={quote(profile_name, safe='')}")
    # Omit the optional timeout to use the plan's session limit. An AI-driven
    # upload can legitimately take longer than the former two-minute cap.
    timeout = os.getenv("BROWSERLESS_TIMEOUT_MS", "").strip()
    if timeout.isdigit():
        params.append(f"timeout={timeout}")
    if viewport:
        # The agent drives a fixed 1280x800 screen; set the default viewport on launch.
        launch = json.dumps({"defaultViewport": {"width": viewport["width"], "height": viewport["height"]}})
        params.append(f"launch={quote(launch, safe='')}")
    return f"{endpoint()}?{'&'.join(params)}"


@contextmanager
def persistent_context(profile_name):
    from playwright.sync_api import sync_playwright

    url = _browserless_url(profile_name, DEFAULT_VIEWPORT)
    with sync_playwright() as pw:
        try:
            browser = pw.chromium.connect_over_cdp(url, timeout=20000)
        except Exception as exc:
            reason = str(exc).lower()
            if any(code in reason for code in (" 429", "token limit", "concurrency limit", "too many requests")):
                raise BrowserCapacity() from None
            rejected = _rejection(exc, profile_name)
            if rejected:  # Retrying the same request cannot succeed.
                raise ProviderError(rejected) from None
            raise ProviderError("Browserless connection failed. Check the token, profile and quota.",
                                transient=True) from None
        try:
            if not browser.contexts:
                raise ProviderError("Browserless did not return a profile context.")
            yield browser.contexts[0]
        finally:
            with suppress(Exception):
                browser.close()
