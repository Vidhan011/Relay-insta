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
        self.enterContext(patch.dict(os.environ, {"RELAY_BROWSER_BACKEND": "chromium"}, clear=True))
        sync = self.enterContext(patch("playwright.sync_api.sync_playwright"))
        pw = sync.return_value.__enter__.return_value
        self.launch = pw.chromium.launch_persistent_context
        self.connect = pw.chromium.connect_over_cdp

    def test_preview_gateway(self):
        with patch.object(web_preview, "gateway") as gateway, patch.object(web_preview, "investigate"):
            gateway.return_value.__enter__.return_value.server_address = ("127.0.0.1", 1234)
            web_preview.run(self.home)
        opts = self.launch.call_args.kwargs
        self.assertEqual(opts["proxy"], {"server": "http://127.0.0.1:1234", "bypass": "<-loopback>"})
        self.assertFalse(opts["accept_downloads"])
        self.assertEqual(opts["service_workers"], "block")
        self.launch.return_value.close.assert_called_once_with()

    def test_missing_token_and_sanitized_connection_error(self):
        del os.environ["RELAY_BROWSER_BACKEND"]
        with self.assertRaisesRegex(ProviderError, "BROWSERLESS_TOKEN"):
            with persistent_context(None):
                self.fail()
        os.environ["BROWSERLESS_TOKEN"] = "private"
        self.connect.side_effect = RuntimeError("token=private")
        with self.assertRaises(ProviderError) as error:
            with persistent_context(None):
                self.fail()
        self.assertNotIn("private", str(error.exception))
        self.launch.assert_not_called()

    def test_restore_and_close_on_failure(self):
        from cryptography.fernet import Fernet
        from relay.browser_runtime import save_session
        del os.environ["RELAY_BROWSER_BACKEND"]
        os.environ.update(BROWSERLESS_TOKEN="a&b", META_TOKEN_KEY=Fernet.generate_key().decode())
        browser = self.connect.return_value
        ctx = browser.contexts[0]
        cookies = [{"name":"ds_user_id","value":"123"}, {"name":"sessionid","value":"private-cookie"}]
        ctx.cookies.return_value = cookies
        with self.assertRaises(ProviderError):
            save_session(self.home, ctx, "456")
        save_session(self.home, ctx, "123")
        self.assertNotIn(b"private-cookie", (self.home/"browserless.enc").read_bytes())
        with self.assertRaisesRegex(RuntimeError, "navigation"):
            with profile.launch(self.home):
                raise RuntimeError("navigation")
        self.assertIn("token=a%26b&timeout=120000", self.connect.call_args.args[0])
        ctx.add_cookies.assert_called_once_with(cookies)
        browser.close.assert_called_once()
        self.launch.assert_not_called()

    def test_browserless_backend(self):
        os.environ["RELAY_BROWSER_BACKEND"] = "browserless"
        os.environ["BROWSERLESS_TOKEN"] = "tok-123"
        with patch("playwright.sync_api.sync_playwright") as sync:
            pw = sync.return_value.__enter__.return_value
            browser = pw.chromium.connect_over_cdp.return_value
            with persistent_context(self.home / "61608217401", profile_name="thatldragoguy",
                                    viewport={"width": 1280, "height": 800}):
                pass
            url = pw.chromium.connect_over_cdp.call_args.args[0]
            self.assertTrue(url.startswith("wss://production-sfo.browserless.io?"))
            self.assertIn("token=tok-123", url)
            self.assertIn("profile=thatldragoguy", url)
            self.assertIn("timeout=120000", url)
            from urllib.parse import parse_qs, unquote
            launch = unquote(parse_qs(url.split("?", 1)[1])["launch"][0])
            self.assertIn('"defaultViewport"', launch)
            self.assertIn('"width": 1280', launch)
            self.assertIn('"height": 800', launch)
            browser.close.assert_called_once()
            sync.return_value.__exit__.assert_called_once()
        self.launch.assert_not_called()

    def test_browserless_requires_token(self):
        os.environ["RELAY_BROWSER_BACKEND"] = "browserless"
        os.environ.pop("BROWSERLESS_TOKEN", None)
        with self.assertRaisesRegex(ProviderError, "BROWSERLESS_TOKEN"):
            with persistent_context(self.home / "61608217401", profile_name="thatldragoguy"):
                self.fail()

    def test_signin_forces_local_backend(self):
        os.environ["RELAY_BROWSER_BACKEND"] = "browserless"
        os.environ["BROWSERLESS_TOKEN"] = "tok-123"
        with profile.launch(self.home, show=True):
            pass
        self.launch.assert_called_once()
        self.connect.assert_not_called()
