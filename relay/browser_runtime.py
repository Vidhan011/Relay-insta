"""Persistent browser sessions shared by Relay's interactive and worker paths."""
import os
from contextlib import ExitStack, contextmanager

from .meta import ProviderError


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
