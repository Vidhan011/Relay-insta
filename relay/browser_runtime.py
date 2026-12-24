"""Persistent browser sessions shared by Relay's interactive and worker paths."""
import os
from contextlib import ExitStack, contextmanager
from urllib.parse import quote

from .meta import ProviderError


def show_desktop_page(page, html):
    """Render a Relay-owned static page, including after a failed navigation."""
    # CloakBrowser can paint set_content() without emitting Playwright's load
    # event. Commit a fresh document and wait for the actual keyboard control.
    page.goto("data:text/html;charset=utf-8," + quote(html, safe=""),
              wait_until="commit", timeout=5000)
    page.locator("input").wait_for(state="visible", timeout=5000)


@contextmanager
def persistent_context(path, **options):
    backend = os.getenv("RELAY_BROWSER_BACKEND", "cloakbrowser").strip().lower()
    with ExitStack() as stack:
        if backend == "cloakbrowser":
            import cloakbrowser
            from cloakbrowser.license import resolve_license_key

            # Unconfigured servers must never start an interactive key request.
            if not resolve_license_key():
                raise ProviderError("Set CLOAKBROWSER_LICENSE_KEY or run python -m cloakbrowser login.")
            # CloakBrowser uses native window sizing. Preserve the desktop's kiosk size.
            viewport = options.pop("viewport", None)
            options.pop("device_scale_factor", None)
            args = options.get("args", [])
            if viewport and not any(arg.startswith("--window-size=") for arg in args):
                options["args"] = [*args, f"--window-size={viewport['width']},{viewport['height']}"]
            try:
                ctx = cloakbrowser.launch_persistent_context(str(path), **options)
            except cloakbrowser.CloakBrowserLicenseError as exc:
                raise ProviderError("Check your CloakBrowser license key.") from exc
        elif backend == "chromium":
            from playwright.sync_api import sync_playwright

            pw = stack.enter_context(sync_playwright())
            ctx = pw.chromium.launch_persistent_context(str(path), **options)
        else:
            raise ProviderError("RELAY_BROWSER_BACKEND must be cloakbrowser or chromium.")
        # CloakBrowser owns its Playwright driver and stops it on context close.
        stack.callback(ctx.close)
        yield ctx
