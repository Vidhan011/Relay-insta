import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from flask import Flask, request
from relay import browserless, meta
from relay.igbrowser.agent import Executor


class BrowserlessTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"BROWSERLESS_TOKEN": "test", "RELAY_BROWSER_BACKEND": "browserless"}))

    def test_session_ownership_and_close(self):
        app = Flask(__name__)
        app.secret_key = "fixture"
        browserless.register(app, "/api", lambda: request.get_json())
        owner = app.test_client()
        ready = threading.Event()
        done = threading.Event()

        def viewer(stop, status, preview):
            status.update(state="live", url="https://example.browserless.io/session")
            ready.set()
            stop.wait(3)
            done.set()

        with patch.object(browserless, "interact", viewer):
            ticket = owner.post("/api/browserless", json={"mode": "preview"}).json
            self.assertTrue(ready.wait(2))
            self.assertEqual(owner.post("/api/browserless", json={"mode": "preview"}).status_code, 409)
            route = "/api/browserless/status"
            self.assertEqual(app.test_client().post(route, json=ticket).status_code, 404)
            self.assertEqual(owner.post(route, json=ticket).json["state"], "live")
            owner.post(route, json={**ticket, "close": True})
            self.assertTrue(done.wait(2))
            self.assertEqual(owner.post(route, json=ticket).status_code, 404)

    def test_existing_connection_preserved(self):
        ctx = MagicMock()
        page = ctx.pages[0]
        page.url = "https://www.instagram.com/"
        page.goto.return_value.status = 200
        ctx.new_cdp_session.return_value.send.return_value = {"liveURL":"https://production-sfo.browserless.io/live"}
        stop = MagicMock()
        stop.wait.return_value = stop.is_set.return_value = False
        with patch.object(browserless.runtime, "persistent_context") as launch, \
             patch.object(browserless.profile, "signed_in_user", return_value="123"), \
             patch.object(browserless.profile, "locked"), patch.object(browserless, "db"), \
             patch.object(browserless.ops, "identify", return_value={"username":"test"}), \
             patch.object(browserless, "one", return_value={"id":"existing"}), \
             patch.object(browserless.runtime, "save_session") as save:
            launch.return_value.__enter__.return_value = ctx
            with self.assertRaisesRegex(meta.ProviderError, "already linked"):
                browserless.interact(stop, {}, False)
            save.assert_not_called()
            ctx.new_cdp_session.return_value.send.assert_called_once_with("Browserless.liveURL", {"timeout":90000})

    def test_upload_sends_bytes_once(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "approved.mp4"
            path.write_bytes(b"video")
            chooser = MagicMock()
            executor = Executor(MagicMock(), MagicMock(), [], str(path))
            executor._choose(chooser)
            with self.assertLogs("relay.igbrowser.agent", "WARNING"):
                executor._choose(chooser)
            chooser.set_files.assert_called_once_with({"name":"approved.mp4","buffer":b"video","mimeType":"video/mp4"})
