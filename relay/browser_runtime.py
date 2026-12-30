"""Playwright runtime shared by the dashboard and workers.

The backend is chosen with RELAY_BROWSER_BACKEND:

- ``browserless`` (default) — a managed cloud browser on Browserless. It
  reuses either an authenticated profile imported with the Browserless CLI
  (passed as ``profile_name``, the Instagram handle) or cookies saved from an
  interactive Browserless sign-in (``browserless.enc``).
- ``chromium`` — a local Playwright Chromium profile, used for visible
  sign-in windows and the remote preview.

Visible sign-in windows are always local: a human types credentials into a
window on the machine running RELAY, so ``launch(..., show=True)`` forces the
local backend regardless of RELAY_BROWSER_BACKEND.
"""
import json
import os
from contextlib import ExitStack, contextmanager, suppress
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote, urlencode

from .meta import ProviderError, cipher

BROWSERLESS_DEFAULT_ENDPOINT = "wss://production-sfo.browserless.io"
DEFAULT_VIEWPORT = {"width": 1280, "height": 800}


def configured_backend():
    return os.getenv("RELAY_BROWSER_BACKEND", "browserless").strip().lower()


def remote():
    """True when the configured backend is the Browserless cloud browser."""
    backend = configured_backend()
    if backend not in ("browserless", "chromium"):
        raise ProviderError("RELAY_BROWSER_BACKEND must be browserless or chromium.")
    return backend == "browserless"


def local_backend():
    """The backend to use for a visible, human-driven sign-in window."""
    return "chromium"


def endpoint():
    token = os.getenv("BROWSERLESS_TOKEN", "").strip()
    if not token:
        raise ProviderError("Set BROWSERLESS_TOKEN on the Relay server and restart it.")
    return "wss://production-sfo.browserless.io?" + urlencode({"token": token, "timeout": 120000})


def show_desktop_page(page, html):
    page.goto("data:text/html;charset=utf-8," + quote(html, safe=""),
              wait_until="commit", timeout=5000)
    page.locator("input").wait_for(state="visible", timeout=5000)


def save_session(path, ctx, expected):
    """Only persist Instagram cookies for the account we verified."""
    cookies = ctx.cookies("https://www.instagram.com/")
    jar = {c["name"]: c["value"] for c in cookies}
    if not jar.get("sessionid") or jar.get("ds_user_id") != expected:
        raise ProviderError("Instagram session changed. Sign in again.")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    payload = cipher().encrypt(json.dumps(cookies).encode())
    with NamedTemporaryFile(dir=path, delete=False) as tmp:
        tmp.write(payload)
    Path(tmp.name).replace(path / "browserless.enc")


def _browserless_url(profile_name=None, viewport=None):
    token = os.getenv("BROWSERLESS_TOKEN", "").strip()
    if not token:
        raise ProviderError("Set BROWSERLESS_TOKEN to use the browserless backend.")
    endpoint = os.getenv("BROWSERLESS_ENDPOINT", BROWSERLESS_DEFAULT_ENDPOINT).strip().rstrip("/")
    if not endpoint.startswith(("wss://", "ws://")):
        raise ProviderError("BROWSERLESS_ENDPOINT must be a ws:// or wss:// URL.")
    params = [f"token={quote(token, safe='')}"]
    if profile_name:
        params.append(f"profile={quote(profile_name, safe='')}")
    timeout = os.getenv("BROWSERLESS_TIMEOUT_MS", "120000").strip()
    if timeout.isdigit():
        params.append(f"timeout={timeout}")
    if viewport:
        # The agent drives a fixed 1280x800 screen; set the default viewport on launch.
        launch = json.dumps({"defaultViewport": {"width": viewport["width"], "height": viewport["height"]}})
        params.append(f"launch={quote(launch, safe='')}")
    return f"{endpoint}?{'&'.join(params)}"


@contextmanager
def persistent_context(path, **options):
    from playwright.sync_api import sync_playwright

    backend = options.pop("backend", None) or configured_backend()
    profile_name = options.pop("profile_name", None)

    with ExitStack() as stack:
        if backend == "chromium":
            pw = stack.enter_context(sync_playwright())
            ctx = pw.chromium.launch_persistent_context(str(path), **options)
            stack.callback(ctx.close)
            yield ctx
            return

        if backend != "browserless":
            raise ProviderError("RELAY_BROWSER_BACKEND must be browserless or chromium.")

        # Browserless cloud browser. Prefer a CLI-imported cloud profile
        # (profile_name); otherwise restore cookies saved from an interactive
        # Browserless sign-in (browserless.enc). A fresh interactive session
        # (path=None) has neither.
        viewport = options.pop("viewport", None) or DEFAULT_VIEWPORT
        cookies = None
        if not profile_name and path is not None:
            try:
                cookies = json.loads(cipher().decrypt((Path(path) / "browserless.enc").read_bytes()))
            except Exception:
                cookies = None
        if path is not None and not profile_name and cookies is None:
            raise ProviderError("Sign in again through Browserless in Integrations.")

        pw = stack.enter_context(sync_playwright())
        url = _browserless_url(profile_name, viewport)
        try:
            browser = pw.chromium.connect_over_cdp(url, timeout=20000)
        except Exception:
            # Playwright errors can contain the full credential-bearing endpoint.
            raise ProviderError("Browserless connection failed. Check the token, quota and active sessions.") from None
        stack.callback(browser.close)
        ctx = browser.contexts[0] if browser.contexts else browser.new_context()
        if cookies:
            ctx.add_cookies(cookies)
        yield ctx
        # Never turn an already completed publish into a retry on cleanup.
        if cookies:
            with suppress(Exception):
                expected = next(c["value"] for c in cookies if c["name"] == "ds_user_id")
                save_session(Path(path), ctx, expected)
