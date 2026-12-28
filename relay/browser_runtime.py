"""Playwright runtime shared by the dashboard and workers."""
import json
import os
from contextlib import contextmanager, suppress
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote, urlencode

from .meta import ProviderError, cipher


def remote():
    backend = os.getenv("RELAY_BROWSER_BACKEND", "browserless").strip().lower()
    if backend not in ("browserless", "chromium"):
        raise ProviderError("RELAY_BROWSER_BACKEND must be browserless or chromium.")
    return backend == "browserless"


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


@contextmanager
def persistent_context(path, **options):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        if not remote():
            ctx = pw.chromium.launch_persistent_context(str(path), **options)
            try:
                yield ctx
            finally:
                ctx.close()
            return

        # A new interactive session has no profile until identity is confirmed.
        cookies = None
        if path is not None:
            try:
                cookies = json.loads(cipher().decrypt((Path(path) / "browserless.enc").read_bytes()))
            except Exception:
                raise ProviderError("Sign in again through Browserless in Integrations.") from None
        url = endpoint()
        try:
            browser = pw.chromium.connect_over_cdp(url, timeout=20000)
        except Exception:
            # Playwright errors can contain the full credential-bearing endpoint.
            raise ProviderError("Browserless connection failed. Check the token, quota and active sessions.") from None
        try:
            ctx = browser.contexts[0]
            if cookies:
                ctx.add_cookies(cookies)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.set_viewport_size(options.get("viewport") or {"width": 1280, "height": 800})
            yield ctx
            # Never turn an already completed publish into a retry on cleanup.
            if cookies:
                with suppress(Exception):
                    expected = next(c["value"] for c in cookies if c["name"] == "ds_user_id")
                    save_session(Path(path), ctx, expected)
        finally:
            with suppress(Exception):
                browser.close()
