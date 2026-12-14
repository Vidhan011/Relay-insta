"""Unit tests for the E2E harness itself (no browser, no network)."""
import json
import tempfile
import unittest
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

from e2e.platforms import (BrowserStackCredentials, MatrixError, Platform, browserstack_caps, browserstack_endpoint,
                           context_options, load_matrix, redact, select)
from e2e.relay_server import hermetic_env
from e2e.run import AgentReport, Result, write_junit
from e2e.scenarios import SCENARIOS

CREDS = BrowserStackCredentials("someone", "k3y/with+chars")


def matrix(text):
    path = Path(tempfile.mkdtemp()) / "m.yaml"
    path.write_text(text)
    return path


class MatrixTests(unittest.TestCase):
    def test_shipped_matrix_is_valid(self):
        self.assertGreaterEqual(len(load_matrix("local")), 1)
        bs = load_matrix("browserstack")
        self.assertTrue(all(p.os and p.os_version for p in bs))

    def test_rejects_unknown_browser_and_duplicates(self):
        with self.assertRaises(MatrixError):
            load_matrix("local", matrix("local:\n  - {id: a, browser: safari}\n"))
        with self.assertRaises(MatrixError):
            load_matrix("local", matrix("local:\n  - {id: a, browser: chromium}\n  - {id: a, browser: webkit}\n"))
        with self.assertRaises(MatrixError):
            load_matrix("browserstack", matrix("browserstack:\n  - {id: a, browser: chrome}\n"))

    def test_select_reports_unknown_ids(self):
        ps = load_matrix("local")
        self.assertEqual([p.id for p in select(ps, ps[0].id)], [ps[0].id])
        with self.assertRaises(MatrixError):
            select(ps, "nope")

    def test_mobile_context_and_firefox_exception(self):
        chrome = Platform("m", "local", "chromium", mobile=True, viewport=(390, 844))
        fx = Platform("f", "local", "firefox", mobile=True, viewport=(390, 844))
        self.assertTrue(context_options(chrome)["is_mobile"])
        self.assertNotIn("is_mobile", context_options(fx))


class BrowserStackTests(unittest.TestCase):
    def test_caps_use_local_tunnel_and_quiet_network_logs(self):
        p = Platform("win-chrome", "browserstack", "chrome", "Windows", "11", "latest")
        caps = browserstack_caps(p, CREDS, build="b", session_name="s", local_identifier="tun-1", playwright_version="1.0")
        self.assertEqual(caps["browserstack.local"], "true")
        self.assertEqual(caps["browserstack.localIdentifier"], "tun-1")
        self.assertEqual(caps["browserstack.networkLogs"], "false")
        self.assertEqual(p.engine, "chromium")
        ws = browserstack_endpoint(caps)
        self.assertTrue(ws.startswith("wss://cdp.browserstack.com/playwright?caps="))
        self.assertEqual(json.loads(urllib.parse.unquote(ws.split("caps=", 1)[1]))["browser"], "chrome")

    def test_redact_removes_raw_and_encoded_key(self):
        text = f"failed {CREDS.access_key} {urllib.parse.quote(CREDS.access_key)}"
        self.assertNotIn(CREDS.access_key, redact(text, CREDS))
        self.assertNotIn(urllib.parse.quote(CREDS.access_key), redact(text, CREDS))


class IsolationTests(unittest.TestCase):
    def test_server_env_drops_real_credentials(self):
        base = {"PATH": "/bin", "META_LIVE_ENABLED": "1", "META_APP_SECRET": "x", "ANTHROPIC_API_KEY": "sk",
                "BROWSERSTACK_ACCESS_KEY": "k", "IG_X_ACCESS_TOKEN": "t", "RELAY_ACCESS_PASSWORD": "pw"}
        env = hermetic_env(Path("/tmp/d"), 1234, base)
        self.assertEqual(env["META_LIVE_ENABLED"], "0")
        self.assertEqual(env["ANTHROPIC_API_KEY"], "")
        self.assertEqual(env["RELAY_ACCESS_PASSWORD"], "")
        self.assertEqual(env["PYTHON_DOTENV_DISABLED"], "1")
        for k in ("META_APP_SECRET", "BROWSERSTACK_ACCESS_KEY", "IG_X_ACCESS_TOKEN"):
            self.assertNotIn(k, env)
        self.assertEqual(env["PATH"], "/bin")


class ReportTests(unittest.TestCase):
    def test_scenarios_are_unique(self):
        names = [n for n, _ in SCENARIOS]
        self.assertEqual(len(names), len(set(names)))

    def test_junit_counts_failures_and_setup_errors(self):
        rep = AgentReport("p", "chromium", "local", [Result("a", "passed", 1.0), Result("b", "failed", 2.0, 2, "boom")])
        out = Path(tempfile.mkdtemp()) / "j.xml"
        write_junit(rep, out)
        suite = ET.parse(out).getroot()
        self.assertEqual((suite.get("tests"), suite.get("failures"), suite.get("errors")), ("2", "1", "0"))
        bad = AgentReport("p", "chromium", "local", infra_error="grid refused")
        write_junit(bad, out)
        self.assertEqual(ET.parse(out).getroot().get("errors"), "1")
        self.assertFalse(bad.ok)


if __name__ == "__main__":
    unittest.main()
