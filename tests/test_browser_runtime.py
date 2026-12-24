import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.parse import unquote

from relay import desktop, web_preview
from relay.browser_runtime import persistent_context
from relay.igbrowser import profile
from relay.meta import ProviderError


class BrowserRuntimeTests(unittest.TestCase):
    def test_preview_reads_navigation_without_waiting_for_load(self):
        ctx = MagicMock()
        page = ctx.pages[0]
        page.is_closed.side_effect = [False, True]
        with patch.object(web_preview.select, "select", return_value=([1], [], [])), \
             patch.object(web_preview.os, "read", return_value=b'{"action":"go","url":"https://example.com/"}\n'):
            web_preview.investigate(ctx, MagicMock())
        page.set_content.assert_not_called()
        welcome, navigation = page.goto.call_args_list
        self.assertIn("Connected to Railway", unquote(welcome.args[0]))
        self.assertEqual(welcome.kwargs["wait_until"], "commit")
        page.locator("input").wait_for.assert_called_once_with(state="visible", timeout=5000)
        self.assertEqual(navigation.args, ("https://example.com/",))

    def test_rate_limit_notice_uses_a_fresh_page(self):
        os.environ["RELAY_EMBEDDED_DISPLAY"] = "1"
        ctx = self.launch.return_value
        failed = ctx.pages[0]
        failed.is_closed.return_value = False
        response = failed.goto.return_value
        response.status = 429
        response.frame = failed.main_frame
        failed.on.side_effect = lambda event, callback: callback(response)
        with patch("sys.stderr"), self.assertRaises(SystemExit):
            desktop.browser(self.home, False, False)
        failed.close.assert_called_once()
        notice = ctx.new_page.return_value
        self.assertIn("429", unquote(notice.goto.call_args.args[0]))
        notice.wait_for_timeout.assert_called_once_with(240000)

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"CLOAKBROWSER_LICENSE_KEY": "test"}, clear=True))
        self.launch = self.enterContext(patch("cloakbrowser.launch_persistent_context", autospec=True))

    def test_default_and_cleanup_on_failure(self):
        os.environ["RELAY_BROWSER_HEADLESS"] = "1"
        path = self.home / "account"
        with self.assertRaisesRegex(RuntimeError, "navigation"):
            with profile.launch(path):
                raise RuntimeError("navigation")
        self.launch.assert_called_once_with(str(path), headless=True, args=["--window-size=1280,800"],
                                            locale="en-US")
        self.launch.return_value.close.assert_called_once_with()

    def test_signin_stays_visible(self):
        os.environ["RELAY_BROWSER_HEADLESS"] = "1"
        with profile.launch(self.home, show=True):
            self.assertFalse(self.launch.call_args.kwargs["headless"])

    def test_no_interactive_license_prompt_or_implicit_fallback(self):
        with patch("cloakbrowser.license.resolve_license_key", return_value=None):
            with self.assertRaisesRegex(ProviderError, "CLOAKBROWSER_LICENSE_KEY"):
                with persistent_context(self.home):
                    self.fail()
        self.launch.assert_not_called()

    def test_preview_gateway(self):
        with patch.object(web_preview, "gateway") as gateway, patch.object(web_preview, "investigate"):
            gateway.return_value.__enter__.return_value.server_address = ("127.0.0.1", 1234)
            web_preview.run(self.home)
        opts = self.launch.call_args.kwargs
        self.assertNotIn("viewport", opts)
        self.assertEqual([a for a in opts["args"] if a.startswith("--window-size=")],
                         ["--window-size=1366,960"])
        self.assertEqual(opts["proxy"], {"server": "http://127.0.0.1:1234", "bypass": "<-loopback>"})
        self.assertFalse(opts["accept_downloads"])
        self.assertEqual(opts["service_workers"], "block")
        self.launch.return_value.close.assert_called_once_with()

    def test_explicit_chromium(self):
        os.environ["RELAY_BROWSER_BACKEND"] = "chromium"
        with patch("playwright.sync_api.sync_playwright") as sync:
            pw = sync.return_value.__enter__.return_value
            with persistent_context(self.home, headless=True):
                pass
            pw.chromium.launch_persistent_context.assert_called_once_with(str(self.home), headless=True)
            sync.return_value.__exit__.assert_called_once()
        self.launch.assert_not_called()
